"""Real PostgreSQL checks, enabled only with TEST_POSTGRES_URL.

Every integration test creates a unique schema and forces that schema as the
connection search path. Cleanup drops only that test's generated schema.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import uuid


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import database
from test_persistence import make_legacy_database


class PostgresFailureTests(unittest.TestCase):
    def test_connection_failure_never_falls_back_to_sqlite(self):
        import psycopg

        with tempfile.TemporaryDirectory() as directory:
            fallback = Path(directory) / "fallback.db"
            with mock.patch.dict(
                os.environ,
                {
                    "DATABASE_URL": "postgresql://unused.invalid/reminders",
                    "REMINDER_DB_PATH": str(fallback),
                    "RENDER": "true",
                },
            ), mock.patch(
                "psycopg.connect",
                side_effect=psycopg.OperationalError("simulated unavailable database"),
            ), mock.patch.object(database.sqlite3, "connect") as sqlite_connect:
                with self.assertRaises(psycopg.OperationalError):
                    database.init_db()
                sqlite_connect.assert_not_called()
                self.assertFalse(fallback.exists())


@unittest.skipUnless(os.environ.get("TEST_POSTGRES_URL"), "TEST_POSTGRES_URL is not set")
class PostgresIntegrationTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.psycopg = psycopg
        self.sql = sql
        self.base_url = os.environ["TEST_POSTGRES_URL"]
        self.schema = "test_reminders_" + uuid.uuid4().hex
        with psycopg.connect(self.base_url, autocommit=True) as connection:
            connection.execute(
                sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema))
            )
        self.addCleanup(self.drop_test_schema)

        parsed = urlsplit(self.base_url)
        query = [(key, value) for key, value in parse_qsl(parsed.query) if key != "options"]
        query.append(("options", "-csearch_path=" + self.schema))
        self.scoped_url = urlunsplit(parsed._replace(query=urlencode(query)))

        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.legacy = self.root / "legacy.db"
        self.fallback = self.root / "must-not-be-created.db"
        make_legacy_database(self.legacy)
        self.original_digest = hashlib.sha256(self.legacy.read_bytes()).hexdigest()

        environment = mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": self.scoped_url,
                "REMINDER_DB_PATH": str(self.fallback),
                "RENDER": "true",
            },
        )
        environment.start()
        self.addCleanup(environment.stop)
        legacy = mock.patch.object(database, "LEGACY_DATABASE_PATH", self.legacy)
        legacy.start()
        self.addCleanup(legacy.stop)

    def drop_test_schema(self):
        with self.psycopg.connect(self.base_url, autocommit=True) as connection:
            connection.execute(
                self.sql.SQL("DROP SCHEMA {} CASCADE").format(
                    self.sql.Identifier(self.schema)
                )
            )

    def rows(self):
        with closing(database.get_connection()) as connection:
            cursor = connection.cursor()
            cursor.execute("SELECT * FROM reminders ORDER BY id")
            return cursor.fetchall()

    def mutate(self, statement, parameters=()):
        with closing(database.get_connection()) as connection:
            cursor = connection.cursor()
            cursor.execute(statement, parameters)
            connection.commit()

    def assert_no_local_writes(self):
        self.assertFalse(self.fallback.exists())
        self.assertEqual(hashlib.sha256(self.legacy.read_bytes()).hexdigest(), self.original_digest)

    def test_eight_reminders_and_crud_survive_a_new_process(self):
        script = """
from contextlib import closing
import json
import os
from pathlib import Path
import sys
import database

database.LEGACY_DATABASE_PATH = Path(os.environ['TEST_LEGACY_PATH'])
from app import app

app.config['TESTING'] = True
client = app.test_client()
def rows():
    with closing(database.get_connection()) as connection:
        cursor = connection.cursor()
        cursor.execute('SELECT * FROM reminders ORDER BY id')
        return cursor.fetchall()

if sys.argv[1] == 'add':
    with client.session_transaction() as session:
        session['logged_in'] = True
    fields = {
        'date': '2027-06-01', 'time': '10:30', 'category': 'Meeting',
        'priority': 'High', 'repeat_type': 'None',
    }
    for number in range(1, 7):
        fields['task'] = f'Postgres reminder {number}'
        assert client.post('/add', data=fields).status_code == 302
    assert len(rows()) == 8
    assert all(row[0] > 3 for row in rows() if row[1].startswith('Postgres reminder'))

    # Exercise every mutation, retaining the eight durable reminders afterward.
    fields['task'] = "समीक्षा O'Reilly? 📅"
    assert client.post('/add', data=fields).status_code == 302
    added = next(row for row in rows() if row[1] == fields['task'])
    assert added[0] > 3
    fields['task'] = "Edited प्रश्न? 'quoted'"
    assert client.post(f'/edit/{added[0]}', data=fields).status_code == 302
    assert next(row for row in rows() if row[0] == added[0])[1] == fields['task']
    assert client.get(f'/complete/{added[0]}').status_code == 302
    assert next(row for row in rows() if row[0] == added[0])[6] == 'Completed'
    assert client.get(f'/delete/{added[0]}').status_code == 302

response = client.get('/')
assert response.status_code == 200
saved = rows()
assert len(saved) == 8
for number in range(1, 7):
    assert f'Postgres reminder {number}' in response.get_data(as_text=True)
print(json.dumps(saved))
"""
        environment = os.environ.copy()
        environment["TEST_LEGACY_PATH"] = str(self.legacy)
        results = []
        for action in ("add", "read"):
            process = subprocess.run(
                [sys.executable, "-c", script, action],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=45,
            )
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            results.append(json.loads(process.stdout.strip().splitlines()[-1]))
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(self.rows()), 8)
        self.assert_no_local_writes()

    def test_reinitialization_preserves_edits_deletions_and_an_empty_database(self):
        database.init_db()
        self.mutate("UPDATE reminders SET task=? WHERE id=?", ("Kept after restart", 2))
        self.mutate("DELETE FROM reminders WHERE id=?", (3,))
        database.init_db()
        saved = self.rows()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0][1], "Kept after restart")

        self.mutate("DELETE FROM reminders")
        database.init_db()
        self.assertEqual(self.rows(), [])
        self.assert_no_local_writes()

    def test_existing_destination_and_sequence_are_preserved(self):
        with self.psycopg.connect(self.scoped_url) as connection:
            connection.execute("""
                CREATE TABLE reminders (
                    id BIGSERIAL PRIMARY KEY,
                    task TEXT, reminder_date TEXT, reminder_time TEXT,
                    category TEXT, priority TEXT, status TEXT, repeat_type TEXT
                )
            """)
            connection.execute(
                "INSERT INTO reminders VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (42, "Already saved", "2027-07-01", "12:00", "HR", "High", "Pending", "None"),
            )
        database.init_db()
        self.assertEqual([row[0] for row in self.rows()], [42])
        self.mutate(
            "INSERT INTO reminders (task, status) VALUES (?, ?)",
            ("Next reminder", "Pending"),
        )
        saved = self.rows()
        self.assertEqual(len(saved), 2)
        self.assertGreater(saved[1][0], 42)
        self.assertEqual(saved[0][1], "Already saved")
        self.assert_no_local_writes()

    def test_concurrent_worker_initialization_imports_exactly_once(self):
        barrier = threading.Barrier(3)

        def initialize():
            barrier.wait(timeout=10)
            database.init_db()

        with ThreadPoolExecutor(max_workers=3) as executor:
            workers = [executor.submit(initialize) for _ in range(3)]
            for worker in workers:
                worker.result(timeout=35)

        self.assertEqual([row[0] for row in self.rows()], [2, 3])
        with self.psycopg.connect(self.scoped_url) as connection:
            marker_count = connection.execute(
                "SELECT COUNT(*) FROM reminder_schema_migrations"
            ).fetchone()[0]
        self.assertEqual(marker_count, 1)
        self.assert_no_local_writes()


if __name__ == "__main__":
    unittest.main()

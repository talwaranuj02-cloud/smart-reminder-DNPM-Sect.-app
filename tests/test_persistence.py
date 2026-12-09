"""Regression tests for reminder data surviving a new process and deployment."""

from contextlib import closing
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import database


def make_legacy_database(path, rows=None):
    """Create a standalone fixture with the schema used before the fix."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if rows is None:
        rows = [
            (2, "Original reminder A", "2027-01-02", "10:00", "HR", "High", "Pending", "None"),
            (3, "Original reminder B", "2027-01-03", "11:00", "Claim", "Low", "Pending", "None"),
        ]
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(
            """CREATE TABLE reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task TEXT,
                reminder_date TEXT,
                reminder_time TEXT,
                category TEXT,
                priority TEXT,
                status TEXT,
                repeat_type TEXT
            )"""
        )
        connection.executemany(
            "INSERT INTO reminders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
        )
        connection.commit()


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.legacy = self.root / "checkout" / "reminders.db"
        self.durable = self.root / "durable" / "reminders.db"
        make_legacy_database(self.legacy)
        self.original_digest = hashlib.sha256(self.legacy.read_bytes()).hexdigest()

        environment = mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "",
                "REMINDER_DB_PATH": str(self.durable),
                "RENDER": "true",
            },
        )
        environment.start()
        self.addCleanup(environment.stop)
        legacy = mock.patch.object(database, "LEGACY_DATABASE_PATH", self.legacy)
        legacy.start()
        self.addCleanup(legacy.stop)

    def rows(self):
        with closing(database.get_connection()) as connection:
            cursor = connection.cursor()
            cursor.execute("SELECT * FROM reminders ORDER BY id")
            return cursor.fetchall()

    def mutate(self, sql, parameters=()):
        with closing(database.get_connection()) as connection:
            connection.cursor().execute(sql, parameters)
            connection.commit()

    def test_crud_uses_durable_database_and_preserves_bound_text(self):
        database.init_db()
        app_module = importlib.import_module("app")
        app_module.app.config["TESTING"] = True
        client = app_module.app.test_client()
        with client.session_transaction() as session:
            session["logged_in"] = True

        title = "समीक्षा O'Reilly? 📅"
        fields = {
            "task": title,
            "date": "2027-03-04",
            "time": "14:30",
            "category": "Meeting",
            "priority": "High",
            "repeat_type": "None",
        }
        self.assertEqual(client.post("/add", data=fields).status_code, 302)
        saved = next(row for row in self.rows() if row[1] == title)
        reminder_id = saved[0]
        self.assertGreater(reminder_id, 3, "Imported IDs must not collide with new inserts")
        self.assertEqual(tuple(saved[1:]), (title, "2027-03-04", "14:30", "Meeting", "High", "Pending", "None"))
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get(f"/edit/{reminder_id}").status_code, 200)

        fields.update(task="Updated प्रश्न? 'quoted'", date="2027-03-05", priority="Low")
        self.assertEqual(client.post(f"/edit/{reminder_id}", data=fields).status_code, 302)
        saved = next(row for row in self.rows() if row[0] == reminder_id)
        self.assertEqual(saved[1], fields["task"])
        self.assertEqual(saved[2], "2027-03-05")
        self.assertEqual(saved[5], "Low")

        self.assertEqual(client.get(f"/complete/{reminder_id}").status_code, 302)
        saved = next(row for row in self.rows() if row[0] == reminder_id)
        self.assertEqual(saved[6], "Completed")
        self.assertEqual(client.get(f"/delete/{reminder_id}").status_code, 302)
        self.assertEqual([row[0] for row in self.rows()], [2, 3])
        self.assertEqual(hashlib.sha256(self.legacy.read_bytes()).hexdigest(), self.original_digest)

    def test_initialization_does_not_restore_edits_or_deleted_reminders(self):
        database.init_db()
        self.mutate("UPDATE reminders SET task=? WHERE id=?", ("Changed permanently", 2))
        self.mutate("DELETE FROM reminders WHERE id=?", (3,))

        database.init_db()
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "Changed permanently")

        self.mutate("DELETE FROM reminders")
        database.init_db()
        self.assertEqual(self.rows(), [], "An intentionally empty database must stay empty")
        self.assertEqual(hashlib.sha256(self.legacy.read_bytes()).hexdigest(), self.original_digest)

    def test_existing_destination_is_not_replaced_or_merged_with_legacy_copy(self):
        make_legacy_database(
            self.durable,
            [(19, "Already saved", "2027-04-01", "09:15", "HR", "Low", "Completed", "None")],
        )
        database.init_db()
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], 19)
        self.assertEqual(rows[0][1], "Already saved")
        self.assertEqual(rows[0][6], "Completed")

        self.mutate("DELETE FROM reminders")
        database.init_db()
        self.assertEqual(self.rows(), [])

    def test_starting_without_legacy_data_does_not_import_it_on_a_later_restart(self):
        self.legacy.unlink()
        database.init_db()
        self.assertEqual(self.rows(), [])
        make_legacy_database(self.legacy)
        database.init_db()
        self.assertEqual(self.rows(), [])

    def test_render_requires_an_explicit_persistent_storage_configuration(self):
        os.environ.pop("REMINDER_DB_PATH")
        os.environ.pop("DATABASE_URL")
        with self.assertRaises(RuntimeError):
            database.init_db()
        self.assertFalse(self.durable.exists())
        self.assertEqual(hashlib.sha256(self.legacy.read_bytes()).hexdigest(), self.original_digest)

    def test_relative_database_path_is_rejected(self):
        os.environ["REMINDER_DB_PATH"] = "temporary/reminders.db"
        with self.assertRaises((RuntimeError, ValueError)):
            database.init_db()

    def test_deployed_legacy_file_cannot_be_the_writable_database(self):
        os.environ["REMINDER_DB_PATH"] = str(self.legacy)
        with self.assertRaises((RuntimeError, ValueError)):
            database.init_db()
        self.assertEqual(hashlib.sha256(self.legacy.read_bytes()).hexdigest(), self.original_digest)

    def test_eight_reminders_survive_a_fresh_process_and_replaced_checkout(self):
        environment = os.environ.copy()
        environment.pop("PYTHONPATH", None)
        environment["REMINDER_DB_PATH"] = str(self.durable)
        environment["DATABASE_URL"] = ""
        environment["RENDER"] = "true"

        script = """
import json
import re
import sys
from contextlib import closing
from app import app
from database import get_connection

app.config['TESTING'] = True
client = app.test_client()
if sys.argv[1] == 'add':
    with client.session_transaction() as session:
        session['logged_in'] = True
    for number in range(1, 7):
        response = client.post('/add', data={
            'task': f'Restart reminder {number}',
            'date': '2027-05-01', 'time': '10:30',
            'category': 'Meeting', 'priority': 'High', 'repeat_type': 'None',
        })
        assert response.status_code == 302

response = client.get('/')
assert response.status_code == 200
page = response.get_data(as_text=True)
assert re.search(r'Total Reminders</h5>\\s*<h3>\\s*8\\s*</h3>', page)
with closing(get_connection()) as connection:
    cursor = connection.cursor()
    cursor.execute('SELECT id, task FROM reminders ORDER BY id')
    rows = cursor.fetchall()
assert len(rows) == 8
assert len({row[0] for row in rows}) == 8
for number in range(1, 7):
    assert f'Restart reminder {number}' in page
print(json.dumps({'count': len(rows), 'tasks': [row[1] for row in rows]}))
"""

        results = []
        for step, action in enumerate(("add", "read"), 1):
            deployment = self.root / f"deployment-{step}"
            deployment.mkdir()
            for name in ("app.py", "database.py"):
                shutil.copy2(PROJECT_ROOT / name, deployment / name)
            shutil.copytree(PROJECT_ROOT / "templates", deployment / "templates")
            shutil.copy2(self.legacy, deployment / "reminders.db")
            result = subprocess.run(
                [sys.executable, "-c", script, action],
                cwd=deployment,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            results.append(json.loads(result.stdout.strip().splitlines()[-1]))
            self.assertEqual(
                hashlib.sha256((deployment / "reminders.db").read_bytes()).hexdigest(),
                self.original_digest,
            )
            shutil.rmtree(deployment)

        self.assertEqual(results[0], results[1])
        self.assertEqual(results[1]["count"], 8)


if __name__ == "__main__":
    unittest.main()

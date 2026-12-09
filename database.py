"""Shared durable storage for the dashboard and reminder engine.

Use DATABASE_URL for PostgreSQL or REMINDER_DB_PATH for SQLite on a persistent
disk. The SQLite database in the checkout is a read-only, one-time migration
source, never the active database.
"""

import os
from pathlib import Path
import sqlite3


BASE_DIR = Path(__file__).resolve().parent
LEGACY_DATABASE_PATH = BASE_DIR / "reminders.db"
DEFAULT_DATABASE_PATH = BASE_DIR / "instance" / "reminders.db"
_LEGACY_MIGRATION = "legacy_sqlite_import_v1"
_COLUMNS = (
    "id, task, reminder_date, reminder_time, category, priority, status, repeat_type"
)


class _PostgresCursor:
    """Adapt the application's fixed qmark SQL to psycopg's bound parameters."""

    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, sql, parameters=None):
        # All application SQL is fixed text; values stay separately bound.
        # These queries contain no question marks inside SQL string literals.
        if parameters is not None:
            sql = sql.replace("%", "%%").replace("?", "%s")
            self._cursor.execute(sql, parameters)
        else:
            self._cursor.execute(sql)
        return self

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class _PostgresConnection:
    def __init__(self, connection):
        self._connection = connection

    def cursor(self):
        return _PostgresCursor(self._connection.cursor())

    def __getattr__(self, name):
        return getattr(self._connection, name)


def get_connection():
    """Open the configured database, without falling back after any failure."""
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if database_url:
        if not database_url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")

        import psycopg

        return _PostgresConnection(psycopg.connect(database_url, connect_timeout=10))

    configured_path = os.environ.get("REMINDER_DB_PATH", "").strip()
    if configured_path:
        database_path = Path(configured_path).expanduser()
        if not database_path.is_absolute():
            raise RuntimeError("REMINDER_DB_PATH must be an absolute file path.")
    elif os.environ.get("RENDER", "").lower() == "true":
        raise RuntimeError(
            "Persistent storage is not configured. Set DATABASE_URL to PostgreSQL "
            "or attach a Render persistent disk and set REMINDER_DB_PATH to a file "
            "inside it (for example /var/data/reminders.db)."
        )
    else:
        database_path = DEFAULT_DATABASE_PATH

    database_path = database_path.resolve()
    if database_path == LEGACY_DATABASE_PATH.resolve():
        raise RuntimeError(
            "The database bundled with the code is a migration source. "
            "Choose a separate REMINDER_DB_PATH for live reminders."
        )

    database_path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(str(database_path), timeout=30)


def init_db():
    """Create missing tables and migrate the legacy snapshot at most once.

    Initialization and the migration marker commit together. Transaction locks
    also serialize concurrent worker startup. An existing populated destination
    is kept as-is; an intentionally emptied destination is never reseeded.
    """
    connection = get_connection()
    cursor = connection.cursor()
    postgres = isinstance(connection, _PostgresConnection)

    try:
        if postgres:
            # A transaction-scoped lock shared by this application's workers.
            cursor.execute("SELECT pg_advisory_xact_lock(731046201)")
            id_column = "BIGSERIAL PRIMARY KEY"
        else:
            cursor.execute("BEGIN IMMEDIATE")
            id_column = "INTEGER PRIMARY KEY AUTOINCREMENT"

        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS reminders (
                id {id_column},
                task TEXT,
                reminder_date TEXT,
                reminder_time TEXT,
                category TEXT,
                priority TEXT,
                status TEXT,
                repeat_type TEXT
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS reminder_schema_migrations (
                name TEXT PRIMARY KEY
            )
        """)
        cursor.execute(
            "SELECT name FROM reminder_schema_migrations WHERE name=?",
            (_LEGACY_MIGRATION,),
        )

        if cursor.fetchone() is None:
            cursor.execute("SELECT COUNT(*) FROM reminders")
            destination_count = cursor.fetchone()[0]

            if destination_count == 0 and LEGACY_DATABASE_PATH.is_file():
                source = sqlite3.connect(
                    LEGACY_DATABASE_PATH.resolve().as_uri() + "?mode=ro", uri=True
                )
                try:
                    rows = source.execute(f"SELECT {_COLUMNS} FROM reminders").fetchall()
                finally:
                    source.close()

                for row in rows:
                    cursor.execute(
                        f"INSERT INTO reminders ({_COLUMNS}) VALUES (?,?,?,?,?,?,?,?)",
                        row,
                    )

                cursor.execute("SELECT COUNT(*) FROM reminders")
                if cursor.fetchone()[0] != len(rows):
                    raise RuntimeError("The legacy reminder migration did not complete.")

            if postgres:
                # Imported explicit IDs must not collide with the next insert.
                cursor.execute("""
                    SELECT setval(
                        pg_get_serial_sequence('reminders', 'id'),
                        COALESCE((SELECT MAX(id) FROM reminders), 1),
                        EXISTS(SELECT 1 FROM reminders)
                    )
                """)

            cursor.execute(
                "INSERT INTO reminder_schema_migrations (name) VALUES (?)",
                (_LEGACY_MIGRATION,),
            )

        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

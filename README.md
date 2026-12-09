# Smart Reminder Dashboard

A Flask reminder dashboard with PostgreSQL or persistent SQLite storage.

## Why reminders returned to two

Previously, every route opened `reminders.db` in the deployed source directory.
The database committed in this repository contains two reminders. Changes made
on Render's ordinary filesystem disappear when the service restarts, redeploys,
or (on the Free plan) spins down. The next instance therefore loaded the original
two-reminder snapshot again.

The app now uses one shared database configuration. The repository database is
read only during an initial migration; it is never the active database.

## Configure storage before deploying this change

Choose **one** option below. Setting a file path alone does not create persistent
storage. The storage must already exist before deploying the corrected app.

If the current running instance still contains reminders that are missing from
the repository snapshot, preserve a copy of its SQLite database before any
restart, configuration-triggered deployment, or switch to new storage. Do not
replace the repository snapshot with a live database containing private data.
For SQLite, place that preserved database at the persistent destination before
first startup. For PostgreSQL, arrange a one-time import of the preserved data
before switching over; the automatic migration described below only has access
to the database snapshot bundled with this repository.

### Option A: PostgreSQL (works with a Free or paid web service)

1. Use an existing PostgreSQL database or create one. With Render Postgres,
   choose the same region as the web service.
2. In the web service's **Environment** settings, add `DATABASE_URL` using the
   database connection URL. For a Render database in the same account and
   region, use its **Internal Database URL**. For another provider, follow that
   provider's connection and TLS settings.
3. Keep the build command `pip install -r requirements.txt` and the start
   command `gunicorn app:app`.
4. Deploy this branch only after the database and environment setting are ready.

Do not commit the connection URL to GitHub. A configured PostgreSQL connection
failure stops the app; it never silently switches back to temporary SQLite.

Render's Free Postgres database expires 30 days after creation. Choose a database
plan suitable for ongoing use; the web service's plan and database's plan are
separate. Creating paid resources requires the account owner's choice.

### Option B: SQLite on a Render persistent disk (paid web service)

1. On a paid Render web service, attach a persistent disk with mount path
   `/var/data`.
2. In **Environment**, set `REMINDER_DB_PATH` to `/var/data/reminders.db`.
3. Leave `DATABASE_URL` unset. If both settings exist, PostgreSQL takes priority.
4. Deploy this branch after the disk is mounted and the environment is ready.

Only files under the disk's mount path survive redeploys. An ordinary folder
named `/var/data` without an attached disk is still temporary. A path such as
`/tmp/reminders.db` does not provide persistence either. SQLite on a disk is for
a single service instance; use PostgreSQL when separate services need access.

### Initial data migration

At startup the application creates missing tables and, only on the first
initialization of an empty destination, imports the bundled SQLite reminders.
It preserves all fields and IDs and advances PostgreSQL's ID sequence. A
persistent migration marker prevents duplicate imports and prevents old
reminders from returning after edits or deletions, even if all reminders are
intentionally deleted. If the destination already has reminders, those rows are
kept and the bundled snapshot is not imported.

The import and marker use a single transaction with a startup lock, so concurrent
workers cannot import the snapshot twice. The source database is left untouched.
The current snapshot contains two reminders; this migration cannot reconstruct
additional reminders that have already disappeared from an old Render instance.

### Verify the deployed result

After preserving existing data and deploying with persistent storage:

1. Confirm the expected reminders are listed.
2. Add a clearly named temporary reminder and check that it appears after refresh.
3. Restart the web service and confirm the same reminder and total remain.
4. Remove the temporary reminder and confirm it stays deleted after a restart.

## Local development

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Without a database environment setting, local development uses
`instance/reminders.db`, anchored to this project's directory and ignored by Git.
An explicit `REMINDER_DB_PATH` must be absolute. On Render, the app refuses to
start without `DATABASE_URL` or an explicit `REMINDER_DB_PATH` so it cannot
silently repeat the old default-storage mistake.

`python create_db.py` initializes the same configured database. The separate
desktop reminder engine also uses this configuration; its desktop notification
requirements and scheduling behaviour are unchanged.

## Regression tests

```sh
python -m unittest discover -s tests -v
```

The tests use temporary databases and synthetic reminders. They check actual
application requests, data migration, preservation across a new process and
replacement deployment, and failure on invalid storage configuration.

The GitHub Actions workflow also runs PostgreSQL integration tests against an
isolated temporary PostgreSQL service. To run those tests locally, set
`TEST_POSTGRES_URL` to a disposable test database where the test user can create
schemas. Each test creates and removes its own schema. Do not use the production
database. Without this variable, the PostgreSQL integration tests are skipped.

## Hosting references

- [Render ephemeral storage and Free plan limitations](https://render.com/docs/free)
- [Render persistent disks](https://render.com/docs/disks)
- [Create and connect to Render Postgres](https://render.com/docs/postgresql-creating-connecting)

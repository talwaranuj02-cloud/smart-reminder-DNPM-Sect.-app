import sqlite3

conn = sqlite3.connect("reminders.db")

cursor = conn.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task TEXT,
    reminder_date TEXT,
    reminder_time TEXT,
    category TEXT,
    priority TEXT,
    status TEXT,
    repeat_type TEXT
)
""")

conn.commit()
conn.close()

print("Database Created Successfully")
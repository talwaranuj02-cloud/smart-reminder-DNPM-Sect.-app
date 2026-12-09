from flask import Flask, render_template, request, redirect, session
import sqlite3
from datetime import date
import os

app = Flask(__name__)

app.secret_key = "AnujReminderSecret123"

USERNAME = "anuj"
PASSWORD = "Talu@9717"

@app.route("/")
def home():

    conn = sqlite3.connect("reminders.db")
    cursor = conn.cursor()

    # All Reminders
    cursor.execute("""
    SELECT *
    FROM reminders
    ORDER BY reminder_date, reminder_time
    """)

    reminders = cursor.fetchall()

    # Today's Reminders
    today = str(date.today())

    cursor.execute("""
    SELECT *
    FROM reminders
    WHERE reminder_date=?
    AND status='Pending'
    """, (today,))

    today_reminders = cursor.fetchall()

    # Total Count
    cursor.execute("""
    SELECT COUNT(*)
    FROM reminders
    """)

    total = cursor.fetchone()[0]

    # Completed Count
    cursor.execute("""
    SELECT COUNT(*)
    FROM reminders
    WHERE status='Completed'
    """)

    completed = cursor.fetchone()[0]

    # Pending Count
    cursor.execute("""
    SELECT COUNT(*)
    FROM reminders
    WHERE status='Pending'
    """)

    pending = cursor.fetchone()[0]

    conn.close()

    return render_template(
        "home.html",
        reminders=reminders,
        today_reminders=today_reminders,
        total=total,
        pending=pending,
        completed=completed
    )


@app.route("/add", methods=["GET", "POST"])
def add():

    if request.method == "POST":

        task = request.form["task"]
        reminder_date = request.form["date"]
        reminder_time = request.form["time"]
        category = request.form["category"]
        priority = request.form["priority"]
        repeat_type = request.form["repeat_type"]

        status = "Pending"

        conn = sqlite3.connect("reminders.db")
        cursor = conn.cursor()

        cursor.execute("""
        INSERT INTO reminders
        (
            task,
            reminder_date,
            reminder_time,
            category,
            priority,
            status,
            repeat_type
        )
        VALUES (?,?,?,?,?,?,?)
        """,
        (
            task,
            reminder_date,
            reminder_time,
            category,
            priority,
            status,
            repeat_type
        ))

        conn.commit()
        conn.close()

        return redirect("/")

    return render_template("add.html")


@app.route("/complete/<int:id>")
def complete(id):

    conn = sqlite3.connect("reminders.db")
    cursor = conn.cursor()

    cursor.execute(
        "SELECT reminder_date, repeat_type FROM reminders WHERE id=?",
        (id,)
    )

    reminder = cursor.fetchone()

    reminder_date = reminder[0]
    repeat_type = reminder[1]

    from datetime import datetime, timedelta

    if repeat_type == "Daily":

        new_date = (
            datetime.strptime(reminder_date, "%Y-%m-%d")
            + timedelta(days=1)
        ).strftime("%Y-%m-%d")

        cursor.execute(
            """
            UPDATE reminders
            SET reminder_date=?,
                status='Pending'
            WHERE id=?
            """,
            (new_date, id)
        )

    elif repeat_type == "Weekly":

        new_date = (
            datetime.strptime(reminder_date, "%Y-%m-%d")
            + timedelta(days=7)
        ).strftime("%Y-%m-%d")

        cursor.execute(
            """
            UPDATE reminders
            SET reminder_date=?,
                status='Pending'
            WHERE id=?
            """,
            (new_date, id)
        )

    elif repeat_type == "Monthly":

        old_date = datetime.strptime(
            reminder_date,
            "%Y-%m-%d"
        )

        if old_date.month == 12:

            new_date = old_date.replace(
                year=old_date.year + 1,
                month=1
            )

        else:

            new_date = old_date.replace(
                month=old_date.month + 1
            )

        cursor.execute(
            """
            UPDATE reminders
            SET reminder_date=?,
                status='Pending'
            WHERE id=?
            """,
            (
                new_date.strftime("%Y-%m-%d"),
                id
            )
        )

    elif repeat_type == "Yearly":

        old_date = datetime.strptime(
            reminder_date,
            "%Y-%m-%d"
        )

        new_date = old_date.replace(
            year=old_date.year + 1
        )

        cursor.execute(
            """
            UPDATE reminders
            SET reminder_date=?,
                status='Pending'
            WHERE id=?
            """,
            (
                new_date.strftime("%Y-%m-%d"),
                id
            )
        )

    else:

        cursor.execute(
            """
            UPDATE reminders
            SET status='Completed'
            WHERE id=?
            """,
            (id,)
        )

    conn.commit()
    conn.close()

    return redirect("/")



@app.route("/delete/<int:id>")
def delete(id):

    conn = sqlite3.connect("reminders.db")
    cursor = conn.cursor()

    cursor.execute(
        "DELETE FROM reminders WHERE id=?",
        (id,)
    )

    conn.commit()
    conn.close()

    return redirect("/")

@app.route("/edit/<int:id>", methods=["GET", "POST"])
def edit(id):

    conn = sqlite3.connect("reminders.db")
    cursor = conn.cursor()

    if request.method == "POST":

        task = request.form["task"]
        reminder_date = request.form["date"]
        reminder_time = request.form["time"]
        category = request.form["category"]
        priority = request.form["priority"]
        repeat_type = request.form["repeat_type"]

        cursor.execute("""
        UPDATE reminders
        SET
        task=?,
        reminder_date=?,
        reminder_time=?,
        category=?,
        priority=?,
        repeat_type=?
        WHERE id=?
        """,
        (
            task,
            reminder_date,
            reminder_time,
            category,
            priority,
            repeat_type,
            id
        ))

        conn.commit()
        conn.close()

        return redirect("/")

    cursor.execute(
        "SELECT * FROM reminders WHERE id=?",
        (id,)
    )

    reminder = cursor.fetchone()

    conn.close()

    return render_template(
        "edit.html",
        reminder=reminder
    )
@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form["username"]
        password = request.form["password"]

        if username == USERNAME and password == PASSWORD:

            session["logged_in"] = True

            return redirect("/")

    return render_template("login.html")
@app.route("/logout")
def logout():

    session.clear()

    return redirect("/")
if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=True
    )
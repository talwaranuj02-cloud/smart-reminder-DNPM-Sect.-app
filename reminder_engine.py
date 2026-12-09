from database import get_connection, init_db
import time
from datetime import datetime, timedelta
from plyer import notification

init_db()
print("Reminder Engine Started...")

shown_reminders = set()

while True:

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
    SELECT *
    FROM reminders
    WHERE status='Pending'
    """)

    reminders = cursor.fetchall()

    current_date = datetime.now().strftime("%Y-%m-%d")
    current_time = datetime.now().strftime("%H:%M")

    for reminder in reminders:

        reminder_id = reminder[0]
        task = reminder[1]
        reminder_date = reminder[2]
        reminder_time = reminder[3]
        category = reminder[4]
        priority = reminder[5]
        status = reminder[6]
        repeat_type = reminder[7]

        unique_key = f"{reminder_id}_{current_date}_{current_time}"

        if (
            reminder_date == current_date
            and reminder_time == current_time
            and unique_key not in shown_reminders
        ):

            notification.notify(
                title=f"🔔 {priority} PRIORITY",
                message=task,
                timeout=15
            )

            print(f"Reminder Sent: {task}")

            shown_reminders.add(unique_key)

            if repeat_type == "Daily":

                new_date = (
                    datetime.strptime(
                        reminder_date,
                        "%Y-%m-%d"
                    )
                    + timedelta(days=1)
                ).strftime("%Y-%m-%d")

                cursor.execute(
                    """
                    UPDATE reminders
                    SET reminder_date=?
                    WHERE id=?
                    """,
                    (new_date, reminder_id)
                )

            elif repeat_type == "Weekly":

                new_date = (
                    datetime.strptime(
                        reminder_date,
                        "%Y-%m-%d"
                    )
                    + timedelta(days=7)
                ).strftime("%Y-%m-%d")

                cursor.execute(
                    """
                    UPDATE reminders
                    SET reminder_date=?
                    WHERE id=?
                    """,
                    (new_date, reminder_id)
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
                    SET reminder_date=?
                    WHERE id=?
                    """,
                    (
                        new_date.strftime("%Y-%m-%d"),
                        reminder_id
                    )
                )

            elif repeat_type == "None":

                cursor.execute(
                    """
                    UPDATE reminders
                    SET status='Completed'
                    WHERE id=?
                    """,
                    (reminder_id,)
                )

            conn.commit()

    conn.close()

    time.sleep(30)

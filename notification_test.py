from plyer import notification

notification.notify(
    title="Reminder Test",
    message="Hello Anuj! Windows notification is working.",
    timeout=10
)

print("Notification Sent Successfully")
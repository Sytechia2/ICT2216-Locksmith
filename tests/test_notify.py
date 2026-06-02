from app.services import notify


def test_send_email_returns_thread_immediately(monkeypatch):
    calls = []

    def fake_send(to, subject, body, sender=None):
        calls.append((to, subject, body, sender))

    monkeypatch.setattr(notify, "_send_email_sync", fake_send)

    thread = notify.send_email("user@example.com", "Subject", "Body")
    thread.join(timeout=1)

    assert not thread.is_alive()
    assert calls == [("user@example.com", "Subject", "Body", None)]


def test_notification_failures_do_not_escape(monkeypatch):
    def failing_send(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(notify, "_send_telegram_sync", failing_send)

    thread = notify.send_telegram("chat-1", "message")
    thread.join(timeout=1)

    assert not thread.is_alive()

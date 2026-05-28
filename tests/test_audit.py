from app.extensions import db
from app.models import AuditLog
from app.services.audit import REDACTED, audit_log, redact_sensitive


def test_audit_log_creates_row(app):
    with app.app_context():
        entry = audit_log(
            actor_id=None,
            action="user.login.failed",
            target_type="user",
            target_id=None,
            source_ip="127.0.0.1",
            details={"reason": "bad password"},
        )

        persisted = db.session.get(AuditLog, entry.id)

        assert persisted is not None
        assert persisted.action == "user.login.failed"
        assert persisted.details == {"reason": "bad password"}


def test_redact_sensitive_removes_secret_fields_and_card_like_values():
    details = {
        "password": "plaintext",
        "nested": {
            "reset_token": "abc123",
            "message": "card 4111 1111 1111 1111 cvv 123",
        },
        "items": [{"session_id": "full-session-id"}],
    }

    redacted = redact_sensitive(details)

    assert redacted["password"] == REDACTED
    assert redacted["nested"]["reset_token"] == REDACTED
    assert REDACTED in redacted["nested"]["message"]
    assert redacted["items"][0]["session_id"] == REDACTED

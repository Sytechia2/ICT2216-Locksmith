from app.extensions import db
from app.models import AuditLog
from app.services import audit as audit_module
from app.services.audit import REDACTED, audit_log, redact_sensitive


def test_audit_service_is_append_only_at_application_layer(app):
    """SR-06: the audit service exposes creation only — no update/delete path.

    The DB-grant control (SR-22) is the backstop; this guards the application
    layer so no future helper quietly mutates or removes log entries.
    """
    public = {name for name in dir(audit_module) if not name.startswith("_")}
    forbidden = {
        name
        for name in public
        if any(token in name.lower() for token in ("update", "delete", "remove", "edit", "purge"))
    }
    assert not forbidden, f"audit service must be append-only, found: {forbidden}"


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

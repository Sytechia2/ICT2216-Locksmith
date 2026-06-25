import re
from collections.abc import Mapping
from typing import Any

from ..extensions import db
from ..models import AuditLog

SENSITIVE_KEYS = {
    "card_number",
    "cvv",
    "password",
    "password_hash",
    "secret",
    "session",
    "session_id",
    "session_token",
    "token",
}

CARD_NUMBER_PATTERN = re.compile(r"(?<![A-Za-z0-9-])(?:\d[ -]?){13,19}(?![A-Za-z0-9-])")
CVV_PATTERN = re.compile(r"(?i)\b(?:cvv|cvc|security code)\b\s*[:=]?\s*\d{3,4}\b")
REDACTED = "[REDACTED]"


def audit_log(actor_id, action, target_type, target_id, source_ip, details=None, user_agent=None):
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        source_ip=source_ip,
        user_agent=user_agent,
        details=redact_sensitive(details),
    )
    db.session.add(entry)
    db.session.commit()
    return entry


def redact_sensitive(value: Any):
    if value is None:
        return None

    if isinstance(value, Mapping):
        return {
            key: REDACTED if _is_sensitive_key(key) else redact_sensitive(item)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]

    if isinstance(value, tuple):
        return [redact_sensitive(item) for item in value]

    if isinstance(value, str):
        return _redact_sensitive_text(value)

    return value


def _is_sensitive_key(key):
    normalized = str(key).lower().replace("-", "_")
    return normalized in SENSITIVE_KEYS or normalized.endswith("_token") or normalized.endswith("_password")


def _redact_sensitive_text(value):
    redacted = CVV_PATTERN.sub(REDACTED, value)
    return CARD_NUMBER_PATTERN.sub(REDACTED, redacted)

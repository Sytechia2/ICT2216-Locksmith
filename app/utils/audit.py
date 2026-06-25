import json
import logging
from datetime import datetime, timezone

_audit = logging.getLogger('audit')

def log_audit(event: str, actor: str, ip: str, details: dict = None) -> None:
    _audit.info(json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event":     event,
        "actor":     actor,
        "ip":        ip,
        "details":   details or {}
    }))

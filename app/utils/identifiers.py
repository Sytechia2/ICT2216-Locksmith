"""Small identifier helpers shared across blueprints."""
from uuid import UUID


def is_uuid(value) -> bool:
    """True if ``value`` is a well-formed UUID string."""
    try:
        UUID(value)
    except (ValueError, TypeError, AttributeError):
        return False
    return True

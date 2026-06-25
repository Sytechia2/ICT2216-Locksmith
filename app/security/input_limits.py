"""Centralised server-side input limits.

Free-text and numeric fields accepted outside the WTForms layer (raw
``request.form`` / JSON payloads) are bounded here so every entry point
enforces the same documented type/length/range rules. WTForms-backed fields
declare their own validators in :mod:`app.forms`; this module covers the rest.

Keeping the limits in one place gives a single, reviewable source of truth for
the input-validation contract rather than scattering magic numbers across the
blueprints.
"""

# --- Free-text length caps (characters) -----------------------------------
BOOKING_SERVICE_TYPE_MAX = 80      # matches the Booking.service_type column
BOOKING_ADDRESS_MAX = 255          # consistent with the profile address rule
BOOKING_LOCK_SPEC_MAX = 1000
INVENTORY_NOTES_MAX = 1000
REVIEW_BODY_MAX = 2000             # matches the ReviewForm.body validator

# --- Numeric ranges --------------------------------------------------------
INVENTORY_ADJUST_ABS_MAX = 1_000_000   # absolute value of a stock delta
INVENTORY_REQUEST_QTY_MAX = 10_000     # quantity per requested line item


def too_long(value, max_length):
    """Return True when ``value`` is a string longer than ``max_length``."""
    return value is not None and len(value) > max_length


def parse_bounded_int(raw, *, minimum, maximum):
    """Parse ``raw`` as an int within ``[minimum, maximum]``.

    Returns ``None`` when the value is missing, not an integer, or out of
    range so callers can reject it explicitly instead of trusting the input.
    """
    try:
        parsed = int(raw)
    except (TypeError, ValueError):
        return None
    if parsed < minimum or parsed > maximum:
        return None
    return parsed

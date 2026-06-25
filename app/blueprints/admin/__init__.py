"""Admin blueprint.

Split into focused route modules (users, catalogue, bookings, inventory,
reviews) that all attach to the single ``admin_bp`` defined here. Shared helpers
live in :mod:`._helpers`. URL prefix and endpoint names are unchanged.
"""
from flask import Blueprint

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

# Import route modules for their side effect of registering handlers on
# admin_bp. Imported last so each module can `from . import admin_bp`.
from . import bookings, catalog, inventory, reviews, tickets, users, audit_log, reports  # noqa: E402,F401

__all__ = ["admin_bp"]

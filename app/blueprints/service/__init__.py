"""Service blueprint.

Split into focused route modules (customer bookings, technician jobs, inventory
requests, job photos, emergency lockout, schedule) that all attach to the single
``service_bp`` defined here. Shared helpers live in :mod:`._helpers`. URL prefix
and endpoint names are unchanged.

``UPLOAD_DIR`` lives here (the package namespace) because the photo routes and
tests reference ``app.blueprints.service.UPLOAD_DIR``; the photo code reads it
dynamically so tests can monkeypatch it.
"""
import os

from flask import Blueprint

service_bp = Blueprint("service", __name__, url_prefix="/service")

# Directory path entirely outside the application source tree.
BASE_DIR = os.path.abspath(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
UPLOAD_DIR = os.path.join(BASE_DIR, "instance", "job_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


# Import route modules for their side effect of registering handlers on
# service_bp, then re-export the public helper used by other blueprints/tests.
from . import bookings, emergency, inventory, jobs, photos  # noqa: E402,F401
from ._helpers import activate_emergency_booking  # noqa: E402,F401

__all__ = ["service_bp", "activate_emergency_booking", "UPLOAD_DIR"]

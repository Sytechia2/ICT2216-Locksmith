"""Shared constants and helpers for the service route modules."""
import os
from datetime import datetime, timedelta, timezone

from flask import abort, request, session

from app.extensions import db
from app.models import Booking, Job
from app.models.user import User
from app.services import audit_log
from app.services.image_uploads import save_reencoded_image
from app.utils.telegram import escape_markdown, send_telegram_alert

ACTIVE_JOB_STATUSES = ("assigned", "in_progress")
BOOKING_RATE_LIMIT_PER_DAY = 10
MIN_BOOKING_NOTICE = timedelta(days=1)
DEFAULT_SERVICE_TYPES = (
    "Lockout Assistance",
    "Lock Replacement",
    "Lock Installation",
    "Lock Repair",
    "Lock Rekeying",
    "Deadbolt Installation",
    "Smart Lock Installation",
    "Key Duplication",
    "Car Lockout",
    "Safe Opening",
    "Master Key System Setup",
    "Access Control Installation",
)


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _technician_may_view_address(job: Job, user: User) -> bool:
    """SR-12 context-gate: a Technician may see a Customer's address and lock
    specification only for a job assigned to them while it is active
    (assigned / in_progress). Admins may always view for oversight."""
    if user.role == "Admin":
        return True
    return job.technician_id == user.id and job.status in ACTIVE_JOB_STATUSES


def _ensure_emergency_pool_user():
    pool_user = User.query.filter_by(username="emergency_pool").first()
    if not pool_user:
        pool_user = User(
            username="emergency_pool",
            email="emergency_pool@locksmith.internal",
            role="Technician",
            is_active=True,
            is_verified=True
        )
        pool_user.set_password(os.urandom(32).hex())  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; input is cryptographically random, not user-supplied
        db.session.add(pool_user)
        db.session.flush()
    return pool_user


def _save_job_photo(uploaded_file):
    # Read UPLOAD_DIR from the package namespace at call time so tests can
    # monkeypatch app.blueprints.service.UPLOAD_DIR.
    from app.blueprints import service as service_pkg

    return save_reencoded_image(uploaded_file, service_pkg.UPLOAD_DIR)


def _get_technician_active_job_or_404(job_id):
    try:
        from uuid import UUID

        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.get(Job, job_id)
    if job is None or job.technician_id != session["user_id"]:
        abort(404)
    if job.status not in ACTIVE_JOB_STATUSES:
        abort(400)
    return job


def activate_emergency_booking(booking_id):
    booking = db.session.get(Booking, booking_id)
    if not booking or booking.status != "pending_payment":
        return False

    booking.status = "urgent"
    pool_user = _ensure_emergency_pool_user()

    assigned_job = Job(
        booking_id=booking.id,
        technician_id=pool_user.id,
        status="assigned"
    )
    db.session.add(assigned_job)
    db.session.commit()

    customer_user = db.session.get(User, booking.customer_id)
    customer_username = customer_user.username if customer_user else "Unknown"

    raw_message = (
        f"URGENT EMERGENCY LOCKOUT REQUEST DISPATCHED\n\n"
        f"Booking ID: {booking.id}\n"
        f"Customer ID Reference: {customer_username}\n\n"
        f"Deposit Payment status: Paid verified ($5.00)\n\n"
        f"Log into the corporate portal to securely view tracking addresses."
    )

    audit_log(
        actor_id=booking.customer_id,
        action="EMERGENCY_DISPATCH_ACTIVATED",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr if request else "127.0.0.1",
        user_agent=request.user_agent.string if request else "System/Internal",
        details={
            "service_type": booking.service_type,
            "status": booking.status,
            "assigned_job_id": assigned_job.id,
            "technician_pool_id": pool_user.id
        }
    )
    db.session.commit()

    escaped_message = escape_markdown(raw_message)
    send_telegram_alert(escaped_message)
    return True

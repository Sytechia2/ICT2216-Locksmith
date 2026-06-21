"""Shared constants and helpers for the admin route modules."""
from datetime import datetime, timedelta, timezone

import pyotp
from flask import abort, flash, redirect, request, session, url_for

from app.extensions import db
from app.models import InventoryRequest, Product, Review, ServiceOffering
from app.models.service import JobCancellationRequest
from app.models.user import User
from app.services import audit_log
from app.utils.identifiers import is_uuid

STAFF_ROLES = {"Technician", "Admin"}

# Sensitive admin actions require step-up TOTP. Rate-limit them to blunt
# brute-forcing of the 6-digit re-auth code (the limiter has no global default).
_SENSITIVE_LIMIT = "10 per 15 minutes"


def _current_admin() -> User | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _consume_totp_counter(totp: "pyotp.TOTP", token: str) -> int | None:
    """Return the time-step counter the token matches within the ±1 window.

    Prefers the newest matching step. Returns None if the token matches no step.
    """
    now = datetime.now(timezone.utc)
    for offset in (1, 0, -1):
        at = now + timedelta(seconds=offset * totp.interval)
        if totp.at(at) == token:
            return totp.timecode(at)
    return None


def _verify_admin_totp(action: str, target_type: str, target_id: str | None) -> bool:
    admin = _current_admin()
    token = request.form.get("token", "", type=str).strip()

    if admin and admin.totp_enabled and admin.totp_secret and token:
        totp = pyotp.TOTP(admin.totp_secret)
        if totp.verify(token, valid_window=1):
            counter = _consume_totp_counter(totp, token)
            # Single use: reject a code whose step was already consumed, so an
            # intercepted/reused code cannot authorise a second action.
            if counter is not None and (
                admin.last_totp_counter is None or counter > admin.last_totp_counter
            ):
                admin.last_totp_counter = counter
                db.session.commit()
                return True

    audit_log(
        actor_id=session.get("user_id"),
        action=f"{action}.reauth_failed",
        target_type=target_type,
        target_id=target_id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"reason": "invalid_totp"},
    )
    flash("Enter a valid authentication code to continue.")
    return False


def _audit_admin_action(action: str, target_type: str, target_id: str | None, details: dict):
    return audit_log(
        actor_id=session.get("user_id"),
        action=action,
        target_type=target_type,
        target_id=target_id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details=details,
    )


def _get_user_or_404(user_id: str) -> User:
    if not is_uuid(user_id):
        abort(404)
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    return user


def _get_product_or_404(product_id: str) -> Product:
    if not is_uuid(product_id):
        abort(404)
    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)
    return product


def _get_service_or_404(service_id: str) -> ServiceOffering:
    if not is_uuid(service_id):
        abort(404)
    service = db.session.get(ServiceOffering, service_id)
    if service is None:
        abort(404)
    return service


def _get_inventory_request_or_404(request_id: str) -> InventoryRequest:
    if not is_uuid(request_id):
        abort(404)
    inventory_request = db.session.get(InventoryRequest, request_id)
    if inventory_request is None:
        abort(404)
    return inventory_request


def _get_job_cancellation_request_or_404(request_id: str) -> JobCancellationRequest:
    if not is_uuid(request_id):
        abort(404)
    cancellation_request = db.session.get(JobCancellationRequest, request_id)
    if cancellation_request is None:
        abort(404)
    return cancellation_request


def _get_review_or_404(review_id: str) -> Review:
    if not is_uuid(review_id):
        abort(404)
    review = db.session.get(Review, review_id)
    if review is None:
        abort(404)
    return review


def _account_redirect(user: User):
    """Send suspend/reactivate actions back to the page they came from."""
    return redirect(url_for("admin.staff" if user.is_staff else "admin.customers"))

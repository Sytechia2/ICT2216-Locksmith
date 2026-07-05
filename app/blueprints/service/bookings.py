"""Customer-facing booking management: listing, creation, cancellation, and
rescheduling (HTML form + JSON API)."""
from datetime import datetime, timezone
from uuid import UUID

from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from sqlalchemy import func, select

from app.extensions import db
from app.models import Booking, Job, ServiceOffering
from app.models.user import User
from app.security.decorators import role_required
from app.security.input_limits import (
    BOOKING_ADDRESS_MAX,
    BOOKING_LOCK_SPEC_MAX,
    BOOKING_SERVICE_TYPE_MAX,
    too_long,
)
from app.services import audit_log
from app.services.availability import auto_allocate_technician_for

from . import service_bp
from ._helpers import (
    BOOKING_RATE_LIMIT_PER_DAY,
    DEFAULT_SERVICE_TYPES,
    MIN_BOOKING_NOTICE,
    _current_user,
)


def _booking_to_dict(booking: Booking) -> dict:
    assigned_job_id = booking.job.id if booking.job else None
    return {
        "id": booking.id,
        "customer_id": booking.customer_id,
        "service_type": booking.service_type,
        "scheduled_at": booking.scheduled_at.isoformat() if booking.scheduled_at else None,
        "status": booking.status,
        "customer_address": booking.customer_address,
        "lock_specification": booking.lock_specification,
        "assigned_job_id": assigned_job_id,
        "cancelled_at": booking.cancelled_at.isoformat() if booking.cancelled_at else None,
        "created_at": booking.created_at.isoformat() if booking.created_at else None,
        "updated_at": booking.updated_at.isoformat() if booking.updated_at else None,
    }


def _get_booking_or_404(booking_id: str, user: User) -> Booking:
    try:
        UUID(booking_id)
    except ValueError:
        abort(404)

    booking = Booking.query.filter_by(
        id=booking_id,
        customer_id=user.id,
    ).first()
    if booking is None:
        abort(404)
    return booking


def _parse_iso_datetime(value: str):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def _minimum_booking_datetime():
    return datetime.now(timezone.utc) + MIN_BOOKING_NOTICE


def _minimum_booking_datetime_local():
    return _minimum_booking_datetime().replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M")


def _has_minimum_booking_notice(scheduled_at):
    if scheduled_at is None:
        return False
    return scheduled_at.astimezone(timezone.utc) >= _minimum_booking_datetime()


def _booking_is_customer_editable(booking: Booking) -> bool:
    if booking.status == "pending":
        return True
    if booking.status != "confirmed":
        return False
    return booking.job is None or booking.job.status == "assigned"


def _sync_booking_assignment(booking: Booking):
    assigned_technician = auto_allocate_technician_for(
        booking.scheduled_at,
        exclude_booking_id=booking.id,
    )
    current_job = booking.job

    if assigned_technician is None:
        booking.status = "pending"
        if current_job is not None:
            db.session.delete(current_job)
        return None

    booking.status = "confirmed"
    if current_job is None:
        db.session.add(
            Job(
                booking_id=booking.id,
                technician_id=assigned_technician.id,
                status="assigned",
            )
        )
    else:
        current_job.technician_id = assigned_technician.id
        current_job.status = "assigned"
        current_job.started_at = None
        current_job.completed_at = None

    return assigned_technician


@service_bp.get("")
@service_bp.get("/")
@role_required("Customer")
def index():
    user = _current_user()
    if not user:
        abort(401)

    try:
        current_page = int(request.args.get('page', 1))
    except (ValueError, TypeError):
        current_page = 1

    per_page = 10

    # 1. Base query and total page window threshold math
    stmt_base = select(Booking).where(Booking.customer_id == user.id).order_by(Booking.created_at.desc())
    total_bookings = db.session.scalar(select(func.count()).select_from(stmt_base.subquery())) or 0
    total_pages = max(1, (total_bookings + per_page - 1) // per_page)

    # 2. Compute a sliding window of up to 5 page numbers max
    start_page = max(1, current_page - 2)
    end_page = min(total_pages, start_page + 4)
    if end_page - start_page < 4:
        start_page = max(1, end_page - 4)
    page_range = list(range(start_page, end_page + 1))

    # 3. Slice dataset records
    stmt_sliced = stmt_base.offset((current_page - 1) * per_page).limit(per_page)
    bookings = db.session.scalars(stmt_sliced).all()
    service_offerings = db.session.scalars(
        select(ServiceOffering)
        .where(ServiceOffering.is_active.is_(True))
        .order_by(ServiceOffering.name.asc())
    ).all()

    return render_template(
        "service/bookings.html",
        title="Services",
        bookings=bookings,
        service_offerings=service_offerings,
        default_service_types=DEFAULT_SERVICE_TYPES,
        current_page=current_page,
        total_pages=total_pages,
        total_bookings=total_bookings,
        page_range=page_range,
        min_booking_datetime=_minimum_booking_datetime_local()
    )


@service_bp.get("/bookings")
@role_required("Customer")
def list_bookings():
    user = _current_user()
    if not user:
        abort(401)

    bookings = Booking.query.filter_by(customer_id=user.id).order_by(Booking.created_at.desc()).all()
    return jsonify([_booking_to_dict(b) for b in bookings])


@service_bp.post("/bookings")
@role_required("Customer")
def create_booking():
    user = _current_user()
    if not user:
        abort(401)

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    existing_bookings = Booking.query.filter(
        Booking.customer_id == user.id,
        Booking.created_at >= today_start,
    ).count()
    if existing_bookings >= BOOKING_RATE_LIMIT_PER_DAY:
        return jsonify({"error": "Booking rate limit exceeded"}), 429

    payload = request.get_json(silent=True) or request.form

    service_type = payload.get("service_type")
    scheduled_at = _parse_iso_datetime(payload.get("scheduled_at"))
    customer_address = payload.get("customer_address")
    lock_specification = payload.get("lock_specification")

    if not service_type or not scheduled_at or not customer_address:
        if request.form:
            flash("Service type, scheduled date/time, and address are required.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "service_type, scheduled_at, and customer_address are required"}), 400

    # Bound the free-text inputs server-side. These arrive as raw form/JSON
    # (no WTForms layer), so the length contract is enforced here.
    if (
        too_long(service_type, BOOKING_SERVICE_TYPE_MAX)
        or too_long(customer_address, BOOKING_ADDRESS_MAX)
        or too_long(lock_specification, BOOKING_LOCK_SPEC_MAX)
    ):
        if request.form:
            flash("One or more fields exceed the maximum allowed length.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "One or more fields exceed the maximum allowed length"}), 400

    if not _has_minimum_booking_notice(scheduled_at):
        if request.form:
            flash("Bookings must be made at least 1 day in advance.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "Bookings must be made at least 1 day in advance"}), 400

    booking = Booking(
        customer_id=user.id,
        service_type=service_type,
        scheduled_at=scheduled_at,
        customer_address=customer_address,
        lock_specification=lock_specification,
        status="pending",
    )
    db.session.add(booking)
    db.session.flush()
    assigned_technician = _sync_booking_assignment(booking)
    db.session.commit()

    audit_log(
        actor_id=user.id,
        action="BOOKING_CREATED",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "service_type": booking.service_type,
            "scheduled_at": booking.scheduled_at.isoformat(),
            "status": booking.status,
        },
    )
    if assigned_technician is not None:
        audit_log(
            actor_id=user.id,
            action="BOOKING_AUTO_ASSIGNED",
            target_type="booking",
            target_id=booking.id,
            source_ip=request.remote_addr,
            user_agent=request.user_agent.string,
            details={
                "technician_id": assigned_technician.id,
                "scheduled_at": booking.scheduled_at.isoformat(),
                "status": booking.status,
            },
        )

    if request.form:
        flash("Booking created successfully.")
        return redirect(url_for("service.index"))

    return jsonify(_booking_to_dict(booking)), 201


@service_bp.post("/bookings/<booking_id>/cancel")
@role_required("Customer")
def cancel_booking(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_404(booking_id, user)
    if not _booking_is_customer_editable(booking):
        if request.form:
            flash("Only bookings that have not started can be cancelled.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "Only bookings that have not started can be cancelled"}), 400

    if booking.job is not None:
        db.session.delete(booking.job)
    booking.status = "cancelled"
    booking.cancelled_at = datetime.now(timezone.utc)
    db.session.commit()

    audit_log(
        actor_id=user.id,
        action="BOOKING_CANCELLED",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "service_type": booking.service_type,
            "scheduled_at": booking.scheduled_at.isoformat() if booking.scheduled_at else None,
            "status": booking.status,
        },
    )

    if request.form:
        flash("Booking cancelled.")
        return redirect(url_for("service.index"))

    return jsonify(_booking_to_dict(booking))


@service_bp.get("/bookings/<booking_id>/edit")
@role_required("Customer")
def edit_booking(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_404(booking_id, user)
    return render_template(
        "service/reschedule.html",
        title="Reschedule Booking",
        booking=booking,
        min_booking_datetime=_minimum_booking_datetime_local(),
    )


@service_bp.post("/bookings/<booking_id>/reschedule")
@role_required("Customer")
def reschedule_booking_form(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_404(booking_id, user)
    if not _booking_is_customer_editable(booking):
        flash("Only bookings that have not started can be rescheduled.")
        return redirect(url_for("service.index"))

    payload = request.form or request.get_json(silent=True) or {}
    scheduled_at = _parse_iso_datetime(payload.get("scheduled_at"))
    customer_address = payload.get("customer_address")

    if not scheduled_at and not customer_address:
        flash("Scheduled date/time or new address is required to reschedule.")
        return redirect(url_for("service.edit_booking", booking_id=booking.id))

    if too_long(customer_address, BOOKING_ADDRESS_MAX):
        flash("Address exceeds the maximum allowed length.")
        return redirect(url_for("service.edit_booking", booking_id=booking.id))

    if scheduled_at:
        if not _has_minimum_booking_notice(scheduled_at):
            flash("Bookings must be made at least 1 day in advance.")
            return redirect(url_for("service.edit_booking", booking_id=booking.id))
        booking.scheduled_at = scheduled_at
    if customer_address:
        booking.customer_address = customer_address

    assigned_technician = _sync_booking_assignment(booking)
    db.session.commit()

    audit_log(
        actor_id=user.id,
        action="BOOKING_RESCHEDULED",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "scheduled_at": booking.scheduled_at.isoformat(),
            "customer_address": booking.customer_address,
            "status": booking.status,
            "technician_id": assigned_technician.id if assigned_technician else None,
        },
    )

    flash("Booking rescheduled.")
    return redirect(url_for("service.index"))


@service_bp.patch("/bookings/<booking_id>/reschedule")
@role_required("Customer")
def reschedule_booking(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_404(booking_id, user)
    if not _booking_is_customer_editable(booking):
        return jsonify({"error": "Only bookings that have not started can be rescheduled"}), 400

    payload = request.get_json(silent=True) or {}
    scheduled_at = _parse_iso_datetime(payload.get("scheduled_at"))
    customer_address = payload.get("customer_address")

    if not scheduled_at and not customer_address:
        return jsonify({"error": "scheduled_at or customer_address is required to reschedule"}), 400

    if scheduled_at:
        if not _has_minimum_booking_notice(scheduled_at):
            return jsonify({"error": "Bookings must be made at least 1 day in advance"}), 400
        booking.scheduled_at = scheduled_at
    if customer_address:
        booking.customer_address = customer_address

    assigned_technician = _sync_booking_assignment(booking)
    db.session.commit()

    audit_log(
        actor_id=user.id,
        action="BOOKING_RESCHEDULED",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "scheduled_at": booking.scheduled_at.isoformat(),
            "customer_address": booking.customer_address,
            "status": booking.status,
            "technician_id": assigned_technician.id if assigned_technician else None,
        },
    )

    return jsonify(_booking_to_dict(booking))

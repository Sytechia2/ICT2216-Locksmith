from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import select, func

from ..extensions import db
from ..models import Booking, Job
from ..models.user import User
from ..security.decorators import login_required, role_required
from ..services import audit_log
from ..services.availability import auto_allocate_technician_for, available_technicians_for

from app.utils.telegram import send_telegram_alert, escape_markdown

service_bp = Blueprint("service", __name__, url_prefix="/service")

ACTIVE_JOB_STATUSES = ("assigned", "in_progress")
ALLOWED_STATUS_TRANSITIONS = {
    "assigned": {"in_progress", "cancelled"},
    "in_progress": {"completed", "cancelled"},
}
BOOKING_RATE_LIMIT_PER_DAY = 10


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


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


def _get_booking_or_403(booking_id: str, user: User) -> Booking:
    booking = db.session.get(Booking, booking_id)
    if booking is None:
        abort(404)
    if booking.customer_id != user.id:
        abort(403)
    return booking


def _get_owned_job_or_404(job_id: str) -> Job:
    try:
        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.scalar(
        select(Job)
        .where(Job.id == job_id)
        .where(Job.technician_id == session["user_id"])
    )
    if job is None:
        abort(404)

    return job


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


@service_bp.get("")
@service_bp.get("/")
@login_required
def index():
    user = _current_user()
    if not user:
        abort(401)

    bookings = Booking.query.filter_by(customer_id=user.id).order_by(Booking.created_at.desc()).all()
    return render_template("service/bookings.html", title="Bookings", bookings=bookings)


@service_bp.get("/bookings")
@login_required
def list_bookings():
    user = _current_user()
    if not user:
        abort(401)

    bookings = Booking.query.filter_by(customer_id=user.id).order_by(Booking.created_at.desc()).all()
    return jsonify([_booking_to_dict(b) for b in bookings])


@service_bp.post("/bookings")
@login_required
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

    payload = request.get_json(silent=True)
    if not payload:
        payload = request.form

    service_type = payload.get("service_type")
    scheduled_at = _parse_iso_datetime(payload.get("scheduled_at"))
    customer_address = payload.get("customer_address")
    lock_specification = payload.get("lock_specification")

    if not service_type or not scheduled_at or not customer_address:
        if request.form:
            flash("Service type, scheduled date/time, and address are required.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "service_type, scheduled_at, and customer_address are required"}), 400

    booking = Booking(
        customer_id=user.id,
        service_type=service_type,
        scheduled_at=scheduled_at,
        customer_address=customer_address,
        lock_specification=lock_specification,
        status="pending",
    )
    db.session.add(booking)
    assigned_technician = auto_allocate_technician_for(scheduled_at)
    assigned_job = None
    if assigned_technician is not None:
        booking.status = "confirmed"
        db.session.flush()
        assigned_job = Job(
            booking_id=booking.id,
            technician_id=assigned_technician.id,
            status="assigned",
        )
        db.session.add(assigned_job)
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

    if assigned_job is not None:
        audit_log(
            actor_id=user.id,
            action="BOOKING_AUTO_ASSIGNED",
            target_type="booking",
            target_id=booking.id,
            source_ip=request.remote_addr,
            user_agent=request.user_agent.string,
            details={
                "job_id": assigned_job.id,
                "booking_status": booking.status,
                "scheduled_at": booking.scheduled_at.isoformat(),
            },
        )

    if request.form:
        flash("Booking created successfully.")
        return redirect(url_for("service.index"))

    return jsonify(_booking_to_dict(booking)), 201


@service_bp.post("/bookings/<booking_id>/cancel")
@login_required
def cancel_booking(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_403(booking_id, user)
    if booking.status != "pending":
        if request.form:
            flash("Only pending bookings can be cancelled.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "Only pending bookings can be cancelled"}), 400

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
            "status": booking.status,
            "cancelled_at": booking.cancelled_at.isoformat(),
        },
    )

    if request.form:
        flash("Booking cancelled.")
        return redirect(url_for("service.index"))

    return jsonify(_booking_to_dict(booking))


@service_bp.get("/bookings/<booking_id>/edit")
@login_required
def edit_booking(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_403(booking_id, user)
    return render_template("service/reschedule.html", title="Reschedule Booking", booking=booking)


@service_bp.post("/bookings/<booking_id>/reschedule")
@login_required
def reschedule_booking_form(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_403(booking_id, user)
    if booking.status != "pending":
        flash("Only pending bookings can be rescheduled.")
        return redirect(url_for("service.index"))

    payload = request.form or request.get_json(silent=True) or {}
    scheduled_at = _parse_iso_datetime(payload.get("scheduled_at"))
    customer_address = payload.get("customer_address")

    if not scheduled_at and not customer_address:
        flash("Scheduled date/time or new address is required to reschedule.")
        return redirect(url_for("service.edit_booking", booking_id=booking.id))

    if scheduled_at:
        booking.scheduled_at = scheduled_at
    if customer_address:
        booking.customer_address = customer_address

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
        },
    )

    flash("Booking rescheduled.")
    return redirect(url_for("service.index"))


@service_bp.patch("/bookings/<booking_id>/reschedule")
@login_required
def reschedule_booking(booking_id):
    user = _current_user()
    if not user:
        abort(401)

    booking = _get_booking_or_403(booking_id, user)
    if booking.status != "pending":
        return jsonify({"error": "Only pending bookings can be rescheduled"}), 400

    payload = request.get_json(silent=True) or {}
    scheduled_at = _parse_iso_datetime(payload.get("scheduled_at"))
    customer_address = payload.get("customer_address")

    if not scheduled_at and not customer_address:
        return jsonify({"error": "scheduled_at or customer_address is required to reschedule"}), 400

    if scheduled_at:
        booking.scheduled_at = scheduled_at
    if customer_address:
        booking.customer_address = customer_address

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
        },
    )

    return jsonify(_booking_to_dict(booking))


@service_bp.get("/jobs")
@role_required("Technician")
def jobs():
    status = request.args.get("status", "", type=str).strip()

    stmt = (
        select(Job)
        .where(Job.technician_id == session["user_id"])
        .join(Job.booking)
        .order_by(Job.status.asc(), Booking.scheduled_at.asc())
    )

    if status:
        stmt = stmt.where(Job.status == status)
    else:
        stmt = stmt.where(Job.status.in_(ACTIVE_JOB_STATUSES))

    assigned_jobs = db.session.scalars(stmt).all()

    return render_template(
        "service/jobs.html",
        title="Technician Jobs",
        jobs=assigned_jobs,
        selected_status=status,
        active_statuses=ACTIVE_JOB_STATUSES,
    )


@service_bp.get("/jobs/<job_id>")
@role_required("Technician")
def job_detail(job_id):
    job = _get_owned_job_or_404(job_id)

    return render_template(
        "service/job_detail.html",
        title=f"Job {job.id}",
        job=job,
        allowed_next_statuses=sorted(ALLOWED_STATUS_TRANSITIONS.get(job.status, set())),
    )


@service_bp.post("/jobs/<job_id>/status")
@role_required("Technician")
def update_job_status(job_id):
    job = _get_owned_job_or_404(job_id)
    next_status = request.form.get("status", "", type=str).strip()
    allowed_next_statuses = ALLOWED_STATUS_TRANSITIONS.get(job.status, set())

    if next_status not in allowed_next_statuses:
        abort(400)

    previous_status = job.status
    now = datetime.now(timezone.utc)
    job.status = next_status

    if next_status == "in_progress" and job.started_at is None:
        job.started_at = now
    elif next_status == "completed":
        job.completed_at = now

    audit_log(
        actor_id=session["user_id"],
        action="job.status_updated",
        target_type="Job",
        target_id=job.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "booking_id": job.booking_id,
            "previous_status": previous_status,
            "new_status": next_status,
        },
    )
    db.session.commit()

    flash("Job status updated.")
    return redirect(url_for("service.job_detail", job_id=job.id))


# ==========================================
# W6-05: EMERGENCY LOCKOUT REQUEST 🚨
# ==========================================
@service_bp.post("/emergency-lockout")
@login_required
def emergency_lockout():
    user = _current_user()
    if not user:
        abort(401)

    now = datetime.now(timezone.utc)
    
    # Query your team's availability engine to count working technicians right now
    working_techs = available_technicians_for(now)
    working_tech_ids = [t.id for t in working_techs]

    if not working_tech_ids:
        standby_count = 0
    else:
        # Cross-reference busy technicians with an active job status assignment
        busy_tech_count = db.session.scalar(
            select(func.count(Job.technician_id.distinct()))
            .where(Job.technician_id.in_(working_tech_ids))
            .where(Job.status.in_(ACTIVE_JOB_STATUSES))
        ) or 0
        standby_count = max(0, len(working_tech_ids) - busy_tech_count)

    # Strict compliance: Block dispatch requests if capacity limit fails (FR-21)
    if standby_count < 3:
        if request.form:
            flash("Emergency capacity threshold reached. Please contact landline operations.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "Emergency dispatch capacity reached"}), 400

    payload = request.form or request.get_json(silent=True) or {}
    customer_address = payload.get("customer_address")
    lock_specification = payload.get("lock_specification", "Not Provided")

    if not customer_address:
        if request.form:
            flash("A verifiable address is required for emergency dispatch.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "customer_address is required"}), 400

    booking = Booking(
        customer_id=user.id,
        service_type="Emergency Lockout",
        scheduled_at=now,
        status="urgent",
        customer_address=customer_address,
        lock_specification=lock_specification,
    )
    db.session.add(booking)
    
    # Auto-allocate the emergency job card using your team's assignment function
    assigned_technician = auto_allocate_technician_for(now)
    if assigned_technician is not None:
        db.session.flush()
        assigned_job = Job(
            booking_id=booking.id,
            technician_id=assigned_technician.id,
            status="assigned",
        )
        db.session.add(assigned_job)
    db.session.commit()

    # Data Minimization Boundary Check: Never leak addresses or specification attributes over Telegram lines
    raw_message = (
        f"**URGENT EMERGENCY LOCKOUT REQUEST DISPATCHED**\n\n"
        f"**Booking ID:** {booking.id}\n"
        f"**Customer ID Reference:** {user.username}\n\n"
        f"Log into the corporate portal to securely view tracking addresses."
    )
    escaped_message = escape_markdown(raw_message)
    send_telegram_alert(escaped_message)

    audit_log(
        actor_id=user.id,
        action="EMERGENCY_DISPATCH",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr,
        details={
            "target_customer": user.username,
            "timestamp": now.isoformat()
        },
        user_agent=request.user_agent.string if request.user_agent else None
    )

    if request.form:
        flash("Emergency checkout confirmed. A dynamic dispatch order has been sent to a standby unit.")
        return redirect(url_for("service.index"))

    return jsonify(_booking_to_dict(booking)), 201
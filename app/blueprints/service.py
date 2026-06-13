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
        pool_user.set_password("SystemPoolSecurePass123!")
        db.session.add(pool_user)
        db.session.flush()
    return pool_user


def activate_emergency_booking(booking_id):
    """Called externally by the commerce checkout completion processor once payment is verified."""
    booking = db.session.get(Booking, booking_id)
    if not booking or booking.status != "pending_payment":
        return False

    # Upgrade the state tracking configuration
    booking.status = "urgent"
    pool_user = _ensure_emergency_pool_user()

    # Generate the job record card inside the open pool channel
    assigned_job = Job(
        booking_id=booking.id,
        technician_id=pool_user.id,
        status="assigned"
    )
    db.session.add(assigned_job)
    db.session.commit()

    # Broadcast secure notification channels
    customer_user = db.session.get(User, booking.customer_id)
    customer_username = customer_user.username if customer_user else "Unknown"

    raw_message = (
        f"URGENT EMERGENCY LOCKOUT REQUEST DISPATCHED\n\n"
        f"Booking ID: {booking.id}\n"
        f"Customer ID Reference: {customer_username}\n\n"
        f"Deposit Payment status: Paid verified ($5.00)\n\n"
        f"Log into the corporate portal to securely view tracking addresses."
    )
    escaped_message = escape_markdown(raw_message)
    send_telegram_alert(escaped_message)
    return True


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

    if request.form:
        flash("Booking cancelled.")
        return redirect(url_for("service.index"))

    return jsonify(_booking_to_dict(booking))


@service_bp.get("/jobs")
@role_required("Technician")
def jobs():
    status = request.args.get("status", "", type=str).strip()
    user_id = session["user_id"]
    pool_user = _ensure_emergency_pool_user()

    # Query items assigned directly to technician OR items in the pool that are verified as urgent (paid)
    stmt = (
        select(Job)
        .join(Job.booking)
        .where(
            db.or_(
                Job.technician_id == user_id,
                db.and_(
                    Job.technician_id == pool_user.id,
                    Booking.status == "urgent"
                )
            )
        )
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
    try:
        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)

    pool_user = _ensure_emergency_pool_user()

    if job.technician_id != session["user_id"] and job.technician_id != pool_user.id:
        abort(403)

    # Protect against accessing unactivated data instances
    if job.technician_id == pool_user.id and job.booking.status != "urgent":
        abort(403)

    return render_template("service/job_detail.html", title=f"Job {job.id}", job=job)


@service_bp.post("/jobs/<job_id>/claim")
@role_required("Technician")
def claim_job(job_id):
    try:
        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)

    pool_user = _ensure_emergency_pool_user()

    if job.technician_id != pool_user.id or job.booking.status != "urgent":
        flash("This emergency response ticket has already been claimed by another unit.")
        return redirect(url_for("service.jobs"))

    job.technician_id = session["user_id"]
    job.status = "in_progress"
    job.started_at = datetime.now(timezone.utc)
    db.session.commit()

    flash("Emergency dispatch claimed successfully. Proceed to destination.")
    return redirect(url_for("service.job_detail", job_id=job.id))


@service_bp.post("/jobs/<job_id>/status")
@role_required("Technician")
def update_job_status(job_id):
    try:
        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.get(Job, job_id)
    if job is None or job.technician_id != session["user_id"]:
        abort(403)

    status_action = request.form.get("status", "", type=str).strip()
    now = datetime.now(timezone.utc)
    previous_status = job.status

    if job.status == "assigned":
        if status_action == "accept":
            job.status = "in_progress"
            job.started_at = now
            flash("Job assignment accepted.")
        else:
            abort(400)

    elif job.status == "in_progress":
        if status_action == "completed":
            job.status = "completed"
            job.completed_at = now
            flash("Job completion verified.")
        else:
            abort(400)
    else:
        abort(400)

    db.session.commit()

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
            "new_status": job.status
        },
    )
    return redirect(url_for("service.jobs"))


@service_bp.post("/emergency-lockout")
@login_required
def emergency_lockout():
    user = _current_user()
    if not user:
        abort(401)

    now = datetime.now(timezone.utc)
    working_techs = available_technicians_for(now)
    working_tech_ids = [t.id for t in working_techs]

    if not working_tech_ids:
        standby_count = 0
    else:
        busy_tech_count = db.session.scalar(
            select(func.count(Job.technician_id.distinct()))
            .where(Job.technician_id.in_(working_tech_ids))
            .where(Job.status.in_(ACTIVE_JOB_STATUSES))
        ) or 0
        standby_count = max(0, len(working_tech_ids) - busy_tech_count)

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

    # Create the record in a custom hold status pending financial authorization
    booking = Booking(
        customer_id=user.id,
        service_type="Emergency Lockout",
        scheduled_at=now,
        status="pending_payment",
        customer_address=customer_address,
        lock_specification=lock_specification,
    )
    db.session.add(booking)
    db.session.commit()

    # Inject the order entry into the active session checkout cart system
    session["pending_emergency_booking_id"] = str(booking.id)
    
    # Initialize cart tracking list if not present
    if "cart" not in session:
        session["cart"] = {}
        
    session["cart"]["emergency_deposit"] = {
        "name": "Emergency Lockout Priority Dispatch Fee",
        "price": 5.00,
        "quantity": 1,
        "booking_id": str(booking.id)
    }
    session.modified = True

    flash("Emergency dispatch deposit fee added to your checkout session. Complete payment to alert operators.")
    
    # Reroute directly into your application's unified e-commerce layout
    return redirect(url_for("commerce.cart") if "commerce" in session else "/cart")
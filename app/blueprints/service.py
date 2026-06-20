import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for, send_from_directory, current_app
from sqlalchemy import select, func, text

from ..extensions import db
from ..models import Booking, InventoryRequest, InventoryRequestItem, Job, JobCancellationRequest, JobLog, Product, ServiceOffering
from ..models.user import User
from ..security.decorators import login_required, role_required
from ..services import audit_log
from ..services.availability import auto_allocate_technician_for, available_technicians_for
from ..services.image_uploads import save_reencoded_image

from app.utils.telegram import send_telegram_alert, escape_markdown

service_bp = Blueprint("service", __name__, url_prefix="/service")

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
# Directory path entirely outside the application source tree
BASE_DIR = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
UPLOAD_DIR = os.path.join(BASE_DIR, "instance", "job_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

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


def _technician_may_view_address(job: Job, user: User) -> bool:
    """SR-12 context-gate: a Technician may see a Customer's address and lock
    specification only for a job assigned to them while it is active
    (assigned / in_progress). Admins may always view for oversight."""
    if user.role == "Admin":
        return True
    return job.technician_id == user.id and job.status in ACTIVE_JOB_STATUSES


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
        pool_user.set_password(os.urandom(32).hex())
        db.session.add(pool_user)
        db.session.flush()
    return pool_user


def _save_job_photo(uploaded_file):
    return save_reencoded_image(uploaded_file, UPLOAD_DIR)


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


@service_bp.before_app_request
def initialize_service_dependencies():
    """Initializes blueprint-level dependencies that require an app context."""
    global UPLOAD_DIR
    if UPLOAD_DIR is None:
        UPLOAD_DIR = os.path.join(current_app.instance_path, "uploads")
        os.makedirs(UPLOAD_DIR, exist_ok=True)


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

    booking = _get_booking_or_403(booking_id, user)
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

    booking = _get_booking_or_403(booking_id, user)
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

    booking = _get_booking_or_403(booking_id, user)
    if not _booking_is_customer_editable(booking):
        flash("Only bookings that have not started can be rescheduled.")
        return redirect(url_for("service.index"))

    payload = request.form or request.get_json(silent=True) or {}
    scheduled_at = _parse_iso_datetime(payload.get("scheduled_at"))
    customer_address = payload.get("customer_address")

    if not scheduled_at and not customer_address:
        flash("Scheduled date/time or new address is required to reschedule.")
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

    booking = _get_booking_or_403(booking_id, user)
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


@service_bp.get("/jobs")
@role_required("Technician")
def jobs():
    status = request.args.get("status", "", type=str).strip()
    user_id = session["user_id"]
    pool_user = _ensure_emergency_pool_user()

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
@login_required
def job_detail(job_id):
    try:
        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)

    user = _current_user()
    if not user or user.role not in ("Technician", "Admin"):
        abort(403)

    has_active_emergency = False
    if user.role == "Technician":
        active_emergency_job_stmt = (
            select(Job)
            .join(Job.booking)
            .where(Job.technician_id == user.id, Job.status == "in_progress", Booking.service_type == "Emergency Lockout")
        )
        has_active_emergency = db.session.scalars(active_emergency_job_stmt).first() is not None

    pool_user = _ensure_emergency_pool_user()

    if user.role == "Technician":
        if job.technician_id != user.id and job.technician_id != pool_user.id:
            abort(404)
        if job.technician_id == pool_user.id and job.booking.status != "urgent":
            abort(403)
            
    inventory_requests = db.session.scalars(
        select(InventoryRequest)
        .where(InventoryRequest.job_id == job.id)
        .order_by(InventoryRequest.created_at.desc())
    ).all()

    job_logs = db.session.scalars(
        select(JobLog)
        .where(JobLog.job_id == job.id)
        .order_by(JobLog.created_at.asc())
    ).all()

    cancellation_requests = db.session.scalars(
        select(JobCancellationRequest)
        .where(JobCancellationRequest.job_id == job.id)
        .order_by(JobCancellationRequest.created_at.desc())
    ).all()
    has_pending_cancellation = any(
        cr.status == JobCancellationRequest.STATUS_PENDING for cr in cancellation_requests
    )

    # SR-12: address + lock spec are returned ONLY to the assigned technician
    # while the job is active (or to an Admin). Otherwise they are stripped here
    # at the data layer and never passed to the template / sent to the client.
    can_view_address = _technician_may_view_address(job, user)
    if can_view_address and user.role == "Technician":
        # SR-12 / SR-16: log every successful technician address access with
        # technician ID (actor), customer ID, job ID (target), IP and timestamp.
        audit_log(
            actor_id=user.id,
            action="ADDRESS_ACCESSED",
            target_type="job",
            target_id=job.id,
            source_ip=request.remote_addr,
            user_agent=request.user_agent.string,
            details={"customer_id": job.booking.customer_id, "job_status": job.status},
        )

    return render_template(
        "service/job_detail.html",
        title=f"Job {job.id}",
        job=job,
        inventory_requests=inventory_requests,
        job_logs=job_logs,
        cancellation_requests=cancellation_requests,
        has_pending_cancellation=has_pending_cancellation,
        has_active_emergency=has_active_emergency,
        can_view_address=can_view_address,
        display_address=job.booking.customer_address if can_view_address else None,
        display_lock_spec=job.booking.lock_specification if can_view_address else None,
    )

@service_bp.get("/jobs/<job_id>/inventory/request")
@role_required("Technician")
def inventory_request_form(job_id):
    job = _get_technician_active_job_or_404(job_id)
    products = db.session.scalars(
        select(Product)
        .where(Product.is_active.is_(True))
        .order_by(Product.category.asc(), Product.name.asc())
    ).all()
    existing_requests = db.session.scalars(
        select(InventoryRequest)
        .where(
            InventoryRequest.job_id == job.id,
            InventoryRequest.technician_id == session["user_id"],
        )
        .order_by(InventoryRequest.created_at.desc())
    ).all()
    return render_template(
        "service/inventory_request.html",
        title="Request Inventory",
        job=job,
        products=products,
        existing_requests=existing_requests,
    )


@service_bp.post("/jobs/<job_id>/inventory/request")
@role_required("Technician")
def create_inventory_request(job_id):
    job = _get_technician_active_job_or_404(job_id)
    notes = request.form.get("notes", "", type=str).strip()

    requested_items = []
    for key, value in request.form.items():
        if not key.startswith("quantity_"):
            continue
        product_id = key.removeprefix("quantity_")
        try:
            UUID(product_id)
            quantity = int(value or 0)
        except (ValueError, TypeError):
            continue
        if quantity > 0:
            requested_items.append((product_id, quantity))

    if not requested_items:
        flash("Select at least one inventory item and quantity.")
        return redirect(url_for("service.inventory_request_form", job_id=job.id))

    products = {
        product.id: product
        for product in db.session.scalars(
            select(Product).where(
                Product.id.in_([product_id for product_id, _ in requested_items]),
                Product.is_active.is_(True),
            )
        ).all()
    }
    if len(products) != len({product_id for product_id, _ in requested_items}):
        abort(400)

    inventory_request = InventoryRequest(
        job_id=job.id,
        technician_id=session["user_id"],
        status="pending",
        notes=notes or None,
    )
    db.session.add(inventory_request)
    db.session.flush()

    for product_id, quantity in requested_items:
        db.session.add(
            InventoryRequestItem(
                request_id=inventory_request.id,
                product_id=product_id,
                quantity_requested=quantity,
                quantity_fulfilled=0,
            )
        )

    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.request_created",
        target_type="InventoryRequest",
        target_id=inventory_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "job_id": job.id,
            "items": [
                {"product_id": product_id, "quantity_requested": quantity}
                for product_id, quantity in requested_items
            ],
        },
    )
    flash("Inventory request submitted for admin review.")
    return redirect(url_for("service.job_detail", job_id=job.id))


@service_bp.post("/jobs/<job_id>/logs")
@role_required("Technician")
def create_job_log(job_id):
    """Append-only job log entry (FR-31). Author is taken from the session."""
    job = _get_technician_active_job_or_404(job_id)
    body = request.form.get("body", "", type=str).strip()
    if not body:
        flash("Enter a note before saving.")
        return redirect(url_for("service.job_detail", job_id=job.id))
    body = body[:2000]

    log_entry = JobLog(
        job_id=job.id,
        author_id=session["user_id"],
        body=body,
    )
    db.session.add(log_entry)
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="job.log_added",
        target_type="JobLog",
        target_id=log_entry.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"job_id": job.id},
    )
    flash("Job log entry added.")
    return redirect(url_for("service.job_detail", job_id=job.id))


@service_bp.post("/jobs/<job_id>/cancel-request")
@role_required("Technician")
def request_job_cancellation(job_id):
    """Raise a PENDING cancellation request (FR-34). Does not cancel the job."""
    job = _get_technician_active_job_or_404(job_id)
    reason = request.form.get("reason", "", type=str).strip()
    if not reason:
        flash("A reason is required to request cancellation.")
        return redirect(url_for("service.job_detail", job_id=job.id))
    reason = reason[:2000]

    existing_pending = db.session.scalar(
        select(JobCancellationRequest).where(
            JobCancellationRequest.job_id == job.id,
            JobCancellationRequest.status == JobCancellationRequest.STATUS_PENDING,
        )
    )
    if existing_pending is not None:
        flash("A cancellation request for this job is already awaiting admin review.")
        return redirect(url_for("service.job_detail", job_id=job.id))

    cancellation_request = JobCancellationRequest(
        job_id=job.id,
        technician_id=session["user_id"],
        reason=reason,
        status=JobCancellationRequest.STATUS_PENDING,
    )
    db.session.add(cancellation_request)
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="job.cancellation_requested",
        target_type="JobCancellationRequest",
        target_id=cancellation_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"job_id": job.id, "technician_id": session["user_id"]},
    )
    flash("Cancellation request submitted for admin review.")
    return redirect(url_for("service.job_detail", job_id=job.id))


@service_bp.post("/jobs/<job_id>/photo")
@role_required("Technician")
def upload_job_photo(job_id):
    job = _get_technician_active_job_or_404(job_id)

    uploaded_file = request.files.get("job_photo")
    if not uploaded_file or not uploaded_file.filename:
        flash("Choose a job photo to upload.")
        return redirect(url_for("service.job_detail", job_id=job.id))

    try:
        clean_filename = _save_job_photo(uploaded_file)
    except ValueError as exc:
        flash(str(exc))
        return redirect(url_for("service.job_detail", job_id=job.id))

    previous_image = job.completion_image
    job.completion_image = clean_filename
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="job.photo_uploaded",
        target_type="Job",
        target_id=job.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "booking_id": job.booking_id,
            "previous_image": bool(previous_image),
            "filename": clean_filename,
        },
    )
    flash("Job photo uploaded.")
    return redirect(url_for("service.job_detail", job_id=job.id))


@service_bp.get("/jobs/<job_id>/photo")
@login_required
def serve_photo(job_id):
    try:
        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.get(Job, job_id)
    if job is None:
        abort(404)

    user = _current_user()
    if not user:
        abort(401)

    # 1. STRICT SECURITY BOUNDARY: Customers are explicitly blocked from viewing photos
    if user.role not in ("Admin", "Technician"):
        abort(403)

    # 2. ISOLATION: Technicians can only view photos for jobs they are actively assigned to
    if user.role == "Technician" and job.technician_id != user.id:
        abort(403)

    completion_image = getattr(job, "completion_image", None)
    if not completion_image:
        abort(404)

    return send_from_directory(UPLOAD_DIR, completion_image)


def _get_technician_active_job_or_404(job_id):
    try:
        UUID(job_id)
    except ValueError:
        abort(404)

    job = db.session.get(Job, job_id)
    if job is None or job.technician_id != session["user_id"]:
        abort(404)
    if job.status not in ACTIVE_JOB_STATUSES:
        abort(400)
    return job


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

    user_id = session["user_id"]

    # Prevents a technician from claiming a new emergency job if they
    # already have an active one with a status of "in_progress".
    active_emergency_job_stmt = (
        select(Job)
        .join(Job.booking)
        .where(Job.technician_id == user_id, Job.status == "in_progress", Booking.service_type == "Emergency Lockout")
    )
    existing_active_job = db.session.scalars(active_emergency_job_stmt).first()

    if existing_active_job:
        flash("You must complete your current emergency job before claiming a new one.")
        return redirect(url_for("service.jobs"))

    pool_user = _ensure_emergency_pool_user()

    if job.technician_id != pool_user.id or job.booking.status != "urgent":
        flash("This emergency response ticket has already been claimed by another unit.")
        return redirect(url_for("service.jobs"))
    
    previous_status = job.status
    
    job.technician_id = user_id
    job.status = "in_progress"
    job.started_at = datetime.now(timezone.utc)

    audit_log(
        actor_id=user_id,
        action="job.claimed",
        target_type="job",
        target_id=job.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "booking_id": job.booking_id,
            "technician_id": job.technician_id,
            "new_status": job.status,
        },
    )
    audit_log(
        actor_id=user_id,
        action="job.status_updated",
        target_type="job",
        target_id=job.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "booking_id": job.booking_id,
            "previous_status": previous_status,
            "new_status": job.status,
        },
    )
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
        if status_action in {"accept", "in_progress"}:
            job.status = "in_progress"
            job.started_at = now
            flash("Job assignment accepted.")
        else:
            abort(400)

    elif job.status == "in_progress":
        if status_action == "completed":
            uploaded_file = request.files.get("job_photo")
            if uploaded_file and uploaded_file.filename:
                try:
                    # The helper function handles ALL the saving and converting now!
                    clean_filename = _save_job_photo(uploaded_file)
                    job.completion_image = clean_filename
                except ValueError as exc:
                    flash(str(exc))
                    return redirect(url_for("service.job_detail", job_id=job.id))

            if not job.completion_image:
                flash("Upload a job photo before marking this job as completed.")
                return redirect(url_for("service.job_detail", job_id=job.id))

            job.status = "completed"
            job.completed_at = now
            flash("Job marked as completed.")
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
@role_required("Customer")
def emergency_lockout():
    user = _current_user()
    if not user:
        abort(401)

    # Dispatches emergency transactions directly to the platform pool database queue.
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
        scheduled_at=datetime.now(timezone.utc),
        status="pending_payment",
        customer_address=customer_address,
        lock_specification=lock_specification,
    )
    db.session.add(booking)
    db.session.commit()

    flash("Emergency dispatch fee added to your checkout session. Complete payment to alert operators.")
    return redirect(url_for("commerce.cart"))

@service_bp.get("/schedule")
@role_required("Technician")
def schedule():
    user = _current_user()
    if not user:
        abort(401)

    start_date = request.args.get('start', '').strip()
    end_date = request.args.get('end', '').strip()
    status = request.args.get('status', '').strip()
    
    try:
        current_page = int(request.args.get('page', 1))
    except (ValueError, TypeError):
        current_page = 1

    per_page = 10

    stmt = select(Job).join(Job.booking).order_by(Booking.scheduled_at.asc())
    
    if start_date:
        stmt = stmt.where(func.date(Booking.scheduled_at) >= start_date)
    if end_date:
        stmt = stmt.where(func.date(Booking.scheduled_at) <= end_date)
    if status:
        stmt = stmt.where(Job.status == status)

    total_jobs = db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    total_pages = max(1, (total_jobs + per_page - 1) // per_page)
    
    stmt = stmt.offset((current_page - 1) * per_page).limit(per_page)
    jobs = db.session.scalars(stmt).all()

    is_ajax = request.args.get('ajax') == '1' or request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if is_ajax:
        return render_template(
            "service/service.html", 
            jobs=jobs, 
            current_page=current_page, 
            total_pages=total_pages,
            start_date=start_date,
            end_date=end_date,
            selected_status=status
        )

    return render_template(
        "service/service.html", 
        jobs=jobs, 
        current_page=current_page, 
        total_pages=total_pages,
        start_date=start_date,
        end_date=end_date,
        selected_status=status
    )

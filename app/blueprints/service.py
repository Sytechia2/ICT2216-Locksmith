import os
import uuid
import re
from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for, send_from_directory
from sqlalchemy import select, func, text
from werkzeug.utils import secure_filename
from PIL import Image

from ..extensions import db
from ..models import Booking, Job
from ..models.user import User
from ..security.decorators import login_required, role_required
from ..services import audit_log
from ..services.availability import auto_allocate_technician_for, available_technicians_for

from app.utils.telegram import send_telegram_alert, escape_markdown

service_bp = Blueprint("service", __name__, url_prefix="/service")

@service_bp.app_template_filter('redact_address')
def redact_address_filter(job: Job):
    """
    Redacts numeric characters from a job's address based on its status
    and the current user's role and assignment.
    """
    user = _current_user()
    # Should not happen if page is behind @login_required, but as a safeguard
    if not user:
        return "Address unavailable"

    # Admins always see the full address
    if user.role == "Admin":
        return job.booking.customer_address

    # Technicians' view logic
    if user.role == "Technician":
        is_unclaimed = job.technician.username == "emergency_pool"
        is_unaccepted_by_user = job.technician_id == user.id and job.status == "assigned"

        # Redact for unclaimed jobs and jobs assigned to the tech but not yet started
        if is_unclaimed or is_unaccepted_by_user:
            return re.sub(r'\d', 'X', job.booking.customer_address)

        # As a fallback, redact if the job belongs to another technician
        if job.technician_id != user.id:
             return re.sub(r'\d', 'X', job.booking.customer_address)

    # Default to showing the full address (e.g., job is in_progress/completed by the current tech)
    return job.booking.customer_address

ACTIVE_JOB_STATUSES = ("assigned", "in_progress")
BOOKING_RATE_LIMIT_PER_DAY = 9999  # Temporary bypass for testing
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB limit constraint

# Directory path entirely outside the application source tree
UPLOAD_DIR = "/var/locksmith_uploads"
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
        pool_user.set_password(os.urandom(32).hex())
        db.session.add(pool_user)
        db.session.flush()
    return pool_user


def _verify_magic_bytes(file_stream, extension: str) -> bool:
    """Reads file signatures directly from the binary stream to ensure validation conformity."""
    header = file_stream.read(12)
    file_stream.seek(0)
    ext = extension.lower()
    
    if ext in {"jpg", "jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "webp":
        return header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    return False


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

    # Send notification only after the transaction is successfully committed
    escaped_message = escape_markdown(raw_message)
    send_telegram_alert(escaped_message)
    return True


@service_bp.before_app_request
def ensure_database_columns():
    """Injects the required text column column dynamically to maintain local schema alignment."""
    try:
        db.session.execute(text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS completion_image VARCHAR(255);"))
        db.session.commit()
    except Exception:
        db.session.rollback()


@service_bp.get("")
@service_bp.get("/")
@login_required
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

    return render_template(
        "service/bookings.html", 
        title="Bookings", 
        bookings=bookings,
        current_page=current_page,
        total_pages=total_pages,
        total_bookings=total_bookings,
        page_range=page_range
    )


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

    audit_log(
        actor_id=user.id,
        action="BOOKING_CREATED",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "service_type": booking.service_type,
            "customer_address": booking.customer_address,
            "scheduled_at": booking.scheduled_at.isoformat() if booking.scheduled_at else None,
            "status": booking.status,
            "assigned_job_id": assigned_job.id if assigned_job else None
        }
    )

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

    audit_log(
        actor_id=user.id,
        action="BOOKING_CANCELLED",
        target_type="booking",
        target_id=booking.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "status": booking.status,
            "cancelled_at": booking.cancelled_at.isoformat()
        }
    )

    db.session.commit()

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

    db.session.commit()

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

    db.session.commit()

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
        # Check if the technician has an active emergency job to determine if they can claim another.
        active_emergency_job_stmt = (
            select(Job)
            .join(Job.booking)
            .where(Job.technician_id == user.id, Job.status == "in_progress", Booking.service_type == "Emergency Lockout")
        )
        has_active_emergency = db.session.scalars(active_emergency_job_stmt).first() is not None

    pool_user = _ensure_emergency_pool_user()

    if user.role == "Technician":
        if job.technician_id != user.id and job.technician_id != pool_user.id:
            abort(403)
        if job.technician_id == pool_user.id and job.booking.status != "urgent":
            abort(403)

    return render_template("service/job_detail.html", title=f"Job {job.id}", job=job, has_active_emergency=has_active_emergency)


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

    if user.role != "Admin":
        if job.technician_id != user.id and job.booking.customer_id != user.id:
            abort(403)

    completion_image = getattr(job, "completion_image", None)
    if not completion_image:
        abort(404)

    return send_from_directory(UPLOAD_DIR, completion_image)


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

    # REMEDIATION: A technician can only handle one emergency at a time.
    # This check prevents a technician from claiming a new emergency job if they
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
        if status_action == "accept":
            job.status = "in_progress"
            job.started_at = now
            flash("Job assignment accepted.")
        else:
            abort(400)

    elif job.status == "in_progress":
        if status_action == "completed":
            if "proof_photo" not in request.files:
                flash("You must submit a verification photo to mark this job as complete.")
                return redirect(url_for("service.job_detail", job_id=job.id))

            uploaded_file = request.files["proof_photo"]
            if not uploaded_file or uploaded_file.filename == "":
                flash("You must choose a valid verification image file.")
                return redirect(url_for("service.job_detail", job_id=job.id))

            filename = secure_filename(uploaded_file.filename)
            file_ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if file_ext not in ALLOWED_EXTENSIONS:
                flash("Invalid format extension. Permitted types are: JPG, JPEG, PNG, WEBP.")
                return redirect(url_for("service.job_detail", job_id=job.id))

            uploaded_file.seek(0, os.SEEK_END)
            file_length = uploaded_file.tell()
            uploaded_file.seek(0)
            if file_length > MAX_FILE_SIZE:
                flash("File size limit violation. The maximum permitted image capacity is 5 MB.")
                return redirect(url_for("service.job_detail", job_id=job.id))

            if not _verify_magic_bytes(uploaded_file, file_ext):
                flash("File validation error: Binary magic signature does not match file extension.")
                return redirect(url_for("service.job_detail", job_id=job.id))

            try:
                image_processor = Image.open(uploaded_file)
                width, height = image_processor.size
                
                if width > 4000 or height > 4000:
                    flash("Image resolution limit violation. Maximum image dimensions are 4000x4000 pixels.")
                    return redirect(url_for("service.job_detail", job_id=job.id))

                if file_ext in {"jpg", "jpeg"} and image_processor.mode in {"RGBA", "LA"}:
                    image_processor = image_processor.convert("RGB")

                clean_filename = f"{uuid.uuid4()}.{file_ext}"
                secure_destination = os.path.join(UPLOAD_DIR, clean_filename)

                save_format = "JPEG" if file_ext in {"jpg", "jpeg"} else file_ext.upper()
                image_processor.save(secure_destination, format=save_format)
                
                job.completion_image = clean_filename

            except Exception as e:
                print(f"UPLOAD CRASH DIAGNOSTIC: {str(e)}", flush=True)
                flash(f"File validation exception: {str(e)}")
                return redirect(url_for("service.job_detail", job_id=job.id))

            job.status = "completed"
            job.completed_at = now
            flash("Job verification photo processed. Assignment marked as completed.")
        else:
            abort(400)
    else:
        abort(400)

    audit_log(
        actor_id=session["user_id"],
        action="job.status_updated",
        target_type="job",
        target_id=job.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={
            "booking_id": job.booking_id,
            "previous_status": previous_status,
            "new_status": job.status
        },
    )
    db.session.commit()

    return redirect(url_for("service.jobs"))


@service_bp.post("/emergency-lockout")
@login_required
def emergency_lockout():
    user = _current_user()
    if not user:
        abort(401)

    # REMEDIATION: Removed old technical team lookup and standby capacity constraints.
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
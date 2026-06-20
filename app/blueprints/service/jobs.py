"""Technician-facing job management: listing, detail (with SR-12 address gate),
claiming emergency jobs, status transitions, job logs, and cancellation requests.
"""
from datetime import datetime, timezone
from uuid import UUID

from flask import abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from app.extensions import db
from app.models import Booking, InventoryRequest, Job, JobCancellationRequest, JobLog
from app.security.decorators import login_required, role_required
from app.services import audit_log

from . import service_bp
from ._helpers import (
    ACTIVE_JOB_STATUSES,
    _current_user,
    _ensure_emergency_pool_user,
    _get_technician_active_job_or_404,
    _save_job_photo,
    _technician_may_view_address,
)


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

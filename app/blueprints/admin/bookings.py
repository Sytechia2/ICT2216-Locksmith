"""Booking assignment, reassignment, and cancellation request review."""
from datetime import datetime, timezone

from flask import abort, flash, redirect, render_template, request, session, url_for

from app.extensions import db
from app.models.service import Booking, Job, JobCancellationRequest
from app.models.user import User
from app.security.decorators import role_required
from app.services import audit_log

from . import admin_bp
from ._helpers import _get_job_cancellation_request_or_404


@admin_bp.get("/bookings")
@role_required("Admin")
def pending_bookings():
    bookings = (
        Booking.query
        .filter_by(status="pending")
        .order_by(Booking.scheduled_at.asc())
        .all()
    )
    active_bookings = (
        Booking.query
        .join(Booking.job)
        .filter(Job.status.in_(("assigned", "in_progress")))
        .order_by(Booking.scheduled_at.asc())
        .all()
    )
    technicians = (
        User.query
        .filter_by(role="Technician", is_active=True)
        .order_by(User.username.asc())
        .all()
    )
    cancellation_requests = (
        JobCancellationRequest.query
        .filter_by(status=JobCancellationRequest.STATUS_PENDING)
        .join(JobCancellationRequest.job)
        .order_by(JobCancellationRequest.created_at.asc())
        .all()
    )
    return render_template(
        "admin/bookings.html",
        title="Assign Jobs",
        bookings=bookings,
        active_bookings=active_bookings,
        technicians=technicians,
        cancellation_requests=cancellation_requests,
    )


@admin_bp.post("/bookings/<booking_id>/assign")
@role_required("Admin")
def assign_booking(booking_id):
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.status != "pending":
        abort(404)

    technician_id = request.form.get("technician_id", "").strip()
    if not technician_id:
        flash("Please select a technician.")
        return redirect(url_for("admin.pending_bookings"))

    technician = db.session.get(User, technician_id)
    if technician is None or technician.role != "Technician":
        abort(400)

    booking.status = "confirmed"
    job = Job(
        booking_id=booking.id,
        technician_id=technician.id,
        status="assigned",
    )
    db.session.add(job)
    db.session.commit()

    flash(f"Booking assigned to {technician.username}.")
    return redirect(url_for("admin.pending_bookings"))


@admin_bp.post("/bookings/<booking_id>/reassign")
@role_required("Admin")
def reassign_booking(booking_id):
    """Manually move an already-assigned job to a different technician,
    overriding the auto-allocation. Changing the existing job's
    technician_id immediately revokes the previous technician's address access
    via the SR-12 gate and grants it to the new one. Logged (SR-16)."""
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.job is None:
        abort(404)

    job = booking.job
    if job.status not in ("assigned", "in_progress"):
        flash("Only active jobs can be reassigned.")
        return redirect(url_for("admin.pending_bookings"))

    new_technician_id = request.form.get("technician_id", "").strip()
    if not new_technician_id:
        flash("Please select a technician.")
        return redirect(url_for("admin.pending_bookings"))

    new_technician = db.session.get(User, new_technician_id)
    if new_technician is None or new_technician.role != "Technician" or not new_technician.is_active:
        abort(400)

    previous_technician_id = job.technician_id
    if previous_technician_id == new_technician.id:
        flash(f"Job is already assigned to {new_technician.username}.")
        return redirect(url_for("admin.pending_bookings"))

    # Reassign the EXISTING job (don't create a new one). Reset to 'assigned' so
    # the new technician re-accepts; clear progress timestamps.
    job.technician_id = new_technician.id
    job.status = "assigned"
    job.started_at = None
    job.completed_at = None

    # SR-16: every reassignment is a privileged decision and is logged.
    # audit_log commits the session, persisting the reassignment atomically.
    audit_log(
        actor_id=session["user_id"],
        action="BOOKING_REASSIGNED",
        target_type="job",
        target_id=job.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "booking_id": booking.id,
            "previous_technician_id": previous_technician_id,
            "new_technician_id": new_technician.id,
        },
    )

    flash(f"Job reassigned to {new_technician.username}. Previous technician's access revoked.")
    return redirect(url_for("admin.pending_bookings"))


@admin_bp.post("/cancellation-requests/<request_id>/approve")
@role_required("Admin")
def approve_cancellation_request(request_id):
    cancellation_request = _get_job_cancellation_request_or_404(request_id)
    if cancellation_request.status != JobCancellationRequest.STATUS_PENDING:
        abort(400)

    job = cancellation_request.job
    booking = job.booking
    now = datetime.now(timezone.utc)

    job.status = "cancelled"
    booking.status = "cancelled"
    booking.cancelled_at = now
    cancellation_request.status = JobCancellationRequest.STATUS_APPROVED
    cancellation_request.reviewed_by_id = session["user_id"]
    cancellation_request.reviewed_at = now
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="job.cancellation_approved",
        target_type="JobCancellationRequest",
        target_id=cancellation_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"job_id": job.id, "booking_id": booking.id, "technician_id": cancellation_request.technician_id},
    )
    flash("Cancellation request approved. The job and booking have been cancelled.")
    return redirect(url_for("admin.pending_bookings"))


@admin_bp.post("/cancellation-requests/<request_id>/reject")
@role_required("Admin")
def reject_cancellation_request(request_id):
    cancellation_request = _get_job_cancellation_request_or_404(request_id)
    if cancellation_request.status != JobCancellationRequest.STATUS_PENDING:
        abort(400)

    cancellation_request.status = JobCancellationRequest.STATUS_REJECTED
    cancellation_request.reviewed_by_id = session["user_id"]
    cancellation_request.reviewed_at = datetime.now(timezone.utc)
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="job.cancellation_rejected",
        target_type="JobCancellationRequest",
        target_id=cancellation_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"job_id": cancellation_request.job_id, "technician_id": cancellation_request.technician_id},
    )
    flash("Cancellation request rejected. The job remains active.")
    return redirect(url_for("admin.pending_bookings"))

from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from ..extensions import db
from ..models import Booking, Job
from ..security.decorators import login_required, role_required
from ..services.audit import audit_log

service_bp = Blueprint("service", __name__, url_prefix="/service")

ACTIVE_JOB_STATUSES = ("assigned", "in_progress")
ALLOWED_STATUS_TRANSITIONS = {
    "assigned": {"in_progress", "cancelled"},
    "in_progress": {"completed", "cancelled"},
}


@service_bp.get("")
@service_bp.get("/")
@login_required
def index():
    return {"blueprint": "service"}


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

    flash("Job status updated.")
    return redirect(url_for("service.job_detail", job_id=job.id))


def _get_owned_job_or_404(job_id):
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

"""Job completion photo upload and access-controlled serving."""
from uuid import UUID

from flask import abort, flash, redirect, request, send_from_directory, session, url_for

from app.extensions import db
from app.models import Job
from app.security.decorators import login_required, role_required
from app.services import audit_log

from . import service_bp
from ._helpers import _current_user, _get_technician_active_job_or_404, _save_job_photo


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

    # Read UPLOAD_DIR from the package namespace at call time (tests monkeypatch it).
    from app.blueprints import service as service_pkg

    return send_from_directory(service_pkg.UPLOAD_DIR, completion_image)

from datetime import date, datetime, time, timedelta

from flask import Blueprint, abort, render_template, request, session
from sqlalchemy import select

from app.extensions import db
from app.models import Booking, Job
from app.models.user import User
from app.security.decorators import login_required

jobs_bp = Blueprint("jobs", __name__, url_prefix="/jobs")


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _parse_date(value: str | None, fallback: date) -> date:
    if not value:
        return fallback
    try:
        return date.fromisoformat(value)
    except ValueError:
        abort(400)


@jobs_bp.get("/schedule")
@login_required
def schedule():
    user = _current_user()
    if not user:
        abort(401)
    if user.role != "Technician":
        abort(403)

    requested_technician_id = request.args.get("technician_id")
    if requested_technician_id and requested_technician_id != user.id:
        abort(404)

    today = date.today()
    start_date = _parse_date(request.args.get("start"), today)
    end_date = _parse_date(request.args.get("end"), start_date + timedelta(days=6))
    if end_date < start_date:
        abort(400)

    start_at = datetime.combine(start_date, time.min)
    end_at = datetime.combine(end_date, time.max)
    status = request.args.get("status", type=str)

    stmt = (
        select(Job)
        .join(Job.booking)
        .where(
            Job.technician_id == user.id,
            Booking.scheduled_at >= start_at,
            Booking.scheduled_at <= end_at,
        )
        .order_by(Booking.scheduled_at.asc())
    )
    if status:
        stmt = stmt.where(Job.status == status)

    jobs = db.session.scalars(stmt).all()

    return render_template(
        "jobs/schedule.html",
        title="Technician Schedule",
        jobs=jobs,
        start_date=start_date,
        end_date=end_date,
        selected_status=status or "",
        # SR-12: address shown only for the technician's active jobs.
        active_statuses=("assigned", "in_progress"),
    )

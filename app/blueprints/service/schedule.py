"""Technician schedule view with date/status filtering and pagination."""
from flask import abort, render_template, request

from app.extensions import db
from app.models import Booking, Job
from app.security.decorators import role_required
from sqlalchemy import func, select

from . import service_bp
from ._helpers import _current_user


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

import json
from datetime import time

from sqlalchemy import func, select

from app.extensions import db
from app.models.service import Booking, Job
from app.models.user import User

DAY_KEYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)

DEFAULT_AVAILABILITY = {
    "days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
    "start_time": "09:00",
    "end_time": "17:00",
}

ACTIVE_JOB_STATUSES = ("assigned", "in_progress")


def get_availability(user: User) -> dict:
    if not user.availability_preferences:
        return DEFAULT_AVAILABILITY.copy()

    try:
        data = json.loads(user.availability_preferences)
    except (TypeError, ValueError):
        return DEFAULT_AVAILABILITY.copy()

    days = [day for day in data.get("days", []) if day in DAY_KEYS]
    return {
        "days": days,
        "start_time": data.get("start_time") or DEFAULT_AVAILABILITY["start_time"],
        "end_time": data.get("end_time") or DEFAULT_AVAILABILITY["end_time"],
    }


def set_availability(user: User, days: list[str], start_time: str, end_time: str) -> None:
    user.availability_preferences = json.dumps(
        {
            "days": [day for day in days if day in DAY_KEYS],
            "start_time": start_time,
            "end_time": end_time,
        },
        sort_keys=True,
    )


def is_user_available_for(user: User, scheduled_at) -> bool:
    availability = get_availability(user)
    day_key = DAY_KEYS[scheduled_at.weekday()]
    if day_key not in availability["days"]:
        return False

    try:
        start = time.fromisoformat(availability["start_time"])
        end = time.fromisoformat(availability["end_time"])
    except ValueError:
        return False

    scheduled_time = scheduled_at.time()
    return start <= scheduled_time <= end


def available_technicians_for(scheduled_at):
    technicians = db.session.scalars(
        select(User).where(
            User.role == "Technician",
            User.is_active.is_(True),
        )
    ).all()
    return [tech for tech in technicians if is_user_available_for(tech, scheduled_at)]


def auto_allocate_technician_for(scheduled_at, exclude_booking_id: str | None = None):
    candidates = available_technicians_for(scheduled_at)
    if not candidates:
        return None

    candidate_ids = [tech.id for tech in candidates]
    day_start = scheduled_at.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = scheduled_at.replace(hour=23, minute=59, second=59, microsecond=999999)

    conflicting_stmt = (
        select(Job.technician_id)
        .join(Job.booking)
        .where(
            Job.technician_id.in_(candidate_ids),
            Job.status.in_(ACTIVE_JOB_STATUSES),
            Booking.scheduled_at == scheduled_at,
        )
    )
    if exclude_booking_id:
        conflicting_stmt = conflicting_stmt.where(Booking.id != exclude_booking_id)

    conflicting_ids = {
        technician_id
        for technician_id in db.session.scalars(conflicting_stmt)
    }
    available_candidates = [tech for tech in candidates if tech.id not in conflicting_ids]
    if not available_candidates:
        return None

    workload_stmt = (
        select(Job.technician_id, func.count(Job.id))
        .join(Job.booking)
        .where(
            Job.technician_id.in_([tech.id for tech in available_candidates]),
            Job.status.in_(ACTIVE_JOB_STATUSES),
            Booking.scheduled_at >= day_start,
            Booking.scheduled_at <= day_end,
        )
    )
    if exclude_booking_id:
        workload_stmt = workload_stmt.where(Booking.id != exclude_booking_id)

    workload_rows = db.session.execute(
        workload_stmt.group_by(Job.technician_id)
    ).all()
    workload_by_technician = {technician_id: count for technician_id, count in workload_rows}

    available_candidates.sort(
        key=lambda tech: (
            workload_by_technician.get(tech.id, 0),
            tech.created_at.isoformat() if tech.created_at else "",
            tech.id,
        )
    )
    return available_candidates[0]

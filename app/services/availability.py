import json
from datetime import time

from sqlalchemy import select

from app.extensions import db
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

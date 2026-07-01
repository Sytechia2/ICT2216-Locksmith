from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import AuditLog, Booking, Job
from app.models.user import User
from app.services.availability import set_availability


from tests.factories import login as _login_user, make_user


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _future_datetime(hour=10, minute=0, *, weekday=None, min_days=3):
    """A timezone-aware datetime safely in the future.

    The booking endpoint rejects anything less than one day ahead, so dates are
    computed relative to "now" (at least ``min_days`` out) rather than hardcoded
    calendar dates, which would start failing once real time passed them. When
    ``weekday`` is given (e.g. "wednesday") the result lands on the next
    occurrence of that weekday, so tests that couple a booking to a technician's
    weekday availability keep working.
    """
    candidate = datetime.now(timezone.utc).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    ) + timedelta(days=min_days)
    if weekday is not None:
        target = _WEEKDAYS.index(weekday)
        while candidate.weekday() != target:
            candidate += timedelta(days=1)
    return candidate


def _create_user(app, username, email):
    user = make_user(username, email=email, password="password123")
    return user.id, user.session_version


def test_create_booking_sets_pending_status_and_logs_audit(app, client):
    user_id, session_version = _create_user(app, "alice", "alice@example.com")
    _login_user(client, user_id, session_version)

    payload = {
        "service_type": "Locksmith",
        "scheduled_at": _future_datetime(hour=10).isoformat(),
        "customer_address": "123 Main St",
    }
    response = client.post("/service/bookings", json=payload)

    assert response.status_code == 201
    body = response.get_json()
    assert body["status"] == "pending"
    assert body["service_type"] == "Locksmith"
    assert body["customer_address"] == "123 Main St"

    with app.app_context():
        booking = db.session.get(Booking, body["id"])
        assert booking is not None
        assert booking.status == "pending"

        audit = db.session.query(AuditLog).filter_by(
            action="BOOKING_CREATED",
            target_type="booking",
            target_id=booking.id,
        ).one_or_none()
        assert audit is not None
        assert audit.actor_id == user_id


def test_booking_requires_at_least_one_day_notice(app, client):
    user_id, session_version = _create_user(app, "soon", "soon@example.com")
    _login_user(client, user_id, session_version)

    scheduled_at = (datetime.now(timezone.utc).replace(microsecond=0)).isoformat()
    response = client.post(
        "/service/bookings",
        json={
            "service_type": "Locksmith",
            "scheduled_at": scheduled_at,
            "customer_address": "123 Main St",
        },
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == "Bookings must be made at least 1 day in advance"


def test_cancel_booking_transitions_status_and_owner_only(app, client):
    user_id, session_version = _create_user(app, "bob", "bob@example.com")
    _login_user(client, user_id, session_version)

    payload = {
        "service_type": "Locksmith",
        "scheduled_at": _future_datetime(hour=12).isoformat(),
        "customer_address": "456 Elm St",
    }
    response = client.post("/service/bookings", json=payload)
    booking_id = response.get_json()["id"]

    cancel_response = client.post(f"/service/bookings/{booking_id}/cancel")
    assert cancel_response.status_code == 200
    body = cancel_response.get_json()
    assert body["status"] == "cancelled"
    assert body["cancelled_at"] is not None

    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        assert booking.status == "cancelled"
        assert booking.cancelled_at is not None

        audit = db.session.query(AuditLog).filter_by(
            action="BOOKING_CANCELLED",
            target_type="booking",
            target_id=booking_id,
        ).one_or_none()
        assert audit is not None


def test_reschedule_booking_updates_schedule_and_address(app, client):
    user_id, session_version = _create_user(app, "carol", "carol@example.com")
    _login_user(client, user_id, session_version)

    booked_at = _future_datetime(hour=14, min_days=3)
    rescheduled_at = _future_datetime(hour=16, min_days=4)

    payload = {
        "service_type": "Locksmith",
        "scheduled_at": booked_at.isoformat(),
        "customer_address": "789 Oak St",
    }
    response = client.post("/service/bookings", json=payload)
    booking_id = response.get_json()["id"]

    reschedule_payload = {
        "scheduled_at": rescheduled_at.isoformat(),
        "customer_address": "101 Pine St",
    }
    reschedule_response = client.patch(f"/service/bookings/{booking_id}/reschedule", json=reschedule_payload)
    assert reschedule_response.status_code == 200
    body = reschedule_response.get_json()
    scheduled = datetime.fromisoformat(body["scheduled_at"])
    assert scheduled.replace(tzinfo=None) == rescheduled_at.replace(tzinfo=None)
    assert body["customer_address"] == "101 Pine St"
    assert body["status"] == "pending"

    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        assert booking.scheduled_at.replace(tzinfo=None) == rescheduled_at.replace(tzinfo=None)
        assert booking.customer_address == "101 Pine St"

        audit = db.session.query(AuditLog).filter_by(
            action="BOOKING_RESCHEDULED",
            target_type="booking",
            target_id=booking_id,
        ).one_or_none()
        assert audit is not None


def test_other_user_cannot_cancel_or_reschedule_booking(app, client):
    owner_id, owner_session_version = _create_user(app, "dave", "dave@example.com")
    other_id, other_session_version = _create_user(app, "eve", "eve@example.com")

    _login_user(client, owner_id, owner_session_version)
    payload = {
        "service_type": "Locksmith",
        "scheduled_at": _future_datetime(hour=9).isoformat(),
        "customer_address": "202 Birch St",
    }
    response = client.post("/service/bookings", json=payload)
    booking_id = response.get_json()["id"]

    _login_user(client, other_id, other_session_version)
    cancel_response = client.post(f"/service/bookings/{booking_id}/cancel")
    assert cancel_response.status_code == 403

    reschedule_response = client.patch(
        f"/service/bookings/{booking_id}/reschedule",
        json={"scheduled_at": _future_datetime(hour=10, min_days=4).isoformat()},
    )
    assert reschedule_response.status_code == 403


def test_booking_rate_limit_prevents_more_than_ten_bookings_per_day(app, client):
    user_id, session_version = _create_user(app, "frank", "frank@example.com")
    _login_user(client, user_id, session_version)

    payload = {
        "service_type": "Locksmith",
        "customer_address": "303 Cedar St",
    }

    slot_day = _future_datetime(hour=8)
    for i in range(10):
        payload["scheduled_at"] = slot_day.replace(hour=i + 8).isoformat()
        response = client.post("/service/bookings", json=payload)
        assert response.status_code == 201

    payload["scheduled_at"] = slot_day.replace(hour=18).isoformat()
    response = client.post("/service/bookings", json=payload)
    assert response.status_code == 429
    assert response.get_json()["error"] == "Booking rate limit exceeded"


def test_booking_auto_assigns_available_technician_and_creates_job(app, client):
    customer_id, session_version = _create_user(app, "grace", "grace@example.com")

    slot = _future_datetime(hour=10, weekday="wednesday")

    with app.app_context():
        available_tech = User(
            username="tech-available",
            email="tech.available@example.com",
            role="Technician",
            is_verified=True,
        )
        available_tech.set_password("password123")
        set_availability(available_tech, ["wednesday"], "09:00", "17:00")

        busy_tech = User(
            username="tech-busy",
            email="tech.busy@example.com",
            role="Technician",
            is_verified=True,
        )
        busy_tech.set_password("password123")
        set_availability(busy_tech, ["wednesday"], "09:00", "17:00")

        db.session.add_all([available_tech, busy_tech])
        db.session.flush()

        busy_booking = Booking(
            customer_id=customer_id,
            service_type="Earlier assignment",
            scheduled_at=slot,
            status="confirmed",
            customer_address="Busy Street",
        )
        db.session.add(busy_booking)
        db.session.flush()
        db.session.add(
            Job(
                booking_id=busy_booking.id,
                technician_id=busy_tech.id,
                status="assigned",
            )
        )
        db.session.commit()
        available_tech_id = available_tech.id

    _login_user(client, customer_id, session_version)
    response = client.post(
        "/service/bookings",
        json={
            "service_type": "Locksmith",
            "scheduled_at": slot.isoformat(),
            "customer_address": "404 Maple St",
        },
    )

    assert response.status_code == 201
    body = response.get_json()
    assert body["status"] == "confirmed"
    assert body["assigned_job_id"] is not None

    with app.app_context():
        booking = db.session.get(Booking, body["id"])
        assert booking is not None
        assert booking.status == "confirmed"
        assert booking.job is not None
        assert booking.job.technician_id == available_tech_id

        audit = db.session.query(AuditLog).filter_by(
            action="BOOKING_AUTO_ASSIGNED",
            target_type="booking",
            target_id=booking.id,
        ).one_or_none()
        assert audit is not None


def test_booking_stays_pending_when_no_technician_is_available(app, client):
    customer_id, session_version = _create_user(app, "heidi", "heidi@example.com")

    with app.app_context():
        unavailable_tech = User(
            username="tech-unavailable",
            email="tech.unavailable@example.com",
            role="Technician",
            is_verified=True,
        )
        unavailable_tech.set_password("password123")
        set_availability(unavailable_tech, ["thursday"], "09:00", "17:00")
        db.session.add(unavailable_tech)
        db.session.commit()

    _login_user(client, customer_id, session_version)
    response = client.post(
        "/service/bookings",
        json={
            "service_type": "Locksmith",
            "scheduled_at": _future_datetime(hour=10, weekday="wednesday").isoformat(),
            "customer_address": "505 Walnut St",
        },
    )

    assert response.status_code == 201
    body = response.get_json()
    assert body["status"] == "pending"
    assert body["assigned_job_id"] is None

    with app.app_context():
        booking = db.session.get(Booking, body["id"])
        assert booking is not None
        assert booking.status == "pending"
        assert booking.job is None

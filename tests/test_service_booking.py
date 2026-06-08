from datetime import datetime, timezone

from app.extensions import db
from app.models import AuditLog, Booking
from app.models.user import User


def _create_user(app, username, email):
    with app.app_context():
        user = User(username=username, email=email, is_verified=True)
        user.set_password("password123")
        db.session.add(user)
        db.session.commit()
        return user.id, user.session_version


def _login_user(client, user_id, session_version):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


def test_create_booking_sets_pending_status_and_logs_audit(app, client):
    user_id, session_version = _create_user(app, "alice", "alice@example.com")
    _login_user(client, user_id, session_version)

    payload = {
        "service_type": "Locksmith",
        "scheduled_at": "2026-01-01T10:00:00+00:00",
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


def test_cancel_booking_transitions_status_and_owner_only(app, client):
    user_id, session_version = _create_user(app, "bob", "bob@example.com")
    _login_user(client, user_id, session_version)

    payload = {
        "service_type": "Locksmith",
        "scheduled_at": "2026-01-02T12:00:00+00:00",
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

    payload = {
        "service_type": "Locksmith",
        "scheduled_at": "2026-01-03T14:00:00+00:00",
        "customer_address": "789 Oak St",
    }
    response = client.post("/service/bookings", json=payload)
    booking_id = response.get_json()["id"]

    reschedule_payload = {
        "scheduled_at": "2026-01-04T16:00:00+00:00",
        "customer_address": "101 Pine St",
    }
    reschedule_response = client.patch(f"/service/bookings/{booking_id}/reschedule", json=reschedule_payload)
    assert reschedule_response.status_code == 200
    body = reschedule_response.get_json()
    scheduled = datetime.fromisoformat(body["scheduled_at"])
    assert scheduled.isoformat() == "2026-01-04T16:00:00"
    assert body["customer_address"] == "101 Pine St"
    assert body["status"] == "pending"

    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        assert booking.scheduled_at.replace(tzinfo=None).isoformat() == "2026-01-04T16:00:00"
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
        "scheduled_at": "2026-01-05T09:00:00+00:00",
        "customer_address": "202 Birch St",
    }
    response = client.post("/service/bookings", json=payload)
    booking_id = response.get_json()["id"]

    _login_user(client, other_id, other_session_version)
    cancel_response = client.post(f"/service/bookings/{booking_id}/cancel")
    assert cancel_response.status_code == 403

    reschedule_response = client.patch(
        f"/service/bookings/{booking_id}/reschedule",
        json={"scheduled_at": "2026-01-06T10:00:00+00:00"},
    )
    assert reschedule_response.status_code == 403


def test_booking_rate_limit_prevents_more_than_ten_bookings_per_day(app, client):
    user_id, session_version = _create_user(app, "frank", "frank@example.com")
    _login_user(client, user_id, session_version)

    payload = {
        "service_type": "Locksmith",
        "customer_address": "303 Cedar St",
    }

    for i in range(10):
        payload["scheduled_at"] = f"2026-01-07T{(i+8):02d}:00:00+00:00"
        response = client.post("/service/bookings", json=payload)
        assert response.status_code == 201

    payload["scheduled_at"] = "2026-01-07T18:00:00+00:00"
    response = client.post("/service/bookings", json=payload)
    assert response.status_code == 429
    assert response.get_json()["error"] == "Booking rate limit exceeded"

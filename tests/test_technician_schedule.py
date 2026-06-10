from datetime import datetime, timezone

from app.extensions import db
from app.models import Booking, Job
from app.models.user import User
from app.services.availability import available_technicians_for


def _create_user(app, username, email, role="Customer"):
    with app.app_context():
        user = User(username=username, email=email, role=role, is_verified=True)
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


def _create_job(app, customer_id, technician_id, scheduled_at, status="assigned"):
    with app.app_context():
        booking = Booking(
            customer_id=customer_id,
            service_type="Lock repair",
            scheduled_at=scheduled_at,
            status="confirmed",
            customer_address="123 Main St",
        )
        db.session.add(booking)
        db.session.flush()
        job = Job(
            booking_id=booking.id,
            technician_id=technician_id,
            status=status,
        )
        db.session.add(job)
        db.session.commit()
        return job.id


def test_technician_schedule_is_limited_to_current_technician(app, client):
    customer_id, _ = _create_user(app, "customer", "customer.schedule@example.com")
    tech_a_id, tech_a_session = _create_user(app, "techa", "techa@example.com", role="Technician")
    tech_b_id, tech_b_session = _create_user(app, "techb", "techb@example.com", role="Technician")

    tech_a_job_id = _create_job(
        app,
        customer_id,
        tech_a_id,
        datetime.fromisoformat("2026-06-15T10:00:00+00:00"),
    )
    tech_b_job_id = _create_job(
        app,
        customer_id,
        tech_b_id,
        datetime.fromisoformat("2026-06-16T10:00:00+00:00"),
    )

    _login_user(client, tech_a_id, tech_a_session)
    response = client.get("/jobs/schedule?start=2026-06-15&end=2026-06-21")

    assert response.status_code == 200
    assert tech_a_job_id.encode() not in response.data
    assert b"Lock repair" in response.data
    assert b"2026-06-15" in response.data
    assert b"2026-06-16" not in response.data

    other_schedule = client.get(f"/jobs/schedule?technician_id={tech_b_id}")

    assert other_schedule.status_code == 404
    assert other_schedule.status_code != 403

    _login_user(client, tech_b_id, tech_b_session)
    own_schedule = client.get("/jobs/schedule?start=2026-06-15&end=2026-06-21")

    assert own_schedule.status_code == 200
    assert tech_b_job_id.encode() not in own_schedule.data
    assert b"2026-06-16" in own_schedule.data


def test_thursday_unavailability_skips_technician_for_auto_allocation(app, client):
    tech_id, tech_session = _create_user(app, "tech", "tech.availability@example.com", role="Technician")
    _login_user(client, tech_id, tech_session)

    response = client.post(
        "/auth/profile/availability",
        data={
            "days": ["monday", "tuesday", "wednesday", "friday"],
            "start_time": "09:00",
            "end_time": "17:00",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        thursday = datetime.fromisoformat("2026-06-18T10:00:00+00:00")
        friday = datetime.fromisoformat("2026-06-19T10:00:00+00:00")

        thursday_technicians = available_technicians_for(thursday)
        friday_technicians = available_technicians_for(friday)

        assert tech_id not in [tech.id for tech in thursday_technicians]
        assert tech_id in [tech.id for tech in friday_technicians]

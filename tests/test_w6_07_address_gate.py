"""W6-07 — Context-gated address access (SR-12).

A Technician may see a Customer's address + lock specification only for a job
assigned to them while it is active (assigned/in_progress). Completed/cancelled
jobs strip those fields; non-assignees can't open the job; Admins may view.
Every successful technician address view is audit-logged (ADDRESS_ACCESSED).
"""
from datetime import datetime, timezone

from app.extensions import db
from app.models import AuditLog, Booking, Job
from app.models.user import User


def _create_user(app, username, role="Customer"):
    with app.app_context():
        u = User(username=username, email=f"{username}@example.com",
                 role=role, is_verified=True, is_active=True)
        u.set_password("password123")
        db.session.add(u)
        db.session.commit()
        return u.id, u.session_version


def _create_job(app, customer_id, technician_id, status="assigned",
                scheduled_at=None, address="123 Test Street", lock="Deadbolt"):
    with app.app_context():
        booking = Booking(
            customer_id=customer_id,
            service_type="Key Replacement",
            scheduled_at=scheduled_at or datetime.fromisoformat("2026-06-18T09:30:00+00:00"),
            status="confirmed",
            customer_address=address,
            lock_specification=lock,
        )
        db.session.add(booking)
        db.session.flush()
        job = Job(booking_id=booking.id, technician_id=technician_id, status=status)
        db.session.add(job)
        db.session.commit()
        return job.id


def _login(client, user_id, session_version, role):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = session_version
        sess["role"] = role
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


# --------------------------------------------------------------------------- #
# job_detail gate
# --------------------------------------------------------------------------- #

def test_assignee_active_job_shows_address_and_audits(app, client):
    cust, _ = _create_user(app, "cust")
    tech, tsv = _create_user(app, "tech", role="Technician")
    job_id = _create_job(app, cust, tech, status="in_progress")

    _login(client, tech, tsv, "Technician")
    resp = client.get(f"/service/jobs/{job_id}")

    assert resp.status_code == 200
    assert b"123 Test Street" in resp.data
    assert b"Deadbolt" in resp.data
    with app.app_context():
        audits = AuditLog.query.filter_by(action="ADDRESS_ACCESSED", target_id=job_id).all()
        assert len(audits) == 1
        assert audits[0].actor_id == tech


def test_assigned_status_also_shows_address(app, client):
    # SR-12 counts "assigned" as active — the address must be visible BEFORE
    # the technician accepts (so they can travel to the job).
    cust, _ = _create_user(app, "cust")
    tech, tsv = _create_user(app, "tech", role="Technician")
    job_id = _create_job(app, cust, tech, status="assigned")

    _login(client, tech, tsv, "Technician")
    resp = client.get(f"/service/jobs/{job_id}")

    assert resp.status_code == 200
    assert b"123 Test Street" in resp.data


def test_assignee_completed_job_hides_address_and_no_audit(app, client):
    cust, _ = _create_user(app, "cust")
    tech, tsv = _create_user(app, "tech", role="Technician")
    job_id = _create_job(app, cust, tech, status="completed")

    _login(client, tech, tsv, "Technician")
    resp = client.get(f"/service/jobs/{job_id}")

    assert resp.status_code == 200
    assert b"123 Test Street" not in resp.data
    assert b"Deadbolt" not in resp.data
    assert b"Hidden" in resp.data
    with app.app_context():
        assert AuditLog.query.filter_by(action="ADDRESS_ACCESSED", target_id=job_id).count() == 0


def test_non_assignee_technician_cannot_open_job(app, client):
    cust, _ = _create_user(app, "cust")
    tech_a, _ = _create_user(app, "techa", role="Technician")
    tech_b, tbv = _create_user(app, "techb", role="Technician")
    job_id = _create_job(app, cust, tech_a, status="in_progress")

    _login(client, tech_b, tbv, "Technician")
    resp = client.get(f"/service/jobs/{job_id}")

    assert resp.status_code == 404


def test_admin_can_view_address_even_when_completed(app, client):
    cust, _ = _create_user(app, "cust")
    tech, _ = _create_user(app, "tech", role="Technician")
    admin, asv = _create_user(app, "admin", role="Admin")
    job_id = _create_job(app, cust, tech, status="completed")

    _login(client, admin, asv, "Admin")
    resp = client.get(f"/service/jobs/{job_id}")

    assert resp.status_code == 200
    assert b"123 Test Street" in resp.data


# --------------------------------------------------------------------------- #
# technician schedule gate
# --------------------------------------------------------------------------- #

def test_schedule_hides_completed_job_address(app, client):
    cust, _ = _create_user(app, "cust")
    tech, tsv = _create_user(app, "tech", role="Technician")
    _create_job(app, cust, tech, status="in_progress",
                scheduled_at=datetime.fromisoformat("2026-06-18T09:00:00+00:00"),
                address="11 Active Ave")
    _create_job(app, cust, tech, status="completed",
                scheduled_at=datetime.fromisoformat("2026-06-18T11:00:00+00:00"),
                address="22 Done Drive")

    _login(client, tech, tsv, "Technician")
    resp = client.get("/jobs/schedule?start=2026-06-18&end=2026-06-18")

    assert resp.status_code == 200
    assert b"11 Active Ave" in resp.data        # active job → address shown
    assert b"22 Done Drive" not in resp.data    # completed → hidden
    assert b"Hidden" in resp.data
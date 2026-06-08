from datetime import datetime, timezone

from app.extensions import db
from app.models import AuditLog, Booking, Job, User


def create_user(username, role):
    user = User(
        username=username,
        email=f"{username}@example.com",
        role=role,
        is_verified=True,
        is_active=True,
    )
    user.set_password("correct horse battery staple")
    db.session.add(user)
    return user


def create_job(customer, technician, service_type="Key Replacement", status="assigned"):
    booking = Booking(
        customer=customer,
        service_type=service_type,
        scheduled_at=datetime(2026, 6, 12, 9, 30, tzinfo=timezone.utc),
        status="assigned",
        customer_address="123 Test Street",
        lock_specification="Deadbolt",
    )
    job = Job(
        booking=booking,
        technician=technician,
        status=status,
    )
    db.session.add_all([booking, job])
    return job


def login_as(client, user):
    with client.session_transaction() as sess:
        sess["user_id"] = user.id
        sess["role"] = user.role
        sess["session_version"] = user.session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


def test_technician_job_list_shows_only_their_active_jobs(client):
    customer = create_user("customer", "Customer")
    tech_a = create_user("tech-a", "Technician")
    tech_b = create_user("tech-b", "Technician")
    own_job = create_job(customer, tech_a, service_type="Lockout Assistance")
    other_job = create_job(customer, tech_b, service_type="Nametag Engraving")
    completed_job = create_job(customer, tech_a, service_type="Completed Job", status="completed")
    db.session.commit()

    login_as(client, tech_a)
    response = client.get("/service/jobs")

    assert response.status_code == 200
    assert own_job.id.encode() in response.data
    assert b"Lockout Assistance" in response.data
    assert other_job.id.encode() not in response.data
    assert b"Nametag Engraving" not in response.data
    assert completed_job.id.encode() not in response.data
    assert b"Completed Job" not in response.data
    assert b"123 Test Street" not in response.data
    assert b"Deadbolt" not in response.data


def test_technician_can_filter_completed_jobs(client):
    customer = create_user("customer", "Customer")
    tech = create_user("tech", "Technician")
    completed_job = create_job(customer, tech, service_type="Completed Job", status="completed")
    db.session.commit()

    login_as(client, tech)
    response = client.get("/service/jobs?status=completed")

    assert response.status_code == 200
    assert completed_job.id.encode() in response.data
    assert b"Completed Job" in response.data


def test_job_detail_requires_technician_owner(client):
    customer = create_user("customer", "Customer")
    tech_a = create_user("tech-a", "Technician")
    tech_b = create_user("tech-b", "Technician")
    job = create_job(customer, tech_a)
    db.session.commit()

    login_as(client, tech_b)
    response = client.get(f"/service/jobs/{job.id}")

    assert response.status_code == 404


def test_non_technician_cannot_access_job_routes(client):
    customer = create_user("customer", "Customer")
    tech = create_user("tech", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, customer)

    assert client.get("/service/jobs").status_code == 403
    assert client.get(f"/service/jobs/{job.id}").status_code == 403


def test_technician_can_update_valid_status_and_audit_is_written(client):
    customer = create_user("customer", "Customer")
    tech = create_user("tech", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, tech)
    response = client.post(
        f"/service/jobs/{job.id}/status",
        data={"status": "in_progress"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    db.session.refresh(job)
    assert job.status == "in_progress"
    assert job.started_at is not None

    entry = db.session.query(AuditLog).filter_by(
        action="job.status_updated",
        target_type="Job",
        target_id=job.id,
    ).one()
    assert entry.actor_id == tech.id
    assert entry.details["previous_status"] == "assigned"
    assert entry.details["new_status"] == "in_progress"
    assert entry.details["booking_id"] == job.booking_id


def test_invalid_status_transition_is_rejected(client):
    customer = create_user("customer", "Customer")
    tech = create_user("tech", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, tech)
    response = client.post(
        f"/service/jobs/{job.id}/status",
        data={"status": "completed"},
    )

    assert response.status_code == 400
    db.session.refresh(job)
    assert job.status == "assigned"
    assert db.session.query(AuditLog).count() == 0

"""Tests for W6-10 remaining scope: job log (FR-31) + technician cancel request (FR-34).

The inventory-request part of W6-10 is already covered elsewhere (Bryan's W7-08).
"""

from datetime import datetime, timezone

from app.extensions import db
from app.models import AuditLog, Booking, Job, JobCancellationRequest, JobLog, User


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


def create_job(customer, technician, status="in_progress"):
    booking = Booking(
        customer=customer,
        service_type="Key Replacement",
        scheduled_at=datetime(2026, 6, 12, 9, 30, tzinfo=timezone.utc),
        status="confirmed",
        customer_address="123 Test Street",
        lock_specification="Deadbolt",
    )
    job = Job(booking=booking, technician=technician, status=status)
    db.session.add_all([booking, job])
    db.session.flush()  # populate UUID primary keys so job.id is usable
    return job


def login_as(client, user):
    with client.session_transaction() as sess:
        sess["user_id"] = user.id
        sess["role"] = user.role
        sess["session_version"] = user.session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


# --------------------------------------------------------------------------- #
# Job log (FR-31)
# --------------------------------------------------------------------------- #
def test_technician_can_add_job_log_attributed_server_side(client):
    customer = create_user("cust", "Customer")
    tech = create_user("tech", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, tech)
    resp = client.post(
        f"/service/jobs/{job.id}/logs",
        data={"body": "Drilled the old lock and fitted a replacement cylinder."},
    )

    assert resp.status_code == 302
    entries = db.session.query(JobLog).filter_by(job_id=job.id).all()
    assert len(entries) == 1
    # Attribution comes from the session, never the client.
    assert entries[0].author_id == tech.id
    assert "replacement cylinder" in entries[0].body
    assert db.session.query(AuditLog).filter_by(action="job.log_added").count() == 1


def test_empty_job_log_is_rejected(client):
    customer = create_user("cust2", "Customer")
    tech = create_user("tech2", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, tech)
    resp = client.post(f"/service/jobs/{job.id}/logs", data={"body": "   "})

    assert resp.status_code == 302
    assert db.session.query(JobLog).count() == 0


def test_job_log_visible_to_owner_and_admin_but_not_customer(client):
    customer = create_user("cust3", "Customer")
    tech = create_user("tech3", "Technician")
    admin = create_user("admin3", "Admin")
    job = create_job(customer, tech)
    db.session.add(JobLog(job_id=job.id, author_id=tech.id, body="Observed worn strike plate."))
    db.session.commit()

    login_as(client, tech)
    assert b"Observed worn strike plate." in client.get(f"/service/jobs/{job.id}").data

    login_as(client, admin)
    assert b"Observed worn strike plate." in client.get(f"/service/jobs/{job.id}").data

    # Customers cannot reach the job detail page at all (logs never leave the server).
    login_as(client, customer)
    assert client.get(f"/service/jobs/{job.id}").status_code == 403


def test_other_technician_cannot_log_on_unowned_job(client):
    customer = create_user("cust4", "Customer")
    tech_a = create_user("tech4a", "Technician")
    tech_b = create_user("tech4b", "Technician")
    job = create_job(customer, tech_a)
    db.session.commit()

    login_as(client, tech_b)
    resp = client.post(f"/service/jobs/{job.id}/logs", data={"body": "Sneaky note"})

    assert resp.status_code == 404
    assert db.session.query(JobLog).count() == 0


def test_admin_and_customer_cannot_post_job_log(client):
    customer = create_user("cust5", "Customer")
    tech = create_user("tech5", "Technician")
    admin = create_user("admin5", "Admin")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, admin)
    assert client.post(f"/service/jobs/{job.id}/logs", data={"body": "x"}).status_code == 403
    login_as(client, customer)
    assert client.post(f"/service/jobs/{job.id}/logs", data={"body": "x"}).status_code == 403
    assert db.session.query(JobLog).count() == 0


def test_anonymous_cannot_post_job_log(client):
    customer = create_user("cust6", "Customer")
    tech = create_user("tech6", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    resp = client.post(f"/service/jobs/{job.id}/logs", data={"body": "x"})
    assert resp.status_code == 302  # redirected to login
    assert db.session.query(JobLog).count() == 0


def test_no_edit_or_delete_route_for_job_logs(client):
    # Append-only: there must be no edit/delete endpoint for job logs.
    rules = [r.rule for r in client.application.url_map.iter_rules()]
    assert not any("logs" in r and ("delete" in r or "edit" in r) for r in rules)


# --------------------------------------------------------------------------- #
# Technician cancel request (FR-34)
# --------------------------------------------------------------------------- #
def test_technician_cancel_request_creates_pending_without_cancelling(client):
    customer = create_user("cust7", "Customer")
    tech = create_user("tech7", "Technician")
    job = create_job(customer, tech, status="in_progress")
    db.session.commit()

    login_as(client, tech)
    resp = client.post(
        f"/service/jobs/{job.id}/cancel-request",
        data={"reason": "Customer not on site and unreachable."},
    )

    assert resp.status_code == 302
    cr = db.session.query(JobCancellationRequest).filter_by(job_id=job.id).one()
    assert cr.status == JobCancellationRequest.STATUS_PENDING
    assert cr.technician_id == tech.id
    # The job is NOT cancelled - it stays active until an admin approves.
    refreshed = db.session.get(Job, job.id)
    assert refreshed.status == "in_progress"
    assert db.session.query(AuditLog).filter_by(action="job.cancellation_requested").count() == 1


def test_duplicate_pending_cancellation_is_blocked(client):
    customer = create_user("cust8", "Customer")
    tech = create_user("tech8", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, tech)
    data = {"reason": "Wrong parts supplied."}
    client.post(f"/service/jobs/{job.id}/cancel-request", data=data)
    client.post(f"/service/jobs/{job.id}/cancel-request", data=data)

    assert db.session.query(JobCancellationRequest).filter_by(job_id=job.id).count() == 1


def test_cancel_request_requires_reason(client):
    customer = create_user("cust9", "Customer")
    tech = create_user("tech9", "Technician")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, tech)
    resp = client.post(f"/service/jobs/{job.id}/cancel-request", data={"reason": ""})

    assert resp.status_code == 302
    assert db.session.query(JobCancellationRequest).count() == 0


def test_cancel_request_visible_to_admin(client):
    customer = create_user("cust10", "Customer")
    tech = create_user("tech10", "Technician")
    admin = create_user("admin10", "Admin")
    job = create_job(customer, tech)
    db.session.add(
        JobCancellationRequest(
            job_id=job.id,
            technician_id=tech.id,
            reason="Unsafe access conditions on site.",
            status=JobCancellationRequest.STATUS_PENDING,
        )
    )
    db.session.commit()

    login_as(client, admin)
    assert b"Unsafe access conditions on site." in client.get(f"/service/jobs/{job.id}").data


def test_admin_and_anonymous_cannot_request_cancellation(client):
    customer = create_user("cust11", "Customer")
    tech = create_user("tech11", "Technician")
    admin = create_user("admin11", "Admin")
    job = create_job(customer, tech)
    db.session.commit()

    login_as(client, admin)
    assert client.post(f"/service/jobs/{job.id}/cancel-request", data={"reason": "x"}).status_code == 403
    with client.session_transaction() as sess:
        sess.clear()
    assert client.post(f"/service/jobs/{job.id}/cancel-request", data={"reason": "x"}).status_code == 302
    assert db.session.query(JobCancellationRequest).count() == 0

"""W7-06 — Admin booking reassignment + review moderation (edit).

Reassignment overrides auto-allocation by moving an active job to another
technician; doing so revokes the previous technician's address access (via the
W6-07 gate) and grants it to the new one, and is audit-logged. Review edit lets
an admin clean a flagged review's text and publish it, also logged.
"""
from datetime import datetime, timezone

from app.extensions import db
from app.models import AuditLog, Booking, Job, Review, User


def _create_user(app, username, role="Customer"):
    with app.app_context():
        u = User(username=username, email=f"{username}@example.com",
                 role=role, is_verified=True, is_active=True)
        u.set_password("password123")
        db.session.add(u)
        db.session.commit()
        return u.id, u.session_version


def _create_active_job(app, customer_id, technician_id, status="in_progress"):
    with app.app_context():
        booking = Booking(
            customer_id=customer_id,
            service_type="Key Replacement",
            scheduled_at=datetime(2026, 6, 20, 9, 0, tzinfo=timezone.utc),
            status="confirmed",
            customer_address="123 Test Street",
            lock_specification="Deadbolt",
        )
        db.session.add(booking)
        db.session.flush()
        job = Job(booking_id=booking.id, technician_id=technician_id, status=status)
        db.session.add(job)
        db.session.commit()
        return booking.id, job.id


def _create_flagged_review(app, customer_id):
    with app.app_context():
        review = Review(
            customer_id=customer_id,
            rating=1,
            body="this is a damn terrible service",
            status=Review.STATUS_FLAGGED,
            is_verified_purchase=True,
        )
        db.session.add(review)
        db.session.commit()
        return review.id


def _login(client, user_id, session_version, role):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = session_version
        sess["role"] = role
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


# --------------------------------------------------------------------------- #
# Booking reassignment
# --------------------------------------------------------------------------- #

def test_admin_reassign_revokes_old_tech_grants_new_and_logs(app, client):
    cust, _ = _create_user(app, "cust")
    tech_a, av = _create_user(app, "techa", role="Technician")
    tech_b, bv = _create_user(app, "techb", role="Technician")
    admin, adv = _create_user(app, "admin", role="Admin")
    booking_id, job_id = _create_active_job(app, cust, tech_a, status="in_progress")

    # Baseline: Tech A (assignee, active) can see the job + address.
    _login(client, tech_a, av, "Technician")
    assert client.get(f"/service/jobs/{job_id}").status_code == 200

    # Admin reassigns to Tech B.
    _login(client, admin, adv, "Admin")
    resp = client.post(f"/admin/bookings/{booking_id}/reassign",
                       data={"technician_id": tech_b}, follow_redirects=False)
    assert resp.status_code == 302

    with app.app_context():
        job = db.session.get(Job, job_id)
        assert job.technician_id == tech_b          # existing job moved, not duplicated
        assert job.status == "assigned"             # reset for re-acceptance
        audits = AuditLog.query.filter_by(action="BOOKING_REASSIGNED", target_id=job_id).all()
        assert len(audits) == 1
        assert audits[0].details["previous_technician_id"] == tech_a
        assert audits[0].details["new_technician_id"] == tech_b

    # Revocation: Tech A can no longer open the job; Tech B now can + sees address.
    _login(client, tech_a, av, "Technician")
    assert client.get(f"/service/jobs/{job_id}").status_code == 404
    _login(client, tech_b, bv, "Technician")
    resp = client.get(f"/service/jobs/{job_id}")
    assert resp.status_code == 200
    assert b"123 Test Street" in resp.data


def test_reassign_rejects_completed_job(app, client):
    cust, _ = _create_user(app, "cust")
    tech_a, _ = _create_user(app, "techa", role="Technician")
    tech_b, _ = _create_user(app, "techb", role="Technician")
    admin, adv = _create_user(app, "admin", role="Admin")
    booking_id, job_id = _create_active_job(app, cust, tech_a, status="completed")

    _login(client, admin, adv, "Admin")
    client.post(f"/admin/bookings/{booking_id}/reassign",
                data={"technician_id": tech_b}, follow_redirects=True)

    with app.app_context():
        assert db.session.get(Job, job_id).technician_id == tech_a  # unchanged


def test_reassign_requires_admin(app, client):
    cust, _ = _create_user(app, "cust")
    tech_a, av = _create_user(app, "techa", role="Technician")
    tech_b, _ = _create_user(app, "techb", role="Technician")
    booking_id, _ = _create_active_job(app, cust, tech_a)

    _login(client, tech_a, av, "Technician")  # a technician, not an admin
    resp = client.post(f"/admin/bookings/{booking_id}/reassign", data={"technician_id": tech_b})
    assert resp.status_code == 403


# --------------------------------------------------------------------------- #
# Review moderation — edit
# --------------------------------------------------------------------------- #

def test_admin_edit_review_publishes_and_logs(app, client):
    cust, _ = _create_user(app, "cust")
    admin, adv = _create_user(app, "admin", role="Admin")
    review_id = _create_flagged_review(app, cust)

    _login(client, admin, adv, "Admin")
    resp = client.post(f"/admin/reviews/{review_id}/edit",
                       data={"body": "cleaned up service review"}, follow_redirects=False)
    assert resp.status_code == 302

    with app.app_context():
        review = db.session.get(Review, review_id)
        assert review.body == "cleaned up service review"
        assert review.status == Review.STATUS_APPROVED
        audits = AuditLog.query.filter_by(action="review.moderation_edited", target_id=review_id).all()
        assert len(audits) == 1


def test_edit_review_rejects_empty_body(app, client):
    cust, _ = _create_user(app, "cust")
    admin, adv = _create_user(app, "admin", role="Admin")
    review_id = _create_flagged_review(app, cust)

    _login(client, admin, adv, "Admin")
    client.post(f"/admin/reviews/{review_id}/edit", data={"body": "   "}, follow_redirects=True)

    with app.app_context():
        assert db.session.get(Review, review_id).status == Review.STATUS_FLAGGED  # unchanged
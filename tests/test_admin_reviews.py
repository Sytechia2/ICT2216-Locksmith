"""Tests for the admin review moderation queue (W7-01 Option 1 follow-up).

Clean reviews auto-publish at submission; profanity-flagged reviews land in the
admin queue here for approve (publish) / reject. Includes an XSS-escaping check.
"""

from datetime import datetime, timezone
from decimal import Decimal

from app.extensions import db
from app.models import AuditLog, Product, Review
from app.models.user import User

from tests.factories import login as login_as, make_product, make_review, make_user


def create_user(username, role):
    return make_user(username, role, password="correct horse battery staple",
                     is_staff=False, commit=False)


def create_product(name="Queue Lock"):
    return make_product(name, description="x", price=Decimal("10.00"), commit=False)


def create_review(customer, product, body="This is a flagged review body.",
                  status=Review.STATUS_FLAGGED):
    return make_review(customer, product=product, body=body, status=status, commit=False)


def test_admin_sees_flagged_review_in_queue(client):
    admin = create_user("mod_admin", "Admin")
    customer = create_user("mod_cust", "Customer")
    product = create_product()
    review = create_review(customer, product, body="Unique flagged text marker.")
    db.session.commit()

    login_as(client, admin)
    resp = client.get("/admin/reviews")

    assert resp.status_code == 200
    assert b"Unique flagged text marker." in resp.data
    assert review.id.encode() in resp.data


def test_admin_approve_publishes_review(client):
    admin = create_user("mod_admin2", "Admin")
    customer = create_user("mod_cust2", "Customer")
    product = create_product("Approve Lock")
    review = create_review(customer, product)
    db.session.commit()
    review_id = review.id

    login_as(client, admin)
    resp = client.post(f"/admin/reviews/{review_id}/approve")

    assert resp.status_code == 302
    assert db.session.get(Review, review_id).status == Review.STATUS_APPROVED
    assert db.session.query(AuditLog).filter_by(action="review.moderation_approved").count() == 1


def test_admin_reject_hides_review(client):
    admin = create_user("mod_admin3", "Admin")
    customer = create_user("mod_cust3", "Customer")
    product = create_product("Reject Lock")
    review = create_review(customer, product)
    db.session.commit()
    review_id = review.id

    login_as(client, admin)
    resp = client.post(f"/admin/reviews/{review_id}/reject")

    assert resp.status_code == 302
    assert db.session.get(Review, review_id).status == Review.STATUS_REJECTED
    assert db.session.query(AuditLog).filter_by(action="review.moderation_rejected").count() == 1


def test_moderating_a_non_flagged_review_is_rejected(client):
    admin = create_user("mod_admin4", "Admin")
    customer = create_user("mod_cust4", "Customer")
    product = create_product("Already Lock")
    review = create_review(customer, product, status=Review.STATUS_APPROVED)
    db.session.commit()

    login_as(client, admin)
    assert client.post(f"/admin/reviews/{review.id}/approve").status_code == 400


def test_non_admins_cannot_access_or_moderate(client):
    admin = create_user("mod_admin5", "Admin")
    customer = create_user("mod_cust5", "Customer")
    tech = create_user("mod_tech5", "Technician")
    product = create_product("RBAC Lock")
    review = create_review(customer, product)
    db.session.commit()

    # Customer and Technician are denied the queue and the actions.
    login_as(client, customer)
    assert client.get("/admin/reviews").status_code == 403
    assert client.post(f"/admin/reviews/{review.id}/approve").status_code == 403

    login_as(client, tech)
    assert client.get("/admin/reviews").status_code == 403

    # Anonymous is redirected to login.
    with client.session_transaction() as sess:
        sess.clear()
    assert client.get("/admin/reviews").status_code == 302

    # Nothing changed the review.
    assert db.session.get(Review, review.id).status == Review.STATUS_FLAGGED


def test_review_body_is_escaped_in_queue_xss(client):
    admin = create_user("mod_admin6", "Admin")
    customer = create_user("mod_cust6", "Customer")
    product = create_product("XSS Lock")
    create_review(customer, product, body="<script>alert('xss')</script> nice lock")
    db.session.commit()

    login_as(client, admin)
    resp = client.get("/admin/reviews")

    assert resp.status_code == 200
    # Escaped, inert text is present; the raw executable tag is NOT.
    assert b"&lt;script&gt;" in resp.data
    assert b"<script>alert('xss')</script>" not in resp.data

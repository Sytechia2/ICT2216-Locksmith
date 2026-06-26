"""Verified-purchase review submission.

Covers the eligibility rules: product/service verified-purchase success and
failure, duplicate prevention, direct-POST bypass attempts, authentication,
customer-only access, review history, separation-of-duties (admin/technician
denied), and CSRF protection on the review route.
"""
import pytest
import tempfile

from app import create_app
from app.extensions import db
from app.models import Review

from tests._review_helpers import (
    _create_completed_product_order,
    _create_completed_service,
    _create_incomplete_service,
    _create_product,
    _create_user,
    _login,
    _product_payload,
    _service_payload,
)


def test_product_review_success(app, client):
    cid, sv = _create_user(app, "cust_ok", "cust_ok@example.com")
    product_id = _create_completed_product_order(app, cid)
    _login(client, cid, sv)

    resp = client.post("/reviews/new", data=_product_payload(product_id))

    assert resp.status_code == 302
    with app.app_context():
        review = db.session.query(Review).filter_by(customer_id=cid, product_id=product_id).one()
        assert review.is_verified_purchase is True
        assert review.status == Review.STATUS_APPROVED
        assert review.rating == 5


def test_product_review_denied_without_purchase(app, client):
    cid, sv = _create_user(app, "cust_no", "cust_no@example.com")
    product_id = _create_product(app, name="Unbought Lock")
    _login(client, cid, sv)

    resp = client.post("/reviews/new", data=_product_payload(product_id))

    assert resp.status_code == 403
    with app.app_context():
        assert db.session.query(Review).count() == 0


def test_service_review_success(app, client):
    cid, sv = _create_user(app, "svc_ok", "svc_ok@example.com")
    tech_id, _ = _create_user(app, "tech_a", "tech_a@example.com", role="Technician")
    booking_id = _create_completed_service(app, cid, tech_id)
    _login(client, cid, sv)

    resp = client.post("/reviews/new", data=_service_payload(booking_id))

    assert resp.status_code == 302
    with app.app_context():
        review = db.session.query(Review).filter_by(customer_id=cid, booking_id=booking_id).one()
        assert review.is_verified_purchase is True
        assert review.status == Review.STATUS_APPROVED


def test_customer_cannot_review_same_product_twice(app, client):
    cid, sv = _create_user(app, "dup_product", "dup_product@example.com")
    product_id = _create_completed_product_order(app, cid, name="Duplicate Product Lock")
    _login(client, cid, sv)

    first = client.post("/reviews/new", data=_product_payload(product_id))
    second = client.post("/reviews/new", data=_product_payload(product_id, body="Trying to review this product again."))

    assert first.status_code == 302
    assert second.status_code == 400
    with app.app_context():
        assert db.session.query(Review).filter_by(customer_id=cid, product_id=product_id).count() == 1


def test_customer_cannot_review_same_service_twice(app, client):
    cid, sv = _create_user(app, "dup_service", "dup_service@example.com")
    tech_id, _ = _create_user(app, "dup_service_tech", "dup_service_tech@example.com", role="Technician")
    booking_id = _create_completed_service(app, cid, tech_id)
    _login(client, cid, sv)

    first = client.post("/reviews/new", data=_service_payload(booking_id))
    second = client.post("/reviews/new", data=_service_payload(booking_id, body="Trying to review this service again."))

    assert first.status_code == 302
    assert second.status_code == 400
    with app.app_context():
        assert db.session.query(Review).filter_by(customer_id=cid, booking_id=booking_id).count() == 1


def test_service_review_denied_when_not_completed(app, client):
    cid, sv = _create_user(app, "svc_no", "svc_no@example.com")
    tech_id, _ = _create_user(app, "tech_b", "tech_b@example.com", role="Technician")
    booking_id = _create_incomplete_service(app, cid, tech_id)
    _login(client, cid, sv)

    resp = client.post("/reviews/new", data=_service_payload(booking_id))

    assert resp.status_code == 403
    with app.app_context():
        assert db.session.query(Review).count() == 0


def test_direct_post_bypass_rejected(app, client):
    cid, sv = _create_user(app, "bypass", "bypass@example.com")
    # Product exists but was never purchased; attacker forges a "purchased" flag.
    product_id = _create_product(app, name="Forged Target")
    other_id, _ = _create_user(app, "victim", "victim@example.com")
    other_tech, _ = _create_user(app, "tech_c", "tech_c@example.com", role="Technician")
    victim_booking = _create_completed_service(app, other_id, other_tech)
    _login(client, cid, sv)

    # Forged product review.
    payload = _product_payload(product_id)
    payload["is_verified_purchase"] = "true"
    payload["status"] = "approved"
    resp = client.post("/reviews/new", data=payload)
    assert resp.status_code == 403

    # Attempt to ride another customer's completed booking.
    resp2 = client.post("/reviews/new", data=_service_payload(victim_booking))
    assert resp2.status_code == 403

    with app.app_context():
        assert db.session.query(Review).count() == 0


def test_anonymous_cannot_access_reviews(app, client):
    product_id = _create_product(app, name="Guest Lock")

    get_resp = client.get("/reviews/new")
    post_resp = client.post("/reviews/new", data=_product_payload(product_id))

    assert get_resp.status_code == 302
    assert "/auth/login" in get_resp.headers["Location"]
    assert post_resp.status_code == 302
    with app.app_context():
        assert db.session.query(Review).count() == 0


def test_customer_can_open_review_page(app, client):
    cid, sv = _create_user(app, "page_cust", "page_cust@example.com")
    _login(client, cid, sv)

    resp = client.get("/reviews/new")

    assert resp.status_code == 200
    assert b"Write a review" in resp.data


def test_customer_can_view_review_history(app, client):
    cid, sv = _create_user(app, "history_cust", "history_cust@example.com")
    product_id = _create_completed_product_order(app, cid, name="History Lock")
    _login(client, cid, sv)
    client.post("/reviews/new", data=_product_payload(product_id, body="This product worked very well."))

    resp = client.get("/reviews/")

    assert resp.status_code == 200
    assert b"My reviews" in resp.data
    assert b"History Lock" in resp.data
    assert b"This product worked very well." in resp.data
    assert b"Products you can review" in resp.data


def test_admin_denied(app, client):
    aid, sv = _create_user(app, "admin_u", "admin_u@example.com", role="Admin")
    product_id = _create_completed_product_order(app, aid, name="Admin Lock")
    _login(client, aid, sv)

    assert client.get("/reviews/new").status_code == 403
    post_resp = client.post("/reviews/new", data=_product_payload(product_id))
    assert post_resp.status_code == 403
    with app.app_context():
        assert db.session.query(Review).count() == 0


def test_technician_denied(app, client):
    tid, sv = _create_user(app, "tech_u", "tech_u@example.com", role="Technician")
    _login(client, tid, sv)

    assert client.get("/reviews/new").status_code == 403
    post_resp = client.post(
        "/reviews/new",
        data={"target_type": "product", "product_id": "x", "rating": "5", "body": "Nice lock indeed."},
    )
    assert post_resp.status_code == 403


# CSRF protection remains intact on the review route.
@pytest.fixture
def csrf_app():
    class CSRFConfig:
        DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        SECRET_KEY = "test-secret"
        WTF_CSRF_ENABLED = True
        SESSION_TYPE = "filesystem"
        SESSION_FILE_DIR = tempfile.mkdtemp()
        SESSION_USE_SIGNER = True
        SESSION_PERMANENT = False
        RATELIMIT_ENABLED = False

    app = create_app(CSRFConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def test_csrf_protection_blocks_tokenless_post(csrf_app):
    app = csrf_app
    client = app.test_client()
    cid, sv = _create_user(app, "csrf_user", "csrf_user@example.com")
    product_id = _create_completed_product_order(app, cid, name="CSRF Lock")
    _login(client, cid, sv)

    resp = client.post("/reviews/new", data=_product_payload(product_id))

    assert resp.status_code == 400
    with app.app_context():
        assert db.session.query(Review).count() == 0

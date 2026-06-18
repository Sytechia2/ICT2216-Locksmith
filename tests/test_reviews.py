"""Tests for W7-01: verified-purchase reviews + profanity filter.

Covers all twelve required scenarios:
  1.  product verified-purchase success
  2.  product verified-purchase failure
  3.  completed service review success
  4.  completed service review failure
  5.  direct POST bypass attempt
  6.  profanity rejection mode (Option A)
  7.  profanity moderation mode (Option B)
  8.  rate-limit enforcement (SR-18: 5/account/hour)
  9.  authentication requirement
  10. customer-only access
  11. admin denied
  12. technician denied
"""

import io
import tempfile
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from PIL import Image

from app import create_app
from app.extensions import db, limiter
from app.models import AuditLog, Booking, Job, Order, OrderItem, Product, Review
from app.models.user import User


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _create_user(app, username, email, role="Customer"):
    with app.app_context():
        user = User(username=username, email=email, is_verified=True, role=role)
        user.set_password("password123")
        db.session.add(user)
        db.session.commit()
        return user.id, user.session_version


def _login(client, user_id, session_version):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


def _create_product(app, name="Padlock"):
    with app.app_context():
        product = Product(
            name=name,
            slug=name.lower().replace(" ", "-"),
            category="Locks",
            description="Test product",
            price=Decimal("49.90"),
            stock_quantity=5,
            is_active=True,
        )
        db.session.add(product)
        db.session.commit()
        return product.id


def _create_completed_product_order(app, customer_id, name="Deadbolt"):
    """A product the customer bought on a COMPLETED order (review-eligible)."""
    with app.app_context():
        product = Product(
            name=name,
            slug=name.lower().replace(" ", "-"),
            category="Locks",
            description="Test product",
            price=Decimal("49.90"),
            stock_quantity=5,
            is_active=True,
        )
        db.session.add(product)
        db.session.flush()
        order = Order(
            customer_id=customer_id,
            status="completed",
            shipping_address="123 Main St",
            total_amount=Decimal("49.90"),
        )
        db.session.add(order)
        db.session.flush()
        db.session.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=1,
                unit_price=Decimal("49.90"),
            )
        )
        db.session.commit()
        return product.id


def _create_completed_service(app, customer_id, technician_id, service_type="Lock Rekey"):
    with app.app_context():
        booking = Booking(
            customer_id=customer_id,
            service_type=service_type,
            scheduled_at=datetime.now(timezone.utc),
            status="confirmed",
            customer_address="1 Service Lane",
        )
        db.session.add(booking)
        db.session.flush()
        db.session.add(
            Job(
                booking_id=booking.id,
                technician_id=technician_id,
                status="completed",
                completed_at=datetime.now(timezone.utc),
            )
        )
        db.session.commit()
        return booking.id


def _create_incomplete_service(app, customer_id, technician_id):
    with app.app_context():
        booking = Booking(
            customer_id=customer_id,
            service_type="Lock Rekey",
            scheduled_at=datetime.now(timezone.utc),
            status="confirmed",
            customer_address="1 Service Lane",
        )
        db.session.add(booking)
        db.session.flush()
        db.session.add(
            Job(
                booking_id=booking.id,
                technician_id=technician_id,
                status="in_progress",
            )
        )
        db.session.commit()
        return booking.id


def _product_payload(product_id, body="This lock is solid and well made."):
    return {"target_type": "product", "product_id": product_id, "rating": "5", "body": body}


def _service_payload(booking_id, body="Great service, very professional work."):
    return {"target_type": "service", "booking_id": booking_id, "rating": "4", "body": body}


def _png_upload():
    image_bytes = io.BytesIO()
    Image.new("RGB", (8, 8), color="white").save(image_bytes, format="PNG")
    image_bytes.seek(0)
    return image_bytes


def _jpeg_upload_with_exif():
    image_bytes = io.BytesIO()
    image = Image.new("RGB", (8, 8), color="white")
    exif = Image.Exif()
    exif[0x010E] = "Customer review photo"
    image.save(image_bytes, format="JPEG", exif=exif)
    image_bytes.seek(0)
    return image_bytes


# --------------------------------------------------------------------------- #
# 1. Product verified-purchase success
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# 2. Product verified-purchase failure
# --------------------------------------------------------------------------- #
def test_product_review_denied_without_purchase(app, client):
    cid, sv = _create_user(app, "cust_no", "cust_no@example.com")
    product_id = _create_product(app, name="Unbought Lock")
    _login(client, cid, sv)

    resp = client.post("/reviews/new", data=_product_payload(product_id))

    assert resp.status_code == 403
    with app.app_context():
        assert db.session.query(Review).count() == 0


# --------------------------------------------------------------------------- #
# 3. Completed service review success
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# 4. Completed service review failure
# --------------------------------------------------------------------------- #
def test_service_review_denied_when_not_completed(app, client):
    cid, sv = _create_user(app, "svc_no", "svc_no@example.com")
    tech_id, _ = _create_user(app, "tech_b", "tech_b@example.com", role="Technician")
    booking_id = _create_incomplete_service(app, cid, tech_id)
    _login(client, cid, sv)

    resp = client.post("/reviews/new", data=_service_payload(booking_id))

    assert resp.status_code == 403
    with app.app_context():
        assert db.session.query(Review).count() == 0


# --------------------------------------------------------------------------- #
# 5. Direct POST bypass attempt (no qualifying purchase, forged flag ignored)
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# 6. Profanity rejection mode (Option A)
# --------------------------------------------------------------------------- #
def test_profanity_reject_mode(app, client):
    app.config["REVIEW_PROFANITY_MODE"] = "reject"
    cid, sv = _create_user(app, "prof_rej", "prof_rej@example.com")
    product_id = _create_completed_product_order(app, cid, name="Reject Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data=_product_payload(product_id, body="This is absolute shit, terrible."),
    )

    assert resp.status_code == 400
    with app.app_context():
        assert db.session.query(Review).count() == 0
        rejected = db.session.query(AuditLog).filter_by(action="review.rejected").one()
        assert rejected.details["reason"] == "profanity"


# --------------------------------------------------------------------------- #
# 7. Profanity moderation mode (Option B, default)
# --------------------------------------------------------------------------- #
def test_profanity_moderate_mode(app, client):
    app.config["REVIEW_PROFANITY_MODE"] = "moderate"
    cid, sv = _create_user(app, "prof_mod", "prof_mod@example.com")
    product_id = _create_completed_product_order(app, cid, name="Moderate Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data=_product_payload(product_id, body="This is absolute shit, terrible."),
    )

    assert resp.status_code == 302
    with app.app_context():
        review = db.session.query(Review).filter_by(customer_id=cid).one()
        assert review.status == Review.STATUS_FLAGGED
        assert review.is_verified_purchase is True
        flagged = db.session.query(AuditLog).filter_by(action="review.flagged").one()
        assert flagged.details["status"] == Review.STATUS_FLAGGED


# --------------------------------------------------------------------------- #
# 8. Rate-limit enforcement (SR-18: 5 reviews / account / hour)
# --------------------------------------------------------------------------- #
@pytest.fixture
def rate_limited_app():
    class RLConfig:
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        SECRET_KEY = "test-secret"
        WTF_CSRF_ENABLED = False
        SESSION_TYPE = "filesystem"
        SESSION_FILE_DIR = tempfile.mkdtemp()
        SESSION_USE_SIGNER = True
        SESSION_PERMANENT = False
        RATELIMIT_ENABLED = True
        RATELIMIT_STORAGE_URI = "memory://"

    app = create_app(RLConfig)
    with app.app_context():
        db.create_all()
        try:
            limiter.reset()
        except Exception:
            pass
        yield app
        db.session.remove()
        db.drop_all()


def test_rate_limit_enforced(rate_limited_app):
    app = rate_limited_app
    client = app.test_client()
    cid, sv = _create_user(app, "rl_user", "rl_user@example.com")
    product_ids = [
        _create_completed_product_order(app, cid, name=f"RL Lock {idx}")
        for idx in range(6)
    ]
    _login(client, cid, sv)

    first_five = [
        client.post(
            "/reviews/new",
            data=_product_payload(product_ids[idx], body=f"Good reliable lock number {idx}."),
        ).status_code
        for idx in range(5)
    ]
    assert all(status == 302 for status in first_five)

    sixth = client.post(
        "/reviews/new",
        data=_product_payload(product_ids[5], body="Good reliable lock number six."),
    )
    assert sixth.status_code == 429


# --------------------------------------------------------------------------- #
# 9. Authentication requirement
# --------------------------------------------------------------------------- #
def test_anonymous_cannot_access_reviews(app, client):
    product_id = _create_product(app, name="Guest Lock")

    get_resp = client.get("/reviews/new")
    post_resp = client.post("/reviews/new", data=_product_payload(product_id))

    assert get_resp.status_code == 302
    assert "/auth/login" in get_resp.headers["Location"]
    assert post_resp.status_code == 302
    with app.app_context():
        assert db.session.query(Review).count() == 0


# --------------------------------------------------------------------------- #
# 10. Customer-only access (the eligible customer can reach the page)
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# 11. Admin denied (separation of duties, SR-13)
# --------------------------------------------------------------------------- #
def test_admin_denied(app, client):
    aid, sv = _create_user(app, "admin_u", "admin_u@example.com", role="Admin")
    product_id = _create_completed_product_order(app, aid, name="Admin Lock")
    _login(client, aid, sv)

    assert client.get("/reviews/new").status_code == 403
    post_resp = client.post("/reviews/new", data=_product_payload(product_id))
    assert post_resp.status_code == 403
    with app.app_context():
        assert db.session.query(Review).count() == 0


# --------------------------------------------------------------------------- #
# 12. Technician denied (separation of duties, SR-13)
# --------------------------------------------------------------------------- #
def test_technician_denied(app, client):
    tid, sv = _create_user(app, "tech_u", "tech_u@example.com", role="Technician")
    _login(client, tid, sv)

    assert client.get("/reviews/new").status_code == 403
    post_resp = client.post(
        "/reviews/new",
        data={"target_type": "product", "product_id": "x", "rating": "5", "body": "Nice lock indeed."},
    )
    assert post_resp.status_code == 403


# --------------------------------------------------------------------------- #
# Bonus: CSRF protection remains intact on the review route
# --------------------------------------------------------------------------- #
@pytest.fixture
def csrf_app():
    class CSRFConfig:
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


# --------------------------------------------------------------------------- #
# W7-02. Optional review image upload reuses the shared Pillow re-encode path
# --------------------------------------------------------------------------- #
def test_product_review_can_attach_optional_image(app, client, tmp_path, monkeypatch):
    from app.blueprints import reviews as reviews_module

    monkeypatch.setattr(reviews_module, "REVIEW_UPLOAD_DIR", str(tmp_path))
    cid, sv = _create_user(app, "review_img", "review_img@example.com")
    product_id = _create_completed_product_order(app, cid, name="Image Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data={**_product_payload(product_id), "image": (_png_upload(), "review.png")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    with app.app_context():
        review = db.session.query(Review).filter_by(customer_id=cid).one()
        assert review.image_path is not None
        assert (tmp_path / review.image_path).exists()
        entry = db.session.query(AuditLog).filter_by(action="review.created").one()
        assert entry.details["image_attached"] is True


def test_jpeg_review_image_is_reencoded_without_exif(app, client, tmp_path, monkeypatch):
    from app.blueprints import reviews as reviews_module

    monkeypatch.setattr(reviews_module, "REVIEW_UPLOAD_DIR", str(tmp_path))
    cid, sv = _create_user(app, "review_exif", "review_exif@example.com")
    product_id = _create_completed_product_order(app, cid, name="Exif Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data={**_product_payload(product_id), "image": (_jpeg_upload_with_exif(), "review.jpg")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    with app.app_context():
        review = db.session.query(Review).filter_by(customer_id=cid).one()
        saved_image = Image.open(tmp_path / review.image_path)
        assert saved_image.getexif() == {}


def test_review_image_upload_rejects_magic_byte_mismatch(app, client, tmp_path, monkeypatch):
    from app.blueprints import reviews as reviews_module

    monkeypatch.setattr(reviews_module, "REVIEW_UPLOAD_DIR", str(tmp_path))
    cid, sv = _create_user(app, "review_bad", "review_bad@example.com")
    product_id = _create_completed_product_order(app, cid, name="Bad Image Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data={**_product_payload(product_id), "image": (io.BytesIO(b"not an image"), "review.png")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 400
    with app.app_context():
        assert db.session.query(Review).count() == 0

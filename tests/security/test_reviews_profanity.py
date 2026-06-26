"""Review profanity handling and rate limiting.

Profanity reject mode (Option A) refuses the submission; moderate mode (Option B,
default) flags it for the admin queue. Rate limiting enforces SR-18 (5 reviews
per account per hour).
"""
import tempfile

import pytest

from app import create_app
from app.extensions import db, limiter
from app.models import AuditLog, Review

from tests._review_helpers import (
    _create_completed_product_order,
    _create_user,
    _login,
    _product_payload,
)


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


# Rate-limit enforcement (SR-18: 5 reviews / account / hour).
@pytest.fixture
def rate_limited_app():
    class RLConfig:
        DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        RATELIMIT_ENABLED = True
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

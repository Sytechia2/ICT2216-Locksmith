import tempfile
from datetime import date, datetime, timezone
from unittest.mock import patch

import pyotp
import pytest

from app import create_app
from app.extensions import db
from app.models.user import User


class ProfileTestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "profile-test-secret"
    WTF_CSRF_ENABLED = False
    SESSION_TYPE = "filesystem"
    SESSION_FILE_DIR = tempfile.mkdtemp()
    SESSION_USE_SIGNER = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    MAIL_SUPPRESS_SEND = True
    HIBP_LIST_PATH = ""
    RATELIMIT_ENABLED = False


@pytest.fixture
def app():
    application = create_app(ProfileTestConfig)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    with app.test_client() as c:
        yield c


def make_user(app, **overrides):
    data = {
        "username": "profileuser",
        "email": "profile@example.com",
        "first_name": "Profile",
        "last_name": "User",
        "phone": "+6591234567",
        "address": "123 Test St",
        "date_of_birth": date(2000, 1, 1),
        "is_verified": True,
        "role": "Customer",
    }
    data.update(overrides)
    with app.app_context():
        user = User(**data)
        user.set_password("CurrentPass123")
        db.session.add(user)
        db.session.commit()
        return user.id


def login_session(client, app, user_id):
    with app.app_context():
        user = db.session.get(User, user_id)
        version = user.session_version
    now = datetime.now(timezone.utc).isoformat()
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = version
        sess["created_at"] = now
        sess["last_active"] = now


def test_profile_requires_login(client):
    resp = client.get("/auth/profile")
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_profile_page_shows_account_security(client, app):
    user_id = make_user(app)
    login_session(client, app, user_id)
    resp = client.get("/auth/profile")
    assert resp.status_code == 200
    assert b"Profile details" in resp.data
    assert b"Verified" in resp.data
    assert b"Customer" in resp.data


def test_update_profile_details_requires_current_password(client, app):
    user_id = make_user(app)
    login_session(client, app, user_id)
    resp = client.post(
        "/auth/profile/details",
        data={
            "first_name": "New",
            "last_name": "Name",
            "phone": "+6587654321",
            "address": "456 Updated St",
            "date_of_birth": "1999-02-03",
            "current_password": "wrong",
        },
    )
    assert resp.status_code == 400
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.first_name == "Profile"


def test_update_profile_details_saves_fields(client, app):
    user_id = make_user(app)
    login_session(client, app, user_id)
    resp = client.post(
        "/auth/profile/details",
        data={
            "first_name": "New",
            "last_name": "Name",
            "phone": "+6587654321",
            "address": "456 Updated St",
            "date_of_birth": "1999-02-03",
            "current_password": "CurrentPass123",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.first_name == "New"
        assert user.last_name == "Name"
        assert user.full_name == "New Name"
        assert user.address == "456 Updated St"
        assert user.date_of_birth == date(1999, 2, 3)


def test_email_change_requires_reverification(client, app):
    user_id = make_user(app)
    login_session(client, app, user_id)
    with patch("app.controllers.auth_controller.send_verification_email") as verify_mail:
        with patch("app.controllers.auth_controller.send_email") as security_mail:
            resp = client.post(
                "/auth/profile/email",
                data={
                    "email": "new-profile@example.com",
                    "current_password": "CurrentPass123",
                },
                follow_redirects=True,
            )
    assert resp.status_code == 200
    verify_mail.assert_called_once()
    security_mail.assert_called_once()
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.email == "new-profile@example.com"
        assert user.is_verified is False
        assert user.verification_token_hash is not None


def test_password_change_increments_session_version(client, app):
    user_id = make_user(app)
    login_session(client, app, user_id)
    with app.app_context():
        before = db.session.get(User, user_id).session_version
    with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
        resp = client.post(
            "/auth/profile/password",
            data={
                "current_password": "CurrentPass123",
                "password": "NewPassword123",
                "confirm_password": "NewPassword123",
            },
            follow_redirects=True,
        )

    assert resp.status_code == 200
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.session_version == before + 1
        assert user.check_password("NewPassword123")


def test_customer_can_disable_totp_with_password_and_code(client, app):
    secret = pyotp.random_base32()
    user_id = make_user(app, totp_enabled=True, totp_secret=secret)
    login_session(client, app, user_id)
    resp = client.post(
        "/auth/profile/2fa/disable",
        data={
            "current_password": "CurrentPass123",
            "token": pyotp.TOTP(secret).now(),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.totp_enabled is False
        assert user.totp_secret is None


def test_admin_cannot_disable_totp(client, app):
    secret = pyotp.random_base32()
    user_id = make_user(app, role="Admin", totp_enabled=True, totp_secret=secret)
    login_session(client, app, user_id)
    resp = client.post(
        "/auth/profile/2fa/disable",
        data={
            "current_password": "CurrentPass123",
            "token": pyotp.TOTP(secret).now(),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.totp_enabled is True


def test_delete_account_soft_anonymises_pii(client, app):
    secret = pyotp.random_base32()
    user_id = make_user(app, totp_enabled=True, totp_secret=secret)
    login_session(client, app, user_id)
    resp = client.post(
        "/auth/profile/delete",
        data={
            "current_password": "CurrentPass123",
            "token": pyotp.TOTP(secret).now(),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.is_active is False
        assert user.password_hash is None
        assert user.first_name is None
        assert user.phone is None
        assert user.address is None
        assert user.email.startswith("deleted-")

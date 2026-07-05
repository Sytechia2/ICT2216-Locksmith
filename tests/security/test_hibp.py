"""
Tests for HIBP Pwned Passwords API integration.
Run: pytest tests/test_hibp.py -v
"""
import hashlib
import tempfile
import pytest
from unittest.mock import patch, MagicMock

import requests

from app.utils.hibp import is_pwned_password


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sha1(password: str) -> str:
    return hashlib.sha1(password.encode()).hexdigest().upper()


def _mock_response(text: str, status_code: int = 200):
    mock = MagicMock()
    mock.text = text
    mock.status_code = status_code
    mock.raise_for_status.return_value = None
    return mock


# ---------------------------------------------------------------------------
# Unit tests — is_pwned_password()
# ---------------------------------------------------------------------------

class TestIsPwnedPasswordUnit:

    def test_breached_password_returns_true(self):
        """API returns matching suffix with count > 0 — must return True."""
        sha1 = _sha1("password")
        suffix = sha1[5:]
        mock_resp = _mock_response(f"AABBCC1122334455667788990011223344:5\n{suffix}:3861493\nZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ:1\n")
        with patch("app.utils.hibp.requests.get", return_value=mock_resp):
            assert is_pwned_password("password") is True

    def test_clean_password_returns_false(self):
        """API response does not contain the suffix — must return False."""
        mock_resp = _mock_response("AABBCC1122334455667788990011223344:5\nDDEEFF9988776655443322110099887766:1\n")
        with patch("app.utils.hibp.requests.get", return_value=mock_resp):
            assert is_pwned_password("X#mK9@pL2qRz") is False

    def test_padding_entry_with_zero_count_ignored(self):
        """Suffix matches but count is 0 (HIBP padding) — must return False."""
        sha1 = _sha1("password")
        suffix = sha1[5:]
        mock_resp = _mock_response(f"{suffix}:0\n")
        with patch("app.utils.hibp.requests.get", return_value=mock_resp):
            assert is_pwned_password("password") is False

    def test_api_failure_blocks_password(self):
        """Network error must return True (fail-secure — block the password)."""
        with patch("app.utils.hibp.requests.get", side_effect=requests.RequestException("timeout")):
            assert is_pwned_password("anypassword") is True

    def test_http_error_blocks_password(self):
        """Non-2xx HTTP response must return True (fail-secure)."""
        mock_resp = _mock_response("", status_code=503)
        mock_resp.raise_for_status.side_effect = requests.HTTPError("503")
        with patch("app.utils.hibp.requests.get", return_value=mock_resp):
            assert is_pwned_password("anypassword") is True

    def test_api_key_header_sent_when_provided(self):
        """When api_key is given, hibp-api-key header must be included."""
        mock_resp = _mock_response("AABBCC1122334455667788990011223344:5\n")
        with patch("app.utils.hibp.requests.get", return_value=mock_resp) as mock_get:
            is_pwned_password("somepassword", api_key="mykey123")
            _, kwargs = mock_get.call_args
            assert kwargs["headers"]["hibp-api-key"] == "mykey123"

    def test_no_api_key_header_when_empty(self):
        """When api_key is empty, hibp-api-key header must NOT be present."""
        mock_resp = _mock_response("AABBCC1122334455667788990011223344:5\n")
        with patch("app.utils.hibp.requests.get", return_value=mock_resp) as mock_get:
            is_pwned_password("somepassword", api_key="")
            _, kwargs = mock_get.call_args
            assert "hibp-api-key" not in kwargs["headers"]

    def test_only_prefix_sent_in_url(self):
        """Only the first 5 chars of the SHA-1 hash are sent to the API."""
        sha1 = _sha1("password")
        prefix = sha1[:5]
        mock_resp = _mock_response("")
        with patch("app.utils.hibp.requests.get", return_value=mock_resp) as mock_get:
            is_pwned_password("password")
            url = mock_get.call_args[0][0]
            assert url.endswith(prefix)
            assert len(url.split("/")[-1]) == 5


# ---------------------------------------------------------------------------
# Integration tests — routes call HIBP and block/allow accordingly
# ---------------------------------------------------------------------------

from app import create_app
from app.extensions import db
from app.models.user import User
from datetime import datetime


class HibpIntegrationConfig:
    DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "hibp-test-secret"
    WTF_CSRF_ENABLED = False
    SESSION_TYPE = "filesystem"
    SESSION_FILE_DIR = tempfile.mkdtemp()
    SESSION_USE_SIGNER = True
    SESSION_PERMANENT = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    MAIL_SERVER = "localhost"
    MAIL_SUPPRESS_SEND = True
    HIBP_API_KEY = ""
    RATELIMIT_STORAGE_URI = "memory://"
    RATELIMIT_ENABLED = False


@pytest.fixture(scope="module")
def app():
    application = create_app(HibpIntegrationConfig)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    with app.test_client() as c:
        yield c


@pytest.fixture(autouse=True)
def clean_db(app):
    yield
    with app.app_context():
        for u in User.query.all():
            db.session.delete(u)
        db.session.commit()


REG_DATA = {
    "username":         "testuser",
    "email":            "test@example.com",
    "password":         "Test@1234567",
    "confirm_password": "Test@1234567",
    "first_name":       "Test",
    "last_name":        "User",
    "phone":            "+6591234567",
    "address":          "123 Test St",
    "date_of_birth":    "2000-01-01",
}


def do_register(client, **overrides):
    data = {**REG_DATA, **overrides}
    with patch("app.controllers.auth_controller.send_verification_email"):
        return client.post("/auth/register", data=data, follow_redirects=True)


def make_verified_user(app, email="reset@example.com", password="Test@12345"):
    with app.app_context():
        u = User(
            username="resetuser", email=email,
            first_name="Reset", last_name="User",
            phone="+6591234567", address="123 St",
            date_of_birth=datetime(2000, 1, 1).date(),
            is_verified=True, role="Customer",
        )
        u.set_password(password)
        db.session.add(u)
        db.session.commit()


class TestHibpRouteIntegration:

    def test_register_blocks_breached_password(self, client):
        """Registration must be rejected when HIBP flags the password."""
        with patch("app.controllers.auth_controller.is_pwned_password", return_value=True):
            resp = do_register(client, password="Password123!", confirm_password="Password123!")
        assert b"breach" in resp.data.lower()

    def test_register_allows_clean_password(self, client):
        """Registration must succeed when HIBP does not flag the password."""
        with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp = do_register(client)
        assert b"breach" not in resp.data.lower()

    def test_reset_password_blocks_breached_password(self, client, app):
        """Password reset must be rejected when HIBP flags the new password."""
        import hashlib, secrets
        from datetime import timezone
        make_verified_user(app)
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with app.app_context():
            u = User.query.filter_by(email="reset@example.com").first()
            u.reset_token_hash = token_hash
            u.reset_token_expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + \
                __import__("datetime").timedelta(hours=1)
            db.session.commit()
        with patch("app.controllers.auth_controller.is_pwned_password", return_value=True):
            resp = client.post(
                f"/auth/reset-password/{token}",
                data={"password": "Password123!", "confirm_password": "Password123!"},
                follow_redirects=True,
            )
        assert b"breach" in resp.data.lower()

    def test_change_password_blocks_breached_password(self, client, app):
        """Profile password change must be rejected when HIBP flags the new password."""
        make_verified_user(app)
        # Log in first
        client.post("/auth/login", data={"email": "reset@example.com", "password": "Test@12345"})
        with patch("app.controllers.auth_controller.is_pwned_password", return_value=True):
            resp = client.post(
                "/auth/profile/password",
                                data={
                    "current_password": "Test@12345",
                    "password": "Br3ach3dP@ssword",
                    "confirm_password": "Br3ach3dP@ssword",
                },
                follow_redirects=True,
            )
        assert b"breach" in resp.data.lower()

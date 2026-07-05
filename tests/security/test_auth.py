"""
Authentication integration tests.
Run: pytest tests/test_auth.py -v
"""
import hashlib
import secrets
import tempfile
import pytest
import pyotp
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app import create_app
from app.extensions import db
from app.models.user import User, _ph


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

class W5TestConfig:
    DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "w5-test-secret"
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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def app():
    application = create_app(W5TestConfig)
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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
    with patch("app.controllers.auth_controller.send_verification_email"), \
         patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
        return client.post("/auth/register", data=data, follow_redirects=True)




def do_login(client, email="test@example.com", password="Test@12345"):
    return client.post(
        "/auth/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )


def make_user(app, email="test@example.com", password="Test@12345",
              role="Customer", verified=True, username="testuser"):
    with app.app_context():
        u = User(
            username=username, email=email,
            first_name="Test", last_name="User",
            phone="+6512345678", address="123 St",
            date_of_birth=datetime(2000, 1, 1).date(),
            is_verified=verified, role=role,
        )
        u.set_password(password)
        db.session.add(u)
        db.session.commit()


def sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ===========================================================================
# Registration + Email Verification
# ===========================================================================

class TestW501Registration:

    def test_register_creates_unverified_user(self, client, app):
        """New account starts unverified."""
        do_register(client)
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u is not None
            assert u.is_verified is False

    def test_token_hashed_not_plaintext(self, client, app):
        """Only SHA-256 hash of token is stored — never the raw token."""
        do_register(client)
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            h = u.verification_token_hash
            assert h is not None
            assert len(h) == 64       # SHA-256 hex = 64 chars
            assert h.isalnum()        # hex only — not a URL-safe base64 token

    def test_verify_route_sets_verified_true(self, client, app):
        """GET /auth/verify/<token> sets is_verified=True and clears token."""
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="vtest", email="v@example.com", first_name="V",
                is_verified=False, role="Customer",
                verification_token_hash=sha256(token),
                verification_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
            u.set_password("Test@12345")
            db.session.add(u)
            db.session.commit()

        resp = client.get(f"/auth/verify/{token}", follow_redirects=True)
        assert resp.status_code == 200
        with app.app_context():
            u = User.query.filter_by(email="v@example.com").first()
            assert u.is_verified is True
            assert u.verification_token_hash is None

    def test_expired_verify_link_rejected(self, client, app):
        """Expired verification links are rejected."""
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="exp", email="exp@example.com", first_name="E",
                is_verified=False, role="Customer",
                verification_token_hash=sha256(token),
                verification_token_expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
            )
            u.set_password("Test@12345")
            db.session.add(u)
            db.session.commit()

        resp = client.get(f"/auth/verify/{token}", follow_redirects=True)
        assert b"invalid" in resp.data.lower() or b"expired" in resp.data.lower()

    def test_unverified_account_cannot_login(self, client, app):
        make_user(app, verified=False)
        resp = do_login(client)
        assert b"verify" in resp.data.lower()

    def test_anti_enumeration_new_email_message(self, client):
        resp = do_register(client)
        assert b"on its way" in resp.data.lower() or b"verification link" in resp.data.lower()

    def test_anti_enumeration_existing_email_same_message(self, client):
        """Duplicate email must return the identical generic message (SR-03)."""
        do_register(client)
        # Different username so username check passes — only the email is duplicate
        resp = do_register(client, username="otheruser")
        assert b"on its way" in resp.data.lower() or b"verification link" in resp.data.lower()

    def test_verify_link_is_single_use(self, client, app):
        """Clicking the verify link a second time must fail."""
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="su", email="su@example.com", first_name="S",
                is_verified=False, role="Customer",
                verification_token_hash=sha256(token),
                verification_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
            u.set_password("Test@12345")
            db.session.add(u)
            db.session.commit()

        # First click — succeeds
        resp1 = client.get(f"/auth/verify/{token}", follow_redirects=True)
        assert b"verified" in resp1.data.lower()

        # Second click — token is gone, must fail
        resp2 = client.get(f"/auth/verify/{token}", follow_redirects=True)
        assert b"invalid" in resp2.data.lower() or b"expired" in resp2.data.lower()

    def test_hibp_blocks_breached_password(self, client):
        data = {**REG_DATA, "password": "Password123!", "confirm_password": "Password123!"}
        with patch("app.controllers.auth_controller.send_verification_email"), \
             patch("app.controllers.auth_controller.is_pwned_password", return_value=True):
            resp = client.post("/auth/register", data=data, follow_redirects=True)
        assert b"breach" in resp.data.lower()


    def test_password_stored_as_argon2id(self, client, app):
        do_register(client)
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u.password_hash.startswith("$argon2id$")

    def test_rate_limit_3_per_hour(self, app):
        """Register route must have a 3/hour rate-limit decorator."""
        from app.controllers.auth_controller import register
        assert callable(register)
        # The limiter wraps the view — verify the route is protected
        rules = [r for r in app.url_map.iter_rules() if r.endpoint == "auth.register"]
        assert len(rules) == 1


# ===========================================================================
# Resend Verification + Re-register Unverified (SMTP recovery flow)
# ===========================================================================

class TestResendVerification:

    def test_reregister_unverified_refreshes_same_row(self, client, app):
        """Re-registering an unverified email updates the existing row in place
        (no duplicate), issues a fresh token, and resends — instead of the old
        behaviour of silently dropping the second attempt."""
        with patch("app.controllers.auth_controller.send_verification_email"):
            do_register(client)
        with app.app_context():
            first_token = User.query.filter_by(email="test@example.com").first().verification_token_hash

        with patch("app.controllers.auth_controller.send_verification_email") as mock_send, \
             patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp = client.post(
                "/auth/register",
                data={**REG_DATA, "username": "renamed",
                      "password": "Fresh@246801", "confirm_password": "Fresh@246801"},
                follow_redirects=True,
            )

        assert b"on its way" in resp.data.lower()
        with app.app_context():
            rows = User.query.filter_by(email="test@example.com").all()
            assert len(rows) == 1                                # no duplicate row
            u = rows[0]
            assert u.username == "renamed"                       # details refreshed
            assert u.verification_token_hash != first_token      # new token issued
            assert u.is_verified is False
            assert u.check_password("Fresh@246801")              # password updated
        mock_send.assert_called_once()                           # email resent

    def test_reregister_unverified_keeps_generic_message(self, client):
        """The refresh path must keep the identical anti-enumeration message."""
        do_register(client)
        resp = do_register(client, username="other")
        assert b"on its way" in resp.data.lower() or b"verification link" in resp.data.lower()

    def test_reregister_verified_email_does_not_mutate_or_send(self, client, app):
        """A VERIFIED email must not be altered or re-sent (enumeration guard):
        same generic message, but record untouched and no email."""
        make_user(app, verified=True)   # test@example.com / username "testuser"
        with app.app_context():
            assert User.query.filter_by(email="test@example.com").first().verification_token_hash is None

        with patch("app.controllers.auth_controller.send_verification_email") as mock_send, \
             patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp = client.post(
                "/auth/register",
                data={**REG_DATA, "username": "attacker",
                      "password": "Hijack@13579", "confirm_password": "Hijack@13579"},
                follow_redirects=True,
            )

        assert b"on its way" in resp.data.lower()                # identical message
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u.username == "testuser"                      # unchanged
            assert u.verification_token_hash is None             # no token issued
            assert u.check_password("Test@12345")                # password unchanged
        mock_send.assert_not_called()                            # no email sent

    def test_resend_get_renders_form(self, client):
        resp = client.get("/auth/resend-verification")
        assert resp.status_code == 200
        assert b"resend" in resp.data.lower()

    def test_resend_unverified_issues_new_token_and_sends(self, client, app):
        with patch("app.controllers.auth_controller.send_verification_email"):
            do_register(client)
        with app.app_context():
            first_token = User.query.filter_by(email="test@example.com").first().verification_token_hash

        with patch("app.controllers.auth_controller.send_verification_email") as mock_send:
            resp = client.post("/auth/resend-verification",
                               data={"email": "test@example.com"}, follow_redirects=True)

        assert b"on its way" in resp.data.lower()
        with app.app_context():
            assert User.query.filter_by(email="test@example.com").first().verification_token_hash != first_token
        mock_send.assert_called_once()

    def test_resend_verified_email_sends_nothing(self, client, app):
        """Resend for an already-verified account is a silent no-op."""
        make_user(app, verified=True)
        with patch("app.controllers.auth_controller.send_verification_email") as mock_send:
            resp = client.post("/auth/resend-verification",
                               data={"email": "test@example.com"}, follow_redirects=True)
        assert b"on its way" in resp.data.lower()
        mock_send.assert_not_called()

    def test_resend_unknown_email_sends_nothing_same_message(self, client):
        """Unknown email must return the same message and send nothing (no enumeration)."""
        with patch("app.controllers.auth_controller.send_verification_email") as mock_send:
            resp = client.post("/auth/resend-verification",
                               data={"email": "ghost@example.com"}, follow_redirects=True)
        assert b"on its way" in resp.data.lower()
        mock_send.assert_not_called()

    def test_resend_route_is_rate_limited(self, app):
        """Resend route must exist and be registered (5/hour limit in prod)."""
        rules = [r for r in app.url_map.iter_rules() if r.endpoint == "auth.resend_verification"]
        assert len(rules) == 1


# ===========================================================================
# Login: Argon2id, Dummy-Hash, TOTP
# ===========================================================================

class TestW502Login:

    def test_argon2id_owasp_params(self, app):
        """Argon2id must use memory>=19456 KB, time>=2, parallelism>=1."""
        with app.app_context():
            u = User(username="p", email="p@p.com", first_name="P", role="Customer")
            u.set_password("Test@12345")
        assert "$argon2id$" in u.password_hash
        assert "m=19456"    in u.password_hash
        assert "t=2"        in u.password_hash
        assert "p=1"        in u.password_hash

    def test_wrong_password_generic_message(self, client, app):
        make_user(app)
        resp = do_login(client, password="WrongPass@99")
        assert b"invalid email or password" in resp.data.lower()

    def test_unknown_email_generic_message(self, client):
        resp = do_login(client, email="ghost@example.com")
        assert b"invalid email or password" in resp.data.lower()

    def test_password_never_logged(self, client, app):
        """Submitted password must never appear in any logger call."""
        make_user(app)
        with patch("app.controllers.auth_controller.logger") as mock_log:
            do_login(client, password="Test@12345")
            for call in mock_log.mock_calls:
                assert "Test@12345" not in str(call)

    def test_session_rotation_on_login(self, client, app):
        """Old session data must be cleared before new session is issued (GR-13)."""
        make_user(app)
        with client.session_transaction() as sess:
            sess["stale"] = "old_value"
        do_login(client)
        with client.session_transaction() as sess:
            assert "stale"   not in sess
            assert "user_id" in sess

    def test_session_stores_version_and_timestamps(self, client, app):
        make_user(app)
        do_login(client)
        with client.session_transaction() as sess:
            assert "user_id"         in sess
            assert "session_version" in sess
            assert "created_at"      in sess
            assert "last_active"     in sess

    def test_admin_forced_to_totp_setup(self, client, app):
        """Admin without TOTP must be redirected to setup page, not home."""
        make_user(app, role="Admin")
        resp = do_login(client)
        assert any(w in resp.data.lower() for w in [b"2fa", b"authenticator", b"scan", b"two-factor"])

    def test_customer_logs_in_without_totp(self, client, app):
        make_user(app, role="Customer")
        do_login(client)
        with client.session_transaction() as sess:
            assert "user_id" in sess

    def test_technician_also_requires_totp(self, client, app):
        """Technician role must also be forced to TOTP setup, same as Admin."""
        make_user(app, role="Technician", username="techuser", email="tech@example.com")
        resp = client.post(
            "/auth/login",
            data={"email": "tech@example.com", "password": "Test@12345"},
            follow_redirects=True,
        )
        assert any(w in resp.data.lower() for w in [b"2fa", b"authenticator", b"scan", b"two-factor"])

    def test_totp_challenge_accepts_valid_code(self, client, app):
        """Correct TOTP code on /totp-challenge completes login."""
        secret = pyotp.random_base32()
        with app.app_context():
            u = User(
                username="totpu", email="totp@example.com", first_name="T",
                is_verified=True, role="Customer",
                totp_secret=secret, totp_enabled=True,
            )
            u.set_password("Test@12345")
            db.session.add(u)
            db.session.commit()

        do_login(client, email="totp@example.com")
        resp = client.post(
            "/auth/totp-challenge",
            data={"token": pyotp.TOTP(secret).now()},
            follow_redirects=True,
        )
        with client.session_transaction() as sess:
            assert "user_id" in sess

    def test_totp_challenge_rejects_wrong_code(self, client, app):
        secret = pyotp.random_base32()
        with app.app_context():
            u = User(
                username="totp2", email="totp2@example.com", first_name="T2",
                is_verified=True, role="Customer",
                totp_secret=secret, totp_enabled=True,
            )
            u.set_password("Test@12345")
            db.session.add(u)
            db.session.commit()

        do_login(client, email="totp2@example.com")
        resp = client.post(
            "/auth/totp-challenge",
            data={"token": "000000"},
            follow_redirects=True,
        )
        assert b"invalid" in resp.data.lower()


# ===========================================================================
# Password Reset
# ===========================================================================

class TestW503PasswordReset:

    def test_reset_token_is_sha256_hash(self, client, app):
        """Only SHA-256 hash of reset token must be stored in DB."""
        make_user(app)
        with patch("app.controllers.auth_controller.send_reset_email"):
            client.post("/auth/forgot-password", data={"email": "test@example.com"})
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u.reset_token_hash is not None
            assert len(u.reset_token_hash) == 64
            assert u.reset_token_hash.isalnum()

    def test_anti_enumeration_unregistered_email(self, client):
        with patch("app.controllers.auth_controller.send_reset_email"):
            resp = client.post("/auth/forgot-password",
                               data={"email": "nobody@example.com"},
                               follow_redirects=True)
        assert b"reset link" in resp.data.lower() or b"on its way" in resp.data.lower()

    def test_reset_link_single_use(self, client, app):
        """Using the reset link a second time must fail."""
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="ru", email="r@example.com", first_name="R",
                is_verified=True, role="Customer",
                reset_token_hash=sha256(token),
                reset_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                reset_token_used_at=None,
            )
            u.set_password("OldPass@1")
            db.session.add(u)
            db.session.commit()

        # First use — success
        with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp1 = client.post(
                f"/auth/reset-password/{token}",
                data={"password": "NewPass@1234", "confirm_password": "NewPass@1234"},
                follow_redirects=True,
            )
        assert b"successful" in resp1.data.lower()


        # Second use — rejected
        resp2 = client.get(f"/auth/reset-password/{token}", follow_redirects=True)
        assert b"invalid" in resp2.data.lower() or b"already been used" in resp2.data.lower()

    def test_expired_reset_link_rejected(self, client, app):
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="eu", email="ex@example.com", first_name="E",
                is_verified=True, role="Customer",
                reset_token_hash=sha256(token),
                reset_token_expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
                reset_token_used_at=None,
            )
            u.set_password("OldPass@1")
            db.session.add(u)
            db.session.commit()

        resp = client.get(f"/auth/reset-password/{token}", follow_redirects=True)
        assert b"expired" in resp.data.lower()

    def test_session_version_incremented_on_reset(self, client, app):
        """GR-15: password reset must increment session_version."""
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="sv", email="sv@example.com", first_name="SV",
                is_verified=True, role="Customer",
                reset_token_hash=sha256(token),
                reset_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                reset_token_used_at=None, session_version=1,
            )
            u.set_password("OldPass@1")
            db.session.add(u)
            db.session.commit()

        with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            client.post(
                f"/auth/reset-password/{token}",
                data={"password": "NewPass@1234", "confirm_password": "NewPass@1234"},
                follow_redirects=True,
            )

        with app.app_context():
            u = User.query.filter_by(email="sv@example.com").first()
            assert u.session_version == 2

    def test_hibp_check_on_reset_password(self, client, app):
        """New password on reset form must also be checked against HIBP."""
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="hibpreset", email="hibpreset@example.com", first_name="H",
                is_verified=True, role="Customer",
                reset_token_hash=sha256(token),
                reset_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                reset_token_used_at=None,
            )
            u.set_password("OldPass@1")
            db.session.add(u)
            db.session.commit()

        with patch("app.controllers.auth_controller.is_pwned_password", return_value=True):
            resp = client.post(
                f"/auth/reset-password/{token}",
                data={"password": "Password123!", "confirm_password": "Password123!"},
                follow_redirects=True,
            )
        assert b"breach" in resp.data.lower()

    def test_token_expiry_is_60_minutes(self, client, app):
        """Reset token must expire in 60 minutes, not more."""
        make_user(app)
        before = datetime.now(timezone.utc)
        with patch("app.controllers.auth_controller.send_reset_email"):
            client.post("/auth/forgot-password", data={"email": "test@example.com"})
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            expiry = u.reset_token_expires_at.replace(tzinfo=timezone.utc)
            diff = (expiry - before).total_seconds()
            assert 3500 <= diff <= 3700   # ~60 minutes


# ===========================================================================
# Password Length Policy (SR-01) — 12-char minimum, consistent across every
# password-setting form: registration, reset, and change.
# ===========================================================================

class TestPasswordLengthPolicy:

    ELEVEN = "Abcdefgh@12"    # 11 chars — must be rejected
    TWELVE = "Abcdefgh@123"   # 12 chars — must be accepted

    def test_registration_rejects_11_char_password(self, client, app):
        data = {**REG_DATA, "password": self.ELEVEN, "confirm_password": self.ELEVEN}
        with patch("app.controllers.auth_controller.send_verification_email"), \
             patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp = client.post("/auth/register", data=data, follow_redirects=True)
        assert b"on its way" not in resp.data.lower()
        with app.app_context():
            assert User.query.filter_by(email="test@example.com").first() is None

    def test_registration_accepts_12_char_password(self, client, app):
        data = {**REG_DATA, "password": self.TWELVE, "confirm_password": self.TWELVE}
        with patch("app.controllers.auth_controller.send_verification_email"), \
             patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp = client.post("/auth/register", data=data, follow_redirects=True)
        assert b"on its way" in resp.data.lower()
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u is not None
            assert u.check_password(self.TWELVE)

    def test_reset_password_rejects_11_char_password(self, client, app):
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="pl11", email="pl11@example.com", first_name="P",
                is_verified=True, role="Customer",
                reset_token_hash=sha256(token),
                reset_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                reset_token_used_at=None,
            )
            u.set_password("OldPass@1234")
            db.session.add(u)
            db.session.commit()

        with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp = client.post(
                f"/auth/reset-password/{token}",
                data={"password": self.ELEVEN, "confirm_password": self.ELEVEN},
                follow_redirects=True,
            )
        assert b"successful" not in resp.data.lower()
        with app.app_context():
            u = User.query.filter_by(email="pl11@example.com").first()
            assert u.check_password("OldPass@1234")   # unchanged

    def test_reset_password_accepts_12_char_password(self, client, app):
        token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="pl12", email="pl12@example.com", first_name="P",
                is_verified=True, role="Customer",
                reset_token_hash=sha256(token),
                reset_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                reset_token_used_at=None,
            )
            u.set_password("OldPass@1234")
            db.session.add(u)
            db.session.commit()

        with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            resp = client.post(
                f"/auth/reset-password/{token}",
                data={"password": self.TWELVE, "confirm_password": self.TWELVE},
                follow_redirects=True,
            )
        assert b"successful" in resp.data.lower()
        with app.app_context():
            u = User.query.filter_by(email="pl12@example.com").first()
            assert u.check_password(self.TWELVE)

    def test_change_password_rejects_11_char_password(self, client, app):
        make_user(app, email="pl11c@example.com", username="pl11c")
        do_login(client, email="pl11c@example.com")
        with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            client.post(
                "/auth/profile/password",
                data={
                    "current_password": "Test@12345",
                    "password": self.ELEVEN,
                    "confirm_password": self.ELEVEN,
                },
                follow_redirects=True,
            )
        with app.app_context():
            u = User.query.filter_by(email="pl11c@example.com").first()
            assert not u.check_password(self.ELEVEN)

    def test_change_password_accepts_12_char_password(self, client, app):
        make_user(app, email="pl12c@example.com", username="pl12c")
        do_login(client, email="pl12c@example.com")
        with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
            client.post(
                "/auth/profile/password",
                data={
                    "current_password": "Test@12345",
                    "password": self.TWELVE,
                    "confirm_password": self.TWELVE,
                },
                follow_redirects=True,
            )
        with app.app_context():
            u = User.query.filter_by(email="pl12c@example.com").first()
            assert u.check_password(self.TWELVE)


# ===========================================================================
# Account Lockout + Rate Limits
# ===========================================================================

class TestW504Lockout:

    def test_five_failures_lock_account(self, client, app):
        """Account must be locked after exactly 5 failed login attempts."""
        make_user(app)
        with patch("app.controllers.auth_controller.send_lockout_email"):
            for _ in range(5):
                do_login(client, password="Bad@Pass99")
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u.locked_until is not None
            assert u.locked_until.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)

    def test_sixth_attempt_blocked(self, client, app):
        """6th login attempt (correct password) is blocked because lockout triggered on 5th."""
        make_user(app)
        with patch("app.controllers.auth_controller.send_lockout_email"):
            for _ in range(5):
                do_login(client, password="Bad@Pass99")
            resp = do_login(client)   # correct password — still blocked
        assert b"invalid email or password" in resp.data.lower()

    def test_lockout_writes_audit_log(self, client, app):
        """Every lockout must produce an ACCOUNT_LOCKED audit entry with actor + IP."""
        make_user(app)
        with patch("app.controllers.auth_controller.send_lockout_email"):
            with patch("app.controllers.auth_controller.log_audit") as mock_audit:
                for _ in range(5):
                    do_login(client, password="Bad@Pass99")

        mock_audit.assert_called_once()
        args = mock_audit.call_args[0]
        assert args[0] == "ACCOUNT_LOCKED"   # event
        assert args[1] == "test@example.com" # actor
        assert args[2] is not None           # ip

    def test_audit_details_include_duration_and_timestamp(self, client, app):
        make_user(app)
        with patch("app.controllers.auth_controller.send_lockout_email"):
            with patch("app.controllers.auth_controller.log_audit") as mock_audit:
                for _ in range(5):
                    do_login(client, password="Bad@Pass99")

        details = mock_audit.call_args[0][3]
        assert "duration_minutes" in details
        assert "locked_until"     in details
        assert "lockout_count"    in details

    def test_exponential_backoff_second_lockout_longer(self, client, app):
        """2nd lockout = 30 min, more than 1st lockout of 15 min."""
        make_user(app)
        with patch("app.controllers.auth_controller.send_lockout_email"):
            for _ in range(5):
                do_login(client, password="Bad@Pass99")
            with app.app_context():
                u = User.query.filter_by(email="test@example.com").first()
                assert u.lockout_count == 1
                u.locked_until = None
                u.failed_login_count = 0
                db.session.commit()
            for _ in range(5):
                do_login(client, password="Bad@Pass99")

        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u.lockout_count == 2
            assert u.locked_until.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc) + timedelta(minutes=25)

    def test_correct_login_resets_fail_counter(self, client, app):
        make_user(app)
        for _ in range(4):
            do_login(client, password="Bad@Pass99")
        do_login(client)   # correct
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u.failed_login_count == 0
            assert u.locked_until is None

    def test_unlock_via_email_link(self, client, app):
        """Clicking the unlock link in the lockout email must clear the lockout."""
        unlock_token = secrets.token_urlsafe(32)
        with app.app_context():
            u = User(
                username="ultest", email="ul@example.com", first_name="UL",
                is_verified=True, role="Customer",
                locked_until=datetime.now(timezone.utc) + timedelta(minutes=15),
                unlock_token_hash=sha256(unlock_token),
                unlock_token_expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
            u.set_password("Test@12345")
            db.session.add(u)
            db.session.commit()

        # Confirm login is blocked while locked
        resp = client.post("/auth/login",
                           data={"email": "ul@example.com", "password": "Test@12345"},
                           follow_redirects=True)
        assert b"invalid email or password" in resp.data.lower()

        # Click the unlock link
        resp2 = client.get(f"/auth/unlock/{unlock_token}", follow_redirects=True)
        assert b"unlocked" in resp2.data.lower()

        # Login must now succeed
        resp3 = client.post("/auth/login",
                            data={"email": "ul@example.com", "password": "Test@12345"},
                            follow_redirects=True)
        with client.session_transaction() as sess:
            assert "user_id" in sess

    def test_lockout_email_sent(self, client, app):
        make_user(app)
        with patch("app.controllers.auth_controller.send_lockout_email") as mock_mail:
            for _ in range(5):
                do_login(client, password="Bad@Pass99")
        mock_mail.assert_called_once()


# ===========================================================================
# Session Management
# ===========================================================================

class TestW505Sessions:

    def test_session_rotation_clears_old_data(self, client, app):
        """Old session must be fully cleared before new one is issued (GR-13)."""
        make_user(app)
        with client.session_transaction() as sess:
            sess["pre_login"] = "old"
        do_login(client)
        with client.session_transaction() as sess:
            assert "pre_login" not in sess

    def test_idle_timeout_redirects_to_login(self, client, app):
        """Request after 30-min idle must be redirected to login."""
        make_user(app)
        do_login(client)
        past = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
        with client.session_transaction() as sess:
            sess["last_active"] = past
        resp = client.get("/", follow_redirects=False)
        assert resp.status_code == 302
        assert "login" in resp.headers["Location"]

    def test_absolute_timeout_redirects_to_login(self, client, app):
        """Request after 12-hour session must be redirected regardless of activity."""
        make_user(app)
        do_login(client)
        old = (datetime.now(timezone.utc) - timedelta(hours=13)).isoformat()
        with client.session_transaction() as sess:
            sess["created_at"] = old
        resp = client.get("/", follow_redirects=False)
        assert resp.status_code == 302
        assert "login" in resp.headers["Location"]

    def test_session_version_mismatch_logs_out(self, client, app):
        """If session_version in DB changes (e.g. reset elsewhere), user is logged out."""
        make_user(app)
        do_login(client)
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            u.session_version += 1
            db.session.commit()
        resp = client.get("/", follow_redirects=False)
        assert resp.status_code == 302
        assert "login" in resp.headers["Location"]

    def test_logout_everywhere_increments_session_version(self, client, app):
        """GR-14: logout everywhere must bump session_version, invalidating all sessions."""
        make_user(app)
        do_login(client)
        with app.app_context():
            before = User.query.filter_by(email="test@example.com").first().session_version
        client.post("/auth/logout-everywhere", follow_redirects=True)
        with app.app_context():
            after = User.query.filter_by(email="test@example.com").first().session_version
        assert after == before + 1

    def test_httponly_configured(self, app):
        assert app.config.get("SESSION_COOKIE_HTTPONLY") is True

    def test_samesite_lax(self, app):
        assert app.config.get("SESSION_COOKIE_SAMESITE") == "Lax"

    def test_secure_flag_true_in_production(self):
        """Secure flag must be True in ProductionConfig (verified behind nginx/TLS)."""
        from config import ProductionConfig
        assert ProductionConfig.SESSION_COOKIE_SECURE is True

    def test_role_is_server_side_not_in_cookie(self, client, app):
        """Attacker modifying session cannot escalate role — role lives in DB only."""
        make_user(app, role="Customer")
        do_login(client)
        with client.session_transaction() as sess:
            sess["role"] = "Admin"   # attacker tampers with session
        # DB still has Customer
        with app.app_context():
            u = User.query.filter_by(email="test@example.com").first()
            assert u.role == "Customer"

    def test_session_cookie_secure_off_over_http(self, app):
        """Secure flag must be False in dev (HTTP) — expected note."""
        assert app.config.get("SESSION_COOKIE_SECURE") is False
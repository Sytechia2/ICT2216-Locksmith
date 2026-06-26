import pytest
import tempfile

from app import create_app
from app.extensions import db, limiter


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "test-secret"
    WTF_CSRF_ENABLED = False
    SESSION_TYPE = "filesystem"
    SESSION_FILE_DIR = tempfile.mkdtemp()
    SESSION_USE_SIGNER = True
    SESSION_PERMANENT = False
    RATELIMIT_ENABLED = False
    DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


class SecureTestConfig(TestConfig):
    """Hardened test config that mirrors production's defensive toggles.

    The default :class:`TestConfig` disables CSRF and rate limiting so feature
    tests can post freely. That makes those two controls *untestable* under the
    default fixture: a CSRF "rejection" test would pass simply because CSRF is
    off globally, and a rate-limit test would never trip. Security tests that
    assert real enforcement use the ``secure_app`` fixture below instead, which
    turns both controls back on.
    """

    WTF_CSRF_ENABLED = True
    RATELIMIT_ENABLED = True
    RATELIMIT_STORAGE_URI = "memory://"
@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def secure_app():
    """App with CSRF protection and rate limiting actually enabled.

    Used only by the security tests that must observe enforcement (CSRF token
    rejection, 429 on rate-limit breach). The in-memory limiter is reset on
    setup and teardown so per-test counters never bleed across tests.
    """
    app = create_app(SecureTestConfig)
    with app.app_context():
        db.create_all()
        try:
            limiter.reset()
        except Exception:
            pass
        yield app
        try:
            limiter.reset()
        except Exception:
            pass
        db.session.remove()
        db.drop_all()


@pytest.fixture
def secure_client(secure_app):
    return secure_app.test_client()

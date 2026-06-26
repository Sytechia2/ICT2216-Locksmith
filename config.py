import os

basedir = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "change-me-in-production")
    PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "https://localhost")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(basedir, 'app.db')}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    DB_ENCRYPTION_KEY = os.environ.get("DB_ENCRYPTION_KEY")
    WTF_CSRF_ENABLED = True

    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
    TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

    # Flask-Mail
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "localhost")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", 587))
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "true").lower() == "true"
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER", "noreply@locksmith.app")

    # API key for the Have I Been Pwned API (optional, for online checks)
    HIBP_API_KEY = os.environ.get("HIBP_API_KEY", "")


    # Flask-Limiter storage
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")

    # Content Security Policy rollout. Set CSP_REPORT_ONLY=true in production
    # for the initial soak period so violations are reported (via CSP_REPORT_URI)
    # without breaking the page, then switch it off to enforce the policy.
    CSP_REPORT_ONLY = os.environ.get("CSP_REPORT_ONLY", "false").lower() == "true"
    CSP_REPORT_URI = os.environ.get("CSP_REPORT_URI", "")

    # Reviews profanity handling: "moderate" flags the review for the
    # admin moderation queue; "reject" refuses the submission outright.
    REVIEW_PROFANITY_MODE = os.environ.get("REVIEW_PROFANITY_MODE", "moderate")

    # Flask-Session
    SESSION_TYPE = os.environ.get("SESSION_TYPE", "filesystem")
    SESSION_FILE_DIR = os.environ.get(
        "SESSION_FILE_DIR",
        os.path.join(basedir, "instance", "flask_session"),
    )
    SESSION_FILE_THRESHOLD = 100
    SESSION_USE_SIGNER = True
    SESSION_PERMANENT = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"


class DevelopmentConfig(Config):
    DEBUG = True


class TestingConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    SESSION_TYPE = "filesystem"
    SESSION_FILE_DIR = os.path.join(basedir, "instance", "test_flask_session")
    DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" # 32 bytes zero encoded


class ProductionConfig(Config):
    SESSION_COOKIE_SECURE = True

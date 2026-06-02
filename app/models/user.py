from datetime import datetime, timezone
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

from ..extensions import db

_ph = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1)

class User(db.Model):
    __tablename__ = "users"

    id            = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)

    # Profile
    first_name    = db.Column(db.String(50))
    last_name     = db.Column(db.String(50))
    phone         = db.Column(db.String(20))
    address       = db.Column(db.String(255))
    date_of_birth = db.Column(db.Date)

    # Verification — is_verified blocks login until email is clicked
    is_verified                   = db.Column(db.Boolean, nullable=False, default=False)
    role                 = db.Column(db.String(20), nullable=False, default='Customer')
    totp_secret          = db.Column(db.String(32), nullable=True)
    totp_enabled         = db.Column(db.Boolean, nullable=False, default=False)
    verification_token_hash       = db.Column(db.String(64), nullable=True, index=True)
    verification_token_expires_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Password reset
    reset_token_hash       = db.Column(db.String(64), nullable=True, index=True)
    reset_token_expires_at = db.Column(db.DateTime(timezone=True), nullable=True)
    reset_token_used_at    = db.Column(db.DateTime(timezone=True), nullable=True)

    # Incremented on password reset to invalidate all active sessions (GR-15)
    session_version = db.Column(db.Integer, nullable=False, default=1)

    failed_login_count    = db.Column(db.Integer, nullable=False, default=0)
    first_failed_login_at = db.Column(db.DateTime(timezone=True), nullable=True)
    locked_until          = db.Column(db.DateTime(timezone=True), nullable=True)
    lockout_count         = db.Column(db.Integer, nullable=False, default=0)
    unlock_token_hash        = db.Column(db.String(64), nullable=True, index=True)
    unlock_token_expires_at  = db.Column(db.DateTime(timezone=True), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    def set_password(self, password: str) -> None:
        self.password_hash = _ph.hash(password)

    def check_password(self, password: str) -> bool:
        try:
            return _ph.verify(self.password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def needs_rehash(self) -> bool:
        return _ph.check_needs_rehash(self.password_hash)

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


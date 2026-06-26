from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db
from ..security.encryption import AES256EncryptedText
from .base import TimestampMixin, UUIDPrimaryKeyMixin

_ph = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1)


class Role(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "roles"

    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))

    users: Mapped[list["User"]] = relationship(back_populates="role_record")


class User(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(256))

    first_name: Mapped[str | None] = mapped_column(AES256EncryptedText)
    last_name: Mapped[str | None] = mapped_column(AES256EncryptedText)
    full_name: Mapped[str | None] = mapped_column(AES256EncryptedText)
    phone: Mapped[str | None] = mapped_column(AES256EncryptedText)
    address: Mapped[str | None] = mapped_column(AES256EncryptedText)
    availability_preferences: Mapped[str | None] = mapped_column(AES256EncryptedText)
    date_of_birth: Mapped[Date | None] = mapped_column(Date)

    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_staff: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    suspended_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    role: Mapped[str] = mapped_column(String(20), default="Customer", nullable=False)
    role_id: Mapped[str | None] = mapped_column(ForeignKey("roles.id"))
    role_record: Mapped[Role | None] = relationship(back_populates="users")

    totp_secret: Mapped[str | None] = mapped_column(AES256EncryptedText)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Time-step counter of the last successfully consumed step-up TOTP code.
    # Used to make per-action admin re-auth codes single-use (replay guard).
    last_totp_counter: Mapped[int | None] = mapped_column(Integer)

    invite_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    invite_token_expires_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    verification_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    verification_token_expires_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    reset_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    reset_token_expires_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    reset_token_used_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    session_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    failed_login_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    first_failed_login_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    lockout_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unlock_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    unlock_token_expires_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    sessions: Mapped[list["Session"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    orders: Mapped[list["Order"]] = relationship(back_populates="customer")
    bookings: Mapped[list["Booking"]] = relationship(
        back_populates="customer",
        foreign_keys="Booking.customer_id",
    )
    assigned_jobs: Mapped[list["Job"]] = relationship(
        back_populates="technician",
        foreign_keys="Job.technician_id",
    )
    inventory_requests: Mapped[list["InventoryRequest"]] = relationship(
        back_populates="technician",
        foreign_keys="InventoryRequest.technician_id",
    )
    reviews: Mapped[list["Review"]] = relationship(back_populates="customer")
    tickets: Mapped[list["Ticket"]] = relationship(
        back_populates="customer",
        foreign_keys="Ticket.customer_id",
    )

    def set_password(self, password: str) -> None:
        self.password_hash = _ph.hash(password)

    def check_password(self, password: str) -> bool:
        if not self.password_hash:
            return False

        try:
            return _ph.verify(self.password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def needs_rehash(self) -> bool:
        return bool(self.password_hash) and _ph.check_needs_rehash(self.password_hash)

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Session(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_user_active", "user_id", "revoked_at"),
    )

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    session_hash: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    source_ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    idle_expires_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False)
    absolute_expires_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="sessions")

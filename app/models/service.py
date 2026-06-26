from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db
from ..security.encryption import AES256EncryptedText
from .base import TimestampMixin, UUIDPrimaryKeyMixin


class Booking(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "bookings"
    __table_args__ = (
        Index("ix_bookings_customer_status", "customer_id", "status"),
    )

    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    order_id: Mapped[str | None] = mapped_column(String(36), index=True)
    service_type: Mapped[str] = mapped_column(String(80), nullable=False)
    scheduled_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False, index=True)
    customer_address: Mapped[str] = mapped_column(AES256EncryptedText, nullable=False)
    lock_specification: Mapped[str | None] = mapped_column(AES256EncryptedText)
    cancelled_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    customer: Mapped["User"] = relationship(
        back_populates="bookings",
        foreign_keys=[customer_id],
    )
    job: Mapped["Job | None"] = relationship(back_populates="booking", uselist=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "customer_id": self.customer_id,
            "service_type": self.service_type,
            "scheduled_at": self.scheduled_at.isoformat() if self.scheduled_at else None,
            "status": self.status,
            "customer_address": self.customer_address,
            "lock_specification": self.lock_specification,
            "cancelled_at": self.cancelled_at.isoformat() if self.cancelled_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Job(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_technician_status", "technician_id", "status"),
    )

    booking_id: Mapped[str] = mapped_column(ForeignKey("bookings.id"), unique=True, nullable=False)
    technician_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="assigned", nullable=False, index=True)
    started_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))
    completion_image: Mapped[str | None] = mapped_column(String(255))

    booking: Mapped[Booking] = relationship(back_populates="job")
    technician: Mapped["User"] = relationship(
        back_populates="assigned_jobs",
        foreign_keys=[technician_id],
    )
    inventory_requests: Mapped[list["InventoryRequest"]] = relationship(back_populates="job")
    inventory_movements: Mapped[list["InventoryMovement"]] = relationship(back_populates="job")
    logs: Mapped[list["JobLog"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="JobLog.created_at",
    )
    cancellation_requests: Mapped[list["JobCancellationRequest"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
    )


class JobLog(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Append-only technician notes/observations for a job (FR-31).

    There is intentionally no edit or delete route. Each entry is attributed to
    the authenticated technician server-side - never from client input.
    """

    __tablename__ = "job_logs"
    __table_args__ = (
        Index("ix_job_logs_job_created", "job_id", "created_at"),
    )

    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)

    job: Mapped["Job"] = relationship(back_populates="logs")
    author: Mapped["User"] = relationship(foreign_keys=[author_id])


class JobCancellationRequest(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    """Technician-raised job cancellation request (FR-34).

    Does NOT cancel the job. Creates a pending record for an Admin to approve or
    reject in the moderation queue. Mirrors the InventoryRequest pattern.
    """

    __tablename__ = "job_cancellation_requests"
    __table_args__ = (
        Index("ix_job_cancellation_requests_job_status", "job_id", "status"),
    )

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"

    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    technician_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default=STATUS_PENDING, nullable=False, index=True)
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped["Job"] = relationship(back_populates="cancellation_requests")
    technician: Mapped["User"] = relationship(foreign_keys=[technician_id])
    reviewed_by: Mapped["User | None"] = relationship(foreign_keys=[reviewed_by_id])

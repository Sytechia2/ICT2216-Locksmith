from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin


class Review(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "reviews"

    # Moderation states stored in ``status`` (indexed). ``FLAGGED`` reviews form
    # the moderation queue consumed by the admin tooling in W7-06.
    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_FLAGGED = "flagged"
    STATUS_REJECTED = "rejected"

    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id"), index=True)
    booking_id: Mapped[str | None] = mapped_column(ForeignKey("bookings.id"), index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    image_path: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False, index=True)
    is_verified_purchase: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    customer: Mapped["User"] = relationship(back_populates="reviews")
    product: Mapped["Product | None"] = relationship(back_populates="reviews")
    booking: Mapped["Booking | None"] = relationship()

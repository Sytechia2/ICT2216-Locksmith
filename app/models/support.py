from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin


class Ticket(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_customer_status", "customer_id", "status"),
    )

    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    assigned_staff_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), index=True)
    booking_id: Mapped[str | None] = mapped_column(ForeignKey("bookings.id"), index=True)
    subject: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="open", nullable=False, index=True)
    closed_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    customer: Mapped["User"] = relationship(
        back_populates="tickets",
        foreign_keys=[customer_id],
    )
    assigned_staff: Mapped["User | None"] = relationship(foreign_keys=[assigned_staff_id])
    order: Mapped["Order | None"] = relationship(foreign_keys=[order_id])
    booking: Mapped["Booking | None"] = relationship(foreign_keys=[booking_id])
    messages: Mapped[list["TicketMessage"]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
    )


class TicketMessage(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "ticket_messages"

    ticket_id: Mapped[str] = mapped_column(ForeignKey("tickets.id"), nullable=False, index=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)

    ticket: Mapped[Ticket] = relationship(back_populates="messages")
    author: Mapped["User"] = relationship(foreign_keys=[author_id])

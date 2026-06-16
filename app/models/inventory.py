from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..extensions import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin


class InventoryRequest(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "inventory_requests"
    __table_args__ = (
        Index("ix_inventory_requests_technician_status", "technician_id", "status"),
        Index("ix_inventory_requests_job_status", "job_id", "status"),
    )

    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    technician_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped["Job"] = relationship(back_populates="inventory_requests")
    technician: Mapped["User"] = relationship(
        foreign_keys=[technician_id],
        back_populates="inventory_requests",
    )
    reviewed_by: Mapped["User | None"] = relationship(foreign_keys=[reviewed_by_id])
    items: Mapped[list["InventoryRequestItem"]] = relationship(
        back_populates="request",
        cascade="all, delete-orphan",
    )
    movements: Mapped[list["InventoryMovement"]] = relationship(back_populates="inventory_request")


class InventoryRequestItem(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "inventory_request_items"
    __table_args__ = (
        Index("ix_inventory_request_items_request_product", "request_id", "product_id"),
    )

    request_id: Mapped[str] = mapped_column(ForeignKey("inventory_requests.id"), nullable=False, index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), nullable=False, index=True)
    quantity_requested: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_fulfilled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    request: Mapped[InventoryRequest] = relationship(back_populates="items")
    product: Mapped["Product"] = relationship(back_populates="inventory_request_items")


class InventoryMovement(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        Index("ix_inventory_movements_product_created", "product_id", "created_at"),
        Index("ix_inventory_movements_request", "inventory_request_id"),
    )

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), nullable=False, index=True)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"), index=True)
    inventory_request_id: Mapped[str | None] = mapped_column(ForeignKey("inventory_requests.id"))
    notes: Mapped[str | None] = mapped_column(Text)

    product: Mapped["Product"] = relationship(back_populates="inventory_movements")
    actor: Mapped["User"] = relationship(foreign_keys=[actor_id])
    job: Mapped["Job | None"] = relationship(back_populates="inventory_movements")
    inventory_request: Mapped["InventoryRequest | None"] = relationship(back_populates="movements")

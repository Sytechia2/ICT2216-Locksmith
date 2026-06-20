from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from ..extensions import db
from ..models import InventoryMovement, InventoryRequest, Product, Review, Ticket, TicketMessage
from ..models.service import Booking, Job
from ..models.user import User
from ..security.decorators import role_required
from ..services import audit_log

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

STAFF_ROLES = ("Admin", "Staff", "admin", "staff")
TICKET_CATEGORIES = {
    "new": ("new",),
    "pending": ("pending",),
    "completed": ("completed",),
}


def _get_ticket_or_404(ticket_id: str) -> Ticket:
    try:
        UUID(ticket_id)
    except ValueError:
        abort(404)

    ticket = db.session.get(Ticket, ticket_id)
    if ticket is None:
        abort(404)
    return ticket


@admin_bp.get("/bookings")
@role_required("Admin")
def pending_bookings():
    bookings = (
        Booking.query
        .filter_by(status="pending")
        .order_by(Booking.scheduled_at.asc())
        .all()
    )
    technicians = (
        User.query
        .filter_by(role="Technician", is_active=True)
        .order_by(User.username.asc())
        .all()
    )
    return render_template(
        "admin/bookings.html",
        title="Assign Jobs",
        bookings=bookings,
        technicians=technicians,
    )


@admin_bp.post("/bookings/<booking_id>/assign")
@role_required("Admin")
def assign_booking(booking_id):
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.status != "pending":
        abort(404)

    technician_id = request.form.get("technician_id", "").strip()
    if not technician_id:
        flash("Please select a technician.")
        return redirect(url_for("admin.pending_bookings"))

    technician = db.session.get(User, technician_id)
    if technician is None or technician.role != "Technician":
        abort(400)

    booking.status = "confirmed"
    job = Job(
        booking_id=booking.id,
        technician_id=technician.id,
        status="assigned",
    )
    db.session.add(job)
    db.session.commit()

    flash(f"Booking assigned to {technician.username}.")
    return redirect(url_for("admin.pending_bookings"))


@admin_bp.get("/inventory")
@role_required("Admin")
def inventory():
    products = db.session.scalars(
        select(Product).order_by(Product.category.asc(), Product.name.asc())
    ).all()
    pending_requests = db.session.scalars(
        select(InventoryRequest)
        .where(InventoryRequest.status == "pending")
        .order_by(InventoryRequest.created_at.asc())
    ).all()
    recent_movements = db.session.scalars(
        select(InventoryMovement)
        .order_by(InventoryMovement.created_at.desc())
        .limit(10)
    ).all()

    return render_template(
        "admin/inventory.html",
        title="Inventory",
        products=products,
        pending_requests=pending_requests,
        recent_movements=recent_movements,
    )


@admin_bp.post("/inventory/<product_id>/adjust")
@role_required("Admin")
def adjust_inventory(product_id):
    try:
        UUID(product_id)
    except ValueError:
        abort(404)

    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)

    try:
        quantity_delta = int(request.form.get("quantity_delta", "0"))
    except ValueError:
        quantity_delta = 0

    notes = request.form.get("notes", "", type=str).strip()
    if quantity_delta == 0:
        flash("Enter a non-zero stock adjustment.")
        return redirect(url_for("admin.inventory"))
    if not notes:
        flash("A reason is required for inventory adjustments.")
        return redirect(url_for("admin.inventory"))
    if product.stock_quantity + quantity_delta < 0:
        flash("Stock adjustment cannot reduce inventory below zero.")
        return redirect(url_for("admin.inventory"))

    product.stock_quantity += quantity_delta
    movement = InventoryMovement(
        product_id=product.id,
        quantity_delta=quantity_delta,
        reason="admin_adjustment",
        actor_id=session["user_id"],
        notes=notes,
    )
    db.session.add(movement)
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.stock_adjusted",
        target_type="Product",
        target_id=product.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "product_id": product.id,
            "quantity_delta": quantity_delta,
            "stock_quantity": product.stock_quantity,
            "reason": notes,
        },
    )
    flash(f"Updated stock for {product.name}.")
    return redirect(url_for("admin.inventory"))


@admin_bp.post("/inventory/bulk-adjust")
@role_required("Admin")
def bulk_adjust_inventory():
    products = db.session.scalars(
        select(Product).order_by(Product.category.asc(), Product.name.asc())
    ).all()
    adjustments = []

    for product in products:
        raw_delta = request.form.get(f"quantity_delta_{product.id}", "").strip()
        if not raw_delta:
            continue

        try:
            quantity_delta = int(raw_delta)
        except ValueError:
            flash("Stock adjustments must be whole numbers.")
            return redirect(url_for("admin.inventory"))

        if quantity_delta == 0:
            continue

        notes = request.form.get(f"notes_{product.id}", "", type=str).strip()
        if not notes:
            flash(f"A reason is required for {product.name}.")
            return redirect(url_for("admin.inventory"))
        if product.stock_quantity + quantity_delta < 0:
            flash(f"Stock adjustment cannot reduce {product.name} below zero.")
            return redirect(url_for("admin.inventory"))

        adjustments.append((product, quantity_delta, notes))

    if not adjustments:
        flash("Enter at least one non-zero stock adjustment.")
        return redirect(url_for("admin.inventory"))

    for product, quantity_delta, notes in adjustments:
        product.stock_quantity += quantity_delta
        db.session.add(
            InventoryMovement(
                product_id=product.id,
                quantity_delta=quantity_delta,
                reason="admin_adjustment",
                actor_id=session["user_id"],
                notes=notes,
            )
        )
    db.session.commit()

    for product, quantity_delta, notes in adjustments:
        audit_log(
            actor_id=session["user_id"],
            action="inventory.stock_adjusted",
            target_type="Product",
            target_id=product.id,
            source_ip=request.remote_addr,
            user_agent=request.headers.get("User-Agent"),
            details={
                "product_id": product.id,
                "quantity_delta": quantity_delta,
                "stock_quantity": product.stock_quantity,
                "reason": notes,
            },
        )

    flash(f"Updated {len(adjustments)} inventory item(s).")
    return redirect(url_for("admin.inventory"))


@admin_bp.post("/inventory/requests/<request_id>/fulfil")
@role_required("Admin")
def fulfil_inventory_request(request_id):
    inventory_request = _get_inventory_request_or_404(request_id)
    if inventory_request.status != "pending":
        abort(400)

    products_by_id = {}
    for item in inventory_request.items:
        product = db.session.scalar(
            select(Product)
            .where(Product.id == item.product_id)
            .with_for_update()
        )
        if product is None or product.stock_quantity < item.quantity_requested:
            flash(f"Insufficient stock to fulfil {item.product.name}.")
            return redirect(url_for("admin.inventory"))
        products_by_id[product.id] = product

    now = datetime.now(timezone.utc)
    for item in inventory_request.items:
        product = products_by_id[item.product_id]
        product.stock_quantity -= item.quantity_requested
        item.quantity_fulfilled = item.quantity_requested
        db.session.add(
            InventoryMovement(
                product_id=product.id,
                quantity_delta=-item.quantity_requested,
                reason="technician_request_fulfilled",
                actor_id=session["user_id"],
                job_id=inventory_request.job_id,
                inventory_request_id=inventory_request.id,
                notes=f"Fulfilled request for job {inventory_request.job_id}",
            )
        )

    inventory_request.status = "fulfilled"
    inventory_request.reviewed_by_id = session["user_id"]
    inventory_request.reviewed_at = now
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.request_fulfilled",
        target_type="InventoryRequest",
        target_id=inventory_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "job_id": inventory_request.job_id,
            "technician_id": inventory_request.technician_id,
            "items": [
                {
                    "product_id": item.product_id,
                    "quantity_fulfilled": item.quantity_fulfilled,
                }
                for item in inventory_request.items
            ],
        },
    )
    flash("Inventory request fulfilled.")
    return redirect(url_for("admin.inventory"))


@admin_bp.post("/inventory/requests/<request_id>/reject")
@role_required("Admin")
def reject_inventory_request(request_id):
    inventory_request = _get_inventory_request_or_404(request_id)
    if inventory_request.status != "pending":
        abort(400)

    notes = request.form.get("notes", "", type=str).strip()
    inventory_request.status = "rejected"
    inventory_request.reviewed_by_id = session["user_id"]
    inventory_request.reviewed_at = datetime.now(timezone.utc)
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.request_rejected",
        target_type="InventoryRequest",
        target_id=inventory_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "job_id": inventory_request.job_id,
            "technician_id": inventory_request.technician_id,
            "reason": notes,
        },
    )
    flash("Inventory request rejected.")
    return redirect(url_for("admin.inventory"))


def _get_inventory_request_or_404(request_id):
    try:
        UUID(request_id)
    except ValueError:
        abort(404)

    inventory_request = db.session.get(InventoryRequest, request_id)
    if inventory_request is None:
        abort(404)
    return inventory_request


@admin_bp.get("/tickets")
@role_required(*STAFF_ROLES)
def tickets():
    category = request.args.get("category", "", type=str).strip().lower()
    stmt = select(Ticket).order_by(Ticket.created_at.desc())
    if category:
        if category not in TICKET_CATEGORIES:
            abort(404)
        stmt = stmt.where(Ticket.status.in_(TICKET_CATEGORIES[category]))
    else:
        stmt = stmt.where(Ticket.status.in_(("new", "pending")))

    return render_template(
        "admin/tickets.html",
        title="Support Tickets",
        tickets=db.session.scalars(stmt).all(),
        selected_category=category,
    )


@admin_bp.get("/tickets/<ticket_id>")
@role_required(*STAFF_ROLES)
def ticket_detail(ticket_id: str):
    ticket = _get_ticket_or_404(ticket_id)
    return render_template("admin/ticket_detail.html", title=ticket.subject, ticket=ticket)


@admin_bp.post("/tickets/<ticket_id>/messages")
@role_required(*STAFF_ROLES)
def respond_ticket(ticket_id: str):
    ticket = _get_ticket_or_404(ticket_id)
    body = (request.form.get("body") or "").strip()
    if not body:
        flash("Message is required.")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))

    ticket.assigned_staff_id = session["user_id"]
    if ticket.status != "completed":
        ticket.status = "pending"

    db.session.add(
        TicketMessage(
            ticket_id=ticket.id,
            author_id=session["user_id"],
            body=body,
        )
    )
    db.session.commit()

    flash("Response sent.")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))


@admin_bp.post("/tickets/<ticket_id>/pending")
@role_required(*STAFF_ROLES)
def pending_ticket(ticket_id: str):
    ticket = _get_ticket_or_404(ticket_id)
    ticket.assigned_staff_id = session["user_id"]
    ticket.status = "pending"
    db.session.commit()

    flash("Ticket marked pending.")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))


@admin_bp.post("/tickets/<ticket_id>/complete")
@role_required(*STAFF_ROLES)
def complete_ticket(ticket_id: str):
    ticket = _get_ticket_or_404(ticket_id)
    ticket.assigned_staff_id = session["user_id"]
    ticket.status = "completed"
    db.session.commit()

    flash("Ticket marked completed.")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))


# --- W7-01 follow-up: review moderation queue (Option 1) -------------------
# Clean reviews are auto-approved at submission time; profanity-flagged reviews
# land here as "flagged" for an admin to approve (publish) or reject.

def _get_review_or_404(review_id):
    try:
        UUID(review_id)
    except ValueError:
        abort(404)
    review = db.session.get(Review, review_id)
    if review is None:
        abort(404)
    return review


@admin_bp.get("/reviews")
@role_required("Admin")
def review_queue():
    flagged_reviews = db.session.scalars(
        select(Review)
        .where(Review.status == Review.STATUS_FLAGGED)
        .order_by(Review.created_at.asc())
    ).all()
    return render_template(
        "admin/reviews.html",
        title="Review moderation",
        flagged_reviews=flagged_reviews,
    )


@admin_bp.post("/reviews/<review_id>/approve")
@role_required("Admin")
def approve_review(review_id):
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)
    review.status = Review.STATUS_APPROVED
    db.session.commit()
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_approved",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": "flagged", "new_status": review.status},
    )
    flash("Review approved and published.")
    return redirect(url_for("admin.review_queue"))


@admin_bp.post("/reviews/<review_id>/reject")
@role_required("Admin")
def reject_review(review_id):
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)
    review.status = Review.STATUS_REJECTED
    db.session.commit()
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_rejected",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": "flagged", "new_status": review.status},
    )
    flash("Review rejected.")
    return redirect(url_for("admin.review_queue"))

"""Inventory: stock views, manual adjustments, and technician request review."""
from datetime import datetime, timezone
from uuid import UUID

from flask import abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from app.extensions import db
from app.models import InventoryMovement, InventoryRequest, Product
from app.security.decorators import role_required
from app.security.input_limits import (
    INVENTORY_ADJUST_ABS_MAX,
    INVENTORY_NOTES_MAX,
    parse_bounded_int,
    too_long,
)
from app.services import audit_log

from . import admin_bp
from ._helpers import _get_inventory_request_or_404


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

    quantity_delta = parse_bounded_int(
        request.form.get("quantity_delta", "0"),
        minimum=-INVENTORY_ADJUST_ABS_MAX,
        maximum=INVENTORY_ADJUST_ABS_MAX,
    )
    if quantity_delta is None:
        flash("Stock adjustment must be a whole number within the allowed range.")
        return redirect(url_for("admin.inventory"))

    notes = request.form.get("notes", "", type=str).strip()
    if quantity_delta == 0:
        flash("Enter a non-zero stock adjustment.")
        return redirect(url_for("admin.inventory"))
    if not notes:
        flash("A reason is required for inventory adjustments.")
        return redirect(url_for("admin.inventory"))
    if too_long(notes, INVENTORY_NOTES_MAX):
        flash(f"Reason cannot exceed {INVENTORY_NOTES_MAX} characters.")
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

        quantity_delta = parse_bounded_int(
            raw_delta,
            minimum=-INVENTORY_ADJUST_ABS_MAX,
            maximum=INVENTORY_ADJUST_ABS_MAX,
        )
        if quantity_delta is None:
            flash("Stock adjustments must be whole numbers within the allowed range.")
            return redirect(url_for("admin.inventory"))

        if quantity_delta == 0:
            continue

        notes = request.form.get(f"notes_{product.id}", "", type=str).strip()
        if not notes:
            flash(f"A reason is required for {product.name}.")
            return redirect(url_for("admin.inventory"))
        if too_long(notes, INVENTORY_NOTES_MAX):
            flash(f"Reason for {product.name} cannot exceed {INVENTORY_NOTES_MAX} characters.")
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
    if too_long(notes, INVENTORY_NOTES_MAX):
        flash(f"Reason cannot exceed {INVENTORY_NOTES_MAX} characters.")
        return redirect(url_for("admin.inventory"))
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

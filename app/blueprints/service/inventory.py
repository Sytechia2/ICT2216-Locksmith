"""Technician inventory requests against an active job."""
from uuid import UUID

from flask import abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from app.extensions import db
from app.models import InventoryRequest, InventoryRequestItem, Product
from app.security.decorators import role_required
from app.security.input_limits import (
    INVENTORY_NOTES_MAX,
    INVENTORY_REQUEST_QTY_MAX,
    parse_bounded_int,
    too_long,
)
from app.services import audit_log

from . import service_bp
from ._helpers import _get_technician_active_job_or_404


@service_bp.get("/jobs/<job_id>/inventory/request")
@role_required("Technician")
def inventory_request_form(job_id):
    job = _get_technician_active_job_or_404(job_id)
    products = db.session.scalars(
        select(Product)
        .where(Product.is_active.is_(True))
        .order_by(Product.category.asc(), Product.name.asc())
    ).all()
    existing_requests = db.session.scalars(
        select(InventoryRequest)
        .where(
            InventoryRequest.job_id == job.id,
            InventoryRequest.technician_id == session["user_id"],
        )
        .order_by(InventoryRequest.created_at.desc())
    ).all()
    return render_template(
        "service/inventory_request.html",
        title="Request Inventory",
        job=job,
        products=products,
        existing_requests=existing_requests,
    )


@service_bp.post("/jobs/<job_id>/inventory/request")
@role_required("Technician")
def create_inventory_request(job_id):
    job = _get_technician_active_job_or_404(job_id)
    notes = request.form.get("notes", "", type=str).strip()
    if too_long(notes, INVENTORY_NOTES_MAX):
        flash(f"Notes cannot exceed {INVENTORY_NOTES_MAX} characters.")
        return redirect(url_for("service.inventory_request_form", job_id=job.id))

    requested_items = []
    for key, value in request.form.items():
        if not key.startswith("quantity_"):
            continue
        product_id = key.removeprefix("quantity_")
        try:
            UUID(product_id)
        except (ValueError, TypeError):
            continue
        quantity = parse_bounded_int(value or 0, minimum=1, maximum=INVENTORY_REQUEST_QTY_MAX)
        if quantity is not None:
            requested_items.append((product_id, quantity))

    if not requested_items:
        flash("Select at least one inventory item and quantity.")
        return redirect(url_for("service.inventory_request_form", job_id=job.id))

    products = {
        product.id: product
        for product in db.session.scalars(
            select(Product).where(
                Product.id.in_([product_id for product_id, _ in requested_items]),
                Product.is_active.is_(True),
            )
        ).all()
    }
    if len(products) != len({product_id for product_id, _ in requested_items}):
        abort(400)

    inventory_request = InventoryRequest(
        job_id=job.id,
        technician_id=session["user_id"],
        status="pending",
        notes=notes or None,
    )
    db.session.add(inventory_request)
    db.session.flush()

    for product_id, quantity in requested_items:
        db.session.add(
            InventoryRequestItem(
                request_id=inventory_request.id,
                product_id=product_id,
                quantity_requested=quantity,
                quantity_fulfilled=0,
            )
        )

    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.request_created",
        target_type="InventoryRequest",
        target_id=inventory_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "job_id": job.id,
            "items": [
                {"product_id": product_id, "quantity_requested": quantity}
                for product_id, quantity in requested_items
            ],
        },
    )
    flash("Inventory request submitted for admin review.")
    return redirect(url_for("service.job_detail", job_id=job.id))

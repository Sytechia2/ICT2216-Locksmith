from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for, send_file, current_app
from sqlalchemy import select, func
from markupsafe import Markup
from datetime import datetime

from ..extensions import db
from ..models import InventoryMovement, InventoryRequest, Product, Review
from ..models.service import Booking, Job
from ..models.user import User
from ..security.decorators import role_required
from ..services import audit_log
from ..models.audit_log import AuditLog
import csv
from io import StringIO
from flask import Response

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

@admin_bp.context_processor
def inject_admin_helpers():
    def format_audit_value(val):
        if isinstance(val, list):
            return ", ".join(str(v) for v in val)
        if not isinstance(val, str):
            return val
        if 'T' in val and '+00:00' in val:
            try:
                dt = datetime.fromisoformat(val)
                return dt.strftime("%Y-%m-%d %I:%M%p")
            except ValueError:
                pass
        if val in ['in_progress', 'assigned', 'completed', 'urgent', 'pending', 'flagged']:
            return val.replace('_', ' ').capitalize()
        return val
    return dict(format_audit_value=format_audit_value)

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

@admin_bp.get("/audit-log")
@role_required("Admin")
def audit_log_view():
    page = request.args.get("page", 1, type=int)
    actor_username = request.args.get("actor_username", "").strip()
    action = request.args.get("action", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    source_ip = request.args.get("source_ip", "").strip()

    query = select(AuditLog)

    if actor_username:
        query = query.join(AuditLog.actor).where(User.username.ilike(f"%{actor_username}%"))
    if action:
        query = query.where(AuditLog.action.ilike(f"%{action}%"))
    if date_from:
        try:
            dt_from = datetime.fromisoformat(date_from)
            query = query.where(AuditLog.occurred_at >= dt_from)
        except ValueError:
            pass
    if date_to:
        try:
            dt_to = datetime.fromisoformat(date_to)
            query = query.where(AuditLog.occurred_at <= dt_to)
        except ValueError:
            pass
            
    if source_ip:
        query = query.where(AuditLog.source_ip.ilike(f"%{source_ip}%"))
        
    query = query.order_by(AuditLog.occurred_at.desc())
    pagination = db.paginate(query, page=page, per_page=10, error_out=False)
    
    distinct_actions = [row[0] for row in db.session.execute(select(AuditLog.action).distinct().order_by(AuditLog.action)).all()]
    
    return render_template(
        "admin/audit_log.html",
        title="Audit Log",
        pagination=pagination,
        actor_username=actor_username,
        action=action,
        date_from=date_from,
        date_to=date_to,
        source_ip=source_ip,
        distinct_actions=distinct_actions,
    )

@admin_bp.get("/audit-log/export")
@role_required("Admin")
def export_audit_log():
    actor_username = request.args.get("actor_username", "").strip()
    action = request.args.get("action", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()
    source_ip = request.args.get("source_ip", "").strip()

    query = select(AuditLog)

    if actor_username:
        query = query.join(AuditLog.actor).where(User.username.ilike(f"%{actor_username}%"))
    if action:
        query = query.where(AuditLog.action.ilike(f"%{action}%"))
    if date_from:
        try:
            dt_from = datetime.fromisoformat(date_from)
            query = query.where(AuditLog.occurred_at >= dt_from)
        except ValueError:
            pass
    if date_to:
        try:
            dt_to = datetime.fromisoformat(date_to)
            query = query.where(AuditLog.occurred_at <= dt_to)
        except ValueError:
            pass
            
    if source_ip:
        query = query.where(AuditLog.source_ip.ilike(f"%{source_ip}%"))
        
    query = query.order_by(AuditLog.occurred_at.desc())
    logs = db.session.scalars(query).all()
    count = len(logs)
    
    audit_log(
        actor_id=session["user_id"],
        action="audit_log.exported",
        target_type="system",
        target_id="audit_log",
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "filters": {
                "actor_username": actor_username,
                "action": action,
                "date_from": date_from,
                "date_to": date_to,
                "source_ip": source_ip,
            },
            "rows_exported": count
        },
    )
    db.session.commit()
    
    si = StringIO()
    cw = csv.writer(si)
    cw.writerow(["occurred_at", "actor", "action", "target_type", "target_id", "source_ip", "details"])
    for log in logs:
        cw.writerow([
            log.occurred_at.isoformat(),
            log.actor.username if log.actor else "System",
            log.action,
            log.target_type,
            log.target_id,
            log.source_ip,
            str(log.details) if log.details else ""
        ])
        
    return Response(
        si.getvalue(),
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=audit_log.csv"}
    )

@admin_bp.get("/reports")
@role_required("Admin")
def reports_view():
    from ..models.commerce import Order
    from ..models.service import Booking, Job
    from sqlalchemy import func
    from datetime import datetime, timezone
    
    # Extract filters
    email = request.args.get("email")
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    page = request.args.get("page", 1, type=int)

    # Base query for orders
    order_query = select(Order).join(User).order_by(Order.created_at.desc())
    revenue_query = select(func.sum(Order.total_amount)).join(User).where(Order.status == 'paid')
    orders_count_query = select(func.count(Order.id)).join(User).where(Order.status == 'paid')
    jobs_count_query = select(func.count(Job.id)).join(Booking).join(User, Booking.customer_id == User.id).where(Job.status == 'completed')

    if email:
        order_query = order_query.where(User.email.ilike(f"%{email}%"))
        revenue_query = revenue_query.where(User.email.ilike(f"%{email}%"))
        orders_count_query = orders_count_query.where(User.email.ilike(f"%{email}%"))
        jobs_count_query = jobs_count_query.where(User.email.ilike(f"%{email}%"))

    if date_from:
        try:
            from_dt = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
            order_query = order_query.where(Order.created_at >= from_dt)
            revenue_query = revenue_query.where(Order.created_at >= from_dt)
            orders_count_query = orders_count_query.where(Order.created_at >= from_dt)
            jobs_count_query = jobs_count_query.where(Job.completed_at >= from_dt)
        except ValueError:
            pass

    if date_to:
        try:
            to_dt = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc)
            order_query = order_query.where(Order.created_at <= to_dt)
            revenue_query = revenue_query.where(Order.created_at <= to_dt)
            orders_count_query = orders_count_query.where(Order.created_at <= to_dt)
            jobs_count_query = jobs_count_query.where(Job.completed_at <= to_dt)
        except ValueError:
            pass

    total_revenue = db.session.scalar(revenue_query) or 0
    orders_paginated = db.paginate(order_query, page=page, per_page=20, error_out=False)
    
    order_ids = [o.id for o in orders_paginated.items]
    job_statuses = {}
    if order_ids:
        job_statuses = dict(
            db.session.execute(
                select(Booking.order_id, Job.status)
                .join(Job, Booking.id == Job.booking_id)
                .where(Booking.order_id.in_(order_ids))
            ).all()
        )

    total_orders_received = db.session.scalar(orders_count_query) or 0
    total_jobs_completed = db.session.scalar(jobs_count_query) or 0

    return render_template(
        "admin/reports.html",
        title="Financial Reports",
        total_revenue=total_revenue,
        total_orders_received=total_orders_received,
        total_jobs_completed=total_jobs_completed,
        orders=orders_paginated,
        job_statuses=job_statuses,
        filters={
            "email": email or "",
            "date_from": date_from or "",
            "date_to": date_to or ""
        }
    )

@admin_bp.get("/reports/export")
@role_required("Admin")
def export_reports():
    from ..models.commerce import Order
    from ..models.service import Booking, Job
    from ..models.user import User
    from ..services import audit_log
    from sqlalchemy import select
    from datetime import datetime, timezone
    import csv
    from io import StringIO
    from flask import Response
    
    email = request.args.get("email", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    query = select(Order).join(User).where(Order.status == 'paid')

    if email:
        query = query.where(User.email.ilike(f"%{email}%"))

    if date_from:
        try:
            from_dt = datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc)
            query = query.where(Order.created_at >= from_dt)
        except ValueError:
            pass

    if date_to:
        try:
            to_dt = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc)
            query = query.where(Order.created_at <= to_dt)
        except ValueError:
            pass

    query = query.order_by(Order.created_at.desc())
    orders = db.session.scalars(query).all()
    count = len(orders)
    
    order_ids = [o.id for o in orders]
    job_statuses = {}
    if order_ids:
        job_statuses = dict(
            db.session.execute(
                select(Booking.order_id, Job.status)
                .join(Job, Booking.id == Job.booking_id)
                .where(Booking.order_id.in_(order_ids))
            ).all()
        )
    
    audit_log(
        actor_id=session["user_id"],
        action="reports.exported",
        target_type="system",
        target_id="financial_reports",
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "filters": {
                "email": email,
                "date_from": date_from,
                "date_to": date_to,
            },
            "rows_exported": count
        },
    )
    db.session.commit()
    
    si = StringIO()
    cw = csv.writer(si)
    cw.writerow(["created_at", "order_id", "customer_email", "amount", "job_status"])
    for order in orders:
        j_status = job_statuses.get(order.id)
        status_text = "completed" if j_status == "completed" else "uncompleted"
        cw.writerow([
            order.created_at.isoformat(),
            order.id,
            order.customer.email if order.customer else "Unknown",
            f"{order.total_amount:.2f}",
            status_text
        ])
        
    return Response(
        si.getvalue(),
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=financial_reports.csv"}
    )

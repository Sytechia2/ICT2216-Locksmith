from datetime import datetime, timezone
from flask import render_template, request, session, Response
from sqlalchemy import select, func
from defusedcsv import csv
from io import StringIO

from app.extensions import db
from app.models.user import User
from app.models.commerce import Order
from app.models.service import Booking, Job
from app.security.decorators import role_required
from app.services import audit_log as audit_log_service

from . import admin_bp

@admin_bp.get("/reports")
@role_required("Admin")
def reports_view():
    # Extract filters
    email = request.args.get("email")
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    page = request.args.get("page", 1, type=int)

    # Base query for orders
    order_query = select(Order).join(User).order_by(Order.created_at.desc())
    revenue_query = select(func.sum(Order.total_amount)).join(User)
    orders_count_query = select(func.count(Order.id)).join(User)
    jobs_count_query = select(func.count(Order.id)).join(User).join(Booking, Booking.order_id == Order.id).join(Job, Job.booking_id == Booking.id).where(Job.status == 'completed')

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
            jobs_count_query = jobs_count_query.where(Order.created_at >= from_dt)
        except ValueError:
            pass

    if date_to:
        try:
            to_dt = datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc)
            order_query = order_query.where(Order.created_at <= to_dt)
            revenue_query = revenue_query.where(Order.created_at <= to_dt)
            orders_count_query = orders_count_query.where(Order.created_at <= to_dt)
            jobs_count_query = jobs_count_query.where(Order.created_at <= to_dt)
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
    email = request.args.get("email", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    query = select(Order).join(User)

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
    
    audit_log_service(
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
        cw.writerow([  # nosemgrep: python.flask.security.injection.csv-writer-injection.csv-writer-injection -- using defusedcsv (aliased as csv) which sanitises formula injection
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

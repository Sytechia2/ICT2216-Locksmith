from datetime import datetime
from flask import render_template, request, session, Response
from sqlalchemy import select
from defusedcsv import csv
from io import StringIO

from app.extensions import db
from app.models.user import User
from app.models.audit_log import AuditLog
from app.security.decorators import role_required
from app.services import audit_log as audit_log_service

from . import admin_bp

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
    
    audit_log_service(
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
        cw.writerow([  # nosemgrep: python.flask.security.injection.csv-writer-injection.csv-writer-injection -- using defusedcsv (aliased as csv) which sanitises formula injection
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

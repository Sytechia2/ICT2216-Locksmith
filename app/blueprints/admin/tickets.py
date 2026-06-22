"""Support ticket triage and staff queue access controls.

Provides:
* Queue access control: a staff member only sees tickets in their own queue -
  tickets assigned to them, plus the unassigned intake pool. Tickets assigned to
  another staff member are hidden (404 so their existence is not even leaked),
  both in the list and on direct access.
* PII masking: the ticket list shows a masked email, the address district only,
  and a partial phone number - never full customer PII (the harvesting surface).
* View auditing: every ticket view (and action) is written to the audit log.
* XSS: all ticket content renders through Jinja autoescaping (no |safe), so
  markup in a subject or message body is shown as inert text.
"""
import re

from flask import abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import or_, select

from app.extensions import db
from app.models import Ticket, TicketMessage
from app.security.decorators import role_required
from app.utils.identifiers import is_uuid

from . import admin_bp
from ._helpers import STAFF_ROLES, _audit_admin_action

MAX_MESSAGE_LENGTH = 5000

TICKET_CATEGORIES = {
    "new": ("new",),
    "pending": ("pending",),
    "completed": ("completed",),
}


# --- PII masking filters -------------------------------------------------
@admin_bp.app_template_filter("mask_email")
def mask_email(value: str | None) -> str:
    if not value or "@" not in value:
        return "hidden"
    local, _, domain = value.partition("@")
    return f"{(local[0] + '***') if local else '***'}@{domain}"


@admin_bp.app_template_filter("mask_phone")
def mask_phone(value: str | None) -> str:
    if not value:
        return "n/a"
    digits = re.sub(r"\D", "", value)
    if len(digits) < 4:
        return "***"
    return "*" * (len(digits) - 4) + digits[-4:]


@admin_bp.app_template_filter("address_district")
def address_district(value: str | None) -> str:
    """Show only the coarsest part of the address (city/area), never the street."""
    if not value:
        return "n/a"
    parts = [segment.strip() for segment in value.split(",") if segment.strip()]
    return parts[-1] if parts else "hidden"


# --- Queue access control ------------------------------------------------
def _ticket_in_my_queue(ticket: Ticket) -> bool:
    """In-queue if the ticket is unassigned or assigned to the current staff."""
    return ticket.assigned_staff_id in (None, session.get("user_id"))


def _get_queue_ticket_or_404(ticket_id: str) -> Ticket:
    if not is_uuid(ticket_id):
        abort(404)
    ticket = db.session.get(Ticket, ticket_id)
    # 404 (not 403) for another staff member's ticket so we do not even reveal
    # that it exists - consistent with the project's IDOR-prevention pattern.
    if ticket is None or not _ticket_in_my_queue(ticket):
        abort(404)
    return ticket


@admin_bp.get("/tickets")
@role_required(*STAFF_ROLES)
def tickets():
    category = request.args.get("category", "", type=str).strip().lower()
    me = session.get("user_id")
    stmt = (
        select(Ticket)
        .where(or_(Ticket.assigned_staff_id == me, Ticket.assigned_staff_id.is_(None)))
        .order_by(Ticket.created_at.desc())
    )
    if category:
        if category not in TICKET_CATEGORIES:
            abort(404)
        stmt = stmt.where(Ticket.status.in_(TICKET_CATEGORIES[category]))
    else:
        stmt = stmt.where(Ticket.status.in_(("open", "new", "pending")))

    return render_template(
        "admin/tickets.html",
        title="Support Tickets",
        tickets=db.session.scalars(stmt).all(),
        selected_category=category,
    )


@admin_bp.get("/tickets/<ticket_id>")
@role_required(*STAFF_ROLES)
def ticket_detail(ticket_id: str):
    ticket = _get_queue_ticket_or_404(ticket_id)
    _audit_admin_action(
        "ticket.viewed",
        "Ticket",
        ticket.id,
        {"customer_id": ticket.customer_id, "status": ticket.status},
    )
    return render_template("admin/ticket_detail.html", title=ticket.subject, ticket=ticket)


@admin_bp.post("/tickets/<ticket_id>/messages")
@role_required(*STAFF_ROLES)
def respond_ticket(ticket_id: str):
    ticket = _get_queue_ticket_or_404(ticket_id)
    body = (request.form.get("body") or "").strip()
    if not body:
        flash("Message is required.")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))

    if len(body) > MAX_MESSAGE_LENGTH:
        flash(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))

    ticket.assigned_staff_id = session["user_id"]
    if ticket.status != "completed":
        ticket.status = "pending"

    db.session.add(
        TicketMessage(ticket_id=ticket.id, author_id=session["user_id"], body=body)
    )
    db.session.commit()
    _audit_admin_action("ticket.responded", "Ticket", ticket.id, {"status": ticket.status})
    flash("Response sent.")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))


@admin_bp.post("/tickets/<ticket_id>/pending")
@role_required(*STAFF_ROLES)
def pending_ticket(ticket_id: str):
    ticket = _get_queue_ticket_or_404(ticket_id)
    ticket.assigned_staff_id = session["user_id"]
    ticket.status = "pending"
    db.session.commit()
    _audit_admin_action("ticket.status_changed", "Ticket", ticket.id, {"status": "pending"})
    flash("Ticket marked pending.")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))


@admin_bp.post("/tickets/<ticket_id>/complete")
@role_required(*STAFF_ROLES)
def complete_ticket(ticket_id: str):
    ticket = _get_queue_ticket_or_404(ticket_id)
    ticket.assigned_staff_id = session["user_id"]
    ticket.status = "completed"
    db.session.commit()
    _audit_admin_action("ticket.status_changed", "Ticket", ticket.id, {"status": "completed"})
    flash("Ticket marked completed.")
    return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))

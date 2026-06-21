"""Support ticket triage: staff view the queue, respond, and change status."""
from flask import abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from app.extensions import db
from app.models import Ticket, TicketMessage
from app.security.decorators import role_required
from app.utils.identifiers import is_uuid

from . import admin_bp
from ._helpers import STAFF_ROLES

TICKET_CATEGORIES = {
    "new": ("new",),
    "pending": ("pending",),
    "completed": ("completed",),
}


def _get_ticket_or_404(ticket_id: str) -> Ticket:
    if not is_uuid(ticket_id):
        abort(404)
    ticket = db.session.get(Ticket, ticket_id)
    if ticket is None:
        abort(404)
    return ticket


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

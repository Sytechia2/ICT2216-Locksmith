from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import select

from ..extensions import db
from ..models import Ticket, TicketMessage
from ..models.user import User
from ..security.decorators import login_required

support_bp = Blueprint("support", __name__, url_prefix="/support")

TICKET_RATE_LIMIT_PER_DAY = 5


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _ticket_to_dict(ticket: Ticket) -> dict:
    return {
        "id": ticket.id,
        "customer_id": ticket.customer_id,
        "subject": ticket.subject,
        "status": ticket.status,
        "created_at": ticket.created_at.isoformat() if ticket.created_at else None,
        "messages": [
            {
                "id": message.id,
                "author_id": message.author_id,
                "body": message.body,
                "created_at": message.created_at.isoformat() if message.created_at else None,
            }
            for message in ticket.messages
        ],
    }


def _get_customer_ticket_or_404(ticket_id: str, user: User) -> Ticket:
    try:
        UUID(ticket_id)
    except ValueError:
        abort(404)

    ticket = db.session.scalar(
        select(Ticket).where(
            Ticket.id == ticket_id,
            Ticket.customer_id == user.id,
        )
    )
    if ticket is None:
        abort(404)
    return ticket


@support_bp.get("")
@support_bp.get("/")
@login_required
def index():
    user = _current_user()
    if not user:
        abort(401)

    tickets = db.session.scalars(
        select(Ticket)
        .where(Ticket.customer_id == user.id)
        .order_by(Ticket.created_at.desc())
    ).all()
    return render_template("support/index.html", title="Support", tickets=tickets)


@support_bp.post("/tickets")
@login_required
def create_ticket():
    user = _current_user()
    if not user:
        abort(401)

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    tickets_today = db.session.scalar(
        select(db.func.count())
        .select_from(Ticket)
        .where(
            Ticket.customer_id == user.id,
            Ticket.created_at >= today_start,
        )
    )
    if tickets_today >= TICKET_RATE_LIMIT_PER_DAY:
        if request.form:
            flash("Ticket rate limit exceeded. Please try again tomorrow.")
            return redirect(url_for("support.index"))
        return jsonify({"error": "Ticket rate limit exceeded"}), 429

    payload = request.get_json(silent=True) or request.form
    subject = (payload.get("subject") or "").strip()
    body = (payload.get("body") or "").strip()

    if not subject or not body:
        if request.form:
            flash("Subject and message are required.")
            return redirect(url_for("support.index"))
        return jsonify({"error": "subject and body are required"}), 400

    ticket = Ticket(customer_id=user.id, subject=subject[:160], status="new")
    message = TicketMessage(ticket=ticket, author_id=user.id, body=body)
    db.session.add_all([ticket, message])
    db.session.commit()

    if request.form:
        flash("Support ticket created.")
        return redirect(url_for("support.detail", ticket_id=ticket.id))

    return jsonify(_ticket_to_dict(ticket)), 201


@support_bp.get("/tickets/<ticket_id>")
@login_required
def detail(ticket_id: str):
    user = _current_user()
    if not user:
        abort(401)

    ticket = _get_customer_ticket_or_404(ticket_id, user)
    return render_template("support/detail.html", title=ticket.subject, ticket=ticket)


@support_bp.post("/tickets/<ticket_id>/messages")
@login_required
def add_message(ticket_id: str):
    user = _current_user()
    if not user:
        abort(401)

    ticket = _get_customer_ticket_or_404(ticket_id, user)
    if ticket.status == "completed":
        flash("Completed tickets cannot be updated.")
        return redirect(url_for("support.detail", ticket_id=ticket.id))

    body = (request.form.get("body") or "").strip()
    if not body:
        flash("Message is required.")
        return redirect(url_for("support.detail", ticket_id=ticket.id))

    ticket.status = "new"
    db.session.add(TicketMessage(ticket_id=ticket.id, author_id=user.id, body=body))
    db.session.commit()

    flash("Message added.")
    return redirect(url_for("support.detail", ticket_id=ticket.id))

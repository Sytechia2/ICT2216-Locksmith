from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for
from flask_limiter.util import get_remote_address
from sqlalchemy import select

from ..extensions import db, limiter
from ..models import Order, Ticket, TicketMessage
from ..models.service import Booking
from ..models.user import User
from ..security.decorators import login_required
from ..services import audit_log

support_bp = Blueprint("support", __name__, url_prefix="/support")

TICKET_RATE_LIMIT_PER_DAY = 5
MAX_SUBJECT_LENGTH = 160
MAX_MESSAGE_LENGTH = 5000


def _ticket_rate_key():
    """Per-account key for support rate limits (not per-IP)."""
    return session.get("user_id") or get_remote_address()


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
        "order_id": ticket.order_id,
        "booking_id": ticket.booking_id,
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


def _customer_orders(user: User):
    return db.session.scalars(
        select(Order)
        .where(Order.customer_id == user.id)
        .order_by(Order.created_at.desc())
    ).all()


def _customer_bookings(user: User):
    return db.session.scalars(
        select(Booking)
        .where(Booking.customer_id == user.id)
        .order_by(Booking.scheduled_at.desc())
    ).all()


def _json_or_form_error(message: str, status_code: int):
    if request.form:
        flash(message)
        return redirect(url_for("support.index"))
    return jsonify({"error": message}), status_code


def _selected_ticket_reference(user: User, payload):
    reference = (payload.get("reference") or "").strip()
    order_id = (payload.get("order_id") or "").strip()
    booking_id = (payload.get("booking_id") or "").strip()

    if reference:
        try:
            reference_type, reference_id = reference.split(":", 1)
        except ValueError:
            return None, None, "Please choose a valid order or service booking.", 400
        if reference_type == "order":
            order_id = reference_id.strip()
            booking_id = ""
        elif reference_type == "booking":
            booking_id = reference_id.strip()
            order_id = ""
        else:
            return None, None, "Please choose a valid order or service booking.", 400

    if bool(order_id) == bool(booking_id):
        return None, None, "Choose one order or service booking for this ticket.", 400

    if order_id:
        order = db.session.scalar(
            select(Order).where(Order.id == order_id, Order.customer_id == user.id)
        )
        if order is None:
            return None, None, "Order or service booking was not found.", 404
        return order.id, None, None, None

    booking = db.session.scalar(
        select(Booking).where(Booking.id == booking_id, Booking.customer_id == user.id)
    )
    if booking is None:
        return None, None, "Order or service booking was not found.", 404
    return None, booking.id, None, None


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
    return render_template(
        "support/index.html",
        title="Support",
        tickets=tickets,
        orders=_customer_orders(user),
        bookings=_customer_bookings(user),
    )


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
    order_id, booking_id, reference_error, reference_status = _selected_ticket_reference(user, payload)

    if reference_error:
        return _json_or_form_error(reference_error, reference_status)

    if not subject or not body:
        return _json_or_form_error("Subject and message are required.", 400)

    if len(subject) > MAX_SUBJECT_LENGTH:
        return _json_or_form_error(f"Subject must be {MAX_SUBJECT_LENGTH} characters or fewer.", 400)

    if len(body) > MAX_MESSAGE_LENGTH:
        return _json_or_form_error(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.", 400)

    ticket = Ticket(
        customer_id=user.id,
        order_id=order_id,
        booking_id=booking_id,
        subject=subject[:160],
        status="new",
    )
    message = TicketMessage(ticket=ticket, author_id=user.id, body=body)
    db.session.add_all([ticket, message])
    db.session.commit()

    audit_log(
        actor_id=user.id,
        action="support.ticket_created",
        target_type="Ticket",
        target_id=ticket.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"order_id": order_id, "booking_id": booking_id},
    )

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
@limiter.limit("30 per hour", methods=["POST"], key_func=_ticket_rate_key)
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

    if len(body) > MAX_MESSAGE_LENGTH:
        flash(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.")
        return redirect(url_for("support.detail", ticket_id=ticket.id))

    ticket.status = "new"
    db.session.add(TicketMessage(ticket_id=ticket.id, author_id=user.id, body=body))
    db.session.commit()

    audit_log(
        actor_id=user.id,
        action="support.message_added",
        target_type="Ticket",
        target_id=ticket.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={},
    )

    flash("Message added.")
    return redirect(url_for("support.detail", ticket_id=ticket.id))

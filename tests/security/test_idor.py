"""Object-level authorization / IDOR contract (SR-09, per docs/security-patterns.md).

For customer-owned records the read path must return a *generic 404* when the
caller is not the owner — never a 403, because a 403 on an existing object
confirms the ID exists (an enumeration oracle). A malformed UUID must also 404
rather than 500. This module gathers the read-path checks for the four owned
record families (order, booking-via-job, support ticket, review image) in one
security-categorised place; the feature suites cover the same routes from the
behaviour side.
"""
from datetime import datetime, timedelta, timezone

from tests.factories import (
    login,
    make_job,
    make_order,
    make_review,
    make_user,
)
from app.extensions import db
from app.models import Booking, Review, Ticket, TicketMessage


def test_order_detail_is_404_for_non_owner(app, client):
    owner = make_user(username="idor-order-owner", role="Customer")
    attacker = make_user(username="idor-order-attacker", role="Customer")
    order = make_order(owner)

    login(client, attacker)
    resp = client.get(f"/orders/{order.id}")
    assert resp.status_code == 404
    assert resp.status_code != 403


def test_job_detail_is_404_for_non_assignee_technician(app, client):
    customer = make_user(username="idor-job-cust", role="Customer")
    owner_tech = make_user(username="idor-job-tech-a", role="Technician")
    other_tech = make_user(username="idor-job-tech-b", role="Technician")
    job = make_job(customer, owner_tech, status="in_progress")

    login(client, other_tech)
    resp = client.get(f"/service/jobs/{job.id}")
    assert resp.status_code == 404
    assert resp.status_code != 403


def test_support_ticket_is_404_for_non_owner(app, client):
    owner = make_user(username="idor-ticket-owner", role="Customer")
    attacker = make_user(username="idor-ticket-attacker", role="Customer")
    ticket = Ticket(customer_id=owner.id, subject="Private", status="new")
    db.session.add(ticket)
    db.session.flush()
    db.session.add(TicketMessage(ticket_id=ticket.id, author_id=owner.id, body="secret"))
    db.session.commit()

    login(client, attacker)
    resp = client.get(f"/support/tickets/{ticket.id}")
    assert resp.status_code == 404
    assert resp.status_code != 403


def test_review_image_is_404_when_not_an_approved_review(app, client):
    """The review-image read enforces object state: a non-approved review's
    image is not served, returning 404 rather than leaking its existence."""
    customer = make_user(username="idor-review-owner", role="Customer")
    flagged = make_review(customer, status=Review.STATUS_FLAGGED)
    flagged.image_path = "flagged.png"
    db.session.commit()

    resp = client.get(f"/products/reviews/{flagged.id}/image")
    assert resp.status_code == 404


def test_booking_cancel_is_404_for_non_owner(app, client):
    owner = make_user(username="idor-booking-owner", role="Customer")
    attacker = make_user(username="idor-booking-attacker", role="Customer")
    booking = Booking(
        customer_id=owner.id,
        service_type="Lock Repair",
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=3),
        customer_address="1 Test Way",
        status="pending",
    )
    db.session.add(booking)
    db.session.commit()

    login(client, attacker)
    resp = client.post(f"/service/bookings/{booking.id}/cancel")
    assert resp.status_code == 404
    assert resp.status_code != 403


def test_malformed_uuid_is_404_not_500(app, client):
    attacker = make_user(username="idor-malformed", role="Customer")
    login(client, attacker)
    assert client.get("/orders/not-a-uuid").status_code == 404

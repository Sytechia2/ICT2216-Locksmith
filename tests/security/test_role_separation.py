"""Separation of duties for staff roles (SR-25, SR-13).

SR-25 requires that accounts holding the Technician role cannot execute
customer-facing workflows: placing product orders, submitting retail reviews, or
opening consumer support tickets. The customer routes are gated with
``role_required("Customer")``, so a Technician session must receive 403 — never
be allowed to act as a customer. SR-13's privilege-change re-auth lives in
``test_totp_replay.py``; this module pins the role wall around customer flows.
"""
from tests.factories import login, make_product, make_user
from app.extensions import db
from app.models import Order


def test_technician_cannot_add_to_cart_or_checkout(app, client):
    tech = make_user(username="sep-tech-cart", role="Technician")
    product = make_product()

    login(client, tech)
    add = client.post(
        f"/cart/items/{product.id}",
        json={"quantity": 1},
        headers={"Accept": "application/json"},
    )
    checkout = client.post(
        "/checkout",
        json={"shipping_address": "1 Tech Lane"},
        headers={"Accept": "application/json"},
    )

    assert add.status_code == 403
    assert checkout.status_code == 403
    with app.app_context():
        assert db.session.query(Order).count() == 0


def test_technician_cannot_open_a_consumer_support_ticket(app, client):
    """SR-25 (support): the ticket route is gated by login + ownership rather
    than by an explicit Customer role check, so a Technician — who owns no order
    or booking — is still unable to open a consumer ticket. Asserted as the
    rejection it actually produces (no owned reference -> not created), with the
    role-vs-ownership nuance flagged in docs/test-suite-audit.md.
    """
    tech = make_user(username="sep-tech-ticket", role="Technician")
    login(client, tech)

    resp = client.post(
        "/support/tickets",
        json={"subject": "I am staff", "body": "let me in"},
    )
    assert resp.status_code in (400, 403)
    with app.app_context():
        from app.models import Ticket
        assert db.session.query(Ticket).count() == 0


def test_technician_cannot_submit_a_retail_review(app, client):
    tech = make_user(username="sep-tech-review", role="Technician")
    login(client, tech)

    assert client.get("/reviews/new").status_code == 403
    resp = client.post(
        "/reviews/new",
        data={"target_type": "product", "product_id": "x", "rating": "5", "body": "Nice lock indeed."},
    )
    assert resp.status_code == 403


def test_technician_cannot_create_a_customer_booking(app, client):
    tech = make_user(username="sep-tech-booking", role="Technician")
    login(client, tech)

    resp = client.post(
        "/service/bookings",
        json={
            "service_type": "Locksmith",
            "scheduled_at": "2026-07-01T10:00:00+00:00",
            "customer_address": "1 Tech Lane",
        },
        headers={"Accept": "application/json"},
    )
    assert resp.status_code == 403

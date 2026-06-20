from datetime import datetime, timezone

from app.extensions import db
from app.models import Ticket, TicketMessage
from app.models.user import User


def _create_user(app, username, email, role="Customer"):
    with app.app_context():
        user = User(username=username, email=email, role=role, is_verified=True, is_active=True)
        user.set_password("password123")
        db.session.add(user)
        db.session.commit()
        return user.id, user.session_version


def _login_user(client, user_id, session_version, role="Customer"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["role"] = role
        sess["session_version"] = session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


def test_ticket_creation_requires_login(client):
    response = client.post("/support/tickets", data={"subject": "Help", "body": "Locked out"})
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]

    json_response = client.post("/support/tickets", json={"subject": "Help", "body": "Locked out"})
    assert json_response.status_code == 401


def test_customer_ticket_is_linked_to_authenticated_user_not_form_customer_id(app, client):
    alice_id, alice_session = _create_user(app, "alice", "alice.support@example.com")
    bob_id, _ = _create_user(app, "bob", "bob.support@example.com")
    _login_user(client, alice_id, alice_session)

    response = client.post(
        "/support/tickets",
        data={
            "subject": "Address question",
            "body": "Please help",
            "customer_id": bob_id,
        },
    )

    assert response.status_code == 302

    with app.app_context():
        ticket = db.session.query(Ticket).one()
        assert ticket.customer_id == alice_id
        assert ticket.customer_id != bob_id
        assert ticket.messages[0].author_id == alice_id


def test_customer_ticket_rate_limit_is_five_per_day(app, client):
    user_id, session_version = _create_user(app, "limit", "limit.support@example.com")
    _login_user(client, user_id, session_version)

    for i in range(5):
        response = client.post(
            "/support/tickets",
            json={"subject": f"Ticket {i}", "body": "Please help"},
        )
        assert response.status_code == 201

    response = client.post(
        "/support/tickets",
        json={"subject": "Ticket 6", "body": "Please help"},
    )

    assert response.status_code == 429


def test_staff_can_respond_from_admin_tickets(app, client):
    customer_id, customer_session = _create_user(app, "customer", "customer.support@example.com")
    staff_id, staff_session = _create_user(app, "staff", "staff.support@example.com", role="Admin")

    _login_user(client, customer_id, customer_session)
    response = client.post(
        "/support/tickets",
        json={"subject": "Lock issue", "body": "My lock is stuck"},
    )
    ticket_id = response.get_json()["id"]

    _login_user(client, staff_id, staff_session, role="Admin")
    list_response = client.get("/admin/tickets")
    assert list_response.status_code == 200
    assert b"Lock issue" in list_response.data

    reply_response = client.post(
        f"/admin/tickets/{ticket_id}/messages",
        data={"body": "We will help after verifying your account."},
    )

    assert reply_response.status_code == 302

    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.assigned_staff_id == staff_id
        assert ticket.status == "pending"
        messages = db.session.query(TicketMessage).filter_by(ticket_id=ticket_id).all()
        assert len(messages) == 2
        assert messages[-1].author_id == staff_id


def test_customer_can_post_followup_and_staff_can_complete_ticket(app, client):
    customer_id, customer_session = _create_user(app, "followup", "followup.support@example.com")
    staff_id, staff_session = _create_user(app, "admin", "admin.support@example.com", role="Admin")

    _login_user(client, customer_id, customer_session)
    response = client.post(
        "/support/tickets",
        json={"subject": "Follow up", "body": "Initial message"},
    )
    ticket_id = response.get_json()["id"]

    followup_response = client.post(
        f"/support/tickets/{ticket_id}/messages",
        data={"body": "Additional information"},
    )
    assert followup_response.status_code == 302

    _login_user(client, staff_id, staff_session, role="Admin")
    complete_response = client.post(f"/admin/tickets/{ticket_id}/complete")
    assert complete_response.status_code == 302

    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.status == "completed"
        assert ticket.assigned_staff_id == staff_id
        messages = db.session.query(TicketMessage).filter_by(ticket_id=ticket_id).all()
        assert len(messages) == 2


def test_staff_can_mark_completed_ticket_pending_again(app, client):
    customer_id, customer_session = _create_user(app, "reopen", "reopen.support@example.com")
    staff_id, staff_session = _create_user(app, "reopenadmin", "reopenadmin.support@example.com", role="Admin")

    _login_user(client, customer_id, customer_session)
    response = client.post(
        "/support/tickets",
        json={"subject": "Reopen test", "body": "Initial message"},
    )
    ticket_id = response.get_json()["id"]

    _login_user(client, staff_id, staff_session, role="Admin")
    assert client.post(f"/admin/tickets/{ticket_id}/complete").status_code == 302

    pending_response = client.post(f"/admin/tickets/{ticket_id}/pending")
    assert pending_response.status_code == 302

    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.status == "pending"
        assert ticket.assigned_staff_id == staff_id

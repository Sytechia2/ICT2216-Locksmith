"""Security hardening tests for the support feature.

Covers: cross-customer IDOR, oversized-body rejection (customer + staff),
audit logging of ticket actions, staff-email non-disclosure to customers,
and the per-account reply rate limit.
"""
import tempfile
from datetime import datetime, timezone

import pytest

from app import create_app
from app.extensions import db, limiter
from app.models import AuditLog, Order, Ticket, TicketMessage
from app.models.user import User


def _user(app, username, role="Customer", email=None):
    with app.app_context():
        u = User(username=username, email=email or f"{username}@example.com",
                 role=role, is_verified=True, is_active=True)
        u.set_password("password123")
        db.session.add(u)
        db.session.commit()
        return u.id, u.session_version


def _order(app, customer_id):
    with app.app_context():
        o = Order(customer_id=customer_id, status="completed",
                  shipping_address="1 Street", total_amount=10)
        db.session.add(o)
        db.session.commit()
        return o.id


def _make_ticket(app, customer_id, subject="Help", body="Initial message"):
    with app.app_context():
        t = Ticket(customer_id=customer_id, subject=subject, status="new")
        db.session.add(t)
        db.session.flush()
        db.session.add(TicketMessage(ticket_id=t.id, author_id=customer_id, body=body))
        db.session.commit()
        return t.id


def _login(client, uid, sv, role="Customer"):
    with client.session_transaction() as s:
        s["user_id"] = uid
        s["session_version"] = sv
        s["role"] = role
        now = datetime.now(timezone.utc).isoformat()
        s["created_at"] = now
        s["last_active"] = now


# --- IDOR ----------------------------------------------------------------
def test_cross_customer_cannot_access_or_reply_to_others_ticket(app, client):
    a_id, _ = _user(app, "alice_sec")
    b_id, b_sv = _user(app, "bob_sec")
    ticket_id = _make_ticket(app, a_id, subject="ALICE PRIVATE")

    _login(client, b_id, b_sv)
    assert client.get(f"/support/tickets/{ticket_id}").status_code == 404
    assert client.post(f"/support/tickets/{ticket_id}/messages", data={"body": "sneak"}).status_code == 404
    with app.app_context():
        # Only the original message remains; Bob's injection was rejected.
        assert db.session.query(TicketMessage).filter_by(ticket_id=ticket_id).count() == 1


# --- Oversized body rejection -------------------------------------------
def test_create_ticket_rejects_oversized_body(app, client):
    uid, sv = _user(app, "bigcreate")
    oid = _order(app, uid)
    _login(client, uid, sv)
    resp = client.post("/support/tickets", json={"subject": "x", "body": "A" * 5001, "order_id": oid})
    assert resp.status_code == 400
    with app.app_context():
        assert db.session.query(Ticket).count() == 0


def test_customer_reply_rejects_oversized_body(app, client):
    uid, sv = _user(app, "bigreply")
    tid = _make_ticket(app, uid)
    _login(client, uid, sv)
    resp = client.post(f"/support/tickets/{tid}/messages", data={"body": "A" * 5001})
    assert resp.status_code == 302
    with app.app_context():
        assert db.session.query(TicketMessage).filter_by(ticket_id=tid).count() == 1


def test_staff_reply_rejects_oversized_body(app, client):
    cust_id, _ = _user(app, "scust")
    staff_id, staff_sv = _user(app, "sstaff", role="Admin")
    tid = _make_ticket(app, cust_id)
    _login(client, staff_id, staff_sv, role="Admin")
    resp = client.post(f"/admin/tickets/{tid}/messages", data={"body": "A" * 5001})
    assert resp.status_code == 302
    with app.app_context():
        assert db.session.query(TicketMessage).filter_by(ticket_id=tid).count() == 1


# --- Audit logging -------------------------------------------------------
def test_ticket_create_and_message_are_audited(app, client):
    uid, sv = _user(app, "auditc")
    oid = _order(app, uid)
    _login(client, uid, sv)
    tid = client.post("/support/tickets", json={"subject": "Audit", "body": "msg", "order_id": oid}).get_json()["id"]
    client.post(f"/support/tickets/{tid}/messages", data={"body": "follow up"})
    with app.app_context():
        assert db.session.query(AuditLog).filter_by(action="support.ticket_created", target_id=tid).count() == 1
        assert db.session.query(AuditLog).filter_by(action="support.message_added", target_id=tid).count() == 1


# --- Staff identity non-disclosure --------------------------------------
def test_staff_email_not_shown_to_customer(app, client):
    cust_id, cust_sv = _user(app, "ccust")
    staff_id, staff_sv = _user(app, "cstaff", role="Admin", email="secret.staff@internal.example")
    tid = _make_ticket(app, cust_id)

    _login(client, staff_id, staff_sv, role="Admin")
    client.post(f"/admin/tickets/{tid}/messages", data={"body": "Staff reply text"})

    _login(client, cust_id, cust_sv)
    data = client.get(f"/support/tickets/{tid}").data
    assert b"Support team" in data
    assert b"Staff reply text" in data
    assert b"secret.staff@internal.example" not in data


# --- Reply rate limit (per account) -------------------------------------
@pytest.fixture
def rate_limited_app():
    class RLConfig:
        DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        RATELIMIT_ENABLED = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        SECRET_KEY = "test-secret"
        WTF_CSRF_ENABLED = False
        SESSION_TYPE = "filesystem"
        SESSION_FILE_DIR = tempfile.mkdtemp()
        SESSION_USE_SIGNER = True
        SESSION_PERMANENT = False
        RATELIMIT_ENABLED = True
        RATELIMIT_STORAGE_URI = "memory://"

    app = create_app(RLConfig)
    with app.app_context():
        db.create_all()
        try:
            limiter.reset()
        except Exception:
            pass
        yield app
        db.session.remove()
        db.drop_all()


def test_customer_reply_rate_limit(rate_limited_app):
    app = rate_limited_app
    client = app.test_client()
    uid, sv = _user(app, "rluser")
    tid = _make_ticket(app, uid)
    _login(client, uid, sv)
    first = [client.post(f"/support/tickets/{tid}/messages", data={"body": "m"}).status_code for _ in range(30)]
    assert all(s == 302 for s in first)
    assert client.post(f"/support/tickets/{tid}/messages", data={"body": "m"}).status_code == 429

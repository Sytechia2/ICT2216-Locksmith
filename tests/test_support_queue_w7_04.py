"""Tests for W7-04: support queue RBAC + PII masking + view auditing + XSS.

Builds on W7-03 support tickets. STAFF_ROLES = {Technician, Admin}.
"""
from datetime import datetime, timezone

from app.extensions import db
from app.models import AuditLog, Ticket, TicketMessage
from app.models.user import User


def create_user(username, role, email=None, phone=None, address=None):
    user = User(
        username=username,
        email=email or f"{username}@example.com",
        role=role,
        is_verified=True,
        is_active=True,
        phone=phone,
        address=address,
    )
    user.set_password("correct horse battery staple")
    db.session.add(user)
    db.session.flush()
    return user


def create_ticket(customer, *, assigned_staff=None, status="new", subject="Help please"):
    ticket = Ticket(
        customer_id=customer.id,
        assigned_staff_id=assigned_staff.id if assigned_staff else None,
        subject=subject,
        status=status,
    )
    db.session.add(ticket)
    db.session.flush()
    return ticket


def add_message(ticket, author, body):
    db.session.add(TicketMessage(ticket_id=ticket.id, author_id=author.id, body=body))
    db.session.flush()


def login_as(client, user):
    with client.session_transaction() as sess:
        sess["user_id"] = user.id
        sess["role"] = user.role
        sess["session_version"] = user.session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


# --- Queue RBAC (MUC-D4-03) ---------------------------------------------
def test_staff_queue_hides_other_staffs_tickets(client):
    cust = create_user("qcust", "Customer")
    staff_a = create_user("staff_a", "Technician")
    staff_b = create_user("staff_b", "Technician")
    other = create_ticket(cust, assigned_staff=staff_b, status="pending", subject="OTHER STAFF TICKET")
    db.session.commit()

    login_as(client, staff_a)
    # Not in staff A's list...
    resp = client.get("/admin/tickets?category=pending")
    assert resp.status_code == 200
    assert b"OTHER STAFF TICKET" not in resp.data
    assert other.id.encode() not in resp.data
    # ...and not reachable directly (404, not 403, so existence isn't leaked).
    assert client.get(f"/admin/tickets/{other.id}").status_code == 404


def test_staff_sees_own_and_unassigned(client):
    cust = create_user("qcust2", "Customer")
    staff_a = create_user("staff_a2", "Technician")
    unassigned = create_ticket(cust, status="new", subject="UNASSIGNED POOL")
    mine = create_ticket(cust, assigned_staff=staff_a, status="pending", subject="MY TICKET")
    db.session.commit()

    login_as(client, staff_a)
    resp = client.get("/admin/tickets")
    assert resp.status_code == 200
    assert b"UNASSIGNED POOL" in resp.data
    assert b"MY TICKET" in resp.data
    assert client.get(f"/admin/tickets/{unassigned.id}").status_code == 200
    assert client.get(f"/admin/tickets/{mine.id}").status_code == 200


# --- PII masking ---------------------------------------------------------
def test_ticket_list_masks_customer_pii(client):
    cust = create_user(
        "pii", "Customer",
        email="alice.long@example.com",
        phone="+65 9123 4567",
        address="12 Secret Road, Tampines, Singapore",
    )
    staff = create_user("pii_staff", "Technician")
    create_ticket(cust, status="new", subject="Masking check")
    db.session.commit()

    login_as(client, staff)
    data = client.get("/admin/tickets").data

    # Masked forms are shown...
    assert b"a***@example.com" in data
    assert b"Singapore" in data          # district only
    assert b"4567" in data               # partial phone
    # ...full PII is NOT.
    assert b"alice.long@example.com" not in data
    assert b"12 Secret Road" not in data
    assert b"9123" not in data           # the non-trailing phone digits are masked


# --- View auditing -------------------------------------------------------
def test_ticket_view_is_audited(client):
    cust = create_user("acust", "Customer")
    staff = create_user("astaff", "Technician")
    ticket = create_ticket(cust, status="new")
    db.session.commit()

    login_as(client, staff)
    assert client.get(f"/admin/tickets/{ticket.id}").status_code == 200
    entry = db.session.query(AuditLog).filter_by(action="ticket.viewed", target_id=ticket.id).one()
    assert entry is not None


# --- XSS prevention ------------------------------------------------------
def test_ticket_message_and_subject_are_escaped(client):
    cust = create_user("xcust", "Customer")
    staff = create_user("xstaff", "Technician")
    ticket = create_ticket(cust, status="new", subject="<script>alert('subj')</script>")
    add_message(ticket, cust, "<script>alert('xss')</script> please help")
    db.session.commit()

    login_as(client, staff)
    data = client.get(f"/admin/tickets/{ticket.id}").data
    assert b"&lt;script&gt;" in data
    assert b"<script>alert('xss')</script>" not in data
    assert b"<script>alert('subj')</script>" not in data


# --- RBAC: non-staff denied ----------------------------------------------
def test_non_staff_cannot_access_ticket_queue(client):
    cust = create_user("ncust", "Customer")
    ticket = create_ticket(cust, status="new")
    db.session.commit()

    login_as(client, cust)
    assert client.get("/admin/tickets").status_code == 403
    assert client.get(f"/admin/tickets/{ticket.id}").status_code == 403

    with client.session_transaction() as sess:
        sess.clear()
    assert client.get("/admin/tickets").status_code == 302


# --- Regression: freshly created ticket must be visible to staff ----------
def test_freshly_created_ticket_appears_in_default_queue(client):
    """A ticket created with the MODEL DEFAULT status must show in the queue.

    Guards the status mismatch the lead flagged: the model used to default to
    "open" while the queue only showed new/pending, hiding such tickets.
    """
    cust = create_user("dcust", "Customer")
    staff = create_user("dstaff", "Technician")
    # No explicit status -> relies on the model default.
    ticket = Ticket(customer_id=cust.id, subject="DEFAULT STATUS TICKET")
    db.session.add(ticket)
    db.session.commit()

    assert ticket.status == "new"  # model default aligned to 'new' (was 'open')

    login_as(client, staff)
    resp = client.get("/admin/tickets")
    assert resp.status_code == 200
    assert b"DEFAULT STATUS TICKET" in resp.data

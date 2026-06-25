"""2FA step-up replay rejection (SR-06).

Sensitive admin actions require a fresh TOTP code. The ``last_totp_counter``
guard records the time-step of the last accepted code and refuses any code whose
step is not strictly newer — so a code intercepted (or simply reused) cannot
authorise a second privileged action even while it is still inside its validity
window.
"""
from app.extensions import db
from app.models.user import User
from app.models import AuditLog

from tests.factories import login, make_user, totp_now


def test_same_totp_code_cannot_authorise_two_sensitive_actions(app, client):
    admin = make_user(username="replay-admin", role="Admin", totp=True)
    first = make_user(username="replay-target-1", role="Customer")
    second = make_user(username="replay-target-2", role="Customer")

    login(client, admin)
    code = totp_now(admin)

    # First use of the code: the suspend goes through.
    ok = client.post(f"/admin/users/{first.id}/suspend", data={"token": code})
    assert ok.status_code == 302
    assert db.session.get(User, first.id).is_active is False

    # Replaying the very same code for a second action is rejected.
    replay = client.post(f"/admin/users/{second.id}/suspend", data={"token": code})
    assert replay.status_code == 302
    assert db.session.get(User, second.id).is_active is True

    failed = db.session.query(AuditLog).filter_by(
        action="admin.user_suspended.reauth_failed"
    ).count()
    assert failed == 1


def test_counter_advances_so_a_newer_code_still_works(app, client):
    """A code from a newer time-step than the one stored is accepted: the guard
    blocks reuse, not all subsequent step-ups."""
    admin = make_user(username="advance-admin", role="Admin", totp=True)
    target_a = make_user(username="advance-a", role="Customer")
    target_b = make_user(username="advance-b", role="Customer")
    login(client, admin)

    code_a = totp_now(admin)
    assert client.post(f"/admin/users/{target_a.id}/suspend", data={"token": code_a}).status_code == 302
    assert db.session.get(User, target_a.id).is_active is False

    # Simulate the clock moving to the next 30s step by forcing the stored
    # counter back, then presenting the same code as if it were the newer step.
    refreshed = db.session.get(User, admin.id)
    refreshed.last_totp_counter = (refreshed.last_totp_counter or 0) - 1
    db.session.commit()

    code_b = totp_now(admin)
    assert client.post(f"/admin/users/{target_b.id}/suspend", data={"token": code_b}).status_code == 302
    assert db.session.get(User, target_b.id).is_active is False

"""Tests for app.blueprints.admin._helpers.

Covers the shared helper functions used by all admin route modules:
  - _consume_totp_counter (TOTP window logic)
  - _verify_admin_totp (step-up TOTP gate) – exercised through HTTP routes
  - _get_*_or_404 – exercised through HTTP routes that use them
  - _account_redirect – staff vs customer redirect logic

These tests exercise the helpers both directly (where possible) and through
the HTTP routes that call them.
"""
import uuid
from datetime import datetime, timezone

import pyotp

from app.extensions import db
from app.models import AuditLog
from app.models.user import User

from tests.factories import login, make_user, totp_now


# ---------------------------------------------------------------------------
# _consume_totp_counter – pure logic, tested directly inside an app context
# ---------------------------------------------------------------------------

class TestConsumeTotpCounter:
    def test_returns_counter_for_current_step(self, app):
        from app.blueprints.admin._helpers import _consume_totp_counter

        secret = pyotp.random_base32()
        totp = pyotp.TOTP(secret)
        token = totp.now()

        result = _consume_totp_counter(totp, token)
        assert result is not None
        assert isinstance(result, int)

    def test_returns_none_for_wrong_token(self, app):
        from app.blueprints.admin._helpers import _consume_totp_counter

        secret = pyotp.random_base32()
        totp = pyotp.TOTP(secret)

        result = _consume_totp_counter(totp, "000000")
        assert result is None

    def test_accepts_adjacent_time_steps(self, app):
        """The ±1 window must accept ±30-second codes."""
        from app.blueprints.admin._helpers import _consume_totp_counter
        from datetime import timedelta

        secret = pyotp.random_base32()
        totp = pyotp.TOTP(secret)

        # Get the token for the previous step (offset -1)
        prev_token = totp.at(datetime.now(timezone.utc) - timedelta(seconds=30))
        result = _consume_totp_counter(totp, prev_token)
        assert result is not None


# ---------------------------------------------------------------------------
# _verify_admin_totp – exercised via HTTP routes that call it
# ---------------------------------------------------------------------------

class TestVerifyAdminTotp:
    """The TOTP step-up gate is exercised through the suspend_user route,
    which requires TOTP verification before performing a sensitive action."""

    def test_valid_totp_allows_action(self, client):
        admin = make_user("totp_admin1", "Admin", totp=True)
        customer = make_user("totp_cust1", "Customer")

        login(client, admin)
        resp = client.post(
            f"/admin/users/{customer.id}/suspend",
            data={"token": totp_now(admin)},
        )

        assert resp.status_code == 302
        assert db.session.get(User, customer.id).is_active is False

    def test_invalid_totp_blocks_action(self, client):
        admin = make_user("totp_admin2", "Admin", totp=True)
        customer = make_user("totp_cust2", "Customer")

        login(client, admin)
        resp = client.post(
            f"/admin/users/{customer.id}/suspend",
            data={"token": "000000"},  # Wrong token
        )

        assert resp.status_code == 302
        # User should remain active (action was blocked)
        assert db.session.get(User, customer.id).is_active is True

    def test_missing_totp_blocks_action(self, client):
        admin = make_user("totp_admin3", "Admin", totp=True)
        customer = make_user("totp_cust3", "Customer")

        login(client, admin)
        resp = client.post(
            f"/admin/users/{customer.id}/suspend",
            data={},  # No token at all
        )

        assert resp.status_code == 302
        assert db.session.get(User, customer.id).is_active is True

    def test_invalid_totp_creates_reauth_failed_audit_log(self, client):
        admin = make_user("totp_admin4", "Admin", totp=True)
        customer = make_user("totp_cust4", "Customer")

        login(client, admin)
        client.post(
            f"/admin/users/{customer.id}/suspend",
            data={"token": "000000"},
        )

        failed_log = AuditLog.query.filter(
            AuditLog.action.like("%reauth_failed%")
        ).first()
        assert failed_log is not None

    def test_totp_code_cannot_be_reused(self, client):
        """The same TOTP code must not authorise two actions in the same step."""
        admin = make_user("totp_admin5", "Admin", totp=True)
        customer1 = make_user("totp_cust5a", "Customer")
        customer2 = make_user("totp_cust5b", "Customer")

        login(client, admin)
        token = totp_now(admin)

        # First use – should work
        client.post(f"/admin/users/{customer1.id}/suspend", data={"token": token})
        # Second use of same token – should fail
        client.post(f"/admin/users/{customer2.id}/suspend", data={"token": token})

        assert db.session.get(User, customer1.id).is_active is False
        # customer2 must NOT be suspended (token was already consumed)
        assert db.session.get(User, customer2.id).is_active is True


# ---------------------------------------------------------------------------
# _get_user_or_404 / _get_product_or_404 / _get_service_or_404
# Exercised through admin routes that use them
# ---------------------------------------------------------------------------

class TestGetOrFourOhFour:
    # _get_user_or_404
    def test_non_uuid_user_id_returns_404(self, client):
        admin = make_user("g404_admin1", "Admin", totp=True)
        login(client, admin)

        resp = client.post(
            "/admin/users/not-a-uuid/suspend",
            data={"token": totp_now(admin)},
        )
        assert resp.status_code == 404

    def test_unknown_uuid_user_returns_404(self, client):
        admin = make_user("g404_admin2", "Admin", totp=True)
        login(client, admin)

        resp = client.post(
            f"/admin/users/{uuid.uuid4()}/suspend",
            data={"token": totp_now(admin)},
        )
        assert resp.status_code == 404

    # _get_product_or_404 – exercised through deactivate_product
    def test_non_uuid_product_id_returns_404(self, client):
        admin = make_user("g404_admin3", "Admin", totp=True)
        login(client, admin)

        resp = client.post(
            "/admin/products/not-a-uuid/deactivate",
            data={"token": totp_now(admin)},
        )
        assert resp.status_code == 404

    def test_unknown_uuid_product_returns_404(self, client):
        admin = make_user("g404_admin4", "Admin", totp=True)
        login(client, admin)

        resp = client.post(
            f"/admin/products/{uuid.uuid4()}/deactivate",
            data={"token": totp_now(admin)},
        )
        assert resp.status_code == 404

    # _get_service_or_404 – exercised through deactivate_service
    def test_non_uuid_service_id_returns_404(self, client):
        admin = make_user("g404_admin5", "Admin", totp=True)
        login(client, admin)

        resp = client.post(
            "/admin/services/not-a-uuid/deactivate",
            data={"token": totp_now(admin)},
        )
        assert resp.status_code == 404

    def test_unknown_uuid_service_returns_404(self, client):
        admin = make_user("g404_admin6", "Admin", totp=True)
        login(client, admin)

        resp = client.post(
            f"/admin/services/{uuid.uuid4()}/deactivate",
            data={"token": totp_now(admin)},
        )
        assert resp.status_code == 404

    # _get_review_or_404 – exercised through approve_review
    def test_non_uuid_review_id_returns_404(self, client):
        admin = make_user("g404_admin7", "Admin")
        login(client, admin)

        resp = client.post("/admin/reviews/not-a-uuid/approve")
        assert resp.status_code == 404

    def test_unknown_uuid_review_returns_404(self, client):
        admin = make_user("g404_admin8", "Admin")
        login(client, admin)

        resp = client.post(f"/admin/reviews/{uuid.uuid4()}/approve")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# _account_redirect – redirect goes to staff page for staff users, customer
# page for non-staff users. Exercised through reactivate_user.
# ---------------------------------------------------------------------------

class TestAccountRedirect:
    def test_staff_user_redirects_to_staff_page(self, client):
        admin = make_user("redir_admin1", "Admin")
        tech = make_user("redir_tech1", "Technician", is_active=False)

        login(client, admin)
        resp = client.post(f"/admin/users/{tech.id}/reactivate")

        assert resp.status_code == 302
        assert "/admin/staff" in resp.headers["Location"]

    def test_customer_user_redirects_to_customers_page(self, client):
        admin = make_user("redir_admin2", "Admin")
        customer = make_user("redir_cust1", "Customer", is_active=False)

        login(client, admin)
        resp = client.post(f"/admin/users/{customer.id}/reactivate")

        assert resp.status_code == 302
        assert "/admin/customers" in resp.headers["Location"]
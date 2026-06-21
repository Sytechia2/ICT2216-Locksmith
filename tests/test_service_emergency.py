"""Tests for the service emergency endpoints and activate_emergency_booking helper.

Covers:
  - POST /service/emergency-lockout (emergency_lockout route)
  - activate_emergency_booking() helper (called from checkout after payment)
  - _technician_may_view_address() logic
"""
from datetime import datetime, timezone
from unittest.mock import patch

from app.extensions import db
from app.models import AuditLog, Booking
from app.models.user import User

from tests.factories import login, make_user


# ---------------------------------------------------------------------------
# POST /service/emergency-lockout
# ---------------------------------------------------------------------------

class TestEmergencyLockoutRoute:
    def test_creates_pending_payment_booking(self, client):
        customer = make_user("em_cust1", "Customer")

        login(client, customer)
        with patch("app.blueprints.service.emergency.url_for", return_value="/commerce/cart"):
            resp = client.post(
                "/service/emergency-lockout",
                data={"customer_address": "42 Urgent St", "lock_specification": "Front door"},
                follow_redirects=False,
            )

        assert resp.status_code == 302
        booking = Booking.query.filter_by(
            customer_id=customer.id, service_type="Emergency Lockout"
        ).first()
        assert booking is not None
        assert booking.status == "pending_payment"
        assert booking.customer_address == "42 Urgent St"
        assert booking.lock_specification == "Front door"

    def test_requires_customer_address(self, client):
        customer = make_user("em_cust2", "Customer")
        login(client, customer)

        resp = client.post(
            "/service/emergency-lockout",
            json={"lock_specification": "Front door"},
        )

        assert resp.status_code == 400
        data = resp.get_json()
        assert "customer_address" in data.get("error", "")

    def test_form_submission_missing_address_redirects_with_flash(self, client):
        customer = make_user("em_cust3", "Customer")
        login(client, customer)

        resp = client.post(
            "/service/emergency-lockout",
            data={"lock_specification": "Front door"},
            follow_redirects=True,
        )

        # Should redirect back and flash an error
        assert resp.status_code == 200

    def test_lock_specification_defaults_to_not_provided(self, client):
        customer = make_user("em_cust4", "Customer")
        login(client, customer)

        with patch("app.blueprints.service.emergency.url_for", return_value="/commerce/cart"):
            client.post(
                "/service/emergency-lockout",
                data={"customer_address": "5 No Spec Road"},
                follow_redirects=False,
            )

        booking = Booking.query.filter_by(customer_id=customer.id).first()
        assert booking.lock_specification == "Not Provided"

    def test_requires_authentication(self, client):
        resp = client.post(
            "/service/emergency-lockout",
            data={"customer_address": "1 Secret Lane"},
        )
        # Should redirect to login (not authed)
        assert resp.status_code == 302

    def test_technician_cannot_access_emergency_lockout(self, client):
        tech = make_user("em_tech1", "Technician")
        login(client, tech)

        resp = client.post(
            "/service/emergency-lockout",
            data={"customer_address": "99 Tech Road"},
        )

        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# activate_emergency_booking() helper
# ---------------------------------------------------------------------------

class TestActivateEmergencyBooking:
    def _make_pending_payment_booking(self, customer):
        booking = Booking(
            customer_id=customer.id,
            service_type="Emergency Lockout",
            scheduled_at=datetime.now(timezone.utc),
            status="pending_payment",
            customer_address="1 Emergency Ave",
            lock_specification="Front door",
        )
        db.session.add(booking)
        db.session.commit()
        return booking

    def test_activate_sets_status_to_urgent(self, app, client):
        from app.blueprints.service._helpers import activate_emergency_booking

        customer = make_user("actv_cust1", "Customer")
        booking = self._make_pending_payment_booking(customer)

        with app.test_request_context("/"):
            with patch("app.blueprints.service._helpers.send_telegram_alert"):
                result = activate_emergency_booking(booking.id)

        assert result is True
        db.session.refresh(booking)
        assert booking.status == "urgent"

    def test_activate_creates_job_with_emergency_pool_technician(self, app):
        from app.blueprints.service._helpers import activate_emergency_booking

        customer = make_user("actv_cust2", "Customer")
        booking = self._make_pending_payment_booking(customer)

        with app.test_request_context("/"):
            with patch("app.blueprints.service._helpers.send_telegram_alert"):
                activate_emergency_booking(booking.id)

        db.session.refresh(booking)
        assert booking.job is not None
        assert booking.job.status == "assigned"

        pool_user = User.query.filter_by(username="emergency_pool").first()
        assert pool_user is not None
        assert booking.job.technician_id == pool_user.id

    def test_activate_creates_audit_log(self, app):
        from app.blueprints.service._helpers import activate_emergency_booking

        customer = make_user("actv_cust3", "Customer")
        booking = self._make_pending_payment_booking(customer)

        with app.test_request_context("/"):
            with patch("app.blueprints.service._helpers.send_telegram_alert"):
                activate_emergency_booking(booking.id)

        audit = AuditLog.query.filter_by(
            action="EMERGENCY_DISPATCH_ACTIVATED",
            target_type="booking",
        ).first()
        assert audit is not None
        assert audit.actor_id == customer.id

    def test_activate_returns_false_for_wrong_status(self, app):
        from app.blueprints.service._helpers import activate_emergency_booking

        customer = make_user("actv_cust4", "Customer")
        booking = Booking(
            customer_id=customer.id,
            service_type="Emergency Lockout",
            scheduled_at=datetime.now(timezone.utc),
            status="pending",  # NOT pending_payment
            customer_address="2 Wrong Status St",
            lock_specification="",
        )
        db.session.add(booking)
        db.session.commit()

        with app.test_request_context("/"):
            result = activate_emergency_booking(booking.id)

        assert result is False
        db.session.refresh(booking)
        assert booking.status == "pending"

    def test_activate_returns_false_for_nonexistent_booking(self, app):
        import uuid
        from app.blueprints.service._helpers import activate_emergency_booking

        with app.test_request_context("/"):
            result = activate_emergency_booking(str(uuid.uuid4()))

        assert result is False

    def test_activate_sends_telegram_alert(self, app):
        from app.blueprints.service._helpers import activate_emergency_booking

        customer = make_user("actv_cust5", "Customer")
        booking = self._make_pending_payment_booking(customer)

        with app.test_request_context("/"):
            with patch("app.blueprints.service._helpers.send_telegram_alert") as mock_alert:
                activate_emergency_booking(booking.id)

        mock_alert.assert_called_once()
        alert_text = mock_alert.call_args[0][0]
        assert "EMERGENCY" in alert_text or "URGENT" in alert_text

    def test_activate_is_idempotent_creates_pool_user_only_once(self, app):
        from app.blueprints.service._helpers import activate_emergency_booking

        customer = make_user("actv_cust6", "Customer")
        booking1 = self._make_pending_payment_booking(customer)

        customer2 = make_user("actv_cust7", "Customer")
        booking2 = self._make_pending_payment_booking(customer2)

        with app.test_request_context("/"):
            with patch("app.blueprints.service._helpers.send_telegram_alert"):
                activate_emergency_booking(booking1.id)
                activate_emergency_booking(booking2.id)

        pool_count = User.query.filter_by(username="emergency_pool").count()
        assert pool_count == 1


# ---------------------------------------------------------------------------
# _technician_may_view_address() logic
# ---------------------------------------------------------------------------

class TestTechnicianMayViewAddress:
    def test_admin_can_always_view(self, app):
        from app.blueprints.service._helpers import _technician_may_view_address
        from tests.factories import make_job

        customer = make_user("addr_cust1", "Customer")
        tech = make_user("addr_tech1", "Technician")
        admin = make_user("addr_admin1", "Admin")
        job = make_job(customer, tech, status="assigned")

        assert _technician_may_view_address(job, admin) is True

    def test_assigned_technician_can_view_for_active_job(self, app):
        from app.blueprints.service._helpers import _technician_may_view_address
        from tests.factories import make_job

        customer = make_user("addr_cust2", "Customer")
        tech = make_user("addr_tech2", "Technician")
        job = make_job(customer, tech, status="assigned")

        assert _technician_may_view_address(job, tech) is True

    def test_technician_in_progress_can_view(self, app):
        from app.blueprints.service._helpers import _technician_may_view_address
        from tests.factories import make_job

        customer = make_user("addr_cust3", "Customer")
        tech = make_user("addr_tech3", "Technician")
        job = make_job(customer, tech, status="in_progress")

        assert _technician_may_view_address(job, tech) is True

    def test_technician_cannot_view_completed_job(self, app):
        from app.blueprints.service._helpers import _technician_may_view_address
        from tests.factories import make_job

        customer = make_user("addr_cust4", "Customer")
        tech = make_user("addr_tech4", "Technician")
        job = make_job(customer, tech, status="completed")

        assert _technician_may_view_address(job, tech) is False

    def test_different_technician_cannot_view_another_technicians_job(self, app):
        from app.blueprints.service._helpers import _technician_may_view_address
        from tests.factories import make_job

        customer = make_user("addr_cust5", "Customer")
        tech1 = make_user("addr_tech5a", "Technician")
        tech2 = make_user("addr_tech5b", "Technician")
        job = make_job(customer, tech1, status="assigned")

        # tech2 is not the assigned technician
        assert _technician_may_view_address(job, tech2) is False
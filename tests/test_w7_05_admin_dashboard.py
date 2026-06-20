from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pyotp

from app.controllers.auth_controller import _hash_token
from app.extensions import db
from app.models import AuditLog, Product, ServiceOffering
from app.models.user import User


def _create_user(username, role="Customer", active=True, totp=False):
    user = User(
        username=username,
        email=f"{username}@example.com",
        role=role,
        is_verified=True,
        is_active=active,
        is_staff=role in ("Admin", "Technician"),
    )
    user.set_password("Password123!")
    if totp:
        user.totp_secret = pyotp.random_base32()
        user.totp_enabled = True
    db.session.add(user)
    db.session.flush()
    return user


def _login(client, user):
    with client.session_transaction() as sess:
        sess["user_id"] = user.id
        sess["role"] = user.role
        sess["session_version"] = user.session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


def _totp(user):
    return pyotp.TOTP(user.totp_secret).now()


def test_admin_can_suspend_user_with_totp_and_login_is_blocked(client):
    admin = _create_user("w705-admin", "Admin", totp=True)
    customer = _create_user("w705-customer")
    db.session.commit()

    _login(client, admin)
    response = client.post(
        f"/admin/users/{customer.id}/suspend",
        data={"token": _totp(admin)},
    )

    assert response.status_code == 302
    suspended = db.session.get(User, customer.id)
    assert suspended.is_active is False
    assert suspended.suspended_at is not None
    assert suspended.session_version == 2
    assert db.session.query(AuditLog).filter_by(action="admin.user_suspended").count() == 1

    with client.session_transaction() as sess:
        sess.clear()
    login_response = client.post(
        "/auth/login",
        data={"email": customer.email, "password": "Password123!"},
    )

    assert login_response.status_code == 200
    with client.session_transaction() as sess:
        assert "user_id" not in sess


def test_invalid_totp_blocks_staff_role_change(client):
    admin = _create_user("w705-admin-role", "Admin", totp=True)
    tech = _create_user("w705-role-target", "Technician")
    db.session.commit()

    _login(client, admin)
    response = client.post(
        f"/admin/staff/{tech.id}/role",
        data={"role": "Admin", "token": "000000"},
    )

    assert response.status_code == 302
    assert db.session.get(User, tech.id).role == "Technician"
    assert db.session.query(AuditLog).filter_by(action="admin.staff_role_changed.reauth_failed").count() == 1


def test_customer_role_cannot_be_changed_to_staff(client):
    # The customer-management page exposes no role controls, and the staff role
    # endpoint refuses non-staff targets — a customer can never be promoted.
    admin = _create_user("w705-admin-noescalate", "Admin", totp=True)
    customer = _create_user("w705-noescalate-target")
    db.session.commit()

    _login(client, admin)
    response = client.post(
        f"/admin/staff/{customer.id}/role",
        data={"role": "Admin", "token": _totp(admin)},
    )

    assert response.status_code == 404
    refreshed = db.session.get(User, customer.id)
    assert refreshed.role == "Customer"
    assert refreshed.is_staff is False


def test_customers_and_staff_pages_are_separated(client):
    admin = _create_user("w705-admin-sep", "Admin", totp=True)
    _create_user("w705-sep-customer")
    _create_user("w705-sep-tech", "Technician")
    db.session.commit()

    _login(client, admin)
    customers_page = client.get("/admin/customers")
    staff_page = client.get("/admin/staff")

    assert b"w705-sep-customer" in customers_page.data
    assert b"w705-sep-customer" not in staff_page.data
    assert b"w705-sep-tech" in staff_page.data
    assert b"w705-sep-tech" not in customers_page.data


def test_admin_can_invite_staff_and_customer_role_is_rejected(client):
    admin = _create_user("w705-admin-invite", "Admin", totp=True)
    db.session.commit()

    _login(client, admin)
    invite = client.post(
        "/admin/staff/new",
        data={
            "username": "newtech",
            "email": "newtech@example.com",
            "role": "Technician",
            "token": _totp(admin),
        },
    )
    assert invite.status_code == 302
    invited = User.query.filter_by(username="newtech").one()
    assert invited.is_staff is True
    assert invited.role == "Technician"
    assert invited.password_hash is None
    assert invited.is_verified is False
    assert invited.invite_token_hash is not None
    assert db.session.query(AuditLog).filter_by(action="admin.staff_invited").count() == 1

    # Customer is not a valid invite role — form validation rejects it, no account created.
    rejected = client.post(
        "/admin/staff/new",
        data={
            "username": "shouldnotexist",
            "email": "shouldnotexist@example.com",
            "role": "Customer",
            "token": _totp(admin),
        },
    )
    assert rejected.status_code == 302
    assert User.query.filter_by(username="shouldnotexist").first() is None


def test_invite_without_totp_does_not_create_account(client):
    admin = _create_user("w705-admin-noinvite", "Admin", totp=True)
    db.session.commit()

    _login(client, admin)
    response = client.post(
        "/admin/staff/new",
        data={
            "username": "notcreated",
            "email": "notcreated@example.com",
            "role": "Admin",
            "token": "000000",
        },
    )
    assert response.status_code == 302
    assert User.query.filter_by(username="notcreated").first() is None
    assert db.session.query(AuditLog).filter_by(action="admin.staff_invited.reauth_failed").count() == 1


def test_totp_code_is_single_use_across_actions(client):
    admin = _create_user("w705-admin-replay", "Admin", totp=True)
    first = _create_user("w705-replay-1")
    second = _create_user("w705-replay-2")
    db.session.commit()

    _login(client, admin)
    code = _totp(admin)

    ok = client.post(f"/admin/users/{first.id}/suspend", data={"token": code})
    assert ok.status_code == 302
    assert db.session.get(User, first.id).is_active is False

    # Replaying the same code for a second sensitive action must be rejected.
    replay = client.post(f"/admin/users/{second.id}/suspend", data={"token": code})
    assert replay.status_code == 302
    assert db.session.get(User, second.id).is_active is True
    assert db.session.query(AuditLog).filter_by(action="admin.user_suspended.reauth_failed").count() == 1


def test_accept_invite_activates_account_and_allows_login(client):
    tech = _create_user("w705-accept", "Technician")
    tech.password_hash = None
    tech.is_verified = False
    tech.invite_token_hash = _hash_token("rawtoken123")
    tech.invite_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    db.session.commit()

    with patch("app.controllers.auth_controller.is_pwned_password", return_value=False):
        response = client.post(
            "/auth/accept-invite/rawtoken123",
            data={
                "password": "BrandNewPass123!",
                "confirm_password": "BrandNewPass123!",
            },
        )

    assert response.status_code == 302
    refreshed = db.session.get(User, tech.id)
    assert refreshed.invite_token_hash is None
    assert refreshed.is_verified is True
    assert refreshed.check_password("BrandNewPass123!")


def test_admin_can_create_edit_and_deactivate_product_with_totp(client):
    admin = _create_user("w705-admin-product", "Admin", totp=True)
    db.session.commit()

    _login(client, admin)
    create_response = client.post(
        "/admin/products/new",
        data={
            "name": "Audit Lock",
            "category": "Locks",
            "description": "Managed by admin",
            "price": "88.50",
            "stock_quantity": "4",
            "is_active": "y",
        },
    )
    assert create_response.status_code == 302
    product = Product.query.filter_by(slug="audit-lock").one()
    assert product.is_active is True

    edit_response = client.post(
        f"/admin/products/{product.id}/edit",
        data={
            "name": "Audit Lock Pro",
            "slug": "audit-lock",
            "category": "Locks",
            "description": "Updated",
            "price": "99.00",
            "stock_quantity": "3",
            "is_active": "y",
        },
    )
    assert edit_response.status_code == 302
    assert db.session.get(Product, product.id).name == "Audit Lock Pro"

    deactivate_response = client.post(
        f"/admin/products/{product.id}/deactivate",
        data={"token": _totp(admin)},
    )
    assert deactivate_response.status_code == 302
    assert db.session.get(Product, product.id).is_active is False
    assert db.session.query(AuditLog).filter_by(action="admin.product_created").count() == 1
    assert db.session.query(AuditLog).filter_by(action="admin.product_updated").count() == 1
    assert db.session.query(AuditLog).filter_by(action="admin.product_deactivated").count() == 1


def test_service_offerings_drive_booking_dropdown(client):
    admin = _create_user("w705-admin-service", "Admin", totp=True)
    service = ServiceOffering(
        name="Vault Opening",
        slug="vault-opening",
        description="Specialist vault service",
        base_price=Decimal("150.00"),
        is_active=True,
    )
    inactive = ServiceOffering(
        name="Hidden Service",
        slug="hidden-service",
        is_active=False,
    )
    customer = _create_user("w705-service-customer")
    db.session.add_all([service, inactive])
    db.session.commit()

    _login(client, customer)
    response = client.get("/service")

    assert response.status_code == 200
    assert b"Vault Opening" in response.data
    assert b"Hidden Service" not in response.data

    _login(client, admin)
    deactivate_response = client.post(
        f"/admin/services/{service.id}/deactivate",
        data={"token": _totp(admin)},
    )
    assert deactivate_response.status_code == 302
    assert db.session.get(ServiceOffering, service.id).is_active is False
    assert db.session.query(AuditLog).filter_by(action="admin.service_deactivated").count() == 1


def test_admin_cannot_use_customer_checkout_or_booking_actions(client):
    admin = _create_user("w705-admin-duty", "Admin", totp=True)
    product = Product(
        name="Duty Lock",
        slug="duty-lock",
        category="Locks",
        description="x",
        price=Decimal("10.00"),
        stock_quantity=5,
        is_active=True,
    )
    db.session.add(product)
    db.session.commit()

    _login(client, admin)
    add_response = client.post(
        f"/cart/items/{product.id}",
        json={"quantity": 1},
        headers={"Accept": "application/json"},
    )
    booking_response = client.post(
        "/service/bookings",
        json={
            "service_type": "Locksmith",
            "scheduled_at": "2026-07-01T10:00:00+00:00",
            "customer_address": "123 Main St",
        },
        headers={"Accept": "application/json"},
    )

    assert add_response.status_code == 403
    assert booking_response.status_code == 403

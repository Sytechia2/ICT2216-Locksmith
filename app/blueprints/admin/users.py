"""Customer and staff account management: listing, invites, role changes, and
suspend/reactivate (shared by both the customer and staff pages)."""
from datetime import datetime, timezone

from flask import abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from app.controllers.auth_controller import _issue_invite
from app.extensions import db, limiter
from app.forms import AdminRoleForm, AdminTotpForm, StaffInviteForm
from app.models.user import User
from app.security.decorators import role_required

from . import admin_bp
from ._helpers import (
    STAFF_ROLES,
    _SENSITIVE_LIMIT,
    _account_redirect,
    _audit_admin_action,
    _get_user_or_404,
    _verify_admin_totp,
)


# --- Customer management (self-registered, non-staff accounts) ----------------

@admin_bp.get("/customers")
@role_required("Admin")
def customers():
    customers = db.session.scalars(
        select(User)
        .where(User.is_staff.is_(False))
        .order_by(User.created_at.desc(), User.username.asc())
    ).all()
    return render_template(
        "admin/customers.html",
        title="Customer Management",
        customers=customers,
        totp_form=AdminTotpForm(),
    )


# --- Staff management (provisioned Technician/Admin accounts) -----------------

@admin_bp.get("/staff")
@role_required("Admin")
def staff():
    staff = db.session.scalars(
        select(User)
        .where(User.is_staff.is_(True))
        .order_by(User.role.asc(), User.username.asc())
    ).all()
    return render_template(
        "admin/staff.html",
        title="Staff Management",
        staff=staff,
        invite_form=StaffInviteForm(),
        role_form=AdminRoleForm(),
        totp_form=AdminTotpForm(),
    )


@admin_bp.post("/staff/new")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def create_staff():
    form = StaffInviteForm()
    if not form.validate_on_submit():
        for field_errors in form.errors.values():
            for message in field_errors:
                flash(message)
        return redirect(url_for("admin.staff"))

    role = form.role.data
    if role not in STAFF_ROLES:
        abort(400)
    if not _verify_admin_totp("admin.staff_invited", "User", None):
        return redirect(url_for("admin.staff"))

    username = form.username.data.strip()
    email = form.email.data.strip().lower()
    existing = db.session.scalar(
        select(User).where((User.email == email) | (User.username == username))
    )
    if existing is not None:
        flash("A user with that username or email already exists.")
        return redirect(url_for("admin.staff"))

    user = User(
        username=username,
        email=email,
        role=role,
        is_staff=True,
        is_verified=False,
        is_active=True,
        totp_enabled=False,
    )
    db.session.add(user)
    db.session.commit()
    _issue_invite(user)
    _audit_admin_action(
        "admin.staff_invited",
        "User",
        user.id,
        {"username": user.username, "email": user.email, "role": user.role},
    )
    flash(f"Invite sent to {user.email} for a {role} account.")
    return redirect(url_for("admin.staff"))


@admin_bp.post("/staff/<user_id>/role")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def change_staff_role(user_id):
    user = _get_user_or_404(user_id)
    if not user.is_staff:
        abort(404)
    new_role = request.form.get("role", "", type=str).strip()
    if new_role not in STAFF_ROLES:
        abort(400)
    if user.id == session.get("user_id") and new_role != "Admin":
        flash("You cannot remove your own admin role.")
        return redirect(url_for("admin.staff"))
    if not _verify_admin_totp("admin.staff_role_changed", "User", user.id):
        return redirect(url_for("admin.staff"))
    if user.role == new_role:
        flash("Role is unchanged.")
        return redirect(url_for("admin.staff"))

    old_role = user.role
    user.role = new_role
    user.session_version += 1
    db.session.commit()
    _audit_admin_action(
        "admin.staff_role_changed",
        "User",
        user.id,
        {"username": user.username, "old_role": old_role, "new_role": new_role},
    )
    flash(f"{user.username}'s role was changed to {new_role}.")
    return redirect(url_for("admin.staff"))


# --- Suspend / reactivate (shared by both customer and staff pages) -----------

@admin_bp.post("/users/<user_id>/suspend")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def suspend_user(user_id):
    user = _get_user_or_404(user_id)
    if user.id == session.get("user_id"):
        flash("You cannot suspend your own admin account.")
        return _account_redirect(user)
    if not _verify_admin_totp("admin.user_suspended", "User", user.id):
        return _account_redirect(user)
    if not user.is_active:
        flash("User is already suspended.")
        return _account_redirect(user)

    user.is_active = False
    user.suspended_at = datetime.now(timezone.utc)
    user.session_version += 1
    db.session.commit()
    _audit_admin_action(
        "admin.user_suspended",
        "User",
        user.id,
        {"username": user.username, "role": user.role},
    )
    flash(f"{user.username} has been suspended.")
    return _account_redirect(user)


@admin_bp.post("/users/<user_id>/reactivate")
@role_required("Admin")
def reactivate_user(user_id):
    user = _get_user_or_404(user_id)
    if user.is_active:
        flash("User is already active.")
        return _account_redirect(user)

    user.is_active = True
    user.suspended_at = None
    user.session_version += 1
    db.session.commit()
    _audit_admin_action(
        "admin.user_reactivated",
        "User",
        user.id,
        {"username": user.username, "role": user.role},
    )
    flash(f"{user.username} has been reactivated.")
    return _account_redirect(user)

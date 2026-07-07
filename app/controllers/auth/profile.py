"""Authenticated profile management: details, email, password, 2FA, availability,
and account deletion."""
import secrets
from datetime import datetime, timedelta, timezone

import pyotp
from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.extensions import db
from app.forms import (
    DeleteAccountForm,
    EmailChangeForm,
    PasswordChangeForm,
    ProfileDetailsForm,
    TotpDisableForm,
    TotpForm,
)
from app.models.user import User
from app.security.decorators import login_required
from app.services.availability import DAY_KEYS, get_availability, set_availability
from app.services.audit import audit_log
from app.services.notify import send_email, send_verification_email
from app.utils.hibp import is_pwned_password

from . import auth_bp, profile_bp
from ._helpers import (
    _current_user,
    _hash_token,
    _password_matches,
    _render_profile,
    _totp_qr,
    _valid_totp,
    logger,
)


@auth_bp.route('/profile')
@login_required
def profile():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    return _render_profile(user)


@profile_bp.route('/profile/availability', methods=['GET', 'POST'])
@auth_bp.route('/profile/availability', methods=['GET', 'POST'])
@login_required
def availability():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))
    if user.role != 'Technician':
        abort(403)

    requested_user_id = request.args.get('user_id')
    if requested_user_id and requested_user_id != user.id:
        abort(404)

    if request.method == 'POST':
        days = request.form.getlist('days')
        start_time = request.form.get('start_time') or '09:00'
        end_time = request.form.get('end_time') or '17:00'

        if start_time >= end_time:
            flash("Start time must be before end time.")
            return redirect(url_for('profile.availability'))

        set_availability(user, days, start_time, end_time)
        db.session.commit()
        audit_log(actor_id=user.id, action='profile.availability_updated', target_type='User', target_id=user.id, source_ip=request.remote_addr, user_agent=request.headers.get("User-Agent"))
        flash("Availability updated.")
        return redirect(url_for('profile.availability'))

    return render_template(
        'auth/availability.html',
        title='Availability',
        user=user,
        availability=get_availability(user),
        day_keys=DAY_KEYS,
    )


@auth_bp.route('/profile/details', methods=['POST'])
@login_required
def update_profile_details():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    form = ProfileDetailsForm()
    if form.validate_on_submit():
        if not _password_matches(user, form.current_password.data):
            form.current_password.errors.append("Current password is incorrect.")
            return _render_profile(user, details_form=form), 400

        user.first_name = form.first_name.data or None
        user.last_name = form.last_name.data or None
        user.full_name = " ".join(
            p for p in [user.first_name, user.last_name] if p
        ) or None
        user.phone = form.phone.data or None
        user.address = form.address.data or None
        user.date_of_birth = form.date_of_birth.data
        db.session.commit()
        audit_log(actor_id=user.id, action='profile.updated', target_type='User', target_id=user.id, source_ip=request.remote_addr, user_agent=request.headers.get("User-Agent"))
        flash("Profile details updated.")
        return redirect(url_for('auth.profile'))

    return _render_profile(user, details_form=form), 400


@auth_bp.route('/profile/email', methods=['POST'])
@login_required
def update_profile_email():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    form = EmailChangeForm()
    if form.validate_on_submit():
        if not _password_matches(user, form.current_password.data):
            form.current_password.errors.append("Current password is incorrect.")
            return _render_profile(user, email_form=form), 400

        new_email = form.email.data.strip().lower()
        old_email = user.email
        existing = User.query.filter(User.email == new_email, User.id != user.id).first()
        if existing:
            form.email.errors.append("Email change could not be completed.")
            return _render_profile(user, email_form=form), 400

        if new_email == old_email.lower():
            flash("Email address is unchanged.")
            return redirect(url_for('auth.profile'))

        token = secrets.token_urlsafe(32)
        user.email = new_email
        user.is_verified = False
        user.verification_token_hash = _hash_token(token)
        user.verification_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
        db.session.commit()

        try:
            send_verification_email(new_email, token)
            send_email(
                old_email,
                "Your Locksmith email address was changed",
                (
                    "Hello,\n\n"
                    "The email address on your Locksmith account was changed. "
                    "If this was not you, contact support immediately.\n"
                ),
            )
        except Exception:
            logger.exception("Profile email-change notification failed")

        audit_log(actor_id=user.id, action='profile.email_changed', target_type='User', target_id=user.id, source_ip=request.remote_addr, user_agent=request.headers.get("User-Agent"), details={'old_email': old_email, 'new_email': new_email})
        flash("Email updated. Please verify the new email address before your next login.")
        return redirect(url_for('auth.profile'))

    return _render_profile(user, email_form=form), 400


@auth_bp.route('/profile/password', methods=['POST'])
@login_required
def update_profile_password():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    form = PasswordChangeForm()
    if form.validate_on_submit():
        if not _password_matches(user, form.current_password.data):
            form.current_password.errors.append("Current password is incorrect.")
            return _render_profile(user, password_form=form), 400

        api_key = current_app.config.get("HIBP_API_KEY", "")
        if is_pwned_password(form.password.data, api_key):
            form.password.errors.append(
                "This password has appeared in a data breach. Please choose a different one."
            )
            return _render_profile(user, password_form=form), 400

        user.set_password(form.password.data)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; WTForms + HIBP check validates password before this call
        user.session_version += 1
        db.session.commit()
        session['session_version'] = user.session_version
        audit_log(actor_id=user.id, action='profile.password_changed', target_type='User', target_id=user.id, source_ip=request.remote_addr, user_agent=request.headers.get("User-Agent"))
        flash("Password changed. Other sessions have been invalidated.")
        return redirect(url_for('auth.profile'))

    return _render_profile(user, password_form=form), 400


@auth_bp.route('/profile/2fa/setup', methods=['GET', 'POST'])
@login_required
def profile_setup_totp():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    form = TotpForm()
    if request.method == 'GET':
        secret = pyotp.random_base32()
        session['profile_totp_setup_secret'] = secret
    else:
        secret = session.get('profile_totp_setup_secret')
        if not secret:
            flash("2FA setup expired. Please try again.")
            return redirect(url_for('auth.profile_setup_totp'))

    qr_b64 = _totp_qr(secret, user.email)

    if form.validate_on_submit():
        if not pyotp.TOTP(secret).verify(form.token.data, valid_window=1):
            form.token.errors.append("Invalid code. Please try again.")
            return _render_profile(user, totp_form=form, qr_b64=qr_b64, totp_secret=secret), 400

        user.totp_secret = secret
        user.totp_enabled = True
        db.session.commit()
        session.pop('profile_totp_setup_secret', None)
        audit_log(actor_id=user.id, action='profile.totp_enabled', target_type='User', target_id=user.id, source_ip=request.remote_addr, user_agent=request.headers.get("User-Agent"))
        flash("Two-factor authentication enabled.")
        return redirect(url_for('auth.profile'))

    return _render_profile(user, totp_form=form, qr_b64=qr_b64, totp_secret=secret)


@auth_bp.route('/profile/2fa/disable', methods=['POST'])
@login_required
def profile_disable_totp():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    form = TotpDisableForm()
    if form.validate_on_submit():
        if user.role in ('Admin', 'Technician'):
            flash("Two-factor authentication is mandatory for this account.")
            return redirect(url_for('auth.profile'))

        if not _password_matches(user, form.current_password.data):
            form.current_password.errors.append("Current password is incorrect.")
            return _render_profile(user, totp_disable_form=form), 400

        if not _valid_totp(user, form.token.data):
            form.token.errors.append("Invalid authentication code.")
            return _render_profile(user, totp_disable_form=form), 400

        user.totp_enabled = False
        user.totp_secret = None
        db.session.commit()
        audit_log(actor_id=user.id, action='profile.totp_disabled', target_type='User', target_id=user.id, source_ip=request.remote_addr, user_agent=request.headers.get("User-Agent"))
        flash("Two-factor authentication disabled.")
        return redirect(url_for('auth.profile'))

    return _render_profile(user, totp_disable_form=form), 400


@auth_bp.route('/profile/delete', methods=['POST'])
@login_required
def delete_profile_account():
    user = _current_user()
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    form = DeleteAccountForm()
    if form.validate_on_submit():
        if not _password_matches(user, form.current_password.data):
            form.current_password.errors.append("Current password is incorrect.")
            return _render_profile(user, delete_form=form), 400

        if not _valid_totp(user, form.token.data):
            form.token.errors.append("Invalid authentication code.")
            return _render_profile(user, delete_form=form), 400

        user_id = user.id
        old_email = user.email
        old_username = user.username
        audit_log(
            actor_id=user_id,
            action='account.deleted',
            target_type='User',
            target_id=user_id,
            source_ip=request.remote_addr,
            user_agent=request.headers.get("User-Agent"),
            details={'old_email': old_email, 'old_username': old_username}
        )
        user.username = f"deleted-{user_id}"
        user.email = f"deleted-{user_id}@deleted.local"
        user.password_hash = None
        user.first_name = None
        user.last_name = None
        user.full_name = None
        user.phone = None
        user.address = None
        user.date_of_birth = None
        user.is_verified = False
        user.is_active = False
        user.totp_enabled = False
        user.totp_secret = None
        user.verification_token_hash = None
        user.verification_token_expires_at = None
        user.reset_token_hash = None
        user.reset_token_expires_at = None
        user.reset_token_used_at = None
        user.session_version += 1
        db.session.commit()
        session.clear()
        flash("Your account has been deleted.")
        return redirect(url_for('auth.login'))

    return _render_profile(user, delete_form=form), 400
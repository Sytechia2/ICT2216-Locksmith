"""Registration, email verification, and verification resend."""
from datetime import datetime, timezone

from flask import current_app, flash, redirect, render_template, url_for

from app.extensions import db, limiter
from app.forms import RegistrationForm, ResendVerificationForm
from app.models.user import User, _ph
from app.utils.hibp import is_pwned_password

from . import auth_bp
from ._helpers import _DUMMY_HASH, _hash_token, _issue_verification


@auth_bp.route('/register', methods=['GET', 'POST'])
@limiter.limit("3 per hour", methods=["POST"])
def register():
    form = RegistrationForm()
    if form.validate_on_submit():

        # HIBP check — reject breached passwords
        api_key = current_app.config.get("HIBP_API_KEY", "")
        if is_pwned_password(form.password.data, api_key):
            form.password.errors.append(
                "This password has appeared in a data breach. Please choose a different one."
            )
            return render_template('auth/register.html', form=form)

        existing = User.query.filter_by(email=form.email.data).first()

        # Username availability — exclude the unverified account we may be
        # refreshing below, so re-registering the same email keeps working.
        username_q = User.query.filter_by(username=form.username.data)
        if existing is not None:
            username_q = username_q.filter(User.id != existing.id)
        if username_q.first():
            form.username.errors.append("This username is already taken.")
            return render_template('auth/register.html', form=form)

        if existing is None:
            user = User(
                username=form.username.data,
                email=form.email.data,
                first_name=form.first_name.data,
                last_name=form.last_name.data,
                phone=form.phone.data,
                address=form.address.data,
                date_of_birth=form.date_of_birth.data,
                is_verified=False,
            )
            user.set_password(form.password.data)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; WTForms validates password strength before this call
            db.session.add(user)
            _issue_verification(user)
        elif not existing.is_verified:
            # Unverified account — nobody has proven ownership yet, so let the
            # latest registration refresh the details and resend, instead of
            # stranding the user with no way to retry.
            existing.username = form.username.data
            existing.first_name = form.first_name.data
            existing.last_name = form.last_name.data
            existing.phone = form.phone.data
            existing.address = form.address.data
            existing.date_of_birth = form.date_of_birth.data
            existing.set_password(form.password.data)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; WTForms validates password strength before this call
            _issue_verification(existing)
        else:
            # Verified email already exists — do dummy hash to equalise timing
            # (SR-03) and stay silent to avoid email enumeration.
            try:
                _ph.verify(_DUMMY_HASH, form.password.data)
            except Exception:
                pass

        # Identical message for every path
        flash("If that email is new to us, a verification link is on its way. Check your inbox.")
        return redirect(url_for('auth.register'))

    return render_template('auth/register.html', form=form)


@auth_bp.route('/verify/<token>')
def verify_email(token):
    token_hash = _hash_token(token)
    user = User.query.filter_by(verification_token_hash=token_hash).first()

    if user is None:
        flash("Verification link is invalid or has expired.")
        return redirect(url_for('auth.register'))

    if user.verification_token_expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        flash("Verification link is invalid or has expired.")
        return redirect(url_for('auth.register'))

    user.is_verified = True
    user.verification_token_hash = None
    user.verification_token_expires_at = None
    db.session.commit()

    flash("Email verified! You can now log in.")
    return redirect(url_for('auth.login'))


@auth_bp.route('/resend-verification', methods=['GET', 'POST'])
@limiter.limit("5 per hour", methods=["POST"])
def resend_verification():
    form = ResendVerificationForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data).first()
        if user is not None and not user.is_verified:
            _issue_verification(user)
        # Identical message whether or not the email exists (anti-enumeration).
        flash("If that email is registered and not yet verified, a new verification link is on its way.")
        return redirect(url_for('auth.resend_verification'))

    return render_template('auth/resend_verification.html', form=form)
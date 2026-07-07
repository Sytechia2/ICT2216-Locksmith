"""Password reset (forgot / reset) and account-lockout unlock flows."""
import secrets
from datetime import datetime, timedelta, timezone

from flask import current_app, flash, redirect, render_template, url_for

from app.extensions import db, limiter
from app.forms import ForgotPasswordForm, ResetPasswordForm
from app.models.user import User
from app.services.notify import send_reset_email
from app.utils.hibp import is_pwned_password

from . import auth_bp
from ._helpers import _hash_token, logger


@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
@limiter.limit("5 per hour", methods=["POST"])
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        token      = secrets.token_urlsafe(32)
        token_hash = _hash_token(token)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=60)

        user = User.query.filter_by(email=form.email.data).first()
        if user is not None:
            user.reset_token_hash       = token_hash
            user.reset_token_expires_at = expires_at
            user.reset_token_used_at    = None
            db.session.commit()
            try:
                send_reset_email(form.email.data, token)
            except Exception:
                logger.exception("Reset email failed")

        flash("If that email is registered, a reset link is on its way.")
        return redirect(url_for('auth.forgot_password'))

    return render_template('auth/forgot_password.html', form=form)


@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    token_hash = _hash_token(token)
    user = User.query.filter_by(reset_token_hash=token_hash).first()

    if user is None or user.reset_token_used_at is not None:
        flash("This reset link is invalid or has already been used.")
        return redirect(url_for('auth.forgot_password'))

    if user.reset_token_expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        flash("This reset link has expired. Please request a new one.")
        return redirect(url_for('auth.forgot_password'))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        api_key = current_app.config.get("HIBP_API_KEY", "")
        if is_pwned_password(form.password.data, api_key):
            form.password.errors.append(
                "This password has appeared in a data breach. Please choose a different one."
            )
            return render_template('auth/reset_password.html', form=form)

        user.set_password(form.password.data)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; WTForms + HIBP check validates password before this call
        user.reset_token_used_at = datetime.now(timezone.utc)
        user.session_version     += 1
        db.session.commit()

        flash("Password reset successful. Please log in with your new password.")
        return redirect(url_for('auth.login'))

    return render_template('auth/reset_password.html', form=form)


@auth_bp.route('/unlock/<token>')
def unlock_account(token):
    token_hash = _hash_token(token)
    user = User.query.filter_by(unlock_token_hash=token_hash).first()

    if user is None:
        flash("Invalid or expired unlock link.")
        return redirect(url_for('auth.login'))

    if user.unlock_token_expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        flash("This unlock link has expired. Please log in to request a new one.")
        return redirect(url_for('auth.login'))

    user.locked_until            = None
    user.failed_login_count      = 0
    user.first_failed_login_at   = None
    user.unlock_token_hash       = None
    user.unlock_token_expires_at = None
    db.session.commit()

    flash("Your account has been unlocked. You can now log in.")
    return redirect(url_for('auth.login'))
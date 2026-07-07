"""Staff invite acceptance (set password on a pre-provisioned staff account)."""
from datetime import datetime, timezone

from flask import current_app, flash, redirect, render_template, url_for

from app.extensions import db
from app.forms import ResetPasswordForm
from app.models.user import User
from app.utils.hibp import is_pwned_password

from . import auth_bp
from ._helpers import _hash_token


@auth_bp.route('/accept-invite/<token>', methods=['GET', 'POST'])
def accept_invite(token):
    token_hash = _hash_token(token)
    user = User.query.filter_by(invite_token_hash=token_hash).first()

    if user is None:
        flash("This invite link is invalid or has already been used.")
        return redirect(url_for('auth.login'))

    if user.invite_token_expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        flash("This invite link has expired. Ask an administrator to re-invite you.")
        return redirect(url_for('auth.login'))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        api_key = current_app.config.get("HIBP_API_KEY", "")
        if is_pwned_password(form.password.data, api_key):
            form.password.errors.append(
                "This password has appeared in a data breach. Please choose a different one."
            )
            return render_template('auth/accept_invite.html', form=form, username=user.username)

        user.set_password(form.password.data)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; WTForms + HIBP check validates password before this call
        user.invite_token_hash = None
        user.invite_token_expires_at = None
        user.is_verified = True
        user.session_version += 1
        db.session.commit()

        flash("Account activated. Please log in to finish setting up two-factor authentication.")
        return redirect(url_for('auth.login'))

    return render_template('auth/accept_invite.html', form=form, username=user.username)
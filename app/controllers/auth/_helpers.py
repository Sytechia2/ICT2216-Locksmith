"""Shared helpers, constants, and dependencies for the auth package.

Route modules (``registration``, ``login``, ``password``, ``invite``,
``profile``) import the helpers and constants they need from here, so the
per-feature controllers stay focused on their routes.
"""
import base64
import hashlib
import io
import logging
import secrets
from datetime import datetime, timedelta, timezone

import pyotp
import qrcode
from flask import render_template, session

from app.extensions import db
from app.forms import (
    DeleteAccountForm,
    EmailChangeForm,
    PasswordChangeForm,
    ProfileDetailsForm,
    TotpDisableForm,
    TotpForm,
)
from app.models.user import User, _ph
from app.services.notify import send_staff_invite_email, send_verification_email

logger = logging.getLogger(__name__)

_DUMMY_HASH = _ph.hash("locksmith-dummy-sentinel-do-not-use")
_MAX_ATTEMPTS = 5
_WINDOW_SECONDS = 15 * 60
_BASE_LOCKOUT_MIN = 15


def _lockout_duration(lockout_count: int) -> int:
    return min(_BASE_LOCKOUT_MIN * (2 ** (lockout_count - 1)), 24 * 60)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _issue_verification(user: User) -> None:
    """Mint a fresh verification token, persist it, and send the email.

    The commit and the send live together here so the stored hash and the
    emailed token can never drift apart. A send failure is logged but does not
    roll back the record — the user can recover via the resend flow.
    """
    token = secrets.token_urlsafe(32)
    user.verification_token_hash = _hash_token(token)
    user.verification_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    user.is_verified = False
    db.session.commit()
    try:
        send_verification_email(user.email, token)
    except Exception:
        logger.exception("Verification email failed for %s", user.email)


def _issue_invite(user: User) -> None:
    """Mint a staff onboarding invite token, persist it, and email the link.

    Mirrors the reset-password token lifecycle (hashed at rest, 24h expiry,
    single-use). The invited account has no password until the recipient sets
    one via the accept-invite link.
    """
    token = secrets.token_urlsafe(32)
    user.invite_token_hash = _hash_token(token)
    user.invite_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    db.session.commit()
    try:
        send_staff_invite_email(user.email, token, user.role)
    except Exception:
        logger.exception("Staff invite email failed for %s", user.email)


def _current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _password_matches(user: User, password: str) -> bool:
    return bool(user and password and user.check_password(password))


def _valid_totp(user: User, token: str | None) -> bool:
    if not user.totp_enabled:
        return True
    if not token or not user.totp_secret:
        return False
    return pyotp.TOTP(user.totp_secret).verify(token, valid_window=1)


def _totp_qr(secret: str, email: str) -> str:
    totp_uri = pyotp.totp.TOTP(secret).provisioning_uri(
        name=email,
        issuer_name="Locksmith"
    )
    qr = qrcode.QRCode(version=1, box_size=5, border=2)
    qr.add_data(totp_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return base64.b64encode(buf.getvalue()).decode('ascii')


def _profile_forms(user: User):
    details_form = ProfileDetailsForm(obj=user)
    email_form = EmailChangeForm()
    password_form = PasswordChangeForm()
    totp_form = TotpForm()
    totp_disable_form = TotpDisableForm()
    delete_form = DeleteAccountForm()
    return details_form, email_form, password_form, totp_form, totp_disable_form, delete_form


def _render_profile(user: User, **context):
    forms = _profile_forms(user)
    return render_template(
        'auth/profile.html',
        user=user,
        details_form=context.get('details_form', forms[0]),
        email_form=context.get('email_form', forms[1]),
        password_form=context.get('password_form', forms[2]),
        totp_form=context.get('totp_form', forms[3]),
        totp_disable_form=context.get('totp_disable_form', forms[4]),
        delete_form=context.get('delete_form', forms[5]),
        qr_b64=context.get('qr_b64'),
        totp_secret=context.get('totp_secret'),
    )
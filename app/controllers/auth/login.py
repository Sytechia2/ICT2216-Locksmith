"""Login, two-factor (TOTP) setup + challenge, and logout flows."""
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import pyotp
from flask import flash, redirect, render_template, request, session, url_for

from app.extensions import db, limiter
from app.forms import LoginForm, TotpForm
from app.models.user import User, _ph
from app.services.audit import audit_log
from app.services.notify import send_lockout_email
from app.utils.audit import log_audit
from app.utils.urls import external_url

from . import auth_bp
from ._helpers import (
    _DUMMY_HASH,
    _MAX_ATTEMPTS,
    _WINDOW_SECONDS,
    _hash_token,
    _lockout_duration,
    _totp_qr,
    logger,
)


@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("20 per 15 minutes", methods=["POST"])  # allows up to 20 login attempts from the same IP in 15 minutes (including failed attempts)
def login():
    form = LoginForm()
    if form.validate_on_submit():
        now  = datetime.now(timezone.utc)
        user = User.query.filter_by(email=form.email.data).first()

        if user is None:
            try:
                _ph.verify(_DUMMY_HASH, form.password.data)
            except Exception:
                pass
            flash("Invalid email or password.")
            return render_template('auth/login.html', form=form)

        # Check account lockout
        if user.locked_until:
            locked_until = user.locked_until.replace(tzinfo=timezone.utc)
            if locked_until > now:
                flash("Invalid email or password.")
                return render_template('auth/login.html', form=form)
            user.locked_until = None
            db.session.commit()

        if not user.check_password(form.password.data):
            # Reset window if outside 15-minute window
            if user.first_failed_login_at:
                first = user.first_failed_login_at.replace(tzinfo=timezone.utc)
                if (now - first).total_seconds() > _WINDOW_SECONDS:
                    user.failed_login_count    = 0
                    user.first_failed_login_at = None

            if user.failed_login_count == 0:
                user.first_failed_login_at = now
            user.failed_login_count += 1

            if user.failed_login_count >= _MAX_ATTEMPTS:
                user.lockout_count        += 1
                duration                   = _lockout_duration(user.lockout_count)
                user.locked_until          = now + timedelta(minutes=duration)
                user.failed_login_count    = 0
                user.first_failed_login_at = None
                unlock_token                 = secrets.token_urlsafe(32)
                user.unlock_token_hash       = _hash_token(unlock_token)
                user.unlock_token_expires_at = now + timedelta(hours=24)
                db.session.commit()
                log_audit(
                    "ACCOUNT_LOCKED",
                    user.email,
                    request.remote_addr,
                    {
                        'lockout_count':    user.lockout_count,
                        'duration_minutes': duration,
                        'locked_until':     user.locked_until.isoformat(),
                    }
                )
                audit_log(
                    actor_id=user.id,
                    action="auth.account_locked",
                    target_type="User",
                    target_id=user.id,
                    source_ip=request.remote_addr,
                    user_agent=request.headers.get("User-Agent"),
                    details={
                        'lockout_count':    user.lockout_count,
                        'duration_minutes': duration,
                        'locked_until':     user.locked_until.isoformat(),
                    }
                )
                unlock_url = external_url('auth.unlock_account', token=unlock_token)
                try:
                    send_lockout_email(user.email, duration, unlock_url)
                except Exception:
                    logger.exception("Lockout email failed")

                flash("Invalid email or password.")
                return render_template('auth/login.html', form=form)

            db.session.commit()
            flash("Invalid email or password.")
            return render_template('auth/login.html', form=form)

        # Password correct — reset lockout counters
        user.failed_login_count    = 0
        user.first_failed_login_at = None
        db.session.commit()

        if not user.is_verified:
            flash("Please verify your email before logging in.")
            return render_template('auth/login.html', form=form)

        if not user.is_active:
            flash("This account is suspended. Contact support for assistance.")
            return render_template('auth/login.html', form=form)

        session.clear()

        requires_totp = user.role in ('Admin', 'Technician')
        has_totp      = user.totp_enabled and user.totp_secret

        if requires_totp and not has_totp:
            session['pending_2fa_user_id'] = user.id
            return redirect(url_for('auth.setup_totp'))

        if requires_totp or has_totp:
            session['pending_2fa_user_id'] = user.id
            return redirect(url_for('auth.totp_challenge'))

        session['user_id']         = user.id
        session['session_version'] = user.session_version
        session['role']            = user.role
        session['created_at']      = datetime.now(timezone.utc).isoformat()
        session['last_active']     = datetime.now(timezone.utc).isoformat()
        next_url = request.args.get('next') or request.form.get('next', '')
        parsed = urlparse(next_url)
        if next_url and not parsed.netloc and not parsed.scheme:
            return redirect(next_url)
        return redirect(url_for('main.index'))

    return render_template('auth/login.html', form=form)


@auth_bp.route('/setup-totp', methods=['GET', 'POST'])
def setup_totp():
    user_id = session.get('pending_2fa_user_id')
    if not user_id:
        return redirect(url_for('auth.login'))

    user = db.session.get(User, user_id)
    if not user:
        session.clear()
        return redirect(url_for('auth.login'))

    form = TotpForm()

    if request.method == 'GET':
        # Generate a fresh secret each time the setup page is loaded
        secret = pyotp.random_base32()
        session['totp_setup_secret'] = secret
    else:
        secret = session.get('totp_setup_secret')
        if not secret:
            flash("Session expired. Please log in again.")
            return redirect(url_for('auth.login'))

    qr_b64 = _totp_qr(secret, user.email)

    if form.validate_on_submit():
        totp = pyotp.TOTP(secret)
        if not totp.verify(form.token.data, valid_window=1):
            flash("Invalid code. Make sure your authenticator shows the current code.")
            return render_template('auth/setup_totp.html', form=form, qr_b64=qr_b64, secret=secret)

        # Code verified — persist TOTP to the user record
        user.totp_secret = secret
        user.totp_enabled = True
        db.session.commit()

        session.pop('totp_setup_secret', None)
        session.pop('pending_2fa_user_id', None)
        session['user_id'] = user.id
        session['session_version'] = user.session_version
        session['role'] = user.role
        session['created_at'] = datetime.now(timezone.utc).isoformat()
        session['last_active'] = datetime.now(timezone.utc).isoformat()
        return redirect(url_for('main.index'))

    return render_template('auth/setup_totp.html', form=form, qr_b64=qr_b64, secret=secret)


@auth_bp.route('/totp-challenge', methods=['GET', 'POST'])
@limiter.limit("10 per 15 minutes", methods=["POST"])  # allows up to 10 TOTP code attempts from the same IP in 15 minutes
def totp_challenge():
    user_id = session.get('pending_2fa_user_id')
    if not user_id:
        return redirect(url_for('auth.login'))

    user = db.session.get(User, user_id)
    if not user or not user.totp_secret:
        session.clear()
        return redirect(url_for('auth.login'))

    form = TotpForm()

    if form.validate_on_submit():
        totp = pyotp.TOTP(user.totp_secret)
        if not totp.verify(form.token.data, valid_window=1):
            flash("Invalid code. Please try again.")
            return render_template('auth/totp.html', form=form)

        session.pop('pending_2fa_user_id', None)
        session['user_id'] = user.id
        session['session_version'] = user.session_version
        session['role'] = user.role
        session['created_at'] = datetime.now(timezone.utc).isoformat()
        session['last_active'] = datetime.now(timezone.utc).isoformat()
        return redirect(url_for('main.index'))

    return render_template('auth/totp.html', form=form)


@auth_bp.route('/logout-everywhere', methods=['POST'])
def logout_everywhere():
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('auth.login'))
    user = db.session.get(User, user_id)
    if user:
        user.session_version += 1
        db.session.commit()
    session.clear()
    flash("You have been logged out of all devices.")
    return redirect(url_for('auth.login'))


@auth_bp.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('auth.login'))
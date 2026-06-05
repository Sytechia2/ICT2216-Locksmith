import hashlib
import logging
import secrets
import io
import base64
import pyotp
import qrcode
from datetime import datetime, timedelta, timezone
from app.utils.audit import log_audit


from flask import Blueprint, current_app, flash, request, redirect, url_for, session, render_template


from app.extensions import db, limiter
from app.forms import RegistrationForm, LoginForm, TotpForm, ForgotPasswordForm, ResetPasswordForm
from app.models.user import User, _ph
from app.services.notify import send_verification_email, send_reset_email, send_lockout_email
from app.utils.hibp import is_pwned_password

logger = logging.getLogger(__name__)
auth_bp = Blueprint('auth', __name__)
_DUMMY_HASH = _ph.hash("locksmith-dummy-sentinel-do-not-use")
_MAX_ATTEMPTS       = 5
_WINDOW_SECONDS     = 15 * 60
_BASE_LOCKOUT_MIN   = 15

def _lockout_duration(lockout_count: int) -> int:
    return min(_BASE_LOCKOUT_MIN * (2 ** (lockout_count - 1)), 24 * 60)

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()

@auth_bp.route('/register', methods=['GET', 'POST'])
@limiter.limit("3 per hour", methods=["POST"])
def register():
    form = RegistrationForm()
    if form.validate_on_submit():

        # HIBP check — reject breached passwords
        hibp_path = current_app.config.get("HIBP_LIST_PATH", "")
        if is_pwned_password(form.password.data, hibp_path):
            form.password.errors.append(
                "This password has appeared in a data breach. Please choose a different one."
            )
            return render_template('auth/register.html', form=form)

        # Check username availability
        if User.query.filter_by(username=form.username.data).first():
            form.username.errors.append("This username is already taken.")
            return render_template('auth/register.html', form=form)

        # Generate token before checking email — same work done regardless
        token = secrets.token_urlsafe(32)
        token_hash = _hash_token(token)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=24)

        existing = User.query.filter_by(email=form.email.data).first()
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
                verification_token_hash=token_hash,
                verification_token_expires_at=expires_at,
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            try:
                send_verification_email(form.email.data, token)
            except Exception:
                logger.exception("Verification email failed")
        else:
            # Email already exists — do dummy hash to equalise timing (SR-03)
            try:
                _ph.verify(_DUMMY_HASH, form.password.data)
            except Exception:
                pass

        # Identical message for both paths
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



@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("20 per 15 minutes", methods=["POST"]) #allows up to 20 login attempts from the same IP in 15 minutes (including failed attempts)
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
                log_audit('ACCOUNT_LOCKED', user.email, request.remote_addr, {
                    'lockout_count':    user.lockout_count,
                    'duration_minutes': duration,
                    'locked_until':     user.locked_until.isoformat(),
                })
                unlock_url = url_for('auth.unlock_account', token=unlock_token, _external=True)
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
        session['created_at']      = datetime.now(timezone.utc).isoformat()
        session['last_active']     = datetime.now(timezone.utc).isoformat()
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

    # Build the QR code URI and render it as a base64 PNG
    totp_uri = pyotp.totp.TOTP(secret).provisioning_uri(
        name=user.email,
        issuer_name="Locksmith"
    )
    qr = qrcode.QRCode(version=1, box_size=5, border=2)
    qr.add_data(totp_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    qr_b64 = base64.b64encode(buf.getvalue()).decode('ascii')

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
        session['created_at'] = datetime.now(timezone.utc).isoformat()
        session['last_active'] = datetime.now(timezone.utc).isoformat()
        return redirect(url_for('main.index'))

    return render_template('auth/setup_totp.html', form=form, qr_b64=qr_b64, secret=secret)


@auth_bp.route('/totp-challenge', methods=['GET', 'POST'])
@limiter.limit("10 per 15 minutes", methods=["POST"]) #allows up to 10 TOTP code attempts from the same IP in 15 minutes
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
        session['created_at'] = datetime.now(timezone.utc).isoformat()
        session['last_active'] = datetime.now(timezone.utc).isoformat()
        return redirect(url_for('main.index'))

    return render_template('auth/totp.html', form=form)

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
        hibp_path = current_app.config.get("HIBP_LIST_PATH", "")
        if is_pwned_password(form.password.data, hibp_path):
            form.password.errors.append(
                "This password has appeared in a data breach. Please choose a different one."
            )
            return render_template('auth/reset_password.html', form=form)

        user.set_password(form.password.data)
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

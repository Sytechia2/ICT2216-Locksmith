import hashlib
import logging
import secrets
import io
import base64
import pyotp
import qrcode
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from app.services.audit import audit_log
from app.utils.audit import log_audit

from flask import Blueprint, abort, current_app, flash, request, redirect, url_for, session, render_template


from app.extensions import db, limiter
from app.forms import (
    DeleteAccountForm,
    EmailChangeForm,
    ForgotPasswordForm,
    LoginForm,
    PasswordChangeForm,
    ProfileDetailsForm,
    RegistrationForm,
    ResendVerificationForm,
    ResetPasswordForm,
    TotpDisableForm,
    TotpForm,
)
from app.models.user import User, _ph
from app.security.decorators import login_required
from app.services.notify import send_email, send_verification_email, send_reset_email, send_lockout_email, send_staff_invite_email
from app.services.availability import DAY_KEYS, get_availability, set_availability
from app.utils.hibp import is_pwned_password
from app.utils.urls import external_url

logger = logging.getLogger(__name__)
auth_bp = Blueprint('auth', __name__)
profile_bp = Blueprint('profile', __name__)
_DUMMY_HASH = _ph.hash("locksmith-dummy-sentinel-do-not-use")
_MAX_ATTEMPTS       = 5
_WINDOW_SECONDS     = 15 * 60
_BASE_LOCKOUT_MIN   = 15


@auth_bp.get("")
@auth_bp.get("/")
def index():
    return {"blueprint": "auth"}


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
        session['role'] = user.role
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

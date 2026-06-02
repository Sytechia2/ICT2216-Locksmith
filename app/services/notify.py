import logging
from flask import url_for
from flask_mail import Message
from app.extensions import mail

logger = logging.getLogger(__name__)

def send_verification_email(to_email: str, token: str) -> None:
    verify_url = url_for('auth.verify_email', token=token, _external=True)
    subject = "Verify your Locksmith account"
    body = (
        f"Hello,\n\n"
        f"Click the link below to verify your email address:\n\n"
        f"{verify_url}\n\n"
        f"This link expires in 24 hours.\n"
        f"If you did not register, ignore this email."
    )
    msg = Message(subject=subject, recipients=[to_email], body=body)
    try:
        mail.send(msg)
    except Exception:
        logger.exception("Failed to send verification email to %s", to_email)
        raise

def send_reset_email(to_email: str, token: str) -> None:
    reset_url = url_for('auth.reset_password', token=token, _external=True)
    subject = "Reset your Locksmith password"
    body = (
        f"Hello,\n\n"
        f"Click the link below to reset your password:\n\n"
        f"{reset_url}\n\n"
        f"This link expires in 60 minutes and can only be used once.\n"
        f"If you did not request a reset, ignore this email."
    )
    msg = Message(subject=subject, recipients=[to_email], body=body)
    try:
        mail.send(msg)
    except Exception:
        logger.exception("Failed to send reset email to %s", to_email)
        raise

def send_lockout_email(to_email: str, duration_minutes: int, unlock_url: str) -> None:
    subject = "Your Locksmith account has been locked"
    body = (
        f"Hello,\n\n"
        f"Your account was locked for {duration_minutes} minute(s) due to "
        f"5 consecutive failed login attempts.\n\n"
        f"To unlock your account immediately, click the link below:\n"
        f"{unlock_url}\n\n"
        f"This unlock link expires in 24 hours.\n"
        f"If this was not you, your account may be under attack. "
        f"Please contact support immediately.\n\n"
        f"This is an automated security notification."
    )
    msg = Message(subject=subject, recipients=[to_email], body=body)
    try:
        mail.send(msg)
    except Exception:
        logger.exception("Failed to send lockout email to %s", to_email)
        raise

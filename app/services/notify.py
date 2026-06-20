import logging
from threading import Thread

from flask_mail import Message

from app.extensions import mail
from app.utils.urls import external_url

logger = logging.getLogger(__name__)


def send_verification_email(to_email: str, token: str) -> None:
    verify_url = external_url("auth.verify_email", token=token)
    subject = "Verify your Locksmith account"
    body = (
        "Hello,\n\n"
        "Click the link below to verify your email address:\n\n"
        f"{verify_url}\n\n"
        "This link expires in 24 hours.\n"
        "If you did not register, ignore this email."
    )
    _send_email_sync(to_email, subject, body)


def send_reset_email(to_email: str, token: str) -> None:
    reset_url = external_url("auth.reset_password", token=token)
    subject = "Reset your Locksmith password"
    body = (
        "Hello,\n\n"
        "Click the link below to reset your password:\n\n"
        f"{reset_url}\n\n"
        "This link expires in 60 minutes and can only be used once.\n"
        "If you did not request a reset, ignore this email."
    )
    _send_email_sync(to_email, subject, body)


def send_staff_invite_email(to_email: str, token: str, role: str) -> None:
    accept_url = external_url("auth.accept_invite", token=token)
    subject = "You've been invited to the Locksmith staff portal"
    body = (
        "Hello,\n\n"
        f"An administrator has created a {role} account for you.\n"
        "Click the link below to set your password and activate your account:\n\n"
        f"{accept_url}\n\n"
        "This link expires in 24 hours and can only be used once.\n"
        "After setting your password you'll be asked to set up an authenticator "
        "app for two-factor authentication.\n\n"
        "If you weren't expecting this, you can ignore this email."
    )
    _send_email_sync(to_email, subject, body)


def send_lockout_email(to_email: str, duration_minutes: int, unlock_url: str) -> None:
    subject = "Your Locksmith account has been locked"
    body = (
        "Hello,\n\n"
        f"Your account was locked for {duration_minutes} minute(s) due to "
        "5 consecutive failed login attempts.\n\n"
        "To unlock your account immediately, click the link below:\n"
        f"{unlock_url}\n\n"
        "This unlock link expires in 24 hours.\n"
        "If this was not you, your account may be under attack. "
        "Please contact support immediately.\n\n"
        "This is an automated security notification."
    )
    _send_email_sync(to_email, subject, body)


def send_email(to, subject, body, sender=None):
    return _dispatch(_send_email_sync, to, subject, body, sender=sender)


def send_telegram(chat_id, message):
    return _dispatch(_send_telegram_sync, chat_id, message)


def _dispatch(target, *args, **kwargs):
    thread = Thread(target=_run_safely, args=(target, args, kwargs), daemon=True)
    thread.start()
    return thread


def _run_safely(target, args, kwargs):
    try:
        target(*args, **kwargs)
    except Exception:
        logger.exception("Notification dispatch failed")


def _send_email_sync(to, subject, body, sender=None):
    msg = Message(subject=subject, recipients=[to], body=body, sender=sender)
    try:
        mail.send(msg)
    except Exception:
        logger.exception("Failed to send email notification to %s", to)
        raise


def _send_telegram_sync(chat_id, message):
    logger.info("Telegram notification queued", extra={"chat_id": chat_id})

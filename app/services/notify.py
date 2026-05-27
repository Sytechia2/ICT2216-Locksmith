import logging
from threading import Thread

logger = logging.getLogger(__name__)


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
    logger.info("Email notification queued", extra={"to": to, "subject": subject, "sender": sender})


def _send_telegram_sync(chat_id, message):
    logger.info("Telegram notification queued", extra={"chat_id": chat_id})

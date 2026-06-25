import re
import requests
import logging
from flask import current_app

logger = logging.getLogger(__name__)

def escape_markdown(text: str) -> str:
    """Escapes special characters to prevent Telegram MarkdownV2 parsing errors."""
    return re.sub(r'([_*\[\]()~`>#+\-=|{}.!])', r'\\\1', str(text))

def send_telegram_alert(message: str) -> bool:
    """Dispatches an urgent priority notification to the administrative channel."""
    token = current_app.config.get("TELEGRAM_BOT_TOKEN")
    chat_id = current_app.config.get("TELEGRAM_CHAT_ID")
    
    if not token or not chat_id:
        logger.warning("Telegram notification skipped: Bot tokens missing from configuration.")
        return False
        
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "MarkdownV2"
    }
    
    try:
        response = requests.post(url, json=payload, timeout=5)
        response.raise_for_status()
        return True
    except requests.exceptions.RequestException:
        logger.exception("Failed to execute third-party Telegram API dispatch query.")
        return False
from urllib.parse import urljoin

from flask import current_app, url_for


def external_url(endpoint: str, **values) -> str:
    base_url = current_app.config.get("PUBLIC_BASE_URL", "https://localhost").rstrip("/") + "/"
    relative_url = url_for(endpoint, **values).lstrip("/")
    return urljoin(base_url, relative_url)

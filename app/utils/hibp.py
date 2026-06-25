import hashlib
import logging

import requests

logger = logging.getLogger(__name__)

_RANGE_URL = "https://api.pwnedpasswords.com/range/{prefix}"
_TIMEOUT = 5  # seconds


def is_pwned_password(password: str, api_key: str = "") -> bool:
    # HIBP Pwned Passwords uses SHA-1 by design (k-anonymity range API).
    sha1 = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1
    prefix, suffix = sha1[:5], sha1[5:]

    headers = {"Add-Padding": "true"}
    if api_key:
        headers["hibp-api-key"] = api_key

    try:
        resp = requests.get(
            _RANGE_URL.format(prefix=prefix),
            headers=headers,
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("HIBP API request failed (%s) — blocking password as a precaution", type(exc).__name__)
        return True


    for line in resp.text.splitlines():
        parts = line.split(":")
        if len(parts) < 2:
            continue
        returned_suffix, count = parts[0], parts[1]
        # Padding entries have count 0 — ignore them.
        if returned_suffix == suffix and int(count) > 0:
            return True

    return False

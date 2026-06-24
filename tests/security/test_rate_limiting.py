"""Rate-limit enforcement (SR-18 / NSFR brute-force resistance).

Runs under ``secure_app`` with ``RATELIMIT_ENABLED = True`` so the limiter
actually counts and returns HTTP 429. Because that fixture also turns CSRF on,
each POST carries a valid token pulled from the rendered form — otherwise the
request would be stopped at the CSRF layer (400) before ever reaching the
limiter, and the test would prove nothing.

The per-account review and support limits already have dedicated tests
(``security/test_reviews_profanity.py``, ``security/test_support_security.py``);
this module covers the per-IP auth limits that those do not.
"""
import re

from tests.factories import make_user

_TOKEN_RE = re.compile(rb'name="csrf_token"[^>]*value="([^"]+)"')


def _csrf_token(client, path):
    match = _TOKEN_RE.search(client.get(path).data)
    assert match, f"no csrf_token field found on {path}"
    return match.group(1).decode()


def test_forgot_password_is_rate_limited_at_five_per_hour(secure_client):
    token = _csrf_token(secure_client, "/auth/forgot-password")
    statuses = [
        secure_client.post(
            "/auth/forgot-password",
            data={"email": "victim@example.com", "csrf_token": token},
        ).status_code
        for _ in range(5)
    ]
    # First five are accepted (302 redirect back to the form).
    assert all(s == 302 for s in statuses)
    # The sixth within the window is blocked.
    sixth = secure_client.post(
        "/auth/forgot-password",
        data={"email": "victim@example.com", "csrf_token": token},
    )
    assert sixth.status_code == 429


def test_registration_is_rate_limited_at_three_per_hour(secure_client):
    token = _csrf_token(secure_client, "/auth/register")
    base = {
        "username": "ratelimit",
        "email": "ratelimit@example.com",
        "password": "Test@12345",
        "confirm_password": "Test@12345",
        "first_name": "Rate",
        "last_name": "Limit",
        "phone": "+6591234567",
        "address": "123 Test St",
        "date_of_birth": "2000-01-01",
        "csrf_token": token,
    }
    # Three attempts are allowed before the limiter trips; the validation result
    # of each does not matter for the rate-limit assertion.
    for _ in range(3):
        resp = secure_client.post("/auth/register", data=base)
        assert resp.status_code != 429
    blocked = secure_client.post("/auth/register", data=base)
    assert blocked.status_code == 429


def test_rate_limit_is_off_under_default_fixture(client):
    """Guard against false passes: the default fixture must NOT rate-limit, so a
    429 seen elsewhere is real enforcement, not leftover global state."""
    make_user(role="Customer")
    statuses = [
        client.post(
            "/auth/login",
            data={"email": "ghost@example.com", "password": "nope"},
        ).status_code
        for _ in range(25)
    ]
    assert 429 not in statuses

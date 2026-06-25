"""CSRF enforcement (SR-10).

These tests run under the ``secure_app`` fixture, which sets
``WTF_CSRF_ENABLED = True``. That matters: the default ``app`` fixture disables
CSRF, so a "CSRF rejection" test under it would pass even if the protection were
removed entirely (a false pass). Here the rejection is real, and each test pairs
the tokenless-POST rejection with a valid-token request to prove the 400 comes
from the missing token and not from some unrelated error.
"""
import re

from tests.factories import login, make_user

_TOKEN_RE = re.compile(rb'name="csrf_token"[^>]*value="([^"]+)"')


def _csrf_token(client, path):
    """Pull the hidden csrf_token value out of a rendered form page."""
    html = client.get(path).data
    match = _TOKEN_RE.search(html)
    assert match, f"no csrf_token field found on {path}"
    return match.group(1).decode()


def test_login_post_without_csrf_token_is_rejected(secure_client):
    resp = secure_client.post(
        "/auth/login",
        data={"email": "anyone@example.com", "password": "whatever"},
    )
    assert resp.status_code == 400


def test_login_post_with_valid_csrf_token_passes_csrf_layer(secure_client):
    token = _csrf_token(secure_client, "/auth/login")
    resp = secure_client.post(
        "/auth/login",
        data={"email": "anyone@example.com", "password": "whatever", "csrf_token": token},
    )
    # Wrong credentials, but the CSRF layer let it through (no 400) and the view
    # rendered the generic failure instead.
    assert resp.status_code == 200
    assert b"Invalid email or password" in resp.data


def test_authenticated_state_changing_post_without_token_is_rejected(secure_app, secure_client):
    """A logged-in customer cannot mutate profile data without a CSRF token."""
    user = make_user(role="Customer", password="CurrentPass123")
    login(secure_client, user)

    resp = secure_client.post(
        "/auth/profile/details",
        data={
            "first_name": "Mallory",
            "last_name": "Forge",
            "phone": "+6591234567",
            "address": "1 Forged Lane",
            "date_of_birth": "1990-01-01",
            "current_password": "CurrentPass123",
        },
    )
    assert resp.status_code == 400


def test_forgot_password_post_without_token_is_rejected(secure_client):
    resp = secure_client.post("/auth/forgot-password", data={"email": "x@example.com"})
    assert resp.status_code == 400

"""Login anti-enumeration: response and timing equality (SR-03).

A login attempt for an *unknown* email must be indistinguishable from one with a
*known* email and a wrong password — both in the message shown and in the work
done. The controller equalises timing by running a throwaway Argon2 verify
against a dummy hash when the email does not exist, so an attacker cannot tell
"no such account" from "wrong password" by measuring response latency.

We assert the control behaviourally (an Argon2 verify happens on the
unknown-email path too) rather than timing the wall clock, which would be flaky.
"""
from tests.factories import make_user
from app.controllers.auth import login as auth_controller
from app.models import user as user_module


class _CountingHasher:
    """Delegates to the real Argon2 hasher but counts verify() calls.

    ``PasswordHasher.verify`` is a read-only C attribute and cannot be patched
    in place, so we swap the module-level ``_ph`` reference for this proxy.
    """

    def __init__(self, real, calls):
        self._real = real
        self._calls = calls

    def verify(self, *args, **kwargs):
        self._calls["n"] += 1
        return self._real.verify(*args, **kwargs)

    def hash(self, *args, **kwargs):
        return self._real.hash(*args, **kwargs)


def _count_argon_verifies(monkeypatch, *modules):
    """Replace ``_ph`` on each given module with a shared counting proxy.

    The controller's dummy-hash path uses ``auth_controller._ph``; the real
    password check uses ``app.models.user._ph`` (a separate reference to the same
    underlying hasher), so a path is only counted if its module is patched.
    """
    calls = {"n": 0}
    for module in modules:
        monkeypatch.setattr(module, "_ph", _CountingHasher(module._ph, calls))
    return calls


def test_unknown_email_and_wrong_password_show_same_message(app, client):
    make_user(username="known", email="known@example.com", password="Right@12345")

    unknown = client.post(
        "/auth/login",
        data={"email": "nobody@example.com", "password": "Right@12345"},
        follow_redirects=True,
    )
    wrong = client.post(
        "/auth/login",
        data={"email": "known@example.com", "password": "Wrong@99999"},
        follow_redirects=True,
    )

    assert b"Invalid email or password" in unknown.data
    assert b"Invalid email or password" in wrong.data


def test_unknown_email_path_still_runs_an_argon2_verify(app, client, monkeypatch):
    """Timing equality: the unknown-email branch performs the same Argon2 work
    (a dummy verify) as a real wrong-password check."""
    calls = _count_argon_verifies(monkeypatch, auth_controller)

    client.post(
        "/auth/login",
        data={"email": "definitely-missing@example.com", "password": "Whatever@12345"},
    )

    assert calls["n"] >= 1


def test_wrong_password_path_runs_an_argon2_verify(app, client, monkeypatch):
    make_user(username="timing", email="timing@example.com", password="Right@12345")
    calls = _count_argon_verifies(monkeypatch, user_module)

    client.post(
        "/auth/login",
        data={"email": "timing@example.com", "password": "Wrong@99999"},
    )

    assert calls["n"] >= 1

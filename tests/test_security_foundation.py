from datetime import datetime, timezone

from app.extensions import db
from app.models.user import User


def test_week4_blueprints_are_registered(app):
    expected = {"auth", "catalogue", "commerce", "service", "support", "admin"}

    assert expected.issubset(app.blueprints.keys())


def test_security_headers_are_added(client):
    response = client.get("/")

    assert response.headers["Content-Security-Policy"] == "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


def test_hsts_is_added_for_https(client):
    response = client.get("/", base_url="https://localhost")

    assert response.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_login_required_rejects_anonymous_user(client):
    response = client.get("/commerce/")

    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_login_required_rejects_anonymous_json_user(client):
    response = client.get("/commerce/", headers={"Accept": "application/json"})

    assert response.status_code == 401


def test_blueprint_index_without_trailing_slash_does_not_redirect(client):
    response = client.get("/auth")

    assert response.status_code == 200
    assert response.get_json() == {"blueprint": "auth"}


def test_role_required_rejects_wrong_role(app, client):
    with app.app_context():
        user = User(
            username="security-customer",
            email="security-customer@example.com",
            role="customer",
            is_verified=True,
        )
        user.set_password("Password123!")
        db.session.add(user)
        db.session.commit()
        user_id = user.id
        session_version = user.session_version

    with client.session_transaction() as session:
        session["user_id"] = user_id
        session["role"] = "customer"
        session["session_version"] = session_version
        session["created_at"] = datetime.now(timezone.utc).isoformat()
        session["last_active"] = datetime.now(timezone.utc).isoformat()

    response = client.get("/admin/bookings")

    assert response.status_code == 403

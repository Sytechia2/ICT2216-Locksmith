from datetime import datetime, timezone

from app.extensions import db
from app.models.user import User


def test_week4_blueprints_are_registered(app):
    expected = {"auth", "catalogue", "commerce", "service", "support", "admin"}

    assert expected.issubset(app.blueprints.keys())


def test_security_headers_are_added(client):
    response = client.get("/")

    csp = response.headers["Content-Security-Policy"]
    # Hardened, locked-down policy: every fetch source pinned to 'self', no
    # inline/eval, no object or frame embedding.
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'self'" in csp
    assert "form-action 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "frame-src 'none'" in csp
    assert "'unsafe-inline'" not in csp
    assert "'unsafe-eval'" not in csp

    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "camera=()" in response.headers["Permissions-Policy"]
    # Enforcing by default (not report-only).
    assert "Content-Security-Policy-Report-Only" not in response.headers


def test_hsts_is_added_for_https(client):
    response = client.get("/", base_url="https://localhost")

    assert response.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_no_wildcard_cors_on_responses(client):
    """NSFR-07: no wildcard Access-Control-Allow-Origin is emitted. The app is
    same-origin and sets no CORS headers; a wildcard would let any origin read
    authenticated responses."""
    public = client.get("/")
    cross_origin = client.get(
        "/", headers={"Origin": "https://evil.example"}
    )

    assert public.headers.get("Access-Control-Allow-Origin") != "*"
    assert cross_origin.headers.get("Access-Control-Allow-Origin") != "*"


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


def test_encryption_at_rest_for_sensitive_fields(app):
    from sqlalchemy import text
    with app.app_context():
        user = User(
            username="encryption-test-2",
            email="encrypt2@example.com",
            role="customer",
            address="123 Super Secret St",
            first_name="Jane",
            phone="555-1234",
            totp_secret="JBSWY3DPEHPK3PXP"
        )
        db.session.add(user)
        db.session.commit()

        # Query the database bypassing the ORM to get the raw row
        result = db.session.execute(text("SELECT address, first_name, phone, totp_secret FROM users WHERE id = :user_id"), {"user_id": user.id}).fetchone()
        raw_address, raw_first_name, raw_phone, raw_totp_secret = result

        # Ensure the raw fields in the DB are NOT the plaintext
        assert raw_address != "123 Super Secret St"
        assert raw_first_name != "Jane"
        assert raw_phone != "555-1234"
        assert raw_totp_secret != "JBSWY3DPEHPK3PXP"

        # Ensure they are base64 encoded strings (length depends on IV + ciphertext)
        assert len(raw_address) > 10
        assert len(raw_first_name) > 10
        assert len(raw_phone) > 10
        assert len(raw_totp_secret) > 10

        # Read back via ORM to ensure it is decrypted correctly
        db.session.expire_all()
        reloaded_user = db.session.get(User, user.id)
        assert reloaded_user.address == "123 Super Secret St"
        assert reloaded_user.first_name == "Jane"
        assert reloaded_user.phone == "555-1234"
        assert reloaded_user.totp_secret == "JBSWY3DPEHPK3PXP"

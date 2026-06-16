def test_index_redirects_public_users_to_products(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/products/")


def test_index_redirects_authenticated_customer_to_products(client, app):
    from datetime import datetime, timezone

    from app.extensions import db
    from app.models.user import User

    with app.app_context():
        user = User(username="customer", email="customer@example.com", is_verified=True)
        user.set_password("long-enough-password")
        db.session.add(user)
        db.session.commit()
        user_id = user.id
        session_version = user.session_version

    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now

    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/products/")


def test_list_users_requires_auth(client):
    """GET /users must reject anonymous callers (no email disclosure)."""
    response = client.get("/users", headers={"Accept": "application/json"})
    assert response.status_code == 401


def test_create_user_requires_auth(client):
    """POST /users must reject anonymous callers."""
    payload = {"username": "alice", "email": "alice@example.com"}
    response = client.post("/users", json=payload)
    assert response.status_code == 401

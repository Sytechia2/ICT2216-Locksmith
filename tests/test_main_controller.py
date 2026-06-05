def test_index_renders(client):
    response = client.get("/")
    assert response.status_code == 200


def test_list_users_requires_auth(client):
    """GET /users must reject anonymous callers (no email disclosure)."""
    response = client.get("/users")
    assert response.status_code == 401


def test_create_user_requires_auth(client):
    """POST /users must reject anonymous callers."""
    payload = {"username": "alice", "email": "alice@example.com"}
    response = client.post("/users", json=payload)
    assert response.status_code == 401

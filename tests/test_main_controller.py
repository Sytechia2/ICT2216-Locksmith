def test_index_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Flask MVC Skeleton" in response.data


def test_list_users_empty(client):
    response = client.get("/users")
    assert response.status_code == 200
    assert response.get_json() == []


def test_create_user(client):
    payload = {"username": "alice", "email": "alice@example.com"}
    response = client.post("/users", json=payload)
    assert response.status_code == 201

    body = response.get_json()
    assert body["username"] == "alice"
    assert body["email"] == "alice@example.com"
    assert "id" in body


def test_create_then_list_user(client):
    client.post("/users", json={"username": "bob", "email": "bob@example.com"})
    response = client.get("/users")
    users = response.get_json()
    assert len(users) == 1
    assert users[0]["username"] == "bob"

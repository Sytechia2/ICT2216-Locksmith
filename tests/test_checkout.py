from datetime import datetime, timezone
from decimal import Decimal

from app.extensions import db
from app.models import AuditLog, Order, Product
from app.models.user import User


def _create_user(app, username, email):
    with app.app_context():
        user = User(username=username, email=email, is_verified=True)
        user.set_password("password123")
        db.session.add(user)
        db.session.commit()
        return user.id, user.session_version


def _login_user(client, user_id, session_version):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = session_version
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


def _create_product(app, name="Deadbolt", stock_quantity=5, is_active=True):
    with app.app_context():
        product = Product(
            name=name,
            slug=name.lower().replace(" ", "-"),
            category="Locks",
            description="Test product",
            price=Decimal("49.90"),
            stock_quantity=stock_quantity,
            is_active=is_active,
        )
        db.session.add(product)
        db.session.commit()
        return product.id


def test_checkout_creates_order_decrements_stock_and_clears_cart(app, client):
    user_id, session_version = _create_user(app, "alice", "alice.checkout@example.com")
    product_id = _create_product(app)

    _login_user(client, user_id, session_version)
    add_response = client.post(
        f"/cart/items/{product_id}",
        json={"quantity": 2},
        headers={"Accept": "application/json"},
    )
    assert add_response.status_code == 200
    assert add_response.get_json()["items"][0]["quantity"] == 2

    checkout_response = client.post(
        "/checkout",
        json={
            "shipping_address": "123 Main St",
            "payment_name": "Alice Example",
            "card_number": "4111 1111 1111 1111",
            "expiry_month": "12",
            "expiry_year": "2030",
            "cvv": "123",
        },
        headers={"Accept": "application/json"},
    )

    assert checkout_response.status_code == 201
    body = checkout_response.get_json()
    assert body["status"] == "paid"
    assert body["total_amount"] == "99.80"

    with app.app_context():
        order = db.session.get(Order, body["order_id"])
        assert order is not None
        assert order.customer_id == user_id
        assert order.shipping_address == "123 Main St"
        assert len(order.items) == 1
        assert order.items[0].product_id == product_id
        assert order.items[0].quantity == 2
        assert order.items[0].unit_price == Decimal("49.90")
        assert order.items[0].product.stock_quantity == 3

        audit = db.session.query(AuditLog).filter_by(
            action="ORDER_CREATED",
            target_type="order",
            target_id=order.id,
        ).one_or_none()
        assert audit is not None
        assert audit.details["product_ids"] == [product_id]
        assert "card_number" not in audit.details
        assert "cvv" not in audit.details
        assert "payment_name" not in audit.details

    cart_response = client.get("/cart", headers={"Accept": "application/json"})
    assert cart_response.status_code == 200
    assert cart_response.get_json()["items"] == []


def test_checkout_accepts_arbitrary_fake_payment_input_without_persisting_it(app, client):
    user_id, session_version = _create_user(app, "charlie", "charlie.checkout@example.com")
    product_id = _create_product(app, name="Padlock")

    _login_user(client, user_id, session_version)
    client.post(
        f"/cart/items/{product_id}",
        json={"quantity": 1},
        headers={"Accept": "application/json"},
    )
    checkout_response = client.post(
        "/checkout",
        json={
            "shipping_address": "789 Birch St",
            "payment_name": "not a real name",
            "card_number": "anything at all",
            "expiry_month": "xx",
            "expiry_year": "tomorrow",
            "cvv": "???",
        },
        headers={"Accept": "application/json"},
    )

    assert checkout_response.status_code == 201

    with app.app_context():
        order = db.session.get(Order, checkout_response.get_json()["order_id"])
        assert order is not None
        assert not hasattr(order, "card_number")
        assert not hasattr(order, "cvv")

        audit = db.session.query(AuditLog).filter_by(
            action="ORDER_CREATED",
            target_type="order",
            target_id=order.id,
        ).one()
        assert "card_number" not in audit.details
        assert "cvv" not in audit.details
        assert "expiry_month" not in audit.details
        assert "expiry_year" not in audit.details


def test_checkout_rejects_when_stock_is_insufficient(app, client):
    user_id, session_version = _create_user(app, "bob", "bob.checkout@example.com")
    product_id = _create_product(app, stock_quantity=1)

    _login_user(client, user_id, session_version)
    client.post(
        f"/cart/items/{product_id}",
        json={"quantity": 1},
        headers={"Accept": "application/json"},
    )

    with app.app_context():
        product = db.session.get(Product, product_id)
        product.stock_quantity = 0
        db.session.commit()
    checkout_response = client.post(
        "/checkout",
        json={"shipping_address": "456 Elm St"},
        headers={"Accept": "application/json"},
    )

    assert checkout_response.status_code == 400
    assert checkout_response.get_json()["error"] == "Insufficient stock for Deadbolt"

    with app.app_context():
        assert db.session.query(Order).count() == 0
        product = db.session.get(Product, product_id)
        assert product.stock_quantity == 0

    cart_response = client.get("/cart", headers={"Accept": "application/json"})
    assert cart_response.status_code == 200
    assert cart_response.get_json()["items"][0]["quantity"] == 1


def test_add_to_cart_rejects_inactive_products(app, client):
    user_id, session_version = _create_user(app, "dana", "dana.checkout@example.com")
    product_id = _create_product(app, name="Inactive Lock", is_active=False)

    _login_user(client, user_id, session_version)
    response = client.post(
        f"/cart/items/{product_id}",
        json={"quantity": 1},
        headers={"Accept": "application/json"},
    )

    assert response.status_code == 404


def test_anonymous_users_cannot_use_cart(app, client):
    product_id = _create_product(app, name="Guest Lock")

    cart_response = client.get("/cart", headers={"Accept": "application/json"})
    add_response = client.post(
        f"/cart/items/{product_id}",
        json={"quantity": 1},
        headers={"Accept": "application/json"},
    )

    assert cart_response.status_code == 401
    assert add_response.status_code == 401

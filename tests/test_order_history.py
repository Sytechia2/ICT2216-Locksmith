from datetime import datetime, timezone
from decimal import Decimal

from app.extensions import db
from app.models import Order, OrderItem, Product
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


def _create_order(app, customer_id, product_name):
    with app.app_context():
        product = Product(
            name=product_name,
            slug=product_name.lower().replace(" ", "-"),
            category="Locks",
            description="Test product",
            price=Decimal("49.90"),
            stock_quantity=5,
            is_active=True,
        )
        order = Order(
            customer_id=customer_id,
            status="paid",
            shipping_address="123 Main St",
            total_amount=Decimal("49.90"),
        )
        db.session.add_all([product, order])
        db.session.flush()
        db.session.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=1,
                unit_price=Decimal("49.90"),
            )
        )
        db.session.commit()
        return order.id


def test_order_history_is_limited_to_logged_in_customer(app, client):
    alice_id, alice_session_version = _create_user(app, "alice", "alice.orders@example.com")
    bob_id, bob_session_version = _create_user(app, "bob", "bob.orders@example.com")
    alice_order_id = _create_order(app, alice_id, "Deadbolt")
    bob_order_id = _create_order(app, bob_id, "Padlock")

    _login_user(client, alice_id, alice_session_version)
    list_response = client.get("/orders")

    assert list_response.status_code == 200
    assert alice_order_id.encode() in list_response.data
    assert bob_order_id.encode() not in list_response.data

    detail_response = client.get(f"/orders/{alice_order_id}")

    assert detail_response.status_code == 200
    assert b"Deadbolt" in detail_response.data

    _login_user(client, bob_id, bob_session_version)
    unauthorized_response = client.get(f"/orders/{alice_order_id}")

    assert unauthorized_response.status_code == 404
    assert unauthorized_response.status_code != 403

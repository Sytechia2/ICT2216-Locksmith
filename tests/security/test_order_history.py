from datetime import datetime, timezone
from decimal import Decimal

from app.extensions import db
from app.models import Order, OrderItem, Product
from app.models.user import User


from tests.factories import login as _login_user, make_order, make_product, make_user


def _create_user(app, username, email):
    user = make_user(username, email=email, password="password123")
    return user.id, user.session_version


def _create_order(app, customer_id, product_name):
    product = make_product(product_name, commit=False)
    order = make_order(customer_id, product=product)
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

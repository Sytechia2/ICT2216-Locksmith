from decimal import Decimal
import os

import pytest

from app import create_app
from app.extensions import db
from app.models.catalogue import Product
from app.models.user import User

_SESSION_DIR = os.path.join(os.path.dirname(__file__), "_catalogue_session_cache")


class CatalogueTestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = "catalogue-test-secret"
    WTF_CSRF_ENABLED = False
    SESSION_TYPE = "filesystem"
    SESSION_FILE_DIR = _SESSION_DIR
    SESSION_USE_SIGNER = True
    SESSION_PERMANENT = False
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False
    RATELIMIT_STORAGE_URI = "memory://"


@pytest.fixture
def app():
    os.makedirs(_SESSION_DIR, exist_ok=True)
    application = create_app(CatalogueTestConfig)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def create_product(**overrides):
    data = {
        "name": "Classic Deadbolt",
        "slug": "classic-deadbolt",
        "category": "Locks",
        "description": "Reliable deadbolt for residential doors.",
        "price": Decimal("129.00"),
        "stock_quantity": 12,
        "is_active": True,
    }
    data.update(overrides)
    product = Product(**data)
    db.session.add(product)
    return product


def create_user():
    user = User(
        username="catalogue-customer",
        email="catalogue-customer@example.com",
        role="Customer",
        is_verified=True,
        is_active=True,
    )
    user.set_password("correct horse battery staple")
    db.session.add(user)
    db.session.commit()
    return user


def login_as(client, user):
    with client.session_transaction() as sess:
        sess["user_id"] = user.id
        sess["role"] = user.role
        sess["session_version"] = user.session_version


def test_products_index_renders_for_anonymous_users(client):
    create_product()
    db.session.commit()

    response = client.get("/products")

    assert response.status_code == 200
    assert b"Product Catalogue" in response.data
    assert b"Classic Deadbolt" in response.data


def test_products_search_filters_results(client):
    create_product(name="Classic Deadbolt", slug="classic-deadbolt", category="Locks")
    create_product(
        name="Window Alarm",
        slug="window-alarm",
        category="Accessories",
        description="Alarm system for sliding windows.",
    )
    db.session.commit()

    response = client.get("/products?q=deadbolt")

    assert response.status_code == 200
    assert b"Classic Deadbolt" in response.data
    assert b"Window Alarm" not in response.data


def test_products_filter_by_category_and_stock(client):
    create_product(name="Indoor Padlock", slug="indoor-padlock", category="Locks", stock_quantity=5)
    create_product(name="Outdoor Padlock", slug="outdoor-padlock", category="Locks", stock_quantity=0)
    create_product(name="Garage Remote", slug="garage-remote", category="Accessories", stock_quantity=9)
    db.session.commit()

    response = client.get("/products?category=Locks&in_stock=1")

    assert response.status_code == 200
    assert b"Indoor Padlock" in response.data
    assert b"Outdoor Padlock" not in response.data
    assert b"Garage Remote" not in response.data


def test_products_pagination_limits_results(client):
    for index in range(7):
        create_product(
            name=f"Lock {index}",
            slug=f"lock-{index}",
            category="Locks",
            price=Decimal("10.00") + index,
        )
    db.session.commit()

    first_page = client.get("/products")
    second_page = client.get("/products?page=2")

    assert first_page.status_code == 200
    assert second_page.status_code == 200
    assert b"Page 1 of 2" in first_page.data
    assert b"Page 2 of 2" in second_page.data


def test_product_detail_uses_uuid_identifier(client):
    product = create_product()
    db.session.commit()

    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"Classic Deadbolt" in response.data


def test_product_detail_prompts_anonymous_users_to_sign_in(client):
    product = create_product()
    db.session.commit()

    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"Sign in to add to cart" in response.data
    assert b"Add to cart" not in response.data


def test_product_detail_shows_add_to_cart_for_customers(client):
    product = create_product()
    user = create_user()

    login_as(client, user)
    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"Add to cart" in response.data
    assert b"Sign in to add to cart" not in response.data


def test_products_search_resists_sql_injection_patterns(client):
    create_product(name="Single Cylinder Lock", slug="single-cylinder-lock", category="Locks")
    create_product(
        name="Decorative Handle",
        slug="decorative-handle",
        category="Accessories",
        description="Brushed metal handle set.",
    )
    db.session.commit()

    response = client.get("/products?q=' OR 1=1 --")

    assert response.status_code == 200
    assert b"No products matched your filters." in response.data
    assert b"Single Cylinder Lock" not in response.data
    assert b"Decorative Handle" not in response.data

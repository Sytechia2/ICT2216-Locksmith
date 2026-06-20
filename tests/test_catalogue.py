from decimal import Decimal
import os

import pytest

from app import create_app
from app.extensions import db
from app.models.catalogue import Product
from app.models.review import Review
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


def create_review(product, customer, **overrides):
    data = {
        "customer_id": customer.id,
        "product_id": product.id,
        "rating": 5,
        "body": "This lock is reliable and easy to install.",
        "status": Review.STATUS_APPROVED,
        "is_verified_purchase": True,
    }
    data.update(overrides)
    review = Review(**data)
    db.session.add(review)
    return review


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


def test_product_detail_shows_approved_review_preview(client):
    product = create_product()
    customer = create_user()
    create_review(product, customer, body="Strong build quality and smooth bolt action.", rating=4)
    db.session.commit()

    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"What buyers say" in response.data
    assert b"4 / 5" in response.data
    assert b"Product Rating" in response.data
    assert b"1 review" in response.data
    assert b"Strong build quality and smooth bolt action." in response.data
    assert customer.username.encode() in response.data


def test_product_detail_hides_unapproved_reviews(client):
    product = create_product()
    customer = create_user()
    create_review(product, customer, body="Approved review appears here.", status=Review.STATUS_APPROVED)
    create_review(product, customer, body="Flagged review should stay hidden.", status=Review.STATUS_FLAGGED)
    create_review(product, customer, body="Rejected review should stay hidden.", status=Review.STATUS_REJECTED)
    create_review(product, customer, body="Pending review should stay hidden.", status=Review.STATUS_PENDING)
    db.session.commit()

    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"Approved review appears here." in response.data
    assert b"Flagged review should stay hidden." not in response.data
    assert b"Rejected review should stay hidden." not in response.data
    assert b"Pending review should stay hidden." not in response.data


def test_product_detail_hides_reviews_for_other_products(client):
    product = create_product(name="Main Lock", slug="main-lock")
    other_product = create_product(name="Other Lock", slug="other-lock")
    customer = create_user()
    create_review(product, customer, body="Main product review appears.")
    create_review(other_product, customer, body="Other product review stays hidden.")
    db.session.commit()

    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"Main product review appears." in response.data
    assert b"Other product review stays hidden." not in response.data


def test_product_detail_preview_is_limited_but_view_all_contains_all_approved_reviews(client):
    product = create_product()
    customer = create_user()
    create_review(product, customer, body="First approved review.")
    create_review(product, customer, body="Second approved review.")
    create_review(product, customer, body="Third approved review.")
    db.session.commit()

    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"3 reviews" in response.data
    assert response.data.count(b"class=\"product-review-card\">") == 2
    assert b"First approved review." in response.data
    assert b"Second approved review." in response.data
    assert b"Third approved review." in response.data


def test_product_review_body_is_escaped(client):
    product = create_product()
    customer = create_user()
    create_review(product, customer, body="<script>alert('xss')</script> useful review")
    db.session.commit()

    response = client.get(f"/products/{product.id}")

    assert response.status_code == 200
    assert b"&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt; useful review" in response.data
    assert b"<script>alert('xss')</script>" not in response.data


def test_product_review_image_route_requires_approved_product_review(app, client):
    product = create_product()
    customer = create_user()
    approved = create_review(product, customer, image_path="approved.png", status=Review.STATUS_APPROVED)
    flagged = create_review(product, customer, image_path="flagged.png", status=Review.STATUS_FLAGGED)
    db.session.commit()
    review_upload_dir = os.path.join(app.instance_path, "review_uploads")
    os.makedirs(review_upload_dir, exist_ok=True)
    with open(os.path.join(review_upload_dir, "approved.png"), "wb") as image_file:
        image_file.write(b"approved image")

    approved_response = client.get(f"/products/reviews/{approved.id}/image")
    flagged_response = client.get(f"/products/reviews/{flagged.id}/image")

    assert approved_response.status_code == 200
    assert flagged_response.status_code == 404

"""Shared test data builders and a unified session-login helper.

These replace the per-module ``_create_user`` / ``login_as`` / ``_login`` /
``_create_job`` … helpers that were duplicated across the suite. All builders
assume an active app context (the ``app`` fixture in conftest keeps one pushed
for the duration of a test) and commit by default.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pyotp

from app.extensions import db
from app.models import Booking, Job, Order, OrderItem, Product, Review
from app.models.user import User

DEFAULT_PASSWORD = "Test@12345"
DEFAULT_SCHEDULED_AT = datetime(2026, 6, 18, 9, 30, tzinfo=timezone.utc)


def _ref_id(value):
    """Accept either a model instance or a raw id and return the id."""
    return value.id if hasattr(value, "id") else value


def make_user(
    username=None,
    role="Customer",
    *,
    email=None,
    password=DEFAULT_PASSWORD,
    is_verified=True,
    is_active=True,
    is_staff=None,
    totp=False,
    commit=True,
    **overrides,
):
    """Create and persist a User. ``is_staff`` defaults to True for staff roles."""
    if username is None:
        username = f"user_{uuid4().hex[:8]}"
    if email is None:
        email = f"{username}@example.com"
    if is_staff is None:
        is_staff = role in ("Admin", "Technician")

    user = User(
        username=username,
        email=email,
        role=role,
        is_verified=is_verified,
        is_active=is_active,
        is_staff=is_staff,
        **overrides,
    )
    user.set_password(password)
    if totp:
        user.totp_secret = pyotp.random_base32()
        user.totp_enabled = True
    db.session.add(user)
    _finish(commit)
    return user


def login(client, user, session_version=None, role=None):
    """Establish a logged-in session for the test client.

    ``user`` may be a User instance or a raw user id. When an id is passed,
    supply ``session_version`` (and optionally ``role``). Sets the same session
    keys the app's ``before_request`` expects (user_id, session_version, and
    created_at/last_active timestamps).
    """
    if isinstance(user, User):
        user_id = user.id
        version = user.session_version if session_version is None else session_version
        user_role = user.role if role is None else role
    else:
        user_id = user
        version = session_version
        user_role = role

    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["session_version"] = version
        if user_role is not None:
            sess["role"] = user_role
        now = datetime.now(timezone.utc).isoformat()
        sess["created_at"] = now
        sess["last_active"] = now


def totp_now(user):
    """Current step-up TOTP code for a user with a secret set."""
    return pyotp.TOTP(user.totp_secret).now()


def make_product(
    name="Deadbolt",
    *,
    slug=None,
    category="Locks",
    description="Test product",
    price=Decimal("49.90"),
    stock_quantity=5,
    is_active=True,
    commit=True,
):
    product = Product(
        name=name,
        slug=slug or name.lower().replace(" ", "-"),
        category=category,
        description=description,
        price=price,
        stock_quantity=stock_quantity,
        is_active=is_active,
    )
    db.session.add(product)
    _finish(commit)
    return product


def make_job(
    customer,
    technician,
    *,
    status="assigned",
    booking_status="confirmed",
    service_type="Key Replacement",
    scheduled_at=DEFAULT_SCHEDULED_AT,
    customer_address="123 Test Street",
    lock_specification="Deadbolt",
    commit=True,
):
    """Create a Booking and its assigned Job. ``customer``/``technician`` may be
    User instances or ids. Returns the Job (``job.booking_id`` for the booking)."""
    booking = Booking(
        customer_id=_ref_id(customer),
        service_type=service_type,
        scheduled_at=scheduled_at,
        status=booking_status,
        customer_address=customer_address,
        lock_specification=lock_specification,
    )
    db.session.add(booking)
    db.session.flush()
    job = Job(
        booking_id=booking.id,
        technician_id=_ref_id(technician),
        status=status,
    )
    db.session.add(job)
    _finish(commit)
    return job


def make_order(
    customer,
    *,
    product=None,
    quantity=1,
    status="paid",
    shipping_address="123 Main St",
    commit=True,
):
    """Create an Order with a single line item. ``product`` is created if omitted."""
    if product is None:
        product = make_product(commit=False)
    order = Order(
        customer_id=_ref_id(customer),
        status=status,
        shipping_address=shipping_address,
        total_amount=product.price * quantity,
    )
    db.session.add(order)
    db.session.flush()
    db.session.add(
        OrderItem(
            order_id=order.id,
            product_id=product.id,
            quantity=quantity,
            unit_price=product.price,
        )
    )
    _finish(commit)
    return order


def make_review(
    customer,
    *,
    product=None,
    rating=4,
    body="This is a flagged review body.",
    status=Review.STATUS_FLAGGED,
    is_verified_purchase=True,
    commit=True,
):
    db.session.flush()  # ensure customer/product ids are populated
    review = Review(
        customer_id=_ref_id(customer),
        product_id=_ref_id(product) if product is not None else None,
        rating=rating,
        body=body,
        status=status,
        is_verified_purchase=is_verified_purchase,
    )
    db.session.add(review)
    _finish(commit)
    return review


def _finish(commit):
    if commit:
        db.session.commit()
    else:
        db.session.flush()

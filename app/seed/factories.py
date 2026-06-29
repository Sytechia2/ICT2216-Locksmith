"""Idempotent find-or-create builders shared by the seed runners.

Each builder assumes an active app context with an open ``db.session`` and
returns ``(obj, created)``; the caller is responsible for committing. These are
deliberately plain so tests can reuse them for fixture setup.
"""
from app.extensions import db
from app.models import Booking, Job, Order, OrderItem, Product, User


def upsert_user(
    *,
    email,
    username,
    role,
    password,
    full_name=None,
    is_staff=False,
    is_verified=True,
    is_active=True,
    totp_enabled=False,
    update_existing=True,
):
    """Find a user by email or username; create it if absent.

    When the user already exists, ``update_existing`` controls whether its
    mutable fields and password are refreshed (service-demo behaviour) or it is
    left untouched (staff-seed behaviour, so a hand-changed password/TOTP is not
    clobbered). Returns ``(user, created)``.
    """
    user = User.query.filter(
        (User.email == email) | (User.username == username)
    ).first()

    if user is not None:
        if update_existing:
            user.username = username
            user.role = role
            user.is_verified = is_verified
            user.is_active = is_active
            if full_name is not None:
                user.full_name = full_name
            user.set_password(password)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; this is seed/test data, not production user input
        return user, False

    user = User(
        email=email,
        username=username,
        role=role,
        full_name=full_name,
        is_staff=is_staff,
        is_verified=is_verified,
        is_active=is_active,
        totp_enabled=totp_enabled,
    )
    user.set_password(password)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; this is seed/test data, not production user input
    db.session.add(user)
    return user, True


def upsert_product(
    *,
    name,
    slug,
    category,
    description,
    image_path,
    price,
    stock_quantity,
    is_active=True,
):
    """Find a product by slug; create or refresh it. Returns ``(product, created)``."""
    product = Product.query.filter_by(slug=slug).first()
    if product is None:
        product = Product(
            name=name,
            slug=slug,
            category=category,
            description=description,
            image_path=image_path,
            price=price,
            stock_quantity=stock_quantity,
            is_active=is_active,
        )
        db.session.add(product)
        return product, True

    product.name = name
    product.category = category
    product.description = description
    product.image_path = image_path
    product.price = price
    product.stock_quantity = stock_quantity
    product.is_active = is_active
    return product, False


def _apply_job_timestamps(job, status, scheduled_at):
    """Set started/completed timestamps consistently for a job's status."""
    if status == "in_progress":
        job.started_at = scheduled_at
        job.completed_at = None
    elif status == "completed":
        job.started_at = scheduled_at
        job.completed_at = scheduled_at
    else:
        job.started_at = None
        job.completed_at = None


def upsert_booking_job(
    *,
    customer,
    technician,
    service_type,
    scheduled_at,
    status,
    customer_address,
    lock_specification,
):
    """Find a booking by (customer, service_type, scheduled_at) and ensure it has
    a matching job assigned to ``technician``. Returns ``(booking, created)``
    where ``created`` reflects whether the booking was new.
    """
    booking = Booking.query.filter_by(
        customer_id=customer.id,
        service_type=service_type,
        scheduled_at=scheduled_at,
    ).first()

    created = booking is None
    if created:
        booking = Booking(
            customer_id=customer.id,
            service_type=service_type,
            scheduled_at=scheduled_at,
            status=status,
            customer_address=customer_address,
            lock_specification=lock_specification,
        )
        db.session.add(booking)
    else:
        booking.status = status
        booking.customer_address = customer_address
        booking.lock_specification = lock_specification

    if booking.job is None:
        job = Job(booking=booking, technician_id=technician.id, status=status)
        db.session.add(job)
    else:
        job = booking.job
        job.technician_id = technician.id
        job.status = status

    _apply_job_timestamps(job, status, scheduled_at)
    return booking, created


def upsert_order(*, customer, shipping_address, status, items):
    """Find-or-create an order for ``customer`` and (re)build its line items.

    ``items`` is a list of ``(product, quantity)`` tuples; the order is matched
    by customer + shipping address + its first product. ``total_amount`` is
    recomputed from the items. Returns ``(order, created)`` (``(None, False)``
    when there are no items).
    """
    if not items:
        return None, False

    first_product = items[0][0]
    candidates = (
        Order.query.join(OrderItem)
        .filter(
            Order.customer_id == customer.id,
            OrderItem.product_id == first_product.id,
        )
        .all()
    )
    order = next(
        (o for o in candidates if o.shipping_address == shipping_address),
        None,
    )

    created = order is None
    if created:
        order = Order(
            customer_id=customer.id,
            status=status,
            shipping_address=shipping_address,
            total_amount=0,
        )
        db.session.add(order)
    else:
        order.status = status
        order.shipping_address = shipping_address
        order.items.clear()
    db.session.flush()

    total_amount = 0
    for product, quantity in items:
        total_amount += product.price * quantity
        db.session.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=quantity,
                unit_price=product.price,
            )
        )
    order.total_amount = total_amount
    return order, created
 
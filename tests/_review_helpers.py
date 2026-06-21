"""Shared builders for the review test modules (test_reviews_*.py).

Not collected by pytest (leading underscore). Delegates row construction to
tests.factories; keeps the review-specific order/service builders and payload
fixtures in one place.
"""
import io
from datetime import datetime, timezone

from PIL import Image

from tests.factories import login as _login, make_job, make_order, make_product, make_user

__all__ = [
    "_login",
    "_create_user",
    "_create_product",
    "_create_completed_product_order",
    "_create_completed_service",
    "_create_incomplete_service",
    "_product_payload",
    "_service_payload",
    "_png_upload",
    "_jpeg_upload_with_exif",
]


def _create_user(app, username, email, role="Customer"):
    user = make_user(username, role, email=email, password="password123")
    return user.id, user.session_version


def _create_product(app, name="Padlock"):
    return make_product(name).id


def _create_completed_product_order(app, customer_id, name="Deadbolt"):
    """A product the customer bought on a COMPLETED order (review-eligible)."""
    product = make_product(name, commit=False)
    make_order(customer_id, product=product, status="completed")
    return product.id


def _create_completed_service(app, customer_id, technician_id, service_type="Lock Rekey"):
    job = make_job(
        customer_id, technician_id, status="completed",
        service_type=service_type, scheduled_at=datetime.now(timezone.utc),
        customer_address="1 Service Lane", lock_specification=None,
    )
    job.completed_at = datetime.now(timezone.utc)
    from app.extensions import db

    db.session.commit()
    return job.booking_id


def _create_incomplete_service(app, customer_id, technician_id):
    job = make_job(
        customer_id, technician_id, status="in_progress",
        service_type="Lock Rekey", scheduled_at=datetime.now(timezone.utc),
        customer_address="1 Service Lane", lock_specification=None,
    )
    return job.booking_id


def _product_payload(product_id, body="This lock is solid and well made."):
    return {"target_type": "product", "product_id": product_id, "rating": "5", "body": body}


def _service_payload(booking_id, body="Great service, very professional work."):
    return {"target_type": "service", "booking_id": booking_id, "rating": "4", "body": body}


def _png_upload():
    image_bytes = io.BytesIO()
    Image.new("RGB", (8, 8), color="white").save(image_bytes, format="PNG")
    image_bytes.seek(0)
    return image_bytes


def _jpeg_upload_with_exif():
    image_bytes = io.BytesIO()
    image = Image.new("RGB", (8, 8), color="white")
    exif = Image.Exif()
    exif[0x010E] = "Customer review photo"
    image.save(image_bytes, format="JPEG", exif=exif)
    image_bytes.seek(0)
    return image_bytes

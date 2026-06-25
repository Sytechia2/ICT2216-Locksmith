"""Server-side input-validation sweep.

Covers the length/range guards applied to raw form/JSON inputs that bypass the
WTForms layer, and the configurable CSP rollout (enforce vs report-only).
"""
from app import create_app
from app.extensions import db
from app.models import Product, Review
from app.security.input_limits import (
    BOOKING_ADDRESS_MAX,
    BOOKING_LOCK_SPEC_MAX,
    BOOKING_SERVICE_TYPE_MAX,
    INVENTORY_ADJUST_ABS_MAX,
    INVENTORY_NOTES_MAX,
    REVIEW_BODY_MAX,
)
from tests.conftest import TestConfig
from tests.factories import login, make_product, make_review, make_user

# Comfortably more than one day ahead so the minimum-notice rule passes and the
# length guard is what is under test.
FUTURE = "2027-01-01T10:00:00+00:00"


# --- Customer booking free-text caps --------------------------------------

def test_booking_rejects_overlong_service_type(app, client):
    login(client, make_user(role="Customer"))
    resp = client.post("/service/bookings", json={
        "service_type": "x" * (BOOKING_SERVICE_TYPE_MAX + 1),
        "scheduled_at": FUTURE,
        "customer_address": "123 Main St",
    })
    assert resp.status_code == 400


def test_booking_rejects_overlong_address(app, client):
    login(client, make_user(role="Customer"))
    resp = client.post("/service/bookings", json={
        "service_type": "Lock Repair",
        "scheduled_at": FUTURE,
        "customer_address": "x" * (BOOKING_ADDRESS_MAX + 1),
    })
    assert resp.status_code == 400


def test_booking_rejects_overlong_lock_specification(app, client):
    login(client, make_user(role="Customer"))
    resp = client.post("/service/bookings", json={
        "service_type": "Lock Repair",
        "scheduled_at": FUTURE,
        "customer_address": "123 Main St",
        "lock_specification": "x" * (BOOKING_LOCK_SPEC_MAX + 1),
    })
    assert resp.status_code == 400


def test_booking_accepts_valid_within_limits(app, client):
    login(client, make_user(role="Customer"))
    resp = client.post("/service/bookings", json={
        "service_type": "Lock Repair",
        "scheduled_at": FUTURE,
        "customer_address": "123 Main St",
        "lock_specification": "Yale deadbolt",
    })
    assert resp.status_code == 201


# --- Admin review edit body cap -------------------------------------------

def test_admin_review_edit_rejects_overlong_body(app, client):
    review = make_review(make_user(role="Customer"), body="original", status=Review.STATUS_FLAGGED)
    review_id = review.id
    login(client, make_user(role="Admin"))

    resp = client.post(f"/admin/reviews/{review_id}/edit",
                       data={"body": "x" * (REVIEW_BODY_MAX + 1)})

    assert resp.status_code == 302
    refreshed = db.session.get(Review, review_id)
    assert refreshed.body == "original"
    assert refreshed.status == Review.STATUS_FLAGGED


def test_admin_review_edit_accepts_valid_body(app, client):
    review = make_review(make_user(role="Customer"), body="original", status=Review.STATUS_FLAGGED)
    review_id = review.id
    login(client, make_user(role="Admin"))

    resp = client.post(f"/admin/reviews/{review_id}/edit",
                       data={"body": "Cleaned up review text."})

    assert resp.status_code == 302
    refreshed = db.session.get(Review, review_id)
    assert refreshed.body == "Cleaned up review text."
    assert refreshed.status == Review.STATUS_APPROVED


# --- Admin inventory adjustment range/length caps -------------------------

def test_inventory_adjust_rejects_out_of_range_quantity(app, client):
    product = make_product(stock_quantity=10)
    product_id = product.id
    login(client, make_user(role="Admin"))

    resp = client.post(f"/admin/inventory/{product_id}/adjust",
                       data={"quantity_delta": str(INVENTORY_ADJUST_ABS_MAX + 1), "notes": "restock"})

    assert resp.status_code == 302
    assert db.session.get(Product, product_id).stock_quantity == 10


def test_inventory_adjust_rejects_overlong_notes(app, client):
    product = make_product(stock_quantity=10)
    product_id = product.id
    login(client, make_user(role="Admin"))

    resp = client.post(f"/admin/inventory/{product_id}/adjust",
                       data={"quantity_delta": "5", "notes": "x" * (INVENTORY_NOTES_MAX + 1)})

    assert resp.status_code == 302
    assert db.session.get(Product, product_id).stock_quantity == 10


def test_inventory_adjust_accepts_valid(app, client):
    product = make_product(stock_quantity=10)
    product_id = product.id
    login(client, make_user(role="Admin"))

    resp = client.post(f"/admin/inventory/{product_id}/adjust",
                       data={"quantity_delta": "5", "notes": "restock"})

    assert resp.status_code == 302
    assert db.session.get(Product, product_id).stock_quantity == 15


# --- CSP rollout -----------------------------------------------------------

def test_csp_report_only_mode_uses_report_only_header():
    class ReportOnlyConfig(TestConfig):
        DB_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        CSP_REPORT_ONLY = True
        CSP_REPORT_URI = "/csp-report"

    report_app = create_app(ReportOnlyConfig)
    with report_app.app_context():
        db.create_all()

    resp = report_app.test_client().get("/")
    assert "Content-Security-Policy" not in resp.headers
    report_only = resp.headers["Content-Security-Policy-Report-Only"]
    assert "default-src 'self'" in report_only
    assert "report-uri /csp-report" in report_only

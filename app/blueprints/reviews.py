"""Verified-purchase reviews + profanity filter (W7-01).

Security model
--------------
* Authentication + role: ``@role_required("Customer")`` only. Admin and
  Technician sessions are rejected (separation of duties, SR-13).
* Verified purchase is checked entirely server-side. No client-supplied
  "purchased" flag is ever trusted - the route re-derives eligibility from the
  database:
    - Product: an ``Order`` owned by the customer with ``status == "completed"``
      that contains an ``OrderItem`` for ``review.product_id``.
    - Service: a ``Booking`` owned by the customer whose linked ``Job`` has
      ``status == "completed"``.
  A direct POST that skips the UI therefore still fails verification.
* Profanity: configurable via ``REVIEW_PROFANITY_MODE`` (``moderate`` flags the
  review for the W7-06 moderation queue; ``reject`` refuses it outright).
* Rate limit: 5 reviews per account per hour (SR-18), keyed on the account.
* CSRF: enforced via Flask-WTF ``ReviewForm`` (global CSRFProtect).
* Every outcome is written to the audit log.
"""

import os
from uuid import UUID

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    send_from_directory,
    url_for,
    current_app,
)
from flask_limiter.util import get_remote_address
from sqlalchemy import func, select

from ..extensions import db, limiter
from ..forms import ReviewForm
from ..models import Booking, Job, Order, OrderItem, Product, Review
from ..models.user import User
from ..security.decorators import role_required
from ..services import audit_log
from ..services.image_uploads import save_reencoded_image
from ..services.profanity import MODE_REJECT, find_profanity, get_profanity_mode

reviews_bp = Blueprint("reviews", __name__, url_prefix="/reviews")

# Verified-purchase predicates (assignment-mandated literal values, see W7-01).
ORDER_COMPLETED = "completed"
JOB_COMPLETED = "completed"

TARGET_PRODUCT = "product"
TARGET_SERVICE = "service"
REVIEW_UPLOAD_DIR = None


def _review_rate_key():
    """Rate-limit key: the account (SR-18 is per-account, not per-IP)."""
    return session.get("user_id") or get_remote_address()


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _wants_json_response():
    return request.is_json or request.accept_mimetypes.best == "application/json"


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def _review_upload_dir() -> str:
    if REVIEW_UPLOAD_DIR:
        return REVIEW_UPLOAD_DIR
    return os.path.join(current_app.instance_path, "review_uploads")


def _eligible_products(user: User):
    """Products the customer may review: from their completed orders."""
    reviewed_product_ids = select(Review.product_id).where(
        Review.customer_id == user.id,
        Review.product_id.is_not(None),
    )
    return db.session.scalars(
        select(Product)
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.customer_id == user.id,
            Order.status == ORDER_COMPLETED,
            Product.id.not_in(reviewed_product_ids),
        )
        .group_by(Product.id)
        .order_by(func.max(Order.created_at).desc(), Product.name.asc())
    ).all()


def _eligible_services(user: User):
    """Service bookings the customer may review: those with a completed job."""
    reviewed_booking_ids = select(Review.booking_id).where(
        Review.customer_id == user.id,
        Review.booking_id.is_not(None),
    )
    return db.session.scalars(
        select(Booking)
        .join(Job, Job.booking_id == Booking.id)
        .where(
            Booking.customer_id == user.id,
            Job.status == JOB_COMPLETED,
            Booking.id.not_in(reviewed_booking_ids),
        )
        .order_by(Booking.scheduled_at.desc())
    ).all()


def _has_completed_product_purchase(user: User, product_id: str) -> bool:
    """Server-side verified-purchase check for a product (W7-01)."""
    order_id = db.session.scalar(
        select(Order.id)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(
            Order.customer_id == user.id,
            Order.status == ORDER_COMPLETED,
            OrderItem.product_id == product_id,
        )
        .limit(1)
    )
    return order_id is not None


def _completed_booking_or_none(user: User, booking_id: str):
    """Return the customer's booking iff it has a completed job, else None."""
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.customer_id != user.id:
        return None
    job = booking.job
    if job is None or job.status != JOB_COMPLETED:
        return None
    return booking


def _existing_review_for_target(user: User, *, product_id: str | None = None, booking_id: str | None = None):
    query = select(Review).where(Review.customer_id == user.id)
    if product_id:
        query = query.where(Review.product_id == product_id)
    elif booking_id:
        query = query.where(Review.booking_id == booking_id)
    else:
        return None
    return db.session.scalar(query.limit(1))


def _customer_reviews(user: User):
    return db.session.scalars(
        select(Review)
        .where(Review.customer_id == user.id)
        .order_by(Review.created_at.desc())
    ).all()


def _render_form(user: User, form: ReviewForm, *, status: int = 200, error: str | None = None):
    if error:
        flash(error)
    return (
        render_template(
            "reviews/new.html",
            title="Write a review",
            form=form,
            products=_eligible_products(user),
            bookings=_eligible_services(user),
        ),
        status,
    )


def _audit(action: str, target_type: str, target_id, details: dict):
    audit_log(
        actor_id=session.get("user_id"),
        action=action,
        target_type=target_type,
        target_id=target_id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details=details,
    )


@reviews_bp.get("")
@reviews_bp.get("/")
@role_required("Customer")
def index():
    user = _current_user()
    if user is None:
        abort(401)
    return render_template(
        "reviews/index.html",
        title="My reviews",
        reviews=_customer_reviews(user),
        products=_eligible_products(user),
        bookings=_eligible_services(user),
    )


@reviews_bp.route("/new", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"], key_func=_review_rate_key)
@role_required("Customer")
def new_review():
    user = _current_user()
    if user is None:
        abort(401)

    form = ReviewForm()

    if request.method == "GET":
        # Prefill the target from the query string when linked from a product
        # or completed order/booking page.
        prefill_product = request.args.get("product_id", "", type=str).strip()
        prefill_booking = request.args.get("booking_id", "", type=str).strip()
        if prefill_product and _is_uuid(prefill_product):
            if _existing_review_for_target(user, product_id=prefill_product):
                flash("You have already reviewed this product.")
                return redirect(url_for("reviews.index"))
            form.target_type.data = TARGET_PRODUCT
            form.product_id.data = prefill_product
        elif prefill_booking and _is_uuid(prefill_booking):
            if _existing_review_for_target(user, booking_id=prefill_booking):
                flash("You have already reviewed this service.")
                return redirect(url_for("reviews.index"))
            form.target_type.data = TARGET_SERVICE
            form.booking_id.data = prefill_booking
        return _render_form(user, form)

    # ---- POST -------------------------------------------------------------
    if not form.validate_on_submit():
        message = "Please provide a rating (1-5) and a review of at least 10 characters."
        if _wants_json_response():
            return jsonify(error=message, details=form.errors), 400
        return _render_form(user, form, status=400, error=message)

    target_type = (form.target_type.data or "").strip().lower()
    product_id = (form.product_id.data or "").strip()
    booking_id = (form.booking_id.data or "").strip()
    rating = form.rating.data
    body = (form.body.data or "").strip()

    review_product_id = None
    review_booking_id = None

    if target_type == TARGET_PRODUCT:
        if not _is_uuid(product_id):
            return _verification_failed(target_type, product_id, "Invalid product reference.")
        if not _has_completed_product_purchase(user, product_id):
            return _verification_failed(
                target_type,
                product_id,
                "You can only review a product you have purchased on a completed order.",
            )
        if _existing_review_for_target(user, product_id=product_id):
            return _duplicate_review_failed(target_type, product_id, "You have already reviewed this product.")
        review_product_id = product_id

    elif target_type == TARGET_SERVICE:
        if not _is_uuid(booking_id):
            return _verification_failed(target_type, booking_id, "Invalid service reference.")
        if _completed_booking_or_none(user, booking_id) is None:
            return _verification_failed(
                target_type,
                booking_id,
                "You can only review a service you have completed.",
            )
        if _existing_review_for_target(user, booking_id=booking_id):
            return _duplicate_review_failed(target_type, booking_id, "You have already reviewed this service.")
        review_booking_id = booking_id

    else:
        message = "Select a product or service to review."
        if _wants_json_response():
            return jsonify(error=message), 400
        return _render_form(user, form, status=400, error=message)

    # ---- Profanity handling ----------------------------------------------
    matched = find_profanity(body)
    if matched and get_profanity_mode() == MODE_REJECT:
        _audit(
            "review.rejected",
            "Review",
            None,
            {
                "reason": "profanity",
                "target_type": target_type,
                "product_id": review_product_id,
                "booking_id": review_booking_id,
                "matched_terms": matched,
            },
        )
        message = "Your review contains language that is not permitted."
        if _wants_json_response():
            return jsonify(error=message), 400
        return _render_form(user, form, status=400, error=message)

    status = Review.STATUS_FLAGGED if matched else Review.STATUS_APPROVED
    uploaded_file = request.files.get("image")
    image_path = None
    if uploaded_file and uploaded_file.filename:
        try:
            image_path = save_reencoded_image(uploaded_file, _review_upload_dir())
        except ValueError as exc:
            if _wants_json_response():
                return jsonify(error=str(exc)), 400
            return _render_form(user, form, status=400, error=str(exc))

    review = Review(
        customer_id=user.id,
        product_id=review_product_id,
        booking_id=review_booking_id,
        rating=rating,
        body=body,
        image_path=image_path,
        status=status,
        is_verified_purchase=True,
    )
    db.session.add(review)
    db.session.commit()

    _audit(
        "review.flagged" if matched else "review.created",
        "Review",
        review.id,
        {
            "target_type": target_type,
            "product_id": review_product_id,
            "booking_id": review_booking_id,
            "rating": rating,
            "status": status,
            "matched_terms": matched,
            "image_attached": image_path is not None,
        },
    )

    if _wants_json_response():
        return jsonify(id=review.id, status=review.status), 201

    if matched:
        flash("Thanks - your review was submitted and is awaiting moderation.")
    else:
        flash("Thanks - your review has been published.")
    return redirect(url_for("reviews.index"))


@reviews_bp.get("/<review_id>/image")
@role_required("Customer")
def review_image(review_id):
    user = _current_user()
    if user is None:
        abort(401)
    if not _is_uuid(review_id):
        abort(404)

    review = db.session.get(Review, review_id)
    if review is None or review.customer_id != user.id or not review.image_path:
        abort(404)

    return send_from_directory(_review_upload_dir(), review.image_path)


def _duplicate_review_failed(target_type: str, target_id: str, message: str):
    _audit(
        "review.denied",
        "Review",
        None,
        {
            "reason": "duplicate_review",
            "target_type": target_type,
            "target_id": target_id if _is_uuid(target_id) else None,
        },
    )
    if _wants_json_response():
        return jsonify(error=message), 409
    return _render_form(_current_user(), ReviewForm(), status=400, error=message)


def _verification_failed(target_type: str, target_id: str, message: str):
    """Audit and reject a non-verified-purchase attempt (server-side, 403)."""
    _audit(
        "review.denied",
        "Review",
        None,
        {
            "reason": "unverified_purchase",
            "target_type": target_type,
            "target_id": target_id if _is_uuid(target_id) else None,
        },
    )
    if _wants_json_response():
        return jsonify(error=message), 403
    abort(403, description=message)

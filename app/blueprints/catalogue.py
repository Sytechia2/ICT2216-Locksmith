import os
from uuid import UUID

from flask import Blueprint, abort, current_app, render_template, request, send_from_directory
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models.catalogue import Product
from ..models.review import Review

catalogue_bp = Blueprint("catalogue", __name__, url_prefix="/products")

_PAGE_SIZE = 6
_REVIEW_PREVIEW_LIMIT = 2


def _base_product_query():
    return select(Product).where(Product.is_active.is_(True))


def _approved_product_reviews(product_id: str):
    return db.session.scalars(
        select(Review)
        .options(selectinload(Review.customer))
        .where(
            Review.product_id == product_id,
            Review.status == Review.STATUS_APPROVED,
        )
        .order_by(Review.created_at.desc())
    ).all()


def _average_rating(reviews: list[Review]):
    if not reviews:
        return None
    return round(sum(review.rating for review in reviews) / len(reviews), 1)


@catalogue_bp.get("")
@catalogue_bp.get("/")
def index():
    search_term = request.args.get("q", "", type=str).strip()
    category = request.args.get("category", "", type=str).strip()
    in_stock = request.args.get("in_stock", "", type=str).strip().lower()
    page = request.args.get("page", 1, type=int)

    stmt = _base_product_query()

    if search_term:
        pattern = f"%{search_term}%"
        stmt = stmt.where(
            or_(
                Product.name.ilike(pattern),
                Product.description.ilike(pattern),
                Product.category.ilike(pattern),
            )
        )

    if category:
        stmt = stmt.where(Product.category == category)

    if in_stock == "1":
        stmt = stmt.where(Product.stock_quantity > 0)

    stmt = stmt.order_by(Product.name.asc())
    pagination = db.paginate(stmt, page=page, per_page=_PAGE_SIZE, error_out=False)

    categories = db.session.scalars(
        select(Product.category)
        .where(Product.is_active.is_(True))
        .distinct()
        .order_by(Product.category.asc())
    ).all()

    return render_template(
        "catalogue/index.html",
        title="Product Catalogue",
        products=pagination.items,
        pagination=pagination,
        search_term=search_term,
        selected_category=category,
        in_stock_only=in_stock == "1",
        categories=categories,
    )


@catalogue_bp.get("/<product_id>")
def detail(product_id: str):
    try:
        UUID(product_id)
    except ValueError:
        abort(404)

    product = db.session.scalar(
        _base_product_query().where(Product.id == product_id)
    )
    if product is None:
        abort(404)

    related_products = db.session.scalars(
        _base_product_query()
        .where(
            Product.category == product.category,
            Product.id != product.id,
        )
        .order_by(Product.name.asc())
        .limit(4)
    ).all()
    approved_reviews = _approved_product_reviews(product.id)

    return render_template(
        "catalogue/detail.html",
        title=product.name,
        product=product,
        related_products=related_products,
        review_preview=approved_reviews[:_REVIEW_PREVIEW_LIMIT],
        approved_reviews=approved_reviews,
        average_rating=_average_rating(approved_reviews),
        approved_review_count=len(approved_reviews),
    )


@catalogue_bp.get("/reviews/<review_id>/image")
def review_image(review_id: str):
    try:
        UUID(review_id)
    except ValueError:
        abort(404)

    review = db.session.get(Review, review_id)
    if (
        review is None
        or review.product_id is None
        or review.status != Review.STATUS_APPROVED
        or not review.image_path
    ):
        abort(404)

    return send_from_directory(
        os.path.join(current_app.instance_path, "review_uploads"),
        review.image_path,
    )

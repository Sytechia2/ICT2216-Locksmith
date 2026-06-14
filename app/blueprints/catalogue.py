from uuid import UUID

from flask import Blueprint, abort, render_template, request
from sqlalchemy import or_, select

from ..extensions import db
from ..models.catalogue import Product

catalogue_bp = Blueprint("catalogue", __name__, url_prefix="/products")

_PAGE_SIZE = 6


def _base_product_query():
    return select(Product).where(Product.is_active.is_(True))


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

    return render_template(
        "catalogue/detail.html",
        title=product.name,
        product=product,
        related_products=related_products,
    )

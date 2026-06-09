from uuid import UUID

from flask import Blueprint, abort, render_template, session
from sqlalchemy import select

from ..extensions import db
from ..models import Order
from ..models.user import User
from ..security.decorators import login_required

commerce_bp = Blueprint("commerce", __name__)


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


@commerce_bp.get("/commerce")
@commerce_bp.get("/commerce/")
@commerce_bp.get("/orders")
@commerce_bp.get("/orders/")
@login_required
def index():
    user = _current_user()
    if not user:
        abort(401)

    orders = db.session.scalars(
        select(Order)
        .where(Order.customer_id == user.id)
        .order_by(Order.created_at.desc())
    ).all()

    return render_template("orders/list.html", title="Order History", orders=orders)


@commerce_bp.get("/orders/<order_id>")
@login_required
def detail(order_id: str):
    user = _current_user()
    if not user:
        abort(401)

    try:
        UUID(order_id)
    except ValueError:
        abort(404)

    order = db.session.scalar(
        select(Order).where(
            Order.id == order_id,
            Order.customer_id == user.id,
        )
    )
    if order is None:
        abort(404)

    return render_template("orders/detail.html", title=f"Order {order.id}", order=order)

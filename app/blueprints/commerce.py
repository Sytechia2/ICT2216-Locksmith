from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import select, text

from ..extensions import db
from ..models import InventoryMovement, Order, OrderItem, Product, Booking
from ..models.user import User
from ..security.decorators import login_required
from ..services import audit_log
from app.blueprints.service import activate_emergency_booking

commerce_bp = Blueprint("commerce", __name__)
_CART_SESSION_KEY = "cart"

@commerce_bp.before_app_request
def ensure_booking_order_column():
    """Safely injects the order_id column for emergency tracking without requiring a full DB rebuild."""
    try:
        db.session.execute(text("ALTER TABLE bookings ADD COLUMN order_id VARCHAR(36);"))
        db.session.commit()
    except Exception:
        db.session.rollback()


def _wants_json_response():
    return request.is_json or request.accept_mimetypes.best == "application/json"


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _get_cart():
    cart = session.get(_CART_SESSION_KEY)
    if not isinstance(cart, dict):
        cart = {}
        session[_CART_SESSION_KEY] = cart
    return cart


def _save_cart(cart):
    session[_CART_SESSION_KEY] = cart
    session.modified = True


def _load_cart_items():
    cart = _get_cart()
    product_ids = []
    quantities = {}
    for product_id, quantity in cart.items():
        try:
            UUID(product_id)
        except ValueError:
            continue
        try:
            parsed_quantity = int(quantity)
        except (TypeError, ValueError):
            continue
        if parsed_quantity <= 0:
            continue
        product_ids.append(product_id)
        quantities[product_id] = parsed_quantity

    cart_items = []
    total = Decimal("0.00")

    # 1. Load standard catalogue hardware items from database
    if product_ids:
        products = db.session.scalars(
            select(Product)
            .where(
                Product.id.in_(product_ids),
                Product.is_active.is_(True),
            )
            .order_by(Product.name.asc())
        ).all()

        for product in products:
            quantity = quantities.get(product.id)
            if quantity is None:
                continue
            line_total = Decimal(product.price) * quantity
            total += line_total
            cart_items.append(
                {
                    "product": product,
                    "quantity": quantity,
                    "line_total": line_total,
                }
            )

    # 2. Dynamically load ALL unique pending emergency bookings for this authenticated session user
    user = _current_user()
    if user:
        pending_emergencies = db.session.scalars(
            select(Booking)
            .where(
                Booking.customer_id == user.id,
                Booking.status == "pending_payment",
                Booking.service_type == "Emergency Lockout"
            )
            .order_by(Booking.created_at.asc())
        ).all()

        for booking in pending_emergencies:
            class VirtualEmergencyProduct:
                def __init__(self, b):
                    self.id = f"emergency_{b.id}"  # Unique descriptor key pairing
                    self.name = "Emergency Priority Dispatch Fee"
                    self.description = f"Location: {b.customer_address} | Spec: {b.lock_specification or 'Not Provided'}"
                    self.price = Decimal("5.00")
                    self.stock_quantity = 1  # Native interface lock
                    self.is_active = True

            virtual_product = VirtualEmergencyProduct(booking)
            line_total = Decimal("5.00")
            total += line_total
            cart_items.append(
                {
                    "product": virtual_product,
                    "quantity": 1,
                    "line_total": line_total,
                }
            )

    return cart_items, total


def _clear_cart():
    session.pop(_CART_SESSION_KEY, None)
    session.modified = True


def _cart_response(status_code=200):
    cart_items, total = _load_cart_items()
    has_emergency_items = any(item["product"].id.startswith("emergency_") for item in cart_items)
    user = _current_user()
    payload = {
        "items": [
            {
                "product_id": item["product"].id,
                "name": item["product"].name,
                "description": getattr(item["product"], "description", ""),
                "quantity": item["quantity"],
                "unit_price": f"{Decimal(item['product'].price):.2f}",
                "line_total": f"{item['line_total']:.2f}",
                "stock_quantity": item["product"].stock_quantity,
            }
            for item in cart_items
        ],
        "total_amount": f"{total:.2f}",
    }
    if _wants_json_response():
        return jsonify(payload), status_code

    return (
        render_template(
            "orders/cart.html",
            title="Shopping Cart",
            cart_items=cart_items,
            total_amount=total,
            default_shipping_address=(user.address or "") if user else "",
            has_emergency_items=has_emergency_items,
        ),
        status_code,
    )


def _parse_quantity(value):
    try:
        quantity = int(value)
    except (TypeError, ValueError):
        return None
    return quantity if quantity > 0 else None


def _parse_product_id(product_id: str):
    try:
        UUID(product_id)
    except ValueError:
        abort(404)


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

    emergencies = db.session.scalars(
        select(Booking).where(Booking.order_id == order.id)
    ).all()

    return render_template("orders/detail.html", title=f"Order {order.id}", order=order, emergencies=emergencies)


@commerce_bp.get("/cart")
@commerce_bp.get("/cart/")
@login_required
def cart():
    return _cart_response()


@commerce_bp.post("/cart/items/<product_id>")
@login_required
def add_to_cart(product_id: str):
    if product_id.startswith("emergency_"):
        if _wants_json_response():
            return jsonify({"error": "Additional emergency requests must be submitted through the service portal."}), 400
        flash("Additional emergency requests must be submitted through the service portal.")
        return redirect(url_for("service.index"))

    _parse_product_id(product_id)
    payload = request.get_json(silent=True) or request.form
    quantity = _parse_quantity(payload.get("quantity", 1))
    if quantity is None:
        if _wants_json_response():
            return jsonify({"error": "Quantity must be a positive integer"}), 400
        flash("Quantity must be a positive integer.")
        return redirect(url_for("catalogue.detail", product_id=product_id))

    product = db.session.get(Product, product_id)
    if product is None or not product.is_active:
        abort(404)
    if product.stock_quantity < quantity:
        if _wants_json_response():
            return jsonify({"error": "Requested quantity exceeds available stock"}), 400
        flash("Requested quantity exceeds available stock.")
        return redirect(url_for("catalogue.detail", product_id=product_id))

    cart = _get_cart()
    updated_quantity = quantity + int(cart.get(product_id, 0))
    if updated_quantity > product.stock_quantity:
        if _wants_json_response():
            return jsonify({"error": "Requested quantity exceeds available stock"}), 400
        flash("Requested quantity exceeds available stock.")
        return redirect(url_for("catalogue.detail", product_id=product_id))

    cart[product_id] = updated_quantity
    _save_cart(cart)

    if _wants_json_response():
        return _cart_response(200)

    flash(f"Added {product.name} to your cart.")
    return redirect(url_for("commerce.cart"))


@commerce_bp.post("/cart/items/<product_id>/update")
@login_required
def update_cart_item(product_id: str):
    if product_id.startswith("emergency_"):
        if _wants_json_response():
            return jsonify({"error": "Quantity settings for emergency dispatches cannot be altered."}), 400
        flash("Quantity settings for emergency dispatches cannot be altered.")
        return redirect(url_for("commerce.cart"))

    _parse_product_id(product_id)
    payload = request.get_json(silent=True) or request.form
    quantity = _parse_quantity(payload.get("quantity"))
    if quantity is None:
        if _wants_json_response():
            return jsonify({"error": "Quantity must be a positive integer"}), 400
        flash("Quantity must be a positive integer.")
        return redirect(url_for("commerce.cart"))

    product = db.session.get(Product, product_id)
    if product is None or not product.is_active:
        abort(404)
    if quantity > product.stock_quantity:
        if _wants_json_response():
            return jsonify({"error": "Requested quantity exceeds available stock"}), 400
        flash("Requested quantity exceeds available stock.")
        return redirect(url_for("commerce.cart"))

    cart = _get_cart()
    if product_id not in cart:
        abort(404)
    cart[product_id] = quantity
    _save_cart(cart)

    if _wants_json_response():
        return _cart_response(200)

    flash("Cart updated.")
    return redirect(url_for("commerce.cart"))


@commerce_bp.post("/cart/items/<product_id>/remove")
@login_required
def remove_cart_item(product_id: str):
    if product_id.startswith("emergency_"):
        try:
            target_booking_id = product_id.replace("emergency_", "")
            UUID(target_booking_id)
        except ValueError:
            abort(404)

        booking = db.session.get(Booking, target_booking_id)
        user = _current_user()
        
        # Security Boundary: Only allow removal if it matches the current user's session
        if booking and user and booking.customer_id == user.id and booking.status == "pending_payment":
            booking.status = "cancelled"
            booking.cancelled_at = datetime.now(timezone.utc)
            db.session.commit()

        if _wants_json_response():
            return _cart_response(200)
        flash("Emergency dispatch request removed.")
        return redirect(url_for("commerce.cart"))

    _parse_product_id(product_id)
    cart = _get_cart()
    cart.pop(product_id, None)
    _save_cart(cart)

    if _wants_json_response():
        return _cart_response(200)

    flash("Item removed from cart.")
    return redirect(url_for("commerce.cart"))


@commerce_bp.post("/checkout")
@login_required
def checkout():
    user = _current_user()
    if not user:
        abort(401)

    payload = request.get_json(silent=True) or request.form
    shipping_address = (payload.get("shipping_address") or user.address or "").strip()
    if not shipping_address:
        if _wants_json_response():
            return jsonify({"error": "Shipping address is required"}), 400
        flash("Shipping address is required.")
        return redirect(url_for("commerce.cart"))

    cart_items, total = _load_cart_items()
    if not cart_items:
        if _wants_json_response():
            return jsonify({"error": "Cart is empty"}), 400
        flash("Your cart is empty.")
        return redirect(url_for("commerce.cart"))

    for item in cart_items:
        product = item["product"]
        quantity = item["quantity"]
        if product.id.startswith("emergency_"):
            continue
        if product.stock_quantity < quantity:
            if _wants_json_response():
                return jsonify({"error": f"Insufficient stock for {product.name}"}), 400
            flash(f"Insufficient stock for {product.name}.")
            return redirect(url_for("commerce.cart"))

    order = Order(
        customer_id=user.id,
        status="paid",
        shipping_address=shipping_address,
        total_amount=total,
    )
    db.session.add(order)
    db.session.flush()

    for item in cart_items:
        product = item["product"]
        quantity = item["quantity"]
        if product.id.startswith("emergency_"):
            continue
            
        product.stock_quantity -= quantity
        db.session.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=quantity,
                unit_price=product.price,
            )
        )
        db.session.add(
            InventoryMovement(
                product_id=product.id,
                quantity_delta=-quantity,
                reason="order_checkout",
                actor_id=user.id,
                notes=f"Checkout order {order.id}",
            )
        )

    db.session.commit()

    # Financial Trigger Gate: Fetch and activate ALL outstanding emergency entries for this specific user
    pending_emergencies = db.session.scalars(
        select(Booking)
        .where(
            Booking.customer_id == user.id,
            Booking.status == "pending_payment",
            Booking.service_type == "Emergency Lockout"
        )
    ).all()

    for emergency_booking in pending_emergencies:
        emergency_booking.order_id = order.id
        activate_emergency_booking(emergency_booking.id)

    _clear_cart()

    audit_details = {
        "item_count": sum(item["quantity"] for item in cart_items),
        "total_amount": f"{Decimal(order.total_amount):.2f}",
    }
    
    product_ids = [item["product"].id for item in cart_items if not item["product"].id.startswith("emergency_")]
    if product_ids:
        audit_details["product_ids"] = product_ids
        
    emergency_ids = [item["product"].id.replace("emergency_", "") for item in cart_items if item["product"].id.startswith("emergency_")]
    if emergency_ids:
        audit_details["emergency_booking_ids"] = emergency_ids

    audit_log(
        actor_id=user.id,
        action="ORDER_CREATED",
        target_type="order",
        target_id=order.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details=audit_details,
    )

    return_payload = {
        "order_id": order.id,
        "status": order.status,
        "total_amount": f"{Decimal(order.total_amount):.2f}",
    }
    if _wants_json_response():
        return jsonify(return_payload), 201

    flash("Checkout completed successfully.")
    return redirect(url_for("commerce.detail", order_id=order.id))

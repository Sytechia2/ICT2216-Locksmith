import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

import pyotp
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from ..controllers.auth_controller import _issue_invite
from ..extensions import db, limiter
from ..forms import AdminRoleForm, AdminTotpForm, ProductAdminForm, ServiceOfferingAdminForm, StaffInviteForm
from ..models import InventoryMovement, InventoryRequest, Product, Review, ServiceOffering
from ..models.service import Booking, Job
from ..models.user import User
from ..security.decorators import role_required
from ..services import audit_log

STAFF_ROLES = {"Technician", "Admin"}

# Sensitive admin actions require step-up TOTP. Rate-limit them to blunt
# brute-forcing of the 6-digit re-auth code (the limiter has no global default).
_SENSITIVE_LIMIT = "10 per 15 minutes"

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return slug or "item"


def _unique_slug(model, preferred_slug: str, existing_id: str | None = None) -> str:
    base_slug = _slugify(preferred_slug)
    slug = base_slug
    suffix = 2
    while True:
        existing = db.session.scalar(select(model).where(model.slug == slug))
        if existing is None or existing.id == existing_id:
            return slug
        slug = f"{base_slug}-{suffix}"
        suffix += 1


def _current_admin() -> User | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def _consume_totp_counter(totp: "pyotp.TOTP", token: str) -> int | None:
    """Return the time-step counter the token matches within the ±1 window.

    Prefers the newest matching step. Returns None if the token matches no step.
    """
    now = datetime.now(timezone.utc)
    for offset in (1, 0, -1):
        at = now + timedelta(seconds=offset * totp.interval)
        if totp.at(at) == token:
            return totp.timecode(at)
    return None


def _verify_admin_totp(action: str, target_type: str, target_id: str | None) -> bool:
    admin = _current_admin()
    token = request.form.get("token", "", type=str).strip()

    if admin and admin.totp_enabled and admin.totp_secret and token:
        totp = pyotp.TOTP(admin.totp_secret)
        if totp.verify(token, valid_window=1):
            counter = _consume_totp_counter(totp, token)
            # Single use: reject a code whose step was already consumed, so an
            # intercepted/reused code cannot authorise a second action.
            if counter is not None and (
                admin.last_totp_counter is None or counter > admin.last_totp_counter
            ):
                admin.last_totp_counter = counter
                db.session.commit()
                return True

    audit_log(
        actor_id=session.get("user_id"),
        action=f"{action}.reauth_failed",
        target_type=target_type,
        target_id=target_id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"reason": "invalid_totp"},
    )
    flash("Enter a valid authentication code to continue.")
    return False


def _audit_admin_action(action: str, target_type: str, target_id: str | None, details: dict):
    return audit_log(
        actor_id=session.get("user_id"),
        action=action,
        target_type=target_type,
        target_id=target_id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details=details,
    )


def _get_user_or_404(user_id: str) -> User:
    if not _is_uuid(user_id):
        abort(404)
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    return user


def _get_product_or_404(product_id: str) -> Product:
    if not _is_uuid(product_id):
        abort(404)
    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)
    return product


def _get_service_or_404(service_id: str) -> ServiceOffering:
    if not _is_uuid(service_id):
        abort(404)
    service = db.session.get(ServiceOffering, service_id)
    if service is None:
        abort(404)
    return service


def _account_redirect(user: User):
    """Send suspend/reactivate actions back to the page they came from."""
    return redirect(url_for("admin.staff" if user.is_staff else "admin.customers"))


# --- Customer management (self-registered, non-staff accounts) ----------------

@admin_bp.get("/customers")
@role_required("Admin")
def customers():
    customers = db.session.scalars(
        select(User)
        .where(User.is_staff.is_(False))
        .order_by(User.created_at.desc(), User.username.asc())
    ).all()
    return render_template(
        "admin/customers.html",
        title="Customer Management",
        customers=customers,
        totp_form=AdminTotpForm(),
    )


# --- Staff management (provisioned Technician/Admin accounts) -----------------

@admin_bp.get("/staff")
@role_required("Admin")
def staff():
    staff = db.session.scalars(
        select(User)
        .where(User.is_staff.is_(True))
        .order_by(User.role.asc(), User.username.asc())
    ).all()
    return render_template(
        "admin/staff.html",
        title="Staff Management",
        staff=staff,
        invite_form=StaffInviteForm(),
        role_form=AdminRoleForm(),
        totp_form=AdminTotpForm(),
    )


@admin_bp.post("/staff/new")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def create_staff():
    form = StaffInviteForm()
    if not form.validate_on_submit():
        for field_errors in form.errors.values():
            for message in field_errors:
                flash(message)
        return redirect(url_for("admin.staff"))

    role = form.role.data
    if role not in STAFF_ROLES:
        abort(400)
    if not _verify_admin_totp("admin.staff_invited", "User", None):
        return redirect(url_for("admin.staff"))

    username = form.username.data.strip()
    email = form.email.data.strip().lower()
    existing = db.session.scalar(
        select(User).where((User.email == email) | (User.username == username))
    )
    if existing is not None:
        flash("A user with that username or email already exists.")
        return redirect(url_for("admin.staff"))

    user = User(
        username=username,
        email=email,
        role=role,
        is_staff=True,
        is_verified=False,
        is_active=True,
        totp_enabled=False,
    )
    db.session.add(user)
    db.session.commit()
    _issue_invite(user)
    _audit_admin_action(
        "admin.staff_invited",
        "User",
        user.id,
        {"username": user.username, "email": user.email, "role": user.role},
    )
    flash(f"Invite sent to {user.email} for a {role} account.")
    return redirect(url_for("admin.staff"))


@admin_bp.post("/staff/<user_id>/role")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def change_staff_role(user_id):
    user = _get_user_or_404(user_id)
    if not user.is_staff:
        abort(404)
    new_role = request.form.get("role", "", type=str).strip()
    if new_role not in STAFF_ROLES:
        abort(400)
    if user.id == session.get("user_id") and new_role != "Admin":
        flash("You cannot remove your own admin role.")
        return redirect(url_for("admin.staff"))
    if not _verify_admin_totp("admin.staff_role_changed", "User", user.id):
        return redirect(url_for("admin.staff"))
    if user.role == new_role:
        flash("Role is unchanged.")
        return redirect(url_for("admin.staff"))

    old_role = user.role
    user.role = new_role
    user.session_version += 1
    db.session.commit()
    _audit_admin_action(
        "admin.staff_role_changed",
        "User",
        user.id,
        {"username": user.username, "old_role": old_role, "new_role": new_role},
    )
    flash(f"{user.username}'s role was changed to {new_role}.")
    return redirect(url_for("admin.staff"))


# --- Suspend / reactivate (shared by both customer and staff pages) -----------

@admin_bp.post("/users/<user_id>/suspend")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def suspend_user(user_id):
    user = _get_user_or_404(user_id)
    if user.id == session.get("user_id"):
        flash("You cannot suspend your own admin account.")
        return _account_redirect(user)
    if not _verify_admin_totp("admin.user_suspended", "User", user.id):
        return _account_redirect(user)
    if not user.is_active:
        flash("User is already suspended.")
        return _account_redirect(user)

    user.is_active = False
    user.suspended_at = datetime.now(timezone.utc)
    user.session_version += 1
    db.session.commit()
    _audit_admin_action(
        "admin.user_suspended",
        "User",
        user.id,
        {"username": user.username, "role": user.role},
    )
    flash(f"{user.username} has been suspended.")
    return _account_redirect(user)


@admin_bp.post("/users/<user_id>/reactivate")
@role_required("Admin")
def reactivate_user(user_id):
    user = _get_user_or_404(user_id)
    if user.is_active:
        flash("User is already active.")
        return _account_redirect(user)

    user.is_active = True
    user.suspended_at = None
    user.session_version += 1
    db.session.commit()
    _audit_admin_action(
        "admin.user_reactivated",
        "User",
        user.id,
        {"username": user.username, "role": user.role},
    )
    flash(f"{user.username} has been reactivated.")
    return _account_redirect(user)


@admin_bp.get("/products")
@role_required("Admin")
def products():
    products = db.session.scalars(select(Product).order_by(Product.category.asc(), Product.name.asc())).all()
    return render_template("admin/products.html", title="Product Management", products=products)


@admin_bp.route("/products/new", methods=["GET", "POST"])
@role_required("Admin")
def create_product():
    form = ProductAdminForm()
    form.is_active.data = True if request.method == "GET" else form.is_active.data
    if form.validate_on_submit():
        product = Product(
            name=form.name.data.strip(),
            slug=_unique_slug(Product, form.slug.data or form.name.data),
            category=form.category.data.strip(),
            description=(form.description.data or "").strip() or None,
            image_path=(form.image_path.data or "").strip() or None,
            price=form.price.data,
            stock_quantity=form.stock_quantity.data,
            is_active=bool(form.is_active.data),
        )
        db.session.add(product)
        db.session.commit()
        _audit_admin_action(
            "admin.product_created",
            "Product",
            product.id,
            {"name": product.name, "slug": product.slug, "is_active": product.is_active},
        )
        flash("Product created.")
        return redirect(url_for("admin.products"))
    return render_template("admin/product_form.html", title="New Product", form=form, product=None)


@admin_bp.route("/products/<product_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def edit_product(product_id):
    product = _get_product_or_404(product_id)
    form = ProductAdminForm(obj=product)
    if form.validate_on_submit():
        before = {
            "name": product.name,
            "slug": product.slug,
            "category": product.category,
            "price": f"{Decimal(product.price):.2f}",
            "stock_quantity": product.stock_quantity,
            "is_active": product.is_active,
        }
        product.name = form.name.data.strip()
        product.slug = _unique_slug(Product, form.slug.data or form.name.data, existing_id=product.id)
        product.category = form.category.data.strip()
        product.description = (form.description.data or "").strip() or None
        product.image_path = (form.image_path.data or "").strip() or None
        product.price = form.price.data
        product.stock_quantity = form.stock_quantity.data
        product.is_active = bool(form.is_active.data)
        db.session.commit()
        _audit_admin_action(
            "admin.product_updated",
            "Product",
            product.id,
            {
                "before": before,
                "after": {
                    "name": product.name,
                    "slug": product.slug,
                    "category": product.category,
                    "price": f"{Decimal(product.price):.2f}",
                    "stock_quantity": product.stock_quantity,
                    "is_active": product.is_active,
                },
            },
        )
        flash("Product updated.")
        return redirect(url_for("admin.products"))
    return render_template("admin/product_form.html", title="Edit Product", form=form, product=product)


@admin_bp.post("/products/<product_id>/deactivate")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def deactivate_product(product_id):
    product = _get_product_or_404(product_id)
    if not _verify_admin_totp("admin.product_deactivated", "Product", product.id):
        return redirect(url_for("admin.products"))
    product.is_active = False
    db.session.commit()
    _audit_admin_action(
        "admin.product_deactivated",
        "Product",
        product.id,
        {"name": product.name, "slug": product.slug},
    )
    flash("Product deactivated.")
    return redirect(url_for("admin.products"))


@admin_bp.post("/products/<product_id>/reactivate")
@role_required("Admin")
def reactivate_product(product_id):
    product = _get_product_or_404(product_id)
    product.is_active = True
    db.session.commit()
    _audit_admin_action(
        "admin.product_reactivated",
        "Product",
        product.id,
        {"name": product.name, "slug": product.slug},
    )
    flash("Product reactivated.")
    return redirect(url_for("admin.products"))


@admin_bp.get("/services")
@role_required("Admin")
def services():
    services = db.session.scalars(select(ServiceOffering).order_by(ServiceOffering.name.asc())).all()
    return render_template("admin/services.html", title="Service Management", services=services)


@admin_bp.route("/services/new", methods=["GET", "POST"])
@role_required("Admin")
def create_service():
    form = ServiceOfferingAdminForm()
    form.is_active.data = True if request.method == "GET" else form.is_active.data
    if form.validate_on_submit():
        service = ServiceOffering(
            name=form.name.data.strip(),
            slug=_unique_slug(ServiceOffering, form.slug.data or form.name.data),
            description=(form.description.data or "").strip() or None,
            base_price=form.base_price.data,
            is_active=bool(form.is_active.data),
        )
        db.session.add(service)
        db.session.commit()
        _audit_admin_action(
            "admin.service_created",
            "ServiceOffering",
            service.id,
            {"name": service.name, "slug": service.slug, "is_active": service.is_active},
        )
        flash("Service created.")
        return redirect(url_for("admin.services"))
    return render_template("admin/service_form.html", title="New Service", form=form, service=None)


@admin_bp.route("/services/<service_id>/edit", methods=["GET", "POST"])
@role_required("Admin")
def edit_service(service_id):
    service = _get_service_or_404(service_id)
    form = ServiceOfferingAdminForm(obj=service)
    if form.validate_on_submit():
        before = {
            "name": service.name,
            "slug": service.slug,
            "base_price": f"{Decimal(service.base_price):.2f}" if service.base_price is not None else None,
            "is_active": service.is_active,
        }
        service.name = form.name.data.strip()
        service.slug = _unique_slug(ServiceOffering, form.slug.data or form.name.data, existing_id=service.id)
        service.description = (form.description.data or "").strip() or None
        service.base_price = form.base_price.data
        service.is_active = bool(form.is_active.data)
        db.session.commit()
        _audit_admin_action(
            "admin.service_updated",
            "ServiceOffering",
            service.id,
            {
                "before": before,
                "after": {
                    "name": service.name,
                    "slug": service.slug,
                    "base_price": f"{Decimal(service.base_price):.2f}" if service.base_price is not None else None,
                    "is_active": service.is_active,
                },
            },
        )
        flash("Service updated.")
        return redirect(url_for("admin.services"))
    return render_template("admin/service_form.html", title="Edit Service", form=form, service=service)


@admin_bp.post("/services/<service_id>/deactivate")
@role_required("Admin")
@limiter.limit(_SENSITIVE_LIMIT, methods=["POST"])
def deactivate_service(service_id):
    service = _get_service_or_404(service_id)
    if not _verify_admin_totp("admin.service_deactivated", "ServiceOffering", service.id):
        return redirect(url_for("admin.services"))
    service.is_active = False
    db.session.commit()
    _audit_admin_action(
        "admin.service_deactivated",
        "ServiceOffering",
        service.id,
        {"name": service.name, "slug": service.slug},
    )
    flash("Service deactivated.")
    return redirect(url_for("admin.services"))


@admin_bp.post("/services/<service_id>/reactivate")
@role_required("Admin")
def reactivate_service(service_id):
    service = _get_service_or_404(service_id)
    service.is_active = True
    db.session.commit()
    _audit_admin_action(
        "admin.service_reactivated",
        "ServiceOffering",
        service.id,
        {"name": service.name, "slug": service.slug},
    )
    flash("Service reactivated.")
    return redirect(url_for("admin.services"))


@admin_bp.get("/bookings")
@role_required("Admin")
def pending_bookings():
    bookings = (
        Booking.query
        .filter_by(status="pending")
        .order_by(Booking.scheduled_at.asc())
        .all()
    )
    active_bookings = (
        Booking.query
        .join(Booking.job)
        .filter(Job.status.in_(("assigned", "in_progress")))
        .order_by(Booking.scheduled_at.asc())
        .all()
    )
    technicians = (
        User.query
        .filter_by(role="Technician", is_active=True)
        .order_by(User.username.asc())
        .all()
    )
    return render_template(
        "admin/bookings.html",
        title="Assign Jobs",
        bookings=bookings,
        active_bookings=active_bookings,
        technicians=technicians,
    )


@admin_bp.post("/bookings/<booking_id>/assign")
@role_required("Admin")
def assign_booking(booking_id):
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.status != "pending":
        abort(404)

    technician_id = request.form.get("technician_id", "").strip()
    if not technician_id:
        flash("Please select a technician.")
        return redirect(url_for("admin.pending_bookings"))

    technician = db.session.get(User, technician_id)
    if technician is None or technician.role != "Technician":
        abort(400)

    booking.status = "confirmed"
    job = Job(
        booking_id=booking.id,
        technician_id=technician.id,
        status="assigned",
    )
    db.session.add(job)
    db.session.commit()

    flash(f"Booking assigned to {technician.username}.")
    return redirect(url_for("admin.pending_bookings"))


@admin_bp.post("/bookings/<booking_id>/reassign")
@role_required("Admin")
def reassign_booking(booking_id):
    """W7-06: manually move an already-assigned job to a different technician,
    overriding the auto-allocation (W6-04). Changing the existing job's
    technician_id immediately revokes the previous technician's address access
    via the W6-07 gate and grants it to the new one. Logged (SR-16)."""
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.job is None:
        abort(404)

    job = booking.job
    if job.status not in ("assigned", "in_progress"):
        flash("Only active jobs can be reassigned.")
        return redirect(url_for("admin.pending_bookings"))

    new_technician_id = request.form.get("technician_id", "").strip()
    if not new_technician_id:
        flash("Please select a technician.")
        return redirect(url_for("admin.pending_bookings"))

    new_technician = db.session.get(User, new_technician_id)
    if new_technician is None or new_technician.role != "Technician" or not new_technician.is_active:
        abort(400)

    previous_technician_id = job.technician_id
    if previous_technician_id == new_technician.id:
        flash(f"Job is already assigned to {new_technician.username}.")
        return redirect(url_for("admin.pending_bookings"))

    # Reassign the EXISTING job (don't create a new one). Reset to 'assigned' so
    # the new technician re-accepts; clear progress timestamps.
    job.technician_id = new_technician.id
    job.status = "assigned"
    job.started_at = None
    job.completed_at = None

    # W7-06 / SR-16: every reassignment is a privileged decision and is logged.
    # audit_log commits the session, persisting the reassignment atomically.
    audit_log(
        actor_id=session["user_id"],
        action="BOOKING_REASSIGNED",
        target_type="job",
        target_id=job.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "booking_id": booking.id,
            "previous_technician_id": previous_technician_id,
            "new_technician_id": new_technician.id,
        },
    )

    flash(f"Job reassigned to {new_technician.username}. Previous technician's access revoked.")
    return redirect(url_for("admin.pending_bookings"))


@admin_bp.get("/inventory")
@role_required("Admin")
def inventory():
    products = db.session.scalars(
        select(Product).order_by(Product.category.asc(), Product.name.asc())
    ).all()
    pending_requests = db.session.scalars(
        select(InventoryRequest)
        .where(InventoryRequest.status == "pending")
        .order_by(InventoryRequest.created_at.asc())
    ).all()
    recent_movements = db.session.scalars(
        select(InventoryMovement)
        .order_by(InventoryMovement.created_at.desc())
        .limit(10)
    ).all()

    return render_template(
        "admin/inventory.html",
        title="Inventory",
        products=products,
        pending_requests=pending_requests,
        recent_movements=recent_movements,
    )


@admin_bp.post("/inventory/<product_id>/adjust")
@role_required("Admin")
def adjust_inventory(product_id):
    try:
        UUID(product_id)
    except ValueError:
        abort(404)

    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)

    try:
        quantity_delta = int(request.form.get("quantity_delta", "0"))
    except ValueError:
        quantity_delta = 0

    notes = request.form.get("notes", "", type=str).strip()
    if quantity_delta == 0:
        flash("Enter a non-zero stock adjustment.")
        return redirect(url_for("admin.inventory"))
    if not notes:
        flash("A reason is required for inventory adjustments.")
        return redirect(url_for("admin.inventory"))
    if product.stock_quantity + quantity_delta < 0:
        flash("Stock adjustment cannot reduce inventory below zero.")
        return redirect(url_for("admin.inventory"))

    product.stock_quantity += quantity_delta
    movement = InventoryMovement(
        product_id=product.id,
        quantity_delta=quantity_delta,
        reason="admin_adjustment",
        actor_id=session["user_id"],
        notes=notes,
    )
    db.session.add(movement)
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.stock_adjusted",
        target_type="Product",
        target_id=product.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "product_id": product.id,
            "quantity_delta": quantity_delta,
            "stock_quantity": product.stock_quantity,
            "reason": notes,
        },
    )
    flash(f"Updated stock for {product.name}.")
    return redirect(url_for("admin.inventory"))


@admin_bp.post("/inventory/bulk-adjust")
@role_required("Admin")
def bulk_adjust_inventory():
    products = db.session.scalars(
        select(Product).order_by(Product.category.asc(), Product.name.asc())
    ).all()
    adjustments = []

    for product in products:
        raw_delta = request.form.get(f"quantity_delta_{product.id}", "").strip()
        if not raw_delta:
            continue

        try:
            quantity_delta = int(raw_delta)
        except ValueError:
            flash("Stock adjustments must be whole numbers.")
            return redirect(url_for("admin.inventory"))

        if quantity_delta == 0:
            continue

        notes = request.form.get(f"notes_{product.id}", "", type=str).strip()
        if not notes:
            flash(f"A reason is required for {product.name}.")
            return redirect(url_for("admin.inventory"))
        if product.stock_quantity + quantity_delta < 0:
            flash(f"Stock adjustment cannot reduce {product.name} below zero.")
            return redirect(url_for("admin.inventory"))

        adjustments.append((product, quantity_delta, notes))

    if not adjustments:
        flash("Enter at least one non-zero stock adjustment.")
        return redirect(url_for("admin.inventory"))

    for product, quantity_delta, notes in adjustments:
        product.stock_quantity += quantity_delta
        db.session.add(
            InventoryMovement(
                product_id=product.id,
                quantity_delta=quantity_delta,
                reason="admin_adjustment",
                actor_id=session["user_id"],
                notes=notes,
            )
        )
    db.session.commit()

    for product, quantity_delta, notes in adjustments:
        audit_log(
            actor_id=session["user_id"],
            action="inventory.stock_adjusted",
            target_type="Product",
            target_id=product.id,
            source_ip=request.remote_addr,
            user_agent=request.headers.get("User-Agent"),
            details={
                "product_id": product.id,
                "quantity_delta": quantity_delta,
                "stock_quantity": product.stock_quantity,
                "reason": notes,
            },
        )

    flash(f"Updated {len(adjustments)} inventory item(s).")
    return redirect(url_for("admin.inventory"))


@admin_bp.post("/inventory/requests/<request_id>/fulfil")
@role_required("Admin")
def fulfil_inventory_request(request_id):
    inventory_request = _get_inventory_request_or_404(request_id)
    if inventory_request.status != "pending":
        abort(400)

    products_by_id = {}
    for item in inventory_request.items:
        product = db.session.scalar(
            select(Product)
            .where(Product.id == item.product_id)
            .with_for_update()
        )
        if product is None or product.stock_quantity < item.quantity_requested:
            flash(f"Insufficient stock to fulfil {item.product.name}.")
            return redirect(url_for("admin.inventory"))
        products_by_id[product.id] = product

    now = datetime.now(timezone.utc)
    for item in inventory_request.items:
        product = products_by_id[item.product_id]
        product.stock_quantity -= item.quantity_requested
        item.quantity_fulfilled = item.quantity_requested
        db.session.add(
            InventoryMovement(
                product_id=product.id,
                quantity_delta=-item.quantity_requested,
                reason="technician_request_fulfilled",
                actor_id=session["user_id"],
                job_id=inventory_request.job_id,
                inventory_request_id=inventory_request.id,
                notes=f"Fulfilled request for job {inventory_request.job_id}",
            )
        )

    inventory_request.status = "fulfilled"
    inventory_request.reviewed_by_id = session["user_id"]
    inventory_request.reviewed_at = now
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.request_fulfilled",
        target_type="InventoryRequest",
        target_id=inventory_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "job_id": inventory_request.job_id,
            "technician_id": inventory_request.technician_id,
            "items": [
                {
                    "product_id": item.product_id,
                    "quantity_fulfilled": item.quantity_fulfilled,
                }
                for item in inventory_request.items
            ],
        },
    )
    flash("Inventory request fulfilled.")
    return redirect(url_for("admin.inventory"))


@admin_bp.post("/inventory/requests/<request_id>/reject")
@role_required("Admin")
def reject_inventory_request(request_id):
    inventory_request = _get_inventory_request_or_404(request_id)
    if inventory_request.status != "pending":
        abort(400)

    notes = request.form.get("notes", "", type=str).strip()
    inventory_request.status = "rejected"
    inventory_request.reviewed_by_id = session["user_id"]
    inventory_request.reviewed_at = datetime.now(timezone.utc)
    db.session.commit()

    audit_log(
        actor_id=session["user_id"],
        action="inventory.request_rejected",
        target_type="InventoryRequest",
        target_id=inventory_request.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={
            "job_id": inventory_request.job_id,
            "technician_id": inventory_request.technician_id,
            "reason": notes,
        },
    )
    flash("Inventory request rejected.")
    return redirect(url_for("admin.inventory"))


def _get_inventory_request_or_404(request_id):
    try:
        UUID(request_id)
    except ValueError:
        abort(404)

    inventory_request = db.session.get(InventoryRequest, request_id)
    if inventory_request is None:
        abort(404)
    return inventory_request


# --- W7-01 follow-up: review moderation queue (Option 1) -------------------
# Clean reviews are auto-approved at submission time; profanity-flagged reviews
# land here as "flagged" for an admin to approve (publish) or reject.

def _get_review_or_404(review_id):
    try:
        UUID(review_id)
    except ValueError:
        abort(404)
    review = db.session.get(Review, review_id)
    if review is None:
        abort(404)
    return review


@admin_bp.get("/reviews")
@role_required("Admin")
def review_queue():
    flagged_reviews = db.session.scalars(
        select(Review)
        .where(Review.status == Review.STATUS_FLAGGED)
        .order_by(Review.created_at.asc())
    ).all()
    return render_template(
        "admin/reviews.html",
        title="Review moderation",
        flagged_reviews=flagged_reviews,
    )


@admin_bp.post("/reviews/<review_id>/approve")
@role_required("Admin")
def approve_review(review_id):
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)
    review.status = Review.STATUS_APPROVED
    db.session.commit()
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_approved",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": "flagged", "new_status": review.status},
    )
    flash("Review approved and published.")
    return redirect(url_for("admin.review_queue"))


@admin_bp.post("/reviews/<review_id>/reject")
@role_required("Admin")
def reject_review(review_id):
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)
    review.status = Review.STATUS_REJECTED
    db.session.commit()
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_rejected",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": "flagged", "new_status": review.status},
    )
    flash("Review rejected.")
    return redirect(url_for("admin.review_queue"))


@admin_bp.post("/reviews/<review_id>/edit")
@role_required("Admin")
def edit_review(review_id):
    """W7-06: admin edits a flagged review's text (e.g. to remove the offending
    content) and publishes the cleaned version. Logged like approve/reject."""
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)

    new_body = request.form.get("body", "").strip()
    if not new_body:
        flash("Review text cannot be empty.")
        return redirect(url_for("admin.review_queue"))

    previous_status = review.status
    review.body = new_body
    review.status = Review.STATUS_APPROVED

    # W7-06 / SR-16: editing is a moderation decision — logged like the others.
    # audit_log commits the session, persisting the edit atomically.
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_edited",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": previous_status, "new_status": review.status, "body_edited": True},
    )
    flash("Review edited and published.")
    return redirect(url_for("admin.review_queue"))

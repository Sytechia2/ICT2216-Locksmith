"""Product and service-offering catalogue management (CRUD + activation)."""
from decimal import Decimal

from flask import flash, redirect, render_template, request, url_for
from sqlalchemy import select

from app.extensions import db, limiter
from app.forms import ProductAdminForm, ServiceOfferingAdminForm
from app.models import Product, ServiceOffering
from app.security.decorators import role_required
from app.utils.slugs import unique_slug

from . import admin_bp
from ._helpers import (
    _SENSITIVE_LIMIT,
    _audit_admin_action,
    _get_product_or_404,
    _get_service_or_404,
    _verify_admin_totp,
)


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
            slug=unique_slug(Product, form.slug.data or form.name.data),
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
        product.slug = unique_slug(Product, form.slug.data or form.name.data, existing_id=product.id)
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
            slug=unique_slug(ServiceOffering, form.slug.data or form.name.data),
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
        service.slug = unique_slug(ServiceOffering, form.slug.data or form.name.data, existing_id=service.id)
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

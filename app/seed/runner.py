"""Seed orchestration. Each function assumes an active app context (the CLI
layer provides it) and commits its own unit of work so they compose cleanly.

``echo`` defaults to ``print`` for direct/test use; the CLI passes ``click.echo``.
"""
from app.extensions import db
from app.models import Job, Product, User

from .data import (
    DEMO_JOBS,
    DEMO_PRODUCT_ORDERS,
    DEMO_USERS,
    OTHER_BOOKING,
    PRODUCTS,
    staff_seed_data,
)
from .factories import upsert_booking_job, upsert_order, upsert_product, upsert_user


def seed_staff(echo=print):
    """Seed the initial staff accounts. Existing accounts are left untouched."""
    created = skipped = 0
    for item in staff_seed_data():
        _, was_created = upsert_user(
            email=item["email"],
            username=item["username"],
            role=item["role"],
            password=item["password"],
            is_staff=True,
            totp_enabled=False,
            update_existing=False,
        )
        if was_created:
            created += 1
        else:
            skipped += 1
    db.session.commit()

    total_staff = User.query.filter_by(is_staff=True).count()
    echo(f"Staff seed complete. Created={created} Skipped={skipped} TotalStaff={total_staff}")


def seed_products(echo=print):
    """Seed the product catalogue (upsert by slug)."""
    created = updated = 0
    for item in PRODUCTS:
        _, was_created = upsert_product(**item)
        if was_created:
            created += 1
        else:
            updated += 1
    db.session.commit()

    total = Product.query.count()
    echo(f"Product seed complete. Created={created} Updated={updated} Total={total}")


def seed_service_jobs(echo=print):
    """Seed demo users, bookings/jobs, and product orders for the service flows."""
    users = {
        key: upsert_user(**spec)[0] for key, spec in DEMO_USERS.items()
    }
    db.session.flush()

    customer = users["customer"]
    technician = users["technician"]

    created_orders = updated_orders = 0
    for spec in DEMO_PRODUCT_ORDERS:
        resolved = []
        for entry in spec["items"]:
            product = Product.query.filter_by(slug=entry["slug"]).first()
            if product is not None:
                resolved.append((product, entry["quantity"]))
        if not resolved:
            continue
        _, was_created = upsert_order(
            customer=customer,
            shipping_address=spec["shipping_address"],
            status=spec["status"],
            items=resolved,
        )
        if was_created:
            created_orders += 1
        else:
            updated_orders += 1

    created_jobs = updated_jobs = 0
    for spec in DEMO_JOBS:
        _, was_created = upsert_booking_job(
            customer=customer, technician=technician, **spec
        )
        if was_created:
            created_jobs += 1
        else:
            updated_jobs += 1

    upsert_booking_job(
        customer=users["other_customer"],
        technician=users["other_technician"],
        **OTHER_BOOKING,
    )

    db.session.commit()

    tech_spec = DEMO_USERS["technician"]
    cust_spec = DEMO_USERS["customer"]
    admin_spec = DEMO_USERS["admin"]
    assigned = Job.query.filter_by(technician_id=technician.id).count()
    echo("Service seed complete.")
    echo(f"Technician email: {tech_spec['email']}")
    echo(f"Technician password: {tech_spec['password']}")
    echo("TOTP setup: required on first technician login")
    echo(f"Customer email: {cust_spec['email']}")
    echo(f"Customer password: {cust_spec['password']}")
    echo(f"Admin email: {admin_spec['email']}")
    echo(f"Admin password: {admin_spec['password']}")
    echo(f"Created demo jobs: {created_jobs}")
    echo(f"Updated demo jobs: {updated_jobs}")
    echo(f"Created demo product orders: {created_orders}")
    echo(f"Updated demo product orders: {updated_orders}")
    echo(f"Assigned jobs for technician: {assigned}")
    echo(f"Other technician seeded for ownership/IDOR checks: {DEMO_USERS['other_technician']['email']}")


def seed_all(echo=print):
    """Run every seeder in order: staff, then products, then service demo data."""
    seed_staff(echo=echo)
    seed_products(echo=echo)
    seed_service_jobs(echo=echo)

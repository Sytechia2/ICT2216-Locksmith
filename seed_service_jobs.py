from datetime import datetime, timezone

from app import create_app
from app.extensions import db
from app.models import Booking, Job, Order, OrderItem, Product, User


TECHNICIAN_EMAIL = "temp.tech@example.com"
TECHNICIAN_PASSWORD = "TempTechPass123!"
CUSTOMER_EMAIL = "temp.customer@example.com"
CUSTOMER_PASSWORD = "TempCustomerPass123!"
ADMIN_EMAIL = "temp.admin@example.com"
ADMIN_PASSWORD = "TempAdminPass123!"

DEMO_JOBS = [
    {
        "service_type": "Emergency Lockout",
        "scheduled_at": datetime(2026, 6, 12, 9, 30, tzinfo=timezone.utc),
        "status": "assigned",
        "customer_address": "123 Demo Street",
        "lock_specification": "Demo deadbolt",
    },
    {
        "service_type": "Key Duplication",
        "scheduled_at": datetime(2026, 6, 12, 14, 0, tzinfo=timezone.utc),
        "status": "in_progress",
        "customer_address": "45 Workshop Lane",
        "lock_specification": "Two brass house keys",
    },
    {
        "service_type": "Lock Replacement",
        "scheduled_at": datetime(2026, 6, 13, 10, 15, tzinfo=timezone.utc),
        "status": "assigned",
        "customer_address": "88 HDB Avenue",
        "lock_specification": "Mortise lock replacement",
    },
    {
        "service_type": "Nametag Engraving",
        "scheduled_at": datetime(2026, 6, 14, 16, 30, tzinfo=timezone.utc),
        "status": "completed",
        "customer_address": "19 Office Park",
        "lock_specification": "Acrylic nameplate",
    },
    {
        "service_type": "Door Rekeying",
        "scheduled_at": datetime(2026, 6, 16, 15, 0, tzinfo=timezone.utc),
        "status": "completed",
        "customer_address": "32 Review Road",
        "lock_specification": "Rekey front door cylinder",
    },
    {
        "service_type": "Window Lock Repair",
        "scheduled_at": datetime(2026, 6, 17, 10, 45, tzinfo=timezone.utc),
        "status": "completed",
        "customer_address": "64 Review Road",
        "lock_specification": "Repair sliding window latch",
    },
    {
        "service_type": "Smart Lock Installation",
        "scheduled_at": datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc),
        "status": "cancelled",
        "customer_address": "7 Condo View",
        "lock_specification": "Wi-Fi smart lock",
    },
]

DEMO_PRODUCT_ORDERS = [
    {
        "shipping_address": "123 Demo Street",
        "status": "completed",
        "items": [
            {"slug": "classic-deadbolt", "quantity": 1},
            {"slug": "indoor-padlock", "quantity": 2},
        ],
    },
    {
        "shipping_address": "45 Workshop Lane",
        "status": "completed",
        "items": [
            {"slug": "garage-remote", "quantity": 1},
            {"slug": "window-alarm", "quantity": 1},
        ],
    },
    {
        "shipping_address": "88 HDB Avenue",
        "status": "pending",
        "items": [
            {"slug": "smart-deadbolt", "quantity": 1},
        ],
    },
]


def _upsert_user(email, username, role, password, full_name):
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(
            email=email,
            username=username,
            role=role,
            is_verified=True,
            is_active=True,
            full_name=full_name,
        )
        db.session.add(user)
    else:
        user.username = username
        user.role = role
        user.is_verified = True
        user.is_active = True
        user.full_name = full_name

    user.set_password(password)
    return user


def seed_service_jobs():
    app = create_app()

    with app.app_context():
        technician = _upsert_user(
            email=TECHNICIAN_EMAIL,
            username="temptech",
            role="Technician",
            password=TECHNICIAN_PASSWORD,
            full_name="Temp Technician",
        )
        customer = _upsert_user(
            email=CUSTOMER_EMAIL,
            username="tempcustomer",
            role="Customer",
            password=CUSTOMER_PASSWORD,
            full_name="Temp Customer",
        )
        admin = _upsert_user(
            email=ADMIN_EMAIL,
            username="tempadmin",
            role="Admin",
            password=ADMIN_PASSWORD,
            full_name="Temp Admin",
        )

        db.session.flush()

        created_orders = 0
        updated_orders = 0
        for item in DEMO_PRODUCT_ORDERS:
            first_product = Product.query.filter_by(slug=item["items"][0]["slug"]).first()
            if first_product is None:
                continue

            order = (
                Order.query
                .join(OrderItem)
                .filter(
                    Order.customer_id == customer.id,
                    Order.shipping_address == item["shipping_address"],
                    OrderItem.product_id == first_product.id,
                )
                .first()
            )
            if order is None:
                order = Order(
                    customer_id=customer.id,
                    status=item["status"],
                    shipping_address=item["shipping_address"],
                    total_amount=0,
                )
                db.session.add(order)
                db.session.flush()
                created_orders += 1
            else:
                order.status = item["status"]
                order.shipping_address = item["shipping_address"]
                order.items.clear()
                db.session.flush()
                updated_orders += 1

            total_amount = 0
            for order_item in item["items"]:
                product = Product.query.filter_by(slug=order_item["slug"]).first()
                if product is None:
                    continue
                quantity = order_item["quantity"]
                total_amount += product.price * quantity
                db.session.add(
                    OrderItem(
                        order_id=order.id,
                        product_id=product.id,
                        quantity=quantity,
                        unit_price=product.price,
                    )
                )
            order.total_amount = total_amount

        created_jobs = 0
        updated_jobs = 0
        for item in DEMO_JOBS:
            booking = Booking.query.filter_by(
                customer_id=customer.id,
                service_type=item["service_type"],
                scheduled_at=item["scheduled_at"],
            ).first()

            if booking is None:
                booking = Booking(
                    customer_id=customer.id,
                    service_type=item["service_type"],
                    scheduled_at=item["scheduled_at"],
                    status=item["status"],
                    customer_address=item["customer_address"],
                    lock_specification=item["lock_specification"],
                )
                job = Job(
                    booking=booking,
                    technician_id=technician.id,
                    status=item["status"],
                )
                db.session.add_all([booking, job])
                created_jobs += 1
                continue

            booking.status = item["status"]
            booking.customer_address = item["customer_address"]
            booking.lock_specification = item["lock_specification"]
            if booking.job is None:
                job = Job(
                    booking=booking,
                    technician_id=technician.id,
                    status=item["status"],
                )
                db.session.add(job)
                created_jobs += 1
            else:
                booking.job.technician_id = technician.id
                booking.job.status = item["status"]
                updated_jobs += 1

            if booking.job:
                if item["status"] == "in_progress":
                    booking.job.started_at = item["scheduled_at"]
                    booking.job.completed_at = None
                elif item["status"] == "completed":
                    booking.job.started_at = item["scheduled_at"]
                    booking.job.completed_at = item["scheduled_at"]
                else:
                    booking.job.started_at = None
                    booking.job.completed_at = None

        other_customer = _upsert_user(
            email="other.customer@example.com",
            username="othercustomer",
            role="Customer",
            password="OtherCustomerPass123!",
            full_name="Other Customer",
        )
        other_technician = _upsert_user(
            email="other.tech@example.com",
            username="othertech",
            role="Technician",
            password="OtherTechPass123!",
            full_name="Other Technician",
        )
        db.session.flush()

        other_booking = Booking.query.filter_by(
            customer_id=other_customer.id,
            service_type="Other Technician Job",
            scheduled_at=datetime(2026, 6, 12, 13, 0, tzinfo=timezone.utc),
        ).first()
        if other_booking is None:
            other_booking = Booking(
                customer_id=other_customer.id,
                service_type="Other Technician Job",
                scheduled_at=datetime(2026, 6, 12, 13, 0, tzinfo=timezone.utc),
                status="assigned",
                customer_address="99 Hidden Road",
                lock_specification="Should not appear for temp technician",
            )
            other_job = Job(
                booking=other_booking,
                technician_id=other_technician.id,
                status="assigned",
            )
            db.session.add_all([other_booking, other_job])

        db.session.commit()

        print("Service seed complete.")
        print(f"Technician email: {TECHNICIAN_EMAIL}")
        print(f"Technician password: {TECHNICIAN_PASSWORD}")
        print("TOTP setup: required on first technician login")
        print(f"Customer email: {CUSTOMER_EMAIL}")
        print(f"Customer password: {CUSTOMER_PASSWORD}")
        print(f"Admin email: {ADMIN_EMAIL}")
        print(f"Admin password: {ADMIN_PASSWORD}")
        print(f"Created demo jobs: {created_jobs}")
        print(f"Updated demo jobs: {updated_jobs}")
        print(f"Created demo product orders: {created_orders}")
        print(f"Updated demo product orders: {updated_orders}")
        print(f"Assigned jobs for technician: {Job.query.filter_by(technician_id=technician.id).count()}")
        print("Other technician seeded for ownership/IDOR checks: other.tech@example.com")


if __name__ == "__main__":
    seed_service_jobs()

from datetime import datetime, timezone

from app import create_app
from app.extensions import db
from app.models import Booking, Job, User


TECHNICIAN_EMAIL = "temp.tech@example.com"
TECHNICIAN_PASSWORD = "TempTechPass123!"
CUSTOMER_EMAIL = "temp.customer@example.com"
CUSTOMER_PASSWORD = "TempCustomerPass123!"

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
        "service_type": "Smart Lock Installation",
        "scheduled_at": datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc),
        "status": "cancelled",
        "customer_address": "7 Condo View",
        "lock_specification": "Wi-Fi smart lock",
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

        db.session.flush()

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
        print(f"Created demo jobs: {created_jobs}")
        print(f"Updated demo jobs: {updated_jobs}")
        print(f"Assigned jobs for technician: {Job.query.filter_by(technician_id=technician.id).count()}")
        print("Other technician seeded for ownership/IDOR checks: other.tech@example.com")


if __name__ == "__main__":
    seed_service_jobs()

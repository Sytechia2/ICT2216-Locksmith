from datetime import datetime, timezone

from app import create_app
from app.extensions import db
from app.models import Booking, Job, User


TECHNICIAN_EMAIL = "temp.tech@example.com"
TECHNICIAN_PASSWORD = "TempTechPass123!"
CUSTOMER_EMAIL = "temp.customer@example.com"
CUSTOMER_PASSWORD = "TempCustomerPass123!"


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

        job = Job.query.filter_by(technician_id=technician.id).first()
        created_job = False
        if job is None:
            booking = Booking(
                customer_id=customer.id,
                service_type="Emergency Lockout",
                scheduled_at=datetime(2026, 6, 12, 9, 30, tzinfo=timezone.utc),
                status="assigned",
                customer_address="123 Demo Street",
                lock_specification="Demo deadbolt",
            )
            job = Job(
                booking=booking,
                technician_id=technician.id,
                status="assigned",
            )
            db.session.add_all([booking, job])
            created_job = True

        db.session.commit()

        print("Service seed complete.")
        print(f"Technician email: {TECHNICIAN_EMAIL}")
        print(f"Technician password: {TECHNICIAN_PASSWORD}")
        print("TOTP setup: required on first technician login")
        print(f"Customer email: {CUSTOMER_EMAIL}")
        print(f"Customer password: {CUSTOMER_PASSWORD}")
        print(f"Created demo job: {created_job}")
        print(f"Assigned jobs for technician: {Job.query.filter_by(technician_id=technician.id).count()}")


if __name__ == "__main__":
    seed_service_jobs()

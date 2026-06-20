"""Seed the initial staff accounts (2 Admins + 2 Technicians).

Run once after the database is migrated:

    python seed_staff.py

Credentials come from environment variables when present, with local-dev
fallbacks otherwise. Each account is created with `is_staff=True`,
`is_verified=True`, and TOTP *disabled* — the login flow forces TOTP setup on
first login for Admin/Technician roles, so each seeded user enrols their own
authenticator the first time they sign in. The script is idempotent: an account
whose email already exists is left untouched.
"""
import os

from app import create_app
from app.extensions import db
from app.models.user import User


SEED_STAFF = [
    {
        "key": "ADMIN1",
        "role": "Admin",
        "username": os.environ.get("SEED_ADMIN1_USERNAME", "admin1"),
        "email": os.environ.get("SEED_ADMIN1_EMAIL", "admin1@teolocksmith.com"),
        "password": os.environ.get("SEED_ADMIN1_PASSWORD", "ChangeMe!Admin1"),
    },
    {
        "key": "ADMIN2",
        "role": "Admin",
        "username": os.environ.get("SEED_ADMIN2_USERNAME", "admin2"),
        "email": os.environ.get("SEED_ADMIN2_EMAIL", "admin2@teolocksmith.com"),
        "password": os.environ.get("SEED_ADMIN2_PASSWORD", "ChangeMe!Admin2"),
    },
    {
        "key": "TECH1",
        "role": "Technician",
        "username": os.environ.get("SEED_TECH1_USERNAME", "tech1"),
        "email": os.environ.get("SEED_TECH1_EMAIL", "tech1@teolocksmith.com"),
        "password": os.environ.get("SEED_TECH1_PASSWORD", "ChangeMe!Tech1"),
    },
    {
        "key": "TECH2",
        "role": "Technician",
        "username": os.environ.get("SEED_TECH2_USERNAME", "tech2"),
        "email": os.environ.get("SEED_TECH2_EMAIL", "tech2@teolocksmith.com"),
        "password": os.environ.get("SEED_TECH2_PASSWORD", "ChangeMe!Tech2"),
    },
]


def seed_staff():
    app = create_app()

    with app.app_context():
        created = 0
        skipped = 0

        for item in SEED_STAFF:
            existing = User.query.filter(
                (User.email == item["email"]) | (User.username == item["username"])
            ).first()
            if existing is not None:
                skipped += 1
                continue

            user = User(
                username=item["username"],
                email=item["email"],
                role=item["role"],
                is_staff=True,
                is_verified=True,
                is_active=True,
                totp_enabled=False,
            )
            user.set_password(item["password"])
            db.session.add(user)
            created += 1

        db.session.commit()
        total_staff = User.query.filter_by(is_staff=True).count()
        print(f"Staff seed complete. Created={created} Skipped={skipped} TotalStaff={total_staff}")


if __name__ == "__main__":
    seed_staff()

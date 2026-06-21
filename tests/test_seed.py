"""Tests for the seed infrastructure: data module, factories, runners, and CLI.

These tests ensure the seed commands are idempotent, respect environment
variable overrides, and produce the expected database state.
"""
import os
from decimal import Decimal
from unittest.mock import patch

from app.extensions import db
from app.models import Booking, Job, Order, OrderItem, Product
from app.models.user import User


# ---------------------------------------------------------------------------
# app/seed/data.py – staff_seed_data()
# ---------------------------------------------------------------------------

class TestStaffSeedData:
    def test_returns_four_accounts(self):
        from app.seed.data import staff_seed_data

        data = staff_seed_data()
        assert len(data) == 4

    def test_default_roles(self):
        from app.seed.data import staff_seed_data

        data = staff_seed_data()
        roles = [d["role"] for d in data]
        assert roles.count("Admin") == 2
        assert roles.count("Technician") == 2

    def test_env_var_overrides_admin1_credentials(self):
        from app.seed.data import staff_seed_data

        env = {
            "SEED_ADMIN1_USERNAME": "superadmin",
            "SEED_ADMIN1_EMAIL": "superadmin@corp.com",
            "SEED_ADMIN1_PASSWORD": "SecretPw!99",
        }
        with patch.dict(os.environ, env):
            data = staff_seed_data()

        admin1 = next(d for d in data if d["username"] == "superadmin")
        assert admin1["email"] == "superadmin@corp.com"
        assert admin1["password"] == "SecretPw!99"

    def test_env_var_overrides_tech2_credentials(self):
        from app.seed.data import staff_seed_data

        env = {
            "SEED_TECH2_USERNAME": "tech_override",
            "SEED_TECH2_EMAIL": "tech_override@corp.com",
            "SEED_TECH2_PASSWORD": "TechOverride!1",
        }
        with patch.dict(os.environ, env):
            data = staff_seed_data()

        tech2 = next(d for d in data if d["username"] == "tech_override")
        assert tech2["role"] == "Technician"

    def test_fallback_values_without_env_vars(self):
        from app.seed.data import staff_seed_data

        # Ensure env vars are absent
        keys_to_clear = [
            "SEED_ADMIN1_USERNAME", "SEED_ADMIN1_EMAIL",
            "SEED_ADMIN2_USERNAME", "SEED_ADMIN2_EMAIL",
            "SEED_TECH1_USERNAME", "SEED_TECH2_USERNAME",
        ]
        with patch.dict(os.environ, {}, clear=False):
            for k in keys_to_clear:
                os.environ.pop(k, None)
            data = staff_seed_data()

        usernames = [d["username"] for d in data]
        assert "admin1" in usernames
        assert "admin2" in usernames
        assert "tech1" in usernames
        assert "tech2" in usernames

    def test_products_constant_is_non_empty_list(self):
        from app.seed.data import PRODUCTS

        assert isinstance(PRODUCTS, list)
        assert len(PRODUCTS) > 0
        # Spot-check required keys
        for p in PRODUCTS:
            assert "name" in p
            assert "slug" in p
            assert "category" in p
            assert "price" in p

    def test_demo_users_contains_required_keys(self):
        from app.seed.data import DEMO_USERS

        for key in ("technician", "customer", "admin", "other_customer", "other_technician"):
            assert key in DEMO_USERS
            entry = DEMO_USERS[key]
            assert "email" in entry
            assert "username" in entry
            assert "role" in entry
            assert "password" in entry


# ---------------------------------------------------------------------------
# app/seed/factories.py – upsert helpers
# ---------------------------------------------------------------------------

class TestUpsertUser:
    def test_creates_new_user_returns_created_true(self, app):
        from app.seed.factories import upsert_user

        user, created = upsert_user(
            email="newuser@test.com",
            username="newuser",
            role="Customer",
            password="Test@12345",
        )
        db.session.flush()

        assert created is True
        assert user.email == "newuser@test.com"
        assert user.username == "newuser"

    def test_existing_user_returns_created_false(self, app):
        from app.seed.factories import upsert_user

        upsert_user(email="dup@test.com", username="dupuser", role="Customer", password="Pass@1")
        db.session.flush()

        _, created = upsert_user(email="dup@test.com", username="dupuser", role="Customer", password="Pass@1")
        assert created is False

    def test_update_existing_true_updates_password(self, app):
        from app.seed.factories import upsert_user

        user, _ = upsert_user(email="upd@test.com", username="upduser", role="Customer", password="OldPass@1")
        db.session.flush()
        old_hash = user.password_hash

        upsert_user(
            email="upd@test.com",
            username="upduser",
            role="Customer",
            password="NewPass@99",
            update_existing=True,
        )
        db.session.flush()

        assert user.password_hash != old_hash

    def test_update_existing_false_does_not_change_password(self, app):
        from app.seed.factories import upsert_user

        user, _ = upsert_user(email="nochange@test.com", username="nochangeuser", role="Admin", password="Original@1", is_staff=True)
        db.session.flush()
        original_hash = user.password_hash

        upsert_user(
            email="nochange@test.com",
            username="nochangeuser",
            role="Admin",
            password="Different@99",
            is_staff=True,
            update_existing=False,
        )
        db.session.flush()

        assert user.password_hash == original_hash

    def test_is_staff_flag_set_correctly(self, app):
        from app.seed.factories import upsert_user

        user, _ = upsert_user(
            email="staffseed@test.com",
            username="staffseed",
            role="Technician",
            password="Tech@123",
            is_staff=True,
        )
        db.session.flush()

        assert user.is_staff is True
        assert user.role == "Technician"


class TestUpsertProduct:
    def test_creates_new_product(self, app):
        from app.seed.factories import upsert_product

        product, created = upsert_product(
            name="Test Lock",
            slug="test-lock",
            category="Locks",
            description="A test lock",
            image_path=None,
            price=Decimal("79.90"),
            stock_quantity=10,
        )
        db.session.flush()

        assert created is True
        assert product.slug == "test-lock"
        assert product.stock_quantity == 10

    def test_existing_product_updates_fields(self, app):
        from app.seed.factories import upsert_product

        upsert_product(
            name="Old Name",
            slug="update-lock",
            category="Locks",
            description="Old desc",
            image_path=None,
            price=Decimal("50.00"),
            stock_quantity=5,
        )
        db.session.flush()

        product, created = upsert_product(
            name="New Name",
            slug="update-lock",
            category="Smart Security",
            description="New desc",
            image_path="img/new.svg",
            price=Decimal("120.00"),
            stock_quantity=20,
        )
        db.session.flush()

        assert created is False
        assert product.name == "New Name"
        assert product.price == Decimal("120.00")
        assert product.stock_quantity == 20


class TestUpsertBookingJob:
    def test_creates_booking_and_job(self, app):
        from datetime import datetime, timezone

        from app.seed.factories import upsert_booking_job, upsert_user

        customer, _ = upsert_user(email="cust@b.com", username="custb", role="Customer", password="C@1")
        tech, _ = upsert_user(email="tech@b.com", username="techb", role="Technician", password="T@1", is_staff=True)
        db.session.flush()

        scheduled = datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc)
        booking, created = upsert_booking_job(
            customer=customer,
            technician=tech,
            service_type="Lock Repair",
            scheduled_at=scheduled,
            status="assigned",
            customer_address="1 Test St",
            lock_specification="Front deadbolt",
        )
        db.session.flush()

        assert created is True
        assert booking.customer_id == customer.id
        assert booking.job is not None
        assert booking.job.technician_id == tech.id
        assert booking.job.status == "assigned"

    def test_idempotent_for_same_booking(self, app):
        from datetime import datetime, timezone

        from app.seed.factories import upsert_booking_job, upsert_user

        customer, _ = upsert_user(email="cust2@b.com", username="custb2", role="Customer", password="C@2")
        tech, _ = upsert_user(email="tech2@b.com", username="techb2", role="Technician", password="T@2", is_staff=True)
        db.session.flush()

        scheduled = datetime(2026, 8, 2, 10, 0, tzinfo=timezone.utc)
        _, created1 = upsert_booking_job(
            customer=customer, technician=tech,
            service_type="Key Duplication", scheduled_at=scheduled,
            status="assigned", customer_address="2 Test St", lock_specification="",
        )
        _, created2 = upsert_booking_job(
            customer=customer, technician=tech,
            service_type="Key Duplication", scheduled_at=scheduled,
            status="completed", customer_address="2 Test St", lock_specification="",
        )
        db.session.flush()

        assert created1 is True
        assert created2 is False

    def test_completed_job_sets_timestamps(self, app):
        from datetime import datetime, timezone

        from app.seed.factories import upsert_booking_job, upsert_user

        customer, _ = upsert_user(email="cust3@b.com", username="custb3", role="Customer", password="C@3")
        tech, _ = upsert_user(email="tech3@b.com", username="techb3", role="Technician", password="T@3", is_staff=True)
        db.session.flush()

        scheduled = datetime(2026, 8, 3, 11, 0, tzinfo=timezone.utc)
        booking, _ = upsert_booking_job(
            customer=customer, technician=tech,
            service_type="Safe Opening", scheduled_at=scheduled,
            status="completed", customer_address="3 Test St", lock_specification="Safe",
        )
        db.session.flush()

        assert booking.job.started_at == scheduled
        assert booking.job.completed_at == scheduled


class TestUpsertOrder:
    def test_creates_new_order_with_items(self, app):
        from decimal import Decimal

        from app.seed.factories import upsert_order, upsert_product, upsert_user

        customer, _ = upsert_user(email="custorder@test.com", username="custorder", role="Customer", password="O@1")
        product, _ = upsert_product(
            name="Order Lock", slug="order-lock", category="Locks",
            description="Test", image_path=None, price=Decimal("30.00"), stock_quantity=10,
        )
        db.session.flush()

        order, created = upsert_order(
            customer=customer,
            shipping_address="1 Order St",
            status="completed",
            items=[(product, 2)],
        )
        db.session.flush()

        assert created is True
        assert order.total_amount == Decimal("60.00")

    def test_empty_items_returns_none_false(self, app):
        from app.seed.factories import upsert_order, upsert_user

        customer, _ = upsert_user(email="custorder2@test.com", username="custorder2", role="Customer", password="O@2")
        db.session.flush()

        order, created = upsert_order(
            customer=customer, shipping_address="2 Order St",
            status="pending", items=[],
        )

        assert order is None
        assert created is False

    def test_idempotent_second_call_updates_status(self, app):
        from decimal import Decimal

        from app.seed.factories import upsert_order, upsert_product, upsert_user

        customer, _ = upsert_user(email="custorder3@test.com", username="custorder3", role="Customer", password="O@3")
        product, _ = upsert_product(
            name="Idem Lock", slug="idem-lock", category="Locks",
            description="Test", image_path=None, price=Decimal("25.00"), stock_quantity=5,
        )
        db.session.flush()

        upsert_order(
            customer=customer, shipping_address="3 Order St",
            status="pending", items=[(product, 1)],
        )
        db.session.flush()

        order2, created2 = upsert_order(
            customer=customer, shipping_address="3 Order St",
            status="completed", items=[(product, 1)],
        )
        db.session.flush()

        assert created2 is False
        assert order2.status == "completed"


# ---------------------------------------------------------------------------
# app/seed/runner.py – seed_staff, seed_products, seed_service_jobs, seed_all
# ---------------------------------------------------------------------------

class TestSeedStaff:
    def test_creates_staff_accounts(self, app):
        from app.seed.runner import seed_staff

        messages = []
        seed_staff(echo=messages.append)

        staff_count = User.query.filter_by(is_staff=True).count()
        assert staff_count == 4
        assert any("Staff seed complete" in m for m in messages)

    def test_idempotent_second_run_skips_existing(self, app):
        from app.seed.runner import seed_staff

        seed_staff()
        seed_staff()

        staff_count = User.query.filter_by(is_staff=True).count()
        assert staff_count == 4

    def test_echo_reports_created_and_skipped(self, app):
        from app.seed.runner import seed_staff

        messages = []
        seed_staff(echo=messages.append)
        summary = messages[0]
        assert "Created=4" in summary
        assert "Skipped=0" in summary

        messages.clear()
        seed_staff(echo=messages.append)
        summary2 = messages[0]
        assert "Skipped=4" in summary2


class TestSeedProducts:
    def test_creates_products(self, app):
        from app.seed.runner import seed_products

        messages = []
        seed_products(echo=messages.append)

        total = Product.query.count()
        assert total > 0
        assert any("Product seed complete" in m for m in messages)

    def test_idempotent_second_run_updates_not_creates(self, app):
        from app.seed.runner import seed_products

        seed_products()
        count_after_first = Product.query.count()

        seed_products()
        count_after_second = Product.query.count()

        assert count_after_first == count_after_second

    def test_all_products_from_data_are_seeded(self, app):
        from app.seed.data import PRODUCTS
        from app.seed.runner import seed_products

        seed_products()
        assert Product.query.count() == len(PRODUCTS)


class TestSeedServiceJobs:
    def test_creates_demo_users(self, app):
        from app.seed.runner import seed_products, seed_service_jobs

        seed_products()
        seed_service_jobs()

        assert User.query.filter_by(username="temptech").first() is not None
        assert User.query.filter_by(username="tempcustomer").first() is not None
        assert User.query.filter_by(username="tempadmin").first() is not None

    def test_creates_demo_jobs(self, app):
        from app.seed.data import DEMO_JOBS
        from app.seed.runner import seed_products, seed_service_jobs

        seed_products()
        seed_service_jobs()

        tech = User.query.filter_by(username="temptech").first()
        job_count = Job.query.filter_by(technician_id=tech.id).count()
        assert job_count == len(DEMO_JOBS)

    def test_creates_other_booking_for_ownership_check(self, app):
        from app.seed.runner import seed_products, seed_service_jobs

        seed_products()
        seed_service_jobs()

        other_tech = User.query.filter_by(username="othertech").first()
        other_customer = User.query.filter_by(username="othercustomer").first()
        assert other_tech is not None
        assert other_customer is not None

    def test_idempotent_second_run(self, app):
        from app.seed.runner import seed_products, seed_service_jobs

        seed_products()
        seed_service_jobs()
        user_count_1 = User.query.count()
        job_count_1 = Job.query.count()

        seed_service_jobs()
        assert User.query.count() == user_count_1
        assert Job.query.count() == job_count_1

    def test_echo_reports_technician_credentials(self, app):
        from app.seed.runner import seed_products, seed_service_jobs

        seed_products()
        messages = []
        seed_service_jobs(echo=messages.append)

        all_output = "\n".join(messages)
        assert "temp.tech@example.com" in all_output
        assert "Service seed complete" in all_output


class TestSeedAll:
    def test_seed_all_runs_all_seeders(self, app):
        from app.seed.runner import seed_all

        messages = []
        seed_all(echo=messages.append)

        all_output = "\n".join(messages)
        assert "Staff seed complete" in all_output
        assert "Product seed complete" in all_output
        assert "Service seed complete" in all_output

    def test_seed_all_idempotent(self, app):
        from app.seed.runner import seed_all

        seed_all()
        staff_after_first = User.query.filter_by(is_staff=True).count()
        products_after_first = Product.query.count()

        seed_all()
        assert User.query.filter_by(is_staff=True).count() == staff_after_first
        assert Product.query.count() == products_after_first


# ---------------------------------------------------------------------------
# app/seed/cli.py – register_cli and seed CLI commands
# ---------------------------------------------------------------------------

class TestRegisterCli:
    def test_register_cli_adds_seed_command_group(self, app):
        """register_cli() must attach the 'seed' command group to the app."""
        # The conftest fixture already calls create_app which invokes register_cli.
        # Verify the "seed" group is present.
        assert "seed" in app.cli.commands

    def test_seed_all_command_via_flask_cli_runner(self, app):
        """flask seed all should produce the expected output."""
        runner = app.test_cli_runner()
        result = runner.invoke(args=["seed", "all"])

        assert result.exit_code == 0
        assert "Staff seed complete" in result.output
        assert "Product seed complete" in result.output

    def test_seed_staff_command_via_flask_cli_runner(self, app):
        runner = app.test_cli_runner()
        result = runner.invoke(args=["seed", "staff"])

        assert result.exit_code == 0
        assert "Staff seed complete" in result.output

    def test_seed_products_command_via_flask_cli_runner(self, app):
        runner = app.test_cli_runner()
        result = runner.invoke(args=["seed", "products"])

        assert result.exit_code == 0
        assert "Product seed complete" in result.output

    def test_seed_jobs_command_via_flask_cli_runner(self, app):
        """flask seed jobs requires products to exist first."""
        from app.seed.runner import seed_products

        seed_products()

        runner = app.test_cli_runner()
        result = runner.invoke(args=["seed", "jobs"])

        assert result.exit_code == 0
        assert "Service seed complete" in result.output

    def test_seed_commands_are_listed_in_help(self, app):
        """All four seed sub-commands must appear in the help output."""
        runner = app.test_cli_runner()
        result = runner.invoke(args=["seed", "--help"])

        assert "staff" in result.output
        assert "products" in result.output
        assert "jobs" in result.output
        assert "all" in result.output
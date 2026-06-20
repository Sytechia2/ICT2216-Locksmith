"""`flask seed` CLI commands. Each runs inside an app context (AppGroup wraps
commands with ``with_appcontext`` by default), so the runners get a live DB.
"""
import click
from flask.cli import AppGroup

from . import runner

seed_cli = AppGroup("seed", help="Populate the database with staff, products, and demo data.")


@seed_cli.command("staff")
def staff_command():
    """Seed the initial staff accounts (idempotent; leaves existing untouched)."""
    runner.seed_staff(echo=click.echo)


@seed_cli.command("products")
def products_command():
    """Seed the product catalogue (upsert by slug)."""
    runner.seed_products(echo=click.echo)


@seed_cli.command("jobs")
def jobs_command():
    """Seed demo users, bookings/jobs, and product orders."""
    runner.seed_service_jobs(echo=click.echo)


@seed_cli.command("all")
def all_command():
    """Seed everything: staff, products, then service demo data."""
    runner.seed_all(echo=click.echo)


def register_cli(app):
    app.cli.add_command(seed_cli)

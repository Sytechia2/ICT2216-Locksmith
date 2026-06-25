"""Centralized database seeding.

Demo data lives in :mod:`app.seed.data`, idempotent builders in
:mod:`app.seed.factories`, and orchestration in :mod:`app.seed.runner`. Use the
``flask seed`` CLI (see :mod:`app.seed.cli`) to run them.
"""
from .runner import seed_all, seed_products, seed_service_jobs, seed_staff

__all__ = ["seed_all", "seed_products", "seed_service_jobs", "seed_staff"]

"""Slug generation helpers shared by the admin catalogue tooling."""
import re

from sqlalchemy import select

from app.extensions import db


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return slug or "item"


def unique_slug(model, preferred_slug: str, existing_id: str | None = None) -> str:
    """Return a slug unique within ``model``, appending ``-2``, ``-3``, … on
    collision. ``existing_id`` lets a row keep its own slug while editing."""
    base_slug = slugify(preferred_slug)
    slug = base_slug
    suffix = 2
    while True:
        existing = db.session.scalar(select(model).where(model.slug == slug))
        if existing is None or existing.id == existing_id:
            return slug
        slug = f"{base_slug}-{suffix}"
        suffix += 1

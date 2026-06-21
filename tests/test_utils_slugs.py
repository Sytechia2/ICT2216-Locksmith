"""Unit and integration tests for app.utils.slugs (slugify and unique_slug)."""
from decimal import Decimal

from app.utils.slugs import slugify, unique_slug


# ---------------------------------------------------------------------------
# slugify – pure function, no database required
# ---------------------------------------------------------------------------

class TestSlugify:
    def test_basic_lowercase(self):
        assert slugify("Hello World") == "hello-world"

    def test_removes_special_characters(self):
        assert slugify("Lock & Key!") == "lock-key"

    def test_collapses_multiple_spaces(self):
        assert slugify("foo   bar") == "foo-bar"

    def test_trims_leading_trailing_hyphens(self):
        assert slugify("---hello---") == "hello"

    def test_numbers_are_preserved(self):
        assert slugify("Lock 123") == "lock-123"

    def test_empty_string_returns_item(self):
        assert slugify("") == "item"

    def test_none_treated_as_empty(self):
        # (value or "") handles None
        assert slugify(None) == "item"

    def test_whitespace_only_returns_item(self):
        assert slugify("   ") == "item"

    def test_already_slug_unchanged(self):
        assert slugify("my-slug-123") == "my-slug-123"

    def test_uppercase_lowercased(self):
        assert slugify("DEADBOLT") == "deadbolt"

    def test_accented_chars_become_hyphens(self):
        # Non-ASCII letters are not in [a-z0-9], so they get replaced
        result = slugify("café")
        assert "-" in result or result == "caf"

    def test_consecutive_special_chars_single_hyphen(self):
        assert slugify("foo!@#bar") == "foo-bar"


# ---------------------------------------------------------------------------
# unique_slug – requires database (uses app fixture from conftest)
# ---------------------------------------------------------------------------

class TestUniqueSlug:
    def test_returns_base_slug_when_no_collision(self, app):
        from app.models import Product

        result = unique_slug(Product, "my-new-lock")
        assert result == "my-new-lock"

    def test_returns_suffixed_slug_on_collision(self, app):
        from app.extensions import db
        from app.models import Product

        # Create a product with the slug we want to collide with
        p = Product(
            name="Existing Lock",
            slug="classic-lock",
            category="Locks",
            price=Decimal("50.00"),
            stock_quantity=5,
        )
        db.session.add(p)
        db.session.commit()

        result = unique_slug(Product, "classic-lock")
        assert result == "classic-lock-2"

    def test_increments_suffix_for_multiple_collisions(self, app):
        from app.extensions import db
        from app.models import Product

        for i, slug in enumerate(["padlock", "padlock-2", "padlock-3"]):
            p = Product(
                name=f"Padlock {i}",
                slug=slug,
                category="Locks",
                price=Decimal("20.00"),
                stock_quantity=3,
            )
            db.session.add(p)
        db.session.commit()

        result = unique_slug(Product, "padlock")
        assert result == "padlock-4"

    def test_existing_id_allows_keeping_own_slug(self, app):
        """Editing a product should be allowed to keep its own slug."""
        from app.extensions import db
        from app.models import Product

        p = Product(
            name="Smart Bolt",
            slug="smart-bolt",
            category="Smart Security",
            price=Decimal("200.00"),
            stock_quantity=2,
        )
        db.session.add(p)
        db.session.commit()

        # Editing the same product — it should keep "smart-bolt"
        result = unique_slug(Product, "smart-bolt", existing_id=p.id)
        assert result == "smart-bolt"

    def test_slugifies_preferred_slug_before_checking(self, app):
        """unique_slug runs slugify internally."""
        from app.models import Product

        # "My Cool Lock" -> "my-cool-lock" (no collision)
        result = unique_slug(Product, "My Cool Lock")
        assert result == "my-cool-lock"

    def test_works_with_service_offering_model(self, app):
        from app.extensions import db
        from app.models import ServiceOffering

        s = ServiceOffering(
            name="Lock Rekeying",
            slug="lock-rekeying",
            base_price=Decimal("80.00"),
        )
        db.session.add(s)
        db.session.commit()

        result = unique_slug(ServiceOffering, "lock-rekeying")
        assert result == "lock-rekeying-2"

    def test_empty_preferred_slug_generates_item(self, app):
        from app.models import Product

        result = unique_slug(Product, "")
        assert result == "item"

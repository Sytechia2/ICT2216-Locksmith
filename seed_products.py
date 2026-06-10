from decimal import Decimal

from app import create_app
from app.extensions import db
from app.models.catalogue import Product


SAMPLE_PRODUCTS = [
    {
        "name": "Classic Deadbolt",
        "slug": "classic-deadbolt",
        "category": "Locks",
        "description": "Reliable deadbolt for residential front doors.",
        "image_path": "img/products/classic-deadbolt.svg",
        "price": Decimal("129.00"),
        "stock_quantity": 12,
    },
    {
        "name": "Indoor Padlock",
        "slug": "indoor-padlock",
        "category": "Locks",
        "description": "Compact padlock suited for indoor gates and lockers.",
        "image_path": "img/products/indoor-padlock.svg",
        "price": Decimal("24.90"),
        "stock_quantity": 20,
    },
    {
        "name": "Window Alarm",
        "slug": "window-alarm",
        "category": "Accessories",
        "description": "Battery-powered alert for sliding windows and frames.",
        "image_path": "img/products/window-alarm.svg",
        "price": Decimal("39.00"),
        "stock_quantity": 8,
    },
    {
        "name": "Garage Remote",
        "slug": "garage-remote",
        "category": "Accessories",
        "description": "Universal remote replacement for supported garage systems.",
        "image_path": "img/products/garage-remote.svg",
        "price": Decimal("59.00"),
        "stock_quantity": 5,
    },
]


def seed_products():
    app = create_app()

    with app.app_context():
        created = 0
        updated = 0

        for item in SAMPLE_PRODUCTS:
            product = Product.query.filter_by(slug=item["slug"]).first()
            if product is None:
                product = Product(**item, is_active=True)
                db.session.add(product)
                created += 1
                continue

            product.name = item["name"]
            product.category = item["category"]
            product.description = item["description"]
            product.image_path = item["image_path"]
            product.price = item["price"]
            product.stock_quantity = item["stock_quantity"]
            product.is_active = True
            updated += 1

        db.session.commit()
        total = Product.query.count()
        print(f"Seed complete. Created={created} Updated={updated} Total={total}")


if __name__ == "__main__":
    seed_products()

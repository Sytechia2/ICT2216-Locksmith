from decimal import Decimal

from app import create_app
from app.extensions import db
from app.models.catalogue import Product


SAMPLE_PRODUCTS = [
    # --- Locks ---
    {
        "name": "Classic Deadbolt",
        "slug": "classic-deadbolt",
        "category": "Locks",
        "description": "Reliable single-cylinder deadbolt for residential front doors. ANSI Grade 2 rated.",
        "image_path": "img/products/classic-deadbolt.svg",
        "price": Decimal("129.00"),
        "stock_quantity": 12,
    },
    {
        "name": "Indoor Padlock",
        "slug": "indoor-padlock",
        "category": "Locks",
        "description": "Compact padlock suited for indoor gates, lockers, and storage units.",
        "image_path": "img/products/indoor-padlock.svg",
        "price": Decimal("24.90"),
        "stock_quantity": 20,
    },
    {
        "name": "Heavy-Duty Disc Padlock",
        "slug": "heavy-duty-disc-padlock",
        "category": "Locks",
        "description": "Hardened steel disc padlock ideal for shipping containers, garages, and gates. Shrouded shackle for added cut resistance.",
        "image_path": "img/products/heavy-duty-disc-padlock.svg",
        "price": Decimal("49.90"),
        "stock_quantity": 15,
    },
    {
        "name": "Mortise Lock Set",
        "slug": "mortise-lock-set",
        "category": "Locks",
        "description": "Heavy-duty mortise lock for timber and metal door frames. Includes latch, deadbolt, and strike plate.",
        "image_path": "img/products/mortise-lock-set.svg",
        "price": Decimal("189.00"),
        "stock_quantity": 8,
    },
    {
        "name": "Knob Lock Set",
        "slug": "knob-lock-set",
        "category": "Locks",
        "description": "Standard interior knob lock for bedroom and office doors. Easy push-button privacy lock.",
        "image_path": "img/products/knob-lock-set.svg",
        "price": Decimal("59.00"),
        "stock_quantity": 18,
    },
    {
        "name": "Rim Lock",
        "slug": "rim-lock",
        "category": "Locks",
        "description": "Surface-mounted rim lock for older timber doors. Compatible with most standard door frames.",
        "image_path": "img/products/rim-lock.svg",
        "price": Decimal("79.00"),
        "stock_quantity": 10,
    },
    {
        "name": "Cam Lock",
        "slug": "cam-lock",
        "category": "Locks",
        "description": "Compact rotating cam lock for cabinets, drawers, and mailboxes. Comes with 2 keys.",
        "image_path": "img/products/cam-lock.svg",
        "price": Decimal("18.90"),
        "stock_quantity": 30,
    },
    # --- Smart Security ---
    {
        "name": "Smart Deadbolt",
        "slug": "smart-deadbolt",
        "category": "Smart Security",
        "description": "Bluetooth-enabled deadbolt with smartphone app control. Supports auto-lock, access logs, and guest codes.",
        "image_path": "img/products/smart-deadbolt.svg",
        "price": Decimal("249.00"),
        "stock_quantity": 6,
    },
    {
        "name": "Fingerprint Deadbolt",
        "slug": "fingerprint-deadbolt",
        "category": "Smart Security",
        "description": "Biometric deadbolt storing up to 100 fingerprints. Backup PIN and key override included.",
        "image_path": "img/products/fingerprint-deadbolt.svg",
        "price": Decimal("289.00"),
        "stock_quantity": 4,
    },
    {
        "name": "Keypad Door Lock",
        "slug": "keypad-door-lock",
        "category": "Smart Security",
        "description": "Backlit numeric keypad lock with anti-peep scramble mode. No key required — up to 10 user codes.",
        "image_path": "img/products/keypad-door-lock.svg",
        "price": Decimal("199.00"),
        "stock_quantity": 7,
    },
    # --- Accessories ---
    {
        "name": "Window Alarm",
        "slug": "window-alarm",
        "category": "Accessories",
        "description": "Battery-powered 100dB alert for sliding windows and frames. Easy peel-and-stick installation.",
        "image_path": "img/products/window-alarm.svg",
        "price": Decimal("39.00"),
        "stock_quantity": 8,
    },
    {
        "name": "Garage Remote",
        "slug": "garage-remote",
        "category": "Accessories",
        "description": "Universal remote replacement for supported garage door systems. Programs in under 60 seconds.",
        "image_path": "img/products/garage-remote.svg",
        "price": Decimal("59.00"),
        "stock_quantity": 5,
    },
    {
        "name": "Door Chain Lock",
        "slug": "door-chain-lock",
        "category": "Accessories",
        "description": "Secondary security chain for entry doors. Stainless steel construction, allows partial door opening.",
        "image_path": "img/products/door-chain-lock.svg",
        "price": Decimal("19.90"),
        "stock_quantity": 25,
    },
    {
        "name": "Wide-Angle Door Viewer",
        "slug": "wide-angle-door-viewer",
        "category": "Accessories",
        "description": "200° wide-angle peephole viewer for entry doors. Fits doors 35–70mm thick.",
        "image_path": "img/products/wide-angle-door-viewer.svg",
        "price": Decimal("24.90"),
        "stock_quantity": 20,
    },
    {
        "name": "Door Reinforcement Kit",
        "slug": "door-reinforcement-kit",
        "category": "Accessories",
        "description": "Heavy-duty strike plate with 3-inch screws. Significantly improves kick-in resistance on standard door frames.",
        "image_path": "img/products/door-reinforcement-kit.svg",
        "price": Decimal("39.00"),
        "stock_quantity": 14,
    },
    # --- Keys & Storage ---
    {
        "name": "Wall-Mount Key Safe",
        "slug": "wall-mount-key-safe",
        "category": "Keys & Storage",
        "description": "Weatherproof wall-mounted key safe with 4-digit resettable combination. Holds up to 5 keys.",
        "image_path": "img/products/wall-mount-key-safe.svg",
        "price": Decimal("69.00"),
        "stock_quantity": 9,
    },
    {
        "name": "Key Organizer Wallet",
        "slug": "key-organizer-wallet",
        "category": "Keys & Storage",
        "description": "Slim folding key holder for up to 6 keys. Eliminates pocket bulk and key jingle.",
        "image_path": "img/products/key-organizer-wallet.svg",
        "price": Decimal("14.90"),
        "stock_quantity": 35,
    },
    {
        "name": "Magnetic Key Holder",
        "slug": "magnetic-key-holder",
        "category": "Keys & Storage",
        "description": "Strong magnetic key hider for under-car or behind-cabinet mounting. Weatherproof casing.",
        "image_path": "img/products/magnetic-key-holder.svg",
        "price": Decimal("9.90"),
        "stock_quantity": 40,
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

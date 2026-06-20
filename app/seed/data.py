"""Demo/seed data — the single source of truth for `flask seed`.

Everything the seed runners need lives here as plain data structures so demo
content can be edited in one place instead of across three scripts.
"""
import os
from datetime import datetime, timezone
from decimal import Decimal


def staff_seed_data():
    """Initial staff accounts (2 Admins + 2 Technicians).

    Credentials come from ``SEED_*`` environment variables when present, with
    local-dev fallbacks otherwise. Read at call time so env changes take effect
    without re-importing.
    """
    return [
        {
            "role": "Admin",
            "username": os.environ.get("SEED_ADMIN1_USERNAME", "admin1"),
            "email": os.environ.get("SEED_ADMIN1_EMAIL", "admin1@teolocksmith.com"),
            "password": os.environ.get("SEED_ADMIN1_PASSWORD", "ChangeMe!Admin1"),
        },
        {
            "role": "Admin",
            "username": os.environ.get("SEED_ADMIN2_USERNAME", "admin2"),
            "email": os.environ.get("SEED_ADMIN2_EMAIL", "admin2@teolocksmith.com"),
            "password": os.environ.get("SEED_ADMIN2_PASSWORD", "ChangeMe!Admin2"),
        },
        {
            "role": "Technician",
            "username": os.environ.get("SEED_TECH1_USERNAME", "tech1"),
            "email": os.environ.get("SEED_TECH1_EMAIL", "tech1@teolocksmith.com"),
            "password": os.environ.get("SEED_TECH1_PASSWORD", "ChangeMe!Tech1"),
        },
        {
            "role": "Technician",
            "username": os.environ.get("SEED_TECH2_USERNAME", "tech2"),
            "email": os.environ.get("SEED_TECH2_EMAIL", "tech2@teolocksmith.com"),
            "password": os.environ.get("SEED_TECH2_PASSWORD", "ChangeMe!Tech2"),
        },
    ]


PRODUCTS = [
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


# Demo accounts for the service-jobs scenario. `other_*` exist to exercise
# ownership / IDOR checks (their data must NOT surface for the temp technician).
DEMO_USERS = {
    "technician": {
        "email": "temp.tech@example.com",
        "username": "temptech",
        "role": "Technician",
        "password": "TempTechPass123!",
        "full_name": "Temp Technician",
    },
    "customer": {
        "email": "temp.customer@example.com",
        "username": "tempcustomer",
        "role": "Customer",
        "password": "TempCustomerPass123!",
        "full_name": "Temp Customer",
    },
    "admin": {
        "email": "temp.admin@example.com",
        "username": "tempadmin",
        "role": "Admin",
        "password": "TempAdminPass123!",
        "full_name": "Temp Admin",
    },
    "other_customer": {
        "email": "other.customer@example.com",
        "username": "othercustomer",
        "role": "Customer",
        "password": "OtherCustomerPass123!",
        "full_name": "Other Customer",
    },
    "other_technician": {
        "email": "other.tech@example.com",
        "username": "othertech",
        "role": "Technician",
        "password": "OtherTechPass123!",
        "full_name": "Other Technician",
    },
}


# Jobs for the temp customer, all assigned to the temp technician.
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
        "service_type": "Door Rekeying",
        "scheduled_at": datetime(2026, 6, 16, 15, 0, tzinfo=timezone.utc),
        "status": "completed",
        "customer_address": "32 Review Road",
        "lock_specification": "Rekey front door cylinder",
    },
    {
        "service_type": "Window Lock Repair",
        "scheduled_at": datetime(2026, 6, 17, 10, 45, tzinfo=timezone.utc),
        "status": "completed",
        "customer_address": "64 Review Road",
        "lock_specification": "Repair sliding window latch",
    },
    {
        "service_type": "Smart Lock Installation",
        "scheduled_at": datetime(2026, 6, 15, 11, 0, tzinfo=timezone.utc),
        "status": "cancelled",
        "customer_address": "7 Condo View",
        "lock_specification": "Wi-Fi smart lock",
    },
]


# A job owned by the other customer/technician — must stay invisible to the
# temp technician (ownership/IDOR check).
OTHER_BOOKING = {
    "service_type": "Other Technician Job",
    "scheduled_at": datetime(2026, 6, 12, 13, 0, tzinfo=timezone.utc),
    "status": "assigned",
    "customer_address": "99 Hidden Road",
    "lock_specification": "Should not appear for temp technician",
}


# Product orders for the temp customer, referenced by product slug.
DEMO_PRODUCT_ORDERS = [
    {
        "shipping_address": "123 Demo Street",
        "status": "completed",
        "items": [
            {"slug": "classic-deadbolt", "quantity": 1},
            {"slug": "indoor-padlock", "quantity": 2},
        ],
    },
    {
        "shipping_address": "45 Workshop Lane",
        "status": "completed",
        "items": [
            {"slug": "garage-remote", "quantity": 1},
            {"slug": "window-alarm", "quantity": 1},
        ],
    },
    {
        "shipping_address": "88 HDB Avenue",
        "status": "pending",
        "items": [
            {"slug": "smart-deadbolt", "quantity": 1},
        ],
    },
]

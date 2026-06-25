import os
import secrets
import sys
from datetime import datetime, timezone
from decimal import Decimal

from dotenv import load_dotenv
from flask import request
from sqlalchemy import text

# Add the project root to the Python path to allow for absolute imports
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# Load environment variables from .env file before initializing the app
load_dotenv()

# Import your Flask app factory or instance. 
# Adjust this import if your app is instantiated differently (e.g., `from wsgi import app`)
from app import create_app
from app.extensions import db
from app.models import Booking, Order
from app.models.user import User
from app.blueprints.service import activate_emergency_booking
from app.services import audit_log

def _simulate_checkout_process(user: User, booking: Booking) -> Order:
    """
    Simulates the checkout process that creates an Order and its audit log.

    In a real application, this logic would live within the commerce/payment
    blueprint and be triggered by a successful payment. This helper function
    mimics that system behavior for our backend simulation.
    """
    # This simulates the commerce blueprint creating an order for the $5 deposit
    order = Order(
        customer_id=user.id,
        total_amount=Decimal("5.00"),
        shipping_address=booking.customer_address,
    )
    db.session.add(order)
    db.session.commit()
    print(f"[+] Created order for deposit: {order.id}")

    # Manually log the ORDER_CREATED event, as the commerce blueprint would.
    # This is necessary because we are bypassing the real checkout endpoint.
    audit_log(
        actor_id=user.id,
        action="ORDER_CREATED",
        target_type="order",
        target_id=order.id,
        source_ip=request.remote_addr,
        user_agent=request.user_agent.string,
        details={"item_count": 1, "product_ids": [], "total_amount": "5.00"},
    )
    print("[+] Logged ORDER_CREATED event")
    return order

def run_live_simulation():
    app = create_app()
    
    # Sanity check: Ensure we are connected to PostgreSQL, not SQLite
    db_uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
    if 'sqlite' in db_uri:
        print("[-] ERROR: Connected to SQLite instead of PostgreSQL!")
        print("[-] Make sure your .env file is loaded and SQLALCHEMY_DATABASE_URI is set.")
        print("[-] Try running this script INSIDE your docker container instead.")
        return

    # We run this inside the REAL application context, not a test context
    with app.app_context():
        print("--- Starting Live Emergency Simulation ---")
        
        # 1. Find or create the simulated customer in the REAL database
        user = User.query.filter_by(email="live_sim@example.com").first()
        if not user:
            print("[+] User not found. Creating new live test user...")
            password = secrets.token_urlsafe(16)
            user = User(username="live_sim_customer", email="live_sim@example.com", role="Customer", is_active=True, is_verified=True)
            user.set_password(password)  # nosemgrep: python.django.security.audit.unvalidated-password.unvalidated-password -- Flask app, set_password uses argon2-cffi; password is cryptographically random (secrets.token_urlsafe), not user input
            db.session.add(user)
            db.session.commit()
            print(f"[+] Created live test user: {user.id}")
        else:
            print(f"[+] Found existing live test user: {user.id}")

        # 2. Create the pending emergency booking in the REAL database
        booking = Booking(
            customer_id=user.id,
            service_type="Emergency Lockout",
            scheduled_at=datetime.now(timezone.utc),
            status="pending_payment",
            customer_address="999 Real Environment Blvd",
            lock_specification="Live Database Test Lock"
        )
        db.session.add(booking)
        db.session.commit()
        print(f"[+] Created pending emergency booking: {booking.id}")

        # 3. Simulate checkout: Create Order, log it, and then activate the booking.
        # We use a dummy request context so `request.remote_addr` in the audit logger doesn't crash
        with app.test_request_context(
            "/checkout-callback", environ_base={"REMOTE_ADDR": "127.0.0.1"}
        ):
            # This step programmatically creates the Order and its audit log,
            # mimicking what the real checkout/payment process would do.
            _simulate_checkout_process(user, booking)

            # This triggers the REAL Telegram message and EMERGENCY_DISPATCH_ACTIVATED log
            activate_emergency_booking(booking.id)
            
        print("[+] Emergency booking activated successfully!")
        print("--- Simulation Complete: Check your Telegram and your Docker database! ---")

        # --- FETCHING LATEST AUDIT LOGS FROM THE DATABASE ---
        # This is the correct way to query the DB from within the app context,
        # instead of shelling out to a docker command that doesn't exist in the container.
        print("\n--- FETCHING LATEST AUDIT LOGS FROM DATABASE ---")
        log_query = text("SELECT occurred_at, action, target_type, target_id, actor_id, source_ip, details FROM audit_logs ORDER BY occurred_at DESC LIMIT 20;")
        logs = db.session.execute(log_query).fetchall()
        
        print(f"{'Occurred At':<27} | {'Action':<30} | {'Target ID'}")
        print("-" * 100)
        for log in logs:
            # log is a tuple, e.g., (occurred_at, action, target_type, target_id, ...)
            print(f"{str(log[0]):<27} | {log[1]:<30} | {log[3]}")
        print("-" * 100, "\n")


if __name__ == "__main__":
    run_live_simulation()

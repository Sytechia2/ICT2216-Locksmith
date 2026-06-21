"""Emergency lockout request (creates a pending-payment booking, charged at checkout)."""
from datetime import datetime, timezone

from flask import abort, flash, jsonify, redirect, request, url_for

from app.extensions import db
from app.models import Booking
from app.security.decorators import role_required

from . import service_bp
from ._helpers import _current_user


@service_bp.post("/emergency-lockout")
@role_required("Customer")
def emergency_lockout():
    user = _current_user()
    if not user:
        abort(401)

    # Dispatches emergency transactions directly to the platform pool database queue.
    payload = request.form or request.get_json(silent=True) or {}
    customer_address = payload.get("customer_address")
    lock_specification = payload.get("lock_specification", "Not Provided")

    if not customer_address:
        if request.form:
            flash("A verifiable address is required for emergency dispatch.")
            return redirect(url_for("service.index"))
        return jsonify({"error": "customer_address is required"}), 400

    booking = Booking(
        customer_id=user.id,
        service_type="Emergency Lockout",
        scheduled_at=datetime.now(timezone.utc),
        status="pending_payment",
        customer_address=customer_address,
        lock_specification=lock_specification,
    )
    db.session.add(booking)
    db.session.commit()

    flash("Emergency dispatch fee added to your checkout session. Complete payment to alert operators.")
    return redirect(url_for("commerce.cart"))

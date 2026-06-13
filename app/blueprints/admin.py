from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..models.service import Booking, Job
from ..models.user import User
from ..security.decorators import role_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.get("/bookings")
@role_required("Admin")
def pending_bookings():
    bookings = (
        Booking.query
        .filter_by(status="pending")
        .order_by(Booking.scheduled_at.asc())
        .all()
    )
    technicians = (
        User.query
        .filter_by(role="Technician", is_active=True)
        .order_by(User.username.asc())
        .all()
    )
    return render_template(
        "admin/bookings.html",
        title="Assign Jobs",
        bookings=bookings,
        technicians=technicians,
    )


@admin_bp.post("/bookings/<booking_id>/assign")
@role_required("Admin")
def assign_booking(booking_id):
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.status != "pending":
        abort(404)

    technician_id = request.form.get("technician_id", "").strip()
    if not technician_id:
        flash("Please select a technician.")
        return redirect(url_for("admin.pending_bookings"))

    technician = db.session.get(User, technician_id)
    if technician is None or technician.role != "Technician":
        abort(400)

    booking.status = "confirmed"
    job = Job(
        booking_id=booking.id,
        technician_id=technician.id,
        status="assigned",
    )
    db.session.add(job)
    db.session.commit()

    flash(f"Booking assigned to {technician.username}.")
    return redirect(url_for("admin.pending_bookings"))

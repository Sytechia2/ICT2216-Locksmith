"""Review moderation queue.

Clean reviews are auto-approved at submission time; profanity-flagged reviews
land here as "flagged" for an admin to approve (publish), reject, or edit.
"""
from flask import abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import select

from app.extensions import db
from app.models import Review
from app.security.decorators import role_required
from app.security.input_limits import REVIEW_BODY_MAX, too_long
from app.services import audit_log

from . import admin_bp
from ._helpers import _get_review_or_404


@admin_bp.get("/reviews")
@role_required("Admin")
def review_queue():
    flagged_reviews = db.session.scalars(
        select(Review)
        .where(Review.status == Review.STATUS_FLAGGED)
        .order_by(Review.created_at.asc())
    ).all()
    return render_template(
        "admin/reviews.html",
        title="Review moderation",
        flagged_reviews=flagged_reviews,
    )


@admin_bp.post("/reviews/<review_id>/approve")
@role_required("Admin")
def approve_review(review_id):
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)
    review.status = Review.STATUS_APPROVED
    db.session.commit()
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_approved",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": "flagged", "new_status": review.status},
    )
    flash("Review approved and published.")
    return redirect(url_for("admin.review_queue"))


@admin_bp.post("/reviews/<review_id>/reject")
@role_required("Admin")
def reject_review(review_id):
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)
    review.status = Review.STATUS_REJECTED
    db.session.commit()
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_rejected",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": "flagged", "new_status": review.status},
    )
    flash("Review rejected.")
    return redirect(url_for("admin.review_queue"))


@admin_bp.post("/reviews/<review_id>/edit")
@role_required("Admin")
def edit_review(review_id):
    """Admin edits a flagged review's text (e.g. to remove the offending
    content) and publishes the cleaned version. Logged like approve/reject."""
    review = _get_review_or_404(review_id)
    if review.status != Review.STATUS_FLAGGED:
        abort(400)

    new_body = request.form.get("body", "").strip()
    if not new_body:
        flash("Review text cannot be empty.")
        return redirect(url_for("admin.review_queue"))
    if too_long(new_body, REVIEW_BODY_MAX):
        flash(f"Review text cannot exceed {REVIEW_BODY_MAX} characters.")
        return redirect(url_for("admin.review_queue"))

    previous_status = review.status
    review.body = new_body
    review.status = Review.STATUS_APPROVED

    # SR-16: editing is a moderation decision — logged like the others.
    # audit_log commits the session, persisting the edit atomically.
    audit_log(
        actor_id=session["user_id"],
        action="review.moderation_edited",
        target_type="Review",
        target_id=review.id,
        source_ip=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
        details={"previous_status": previous_status, "new_status": review.status, "body_edited": True},
    )
    flash("Review edited and published.")
    return redirect(url_for("admin.review_queue"))

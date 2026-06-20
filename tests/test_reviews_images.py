"""Optional review image upload (W7-02).

Uploads reuse the shared Pillow re-encode path: images are saved, EXIF is
stripped on re-encode, and magic-byte mismatches are rejected.
"""
import io

from PIL import Image

from app.extensions import db
from app.models import AuditLog, Review

from tests._review_helpers import (
    _create_completed_product_order,
    _create_user,
    _jpeg_upload_with_exif,
    _login,
    _png_upload,
    _product_payload,
)


def test_product_review_can_attach_optional_image(app, client, tmp_path, monkeypatch):
    from app.blueprints import reviews as reviews_module

    monkeypatch.setattr(reviews_module, "REVIEW_UPLOAD_DIR", str(tmp_path))
    cid, sv = _create_user(app, "review_img", "review_img@example.com")
    product_id = _create_completed_product_order(app, cid, name="Image Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data={**_product_payload(product_id), "image": (_png_upload(), "review.png")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    with app.app_context():
        review = db.session.query(Review).filter_by(customer_id=cid).one()
        assert review.image_path is not None
        assert (tmp_path / review.image_path).exists()
        entry = db.session.query(AuditLog).filter_by(action="review.created").one()
        assert entry.details["image_attached"] is True


def test_jpeg_review_image_is_reencoded_without_exif(app, client, tmp_path, monkeypatch):
    from app.blueprints import reviews as reviews_module

    monkeypatch.setattr(reviews_module, "REVIEW_UPLOAD_DIR", str(tmp_path))
    cid, sv = _create_user(app, "review_exif", "review_exif@example.com")
    product_id = _create_completed_product_order(app, cid, name="Exif Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data={**_product_payload(product_id), "image": (_jpeg_upload_with_exif(), "review.jpg")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 302
    with app.app_context():
        review = db.session.query(Review).filter_by(customer_id=cid).one()
        saved_image = Image.open(tmp_path / review.image_path)
        assert saved_image.getexif() == {}


def test_review_image_upload_rejects_magic_byte_mismatch(app, client, tmp_path, monkeypatch):
    from app.blueprints import reviews as reviews_module

    monkeypatch.setattr(reviews_module, "REVIEW_UPLOAD_DIR", str(tmp_path))
    cid, sv = _create_user(app, "review_bad", "review_bad@example.com")
    product_id = _create_completed_product_order(app, cid, name="Bad Image Lock")
    _login(client, cid, sv)

    resp = client.post(
        "/reviews/new",
        data={**_product_payload(product_id), "image": (io.BytesIO(b"not an image"), "review.png")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 400
    with app.app_context():
        assert db.session.query(Review).count() == 0

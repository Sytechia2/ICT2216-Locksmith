"""Image upload validation (SR-17).

Unit tests for the shared upload guard ``save_reencoded_image``, which every
image upload route (review images, job photos) funnels through. The endpoint
suites prove the routes call the guard and translate its failure into the right
HTTP status; here we pin the guard's own decision rules so a regression in any
single rule is caught directly and deterministically:

* extension allowlist
* magic-byte / extension agreement (content sniffing)
* maximum file size
* maximum dimensions (the decompression-bomb ceiling)
* EXIF stripping via re-encode
"""
import io

import pytest
from PIL import Image

from app.services.image_uploads import (
    MAX_IMAGE_DIMENSION,
    MAX_IMAGE_SIZE,
    save_reencoded_image,
)


class _Upload:
    """Minimal stand-in for a Werkzeug FileStorage (filename + stream)."""

    def __init__(self, filename, data):
        self.filename = filename
        self._stream = io.BytesIO(data)

    # save_reencoded_image only uses read/seek/tell on the file object.
    def read(self, *a):
        return self._stream.read(*a)

    def seek(self, *a):
        return self._stream.seek(*a)

    def tell(self):
        return self._stream.tell()


def _png_bytes(width=8, height=8):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buf, format="PNG")
    return buf.getvalue()


def _jpeg_with_exif():
    buf = io.BytesIO()
    image = Image.new("RGB", (8, 8), "white")
    exif = Image.Exif()
    exif[0x010E] = "secret location metadata"
    image.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def test_valid_png_is_saved(tmp_path):
    name = save_reencoded_image(_Upload("photo.png", _png_bytes()), str(tmp_path))
    assert (tmp_path / name).exists()
    assert name.endswith(".png")


def test_disallowed_extension_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="Invalid file type"):
        save_reencoded_image(_Upload("payload.gif", _png_bytes()), str(tmp_path))


def test_extension_with_no_dot_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="Invalid file type"):
        save_reencoded_image(_Upload("noextension", _png_bytes()), str(tmp_path))


def test_magic_byte_mismatch_is_rejected(tmp_path):
    # .png name but the bytes are not a PNG.
    with pytest.raises(ValueError, match="does not match"):
        save_reencoded_image(_Upload("fake.png", b"not an image at all"), str(tmp_path))


def test_oversize_file_is_rejected(tmp_path):
    payload = b"\x89PNG\r\n\x1a\n" + b"0" * (MAX_IMAGE_SIZE + 1)
    with pytest.raises(ValueError, match="5 MB or smaller"):
        save_reencoded_image(_Upload("huge.png", payload), str(tmp_path))


def test_empty_file_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="valid image"):
        save_reencoded_image(_Upload("empty.png", b""), str(tmp_path))


def test_oversize_dimensions_are_rejected(tmp_path):
    """A small file that expands to huge pixel dimensions (a decompression bomb)
    is stopped by the dimension ceiling, not by file size."""
    oversized = _png_bytes(MAX_IMAGE_DIMENSION + 1, MAX_IMAGE_DIMENSION + 1)
    # Solid-colour PNG compresses tiny, so it sails past the size check.
    assert len(oversized) <= MAX_IMAGE_SIZE
    with pytest.raises(ValueError, match="dimensions"):
        save_reencoded_image(_Upload("bomb.png", oversized), str(tmp_path))


def test_jpeg_is_reencoded_without_exif(tmp_path):
    name = save_reencoded_image(_Upload("trip.jpg", _jpeg_with_exif()), str(tmp_path))
    saved = Image.open(tmp_path / name)
    assert saved.getexif() == {}

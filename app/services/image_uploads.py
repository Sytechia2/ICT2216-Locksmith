import os
import uuid

from PIL import Image, UnidentifiedImageError
from werkzeug.utils import secure_filename


ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_IMAGE_DIMENSION = 4000


def verify_magic_bytes(file_stream, extension: str) -> bool:
    header = file_stream.read(12)
    file_stream.seek(0)
    ext = extension.lower()

    if ext in {"jpg", "jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "webp":
        return header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    return False


def save_reencoded_image(uploaded_file, upload_dir: str) -> str:
    filename = secure_filename(uploaded_file.filename or "")
    file_ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if file_ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Invalid file type. Upload JPG, JPEG, PNG, or WEBP.")

    uploaded_file.seek(0, os.SEEK_END)
    file_length = uploaded_file.tell()
    uploaded_file.seek(0)
    if file_length <= 0:
        raise ValueError("Choose a valid image file.")
    if file_length > MAX_IMAGE_SIZE:
        raise ValueError("Image must be 5 MB or smaller.")

    if not verify_magic_bytes(uploaded_file, file_ext):
        raise ValueError("Image content does not match the file extension.")

    try:
        image = Image.open(uploaded_file)
        image.load()
    except UnidentifiedImageError as exc:
        raise ValueError("Could not read the uploaded image.") from exc

    width, height = image.size
    if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
        raise ValueError("Image dimensions must be 4000 x 4000 px or smaller.")

    try:
        os.makedirs(upload_dir, exist_ok=True)
    except OSError as exc:
        raise ValueError("Upload storage is not writable.") from exc

    clean_filename = f"{uuid.uuid4()}.{file_ext}"
    destination = os.path.join(upload_dir, clean_filename)

    try:
        if file_ext in {"jpg", "jpeg"}:
            if image.mode not in {"RGB", "L"}:
                image = image.convert("RGB")
            image.save(destination, format="JPEG")
        elif file_ext == "png":
            image.save(destination, format="PNG")
        else:
            image.save(destination, format="WEBP")
    except OSError as exc:
        raise ValueError("Upload storage is not writable.") from exc

    return clean_filename

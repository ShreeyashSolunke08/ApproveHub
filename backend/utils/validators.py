"""
ApproveHub — Input & Payload Validation Utilities
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Deep file inspection validating MIME types, header magic bytes (%PDF-),
and maximum byte thresholds for secure institutional document uploads.

Author: Shreeyash Solunke
Institution: VIT Pune, Department of Information Technology
"""

import os
from io import BytesIO
from PIL import Image


def sanitize_and_save_image(raw_bytes, output_path, max_bytes=5 * 1024 * 1024, max_dim=1024, output_format="PNG"):
    """
    Validates, strips metadata/EXIF, and re-encodes an uploaded image using Pillow.
    Prevents polyglot/embedded script payloads and enforces size/dimension bounds.
    """
    if not raw_bytes or len(raw_bytes) > max_bytes:
        raise ValueError(f"Image size must be between 1 byte and {max_bytes // (1024 * 1024)} MB.")

    with Image.open(BytesIO(raw_bytes)) as probe:
        probe.verify()

    with Image.open(BytesIO(raw_bytes)) as img:
        if output_format.upper() == "PNG":
            clean = img.convert("RGBA")
        else:
            clean = img.convert("RGB")
        clean.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        clean.save(output_path, format=output_format.upper(), optimize=True)
    return output_path


def validate_pdf_file(file_storage, max_bytes=10 * 1024 * 1024):
    """
    Validates uploaded file:
    1. Checks filename extension (.pdf)
    2. Validates PDF magic bytes (%PDF-) to reject disguised binaries/scripts.
    3. Verifies file size does not exceed max_bytes.
    """
    if not file_storage or not file_storage.filename:
        return False, "No file selected."

    filename = file_storage.filename.lower()
    if not filename.endswith(".pdf"):
        return False, "Invalid file format. Only official PDF documents are accepted."

    # Read first 1024 bytes to check magic header and size
    header = file_storage.read(1024)
    file_storage.seek(0, os.SEEK_END)
    file_size = file_storage.tell()
    file_storage.seek(0)  # Reset cursor for subsequent save

    if file_size > max_bytes:
        return False, f"File size exceeds limit ({max_bytes / (1024 * 1024):.0f} MB)."

    if not header.startswith(b"%PDF-"):
        return False, "File is corrupted or not a valid PDF document (magic bytes mismatch)."

    return True, "Valid PDF file."


def sanitize_pdf_file(pdf_path):
    """
    Re-serialize an uploaded PDF via PyMuPDF (garbage collection + stream cleaning)
    to strip unused/malicious embedded objects and normalize structure.
    """
    import pymupdf
    tmp_path = f"{pdf_path}.clean.tmp"
    try:
        doc = pymupdf.open(pdf_path)
        doc.save(tmp_path, garbage=4, clean=True, deflate=True)
        doc.close()
        os.replace(tmp_path, pdf_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass

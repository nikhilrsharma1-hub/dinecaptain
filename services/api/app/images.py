"""Small pictures (logos, dish photos): checked by their file signature, size-limited, stored in the database."""

import base64
import binascii

from fastapi import Response

from .errors import ApiError

MAX_BYTES = 256 * 1024
MAGIC = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff", "image/webp": b"RIFF"}


def decode(kind: str, data: str, field: str) -> bytes:
    """The picture's bytes, or a 422 naming the field. The browser re-encodes pictures before upload."""
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(422, "validation_error", "That picture couldn't be read.", {field: "Choose a PNG, JPEG or WebP picture."}) from None
    if not raw or len(raw) > MAX_BYTES:
        raise ApiError(422, "validation_error", "That picture is too large.", {field: "Use a picture under 256 KB."})
    if not raw.startswith(MAGIC[kind]) or (kind == "image/webp" and raw[8:12] != b"WEBP"):
        raise ApiError(
            422, "validation_error", "That file isn't the picture type it claims to be.", {field: "Choose a PNG, JPEG or WebP picture."}
        )
    return raw


def serve(data: bytes, kind: str) -> Response:
    """A public picture: exact type, never sniffed, cached for a year (a new upload gets a new address)."""
    return Response(
        bytes(data),
        media_type=kind,
        headers={
            "cache-control": "public, max-age=31536000, immutable",
            "x-content-type-options": "nosniff",
            "content-security-policy": "default-src 'none'",
        },
    )

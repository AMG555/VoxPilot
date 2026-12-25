from __future__ import annotations

import base64
import binascii
import json
import uuid
from typing import Any

MAX_IMAGES_PER_MESSAGE = 4
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 8 * 1024 * 1024

ALLOWED_IMAGE_TYPES: tuple[str, ...] = (
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
)


class AttachmentError(ValueError):
    """Structured image-attachment validation error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _matches_magic(media_type: str, raw: bytes) -> bool:
    if media_type == "image/png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if media_type == "image/jpeg":
        return raw.startswith(b"\xff\xd8\xff")
    if media_type == "image/webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    if media_type == "image/gif":
        return raw.startswith((b"GIF87a", b"GIF89a"))
    return False


def validate_attachments(raw_attachments: Any) -> list[dict[str, Any]]:
    """Validate client-supplied image attachments and return normalized records.

    Rejects anything invalid before a user message is persisted. Never echoes
    image bytes in error messages.
    """
    if raw_attachments is None:
        return []
    if not isinstance(raw_attachments, list):
        raise AttachmentError("INVALID_ATTACHMENT", "attachments must be a list")
    if len(raw_attachments) > MAX_IMAGES_PER_MESSAGE:
        raise AttachmentError(
            "INVALID_ATTACHMENT",
            f"Too many images: max {MAX_IMAGES_PER_MESSAGE} per message",
        )

    normalized: list[dict[str, Any]] = []
    total_bytes = 0
    for index, item in enumerate(raw_attachments, start=1):
        description = f"Attachment {index}"
        if not isinstance(item, dict):
            raise AttachmentError("INVALID_ATTACHMENT", f"{description} is not an object")
        media_type_raw = item.get("media_type")
        if not isinstance(media_type_raw, str):
            raise AttachmentError("INVALID_ATTACHMENT", f"{description} is missing media_type")
        media_type = media_type_raw.strip().lower()
        if media_type not in ALLOWED_IMAGE_TYPES:
            raise AttachmentError(
                "INVALID_ATTACHMENT",
                f"{description} has unsupported media type; use PNG, JPEG, WebP, or GIF",
            )
        data_raw = item.get("data_base64")
        if not isinstance(data_raw, str) or not data_raw.strip():
            raise AttachmentError(
                "INVALID_ATTACHMENT", f"{description} is missing base64 image data"
            )
        compact = "".join(data_raw.split())
        # Reject obviously oversized payloads before decoding.
        max_encoded_chars = ((MAX_IMAGE_BYTES + 2) // 3) * 4 + 4
        if len(compact) > max_encoded_chars:
            raise AttachmentError(
                "INVALID_ATTACHMENT", f"{description} exceeds the 4 MB image limit"
            )
        try:
            decoded = base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise AttachmentError(
                "INVALID_ATTACHMENT", f"{description} has invalid base64 data"
            ) from exc
        size_bytes = len(decoded)
        if size_bytes == 0:
            raise AttachmentError("INVALID_ATTACHMENT", f"{description} is empty")
        if size_bytes > MAX_IMAGE_BYTES:
            raise AttachmentError(
                "INVALID_ATTACHMENT", f"{description} exceeds the 4 MB image limit"
            )
        total_bytes += size_bytes
        if total_bytes > MAX_TOTAL_IMAGE_BYTES:
            raise AttachmentError(
                "INVALID_ATTACHMENT",
                "Attached images exceed the 8 MB total limit",
            )
        if not _matches_magic(media_type, decoded):
            raise AttachmentError(
                "INVALID_ATTACHMENT",
                f"{description} content does not match its declared media type",
            )
        normalized.append(
            {
                "id": f"att-{uuid.uuid4().hex[:12]}",
                "media_type": media_type,
                "data_base64": compact,
                "size_bytes": size_bytes,
            }
        )
    return normalized


def parse_attachments_json(raw: Any) -> list[dict[str, Any]]:
    """Parse stored ``attachments_json`` defensively into a list of records."""
    if not raw or not isinstance(raw, str):
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    out: list[dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        media_type = item.get("media_type")
        data_base64 = item.get("data_base64")
        if not isinstance(media_type, str) or not isinstance(data_base64, str):
            continue
        if not media_type or not data_base64:
            continue
        size_raw = item.get("size_bytes")
        size_bytes = int(size_raw) if isinstance(size_raw, int | float) else None
        out.append(
            {
                "id": str(item.get("id") or f"att-{uuid.uuid4().hex[:12]}"),
                "media_type": media_type,
                "data_base64": data_base64,
                "size_bytes": size_bytes if size_bytes is not None else 0,
            }
        )
    return out

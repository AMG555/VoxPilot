from __future__ import annotations

import base64

import pytest

from app.services import attachments
from app.services.attachments import (
    ALLOWED_IMAGE_TYPES,
    AttachmentError,
    parse_attachments_json,
    validate_attachments,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 24
WEBP_BYTES = b"RIFF\x24\x00\x00\x00WEBP" + b"\x00" * 20
GIF_BYTES = b"GIF89a" + b"\x00" * 24


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def test_validate_attachments_accepts_supported_images_with_metadata() -> None:
    result = validate_attachments(
        [
            {"media_type": "image/png", "data_base64": _b64(PNG_BYTES)},
            {"media_type": "IMAGE/JPEG", "data_base64": _b64(JPEG_BYTES)},
            {"media_type": "image/webp", "data_base64": _b64(WEBP_BYTES)},
            {"media_type": "image/gif", "data_base64": _b64(GIF_BYTES)},
        ]
    )
    assert len(result) == 4
    assert [item["media_type"] for item in result] == list(ALLOWED_IMAGE_TYPES)
    for item in result:
        assert item["id"].startswith("att-")
        assert len(item["id"]) == 16
        assert item["size_bytes"] > 0
    assert validate_attachments(None) == []
    assert validate_attachments([]) == []


@pytest.mark.parametrize(
    "payload",
    [
        "not-a-list",
        ["not-an-object"],
        [{"media_type": "image/bmp", "data_base64": _b64(PNG_BYTES)}],
        [{"media_type": "image/png", "data_base64": ""}],
        [{"media_type": "image/png", "data_base64": "!!!not-base64!!!"}],
        [{"media_type": "image/png", "data_base64": _b64(JPEG_BYTES)}],
        [{"media_type": "image/jpeg", "data_base64": _b64(PNG_BYTES)}],
        [{"media_type": "image/webp", "data_base64": _b64(b"RIFFxxxxNOPE" + b"\x00" * 8)}],
        [{"media_type": "image/gif", "data_base64": _b64(b"GIF00")}],
        [{"data_base64": _b64(PNG_BYTES)}],
        [{"media_type": "image/png"}],
    ],
)
def test_validate_attachments_rejects_invalid_items(payload: object) -> None:
    with pytest.raises(AttachmentError) as exc_info:
        validate_attachments(payload)
    assert exc_info.value.code == "INVALID_ATTACHMENT"
    assert exc_info.value.message


def test_validate_attachments_rejects_count_size_and_total_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    too_many = [
        {"media_type": "image/png", "data_base64": _b64(PNG_BYTES)} for _ in range(5)
    ]
    with pytest.raises(AttachmentError, match="Too many images"):
        validate_attachments(too_many)

    monkeypatch.setattr(attachments, "MAX_IMAGE_BYTES", 64)
    monkeypatch.setattr(attachments, "MAX_TOTAL_IMAGE_BYTES", 60)
    # Oversized declared payload rejected before decoding and without echoing bytes.
    with pytest.raises(AttachmentError) as exc_info:
        validate_attachments(
            [
                {
                    "media_type": "image/png",
                    "data_base64": _b64(b"\x89PNG\r\n\x1a\n" + b"x" * 100),
                }
            ]
        )
    assert "exceeds the 4 MB image limit" in exc_info.value.message
    with pytest.raises(AttachmentError, match="8 MB total"):
        validate_attachments(
            [
                {"media_type": "image/png", "data_base64": _b64(b"\x89PNG\r\n\x1a\n" + b"x" * 30)},
                {"media_type": "image/png", "data_base64": _b64(b"\x89PNG\r\n\x1a\n" + b"y" * 30)},
            ]
        )


def test_parse_attachments_json_is_defensive() -> None:
    assert parse_attachments_json(None) == []
    assert parse_attachments_json("not json") == []
    assert parse_attachments_json('{"not": "a list"}') == []
    assert parse_attachments_json('[{"media_type": "image/png"}]') == []
    parsed = parse_attachments_json(
        '[{"id": "att-1", "media_type": "image/png", "data_base64": "abc", "size_bytes": 2}, 5]'
    )
    assert parsed == [
        {"id": "att-1", "media_type": "image/png", "data_base64": "abc", "size_bytes": 2}
    ]

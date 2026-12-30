from __future__ import annotations

import pytest

from app.services.tts.engines import OmniVoiceEngine


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("ar-SA", "arb"),
        ("ar", "arb"),
        ("ar-EG", "arz"),
        ("ar-AE", "afb"),
        ("ar-QA", "afb"),
        ("ar-OM", "acx"),
        ("ar-LB", "apc"),
        ("ar-MA", "ary"),
        ("ar-DZ", "arq"),
        ("ar-TN", "aeb"),
        ("ar-LY", "ayl"),
        ("ar-SD", "apd"),
        ("ar-IQ", "acm"),
        ("zh-HK", "yue"),
        ("yue", "yue"),
        ("zh-TW", "zh"),
        ("zh-CN", "zh"),
        ("ml-IN", "ml"),
        ("hi-IN", "hi"),
        ("ta-IN", "ta"),
        ("en-US", "en"),
        ("en-IN", "en"),
        ("ne", "npi"),
        ("tl", "fil"),
        ("jw", "jv"),
        ("zz-ZZ", None),
        ("und", None),
    ],
)
def test_omni_language_mapping(tag: str, expected: str | None) -> None:
    assert OmniVoiceEngine._resolve_language(tag) == expected


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("en-IN", "indian accent"),
        ("en-GB", "british accent"),
        ("en-AU", "australian accent"),
        ("en-CA", "canadian accent"),
        ("en-US", None),
        ("en", None),
        ("ml-IN", None),
        ("ar-EG", None),
        ("zh-HK", None),
        ("zz-ZZ", None),
    ],
)
def test_omni_english_accent_instruct_mapping(tag: str, expected: str | None) -> None:
    assert OmniVoiceEngine._resolve_instruct(tag) == expected

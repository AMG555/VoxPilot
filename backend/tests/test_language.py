from __future__ import annotations

import pytest

from app.services.language import (
    _SPOKEN_LANGUAGE_HINTS,
    LANGUAGE_NAMES,
    UND_LANGUAGE,
    detect_script_hint,
    language_matches,
    language_supported,
    normalize_language_directive,
    normalize_language_tag,
    preview_greeting,
    prompt_directive,
    resolve_language,
    spoken_language_hint,
)


def test_tag_normalization_and_defaults() -> None:
    assert normalize_language_tag("ml") == "ml-IN"
    assert normalize_language_tag("ml_in") == "ml-IN"
    assert normalize_language_tag("en") == "en-US"
    assert normalize_language_tag("pt-br") == "pt-BR"
    assert normalize_language_tag("zh-hant-tw") == "zh-Hant-TW"
    assert normalize_language_tag("auto") == UND_LANGUAGE
    assert normalize_language_directive("auto") == "auto"
    assert normalize_language_directive("") == "auto"
    assert normalize_language_directive("ml") == "ml-IN"
    assert normalize_language_directive("not a tag!") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("നമസ്കാരം", "ml-IN"),
        ("नमस्ते", "hi-IN"),
        ("নমস্কার", "bn-IN"),
        ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "pa-IN"),
        ("નમસ્તે", "gu-IN"),
        ("ନମସ୍କାର", "or-IN"),
        ("வணக்கம்", "ta-IN"),
        ("నమస్కారం", "te-IN"),
        ("ನಮಸ್ಕಾರ", "kn-IN"),
        ("ආයුබෝවන්", "si-LK"),
        ("สวัสดี", "th-TH"),
        ("مرحبا", "ar-SA"),
        ("שלום", "he-IL"),
        ("Привет", "ru-RU"),
        ("Γεια", "el-GR"),
        ("안녕하세요", "ko-KR"),
        ("こんにちは", "ja-JP"),
        ("你好", "zh-CN"),
    ],
)
def test_script_detection_table(text: str, expected: str) -> None:
    hint = detect_script_hint(text)
    assert hint.language_tag == expected
    assert hint.confidence > 0.5


def test_latin_and_mixed_script_handling() -> None:
    latin = detect_script_hint("Hello there")
    assert latin.language_tag is None
    assert latin.confidence == 0.0

    # Balanced scripts tie -> unknown.
    tied = detect_script_hint("നമ नम")
    assert tied.language_tag is None
    assert tied.script == "Mixed"

    # Dominant script wins over minor Latin tokens.
    mixed = detect_script_hint("Hello നമസ്കാരം സുഖമാണോ")
    assert mixed.language_tag == "ml-IN"


def test_resolution_sources_and_override() -> None:
    directive = resolve_language(
        directive="hi-IN", stt_language="ml-IN", stt_probability=0.99, typed=False
    )
    assert (directive.tag, directive.source) == ("hi-IN", "directive")

    stt = resolve_language(directive="auto", stt_language="ml-IN", stt_probability=0.8)
    assert (stt.tag, stt.source) == ("ml-IN", "stt")

    low_prob = resolve_language(
        directive="auto",
        stt_language="ml-IN",
        stt_probability=0.2,
        conversation_language="hi-IN",
    )
    assert (low_prob.tag, low_prob.source) == ("hi-IN", "conversation")

    typed_script = resolve_language(directive="auto", text="നമസ്കാരം", typed=True)
    assert (typed_script.tag, typed_script.source) == ("ml-IN", "script")

    typed_latin = resolve_language(directive="auto", text="Hello", typed=True)
    assert (typed_latin.tag, typed_latin.source) == ("en-US", "default")

    typed_conv = resolve_language(
        directive="auto",
        text="Hello",
        typed=True,
        conversation_language="de-DE",
    )
    assert (typed_conv.tag, typed_conv.source) == ("de-DE", "conversation")


def test_matching_and_display_helpers() -> None:
    assert language_matches("en-US", "en-GB")
    assert language_matches("ml", "ml-IN")
    assert language_matches("*", "ar-SA")
    assert not language_matches("en-US", "ml-IN")
    assert language_supported(["ml-IN", "hi-IN"], "ml-IN")

    prompt = prompt_directive("ml-IN", "script")
    assert "Malayalam" in prompt and "ml-IN" in prompt
    assert "conversational Malayalam" in prompt
    assert "ടാക്സി" in prompt
    greeting = preview_greeting("ml-IN", "Anjali")
    assert "Anjali" in greeting
    assert "നമസ്കാരം" in greeting


def test_spoken_language_hints_cover_dialects_and_register() -> None:
    hindi = prompt_directive("hi-IN", "stt")
    assert "conversational Hindi" in hindi
    assert "Devanagari" in hindi
    assert "polite आप" in hindi

    tamil = spoken_language_hint("ta-IN")
    assert "spoken Tamil" in tamil
    assert "polite நீங்க" in tamil

    egyptian = prompt_directive("ar-EG", "directive")
    assert "Egyptian Arabic" in egyptian
    assert "عامية مصرية" in egyptian

    gulf = spoken_language_hint("ar-AE")
    assert "Gulf Arabic" in gulf

    neutral_arabic = spoken_language_hint("ar-SA")
    assert "Modern Standard Arabic" in neutral_arabic
    assert "أيوه" in neutral_arabic
    assert "Even in a live call" in neutral_arabic
    assert "كمان" in neutral_arabic

    spanish = spoken_language_hint("es-ES")
    assert "default to polite usted" in spanish
    french = spoken_language_hint("fr-FR")
    assert "default polite vous" in french
    german = spoken_language_hint("de-DE")
    assert "default polite Sie" in german

    indian_english = spoken_language_hint("en-IN")
    assert "Indian English" in indian_english

    cantonese = prompt_directive("zh-HK", "directive")
    assert "Cantonese" in cantonese
    assert "Standard Chinese" in cantonese
    assert "no Latin letters" in cantonese

    # Every catalog language has dedicated spoken-style guidance (no generic
    # fallback) and script-qualified tags resolve to their regional hint.
    for primary in LANGUAGE_NAMES:
        tag = normalize_language_tag(primary)
        assert tag.lower() in _SPOKEN_LANGUAGE_HINTS, tag
    assert "Taiwan" in spoken_language_hint("zh-Hant-TW")
    assert "neutral everyday English" in spoken_language_hint("en-US")
    assert "textbook or written prose" in spoken_language_hint("zz-ZZ")

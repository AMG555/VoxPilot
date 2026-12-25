from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.models.voice import VoiceProfileOut
from app.services.language import normalize_language_tag

_EDGE_VOICES_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "edge_voices.json"

EDGE_VOICE_PREFIX = "edge:"


class EdgeVoice(BaseModel):
    model_config = ConfigDict(extra="ignore")

    short_name: str
    name: str
    locale: str
    gender: str
    sample_rate: int = 24000
    description: str = ""


@lru_cache(maxsize=1)
def _load_edge_voices() -> tuple[EdgeVoice, ...]:
    raw: dict[str, Any] = json.loads(_EDGE_VOICES_PATH.read_text(encoding="utf-8"))
    voices = [EdgeVoice.model_validate(item) for item in raw.get("voices", [])]
    return tuple(voices)


def list_edge_voices() -> list[EdgeVoice]:
    return list(_load_edge_voices())


def is_edge_voice_id(voice_id: str) -> bool:
    return voice_id.startswith(EDGE_VOICE_PREFIX) and len(voice_id) > len(EDGE_VOICE_PREFIX)


def edge_short_name(voice_id: str) -> str:
    return voice_id.removeprefix(EDGE_VOICE_PREFIX)


def find_edge_voice(short_name_or_voice_id: str) -> EdgeVoice | None:
    short_name = short_name_or_voice_id.removeprefix(EDGE_VOICE_PREFIX)
    for voice in _load_edge_voices():
        if voice.short_name == short_name:
            return voice
    return None


def edge_voice_for_language(
    language: str,
    *,
    gender: str | None = None,
    prefer_region_match: bool = True,
) -> EdgeVoice | None:
    """Pick the best bundled Edge preset for a BCP-47 tag and optional gender."""
    voices = list_edge_voices()
    normalized = normalize_language_tag(language)
    exact = [v for v in voices if normalize_language_tag(v.locale) == normalized]
    base = normalized.split("-", 1)[0]
    same_base = [v for v in voices if v.locale.split("-", 1)[0].lower() == base]
    candidates = exact if prefer_region_match and exact else (exact or same_base)
    if not candidates:
        return None
    if gender:
        gendered = [v for v in candidates if v.gender.lower() == gender.lower()]
        if gendered:
            candidates = gendered
    return candidates[0] if candidates else None


def edge_gender_matched_voice(
    locale_hint: str,
    *,
    preferred_region: str | None = None,
    gender: str | None = None,
) -> EdgeVoice | None:
    """Find a bundled voice for a script/locale hint, matching gender and region."""
    voices = list_edge_voices()
    base = locale_hint.split("-", 1)[0].lower()
    pool = [v for v in voices if v.locale.split("-", 1)[0].lower() == base]
    if preferred_region:
        region_pool = [
            v
            for v in pool
            if v.locale.split("-")[-1].upper() == preferred_region.upper()
        ]
        if region_pool:
            pool = region_pool
    if gender:
        gendered = [v for v in pool if v.gender.lower() == gender.lower()]
        if gendered:
            return gendered[0]
    return pool[0] if pool else None


def build_edge_presets() -> list[VoiceProfileOut]:
    presets: list[VoiceProfileOut] = []
    for voice in _load_edge_voices():
        presets.append(
            VoiceProfileOut(
                id=f"{EDGE_VOICE_PREFIX}{voice.short_name}",
                name=voice.name,
                source="preset",
                engine_id="edge-tts",
                language=voice.locale,
                gender=voice.gender,
                description=voice.description or "Remote neural preset (no cloning)",
                compatible_engines=["edge-tts"],
                available_engines=["edge-tts"],
                fallback_only=False,
                ready=True,
                created_at="2026-01-01T00:00:00Z",
            )
        )
    return presets


def locale_for_script(script: str, language_tag: str | None) -> str:
    mapping: dict[str, str] = {
        "Malayalam": "ml-IN",
        "Devanagari": "hi-IN",
        "Bengali": "bn-IN",
        "Tamil": "ta-IN",
        "Telugu": "te-IN",
        "Kannada": "kn-IN",
        "Gujarati": "gu-IN",
        "Gurmukhi": "pa-IN",
        "Odia": "or-IN",
        "Arabic": "ar-EG",
        "Hebrew": "he-IL",
        "Cyrillic": "ru-RU",
        "Greek": "el-GR",
        "Hangul": "ko-KR",
        "Kana": "ja-JP",
        "Han": "zh-CN",
        "Latin": "en-IN",
    }


    return mapping.get(script, "en-US")


ScriptKind = Literal["latin", "malayalam", "devanagari", "other"]


def _char_script(ch: str) -> ScriptKind:
    code = ord(ch)
    if ("a" <= ch.lower() <= "z") and code < 0x0250:
        return "latin"
    if 0x0D00 <= code <= 0x0D7F:
        return "malayalam"
    if 0x0900 <= code <= 0x097F:
        return "devanagari"
    if ch.isalpha():
        return "other"
    return "latin"


def segment_mixed_script_text(
    text: str,
    primary_voice: EdgeVoice,
) -> list[tuple[str, str]]:
    """Split mixed-script text into spans assigned to gender-matched Edge voices.

    Malayalam (or other Indic) primary voices reading Latin spans switch to the
    matching-gender English-Indian voice so mixed replies don't garble.
    """
    if not text.strip():
        return []
    primary_lang = primary_voice.locale.split("-", 1)[0].lower()
    primary_is_latin = primary_lang == "en"
    primary_script: ScriptKind = "latin"
    if primary_lang == "ml":
        primary_script = "malayalam"
    elif primary_lang in {"hi", "mr", "ne"}:
        primary_script = "devanagari"

    if primary_is_latin:
        # Latin voice reading non-Latin script: split out the non-Latin spans.
        spans: list[tuple[ScriptKind, str]] = []
        for ch in text:
            kind = _char_script(ch)
            if kind == "latin" or ch.isdigit() or ch.isspace() or not ch.isalnum():
                kind = "latin"
            if spans and spans[-1][0] == kind:
                spans[-1] = (kind, spans[-1][1] + ch)
            else:
                spans.append((kind, ch))
        if all(kind == "latin" for kind, _ in spans):
            return [(text, primary_voice.short_name)]
        out: list[tuple[str, str]] = []
        region = primary_voice.locale.split("-")[-1]
        for kind, span in spans:
            if kind == "latin" or not span.strip():
                out.append((span, primary_voice.short_name))
                continue
            hint = {"malayalam": "ml", "devanagari": "hi"}.get(kind, "hi")
            voice = edge_gender_matched_voice(
                f"{hint}-IN", preferred_region=region, gender=primary_voice.gender
            )
            out.append((span, voice.short_name if voice else primary_voice.short_name))
        return out

    # Non-Latin primary: split out Latin spans and route them to English-Indian voice.
    primary_expected = primary_script
    spans = []
    for ch in text:
        kind = _char_script(ch)
        if not ch.isalnum():
            kind = "latin" if ch.isascii() else primary_expected
        if spans and spans[-1][0] == kind:
            spans[-1] = (kind, spans[-1][1] + ch)
        else:
            spans.append((kind, ch))

    region = primary_voice.locale.split("-")[-1].upper()
    english_region = region if region in {"IN", "GB", "US", "AU", "CA"} else "IN"
    english_voice = edge_gender_matched_voice(
        f"en-{english_region}",
        preferred_region=english_region,
        gender=primary_voice.gender,
    )
    out = []
    for kind, span in spans:
        if kind == "latin" and any(c.isalpha() for c in span):
            short = english_voice.short_name if english_voice else primary_voice.short_name
            out.append((span, short))
        elif kind == "other" and any(c.isalpha() for c in span):
            mapped = edge_voice_for_language(
                locale_for_script("Latin", None) if primary_lang == "en" else primary_voice.locale,
                gender=primary_voice.gender,
            )
            out.append((span, mapped.short_name if mapped else primary_voice.short_name))
        else:
            out.append((span, primary_voice.short_name))

    # Merge adjacent spans using same voice.
    merged: list[tuple[str, str]] = []
    for span, short_name in out:
        if merged and merged[-1][1] == short_name:
            merged[-1] = (merged[-1][0] + span, short_name)
        else:
            merged.append((span, short_name))
    return [(s, v) for s, v in merged if s.strip()]

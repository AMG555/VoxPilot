from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

LanguageSource = Literal["directive", "stt", "script", "conversation", "default"]

DEFAULT_LANGUAGE = "en-US"
UND_LANGUAGE = "und"

DEFAULT_REGION_BY_LANGUAGE: dict[str, str] = {
    "en": "en-US",
    "ml": "ml-IN",
    "hi": "hi-IN",
    "bn": "bn-IN",
    "ta": "ta-IN",
    "te": "te-IN",
    "kn": "kn-IN",
    "gu": "gu-IN",
    "pa": "pa-IN",
    "or": "or-IN",
    "mr": "mr-IN",
    "as": "as-IN",
    "ur": "ur-PK",
    "ar": "ar-SA",
    "he": "he-IL",
    "fa": "fa-IR",
    "ru": "ru-RU",
    "uk": "uk-UA",
    "de": "de-DE",
    "fr": "fr-FR",
    "es": "es-ES",
    "pt": "pt-BR",
    "it": "it-IT",
    "nl": "nl-NL",
    "pl": "pl-PL",
    "tr": "tr-TR",
    "vi": "vi-VN",
    "th": "th-TH",
    "id": "id-ID",
    "ms": "ms-MY",
    "ja": "ja-JP",
    "ko": "ko-KR",
    "zh": "zh-CN",
    "yue": "zh-HK",
    "sw": "sw-KE",
    "da": "da-DK",
    "fi": "fi-FI",
    "el": "el-GR",
    "no": "no-NO",
    "sv": "sv-SE",
}

LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "ml": "Malayalam",
    "hi": "Hindi",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "kn": "Kannada",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "or": "Odia",
    "mr": "Marathi",
    "as": "Assamese",
    "ur": "Urdu",
    "ar": "Arabic",
    "he": "Hebrew",
    "fa": "Persian",
    "ru": "Russian",
    "uk": "Ukrainian",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "pt": "Portuguese",
    "it": "Italian",
    "nl": "Dutch",
    "pl": "Polish",
    "tr": "Turkish",
    "vi": "Vietnamese",
    "th": "Thai",
    "id": "Indonesian",
    "ms": "Malay",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
    "yue": "Cantonese",
    "sw": "Swahili",
    "da": "Danish",
    "fi": "Finnish",
    "el": "Greek",
    "no": "Norwegian",
    "sv": "Swedish",
}

_TAG_RE = re.compile(
    r"^(?P<lang>[A-Za-z]{2,3})(?:[-_](?P<script>[A-Za-z]{4}))?(?:[-_](?P<region>[A-Za-z]{2}|\d{3}))?$"
)

# Unicode ranges for scripts in SPEC-V2 §6.
_SCRIPT_RANGES: tuple[tuple[str, int, int, str | None], ...] = (
    ("Malayalam", 0x0D00, 0x0D7F, "ml-IN"),
    ("Devanagari", 0x0900, 0x097F, "hi-IN"),
    ("Bengali", 0x0980, 0x09FF, "bn-IN"),
    ("Gurmukhi", 0x0A00, 0x0A7F, "pa-IN"),
    ("Gujarati", 0x0A80, 0x0AFF, "gu-IN"),
    ("Odia", 0x0B00, 0x0B7F, "or-IN"),
    ("Tamil", 0x0B80, 0x0BFF, "ta-IN"),
    ("Telugu", 0x0C00, 0x0C7F, "te-IN"),
    ("Kannada", 0x0C80, 0x0CFF, "kn-IN"),
    ("Sinhala", 0x0D80, 0x0DFF, "si-LK"),
    ("Thai", 0x0E00, 0x0E7F, "th-TH"),
    ("Arabic", 0x0600, 0x06FF, "ar-SA"),
    ("Hebrew", 0x0590, 0x05FF, "he-IL"),
    ("Cyrillic", 0x0400, 0x04FF, "ru-RU"),
    ("Greek", 0x0370, 0x03FF, "el-GR"),
    ("Hangul", 0xAC00, 0xD7AF, "ko-KR"),
    ("Hangul", 0x1100, 0x11FF, "ko-KR"),
    ("Kana", 0x3040, 0x30FF, "ja-JP"),
    ("Han", 0x4E00, 0x9FFF, "zh-CN"),
)


@dataclass(frozen=True, slots=True)
class ScriptHint:
    script: str
    language_tag: str | None
    confidence: float


@dataclass(frozen=True, slots=True)
class LanguageResolution:
    tag: str
    source: LanguageSource


def normalize_language_tag(value: str | None) -> str:
    """Normalize a BCP-47-ish tag into canonical internal form, or ``und``."""
    if value is None:
        return UND_LANGUAGE
    raw = value.strip().replace("_", "-")
    if not raw or raw.lower() in {"auto", "und", "unknown"}:
        return UND_LANGUAGE
    match = _TAG_RE.match(raw)
    if not match:
        return UND_LANGUAGE
    lang = match.group("lang").lower()
    script = match.group("script")
    region = match.group("region")
    if region is None:
        default = DEFAULT_REGION_BY_LANGUAGE.get(lang)
        if default is not None:
            default_parts = default.split("-")
            if len(default_parts) == 2:
                region = default_parts[1]
            elif len(default_parts) == 3:
                region = default_parts[2]
        elif lang == "und":
            return UND_LANGUAGE
    parts = [lang]
    if script:
        parts.append(script.capitalize())
    if region:
        parts.append(region.upper())
    return "-".join(parts)


def normalize_language_directive(value: str | None) -> str | None:
    """Return ``auto`` or a canonical BCP-47 tag; ``None`` means invalid."""
    if value is None:
        return "auto"
    raw = value.strip()
    if not raw or raw.lower() == "auto":
        return "auto"
    tag = normalize_language_tag(raw)
    if tag == UND_LANGUAGE:
        return None
    return tag


def base_language(tag: str) -> str:
    normalized = normalize_language_tag(tag)
    if normalized == UND_LANGUAGE:
        return UND_LANGUAGE
    return normalized.split("-", 1)[0].lower()


def language_matches(engine_tag: str, target_tag: str) -> bool:
    """Exact match, same primary subtag, or wildcard ``*``."""
    if engine_tag.strip() == "*" or target_tag.strip() == "*":
        return True
    left = normalize_language_tag(engine_tag)
    right = normalize_language_tag(target_tag)
    if left == UND_LANGUAGE or right == UND_LANGUAGE:
        return left == right
    if left == right:
        return True
    return left.split("-", 1)[0] == right.split("-", 1)[0]


def language_supported(languages: list[str] | tuple[str, ...], target_tag: str) -> bool:
    return any(language_matches(tag, target_tag) for tag in languages)


def language_display_name(tag: str) -> str:
    normalized = normalize_language_tag(tag)
    if normalized == UND_LANGUAGE:
        return "Unknown"
    primary = normalized.split("-", 1)[0]
    return LANGUAGE_NAMES.get(primary, normalized)


def _script_for_char(ch: str) -> tuple[str, str | None] | None:
    code = ord(ch)
    # Latin letters are intentionally not language-guessed.
    if ("a" <= ch.lower() <= "z") and code < 0x0250:
        return ("Latin", None)
    for script, start, end, hint in _SCRIPT_RANGES:
        if start <= code <= end and ch.isalpha():
            return (script, hint)
    return None


def detect_script_hint(text: str) -> ScriptHint:
    """Detect the dominant non-Latin script using SPEC-V2 §6 rules."""
    counts: dict[str, int] = {}
    hints: dict[str, str | None] = {}
    for ch in text:
        found = _script_for_char(ch)
        if found is None:
            continue
        script, hint = found
        counts[script] = counts.get(script, 0) + 1
        hints[script] = hint

    total = sum(counts.values())
    if total == 0:
        return ScriptHint(script="Latin", language_tag=None, confidence=0.0)

    # Japanese kanji + kana should resolve to Japanese, not Chinese.
    if counts.get("Kana", 0) > 0 and counts.get("Han", 0) > 0:
        counts["Kana"] = counts.get("Kana", 0) + counts.pop("Han", 0)
        hints["Kana"] = "ja-JP"

    non_latin = {k: v for k, v in counts.items() if k != "Latin"}
    latin_count = counts.get("Latin", 0)
    if not non_latin:
        return ScriptHint(script="Latin", language_tag=None, confidence=0.0)

    max_non_latin = max(non_latin.values())
    if latin_count > max_non_latin:
        return ScriptHint(script="Latin", language_tag=None, confidence=0.0)

    winners = [script for script, count in non_latin.items() if count == max_non_latin]
    if len(winners) != 1:
        return ScriptHint(script="Mixed", language_tag=None, confidence=0.0)

    winner = winners[0]
    considered = total if latin_count <= max_non_latin else total
    confidence = round(max_non_latin / considered, 3) if considered else 0.0
    return ScriptHint(
        script=winner,
        language_tag=hints.get(winner),
        confidence=confidence,
    )


def resolve_language(
    *,
    directive: str | None = "auto",
    stt_language: str | None = None,
    stt_probability: float = 1.0,
    text: str = "",
    conversation_language: str | None = None,
    default: str = DEFAULT_LANGUAGE,
    typed: bool = False,
) -> LanguageResolution:
    """Resolve target language for a voice or typed turn (SPEC-V2 §6)."""
    normalized_directive = normalize_language_directive(directive)
    if normalized_directive is None:
        normalized_directive = "auto"
    if normalized_directive != "auto":
        return LanguageResolution(tag=normalized_directive, source="directive")

    if not typed:
        stt_tag = normalize_language_tag(stt_language)
        if stt_probability >= 0.5 and stt_tag != UND_LANGUAGE:
            return LanguageResolution(tag=stt_tag, source="stt")
    else:
        hint = detect_script_hint(text)
        if hint.language_tag:
            return LanguageResolution(
                tag=normalize_language_tag(hint.language_tag), source="script"
            )

    conversation_tag = normalize_language_tag(conversation_language)
    if conversation_tag != UND_LANGUAGE:
        return LanguageResolution(tag=conversation_tag, source="conversation")

    return LanguageResolution(tag=normalize_language_tag(default), source="default")


def prompt_directive(language: str, source: LanguageSource | str = "default") -> str:
    name = language_display_name(language)
    tag = normalize_language_tag(language)
    directive = f"Reply in {name} ({tag}). Keep spoken phrasing natural for that language."
    if str(source) in {"default", "auto"} or tag == DEFAULT_LANGUAGE:
        directive += " If the user explicitly asks for another language, follow the user's request."
    return directive


_GREETINGS: dict[str, tuple[str, str]] = {
    "en": (
        "Hi, I am {name}. Ready whenever you want to talk.",
        "Hello, I am ready whenever you want to talk.",
    ),
    "ml": (
        "നമസ്കാരം, ഞാൻ {name}. സംസാരിക്കാൻ തയ്യാറാണ്.",
        "നമസ്കാരം. സംസാരിക്കാൻ തയ്യാറാണ്.",
    ),
    "hi": (
        "नमस्ते, मैं {name} हूँ। बात करने के लिए तैयार हूँ।",
        "नमस्ते। बात करने के लिए तैयार हूँ।",
    ),
    "bn": (
        "নমস্কার, আমি {name}। কথা বলার জন্য প্রস্তুত।",
        "নমস্কার। কথা বলার জন্য প্রস্তুত।",
    ),
    "ta": (
        "வணக்கம், நான் {name}. பேச தயாராக உள்ளேன்.",
        "வணக்கம். பேச தயாராக உள்ளேன்.",
    ),
    "te": (
        "నమస్కారం, నేను {name}. మాట్లాడటానికి సిద్ధంగా ఉన్నాను.",
        "నమస్కారం. మాట్లాడటానికి సిద్ధంగా ఉన్నాను.",
    ),
    "kn": (
        "ನಮಸ್ಕಾರ, ನಾನು {name}. ಮಾತನಾಡಲು ಸಿದ್ಧ.",
        "ನಮಸ್ಕಾರ. ಮಾತನಾಡಲು ಸಿದ್ಧ.",
    ),
    "mr": (
        "नमस्कार, मी {name}. बोलण्यासाठी तयार आहे.",
        "नमस्कार. बोलण्यासाठी तयार आहे.",
    ),
    "gu": (
        "નમસ્તે, હું {name}. વાત કરવા તૈયાર છું.",
        "નમસ્તે. વાત કરવા તૈયાર છું.",
    ),
    "pa": (
        "ਸਤ ਸ੍ਰੀ ਅਕਾਲ, ਮੈਂ {name}. ਗੱਲ ਕਰਨ ਲਈ ਤਿਆਰ ਹਾਂ.",
        "ਸਤ ਸ੍ਰੀ ਅਕਾਲ. ਗੱਲ ਕਰਨ ਲਈ ਤਿਆਰ ਹਾਂ.",
    ),
    "ur": (
        "السلام علیکم، میں {name} ہوں۔ بات کرنے کے لیے تیار ہوں۔",
        "السلام علیکم۔ بات کرنے کے لیے تیار ہوں۔",
    ),
    "ar": ("مرحباً، أنا {name}. جاهز للحديث.", "مرحباً. جاهز للحديث."),
    "es": (
        "Hola, soy {name}. Listo para hablar cuando quieras.",
        "Hola. Listo para hablar cuando quieras.",
    ),
    "fr": (
        "Bonjour, je suis {name}. Prêt à parler quand vous voulez.",
        "Bonjour. Prêt à parler quand vous voulez.",
    ),
    "de": (
        "Hallo, ich bin {name}. Bereit, wann immer du sprechen möchtest.",
        "Hallo. Bereit, wann immer du sprechen möchtest.",
    ),
    "it": (
        "Ciao, sono {name}. Pronto a parlare quando vuoi.",
        "Ciao. Pronto a parlare quando vuoi.",
    ),
    "pt": (
        "Olá, eu sou {name}. Pronto para falar quando quiser.",
        "Olá. Pronto para falar quando quiser.",
    ),
    "ru": (
        "Здравствуйте, я {name}. Готов говорить, когда захотите.",
        "Здравствуйте. Готов говорить, когда захотите.",
    ),
    "zh": ("你好，我是{name}。随时可以开始对话。", "你好。随时可以开始对话。"),
    "ja": ("こんにちは、{name}です。いつでも話せます。", "こんにちは。いつでも話せます。"),
    "ko": (
        "안녕하세요, 저는 {name}입니다. 언제든 이야기할 수 있어요.",
        "안녕하세요. 언제든 이야기할 수 있어요.",
    ),
}


def preview_greeting(language: str, name: str | None = None) -> str:
    primary = base_language(language)
    template_with_name, template_without = _GREETINGS.get(
        primary, _GREETINGS["en"]
    )
    if name:
        return template_with_name.format(name=name)
    return template_without

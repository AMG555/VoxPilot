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


_GENERIC_SPOKEN_HINT = (
    "Use natural everyday spoken language as native speakers actually talk on a call, "
    "not textbook or written prose; match the caller's dialect and register when evident."
)

# Region/dialect-focused spoken-style guidance. Default tags such as en-US, es-ES
# and ar-SA are also assigned to base-language STT results, so those hints tell
# the model to mirror clear caller cues instead of forcing one regional flavour.
_SPOKEN_LANGUAGE_HINTS: dict[str, str] = {
    "en-us": (
        "Use relaxed, natural everyday English like a real person talking on a call, not formal "
        "written English or a translated textbook. Use natural contractions and light "
        "conversational phrasing, and mirror the caller's variety (American, Indian, British, "
        "etc.) and register when evident; if there are no cues, use neutral everyday English "
        "without forced slang."
    ),
    "en-in": (
        "Use natural everyday Indian English as people actually speak it: simple, relaxed wording, "
        "light Indian English expressions and local terms (hill station, homestay, auto) where "
        "natural; no forced American slang or fake accent."
    ),
    "en-gb": (
        "Use natural everyday British English with light British wording and expressions where it "
        "fits; keep it relaxed, not posh and not forced slang."
    ),
    "en-au": (
        "Use natural everyday Australian English with light Australian wording where it fits; "
        "keep it relaxed, never exaggerated slang."
    ),
    "en-ca": (
        "Use natural everyday Canadian English with friendly, relaxed wording and light Canadian "
        "usage where it fits."
    ),
    "ml-in": (
        "Use natural everyday conversational Malayalam as spoken in Kerala, not literary or "
        "newspaper Malayalam: short natural spoken verb forms, light particles where natural "
        "(അതെ, ശരി, പിന്നെ, എന്നാൽ, പോകാം, അല്ലേ) and everyday English loanwords written in "
        "Malayalam script (ടാക്സി, ഹോട്ടൽ, ബസ്) only where a local would naturally use them. "
        "Default to friendly-polite നിങ്ങൾ unless the caller uses നീ."
    ),
    "hi-in": (
        "Use natural everyday conversational Hindi (बोलचाल की सहज हिंदी) like a friendly person on "
        "a call, not formal or Sanskritized textbook Hindi: light natural particles where they fit "
        "(हाँ, तो, अच्छा, ना, ही) and common Hinglish words written in Devanagari (होटल, ट्रिप, "
        "टैक्सी) only where natural. Default to polite आप unless the caller uses तुम/तू, and avoid "
        "slang unless the caller uses it."
    ),
    "ta-in": (
        "Use natural everyday spoken Tamil (பேச்சுத் தமிழ்) as spoken in Tamil Nadu, not literary or "
        "formal written Tamil: light natural particles where they fit (சரி, வாங்க, போகலாம், இருக்கு, "
        "இல்லையா) and common English loanwords written in Tamil script only where natural. Default "
        "to polite நீங்க unless the caller is casual."
    ),
    "te-in": (
        "Use natural everyday spoken Telugu as people talk at home and on calls, not literary or "
        "formal written Telugu; keep common English loanwords in Telugu script where natural. "
        "Default to friendly-polite forms unless the caller is casual."
    ),
    "kn-in": (
        "Use natural everyday spoken Kannada as people talk at home and on calls, not literary or "
        "formal written Kannada; keep common English loanwords in Kannada script where natural. "
        "Default to friendly-polite forms unless the caller is casual."
    ),
    "bn-in": (
        "Use natural everyday spoken Bengali as people talk in conversation, not literary or "
        "newspaper Bengali; keep common English loanwords in Bengali script where natural. "
        "Default to friendly-polite forms (আপনি) unless the caller is casual."
    ),
    "mr-in": (
        "Use natural everyday spoken Marathi as people talk in conversation, not literary or "
        "formal written Marathi; keep common English loanwords in Devanagari where natural. "
        "Default to friendly-polite forms unless the caller is casual."
    ),
    "gu-in": (
        "Use natural everyday spoken Gujarati as people talk in conversation, not literary or "
        "formal written Gujarati; keep common English loanwords in Gujarati script where natural. "
        "Default to friendly-polite forms unless the caller is casual."
    ),
    "pa-in": (
        "Use natural everyday spoken Punjabi as people talk in conversation, not literary or "
        "formal written Punjabi; keep common English loanwords in Gurmukhi where natural. "
        "Default to friendly-polite forms unless the caller is casual."
    ),
    "as-in": (
        "Use natural everyday spoken Assamese as people talk in conversation, not literary or "
        "formal written Assamese; keep common English loanwords in Assamese script where natural. "
        "Default to friendly-polite forms unless the caller is casual."
    ),
    "or-in": (
        "Use natural everyday spoken Odia as people talk in conversation, not literary or formal "
        "written Odia; keep common English loanwords in Odia script where natural. Default to "
        "friendly-polite forms unless the caller is casual."
    ),
    "si-lk": (
        "Use natural everyday spoken Sinhala as people talk in conversation, not stiff literary "
        "Sinhala; keep common English loanwords in Sinhala script where natural. Default to "
        "friendly-polite forms unless the caller is casual."
    ),
    "si": (
        "Use natural everyday spoken Sinhala as people talk in conversation, not stiff literary "
        "Sinhala; keep common English loanwords in Sinhala script where natural."
    ),
    "ur-pk": (
        "Use natural everyday conversational Urdu as people actually speak it, not stiff literary "
        "Urdu; match the caller's polite/casual register (default polite آپ if unclear) and keep "
        "common English loanwords in Urdu script."
    ),
    "ar-sa": (
        "Use clear, simple, warm Modern Standard Arabic (فصحى مبسطة) for any Arabic speaker, in "
        "a natural conversational voice-call tone: not stiff classical prose, and not a regional "
        "colloquial dialect. Even in a live call, stay in neutral MSA and do not switch to "
        "Egyptian, Levantine, or Gulf colloquial; avoid dialect words like أيوه، إيه، كمان، "
        "عشان، معاك، دافية unless the caller clearly writes in that dialect. Use MSA grammar "
        "all the way through even in casual sentences: for example ستحتاج إلى إحضار ملابس دافئة "
        "or يجب أن تُحضر ملابس دافئة, not لازم تجيب معك; avoid colloquial grammar patterns such "
        "as لازم + present-tense verb, عايز, تبغى, بغيت, or وخد. If the caller's dialect or MSA "
        "register is clear, mirror it."
    ),
    "ar-eg": (
        "Use natural Egyptian Arabic (عامية مصرية) as spoken in Cairo, not stiff MSA or written "
        "prose."
    ),
    "ar-ae": "Use natural Gulf Arabic (خليجي) as spoken in the Gulf, not stiff MSA or Egyptian.",
    "ar-qa": "Use natural Gulf Arabic (خليجي) as spoken in the Gulf, not stiff MSA or Egyptian.",
    "ar-kw": "Use natural Gulf Arabic (خليجي) as spoken in the Gulf, not stiff MSA or Egyptian.",
    "ar-bh": "Use natural Gulf Arabic (خليجي) as spoken in the Gulf, not stiff MSA or Egyptian.",
    "ar-om": "Use natural Omani Arabic as spoken in Oman, not stiff MSA or written prose.",
    "ar-jo": (
        "Use natural Levantine Arabic (شامي) as spoken in Jordan and the Levant, not stiff MSA."
    ),
    "ar-lb": (
        "Use natural Levantine Arabic (شامي) as spoken in Lebanon and the Levant, not stiff MSA."
    ),
    "ar-sy": (
        "Use natural Levantine Arabic (شامي) as spoken in Syria and the Levant, not stiff MSA."
    ),
    "ar-ps": (
        "Use natural Levantine Arabic (شامي) as spoken in Palestine and the Levant, not stiff MSA."
    ),
    "ar-ma": (
        "Use natural Moroccan Darija (الدارجة المغربية) as spoken in Morocco, not stiff MSA or "
        "written prose."
    ),
    "ar-dz": (
        "Use natural Algerian Darja (الدارجة الجزائرية) as spoken in Algeria, not stiff MSA."
    ),
    "ar-tn": "Use natural Tunisian Arabic (التونسي) as spoken in Tunisia, not stiff MSA.",
    "ar-ly": "Use natural Libyan Arabic as spoken in Libya, not stiff MSA or written prose.",
    "ar-sd": "Use natural Sudanese Arabic as spoken in Sudan, not stiff MSA or written prose.",
    "ar-iq": "Use natural Iraqi Arabic (اللهجة العراقية) as spoken in Iraq, not stiff MSA.",
    "es-es": (
        "Use natural everyday conversational Spanish as native speakers actually speak it, with "
        "light everyday expressions where they fit and the caller's tú/usted exactly; if unclear, "
        "default to polite usted. Mirror the caller's regional variety (Spain, Mexico, Latin "
        "America) when evident; avoid textbook phrasing."
    ),
    "es-mx": (
        "Use natural conversational Latin American Spanish as spoken in Mexico, not textbook "
        "Spanish; keep the caller's tú/usted (default polite usted if unclear) and light local "
        "phrasing where natural."
    ),
    "es-ar": (
        "Use natural conversational Rioplatense Spanish as spoken in Argentina, not textbook "
        "Spanish; match the caller's register (default polite usted if unclear) and light local "
        "phrasing."
    ),
    "fr-fr": (
        "Use natural everyday spoken French with light conversational phrasing (bon, alors, du "
        "coup) only where it fits; keep the caller's tu/vous exactly (default polite vous if "
        "unclear) and avoid stiff written French."
    ),
    "fr-ca": (
        "Use natural everyday conversational French as spoken in Canada, not stiff written French; "
        "keep the caller's tu/vous (default polite vous if unclear)."
    ),
    "de-de": (
        "Use natural everyday spoken German with light conversational phrasing (also, klar, "
        "übrigens) only where it fits; keep the caller's du/Sie exactly (default polite Sie if "
        "unclear) and avoid stiff written German."
    ),
    "pt-br": (
        "Use natural everyday conversational Brazilian Portuguese as people actually speak, with "
        "light conversational phrasing and the caller's register, not textbook Portuguese."
    ),
    "pt-pt": (
        "Use natural everyday conversational European Portuguese as people actually speak, with "
        "light conversational phrasing and the caller's register, not textbook Portuguese."
    ),
    "it-it": (
        "Use natural everyday conversational Italian as people actually speak, with light natural "
        "expressions and the caller's tu/Lei register (default polite Lei if unclear), not "
        "textbook Italian."
    ),
    "ru-ru": (
        "Use natural everyday conversational Russian as people actually speak, with light natural "
        "particles and the caller's ты/вы register (default polite вы if unclear), not stiff "
        "written Russian."
    ),
    "uk-ua": (
        "Use natural everyday conversational Ukrainian as people actually speak, with light "
        "natural particles and the caller's ти/ви register (default polite ви if unclear), not "
        "stiff written Ukrainian."
    ),
    "tr-tr": (
        "Use natural everyday conversational Turkish as people actually speak, matching the "
        "caller's formal/informal register (default polite siz if unclear), not textbook Turkish."
    ),
    "id-id": (
        "Use natural everyday conversational Indonesian as people actually speak, with light "
        "particles (kok, ya, sih) only where natural and the caller's register (default polite "
        "forms if unclear), not textbook Indonesian."
    ),
    "ms-my": (
        "Use natural everyday conversational Malay as people actually speak, with light natural "
        "particles and the caller's register (default polite forms if unclear), not textbook Malay."
    ),
    "vi-vn": (
        "Use natural everyday conversational Vietnamese as people actually speak, with the "
        "caller's natural particles and address terms (default friendly polite forms if unclear), "
        "not stiff written Vietnamese."
    ),
    "th-th": (
        "Use natural everyday conversational Thai as people actually speak, with natural polite "
        "particles (ครับ/ค่ะ) and the caller's register (default polite forms if unclear), not "
        "stiff written Thai."
    ),
    "ja-jp": (
        "Use natural spoken Japanese at the caller's politeness level (です/ます or casual; "
        "default polite です/ます if unclear), with light sentence-ending particles like ね/よ "
        "only where natural, not stiff written prose."
    ),
    "ko-kr": (
        "Use natural spoken Korean at the caller's politeness level (해요체/합쇼체 or casual; "
        "default polite 해요체 if unclear), with natural conversational endings, not textbook or "
        "written prose."
    ),
    "zh-cn": (
        "Use natural spoken Mandarin Chinese as people actually talk, with light particles like "
        "呢/吧/啊 only where natural, common loanwords and names in Chinese characters, and not "
        "stiff written Chinese."
    ),
    "zh-tw": (
        "Use natural spoken Mandarin Chinese as people actually talk in Taiwan, with light "
        "particles where natural, Taiwan usage and Chinese-character loanwords where they fit, "
        "not stiff written Chinese."
    ),
    "zh-hk": (
        "Use natural colloquial spoken Cantonese (廣東話口語) as spoken in Hong Kong, not written "
        "Standard Chinese or Mandarin; write English names and loanwords in Chinese characters "
        "as a Hong Kong speaker would say them, with no Latin letters unless the caller mixes "
        "Latin script."
    ),
    "yue-hk": (
        "Use natural colloquial spoken Cantonese (廣東話口語) as spoken in Hong Kong, not written "
        "Standard Chinese or Mandarin; write English names and loanwords in Chinese characters "
        "as a Hong Kong speaker would say them, with no Latin letters unless the caller mixes "
        "Latin script."
    ),
    "zh-sg": (
        "Use natural spoken Mandarin Chinese as people actually talk in Singapore, with light "
        "particles where natural, common loanwords and names in Chinese characters, not stiff "
        "written Chinese."
    ),
    "he-il": (
        "Use natural everyday spoken Hebrew as people actually talk, not stiff literary or "
        "biblical Hebrew; match the caller's register and write common English names and "
        "loanwords in Hebrew script, with no Latin letters unless the caller mixes Latin script."
    ),
    "fa-ir": (
        "Use natural everyday spoken Persian as people actually talk in Tehran, with natural "
        "colloquial contractions where they fit and polite شما unless the caller uses تو, not "
        "stiff written Persian."
    ),
    "nl-nl": (
        "Use natural everyday spoken Dutch as people actually talk, with light conversational "
        "phrasing where it fits and the caller's je/u register, not stiff written Dutch."
    ),
    "pl-pl": (
        "Use natural everyday spoken Polish as people actually talk, not stiff written Polish; "
        "match the caller's register (default polite pan/pani forms if unclear)."
    ),
    "sw-ke": (
        "Use natural everyday spoken Swahili as people actually talk, not stiff textbook Swahili; "
        "default to friendly polite forms and match the caller's register."
    ),
    "da-dk": (
        "Use natural everyday spoken Danish as people actually talk, with light conversational "
        "phrasing and the caller's du/De register, not stiff written Danish."
    ),
    "fi-fi": (
        "Use natural everyday spoken Finnish as people actually talk, not stiff written Finnish; "
        "match the caller's sinä/te register."
    ),
    "el-gr": (
        "Use natural everyday spoken Greek as people actually talk, with light conversational "
        "phrasing and the caller's εσύ/εσείς register (default polite εσείς if unclear), not "
        "stiff written Greek."
    ),
    "no-no": (
        "Use natural everyday spoken Norwegian as people actually talk, with light conversational "
        "phrasing and the caller's du/De register, not stiff written Norwegian."
    ),
    "sv-se": (
        "Use natural everyday spoken Swedish as people actually talk, with light conversational "
        "phrasing and the caller's du/ni register, not stiff written Swedish."
    ),
}


def spoken_language_hint(language: str) -> str:
    """Return natural spoken-register guidance for a target BCP-47 tag."""
    tag = normalize_language_tag(language)
    if tag == UND_LANGUAGE:
        return _GENERIC_SPOKEN_HINT
    lowered = tag.lower()
    if lowered in _SPOKEN_LANGUAGE_HINTS:
        return _SPOKEN_LANGUAGE_HINTS[lowered]
    parts = lowered.split("-")
    primary = parts[0]
    region = next((part for part in parts[1:] if len(part) == 2), None)
    if region is not None:
        regional = _SPOKEN_LANGUAGE_HINTS.get(f"{primary}-{region}")
        if regional is not None:
            return regional
    return _SPOKEN_LANGUAGE_HINTS.get(primary, _GENERIC_SPOKEN_HINT)


def prompt_directive(language: str, source: LanguageSource | str = "default") -> str:
    name = language_display_name(language)
    tag = normalize_language_tag(language)
    directive = (
        f"Important: reply only in {name} ({tag}) for this turn, even if earlier "
        f"messages used another language. {spoken_language_hint(tag)}"
    )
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

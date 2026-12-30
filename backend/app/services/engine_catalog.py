from __future__ import annotations

import importlib.util
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.language import base_language, language_matches, language_supported
from app.services.tts.base import TTSCapabilities

if TYPE_CHECKING:
    from app.services.hardware import HardwareProfile

HardwareTierName = Literal[
    "tier_1_minimal", "tier_2_standard", "tier_3_pro", "tier_4_enterprise"
]

TIER_ORDER: dict[str, int] = {
    "tier_1_minimal": 1,
    "tier_2_standard": 2,
    "tier_3_pro": 3,
    "tier_4_enterprise": 4,
}

_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_ALLOWED_DOWNLOAD_HOSTS = frozenset({"huggingface.co", "github.com"})
_CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "engines.json"

ENGINE_ALIASES: dict[str, str] = {"piper-tts": "piper"}

QWEN_LANGUAGES = ("zh", "en", "ja", "ko", "de", "fr", "ru", "pt", "es", "it")
INDIC_LANGUAGES = ("as", "bn", "gu", "hi", "kn", "ml", "mr", "or", "pa", "ta", "te")
CHATTERBOX_MULTILINGUAL_LANGUAGES = (
    "ar",
    "da",
    "de",
    "el",
    "en",
    "es",
    "fi",
    "fr",
    "he",
    "hi",
    "it",
    "ja",
    "ko",
    "ms",
    "nl",
    "no",
    "pl",
    "pt",
    "ru",
    "sv",
    "sw",
    "tr",
    "zh",
)


class EngineWeight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80)
    url: str
    sha256: str
    size_mb: float = Field(gt=0)
    dest: str = Field(min_length=1, max_length=240)
    gated: bool = False

    @field_validator("sha256")
    @classmethod
    def _valid_sha(cls, value: str) -> str:
        lowered = value.strip().lower()
        if not _SHA256_RE.match(lowered):
            raise ValueError("sha256 must be exactly 64 lowercase hex characters")
        return lowered

    @field_validator("url")
    @classmethod
    def _valid_url(cls, value: str) -> str:
        parsed = urlparse(value.strip())
        if parsed.scheme != "https":
            raise ValueError("Weight URLs must use HTTPS")
        if parsed.hostname not in _ALLOWED_DOWNLOAD_HOSTS:
            raise ValueError(f"Weight host '{parsed.hostname}' is not allowlisted")
        if parsed.username or parsed.password:
            raise ValueError("Weight URLs must not contain credentials")
        return value.strip()

    @field_validator("dest")
    @classmethod
    def _safe_dest(cls, value: str) -> str:
        cleaned = value.strip().replace("\\", "/")
        if cleaned.startswith("/") or ".." in cleaned.split("/"):
            raise ValueError("Weight dest must be a relative path without traversal")
        return cleaned


class EngineSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    display_name: str
    kind: Literal["local", "remote"]
    supports_cloning: bool
    cross_lingual: bool
    supports_streaming: bool
    requires_network: bool
    languages: list[str] = Field(min_length=1)
    min_tier: HardwareTierName = "tier_1_minimal"
    min_vram_mb: int = Field(default=0, ge=0)
    python_extra: str | None = None
    python_module: str | None = None
    license: str
    restricted: bool = False
    requires_ack: bool = False
    weights: list[EngineWeight] = Field(default_factory=list)
    manual_install_reason: str | None = None
    notes: str = ""
    maintenance_warning: str | None = None

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        if not _SAFE_ID_RE.match(value):
            raise ValueError("Engine id must be lowercase alphanumeric/hyphen/underscore")
        if value in ENGINE_ALIASES:
            raise ValueError(f"Engine id '{value}' is reserved as an alias")
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> EngineSpec:
        if self.restricted and not self.requires_ack:
            raise ValueError("Restricted engines must require explicit acknowledgment")
        if self.requires_network != (self.kind == "remote"):
            raise ValueError("requires_network must be true exactly for remote engines")
        if self.kind == "remote" and self.weights:
            raise ValueError("Remote engines must not declare downloadable weights")
        if any(w.gated for w in self.weights) and not self.manual_install_reason:
            raise ValueError("Gated weights require a manual_install_reason")
        if len({w.id for w in self.weights}) != len(self.weights):
            raise ValueError("Weight ids must be unique within an engine")
        return self

    @property
    def install_supported(self) -> bool:
        return bool(
            self.kind == "local"
            and self.weights
            and not any(w.gated for w in self.weights)
        )


class EngineCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    engines: list[EngineSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> EngineCatalog:
        ids = [e.id for e in self.engines]
        if len(set(ids)) != len(ids):
            raise ValueError("Engine ids must be unique in the catalog")
        return self


@lru_cache(maxsize=1)
def get_catalog() -> EngineCatalog:
    """Load and validate the curated engine catalog (never downloads weights)."""
    raw = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    return EngineCatalog.model_validate(raw)


def normalize_engine_id(engine_id: str | None) -> str | None:
    if engine_id is None:
        return None
    cleaned = engine_id.strip().lower()
    if not cleaned or cleaned == "auto":
        return None
    return ENGINE_ALIASES.get(cleaned, cleaned)


def get_engine_spec(engine_id: str) -> EngineSpec | None:
    normalized = normalize_engine_id(engine_id)
    if normalized is None:
        return None
    for spec in get_catalog().engines:
        if spec.id == normalized:
            return spec
    return None


def require_engine_spec(engine_id: str) -> EngineSpec:
    spec = get_engine_spec(engine_id)
    if spec is None:
        raise KeyError(f"Unknown TTS engine '{engine_id}'")
    return spec


def engine_ids() -> list[str]:
    return [spec.id for spec in get_catalog().engines]


def tier_rank(tier: str) -> int:
    return TIER_ORDER.get(tier, 1)


def clone_priority(language: str, tier: str = "tier_3_pro") -> list[str]:
    """Return cloning engine ids in catalog routing priority for a language/tier."""
    primary = base_language(language)
    if primary == "hi":
        order = ["indicf5", "chatterbox-multilingual", "omnivoice"]
    elif primary == "ml" or primary in INDIC_LANGUAGES:
        order = ["indicf5", "omnivoice"]
    elif primary == "ar":
        order = ["chatterbox-multilingual", "omnivoice"]
    elif primary == "en":
        if tier_rank(tier) <= 2:
            order = [
                "chatterbox-nano",
                "pocket-tts",
                "qwen3-tts",
                "chatterbox-turbo",
                "chatterbox-multilingual",
                "omnivoice",
            ]
        else:
            order = [
                "qwen3-tts",
                "chatterbox-nano",
                "chatterbox-turbo",
                "pocket-tts",
                "chatterbox-multilingual",
                "omnivoice",
            ]
    elif primary in QWEN_LANGUAGES:
        order = [
            "qwen3-tts",
            "pocket-tts",
            "chatterbox-multilingual",
            "omnivoice",
        ]
    elif primary in CHATTERBOX_MULTILINGUAL_LANGUAGES:
        order = ["chatterbox-multilingual", "omnivoice"]
    else:
        order = ["omnivoice"]

    # Validate against catalog and append any other compatible clone engines.
    specs = {s.id: s for s in get_catalog().engines}
    ordered: list[str] = []
    for engine_id in order:
        spec = specs.get(engine_id)
        if spec is None or not spec.supports_cloning:
            continue
        if language_supported(spec.languages, language):
            ordered.append(engine_id)
    for spec in get_catalog().engines:
        if (
            spec.supports_cloning
            and spec.id not in ordered
            and language_supported(spec.languages, language)
        ):
            ordered.append(spec.id)
    return ordered


def compatible_clone_engines(language: str) -> list[str]:
    return clone_priority(language)


def compatible_preset_engine_ids(language: str) -> list[str]:
    specs = get_catalog().engines
    ordered: list[str] = []
    for preferred in ("kokoro", "piper", "edge-tts", "openai-compatible-tts"):
        for spec in specs:
            if spec.id != preferred or spec.supports_cloning:
                continue
            if language_supported(spec.languages, language):
                ordered.append(spec.id)
    for spec in specs:
        if (
            not spec.supports_cloning
            and spec.id not in ordered
            and language_supported(spec.languages, language)
        ):
            ordered.append(spec.id)
    return ordered


def engine_language_label(spec: EngineSpec) -> str:
    if spec.languages == ["*"]:
        return "all languages"
    return ", ".join(spec.languages[:6]) + ("…" if len(spec.languages) > 6 else "")


def spec_matches_language(spec: EngineSpec, language: str) -> bool:
    return any(
        tag == "*" or language_matches(tag, language) for tag in spec.languages
    )


def build_runtime_engine_payload(
    spec: EngineSpec,
    *,
    hardware_tier: str,
    vram_mb: int,
    python_installed: bool,
    weights_installed: bool,
    remote_enabled: bool,
    restricted_acknowledged: bool = False,
) -> dict[str, Any]:
    compatible_hw = tier_rank(hardware_tier) >= tier_rank(spec.min_tier)
    if spec.min_vram_mb > 0 and vram_mb < spec.min_vram_mb:
        compatible_hw = False
    requires_ack = bool(spec.requires_ack or spec.restricted)
    ack_satisfied = not requires_ack or restricted_acknowledged
    if spec.kind == "remote":
        ready = remote_enabled and python_installed
        status = "ready" if ready else "remote_disabled"
    elif not python_installed:
        ready = False
        status = "missing_package"
    elif not weights_installed:
        ready = False
        status = "weights_missing"
    elif not compatible_hw:
        ready = False
        status = "not_supported"
    elif not ack_satisfied:
        ready = False
        status = "restricted_ack_required"
    else:
        ready = True
        status = "ready"
    return {
        **spec.model_dump(),
        "hardware_tier": hardware_tier,
        "compatible_with_hardware": compatible_hw,
        "python_package_installed": python_installed,
        "weights_installed": weights_installed,
        "restricted_acknowledged": ack_satisfied,
        "ready": ready,
        "status": status,
        "missing_package": not python_installed,
        "weights_missing": spec.kind == "local" and not weights_installed,
        "remote_disabled": spec.kind == "remote" and not remote_enabled,
        "not_supported": spec.kind == "local" and not compatible_hw,
        "restricted_ack_required": spec.kind == "local" and requires_ack and not ack_satisfied,
        "install_supported": spec.install_supported,
    }


def engine_models_dir(models_dir: Path, engine_id: str) -> Path:
    return models_dir / engine_id


def weight_path_candidates(models_dir: Path, engine_id: str, dest: str) -> list[Path]:
    """Look under data/models/<engine_id>/ first, then the flat V1 models dir."""
    return [models_dir / engine_id / dest, models_dir / dest]


def weights_installed(spec: EngineSpec, models_dir: Path) -> bool:
    if spec.kind == "remote" or not spec.weights:
        return True
    for weight in spec.weights:
        candidates = weight_path_candidates(models_dir, spec.id, weight.dest)
        if not any(path.is_file() for path in candidates):
            return False
    return True


def python_package_installed(spec: EngineSpec) -> bool:
    if spec.python_module is None:
        return True
    return importlib.util.find_spec(spec.python_module) is not None


def remote_engine_enabled(
    spec: EngineSpec,
    *,
    edge_tts_enabled: bool,
    remote_tts_enabled: bool,
) -> bool:
    if spec.id == "edge-tts":
        return edge_tts_enabled
    if spec.id == "openai-compatible-tts":
        return remote_tts_enabled
    return True


def runtime_engine_payloads(
    hardware: HardwareProfile,
    models_dir: Path,
    *,
    edge_tts_enabled: bool,
    remote_tts_enabled: bool,
    restricted_acknowledged: set[str] | None = None,
) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    acknowledged = {item.strip().lower() for item in (restricted_acknowledged or set())}
    for spec in get_catalog().engines:
        pkg = python_package_installed(spec)
        weights = weights_installed(spec, models_dir)
        enabled = remote_engine_enabled(
            spec, edge_tts_enabled=edge_tts_enabled, remote_tts_enabled=remote_tts_enabled
        )
        payloads.append(
            build_runtime_engine_payload(
                spec,
                hardware_tier=hardware.tier,
                vram_mb=hardware.vram_mb,
                python_installed=pkg,
                weights_installed=weights,
                remote_enabled=enabled,
                restricted_acknowledged=spec.id.lower() in acknowledged,
            )
        )
    return payloads


def capabilities_for_spec(spec: EngineSpec) -> TTSCapabilities:
    return TTSCapabilities(
        engine_id=spec.id,
        kind=spec.kind,
        supports_cloning=spec.supports_cloning,
        cross_lingual=spec.cross_lingual,
        supports_streaming=spec.supports_streaming,
        requires_network=spec.requires_network,
        languages=tuple(spec.languages),
    )


def capabilities_for_engine_id(engine_id: str) -> TTSCapabilities | None:
    spec = get_engine_spec(engine_id)
    return capabilities_for_spec(spec) if spec is not None else None


def ready_engine_ids(
    hardware: HardwareProfile,
    models_dir: Path,
    *,
    edge_tts_enabled: bool,
    remote_tts_enabled: bool,
) -> set[str]:
    ready: set[str] = set()
    for item in runtime_engine_payloads(
        hardware,
        models_dir,
        edge_tts_enabled=edge_tts_enabled,
        remote_tts_enabled=remote_tts_enabled,
    ):
        if item.get("ready"):
            ready.add(str(item["id"]))
    return ready

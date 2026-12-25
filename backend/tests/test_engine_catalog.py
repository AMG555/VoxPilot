from __future__ import annotations

from app.services.engine_catalog import (
    EngineCatalog,
    clone_priority,
    compatible_preset_engine_ids,
    engine_ids,
    get_catalog,
    get_engine_spec,
    normalize_engine_id,
    python_package_installed,
    weights_installed,
)


def test_catalog_schema_and_required_engines() -> None:
    catalog = get_catalog()
    assert isinstance(catalog, EngineCatalog)
    expected = {
        "piper",
        "kokoro",
        "pocket-tts",
        "chatterbox-nano",
        "chatterbox-turbo",
        "chatterbox-multilingual",
        "qwen3-tts",
        "indicf5",
        "omnivoice",
        "edge-tts",
        "openai-compatible-tts",
    }
    assert expected.issubset(set(engine_ids()))
    for spec in catalog.engines:
        assert spec.weights or spec.kind in {"remote", "local"}


def test_language_scope_matches_upstream_capabilities() -> None:
    qwen = get_engine_spec("qwen3-tts")
    assert qwen is not None
    assert len(qwen.languages) == 10
    for forbidden in ("ml-IN", "hi-IN", "ar-SA"):
        assert forbidden not in qwen.languages

    indic = get_engine_spec("indicf5")
    assert indic is not None
    assert len(indic.languages) == 11
    assert "ml-IN" in indic.languages
    assert indic.weights[0].gated is True
    assert indic.license.startswith("MIT")

    multi = get_engine_spec("chatterbox-multilingual")
    assert multi is not None
    assert len(multi.languages) == 23
    assert "ml-IN" not in multi.languages

    omni = get_engine_spec("omnivoice")
    assert omni is not None
    assert omni.restricted is True
    assert omni.requires_ack is True

    piper = get_engine_spec("piper")
    assert piper is not None
    assert any(w.dest == "ml_IN-arjun-medium.onnx" for w in piper.weights)

    for engine_id in ("edge-tts", "openai-compatible-tts", "piper", "kokoro"):
        spec = get_engine_spec(engine_id)
        assert spec is not None and spec.supports_cloning is False


def test_clone_priority_never_routes_indic_to_qwen() -> None:
    ml = clone_priority("ml-IN", "tier_4_enterprise")
    assert ml[:2] == ["indicf5", "omnivoice"]
    assert "qwen3-tts" not in ml

    hi = clone_priority("hi-IN", "tier_3_pro")
    assert hi[:3] == ["indicf5", "chatterbox-multilingual", "omnivoice"]

    ar = clone_priority("ar-SA", "tier_3_pro")
    assert ar[:2] == ["chatterbox-multilingual", "omnivoice"]

    en_t2 = clone_priority("en-US", "tier_2_standard")
    assert en_t2[0] == "chatterbox-nano"
    en_t3 = clone_priority("en-US", "tier_3_pro")
    assert en_t3[0] == "qwen3-tts"

    de = clone_priority("de-DE", "tier_3_pro")
    assert de[0] == "qwen3-tts"


def test_preset_compatibility_aliases_and_weights(tmp_path) -> None:
    assert normalize_engine_id("piper-tts") == "piper"
    assert normalize_engine_id("auto") is None

    presets = compatible_preset_engine_ids("ml-IN")
    assert "piper" in presets
    assert "edge-tts" in presets

    spec = get_engine_spec("piper")
    assert spec is not None
    assert weights_installed(spec, tmp_path) is False
    for weight in spec.weights:
        dest = tmp_path / "piper" / weight.dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x")
    assert weights_installed(spec, tmp_path) is True
    assert python_package_installed(spec) in {True, False}

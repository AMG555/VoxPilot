from __future__ import annotations

from app.services.text_normalizer import SpeechTextNormalizer, normalize_for_speech


def test_normalize_for_speech_strips_markdown_links_and_urls() -> None:
    raw = (
        "### Overview\n"
        "Use **VoxPilot** with [the guide](https://docs.example.com/start) "
        "or visit https://status.example.org/health?full=1 for details."
    )
    spoken = normalize_for_speech(raw)
    assert "###" not in spoken
    assert "**" not in spoken
    assert "https://" not in spoken
    assert "the guide" in spoken
    assert "status.example.org" in spoken


def test_normalize_for_speech_omits_fenced_code_blocks() -> None:
    raw = (
        "Here is how to start the server:\n\n"
        "```bash\nuvicorn app.main:app --port 8000\n```\n\n"
        "Run that command in your terminal."
    )
    spoken = normalize_for_speech(raw)
    assert "uvicorn" not in spoken
    assert "code in the chat" in spoken
    assert "Run that command in your terminal." in spoken


def test_streaming_speech_normalizer_handles_fenced_blocks_across_deltas() -> None:
    norm = SpeechTextNormalizer()
    pieces = [
        "Try this ",
        "command:\n``",
        "`python\nprint(",
        "'hi')\n``",
        "`\nDone!",
    ]
    out = "".join(norm.feed(p) for p in pieces) + norm.flush()
    assert "print(" not in out
    assert "code in the chat" in out
    assert "Done!" in out

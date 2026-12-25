from __future__ import annotations

import re
from urllib.parse import urlparse

_FENCED_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BARE_URL_RE = re.compile(r"https?://[^\s)>\]]+")
_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_BULLET_RE = re.compile(r"(?m)^\s*[-*+]\s+")
_DECORATION_RE = re.compile(r"[*_~`]+")
_MULTI_SPACE_RE = re.compile(r"[ \t\r\n]+")


def _url_to_domain(match: re.Match[str]) -> str:
    raw = match.group(0).rstrip(".,;:")
    parsed = urlparse(raw)
    return parsed.hostname or "the link"


def normalize_for_speech(markdown_text: str) -> str:
    """Convert rich markdown response into clean natural prose suitable for TTS."""
    if not markdown_text.strip():
        return ""
    text = _FENCED_BLOCK_RE.sub(" I have placed the code in the chat. ", markdown_text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _BARE_URL_RE.sub(_url_to_domain, text)
    text = _HEADING_RE.sub("", text)
    text = _BULLET_RE.sub("", text)
    text = _DECORATION_RE.sub("", text)
    text = text.replace("|", " ")
    return _MULTI_SPACE_RE.sub(" ", text).strip()


class SpeechTextNormalizer:
    """Incremental normalizer handling fenced code blocks split across token deltas."""

    def __init__(self) -> None:
        self._buffer = ""
        self._in_code_block = False

    def feed(self, delta: str) -> str:
        if not delta:
            return ""
        self._buffer += delta
        output_parts: list[str] = []

        while self._buffer:
            if self._in_code_block:
                end_idx = self._buffer.find("```")
                if end_idx == -1:
                    # Keep trailing 2 chars in case closing backticks span next delta.
                    if len(self._buffer) > 2:
                        self._buffer = self._buffer[-2:]
                    break
                self._buffer = self._buffer[end_idx + 3 :]
                self._in_code_block = False
                output_parts.append(" I have placed the code in the chat. ")
                continue

            start_idx = self._buffer.find("```")
            if start_idx == -1:
                # Hold up to 2 trailing backticks in case ``` spans two deltas.
                trailing_ticks = len(self._buffer) - len(self._buffer.rstrip("`"))
                hold = min(trailing_ticks, 2)
                # Also avoid emitting partial markdown link `[label](url)` mid-token.
                if "[" in self._buffer and "]" not in self._buffer.split("[", 1)[1]:
                    break
                if "](" in self._buffer and ")" not in self._buffer.split("](", 1)[1]:
                    break
                emit_end = len(self._buffer) - hold
                if emit_end <= 0:
                    break
                segment = self._buffer[:emit_end]
                self._buffer = self._buffer[emit_end:]
                output_parts.append(_clean_inline(segment))
                break

            before = self._buffer[:start_idx]
            if before:
                output_parts.append(_clean_inline(before))
            self._buffer = self._buffer[start_idx + 3 :]
            self._in_code_block = True

        return "".join(output_parts)

    def flush(self) -> str:
        if self._in_code_block:
            self._buffer = ""
            self._in_code_block = False
            return " I have placed the code in the chat. "
        if not self._buffer:
            return ""
        tail = _clean_inline(self._buffer)
        self._buffer = ""
        return tail


def _clean_inline(text: str) -> str:
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = _BARE_URL_RE.sub(_url_to_domain, cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _BULLET_RE.sub("", cleaned)
    cleaned = _DECORATION_RE.sub("", cleaned)
    return cleaned.replace("\n", " ")

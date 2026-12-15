"""Turn copied text (often Markdown from Claude) into speakable sentences."""

import re

MAX_CHUNK = 300

_FENCE = re.compile(r"^[ \t]*```.*?^[ \t]*```[^\n]*(\n|$)", re.MULTILINE | re.DOTALL)
_RULE = re.compile(r"^\s*([-*_]\s*){3,}$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_HEADING = re.compile(r"^\s*#{1,6}\s+")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_QUOTE = re.compile(r"^\s*>\s?")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_UNDERSCORE_EMPHASIS = re.compile(r"(?<!\w)_{1,2}(\S(?:.*?\S)?)_{1,2}(?!\w)")
_SPACES = re.compile(r"[ \t]{2,}")

# Words ending in "." that do not end a sentence.
_ABBREVIATIONS = {"e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "dr.", "st.", "no."}
_SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*\s+")


def _clean_inline(line: str) -> str:
    line = _IMAGE.sub(r"\1", line)
    line = _LINK.sub(r"\1", line)
    line = line.replace("**", "").replace("*", "").replace("`", "")
    line = _UNDERSCORE_EMPHASIS.sub(r"\1", line)
    line = line.replace("|", " ")
    return _SPACES.sub(" ", line).strip()


def clean_markdown(text: str) -> str:
    """Strip Markdown syntax so the voice does not read symbols aloud.

    Headings and list items get a trailing period so the voice pauses after them.
    Code blocks are dropped entirely. Returns "" if nothing speakable is left.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _FENCE.sub("", text)
    out: list[str] = []
    for raw in text.split("\n"):
        if not raw.strip():
            out.append("")
            continue
        if _RULE.match(raw) or _TABLE_SEPARATOR.match(raw):
            continue
        line = raw
        needs_stop = False
        if _HEADING.match(line):
            line, needs_stop = _HEADING.sub("", line), True
        elif _BULLET.match(line):
            line, needs_stop = _BULLET.sub("", line), True
        line = _QUOTE.sub("", line)
        line = _clean_inline(line)
        if not line:
            continue
        if needs_stop and line[-1] not in ".!?:;":
            line += "."
        out.append(line)
    joined = "\n".join(out)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _chunk(sentence: str) -> list[str]:
    parts = []
    while len(sentence) > MAX_CHUNK:
        cut = sentence.rfind(" ", 0, MAX_CHUNK)
        if cut <= 0:
            cut = MAX_CHUNK
        parts.append(sentence[:cut].strip())
        sentence = sentence[cut:].strip()
    if sentence:
        parts.append(sentence)
    return parts


def _script(ch: str) -> str | None:
    if "฀" <= ch <= "๿":
        return "th"
    if ch.isalpha():
        return "en"
    return None  # spaces, digits, punctuation: belong to whatever run they are in


def split_by_script(text: str) -> list[tuple[str, str]]:
    """Split text into runs of Thai ("th") and everything else ("en"),
    so each run can go to a voice that speaks it."""
    runs: list[tuple[str, str]] = []
    lang: str | None = None
    start = 0
    for i, ch in enumerate(text):
        script = _script(ch)
        if script is None or script == lang:
            continue
        if lang is not None:
            runs.append((lang, text[start:i]))
            start = i
        lang = script
    runs.append((lang or "en", text[start:]))
    return [(lang, piece.strip()) for lang, piece in runs if piece.strip()]


def split_sentences(text: str) -> list[str]:
    """Split text into sentences (and lines), each at most MAX_CHUNK characters."""
    sentences: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        start = 0
        for match in _SENTENCE_END.finditer(line):
            end = match.end()
            candidate = line[start:end].strip()
            last_word = candidate.rsplit(" ", 1)[-1].lower()
            if last_word in _ABBREVIATIONS:
                continue
            sentences.extend(_chunk(candidate))
            start = end
        rest = line[start:].strip()
        if rest:
            sentences.extend(_chunk(rest))
    return sentences

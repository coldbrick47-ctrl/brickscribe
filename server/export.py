"""Build the downloadable .txt file for a saved transcript.

The text matches what the Copy button puts on the clipboard:

    Title
    https://www.youtube.com/watch?v=...

    [0:01] sentence            (with timestamps)
    ...

or flowing paragraphs (without timestamps).
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import List

PARAGRAPH_WORDS = 45
_SENTENCE_END = re.compile(r"[.!?…][\"')\]]?$")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def format_timestamp(seconds: float) -> str:
    total = max(0, int(math.floor(float(seconds or 0))))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def slugify(title: str) -> str:
    text = unicodedata.normalize("NFKD", title or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _NON_ALNUM.sub("-", text.lower()).strip("-")
    text = text[:60].strip("-")
    return text or "transcript"


def filename_for(title: str, with_timestamps: bool) -> str:
    suffix = "-with-timestamps" if with_timestamps else ""
    return f"{slugify(title)}{suffix}.txt"


def group_paragraphs(segments: List[dict]) -> List[str]:
    """Join short caption lines into readable paragraphs, like the web page does."""
    paragraphs: List[str] = []
    current: List[str] = []
    words = 0
    for segment in segments:
        text = segment["text"]
        current.append(text)
        words += len([word for word in text.split() if word])
        if words >= PARAGRAPH_WORDS and _SENTENCE_END.search(text):
            paragraphs.append(" ".join(current))
            current = []
            words = 0
    if current:
        paragraphs.append(" ".join(current))
    return paragraphs


def build_txt(transcript: dict, with_timestamps: bool) -> str:
    header = f"{transcript['title']}\n{transcript['url']}\n\n"
    segments = transcript["segments"]
    if with_timestamps:
        lines = [
            f"[{format_timestamp(segment['start'])}] {segment['text']}"
            for segment in segments
        ]
        return header + "\n".join(lines) + "\n"
    return header + "\n\n".join(group_paragraphs(segments)) + "\n"

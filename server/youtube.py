"""YouTube link parsing and free video metadata (title, channel, thumbnail)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

from .errors import AppError

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
METADATA_TIMEOUT_SECONDS = 8
USER_AGENT = "Brickscribe/1.0"

_OFFLINE_MESSAGE = (
    "Cannot reach YouTube. Check your internet connection and try again. "
    "Your saved transcripts still work without internet."
)


def extract_video_id(text: str) -> Optional[str]:
    """Return the 11-character video id from a YouTube link, or None.

    Accepts full links (watch, youtu.be, shorts, embed, live), links without
    a scheme, and a bare video id.
    """
    if not text:
        return None
    value = text.strip()
    if not value:
        return None
    if VIDEO_ID_RE.match(value):
        return value

    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = "https://" + value

    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None

    host = (parsed.hostname or "").lower()
    for prefix in ("www.", "m.", "music."):
        if host.startswith(prefix):
            host = host[len(prefix):]

    if host == "youtu.be":
        candidate = parsed.path.lstrip("/").split("/")[0]
        return candidate if VIDEO_ID_RE.match(candidate) else None

    if host in ("youtube.com", "youtube-nocookie.com"):
        if parsed.path.rstrip("/") == "/watch":
            candidate = urllib.parse.parse_qs(parsed.query).get("v", [None])[0]
            return candidate if candidate and VIDEO_ID_RE.match(candidate) else None
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            candidate = parts[1]
            return candidate if VIDEO_ID_RE.match(candidate) else None

    return None


def fetch_metadata(video_id: str) -> dict:
    """Fetch the title, channel, and thumbnail from YouTube's public oEmbed.

    oEmbed is free and needs no API key. It also gives us a quick, honest
    connectivity check before we ask for captions.
    """
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    oembed_url = "https://www.youtube.com/oembed?" + urllib.parse.urlencode(
        {"url": watch_url, "format": "json"}
    )
    request = urllib.request.Request(
        oembed_url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )

    try:
        with urllib.request.urlopen(request, timeout=METADATA_TIMEOUT_SECONDS) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403, 404):
            raise AppError(
                "video_unavailable",
                "YouTube cannot open this video. It may be private, removed, or the link is wrong.",
                422,
            ) from exc
        raise AppError(
            "fetch_failed",
            "YouTube did not answer correctly. Please try again in a minute.",
            502,
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AppError("offline", _OFFLINE_MESSAGE, 503) from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise AppError(
            "fetch_failed",
            "YouTube sent an unexpected answer. Please try again in a minute.",
            502,
        ) from exc

    title = (data.get("title") or "").strip() if isinstance(data, dict) else ""
    channel = (data.get("author_name") or "").strip() if isinstance(data, dict) else ""
    thumbnail = (
        (data.get("thumbnail_url") or "").strip() if isinstance(data, dict) else ""
    )
    return {
        "title": title or "Untitled YouTube video",
        "channel": channel,
        "thumbnailUrl": thumbnail or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
    }

"""Fetch a YouTube video's captions. Free, no API key.

Primary path: `youtube-transcript-api` (uses YouTube's public caption tracks).
Fallback paths, used only when the primary path is blocked or fails:
1. TranscribeYouTube, a free hosted service (no key) that fetches captions from
a home connection.
2. `yt-dlp` subtitle download.
All paths return the same normalized shape.
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional

from youtube_transcript_api import (
    AgeRestricted,
    CouldNotRetrieveTranscript,
    InvalidVideoId,
    IpBlocked,
    NoTranscriptFound,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
    YouTubeRequestFailed,
    YouTubeTranscriptApi,
)

from .errors import AppError

NO_CAPTIONS_MESSAGE = (
    "This video does not have captions that we can fetch. "
    "Try a video that has subtitles turned on."
)
UNAVAILABLE_MESSAGE = (
    "YouTube will not give captions for this video. "
    "It may be private, age-restricted, or removed."
)
BLOCKED_MESSAGE = (
    "YouTube blocked the caption request for now. Please try again in a minute."
)
OFFLINE_MESSAGE = (
    "Cannot reach YouTube. Check your internet connection and try again. "
    "Your saved transcripts still work without internet."
)
FAILED_MESSAGE = "Could not get the captions for this video. Please try again."
SERVICE_LIMITED_MESSAGE = (
    "The free transcript service is over its limit for now. "
    "Please try again {when}."
)
SERVICE_DOWN_MESSAGE = (
    "The free transcript service is busy or down right now. "
    "Please try again in a few minutes."
)
SERVICE_UNREACHABLE_MESSAGE = (
    "The app could not reach the free transcript service. "
    "Please try again in a few minutes."
)

_WHITESPACE = re.compile(r"\s+")
_VTT_TIMESTAMP = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})")
_HTML_TAG = re.compile(r"<[^>]+>")


@dataclass
class CaptionSegment:
    start: float
    duration: float
    text: str


@dataclass
class CaptionResult:
    segments: List[CaptionSegment]
    language_code: str
    language_name: str
    is_generated: bool
    source: str


def clean_text(value: str) -> str:
    """Collapse whitespace and decode entities so captions read like prose."""
    text = (value or "").replace("\u200b", "").replace("\xa0", " ")
    text = html.unescape(text)
    return _WHITESPACE.sub(" ", text).strip()


def normalize_segments(raw: Iterable[CaptionSegment]) -> List[CaptionSegment]:
    """Drop empty snippets and exact back-to-back repeats (common in auto captions)."""
    segments: List[CaptionSegment] = []
    previous_key = ""
    for item in raw:
        text = clean_text(item.text)
        if not text:
            continue
        key = text.casefold()
        if key == previous_key:
            continue
        previous_key = key
        segments.append(
            CaptionSegment(
                start=round(max(0.0, float(item.start)), 2),
                duration=round(max(0.0, float(item.duration)), 2),
                text=text,
            )
        )
    return segments


def _preferred_transcript(transcripts: list):
    """Pick the best caption track: English first, written captions before auto."""

    def rank(transcript) -> tuple:
        base_language = (transcript.language_code or "").split("-")[0].lower()
        return (0 if base_language == "en" else 1, 1 if transcript.is_generated else 0)

    return min(transcripts, key=rank)


def _from_transcript_api(video_id: str) -> CaptionResult:
    transcript_list = YouTubeTranscriptApi().list(video_id)
    transcripts = list(transcript_list)
    if not transcripts:
        raise AppError("no_captions", NO_CAPTIONS_MESSAGE, 422)

    transcript = _preferred_transcript(transcripts)
    fetched = transcript.fetch()
    raw = [CaptionSegment(snippet.start, snippet.duration, snippet.text) for snippet in fetched]
    segments = normalize_segments(raw)
    if not segments:
        raise AppError("no_captions", NO_CAPTIONS_MESSAGE, 422)

    return CaptionResult(
        segments=segments,
        language_code=transcript.language_code or "en",
        language_name=transcript.language or "English",
        is_generated=bool(transcript.is_generated),
        source="youtube-transcript-api",
    )


def _vtt_seconds(value: str) -> float:
    match = _VTT_TIMESTAMP.match(value.strip())
    if not match:
        return 0.0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    millis = int(match.group(4))
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0


def parse_vtt(content: str) -> List[CaptionSegment]:
    """Parse a WebVTT file into segments.

    Auto-generated VTT cues often repeat the previous cue and add new words.
    When a cue starts with the previous cue's text, keep only the new part.
    """
    segments: List[CaptionSegment] = []
    previous_text = ""
    lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        if "-->" not in line:
            index += 1
            continue

        try:
            left, right = line.split("-->", 1)
            start = _vtt_seconds(left)
            end = _vtt_seconds(right.strip().split(" ")[0])
        except (ValueError, IndexError):
            index += 1
            continue

        text_lines: List[str] = []
        index += 1
        while index < len(lines) and lines[index].strip() != "":
            if "-->" in lines[index]:
                break
            cleaned = clean_text(_HTML_TAG.sub("", lines[index]))
            if cleaned:
                text_lines.append(cleaned)
            index += 1

        text = clean_text(" ".join(text_lines))
        if not text:
            continue

        new_text = text
        if text == previous_text:
            new_text = ""
        elif previous_text and text.startswith(previous_text):
            new_text = text[len(previous_text):].strip(" ,")
        elif previous_text and previous_text.startswith(text):
            new_text = ""
        previous_text = text

        if new_text:
            segments.append(
                CaptionSegment(
                    start=round(start, 2),
                    duration=round(max(0.0, end - start), 2),
                    text=new_text,
                )
            )
    return segments


def _offline_hints(stderr: str) -> bool:
    lowered = (stderr or "").lower()
    keys = (
        "failed to resolve",
        "getaddrinfo",
        "name or service not known",
        "temporary failure in name resolution",
        "network is unreachable",
        "connection refused",
        "timed out",
        "unable to download webpage",
    )
    return any(key in lowered for key in keys)


# Free hosted transcript service, no API key. It fetches captions from a
# residential connection, so it still works when YouTube blocks this server.
# Limits per IP: 5 requests a minute, 30 an hour, 100 a day.
PUBLIC_API_URL = "https://transcribeyoutube.com/api/transcript"
PUBLIC_API_TIMEOUT = 30

# yt-dlp player clients, tried in order. The default client often asks cloud
# IPs for a sign-in (bot check); the android_vr client usually still answers.
_YTDLP_ATTEMPTS = (
    ["--extractor-args", "youtube:player_client=android_vr"],
    [],
)


def _run_ytdlp(video_id: str, temp_dir: str, extra_args: list) -> subprocess.CompletedProcess:
    command = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--skip-download",
        "--no-playlist",
        "--no-warnings",
        "--no-progress",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "en.*,en-orig",
        "--sub-format",
        "vtt",
        "--socket-timeout",
        "12",
        "--retries",
        "1",
        *extra_args,
        "-o",
        os.path.join(temp_dir, "%(id)s.%(ext)s"),
        f"https://www.youtube.com/watch?v={video_id}",
    ]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )


def _ytdlp_error(stderr: str) -> Optional[AppError]:
    """Map a yt-dlp failure to a friendly error, or None to mean "try again"."""
    if _offline_hints(stderr):
        return AppError("offline", OFFLINE_MESSAGE, 503)
    lowered = (stderr or "").lower()
    if "no subtitles" in lowered:
        return AppError("no_captions", NO_CAPTIONS_MESSAGE, 422)
    if any(
        key in lowered
        for key in (
            "video unavailable",
            "private video",
            "age-restricted",
            "age restricted",
            "removed",
            "not available",
        )
    ):
        return AppError("video_unavailable", UNAVAILABLE_MESSAGE, 422)
    return None


class _HostedUnavailable(Exception):
    """The free hosted transcript service could not help right now."""

    def __init__(self, code: str, message: str, status: int = 503) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _retry_when(seconds) -> str:
    """Turn a wait in seconds into plain words, for example "in about 2 minutes"."""
    try:
        value = int(seconds)
    except (TypeError, ValueError):
        return "in a minute"
    if value <= 0:
        return "in a minute"
    if value <= 90:
        return "in about a minute"
    minutes = (value + 59) // 60
    return f"in about {minutes} minutes"


def _from_public_api(video_id: str) -> CaptionResult:
    """Fallback: ask the free TranscribeYouTube API (no key) for captions.

    Raise _HostedUnavailable when the service cannot help right now (rate
    limit, network, or a failed extraction) so the caller can try the next
    fallback and keep the reason. Raise AppError when the service gives a
    final answer about the video.
    """
    payload = json.dumps(
        {
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "lang": "en",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        PUBLIC_API_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Brickscribe/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=PUBLIC_API_TIMEOUT) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read()
        except Exception:  # noqa: BLE001 - the error body is optional.
            pass
        if exc.code == 429:
            retry_after = None
            try:
                parsed = json.loads(body.decode("utf-8", errors="replace"))
                if isinstance(parsed, dict):
                    retry_after = parsed.get("retryAfter")
            except ValueError:
                pass
            raise _HostedUnavailable(
                "rate_limited",
                SERVICE_LIMITED_MESSAGE.format(when=_retry_when(retry_after)),
            ) from exc
        raise _HostedUnavailable("service_unavailable", SERVICE_DOWN_MESSAGE) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise _HostedUnavailable("service_unavailable", SERVICE_UNREACHABLE_MESSAGE) from exc

    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
    except ValueError:
        raise _HostedUnavailable("service_unavailable", SERVICE_DOWN_MESSAGE) from None
    if not isinstance(data, dict):
        raise _HostedUnavailable("service_unavailable", SERVICE_DOWN_MESSAGE)

    if not data.get("ok"):
        code = data.get("error")
        if code == "NO_CAPTIONS":
            raise AppError("no_captions", NO_CAPTIONS_MESSAGE, 422)
        if code == "INVALID_VIDEO_ID":
            raise AppError("video_unavailable", UNAVAILABLE_MESSAGE, 422)
        if code == "RATE_LIMITED":
            raise _HostedUnavailable(
                "rate_limited",
                SERVICE_LIMITED_MESSAGE.format(when=_retry_when(data.get("retryAfter"))),
            )
        raise _HostedUnavailable("service_unavailable", SERVICE_DOWN_MESSAGE)

    raw: List[CaptionSegment] = []
    for item in data.get("transcript") or []:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start") or 0)
            duration = float(item.get("dur") or 0)
        except (TypeError, ValueError):
            continue
        raw.append(CaptionSegment(start, duration, str(item.get("text") or "")))
    segments = normalize_segments(raw)
    if not segments:
        raise _HostedUnavailable("service_unavailable", SERVICE_DOWN_MESSAGE)

    language_code = str(data.get("selectedLang") or "en")
    language_name = language_code
    for track in data.get("languages") or []:
        if isinstance(track, dict) and track.get("code") == language_code:
            language_name = str(track.get("name") or language_code)
            break

    return CaptionResult(
        segments=segments,
        language_code=language_code,
        language_name=language_name,
        is_generated=bool(data.get("isAutoGenerated")),
        source="transcribeyoutube.com",
    )


def _from_ytdlp(video_id: str) -> CaptionResult:
    """Fallback: download English subtitles with yt-dlp and parse the VTT."""
    last_stderr = ""
    with tempfile.TemporaryDirectory(prefix="brickscribe-") as temp_dir:
        files: List[Path] = []
        for extra_args in _YTDLP_ATTEMPTS:
            try:
                process = _run_ytdlp(video_id, temp_dir, extra_args)
            except subprocess.TimeoutExpired as exc:
                last_stderr = "timed out"
                continue
            except OSError as exc:
                raise AppError("fetch_failed", FAILED_MESSAGE, 502) from exc

            last_stderr = process.stderr or ""
            files = sorted(
                Path(temp_dir).glob("*.vtt"),
                key=lambda path: path.stat().st_size,
                reverse=True,
            )
            if files:
                break
            error = _ytdlp_error(last_stderr)
            if error is not None:
                raise error

        if not files:
            if "timed out" in last_stderr.lower():
                raise AppError(
                    "fetch_failed",
                    "YouTube took too long to answer. Please try again.",
                    504,
                )
            raise AppError("blocked", BLOCKED_MESSAGE, 503)

        content = files[0].read_text(encoding="utf-8", errors="replace")
        segments = normalize_segments(parse_vtt(content))
        if not segments:
            raise AppError("no_captions", NO_CAPTIONS_MESSAGE, 422)

        return CaptionResult(
            segments=segments,
            language_code="en",
            language_name="English",
            is_generated=True,
            source="yt-dlp",
        )


def fetch_caption(video_id: str) -> CaptionResult:
    """Get captions for a video. Raise AppError with a friendly message on failure."""
    try:
        return _from_transcript_api(video_id)
    except AppError:
        raise
    except (TranscriptsDisabled, NoTranscriptFound) as exc:
        raise AppError("no_captions", NO_CAPTIONS_MESSAGE, 422) from exc
    except (VideoUnavailable, VideoUnplayable, AgeRestricted, InvalidVideoId) as exc:
        raise AppError("video_unavailable", UNAVAILABLE_MESSAGE, 422) from exc
    except (RequestBlocked, IpBlocked, YouTubeRequestFailed, CouldNotRetrieveTranscript):
        pass  # Try the fallbacks below.
    except (ConnectionError, TimeoutError):
        # YouTube is not reachable. No fallback can help; say so plainly.
        raise AppError("offline", OFFLINE_MESSAGE, 503)

    # The first path was blocked. Try the free hosted service, which fetches
    # from a home connection and is not blocked the same way.
    hosted_issue: Optional[_HostedUnavailable] = None
    try:
        hosted = _from_public_api(video_id)
    except AppError:
        raise
    except _HostedUnavailable as exc:
        hosted_issue = exc
        hosted = None
    except Exception:  # noqa: BLE001 - a fallback must never crash the request.
        hosted_issue = _HostedUnavailable("service_unavailable", SERVICE_DOWN_MESSAGE)
        hosted = None
    if hosted is not None:
        return hosted

    try:
        return _from_ytdlp(video_id)
    except AppError as exc:
        # If the last path is blocked too, report why the free service failed
        # instead of blaming YouTube again.
        if hosted_issue is not None and exc.code == "blocked":
            raise AppError(hosted_issue.code, hosted_issue.message, hosted_issue.status) from exc
        raise
    except Exception as exc:  # noqa: BLE001 - keep the API response predictable.
        raise AppError("fetch_failed", FAILED_MESSAGE, 502) from exc

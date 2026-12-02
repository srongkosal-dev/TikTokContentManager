"""Manual URL provider: validates and normalises TikTok URLs the user pastes."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from services.providers.base_provider import BaseProvider

_VIDEO_RE = re.compile(
    r"^https?://(?:www\.|m\.)?tiktok\.com/@(?P<user>[\w.\-]+)/video/(?P<id>\d{8,25})(?:[/?#].*)?$",
    re.IGNORECASE,
)
_SHORT_RE = re.compile(r"^https?://(?:vm|vt)\.tiktok\.com/(?P<code>[A-Za-z0-9]+)/?(?:\?.*)?$", re.IGNORECASE)
_PROFILE_RE = re.compile(
    r"^https?://(?:www\.|m\.)?tiktok\.com/@(?P<user>[\w.\-]+)/?(?:\?.*)?$", re.IGNORECASE
)


@dataclass
class UrlParseResult:
    valid: list[tuple[str, str | None]] = field(default_factory=list)  # (normalised url, video_id)
    duplicates: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)

    @property
    def submitted(self) -> int:
        return len(self.valid) + len(self.duplicates) + len(self.invalid)


def normalize_video_url(url: str) -> tuple[str, str | None] | None:
    """Return (canonical_url, video_id) or None if not a TikTok video URL.

    Short links (vm./vt.tiktok.com) are accepted; their video ID is resolved
    at download time, so it is None here.
    """
    url = url.strip()
    if m := _VIDEO_RE.match(url):
        return f"https://www.tiktok.com/@{m['user']}/video/{m['id']}", m["id"]
    if m := _SHORT_RE.match(url):
        host = "vm" if "//vm." in url.lower() else "vt"
        return f"https://{host}.tiktok.com/{m['code']}/", None
    return None


def normalize_profile_url(url: str) -> str | None:
    if m := _PROFILE_RE.match(url.strip()):
        return f"https://www.tiktok.com/@{m['user']}"
    return None


def parse_url_list(text: str) -> UrlParseResult:
    """Parse one URL per line: validate, normalise and remove duplicates."""
    result = UrlParseResult()
    seen: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parsed = normalize_video_url(line)
        if parsed is None:
            result.invalid.append(line)
            continue
        url, video_id = parsed
        key = video_id or url
        if key in seen:
            result.duplicates.append(line)
            continue
        seen.add(key)
        result.valid.append((url, video_id))
    return result


class ManualUrlProvider(BaseProvider):
    name = "Manual URL import"
    supports_profiles = False

    def is_available(self) -> tuple[bool, str]:
        return True, "Always available"

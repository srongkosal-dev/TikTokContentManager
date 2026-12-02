"""Provider interface for authorized video sources.

Every source of video data (manual URLs, an official API, a supported
extractor) implements `BaseProvider`. The rest of the app depends only on
this interface, so a source can be added, updated or replaced without
touching the UI or the queue.

Rules every provider must follow:
- Only access publicly available or explicitly authorized content.
- Never bypass login, privacy settings, CAPTCHA or rate limits.
- Report unavailability honestly via `is_available()`; never fake results.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class ProviderUnavailableError(RuntimeError):
    """Raised when a provider cannot serve a request (not configured, blocked, unsupported)."""


@dataclass
class VideoInfo:
    video_id: str
    url: str
    author: str | None = None
    caption: str | None = None
    thumbnail_url: str | None = None
    duration: float | None = None
    upload_date: str | None = None
    extra: dict = field(default_factory=dict)


class ProfileSession(ABC):
    """An open listing of one profile's videos, read page by page (newest first).

    Pages are fetched lazily, so a 1,000-video profile is only read as far as
    the user actually needs.
    """

    def __init__(self, profile_url: str):
        self.profile_url = profile_url
        self.total: int | None = None   # None when the source cannot tell
        self.exhausted = False          # True when there are no more videos

    @abstractmethod
    def next_page(self, size: int) -> list[VideoInfo]:
        """Return up to `size` more videos. Sets `exhausted` at the end. Blocking."""

    def close(self) -> None:
        """Release resources (network sessions)."""


class BaseProvider(ABC):
    name: str = "Provider"
    supports_profiles: bool = False

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Return (available, human-readable reason)."""

    def open_profile(self, profile_url: str) -> ProfileSession:
        """Start listing a profile's publicly available videos."""
        raise ProviderUnavailableError(f"{self.name} does not support profile discovery")

"""yt-dlp adapter: downloads publicly accessible TikTok videos.

Uses yt-dlp's standard requests only — no browser impersonation, cookies or
login — so content that TikTok restricts is reported as a failure rather
than worked around.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from modules.thumbnail_generator import find_ffmpeg
from services.providers.base_provider import BaseProvider, ProfileSession, VideoInfo

log = logging.getLogger(__name__)

# Prefer H.264 MP4 (plays everywhere); TikTok also serves H.265 which some players lack.
# Videos are mostly vertical, so quality limits apply to the width (the short side).
FORMATS = {
    "Best available": "best[vcodec^=h264][ext=mp4]/best[ext=mp4]/best",
    "1080p": "best[width<=?1080][vcodec^=h264]/best[width<=?1080]/best",
    "720p": "best[width<=?720][vcodec^=h264]/best[width<=?720]/best",
    "480p": "best[width<=?480][vcodec^=h264]/best[width<=?480]/best",
}

# Source metadata kept in the database for Phase 6 (captions, hashtags, metadata.json).
KEEP_METADATA = (
    "id", "title", "description", "uploader", "uploader_id", "channel", "channel_id",
    "upload_date", "timestamp", "duration", "width", "height", "fps", "vcodec",
    "view_count", "like_count", "comment_count", "repost_count", "thumbnail",
    "webpage_url", "track", "artists", "tags",
)

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


class DownloadStopped(Exception):
    """The download was stopped on request. `reason` is 'pause', 'cancel' or 'shutdown'."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class DownloadFailed(Exception):
    """The download failed; the message is suitable for showing to the user."""


@dataclass
class DownloadResult:
    info: dict = field(default_factory=dict)
    video_path: Path | None = None
    file_size: int = 0
    skipped: bool = False  # True when the duplicate check said "already in library"

    @property
    def metadata(self) -> dict:
        return {k: self.info.get(k) for k in KEEP_METADATA if self.info.get(k) is not None}


def friendly_error(message: str) -> str:
    msg = _ANSI.sub("", message).replace("ERROR: ", "").strip()
    msg = re.sub(r"^\[\w+\]\s*\d*:?\s*", "", msg)                     # "[TikTok] 123: " prefix
    msg = re.split(r";?\s*please report this issue", msg, flags=re.I)[0]  # yt-dlp boilerplate
    low = msg.lower()
    if "http error 403" in low or "forbidden" in low:
        return "TikTok refused the request (HTTP 403). The video may be restricted, or requests are being rate-limited; try again later."
    if "http error 404" in low or "not available" in low or "unable to find" in low or "status code 10204" in low:
        return "Video not found or no longer available."
    if "unexpected response from webpage" in low or "rate" in low and "limit" in low:
        return ("TikTok refused the request. This is usually temporary rate limiting after many "
                "downloads; wait a while (e.g. 30–60 minutes), then select Retry.")
    if "ip address is blocked" in low:
        return ("TikTok did not allow access to this video from your network. It may not exist, "
                "be region-restricted, or requests may be rate-limited; try again later.")
    if "private" in low:
        return "This video is private and cannot be downloaded."
    if "login" in low or "log in" in low or "sign in" in low:
        return "This video requires signing in, which the app does not do."
    if any(k in low for k in ("timed out", "getaddrinfo", "connection", "network is unreachable", "ssl")):
        return "Network error: check your internet connection and try again."
    if "unsupported url" in low:
        return "This link is not a supported TikTok video URL."
    return msg[:240] or "Unknown download error."


class _YdlLogger:
    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug] "):
            log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        log.info("yt-dlp: %s", _ANSI.sub("", msg))

    def error(self, msg: str) -> None:
        log.warning("yt-dlp: %s", _ANSI.sub("", msg))


def _profile_error(message: str) -> str:
    low = message.lower()
    if "secondary user id" in low or "unable to extract" in low and "user" in low:
        return ("TikTok did not return this profile. The account may not exist or be private, or "
                "requests are being rate-limited (usually temporary); try again later.")
    return friendly_error(message)


def _entry_to_video(entry: dict, fallback_author: str | None) -> VideoInfo | None:
    """Convert one yt-dlp listing entry (full or flat) into a VideoInfo."""
    video_id = str(entry.get("id") or "")
    if not video_id.isdigit():
        return None
    author = entry.get("uploader") or entry.get("channel") or fallback_author
    url = entry.get("webpage_url") or entry.get("url") or ""
    if "/video/" not in url:
        url = f"https://www.tiktok.com/@{author or '_'}/video/{video_id}"
    thumb = entry.get("thumbnail")
    if not thumb and entry.get("thumbnails"):
        thumb = (entry["thumbnails"][-1] or {}).get("url")
    upload_date = entry.get("upload_date")
    if not upload_date and entry.get("timestamp"):
        from datetime import datetime, timezone
        upload_date = datetime.fromtimestamp(entry["timestamp"], tz=timezone.utc).strftime("%Y%m%d")
    return VideoInfo(
        video_id=video_id, url=url, author=author,
        caption=entry.get("description") or entry.get("title"),
        thumbnail_url=thumb, duration=entry.get("duration"), upload_date=upload_date,
        extra={k: entry.get(k) for k in ("view_count", "like_count", "comment_count") if entry.get(k) is not None},
    )


class YtDlpProfileSession(ProfileSession):
    """Keeps yt-dlp's lazy entry iterator open so each page continues where the last stopped."""

    def __init__(self, profile_url: str):
        super().__init__(profile_url)
        self._ydl = None
        self._entries = None
        self._handle = profile_url.rstrip("/").rsplit("@", 1)[-1] or None

    def _open(self) -> None:
        import yt_dlp

        self._ydl = yt_dlp.YoutubeDL({
            "extract_flat": "in_playlist", "skip_download": True, "quiet": True,
            "socket_timeout": 30, "logger": _YdlLogger(),
        })
        try:
            info = self._ydl.extract_info(self.profile_url, download=False, process=False)
        except Exception as exc:  # noqa: BLE001
            raise DownloadFailed(_profile_error(str(exc))) from None
        if not info or "entries" not in info:
            raise DownloadFailed("No videos were returned for this profile.")
        count = info.get("playlist_count")
        self.total = int(count) if isinstance(count, int) else None
        self._entries = iter(info["entries"])

    def next_page(self, size: int) -> list[VideoInfo]:
        if self.exhausted:
            return []
        if self._entries is None:
            self._open()
        page: list[VideoInfo] = []
        while len(page) < size:
            try:
                entry = next(self._entries)
            except StopIteration:
                self.exhausted = True
                break
            except Exception as exc:  # noqa: BLE001 - network error mid-listing
                if page:
                    log.warning("Profile listing stopped early: %s", exc)
                    break  # return what we have; the next call retries
                raise DownloadFailed(_profile_error(str(exc))) from None
            if entry and (video := _entry_to_video(entry, self._handle)):
                page.append(video)
        return page

    def close(self) -> None:
        if self._ydl is not None:
            self._ydl.close()
            self._ydl = None


class YtDlpProvider(BaseProvider):
    name = "yt-dlp (public videos)"
    supports_profiles = True

    def open_profile(self, profile_url: str) -> ProfileSession:
        return YtDlpProfileSession(profile_url)

    def is_available(self) -> tuple[bool, str]:
        try:
            import yt_dlp  # noqa: F401
        except ImportError:
            return False, "yt-dlp is not installed"
        return True, "Ready"

    def download(
        self,
        url: str,
        target: Path | Callable[[dict], Path],
        *,
        quality: str = "Best available",
        should_stop: Callable[[], str | None] = lambda: None,
        on_progress: Callable[[float, float | None, float | None], None] = lambda *_: None,
        skip_if: Callable[[dict], bool] | None = None,
    ) -> DownloadResult:
        """Download one video to `target` + ".<ext>" (target = path without extension,
        e.g. ...\\@creator\\3_My caption  ->  ...\\@creator\\3_My caption.mp4).

        `target` may be a callable that receives the extracted video info and
        returns that path, so the file can be named after the creator and
        caption before downloading starts.

        Raises DownloadStopped when `should_stop()` returns a reason, and
        DownloadFailed for any other problem.
        """
        import yt_dlp

        stop_reason: list[str] = []

        def hook(d: dict) -> None:
            reason = should_stop()
            if reason:
                stop_reason.append(reason)
                raise yt_dlp.utils.DownloadCancelled(reason)
            if d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                on_progress(done / total if total else 0.0, d.get("speed"), d.get("eta"))
            elif d.get("status") == "finished":
                on_progress(1.0, None, 0)

        opts = {
            "format": FORMATS.get(quality, FORMATS["Best available"]),
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": False,
            "noprogress": True,
            "continuedl": True,        # resume .part files after pause
            "overwrites": False,
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 30,
            "logger": _YdlLogger(),
            "progress_hooks": [hook],
        }
        ffmpeg = find_ffmpeg()
        if ffmpeg:
            opts["ffmpeg_location"] = ffmpeg

        try:
            # Step 1: read the video's information (no download yet).
            with yt_dlp.YoutubeDL(opts) as ydl:
                if reason := should_stop():
                    raise DownloadStopped(reason)
                info = ydl.extract_info(url, download=False)
            if info is None:
                raise DownloadFailed("No video information was returned for this link.")
            if info.get("_type") in ("playlist", "multi_video"):
                raise DownloadFailed("This link points to several videos; use a single video link.")
            if skip_if and skip_if(info):
                return DownloadResult(info=info, skipped=True)
            if reason := should_stop():
                raise DownloadStopped(reason)

            # Step 2: decide the file name from that information, then download to it.
            stem = Path(target(info) if callable(target) else target)
            stem.parent.mkdir(parents=True, exist_ok=True)
            template = str(stem).replace("%", "%%") + ".%(ext)s"  # '%' in captions is literal
            with yt_dlp.YoutubeDL({**opts, "outtmpl": {"default": template}}) as ydl:
                info = ydl.process_ie_result(info, download=True)
        except DownloadStopped:
            raise
        except DownloadFailed:
            raise
        except Exception as exc:  # noqa: BLE001 - yt-dlp raises many types
            if stop_reason:
                raise DownloadStopped(stop_reason[0]) from None
            log.warning("Download failed for %s: %s", url, exc)
            raise DownloadFailed(friendly_error(str(exc))) from None

        if stop_reason:
            raise DownloadStopped(stop_reason[0])
        path = self._find_output(info, stem)
        if path is None:
            raise DownloadFailed("Download finished but the video file was not found.")
        return DownloadResult(info=info, video_path=path, file_size=path.stat().st_size)

    @staticmethod
    def _find_output(info: dict, stem: Path) -> Path | None:
        for d in info.get("requested_downloads") or []:
            fp = d.get("filepath")
            if fp and Path(fp).is_file():
                return Path(fp)
        from modules.file_manager import stem_files
        candidates = [p for p in stem_files(stem) if p.suffix not in (".part", ".ytdl")]
        return candidates[0] if candidates else None

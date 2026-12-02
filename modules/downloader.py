"""Chooses the authorized download provider used by the queue."""
from __future__ import annotations

from services.providers.ytdlp_provider import (DownloadFailed, DownloadResult, DownloadStopped,
                                               YtDlpProvider)

__all__ = ["DownloadFailed", "DownloadResult", "DownloadStopped", "get_download_provider"]


def get_download_provider() -> YtDlpProvider:
    return YtDlpProvider()

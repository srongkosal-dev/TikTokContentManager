"""Application-wide configuration: paths, defaults and constants.

No absolute paths are hard-coded: everything is derived from the project
location (source run) or from the user's profile folders (packaged .exe).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "TikTok Content Manager"
APP_SLUG = "TikTokContentManager"
APP_VERSION = "1.1.0"


def is_frozen() -> bool:
    """True when running from a PyInstaller-built executable."""
    return bool(getattr(sys, "frozen", False))


def _project_root() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


ROOT_DIR = _project_root()
ASSETS_DIR = ROOT_DIR / "assets"


def _data_dir() -> Path:
    """Where the database and logs live."""
    if is_frozen():
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / APP_SLUG
    return ROOT_DIR / "data"


DATA_DIR = _data_dir()
DB_PATH = DATA_DIR / "tiktok_content_manager.db"
LOG_DIR = DATA_DIR / "logs"


def default_output_dir() -> Path:
    """Default root folder for downloaded videos."""
    if is_frozen():
        return Path.home() / "TikTok_Content_Manager" / "downloads"
    return ROOT_DIR / "downloads"


THEME_OPTIONS = ("Dark", "Light", "System")
QUALITY_OPTIONS = ("Best available", "1080p", "720p", "480p")
CONCURRENCY_OPTIONS = ("1", "2", "3", "4", "5")

# Stored as text in the `settings` table; booleans are "1" / "0".
DEFAULT_SETTINGS: dict[str, str] = {
    "output_dir": str(default_output_dir()),
    "theme": "Dark",
    "max_concurrent_downloads": "2",
    "auto_create_folders": "1",
    "duplicate_detection": "1",
    "default_quality": "Best available",
    "file_layout": "numbered",
}

# How downloaded files are arranged in the output folder (setting "file_layout").
FILE_LAYOUTS: dict[str, str] = {
    "numbered": "Numbered videos per creator",   # @creator\1_caption.mp4 (+ hidden _info\1_caption\)
    "folders": "One folder per video",           # @creator\YYYY-MM-DD_id\video.mp4 + content files
}

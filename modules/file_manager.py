"""Local file and folder helpers: safe names, sizes, opening in Explorer."""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(name: str, max_length: int = 80, fallback: str = "untitled") -> str:
    """Return a Windows-safe file or folder name."""
    cleaned = _INVALID_CHARS.sub("_", name).strip().rstrip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)[:max_length].strip()
    if not cleaned or cleaned.upper() in _RESERVED:
        cleaned = fallback
    return cleaned


def unique_path(path: Path) -> Path:
    """Return `path`, or `path (2)`, `path (3)`... so nothing is overwritten."""
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    n = 2
    while True:
        candidate = path.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def video_folder(root: Path | str, creator: str | None, upload_date: str | None, video_id: str) -> Path:
    """Return the folder for one video: <root>/@creator/YYYY-MM-DD_videoID.

    `upload_date` is yt-dlp's YYYYMMDD form; unknown values fall back to
    'unknown-creator' / 'unknown-date'. The folder is not created here.
    """
    handle = safe_name((creator or "").lstrip("@"), max_length=60, fallback="unknown-creator")
    if upload_date and len(upload_date) == 8 and upload_date.isdigit():
        date = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"
    else:
        date = "unknown-date"
    return Path(root) / f"@{handle}" / safe_name(f"{date}_{video_id}", max_length=60)


def ensure_dir(path: Path | str) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def folder_stats(path: Path | str) -> tuple[int, int]:
    """Return (total_bytes, file_count) for everything under `path`."""
    total = count = 0
    root = Path(path)
    if not root.exists():
        return 0, 0
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            if f.startswith("."):  # skip hidden placeholders such as .gitkeep
                continue
            try:
                total += (Path(dirpath) / f).stat().st_size
                count += 1
            except OSError:
                continue
    return total, count


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def is_within(path: Path | str, root: Path | str) -> bool:
    """True if `path` is inside `root` (guards destructive operations)."""
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def open_path(path: Path | str) -> bool:
    """Open a folder or file with the default Windows handler."""
    p = Path(path)
    if not p.exists():
        log.warning("Cannot open missing path: %s", p)
        return False
    try:
        if sys.platform == "win32":
            os.startfile(p)  # noqa: S606 - local file, user initiated
        else:
            subprocess.Popen(["xdg-open", str(p)])
        return True
    except OSError:
        log.exception("Failed to open %s", p)
        return False


def delete_folder(path: Path | str, root: Path | str) -> bool:
    """Delete a video folder, but only if it lies inside the output root."""
    p = Path(path)
    if not p.exists():
        return True
    if not is_within(p, root) or p.resolve() == Path(root).resolve():
        log.error("Refusing to delete %s: outside output folder %s", p, root)
        return False
    shutil.rmtree(p)
    remove_empty_parents(p.parent, root)
    return True


def remove_empty_parents(path: Path | str, root: Path | str) -> None:
    """Remove now-empty folders (e.g. an @creator folder) up to, but not including, root."""
    p, root_r = Path(path).resolve(), Path(root).resolve()
    while p != root_r and is_within(p, root_r):
        try:
            p.rmdir()  # only succeeds when empty
        except OSError:
            return
        p = p.parent

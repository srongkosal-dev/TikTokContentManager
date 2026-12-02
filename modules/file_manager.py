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


INFO_DIR = "_info"
_NUMBERED = re.compile(r"^(\d+)_")


def creator_folder(root: Path | str, creator: str | None) -> Path:
    handle = safe_name((creator or "").lstrip("@"), max_length=60, fallback="unknown-creator")
    return Path(root) / f"@{handle}"


MAX_PATH = 259          # Windows/Explorer limit for a full path (UTF-16 units, excl. terminator)
MAX_TITLE = 200         # never longer than this, even in a short output folder
MIN_TITLE = 40          # still this much caption if the output folder is very deep
_INFO_SUFFIX = len("\\metadata.json") + 4  # longest file in _info\<name>\, plus a little margin


def utf16_len(text: str) -> int:
    """Length as Windows counts it (emojis are usually 2 units, not 1)."""
    return len(text.encode("utf-16-le")) // 2


def title_budget(info_dir: Path | str, prefix: str) -> int:
    """How long a caption title may be so every file stays under Windows' path limit.

    The deepest path is <info_dir>\\<prefix><title>\\metadata.json; the video file
    (<creator>\\<prefix><title>.mp4 and yt-dlp's temporary '.f123.mp4.part') is shorter.
    """
    room = MAX_PATH - utf16_len(str(info_dir)) - 1 - utf16_len(prefix) - _INFO_SUFFIX
    return max(MIN_TITLE, min(MAX_TITLE, room))


def _clip(text: str, max_units: int) -> str:
    """Cut `text` to `max_units` UTF-16 units without splitting an emoji, preferring a word break."""
    import emoji

    spans = {m["match_start"]: m["match_end"] for m in emoji.emoji_list(text)}
    out, used, i = [], 0, 0
    while i < len(text):
        j = spans.get(i, i + 1)
        if j < len(text) and text[j] == "️":
            j += 1
        piece = text[i:j]
        if used + utf16_len(piece) > max_units:
            break
        out.append(piece)
        used += utf16_len(piece)
        i = j
    clipped = "".join(out).rstrip("‍")
    space = clipped.rfind(" ")
    if space >= len(clipped) * 3 // 4:  # cut at the last word break if it doesn't lose much
        clipped = clipped[:space]
    return clipped


def caption_title(caption: str | None, video_id: str, max_units: int = MAX_TITLE) -> str:
    """File-name-safe title from the whole caption (all lines joined), as long as
    `max_units` allows. Falls back to the video ID for an empty caption."""
    text = re.sub(r"\s+", " ", caption or "").strip()       # line breaks become spaces
    text = _INVALID_CHARS.sub("_", text)                     # \ / : * ? " < > | are not allowed
    if utf16_len(text) > max_units:
        text = _clip(text, max_units)
    text = text.strip().rstrip(". ")                         # Windows drops trailing dots/spaces
    if not text or text.upper() in _RESERVED:
        return str(video_id)
    return text


def next_number(folder: Path | str) -> int:
    """Next free number for '<n>_title' files in `folder`, also counting reserved
    names in its _info folder (downloads still in progress)."""
    folder = Path(folder)
    highest = 0
    for place in (folder, folder / INFO_DIR):
        if place.is_dir():
            for entry in place.iterdir():
                if m := _NUMBERED.match(entry.name):
                    highest = max(highest, int(m.group(1)))
    return highest + 1


def hide_folder(path: Path | str) -> None:
    """Mark a folder as hidden in Windows Explorer (no-op elsewhere)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        FILE_ATTRIBUTE_HIDDEN = 0x2
        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attrs != -1 and not attrs & FILE_ATTRIBUTE_HIDDEN:
            ctypes.windll.kernel32.SetFileAttributesW(str(path), attrs | FILE_ATTRIBUTE_HIDDEN)
    except Exception:  # noqa: BLE001 - cosmetic only
        log.debug("Could not hide %s", path)


def output_stem(folder_path: Path | str) -> Path:
    """Where a video's file lives (without extension), given its content folder.

    Numbered layout: content folder @creator/_info/<name>  ->  @creator/<name>
    Folder layout:   content folder @creator/<date_id>     ->  @creator/<date_id>/video
    """
    folder = Path(folder_path)
    if folder.parent.name == INFO_DIR:
        return folder.parent.parent / folder.name
    return folder / "video"


def stem_files(stem: Path) -> list[Path]:
    """Files named '<stem>.<anything>' (the video and any partial download pieces)."""
    if not stem.parent.is_dir():
        return []
    prefix = stem.name + "."
    return [p for p in stem.parent.iterdir() if p.is_file() and p.name.startswith(prefix)]


def reveal(path: Path | str) -> bool:
    """Open Explorer with the file selected (or open the folder)."""
    p = Path(path)
    if not p.exists():
        return False
    if sys.platform == "win32" and p.is_file():
        try:
            subprocess.Popen(["explorer", "/select,", str(p)])  # noqa: S603,S607 - user initiated
            return True
        except OSError:
            pass
    return open_path(p if p.is_dir() else p.parent)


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

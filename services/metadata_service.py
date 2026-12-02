"""Phase 6 content files for each downloaded video.

    caption.txt    original caption, byte-for-byte as published (UTF-8)
    emojis.txt     one emoji per line
    hashtags.txt   one #hashtag per line
    thumbnail.jpg  creator's cover image, or a frame grabbed with FFmpeg
    metadata.json  source metadata + extracted fields

Files are written atomically (temp file + rename) so a crash never leaves a
half-written file. Failures here never fail the download itself.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import requests

from config.settings import APP_NAME, APP_VERSION
from modules.caption_extractor import extract_caption
from modules.emoji_extractor import extract_emojis
from modules.hashtag_extractor import extract_hashtags
from modules.thumbnail_generator import ThumbnailError, generate_thumbnail, save_cover_image

log = logging.getLogger(__name__)

CAPTION_FILE = "caption.txt"
EMOJIS_FILE = "emojis.txt"
HASHTAGS_FILE = "hashtags.txt"
THUMBNAIL_FILE = "thumbnail.jpg"
METADATA_FILE = "metadata.json"


@dataclass
class ContentResult:
    caption: str
    emojis: list[str]
    hashtags: list[str]
    thumbnail_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


def _write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    # newline="" keeps the caption's own line breaks exactly as published.
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def save_metadata(folder: Path, caption: str, emojis: list[str], hashtags: list[str],
                  metadata: dict) -> dict[str, Path]:
    """Write caption.txt, emojis.txt, hashtags.txt and metadata.json into `folder`."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = {name: folder / name for name in (CAPTION_FILE, EMOJIS_FILE, HASHTAGS_FILE, METADATA_FILE)}
    _write_text(paths[CAPTION_FILE], caption)
    _write_text(paths[EMOJIS_FILE], "\n".join(emojis) + ("\n" if emojis else ""))
    _write_text(paths[HASHTAGS_FILE], "".join(f"#{h}\n" for h in hashtags))
    doc = {
        "video_id": metadata.get("id"),
        "url": metadata.get("webpage_url"),
        "caption": caption,
        "emojis": emojis,
        "hashtags": hashtags,
        "source": metadata,
        "saved_by": f"{APP_NAME} {APP_VERSION}",
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    }
    _write_text(paths[METADATA_FILE], json.dumps(doc, ensure_ascii=False, indent=2))
    return paths


def _fetch_cover(url: str, out: Path) -> Path | None:
    try:
        r = requests.get(url, timeout=15)
        r.raise_for_status()
        return save_cover_image(r.content, out)
    except (requests.RequestException, ThumbnailError) as exc:
        log.info("Cover image unavailable (%s); using a video frame instead", exc)
        return None


def process_content(folder: Path, video_path: Path | None, metadata: dict,
                    fetch_cover: bool = True) -> ContentResult:
    """Extract caption/emojis/hashtags, write the content files and a thumbnail."""
    folder = Path(folder)
    caption = extract_caption(metadata)
    result = ContentResult(caption, extract_emojis(caption), extract_hashtags(caption))
    try:
        save_metadata(folder, caption, result.emojis, result.hashtags, metadata)
    except OSError as exc:
        result.warnings.append(f"Content files could not be written: {exc}")

    thumb = folder / THUMBNAIL_FILE
    if thumb.is_file() and thumb.stat().st_size > 0:
        result.thumbnail_path = thumb
    else:
        if fetch_cover and metadata.get("thumbnail"):
            result.thumbnail_path = _fetch_cover(metadata["thumbnail"], thumb)
        if result.thumbnail_path is None and video_path:
            try:
                result.thumbnail_path = generate_thumbnail(Path(video_path), thumb)
            except ThumbnailError as exc:
                result.warnings.append(f"No thumbnail: {exc}")
    for w in result.warnings:
        log.warning("%s: %s", folder.name, w)
    return result

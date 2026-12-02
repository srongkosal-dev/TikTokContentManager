"""FFmpeg discovery and thumbnail generation.

`generate_thumbnail()` grabs a frame from the downloaded video with FFmpeg.
`save_cover_image()` converts the source's own cover image (if one was
downloaded) to JPEG; it is preferred because it is what the creator chose.
"""
from __future__ import annotations

import io
import logging
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def find_ffmpeg() -> str | None:
    """Return the FFmpeg executable: system PATH first, then the bundled imageio-ffmpeg binary."""
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - optional dependency
        log.warning("FFmpeg not found on PATH and imageio-ffmpeg unavailable")
        return None


class ThumbnailError(RuntimeError):
    pass


def _run_ffmpeg(ffmpeg: str, video: Path, out: Path, seek: float) -> bool:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", str(seek), "-i", str(video),
           "-frames:v", "1", "-q:v", "3", str(out)]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # no console flash
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("FFmpeg failed for %s: %s", video, exc)
        return False
    if proc.returncode != 0:
        log.debug("FFmpeg stderr: %s", proc.stderr.decode(errors="replace")[-500:])
    return proc.returncode == 0 and out.is_file() and out.stat().st_size > 0


def generate_thumbnail(video_path: Path, output_path: Path) -> Path:
    """Extract a frame (0.5 s in, or the first frame for very short clips) as JPEG."""
    video_path, output_path = Path(video_path), Path(output_path)
    if not video_path.is_file():
        raise ThumbnailError(f"Video file not found: {video_path.name}")
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ThumbnailError("FFmpeg is not available")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_name(output_path.stem + ".tmp.jpg")
    try:
        if _run_ffmpeg(ffmpeg, video_path, tmp, 0.5) or _run_ffmpeg(ffmpeg, video_path, tmp, 0):
            tmp.replace(output_path)
            return output_path
    finally:
        tmp.unlink(missing_ok=True)
    raise ThumbnailError(f"FFmpeg could not read a frame from {video_path.name}")


def save_cover_image(data: bytes, output_path: Path) -> Path:
    """Validate downloaded image bytes and save them as a JPEG."""
    from PIL import Image

    output_path = Path(output_path)
    tmp = output_path.with_name(output_path.stem + ".tmp.jpg")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.convert("RGB").save(tmp, "JPEG", quality=90)
        tmp.replace(output_path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ThumbnailError(f"Cover image could not be read: {exc}") from None
    return output_path

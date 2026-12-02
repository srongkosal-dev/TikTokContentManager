"""Decode video frames with FFmpeg on a background thread for the in-app preview.

The UI never waits on this: it calls `latest()` on a timer and shows whatever
frame is due. Audio is not decoded (Tk has no audio output); the preview
window offers "Play with sound" in the system player for that.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path

from PIL import Image

from modules.thumbnail_generator import find_ffmpeg

log = logging.getLogger(__name__)
logging.getLogger("imageio_ffmpeg").setLevel(logging.ERROR)  # "frame size differs" notice is expected


class FrameReader:
    """Plays a video at its own frame rate into a small queue of PIL images."""

    def __init__(self, path: Path, size: tuple[int, int], loop: bool = True):
        self.path = Path(path)
        self.size = (size[0] - size[0] % 2, size[1] - size[1] % 2)  # yuv scalers like even sizes
        self.loop = loop
        self.fps = 30.0
        self.duration = 0.0
        self.position = 0.0          # seconds of the frame most recently produced
        self.error: str | None = None
        self.paused = False
        self._frames: queue.Queue = queue.Queue(maxsize=4)
        self._stop = threading.Event()
        self._seek_to: float | None = 0.0
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="preview-decoder", daemon=True)

    # ------------------------------------------------------------ control
    def start(self) -> "FrameReader":
        self._thread.start()
        return self

    def seek(self, seconds: float) -> None:
        with self._lock:
            self._seek_to = max(0.0, seconds)
        self._drain()

    def stop(self) -> None:
        self._stop.set()
        self._drain()

    def latest(self) -> tuple[Image.Image, float] | None:
        """Next decoded frame and its timestamp, or None if none is ready."""
        try:
            return self._frames.get_nowait()
        except queue.Empty:
            return None

    def _drain(self) -> None:
        try:
            while True:
                self._frames.get_nowait()
        except queue.Empty:
            pass

    # ------------------------------------------------------------- worker
    def _run(self) -> None:
        try:
            import imageio_ffmpeg
        except ImportError:
            self.error = "FFmpeg is not available"
            return
        if not find_ffmpeg():
            self.error = "FFmpeg is not available"
            return
        w, h = self.size
        while not self._stop.is_set():
            with self._lock:
                start, self._seek_to = self._seek_to, None
            if start is None:
                start = 0.0
            gen = None
            try:
                gen = imageio_ffmpeg.read_frames(
                    str(self.path), input_params=["-ss", f"{start:.3f}"],
                    output_params=["-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                                          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"])
                meta = next(gen)
                self.fps = float(meta.get("fps") or 30.0) or 30.0
                self.duration = float(meta.get("duration") or 0.0)
                index = 0
                for raw in gen:
                    if self._stop.is_set() or self._seek_to is not None:
                        break
                    ts = start + index / self.fps
                    index += 1
                    img = Image.frombytes("RGB", (w, h), raw)
                    while not self._stop.is_set() and self._seek_to is None:
                        try:
                            self._frames.put((img, ts), timeout=0.1)
                            self.position = ts
                            break
                        except queue.Full:
                            continue
                else:
                    if not self.loop:
                        return
                    if index == 0:  # nothing decodable from `start`
                        if start == 0:
                            self.error = "This video could not be decoded."
                            return
                    with self._lock:
                        if self._seek_to is None:
                            self._seek_to = 0.0
                    time.sleep(0.05)
            except Exception as exc:  # noqa: BLE001 - shown in the preview instead of crashing
                log.warning("Preview failed for %s: %s", self.path, exc)
                self.error = "This video could not be played in the preview."
                return
            finally:
                if gen is not None:
                    try:
                        gen.close()
                    except Exception:  # noqa: BLE001
                        pass

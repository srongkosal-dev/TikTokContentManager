"""Loads remote thumbnails (profile discovery results) off the UI thread."""
from __future__ import annotations

import io
import logging
import queue
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import customtkinter as ctk
import requests
from PIL import Image

from ui.components.video_card import cover_crop

log = logging.getLogger(__name__)


class RemoteThumbnails:
    MAX_CACHE = 400

    def __init__(self, widget, size: tuple[int, int]):
        self.widget = widget
        self.size = size
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="thumb")
        self._cache: dict[str, Image.Image | None] = {}
        self._waiting: dict[str, list[Callable[[ctk.CTkImage], None]]] = {}
        self._done: queue.Queue = queue.Queue()
        self._session = requests.Session()
        self.widget.after(120, self._poll)

    def request(self, url: str | None, callback: Callable[[ctk.CTkImage], None]) -> None:
        if not url:
            return
        if url in self._cache:
            if (img := self._cache[url]) is not None:
                callback(self._to_ctk(img))
            return
        if url in self._waiting:
            self._waiting[url].append(callback)
            return
        self._waiting[url] = [callback]
        self._pool.submit(self._fetch, url)

    def _fetch(self, url: str) -> None:
        try:
            r = self._session.get(url, timeout=10)
            r.raise_for_status()
            with Image.open(io.BytesIO(r.content)) as src:
                img = cover_crop(src, self.size)
        except Exception as exc:  # noqa: BLE001 - a missing thumbnail is not an error for the user
            log.debug("Thumbnail failed %s: %s", url, exc)
            img = None
        self._done.put((url, img))

    def _to_ctk(self, img: Image.Image) -> ctk.CTkImage:
        return ctk.CTkImage(light_image=img, dark_image=img, size=self.size)

    def _poll(self) -> None:
        if not self.widget.winfo_exists():
            return
        try:
            while True:
                url, img = self._done.get_nowait()
                if len(self._cache) > self.MAX_CACHE:
                    self._cache.clear()
                self._cache[url] = img
                for cb in self._waiting.pop(url, []):
                    if img is not None:
                        try:
                            cb(self._to_ctk(img))
                        except Exception:  # noqa: BLE001 - target widget may be gone
                            pass
        except queue.Empty:
            pass
        self.widget.after(120, self._poll)

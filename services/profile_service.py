"""Profile browsing state: discovered videos, view pages and the user's selection.

Kept free of UI code so it can be tested directly. Network calls
(`load_more`, `ensure_loaded`) are blocking and run on a background thread.
"""
from __future__ import annotations

import threading

from services.providers.base_provider import ProfileSession, VideoInfo

FETCH_PAGE = 30   # videos requested from the source per call
VIEW_PAGE = 30    # videos shown per page in the UI


class ProfileBrowser:
    def __init__(self, session: ProfileSession):
        self.session = session
        self.videos: list[VideoInfo] = []          # newest first, as discovered
        self.selected: set[str] = set()            # video IDs
        self.view_page = 0
        self._ids: set[str] = set()
        self._lock = threading.Lock()
        self.cancel_requested = False

    # ------------------------------------------------------------ discovery
    @property
    def exhausted(self) -> bool:
        return self.session.exhausted

    def load_more(self, size: int = FETCH_PAGE) -> int:
        """Fetch the next batch from the source. Returns how many new videos arrived."""
        page = self.session.next_page(size)
        with self._lock:
            new = [v for v in page if v.video_id not in self._ids]
            self.videos.extend(new)
            self._ids.update(v.video_id for v in new)
        return len(new)

    def ensure_loaded(self, count: int | None, on_progress=lambda n: None) -> None:
        """Load until `count` videos are known (None = everything) or the profile ends."""
        self.cancel_requested = False
        while not self.exhausted and not self.cancel_requested and (count is None or len(self.videos) < count):
            before = len(self.videos)
            self.load_more(FETCH_PAGE)
            on_progress(len(self.videos))
            if len(self.videos) == before and not self.exhausted:
                break  # source returned nothing new; avoid looping forever

    # ------------------------------------------------------------ selection
    def select_latest(self, count: int | None) -> int:
        """Select the newest `count` videos (None = all loaded). Returns how many are selected."""
        chosen = self.videos if count is None else self.videos[:count]
        self.selected = {v.video_id for v in chosen}
        return len(self.selected)

    def toggle(self, video_id: str, on: bool) -> None:
        (self.selected.add if on else self.selected.discard)(video_id)

    def select_page(self, on: bool) -> None:
        for v in self.page_items():
            self.toggle(v.video_id, on)

    def clear_selection(self) -> None:
        self.selected.clear()

    def selected_videos(self) -> list[VideoInfo]:
        """Selected videos in profile order (newest first)."""
        return [v for v in self.videos if v.video_id in self.selected]

    # ---------------------------------------------------------------- paging
    @property
    def page_count(self) -> int:
        return max(1, -(-len(self.videos) // VIEW_PAGE))

    def page_items(self) -> list[VideoInfo]:
        start = self.view_page * VIEW_PAGE
        return self.videos[start:start + VIEW_PAGE]

    def go_to_page(self, index: int) -> None:
        self.view_page = max(0, min(index, self.page_count - 1))

    def close(self) -> None:
        self.session.close()

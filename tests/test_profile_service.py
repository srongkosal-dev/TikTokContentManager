import pytest

from services.profile_service import VIEW_PAGE, ProfileBrowser
from services.providers.base_provider import ProfileSession, VideoInfo
from services.providers.ytdlp_provider import _entry_to_video


class FakeSession(ProfileSession):
    """Serves `n` videos, newest first, in pages."""

    def __init__(self, n: int):
        super().__init__("https://www.tiktok.com/@demo")
        self.remaining = [VideoInfo(str(1000 + i), f"https://www.tiktok.com/@demo/video/{1000 + i}")
                          for i in range(n, 0, -1)]
        self.calls = 0

    def next_page(self, size):
        self.calls += 1
        page, self.remaining = self.remaining[:size], self.remaining[size:]
        self.exhausted = not self.remaining
        return page


def test_load_more_pages_and_dedupes():
    b = ProfileBrowser(FakeSession(70))
    assert b.load_more(30) == 30
    assert b.load_more(30) == 30
    assert b.load_more(30) == 10 and b.exhausted
    assert len(b.videos) == 70 and len({v.video_id for v in b.videos}) == 70


def test_ensure_loaded_stops_at_requested_count():
    s = FakeSession(1000)
    b = ProfileBrowser(s)
    seen = []
    b.ensure_loaded(500, seen.append)
    assert len(b.videos) == 510  # whole pages of 30, never all 1,000
    assert not b.exhausted and s.calls == 17
    assert seen[-1] == 510


def test_select_latest_exact_count():
    b = ProfileBrowser(FakeSession(1000))
    b.ensure_loaded(500)
    assert b.select_latest(500) == 500
    chosen = b.selected_videos()
    assert len(chosen) == 500
    assert chosen[0].video_id == "2000"  # newest first
    assert chosen[-1].video_id == str(2000 - 499)


def test_select_all_loads_everything():
    b = ProfileBrowser(FakeSession(95))
    b.ensure_loaded(None)
    assert b.exhausted and b.select_latest(None) == 95


def test_manual_selection_and_paging():
    b = ProfileBrowser(FakeSession(65))
    b.ensure_loaded(None)
    assert b.page_count == 3
    b.go_to_page(2)
    assert len(b.page_items()) == 65 - 2 * VIEW_PAGE
    b.select_page(True)
    first = b.videos[0].video_id
    b.toggle(first, True)
    assert len(b.selected) == 6
    b.toggle(first, False)
    assert len(b.selected) == 5
    b.go_to_page(99)
    assert b.view_page == 2


def test_cancel_stops_loading():
    b = ProfileBrowser(FakeSession(1000))
    b.ensure_loaded(None, lambda n: setattr(b, "cancel_requested", n >= 90))
    assert len(b.videos) == 90


@pytest.mark.parametrize("entry,expected_url", [
    ({"id": "7312", "url": "https://www.tiktok.com/@anna/video/7312", "uploader": "anna",
      "description": "hi #x", "timestamp": 1764288000, "view_count": 5},
     "https://www.tiktok.com/@anna/video/7312"),
    ({"id": "7313", "url": "https://www.tiktok.com/@anna", "title": "t"},
     "https://www.tiktok.com/@anna/video/7313"),
])
def test_entry_conversion(entry, expected_url):
    v = _entry_to_video(entry, "anna")
    assert v.url == expected_url and v.author == "anna"
    if "timestamp" in entry:
        assert v.upload_date == "20251128" and v.extra["view_count"] == 5 and v.caption == "hi #x"


def test_entry_without_numeric_id_is_ignored():
    assert _entry_to_video({"id": "abc"}, None) is None

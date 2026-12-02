from services.providers.manual_url_provider import (normalize_profile_url, normalize_video_url,
                                                    parse_url_list)


def test_normalizes_full_video_url():
    url = "https://www.tiktok.com/@some.user/video/7312345678901234567?is_from_webapp=1"
    assert normalize_video_url(url) == ("https://www.tiktok.com/@some.user/video/7312345678901234567",
                                        "7312345678901234567")


def test_accepts_mobile_and_short_links():
    assert normalize_video_url("https://m.tiktok.com/@a_b/video/7312345678901234567")[1] == "7312345678901234567"
    assert normalize_video_url("https://vm.tiktok.com/ZMabc123/") == ("https://vm.tiktok.com/ZMabc123/", None)


def test_rejects_non_tiktok_and_profile_links():
    assert normalize_video_url("https://youtube.com/watch?v=x") is None
    assert normalize_video_url("https://www.tiktok.com/@user") is None
    assert normalize_video_url("not a url") is None


def test_profile_url():
    assert normalize_profile_url("https://www.tiktok.com/@user.name/") == "https://www.tiktok.com/@user.name"
    assert normalize_profile_url("https://www.tiktok.com/@user/video/7312345678901234567") is None


def test_parse_list_dedupes_and_counts():
    text = """
    https://www.tiktok.com/@a/video/7312345678901234567
    https://www.tiktok.com/@a/video/7312345678901234567?lang=en
    https://example.com/nope

    https://www.tiktok.com/@b/video/7312345678901234999
    """
    result = parse_url_list(text)
    assert len(result.valid) == 2
    assert len(result.duplicates) == 1
    assert result.invalid == ["https://example.com/nope"]
    assert result.submitted == 4

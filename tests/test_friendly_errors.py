from services.providers.ytdlp_provider import friendly_error


def test_rate_limit_message():
    raw = ("ERROR: [TikTok] 7714103616696667423: Unexpected response from webpage request; please report "
           "this issue on https://github.com/yt-dlp/yt-dlp/issues")
    msg = friendly_error(raw)
    assert "rate limiting" in msg and "github" not in msg


def test_known_errors():
    assert "private" in friendly_error("ERROR: This video is private")
    assert "not found" in friendly_error("HTTP Error 404: Not Found")
    assert "Network error" in friendly_error("Read timed out.")


def test_unknown_error_is_cleaned():
    assert friendly_error("ERROR: [TikTok] 123: Something odd; please report this issue on x") == "Something odd"

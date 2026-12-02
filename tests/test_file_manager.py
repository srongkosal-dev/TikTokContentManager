from modules.file_manager import (delete_folder, folder_stats, format_bytes, is_within, safe_name,
                                  unique_path, video_folder)


def test_safe_name():
    assert safe_name('a<b>:c"/d|e?*') == "a_b__c__d_e__"
    assert safe_name("CON") == "untitled"
    assert safe_name("   ") == "untitled"
    assert len(safe_name("x" * 200)) == 80


def test_unique_path(tmp_path):
    p = tmp_path / "video.mp4"
    assert unique_path(p) == p
    p.write_text("x")
    assert unique_path(p).name == "video (2).mp4"


def test_folder_stats_and_format(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f.bin").write_bytes(b"0" * 2048)
    assert folder_stats(tmp_path) == (2048, 1)
    assert format_bytes(2048) == "2.0 KB"
    assert format_bytes(10) == "10 B"


def test_video_folder_naming(tmp_path):
    assert video_folder(tmp_path, "chef.anna", "20261128", "7312") == tmp_path / "@chef.anna" / "2026-11-28_7312"
    assert video_folder(tmp_path, "@x", None, "1") == tmp_path / "@x" / "unknown-date_1"
    assert video_folder(tmp_path, None, "2026", "1") == tmp_path / "@unknown-creator" / "unknown-date_1"
    assert video_folder(tmp_path, 'bad:name?', "20260101", "2").parent.name == "@bad_name_"


def test_delete_folder_removes_empty_creator_folder(tmp_path):
    root = tmp_path / "downloads"
    a = root / "@c" / "2026-01-01_1"
    b = root / "@c" / "2026-01-02_2"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    assert delete_folder(a, root)
    assert (root / "@c").exists()  # still holds b
    assert delete_folder(b, root)
    assert not (root / "@c").exists() and root.exists()


def test_delete_folder_guard(tmp_path):
    root = tmp_path / "downloads"
    inside = root / "Video_001"
    inside.mkdir(parents=True)
    outside = tmp_path / "other"
    outside.mkdir()
    assert is_within(inside, root)
    assert not delete_folder(outside, root)
    assert outside.exists()
    assert not delete_folder(root, root)  # never deletes the root itself
    assert delete_folder(inside, root)
    assert not inside.exists()

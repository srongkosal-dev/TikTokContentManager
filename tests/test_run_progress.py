"""Run progress (done / left / speed / time left) and clearing waiting items."""
from __future__ import annotations

from database.models import QueueStatus
from modules.run_stats import RunStats, format_duration
from tests.test_queue_manager import env, statuses, wait_for  # noqa: F401 - pytest fixture
from ui.components.progress_card import remaining_count, run_details, run_headline


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_speed_and_estimate_ignore_paused_time():
    clock = FakeClock()
    run = RunStats(clock=clock)
    run.resume()
    for _ in range(2):
        clock.now += 30
        run.record("saved", 1000)
    assert run.seconds_per_item() is None                  # too early to estimate
    clock.now += 30
    run.record("skipped")
    assert run.seconds_per_item() == 30
    run.pause()
    clock.now += 3600                                      # an hour paused...
    run.resume()
    clock.now += 30
    run.record("failed")
    snap = run.snapshot()
    assert snap.active_seconds == 120                      # ...does not count
    assert snap.seconds_per_item == 30
    assert snap.eta_seconds(10) == 300
    assert (snap.saved, snap.skipped, snap.failed, snap.processed, snap.bytes) == (2, 1, 1, 4, 2000)


def test_speed_uses_recent_items_once_there_are_many():
    clock = FakeClock()
    run = RunStats(clock=clock)
    run.resume()
    for _ in range(30):                 # slow start: 60 s per video
        clock.now += 60
        run.record("saved")
    for _ in range(25):                 # now 10 s per video
        clock.now += 10
        run.record("saved")
    assert run.seconds_per_item() == 10


def test_finish_freezes_the_run():
    clock = FakeClock()
    run = RunStats(clock=clock)
    run.resume()
    clock.now += 50
    run.record("saved")
    run.finish()
    clock.now += 500
    snap = run.snapshot()
    assert snap.finished and not snap.running and snap.active_seconds == 50
    run.resume()                         # a finished run cannot restart
    assert not run.snapshot().running


def test_text_for_the_progress_card():
    clock = FakeClock()
    run = RunStats(clock=clock)
    run.resume()
    for outcome in ("saved", "saved", "saved", "skipped", "failed"):
        clock.now += 12
        run.record(outcome, 2_000_000 if outcome == "saved" else 0)
    snap = run.snapshot()
    counts = {QueueStatus.PENDING: 9, QueueStatus.DOWNLOADING: 1, QueueStatus.PAUSED: 4}
    remaining = remaining_count(counts)
    assert remaining == 10                                   # paused items are not part of the run
    assert run_headline(snap, remaining) == "Downloading · 5 of 15 done"
    counts_text, timing = run_details(snap, remaining)
    assert "3 saved" in counts_text and "1 skipped" in counts_text and "1 failed" in counts_text
    assert "10 left" in counts_text
    assert "5.0 videos/min" in timing and "about 2m 00s left" in timing
    assert format_duration(3725) == "1h 02m"


def test_queue_manager_counts_a_whole_run(env):  # noqa: F811
    db, qm, _, _ = env
    db.add_to_queue([("https://t/@a/video/1", "1"), ("https://t/@a/video/fail2", "fail2"),
                     ("https://t/@a/video/3", "3")])
    assert qm.run_snapshot() is None
    qm.start()
    assert wait_for(lambda: (s := qm.run_snapshot()) is not None and s.finished)
    snap = qm.run_snapshot()
    assert (snap.saved, snap.failed, snap.processed) == (2, 1, 3)
    assert snap.bytes == 200

    # Same video again: skipped as already in the library; a new run starts.
    db.add_to_queue([("https://t/@a/video/1", "1")])
    qm.start()
    assert wait_for(lambda: qm.run_snapshot().finished and qm.run_snapshot().processed == 1)
    assert qm.run_snapshot().skipped == 1


def test_clear_waiting_removes_only_items_not_downloaded(env):  # noqa: F811
    db, qm, _, _ = env
    db.add_to_queue([("https://t/@a/video/1", "1")])
    qm.start()
    assert wait_for(lambda: statuses(db).get("https://t/@a/video/1") == "completed")
    qm.pause_all()
    db.add_to_queue([(f"https://t/@a/video/{i}", str(i)) for i in range(10, 410)])
    ids = [i.id for i in db.list_queue([QueueStatus.PENDING])]
    qm.pause(ids[0])

    removed = qm.clear_waiting()

    assert removed == 400                                   # 399 pending + 1 paused
    assert statuses(db) == {"https://t/@a/video/1": "completed"}
    assert db.count_videos() == 1

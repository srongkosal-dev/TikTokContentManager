"""Large download queues: paged queries and a Downloader page that stays fast."""
from __future__ import annotations

import time

import pytest

from database.database import Database
from database.models import QueueStatus

N = 120


def _fill(db: Database, n: int = N) -> list[int]:
    db.add_to_queue([(f"https://www.tiktok.com/@u/video/{7400000000000000000 + i}", str(7400000000000000000 + i))
                     for i in range(n)])
    ids = [i.id for i in db.list_queue()]
    for k, item_id in enumerate(ids):
        status = (QueueStatus.COMPLETED if k < n * 0.7 else QueueStatus.FAILED if k < n * 0.8
                  else QueueStatus.DOWNLOADING if k < n * 0.8 + 2 else QueueStatus.PENDING)
        db.update_queue_item(item_id, status=status)
    return ids


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "q.db")
    yield database
    database.close()


def test_queue_page_filters_and_pages(db):
    _fill(db)
    counts = db.queue_counts()
    active = (QueueStatus.DOWNLOADING, QueueStatus.PENDING, QueueStatus.PAUSED)
    page = db.queue_page(active, 30)
    assert len(page) == counts[QueueStatus.DOWNLOADING] + counts[QueueStatus.PENDING]
    # Downloading first, then pending in the order they were added.
    assert [i.status for i in page[:2]] == [QueueStatus.DOWNLOADING] * 2
    pending = [i.id for i in page if i.status == QueueStatus.PENDING]
    assert pending == sorted(pending)

    done = [i.id for off in range(0, 200, 30) for i in db.queue_page((QueueStatus.COMPLETED,), 30, off)]
    assert len(done) == len(set(done)) == counts[QueueStatus.COMPLETED]
    assert done == sorted(done, reverse=True)            # newest finished first

    everything = [i.id for off in range(0, 200, 30) for i in db.queue_page(None, 30, off)]
    assert sorted(everything) == sorted(i.id for i in db.list_queue())


@pytest.fixture
def window(tmp_path, monkeypatch):
    tk_env = pytest.importorskip("config.tk_env")
    tk_env.ensure_tcl_tk_paths()
    import services.app_context as ac
    monkeypatch.setattr(ac, "DB_PATH", tmp_path / "ui.db")
    ctx = ac.AppContext()
    ctx.db.set_settings({"output_dir": str(tmp_path / "out")})
    from ui.main_window import MainWindow
    try:
        app = MainWindow(ctx)
    except Exception as exc:  # no display available
        ctx.close()
        pytest.skip(f"Tk unavailable: {exc}")
    app.withdraw()
    yield app, ctx
    ctx.close()
    app.destroy()


def test_downloader_reuses_a_fixed_pool_of_rows(window):
    app, ctx = window
    _fill(ctx.db)
    app.show("downloader")
    page = app.pages["downloader"]
    app.update()

    page.filter.set("All")
    page._change_filter()
    app.update()
    pool = list(page._pool)
    assert len(pool) <= 30 and len(page.rows) == 30
    assert page.page_label.cget("text") == f"Page 1 / {-(-N // 30)}"

    start = time.perf_counter()
    for _ in range(10):
        page.refresh_queue()
        app.update()
    assert time.perf_counter() - start < 5          # was ~5 s per refresh at 150 items
    assert page._pool == pool                       # no new rows were created

    page._go(1)
    assert page.page == 1 and page._pool == pool
    first_on_page_2 = ctx.db.queue_page(None, 30, 30)[0]
    assert first_on_page_2.id in page.rows

    page.filter.set("Failed")
    page._change_filter()
    assert page.page == 0
    assert all(r.item.status == QueueStatus.FAILED for r in page.rows.values())
    assert sum(1 for r in page._pool if r.winfo_manager()) == len(page.rows)


def test_hidden_downloader_does_no_work(window):
    app, ctx = window
    _fill(ctx.db, 40)
    from modules.queue_manager import QueueEvent
    app.show("downloader")
    page = app.pages["downloader"]
    app.show("dashboard")
    app.update()
    calls = []
    page.refresh_queue = lambda: calls.append(1)
    for _ in range(20):
        page.handle_queue_event(QueueEvent("status", 1, "downloading"))
    app.update()
    assert calls == [] and page._dirty and page._refresh_job is None


def test_history_is_paged_and_built_in_slices(window):
    app, ctx = window
    for i in range(230):
        ctx.db.add_history(f"https://www.tiktok.com/@u/video/{i}", "failed" if i % 10 == 0 else "completed",
                           f"message {i}")
    assert ctx.db.count_history() == 230 and ctx.db.count_history("failed") == 23
    page_two = ctx.db.list_history(None, 50, 50)
    assert len(page_two) == 50 and not {e.id for e in page_two} & {e.id for e in ctx.db.list_history(None, 50, 0)}

    from ui.pages import history
    app.show("history")
    page = app.pages["history"]
    assert len(page._pool) == history.BUILD_SLICE          # first slice only: the window stays responsive
    deadline = time.time() + 10
    while len(page._pool) < history.PAGE_SIZE and time.time() < deadline:
        app.update()
    assert len(page._pool) == history.PAGE_SIZE           # the rest arrived in later slices
    assert page.page_label.cget("text") == "Page 1 / 5"

    page._go(4)
    assert sum(1 for r in page._pool if r.winfo_manager()) == 30   # last page: 230 - 4 * 50
    page.filter.set("Failed")
    page._change_filter()
    assert page.count_label.cget("text") == "23 records"

    from modules.queue_manager import QueueEvent
    app.show("dashboard")
    page.refresh = lambda: (_ for _ in ()).throw(AssertionError("hidden page must not redraw"))
    page.handle_queue_event(QueueEvent("status", 1, "completed"))
    app.update()
    assert page._dirty

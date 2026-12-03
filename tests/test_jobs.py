"""Spec 23/24/25: job persistence, lifecycle, pause/resume/cancel, checkpoint recovery.

Every test drives the synchronous seam run_job_once — no threads — so the whole
lifecycle is deterministic. Capture is injected, so nothing touches the network.
"""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from scrapex import db as dbmod
from scrapex.capture import CaptureResult
from scrapex.connectors.base import CrawlInterrupted
from scrapex.ingest import IngestResult
from scrapex.jobs import (
    JobRunner, append_log, create_job, get_job, job_logs, list_jobs, run_job_once, set_control,
)
from scrapex.vocab import JobControl, JobStatus, RunMode


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


class _FakeManifest:
    def __init__(self, keys, min_expected_rows=None, max_drop_pct=None):
        self._keys = list(keys)
        self._min, self._max_drop = min_expected_rows, max_drop_pct
    def get(self, key):
        if key not in self._keys:
            raise KeyError(f"unknown source_key {key!r}")
        return SimpleNamespace(source_key=key, min_expected_rows=self._min,
                               max_drop_pct=self._max_drop)


def _result(key, observations=3, products=2, requests=4, errors=(), rows=10) -> CaptureResult:
    ingest = IngestResult(source_key=key, run_id=1, observations=observations, products=products)
    ingest.errors = list(errors)
    return CaptureResult(ingest=ingest, requests_count=requests, tables=1, rows=rows)


def _capture_ok(calls: list):
    def capture(c, entry, job_id=None):
        calls.append(entry.source_key)
        return _result(entry.source_key)
    return capture


# ---- creation + persistence --------------------------------------------------

def test_create_job_is_queued_and_persisted(conn):
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)
    job = get_job(conn, ref)
    assert job["status"] == JobStatus.QUEUED.value and job["run_mode"] == "update"
    assert job["source_keys"] == ["A", "B"] and job["progress_total"] == 2
    assert job["progress_done"] == 0 and job["finished_at"] is None


def test_create_job_rejects_empty_source_list(conn):
    with pytest.raises(ValueError, match="at least one source_key"):
        create_job(conn, [])


def test_unknown_job_ref_raises(conn):
    with pytest.raises(KeyError):
        run_job_once(conn, "job_missing", _FakeManifest([]))


# ---- happy path --------------------------------------------------------------

def test_job_completes_and_aggregates_counters(conn):
    calls: list[str] = []
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)
    job = run_job_once(conn, ref, _FakeManifest(["A", "B"]), capture=_capture_ok(calls))
    assert calls == ["A", "B"]
    assert job["status"] == JobStatus.COMPLETED.value
    assert job["progress_done"] == 2 and job["finished_at"] is not None
    assert job["counters"]["observations"] == 6      # 3 per source, aggregated
    assert job["counters"]["requests"] == 8
    assert job["stage"] is None and job["current_source_key"] is None


# ---- per-source failure isolation (Q3) ---------------------------------------

def test_one_failing_source_downgrades_to_partially_completed(conn):
    calls: list[str] = []

    def capture(c, entry, job_id=None):
        calls.append(entry.source_key)
        if entry.source_key == "A":
            raise RuntimeError("site down")
        return _result(entry.source_key)

    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)
    job = run_job_once(conn, ref, _FakeManifest(["A", "B"]), capture=capture)
    assert calls == ["A", "B"]                        # B still ran
    assert job["status"] == JobStatus.PARTIALLY_COMPLETED.value
    assert "site down" in job["error_summary"]
    assert job["counters"]["observations"] == 3       # only B's


def test_all_sources_failing_is_failed(conn):
    def capture(c, entry, job_id=None):
        raise RuntimeError("boom")

    ref = create_job(conn, ["A"], RunMode.UPDATE)
    job = run_job_once(conn, ref, _FakeManifest(["A"]), capture=capture)
    assert job["status"] == JobStatus.FAILED.value and "boom" in job["error_summary"]


# ---- ingest errors surface at job level (the stranded-run incident) ----------

def test_ingest_errors_finish_the_job_completed_with_errors(conn):
    """Regression: the worker folded result.ingest.errors into a bare integer,
    so a job whose only run degraded to PARTIAL finished 'completed' with
    error_summary NULL and checkpoint errors [] — the message that explained a
    live data loss was unrecoverable from anywhere."""
    ref = create_job(conn, ["A"], RunMode.UPDATE)

    def capture(c, entry, job_id=None):
        return _result(entry.source_key, errors=("row 3: price is empty",))

    job = run_job_once(conn, ref, _FakeManifest(["A"]), capture=capture)
    assert job["status"] == JobStatus.COMPLETED_WITH_ERRORS.value
    assert "A: row 3: price is empty" in job["error_summary"]
    assert job["checkpoint"]["errors"] == ["A: row 3: price is empty"]
    warned = [e for e in job_logs(conn, ref) if e["level"] == "warning"]
    assert any("row 3" in e["message"] and e["source_key"] == "A" for e in warned)


def test_a_dead_source_still_outranks_completed_with_errors(conn):
    """One source dies, the other merely degrades: the job is partially
    completed — a whole source missing is the stronger statement."""
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)

    def capture(c, entry, job_id=None):
        if entry.source_key == "A":
            raise RuntimeError("site down")
        return _result(entry.source_key, errors=("row 1: bad money",))

    job = run_job_once(conn, ref, _FakeManifest(["A", "B"]), capture=capture)
    assert job["status"] == JobStatus.PARTIALLY_COMPLETED.value
    assert "A: site down" in job["error_summary"]
    assert "B: row 1: bad money" in job["error_summary"]


def test_contained_notes_warn_but_do_not_degrade_the_job(conn):
    """A contained side-effect failure (tax evidence) is logged for the owner
    and counted, but the run succeeded — so the job stays 'completed'."""
    ref = create_job(conn, ["A"], RunMode.UPDATE)

    def capture(c, entry, job_id=None):
        result = _result(entry.source_key)
        result.ingest.contained = ["tax evidence not recorded: disk I/O error"]
        return result

    job = run_job_once(conn, ref, _FakeManifest(["A"]), capture=capture)
    assert job["status"] == JobStatus.COMPLETED.value
    assert job["error_summary"] is None
    assert job["counters"]["errors"] == 1             # visible, not fatal
    warned = [e for e in job_logs(conn, ref) if e["level"] == "warning"]
    assert any("tax evidence" in e["message"] for e in warned)


# ---- pause / resume / cancel at safe boundaries ------------------------------

def test_pause_stops_at_boundary_and_resume_skips_completed(conn):
    calls: list[str] = []
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)

    def capture(c, entry, job_id=None):
        calls.append(entry.source_key)
        if entry.source_key == "A":
            set_control(c, ref, JobControl.PAUSE)     # requested mid-run
        return _result(entry.source_key)

    job = run_job_once(conn, ref, _FakeManifest(["A", "B"]), capture=capture)
    assert job["status"] == JobStatus.PAUSED.value
    assert calls == ["A"]                              # B not started
    assert job["checkpoint"]["completed_source_keys"] == ["A"]

    assert set_control(conn, ref, JobControl.RESUME) is True
    assert get_job(conn, ref)["status"] == JobStatus.QUEUED.value
    resumed = run_job_once(conn, ref, _FakeManifest(["A", "B"]), capture=capture)
    assert resumed["status"] == JobStatus.COMPLETED.value
    assert calls == ["A", "B"]                         # A was NOT re-crawled
    assert resumed["counters"]["observations"] == 6    # counters carried across the pause


def test_cancelling_a_queued_job_settles_it_immediately(conn):
    """Regression (CRITICAL): a queued job parked in 'cancelling' was stranded
    forever — the worker only ever picks up 'queued', so nothing could settle it,
    and _source_is_busy then blocked that source's schedules for good."""
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)
    assert set_control(conn, ref, JobControl.CANCEL) is True

    job = get_job(conn, ref)
    assert job["status"] == JobStatus.CANCELLED.value      # terminal at once
    assert job["finished_at"] is not None
    # ...and it must NOT be selectable by the worker, nor look active any more.
    assert JobRunner._next_queued(conn) is None
    assert list_jobs(conn, active_only=True) == []


def test_pausing_a_queued_job_settles_it_immediately(conn):
    ref = create_job(conn, ["A"], RunMode.UPDATE)
    assert set_control(conn, ref, JobControl.PAUSE) is True
    assert get_job(conn, ref)["status"] == JobStatus.PAUSED.value
    assert JobRunner._next_queued(conn) is None      # paused waits on the owner


def test_cancel_through_the_real_dispatch_path_runs_nothing(conn):
    """Drives _next_queued -> run_job_once, the way the worker actually does."""
    calls: list[str] = []
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)
    set_control(conn, ref, JobControl.CANCEL)

    picked = JobRunner._next_queued(conn)
    if picked is not None:                      # must not be picked up at all
        run_job_once(conn, picked, _FakeManifest(["A", "B"]), capture=_capture_ok(calls))
    assert calls == []
    assert get_job(conn, ref)["status"] == JobStatus.CANCELLED.value


def test_cancel_mid_run_uses_the_transitional_status(conn):
    """A job the worker IS holding still settles at its next safe boundary."""
    calls: list[str] = []
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)
    seen: list[str] = []

    def capture(c, entry, job_id=None):
        calls.append(entry.source_key)
        if entry.source_key == "A":
            set_control(c, ref, JobControl.CANCEL)          # while RUNNING
            seen.append(get_job(c, ref)["status"])
        return _result(entry.source_key)

    job = run_job_once(conn, ref, _FakeManifest(["A", "B"]), capture=capture)
    assert seen == [JobStatus.CANCELLING.value]     # transitional while held
    assert calls == ["A"] and job["status"] == JobStatus.CANCELLED.value


def test_control_on_a_finished_job_is_refused(conn):
    ref = create_job(conn, ["A"], RunMode.UPDATE)
    run_job_once(conn, ref, _FakeManifest(["A"]), capture=_capture_ok([]))
    assert set_control(conn, ref, JobControl.CANCEL) is False   # already completed


def test_a_control_that_loses_the_compare_and_swap_reports_that_it_did_not_apply(conn):
    """The worker settles the job in the gap between set_control's status read and
    its compare-and-swap, so the UPDATE matches no row and NOTHING was written.

    Saying True there is the silent failure: `applied` is the only thing the
    /control route has to raise its 409 with, so a cancel click that never landed
    comes back as a success, and he stops watching a job that is still holding the
    write lock. Every other path through this function writes a row, so only the
    lost race distinguishes the real answer from a hardcoded one.
    """
    ref = create_job(conn, ["A"], RunMode.UPDATE, status=JobStatus.RUNNING)

    class _WorkerFinishesFirst:
        """The real connection, with the worker's own commit landing in the gap."""
        def __init__(self, real):
            self.real, self.raced = real, False

        def execute(self, sql, params=()):
            # Match the statement's TARGET, not its column order: set_control issues
            # exactly one UPDATE against crawl_job, so this still lands in the gap
            # after the SET list is reordered or the assignments are rewritten.
            if sql.upper().lstrip().startswith("UPDATE CRAWL_JOB") and not self.raced:
                self.raced = True
                self.real.execute(
                    "UPDATE crawl_job SET status = ?, finished_at = ? WHERE job_ref = ?",
                    (JobStatus.COMPLETED.value, "2026-01-01T00:00:00Z", ref))
                self.real.commit()
            return self.real.execute(sql, params)

        def __getattr__(self, name):
            return getattr(self.real, name)

    racing = _WorkerFinishesFirst(conn)
    applied = set_control(racing, ref, JobControl.CANCEL)

    assert racing.raced, "the swap never ran, so this test proved nothing"
    assert applied is False, (
        "set_control reported a cancel it did not write: the compare-and-swap "
        "matched no row, and the panel was told the click had landed")
    assert get_job(conn, ref)["status"] == JobStatus.COMPLETED.value


def test_rerunning_a_terminal_job_is_a_no_op(conn):
    calls: list[str] = []
    ref = create_job(conn, ["A"], RunMode.UPDATE)
    run_job_once(conn, ref, _FakeManifest(["A"]), capture=_capture_ok(calls))
    run_job_once(conn, ref, _FakeManifest(["A"]), capture=_capture_ok(calls))
    assert calls == ["A"]


# ---- full_rebuild archives before crawling, never deletes (spec 13) ---------

def test_full_rebuild_backs_up_and_archives_before_crawling(conn):
    order: list[str] = []
    asked: list[bool] = []
    ref = create_job(conn, ["A"], RunMode.FULL_REBUILD)

    def capture(c, entry, job_id=None, **kw):
        order.append("crawl")
        asked.append(kw.get("archive_first", False))
        return _result(entry.source_key)

    job = run_job_once(conn, ref, _FakeManifest(["A"]), capture=capture,
                       backup=lambda: (order.append("backup"), "/tmp/h.backup.db")[1])
    assert job["status"] == JobStatus.COMPLETED.value
    assert order == ["backup", "crawl"]          # backup happens FIRST
    assert any("backup created" in e["message"] for e in job_logs(conn, ref))
    # The archive itself travels INTO the capture, to run inside the same
    # write lock as the ingest: doing it here left the catalogue archived and
    # nothing re-crawled when the lock was held (the owner's sika run).
    assert asked == [True]


def test_only_a_rebuild_asks_capture_to_archive(conn):
    asked: list[dict] = []
    ref = create_job(conn, ["A"], RunMode.UPDATE)

    def capture(c, entry, job_id=None, **kw):
        asked.append(kw)
        return _result(entry.source_key)

    run_job_once(conn, ref, _FakeManifest(["A"]), capture=capture)
    assert asked == [{}], "an ordinary update must never archive"


# ---- unknown source is isolated, not fatal ----------------------------------

def test_unknown_source_key_is_recorded_not_fatal(conn):
    calls: list[str] = []
    ref = create_job(conn, ["GHOST", "A"], RunMode.UPDATE)
    job = run_job_once(conn, ref, _FakeManifest(["A"]), capture=_capture_ok(calls))
    assert calls == ["A"]
    assert job["status"] == JobStatus.PARTIALLY_COMPLETED.value
    assert "GHOST" in job["error_summary"]


# ---- logs + listing ----------------------------------------------------------

def test_job_logs_tail_is_oldest_last_and_bounded(conn):
    ref = create_job(conn, ["A"], RunMode.UPDATE)
    job = get_job(conn, ref)
    for i in range(10):
        append_log(conn, job["job_id"], f"entry {i}")
    conn.commit()
    tail = job_logs(conn, ref, limit=3)
    assert [e["message"] for e in tail] == ["entry 7", "entry 8", "entry 9"]


def test_run_writes_aggregated_log_entries_not_one_per_record(conn):
    ref = create_job(conn, ["A"], RunMode.UPDATE)
    run_job_once(conn, ref, _FakeManifest(["A"]), capture=_capture_ok([]))
    messages = [e["message"] for e in job_logs(conn, ref)]
    assert any("job started" in m for m in messages)
    assert any("observations" in m for m in messages)
    assert len(messages) <= 5      # aggregated: a handful, never per-record


# ---- F6 volume canary (a rotted connector fails QUIETLY) --------------------

def test_zero_rows_is_a_canary_breach_not_a_success(conn):
    """The bug this locks in: a connector returning nothing used to complete clean."""
    ref = create_job(conn, ["A"], RunMode.UPDATE)

    def capture(c, entry, job_id=None):
        return _result(entry.source_key, observations=0, rows=0)

    job = run_job_once(conn, ref, _FakeManifest(["A"]), capture=capture)
    assert job["status"] == JobStatus.FAILED.value
    assert "zero rows" in job["error_summary"]


def test_rows_below_declared_minimum_breaches(conn):
    ref = create_job(conn, ["A", "B"], RunMode.UPDATE)
    manifest = _FakeManifest(["A", "B"], min_expected_rows=50)

    def capture(c, entry, job_id=None):
        return _result(entry.source_key, rows=5 if entry.source_key == "A" else 500)

    job = run_job_once(conn, ref, manifest, capture=capture)
    assert job["status"] == JobStatus.PARTIALLY_COMPLETED.value   # B was healthy
    assert "below the declared minimum" in job["error_summary"]


def test_healthy_volume_passes_the_canary(conn):
    ref = create_job(conn, ["A"], RunMode.UPDATE)
    manifest = _FakeManifest(["A"], min_expected_rows=50)
    job = run_job_once(conn, ref, manifest,
                       capture=lambda c, e, j=None: _result(e.source_key, rows=500))
    assert job["status"] == JobStatus.COMPLETED.value


# ---- the worker thread (spec 4: the runtime executes, not the panel) --------

def test_runner_never_advertises_an_inert_early_wake_api(tmp_path):
    """If an early-wake API exists, it must actually bypass the poll delay.

    Deleting the API is also honest: the shipped interval is only 0.5 seconds
    and no enqueue path currently asks for an earlier wake. What must not exist
    is a public method whose docstring promises signalling while its body does
    nothing.
    """
    wake = getattr(JobRunner, "wake", None)
    if wake is None:
        return

    import threading

    db = tmp_path / "wake.db"
    setup = dbmod.connect(db)
    dbmod.migrate(setup)
    create_job(setup, ["A"], RunMode.UPDATE)
    setup.close()

    captured = threading.Event()

    def capture(_conn, entry, _job_id=None):
        captured.set()
        return _result(entry.source_key)

    runner = JobRunner(str(db), lambda: _FakeManifest(["A"]),
                       poll_interval_s=5.0, capture=capture)
    runner.start()
    try:
        wake(runner)
        assert captured.wait(0.25), (
            "JobRunner.wake() exists but did not bypass the five-second poll delay")
    finally:
        runner.stop()


def test_runner_thread_drains_the_queue(tmp_path):
    """The job outlives whoever queued it: nothing but the worker touches it."""
    import time

    db = tmp_path / "harvest.db"
    setup = dbmod.connect(db)
    dbmod.migrate(setup)
    ref = create_job(setup, ["A"], RunMode.UPDATE)
    setup.close()

    runner = JobRunner(str(db), lambda: _FakeManifest(["A"]), poll_interval_s=0.02,
                       capture=lambda c, e, j=None: _result(e.source_key))
    runner.start()
    try:
        deadline = time.monotonic() + 10
        status = None
        while time.monotonic() < deadline:
            check = dbmod.connect(db)
            try:
                status = get_job(check, ref)["status"]
            finally:
                check.close()
            if status == JobStatus.COMPLETED.value:
                break
            time.sleep(0.05)
    finally:
        runner.stop()
    assert status == JobStatus.COMPLETED.value


def test_the_worker_runs_two_queued_jobs_at_once_when_the_budget_allows(tmp_path):
    """The owner's real complaint: ten single-source schedules fire together and
    nine wait on one. With the budget raised, the WORKER — not just a lane inside
    one job — runs them side by side. Two jobs, distinct hosts, must be in flight
    together, which the barrier only lets happen if they truly are."""
    import threading
    import time

    from scrapex import settings

    db = tmp_path / "wave.db"
    setup = dbmod.connect(db)
    dbmod.migrate(setup)
    settings.save(setup, {"crawl_parallel_sources": "2"})
    ref_a = create_job(setup, ["AA"], RunMode.UPDATE)
    ref_b = create_job(setup, ["BB"], RunMode.UPDATE)
    setup.commit()
    setup.close()

    manifest = _HostedManifest({"AA": "https://a.example.com/",
                                "BB": "https://b.example.net/"})
    both_inside = threading.Barrier(2, timeout=10)

    def capture(_conn, entry, _job_id=None, **_kw):
        both_inside.wait()          # passes only if BOTH jobs are crawling at once
        return _result(entry.source_key)

    runner = JobRunner(str(db), lambda: manifest, poll_interval_s=0.02,
                       capture=capture)
    runner.start()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            check = dbmod.connect(db)
            try:
                done = {get_job(check, r)["status"] for r in (ref_a, ref_b)}
            finally:
                check.close()
            if done == {JobStatus.COMPLETED.value}:
                break
            time.sleep(0.05)
    finally:
        runner.stop()
    assert done == {JobStatus.COMPLETED.value}, (
        "two queued jobs did not both complete — the worker did not run them "
        "together")


def test_the_worker_holds_a_second_job_when_the_budget_is_one(tmp_path):
    """The shipped default is unchanged: budget 1 runs strictly one job at a
    time, and the second stays queued until the first is done."""
    import threading
    import time

    from scrapex import settings

    db = tmp_path / "one.db"
    setup = dbmod.connect(db)
    dbmod.migrate(setup)
    settings.save(setup, {"crawl_parallel_sources": "1"})
    ref_a = create_job(setup, ["AA"], RunMode.UPDATE)
    ref_b = create_job(setup, ["BB"], RunMode.UPDATE)
    setup.commit()
    setup.close()

    manifest = _HostedManifest({"AA": "https://a.example.com/",
                                "BB": "https://b.example.net/"})
    release_first = threading.Event()
    a_running = threading.Event()
    saw_b_queued_while_a_ran = threading.Event()

    def capture(_conn, entry, _job_id=None, **_kw):
        if entry.source_key == "AA":
            a_running.set()
            release_first.wait(10)
        return _result(entry.source_key)

    runner = JobRunner(str(db), lambda: manifest, poll_interval_s=0.02,
                       capture=capture)
    runner.start()
    try:
        assert a_running.wait(10), "the first job never started"
        # While AA is held mid-crawl, BB must still be queued — one at a time.
        check = dbmod.connect(db)
        try:
            if get_job(check, ref_b)["status"] == JobStatus.QUEUED.value:
                saw_b_queued_while_a_ran.set()
        finally:
            check.close()
        release_first.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            check = dbmod.connect(db)
            try:
                done = {get_job(check, r)["status"] for r in (ref_a, ref_b)}
            finally:
                check.close()
            if done == {JobStatus.COMPLETED.value}:
                break
            time.sleep(0.05)
    finally:
        release_first.set()
        runner.stop()
    assert saw_b_queued_while_a_ran.is_set(), (
        "budget 1 let a second job start alongside the first")
    assert done == {JobStatus.COMPLETED.value}


def test_list_jobs_active_only_excludes_finished(conn):
    done_ref = create_job(conn, ["A"], RunMode.UPDATE)
    run_job_once(conn, done_ref, _FakeManifest(["A"]), capture=_capture_ok([]))
    open_ref = create_job(conn, ["B"], RunMode.UPDATE)

    refs_all = {j["job_ref"] for j in list_jobs(conn)}
    refs_active = {j["job_ref"] for j in list_jobs(conn, active_only=True)}
    assert {done_ref, open_ref} <= refs_all
    assert refs_active == {open_ref}


def test_the_db_lock_wraps_only_the_ingest_not_the_network_fetch(tmp_path):
    """Regression: the lock used to span connector.fetch, so every unrelated UI
    write was refused for the whole (minutes-long) crawl. It must be held only
    while the ingest writes."""
    from scrapex import db as dbmod
    from scrapex.capture import capture_source
    from scrapex.config import ExtractSpec, SourceEntry
    from scrapex.connectors.base import ScrapedTable
    from scrapex.rowspec import PRODUCT_PRICES
    from scrapex.vocab import ExtractKind, ExtractScope

    db = tmp_path / "h.db"
    conn = dbmod.connect(db)
    dbmod.migrate(conn)
    entry = SourceEntry.model_validate(dict(
        source_key="ELSEWEDYSHOP", source_name="Shop", base_url="https://x.co",
        family="shopify-json", currency="EGP", default_region="EG",
        extract=[ExtractSpec(kind=ExtractKind.PRODUCT_PRICES, scope=ExtractScope.CENSUS)]))

    held: list[bool] = []

    class _Connector:
        connector_id = "shopify-json"
        def fetch(self, source):
            # While fetching, the lock must be FREE — another writer can take it.
            try:
                with dbmod.write_lock(db, timeout_s=0.3):
                    held.append(False)          # free: acquired without contention
            except dbmod.DbLockedError:
                held.append(True)               # still held across the fetch (the bug)
            yield ScrapedTable("ELSEWEDYSHOP", PRODUCT_PRICES.kind, "u",
                               list(PRODUCT_PRICES.columns), [])

    class _Fetcher:
        requests_count = 0
        def close(self): pass

    import scrapex.capture as capmod
    original = capmod.build_connector
    # Two arguments now: the owner's crawl settings ride along with the entry.
    capmod.build_connector = lambda e, rules, crawl=None: (_Connector(), _Fetcher())
    try:
        capture_source(conn, entry, lock=lambda: dbmod.write_lock(db))
    finally:
        capmod.build_connector = original
        conn.close()
    assert held == [False], "the DB lock was held across the network fetch"


def test_capture_reports_a_fetcher_degradation_once(tmp_path):
    """A recovered request is still evidence about how the crawl succeeded.

    samehgabriel refuses ``per_page`` but accepts the same Store API request
    without it.  The adaptive fetcher keeps the crawl alive; capture must carry
    that fact to the caller instead of losing it between HTTP and the run log.
    """
    from scrapex.capture import capture_source
    from scrapex.config import ExtractSpec, SourceEntry
    from scrapex.connectors.base import ScrapedTable
    from scrapex.rowspec import PRODUCT_PRICES
    from scrapex.vocab import ExtractKind, ExtractScope

    conn = dbmod.connect(tmp_path / "degradation.db")
    dbmod.migrate(conn)
    entry = SourceEntry.model_validate(dict(
        source_key="SAMEHGABRIEL", source_name="Sameh Gabriel",
        base_url="https://samehgabriel.com", family="woocommerce-storeapi",
        currency="EGP", default_region="EG",
        extract=[ExtractSpec(kind=ExtractKind.PRODUCT_PRICES,
                             scope=ExtractScope.CENSUS)]))
    note = "samehgabriel.com refused optional query parameter per_page; retried without it"

    class _Connector:
        connector_id = "woocommerce-store-api"

        def fetch(self, source):
            yield ScrapedTable(source.source_key, PRODUCT_PRICES.kind, source.base_url,
                               list(PRODUCT_PRICES.columns), [], warnings=[note])

    class _Fetcher:
        requests_count = 2
        degradations = [note]
        robots_warnings = []

        def close(self):
            pass

    import scrapex.capture as capmod
    original = capmod.build_connector
    capmod.build_connector = lambda e, rules, crawl=None: (_Connector(), _Fetcher())
    try:
        result = capture_source(conn, entry)
    finally:
        capmod.build_connector = original
        conn.close()

    assert result.warnings == [note], "the degradation was lost or duplicated"


def test_locked_capture_forwards_every_capture_keyword(tmp_path):
    """Regression (owner-reported: every full_rebuild failed on an unexpected
    'archive_first'). run_job_once passes history/resume/archive_first through
    **extras; the _locked_capture seam only ADDS the write lock, so it must
    forward whatever it is handed instead of enumerating a keyword set that
    goes stale the moment capture_source grows one."""
    import inspect

    from scrapex.jobs import JobRunner

    seen: dict = {}

    def fake_capture(conn, entry, job_id=None, *, lock=None, **kw):
        seen.update(kw)
        return _result(entry.source_key)

    runner = JobRunner(str(tmp_path / "h.db"), lambda: _FakeManifest(["A"]))
    # Patch the module capture_source the seam calls, then drive the seam the
    # way run_job_once does — with the rebuild keyword.
    import scrapex.jobs as jobs_mod
    original = jobs_mod.capture_source
    jobs_mod.capture_source = fake_capture
    try:
        runner._locked_capture(None, SimpleNamespace(source_key="A"), 1,
                               history=True, resume=True, archive_first=True)
    finally:
        jobs_mod.capture_source = original

    assert seen == {"history": True, "resume": True, "archive_first": True}
    # And the seam must not hardcode a keyword list that can drift.
    params = inspect.signature(JobRunner._locked_capture).parameters
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()), \
        "the capture seam must forward **extras, not a fixed keyword set"


# ---- a fault that hides itself costs more than the fault ----------------------

def test_a_worker_failure_is_recorded_where_a_person_can_find_it(conn):
    """The owner watched pages answer on the port while no crawl could start,
    and waited. The worker HAD failed and HAD said so — to stderr, from a
    process launched with pythonw, which has no console and no redirect. The
    diagnosis was produced and discarded in the same breath.

    So a failure now lands in the warehouse, which is the one place both the
    engine and the interface can already reach.
    """
    from scrapex.jobs import WORKER_ERROR_KEY, record_worker_failure, worker_health

    record_worker_failure(conn, RuntimeError("the connector exploded"), fatal=False)

    stored = conn.execute("SELECT value FROM scrapex_meta WHERE key = ?",
                          (WORKER_ERROR_KEY,)).fetchone()
    assert stored, "the failure was not written anywhere a person can look"
    failure = json.loads(stored[0])
    assert failure["error"] == "RuntimeError: the connector exploded"
    assert "the connector exploded" in failure["traceback"]
    assert failure["fatal"] is False

    # And the health answer CARRIES the reason, instead of a bare "not running"
    # that leaves the owner to guess.
    health = worker_health(conn)
    assert health["alive"] is False
    assert "the connector exploded" in health["detail"]


def test_the_failure_record_does_not_carry_the_failed_pass_in_with_it(warehouse):
    """The one line that keeps a half-written crawl out of the warehouse.

    `_record_failure` is handed the LIVE WORKER CONNECTION (jobs.py:1638, and
    :1439, :1454, :1533) the moment a pass raises, and that connection is
    holding whatever the pass had written so far — `db.connect()` leaves
    sqlite3 in implicit-transaction mode, so the DML has an open transaction.
    `record_worker_failure` rolls that back BEFORE its own `conn.commit()`.

    Delete the rollback and the commit takes the partial pass with it: the
    failure record still lands, so nothing looks wrong, while half a shop's
    observations sit in the warehouse indistinguishable from a complete pass
    and flow out through publish. Mutation left all 4022 tests green (#971).

    Read back through a SECOND connection, because the writer's own would
    report its uncommitted rows either way.
    """
    from scrapex.jobs import WORKER_ERROR_KEY, record_worker_failure

    conn = dbmod.connect(warehouse)
    try:
        conn.execute("INSERT INTO scrapex_meta (key, value) VALUES (?, ?)",
                     ("half-written-pass", "rows the failed crawl had staged"))
        assert conn.in_transaction, (
            "nothing is pending, so the rollback below has nothing to undo and "
            "this test would pass against code that never rolls back")

        record_worker_failure(conn, RuntimeError("the connector exploded"), fatal=False)
    finally:
        conn.close()

    other = dbmod.connect(warehouse)
    try:
        landed = other.execute(
            "SELECT COUNT(*) FROM scrapex_meta WHERE key = ?",
            ("half-written-pass",)).fetchone()[0]
        recorded = other.execute(
            "SELECT COUNT(*) FROM scrapex_meta WHERE key = ?",
            (WORKER_ERROR_KEY,)).fetchone()[0]
    finally:
        other.close()

    assert landed == 0, (
        "the failed pass's uncommitted rows were committed by the failure "
        "recorder itself — a partial crawl is now in the warehouse and reads "
        "as a complete one")
    assert recorded == 1, (
        "the failure record did not land, so the rollback took the report away "
        "with what it was reporting")


def test_a_recovered_worker_stops_showing_the_fault_it_survived(conn):
    from scrapex.jobs import (WORKER_ERROR_KEY, clear_worker_failure,
                              record_worker_failure)

    record_worker_failure(conn, RuntimeError("transient"), fatal=False)
    clear_worker_failure(conn)
    conn.commit()

    assert conn.execute("SELECT COUNT(*) FROM scrapex_meta WHERE key = ?",
                        (WORKER_ERROR_KEY,)).fetchone()[0] == 0


def test_a_live_port_is_never_taken_as_proof_the_worker_runs(conn):
    """The distinction that cost an afternoon. The heartbeat is written by the
    LOOP, so it is the only signal that can prove a crawl could start — the port
    answering proves the web server and nothing else.
    """
    from scrapex.jobs import HEARTBEAT_MAX_AGE_S, touch_runtime_heartbeat, worker_health

    assert worker_health(conn)["alive"] is False, "never beaten = not running"
    assert "never reported" in worker_health(conn)["detail"]

    touch_runtime_heartbeat(conn)
    conn.commit()
    fresh = worker_health(conn)
    assert fresh["alive"] is True and fresh["age_s"] <= HEARTBEAT_MAX_AGE_S

    # A stale beat is NOT alive, and says so in the owner's terms.
    conn.execute("UPDATE scrapex_meta SET value = '2020-01-01T00:00:00Z' "
                 "WHERE key = 'runtime_heartbeat'")
    conn.commit()
    stale = worker_health(conn)
    assert stale["alive"] is False
    assert "Pages may still open" in stale["detail"]


def test_the_worker_can_still_report_when_stderr_is_gone(tmp_path, monkeypatch):
    """The root cause, pinned. Under pythonw sys.stderr IS None, and the worker
    reports with traceback.print_exc(file=sys.stderr) — writing to None raises
    inside the handler, so the act of reporting a fault killed the thread that
    hit it. The engine then served pages while nothing could crawl, and said
    nothing anywhere.

    Two things now stand between that and the owner: the engine binds its
    streams to ~/.scrapex/engine.log before it starts, and the failure is
    written to the warehouse regardless of whether any stream exists.
    """
    import sys as _sys

    from scrapex import cli
    from scrapex.cli import _bind_log_streams

    # Its own log file. Pointed at the real one, this test opened the
    # engine's live handle and failed whenever ScrapeX was RUNNING —
    # exactly the machine-state dependence that made the extension test
    # pass only where the app was not installed.
    monkeypatch.setattr(cli, "RUN_DUE_LOG", tmp_path / "engine.log")

    out, err = _sys.stdout, _sys.stderr
    try:
        _sys.stdout = None      # exactly what pythonw hands a process
        _sys.stderr = None
        _bind_log_streams()
        assert _sys.stdout is not None and _sys.stderr is not None, \
            "the engine would have no way to say anything at all"
        _sys.stderr.write("")   # must not raise
    finally:
        _sys.stdout, _sys.stderr = out, err


# ---- a reopen that fails must stay recoverable --------------------------------
# The worker released its only connection, could not get a new one, and kept the
# CLOSED object: every later pass took the same dead handle (the reopen guard
# matched again because the path had already been committed), the failure
# recorder's own rollback raised on it, and the loop spun at poll speed with no
# crawls, no scheduler, no heartbeat and nothing written anywhere. A transient
# fault — a move whose new file could not be opened yet — became permanent until
# the engine was restarted, and /api/health went on saying the worker was fine.
# (A restore no longer reopens through here: the worker stays away from the file
# while it is switched, `JobRunner.database_held`.)

@pytest.fixture()
def warehouse(tmp_path):
    """A real file — the reopen path renames and reopens one, which :memory: cannot."""
    path = tmp_path / "harvest.db"
    c = dbmod.connect(path)
    dbmod.migrate(c)
    c.commit()
    c.close()
    return path


def _runner(path) -> JobRunner:
    return JobRunner(str(path), lambda: {}, path_provider=lambda: str(path))


def test_a_failed_reopen_does_not_commit_the_new_path_and_the_next_pass_retries(
        warehouse, monkeypatch):
    runner = _runner(warehouse)
    runner._db_path = str(warehouse.parent / "old.db")   # a move is in progress
    conn = dbmod.connect(warehouse)

    monkeypatch.setattr(dbmod, "connect", _refuse)
    with pytest.raises(sqlite3.OperationalError):
        runner._follow_the_warehouse(conn)

    assert str(runner._db_path) != str(warehouse), \
        "the worker committed to a database it never managed to open, so the guard " \
        "will short-circuit every later pass and hand back the closed handle"
    # ...which is what makes the next pass try again rather than return the dead handle.
    with pytest.raises(sqlite3.OperationalError):
        runner._follow_the_warehouse(sqlite3.connect(warehouse))


def _refuse(_path):
    raise sqlite3.OperationalError("unable to open database file")


def test_a_reopen_that_succeeds_after_a_failure_recovers_fully(warehouse, monkeypatch):
    runner = _runner(warehouse)
    runner._db_path = str(warehouse.parent / "old.db")

    real = dbmod.connect
    monkeypatch.setattr(dbmod, "connect", _refuse)
    with pytest.raises(sqlite3.OperationalError):
        runner._follow_the_warehouse(real(warehouse))

    # The fault has passed (the drive is back). The next pass must go through.
    monkeypatch.setattr(dbmod, "connect", real)
    fresh = runner._follow_the_warehouse(real(warehouse))
    try:
        assert fresh.execute("SELECT 1").fetchone()[0] == 1
        assert str(runner._db_path) == str(warehouse)
    finally:
        fresh.close()


def test_the_failure_is_recorded_even_with_no_connection_left(warehouse):
    """The pass with no handle is the one whose reason the owner most needs, and
    it was the only pass that recorded nothing."""
    from scrapex.jobs import WORKER_ERROR_KEY

    _runner(warehouse)._record_failure(
        None, sqlite3.OperationalError("unable to open database file"))

    conn = dbmod.connect(warehouse)
    try:
        row = conn.execute("SELECT value FROM scrapex_meta WHERE key = ?",
                           (WORKER_ERROR_KEY,)).fetchone()
    finally:
        conn.close()
    assert row is not None, "a worker that lost its database left no trace of why"
    assert "unable to open database file" in json.loads(row[0])["error"]


# ---- the health signal was inverted: working harder looked like being dead ---

def _health_fixture(conn, *, runtime_beat: str | None, job=None):
    """A warehouse with a given runtime heartbeat and optionally a running job."""
    if runtime_beat:
        conn.execute("INSERT INTO scrapex_meta (key, value) VALUES ('runtime_heartbeat', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (runtime_beat,))
    if job:
        conn.execute(
            "INSERT INTO crawl_job (job_ref, run_mode, status, source_keys, "
            " current_source_key, stage, started_at, last_heartbeat_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("job_test", "initial_crawl", job["status"], '["ELBUROJ"]', "ELBUROJ",
             "fetching", "2026-07-28T07:00:00Z", job["beat"]))
    conn.commit()


def test_a_worker_busy_on_a_long_crawl_is_alive_not_dead(tmp_path):
    """The defect the owner hit on 2026-07-28, reproduced.

    Two heartbeats exist and only one was read. runtime_heartbeat is written at
    the top of each worker pass; the loop then hands the whole pass to
    run_job_once. So ANY crawl longer than 30s left the runtime stamp stale and
    health reported a dead worker — while job 40 was three hours into ELBUROJ,
    850 requests in, its own heartbeat 4 seconds old.

    The message was worse than the flag: "Pages may still open, that is the web
    server, not the worker" is an actively wrong explanation in this case.
    """
    from datetime import datetime, timedelta, timezone

    from scrapex import db as dbmod
    from scrapex.jobs import worker_health

    conn = dbmod.connect(tmp_path / "h.db")
    dbmod.migrate(conn)
    now = datetime.now(timezone.utc)
    stale = (now - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fresh = (now - timedelta(seconds=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _health_fixture(conn, runtime_beat=stale, job={"status": "running", "beat": fresh})

    health = worker_health(conn)
    assert health["alive"] is True
    assert health["busy"] and health["busy"]["source_key"] == "ELBUROJ"
    assert health["busy"]["stage"] == "fetching"
    assert "busy" in health["detail"]
    # and it must NOT go on blaming the web server
    assert "that is the web server" not in health["detail"]


def test_a_genuinely_dead_worker_is_still_reported_dead(tmp_path):
    """The fix must not become a blanket 'alive'. With no fresh heartbeat of
    either kind — and no job running — the answer is still dead, because that is
    the condition the whole signal exists to catch."""
    from datetime import datetime, timedelta, timezone

    from scrapex import db as dbmod
    from scrapex.jobs import worker_health

    conn = dbmod.connect(tmp_path / "d.db")
    dbmod.migrate(conn)
    stale = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _health_fixture(conn, runtime_beat=stale)

    health = worker_health(conn)
    assert health["alive"] is False and health["busy"] is None
    assert "no job is reporting either" in health["detail"]


def test_a_job_stuck_running_with_a_dead_heartbeat_does_not_fake_life(tmp_path):
    """A job row left at 'running' by a killed process is exactly the state
    reclaim_orphaned_jobs exists to clean. Treating its stale row as proof of
    life would hide the failure behind the very record of it."""
    from datetime import datetime, timedelta, timezone

    from scrapex import db as dbmod
    from scrapex.jobs import worker_health

    conn = dbmod.connect(tmp_path / "s.db")
    dbmod.migrate(conn)
    long_ago = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _health_fixture(conn, runtime_beat=long_ago,
                    job={"status": "running", "beat": long_ago})

    health = worker_health(conn)
    assert health["alive"] is False
    assert health["busy"] is None


# ---- crawling several sites at once, 2026-07-29 ---------------------------

def test_sources_on_different_sites_crawl_at_the_same_time(conn, tmp_path):
    """elburoj starved nine other sources for days: 3,874 products behind a
    10-second crawl delay, scheduled daily, listed first. Waiting on one site
    teaches us nothing about the others."""
    import threading
    from scrapex import db as dbmod, settings
    from scrapex.jobs import run_job_once

    db_path = tmp_path / "parallel.db"
    setup = dbmod.connect(db_path)
    dbmod.migrate(setup)
    settings.save(setup, {"crawl_parallel_sources": "3"})
    setup.commit()

    ref = create_job(setup, ["A", "B", "C"], RunMode.UPDATE)
    setup.commit()

    inside = threading.Barrier(3, timeout=10)
    seen: list[str] = []

    def capture(_conn, entry, _job_id=None, **_kw):
        inside.wait()          # only passes if all three are in flight at once
        seen.append(entry.source_key)
        return _result(entry.source_key)

    run_job_once(setup, ref, _FakeManifest(["A", "B", "C"]), capture=capture,
                 connect=lambda: dbmod.connect(db_path))

    assert sorted(seen) == ["A", "B", "C"]
    assert get_job(setup, ref)["status"] == JobStatus.COMPLETED.value
    setup.close()


def test_two_sources_on_one_site_never_run_together(conn, tmp_path):
    """The rule lives in the code, not in the fact that today's ten hosts are
    distinct. masdaronline already serves advancedcastle content."""
    from scrapex.jobs import _host_lanes

    class _OneHost:
        def get(self, key):
            class E:
                base_url = ("https://shop.example.com/a" if key != "OTHER"
                            else "https://other.example.net/")
                source_key = key
            return E()

    lanes = _host_lanes(_OneHost(), ["A", "B", "OTHER"])

    assert sorted(len(lane) for lane in lanes) == [1, 2]
    same = next(lane for lane in lanes if len(lane) == 2)
    assert same == ["A", "B"], "one site's sources must share a lane, in order"


def test_without_a_connection_factory_the_job_stays_sequential(conn, tmp_path):
    """Every existing caller, and every test holding an in-memory database a
    second thread could not reopen, must keep the behaviour it had."""
    from scrapex import settings
    from scrapex.jobs import _parallel_width

    settings.save(conn, {"crawl_parallel_sources": "8"})

    assert _parallel_width(conn, None, 5) == 1, "concurrency without a factory"
    assert _parallel_width(conn, lambda: conn, 1) == 1, "one lane is not a race"
    assert _parallel_width(conn, lambda: conn, 5) == 5


def test_pausing_a_parallel_crawl_does_not_kill_it(conn, tmp_path):
    """THE BUG, and it destroyed real work.

    The brake path wrote the job row through `run.conn` — the ORCHESTRATOR's
    connection — from inside a lane thread. sqlite3 refuses a connection across
    threads, so asking a running parallel crawl to pause killed the worker with
    "SQLite objects created in a thread can only be used in that same thread",
    and a crawl that had made 3,490 requests over ten sources ended `failed`
    instead of `paused`. The pause is the mechanism that protects a long crawl;
    it must not be the thing that ends it.
    """
    import threading
    from scrapex import db as dbmod, settings
    from scrapex.jobs import run_job_once

    db_path = tmp_path / "brakes.db"
    setup = dbmod.connect(db_path)
    dbmod.migrate(setup)
    settings.save(setup, {"crawl_parallel_sources": "3"})
    setup.commit()
    ref = create_job(setup, ["A", "B", "C"], RunMode.UPDATE)
    setup.commit()

    inside = threading.Barrier(3, timeout=10)
    asked = threading.Event()

    def capture(c, entry, _job_id=None, **_kw):
        inside.wait()                  # all three lanes are in flight
        if not asked.is_set():
            asked.set()
            # The owner presses pause while every lane is mid-fetch. Written
            # through the LANE's connection, which is the only legal one here.
            c.execute("UPDATE crawl_job SET control = 'pause' WHERE job_ref = ?",
                      (ref,))
            c.commit()
        raise CrawlInterrupted("pause")

    run_job_once(setup, ref, _FakeManifest(["A", "B", "C"]), capture=capture,
                 connect=lambda: dbmod.connect(db_path))

    job = get_job(setup, ref)
    assert job["status"] == JobStatus.PAUSED.value, (
        f"a pause ended the job as {job['status']}: {job.get('error_summary')}")
    assert not job.get("error_summary"), "a clean pause must record no error"
    setup.close()


def test_a_pause_seen_at_the_boundary_uses_the_lanes_connection(conn, tmp_path):
    """The OTHER brake path, and the one that actually broke in production.

    There are two: a pause noticed mid-fetch (CrawlInterrupted, above) and a
    pause noticed at the boundary BEFORE a lane starts its next source — which
    is what happens when the owner presses the button while several lanes are
    running. That second path wrote the job row through the orchestrator's
    connection from inside a lane thread, and sqlite3 killed the worker.

    The first version of the test above exercised only the mid-fetch path, so
    re-breaking the boundary path did not fail it. This one closes that hole.
    """
    from scrapex import db as dbmod, settings
    from scrapex.jobs import run_job_once

    db_path = tmp_path / "boundary.db"
    setup = dbmod.connect(db_path)
    dbmod.migrate(setup)
    settings.save(setup, {"crawl_parallel_sources": "3"})
    setup.commit()
    ref = create_job(setup, ["A", "B", "C"], RunMode.UPDATE)
    # Already asked to pause before a single lane opens a source, so every lane
    # takes the boundary branch rather than the mid-fetch one.
    setup.execute("UPDATE crawl_job SET control = 'pause' WHERE job_ref = ?", (ref,))
    setup.commit()

    reached: list[str] = []

    def capture(_c, entry, _job_id=None, **_kw):
        reached.append(entry.source_key)     # must never run
        return _result(entry.source_key)

    run_job_once(setup, ref, _FakeManifest(["A", "B", "C"]), capture=capture,
                 connect=lambda: dbmod.connect(db_path))

    job = get_job(setup, ref)
    assert job["status"] == JobStatus.PAUSED.value, (
        f"the boundary pause ended the job as {job['status']}: "
        f"{job.get('error_summary')}")
    assert not job.get("error_summary")
    assert not reached, "a job asked to pause fetched anyway"
    setup.close()

# ---- crawling several JOBS at once, 2026-07-30 ---------------------------

class _HostedManifest:
    """A manifest whose sources carry a real base_url, so the per-host rule has
    a host to reserve. `hosts` maps source_key -> base_url."""

    def __init__(self, hosts: dict[str, str]):
        self._hosts = hosts

    def get(self, key):
        if key not in self._hosts:
            raise KeyError(f"unknown source_key {key!r}")
        return SimpleNamespace(source_key=key, base_url=self._hosts[key],
                               min_expected_rows=None, max_drop_pct=None)


def _timed_capture(events, gate, hold_s):
    """A capture that records when it enters and leaves the crawl of a source,
    so a test can prove two crawls of one host never overlap.

    These intervals can be shorter than one Windows scheduler tick. The local
    monotonic clock is GetTickCount64 (15.625 ms resolution), which collapses
    genuinely ordered events to identical timestamps. perf_counter is also
    monotonic and uses the high-resolution performance counter, so strict
    interval comparisons retain their meaning on every supported platform.
    """
    import threading
    import time

    lock = threading.Lock()

    def capture(_conn, entry, _job_id=None, **_kw):
        with lock:
            events.append(("enter", entry.source_key, time.perf_counter()))
        gate.wait(hold_s)          # hold the "crawl" open long enough to overlap
        with lock:
            events.append(("exit", entry.source_key, time.perf_counter()))
        return _result(entry.source_key)

    return capture


def _run_two_jobs(db_path, refs, manifest, capture, admission):
    """Run two jobs concurrently, each on its own thread and connection, sharing
    one admission — exactly as the worker runs them."""
    import threading

    from scrapex import db as dbmod
    from scrapex.jobs import run_job_once

    def run(ref):
        c = dbmod.connect(db_path)
        try:
            run_job_once(c, ref, manifest, capture=capture,
                         connect=lambda: dbmod.connect(db_path), admission=admission)
        finally:
            c.close()

    threads = [threading.Thread(target=run, args=(ref,)) for ref in refs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def _intervals(events):
    """(source_key, enter_time, exit_time) pairs from a flat event log."""
    enters = {key: t for kind, key, t in events if kind == "enter"}
    return [(key, enters[key], t) for kind, key, t in events if kind == "exit"]


def test_two_jobs_never_crawl_one_host_at_the_same_time(tmp_path):
    """THE cross-job safety property. Two separate jobs, each a single source on
    the SAME site, with the budget wide enough that only the per-host rule can
    keep them apart. If the rule spans jobs, their crawls do not overlap."""
    import threading

    from scrapex import db as dbmod
    from scrapex.jobs import _CrawlAdmission

    db_path = str(tmp_path / "one_host.db")
    setup = dbmod.connect(db_path)
    dbmod.migrate(setup)
    ref_a = create_job(setup, ["AA"], RunMode.UPDATE)
    ref_b = create_job(setup, ["BB"], RunMode.UPDATE)
    setup.commit()
    setup.close()

    manifest = _HostedManifest({"AA": "https://one.example.com/a",
                                "BB": "https://one.example.com/b"})
    events: list = []
    # A gate that never releases early: each crawl holds for the full 0.4s, so if
    # the two COULD overlap they would. Budget 2 means the semaphore admits both
    # — only the host reservation can serialise them.
    gate = threading.Event()
    admission = _CrawlAdmission(2)
    _run_two_jobs(db_path, [ref_a, ref_b], manifest,
                  _timed_capture(events, gate, 0.4), admission)

    intervals = _intervals(events)
    assert len(intervals) == 2
    (_, a_in, a_out), (_, b_in, b_out) = sorted(intervals, key=lambda item: item[1])
    assert a_out <= b_in, (
        "two jobs crawled one host at the same time — the per-host rule did not "
        f"span jobs: {events}")


def test_two_jobs_on_different_hosts_do_crawl_at_the_same_time(tmp_path):
    """The other half: the per-host rule must not become a global lock. Two jobs
    on DIFFERENT sites, budget 2, must genuinely overlap — otherwise the safety
    test above would pass by making everything sequential."""
    import threading

    from scrapex import db as dbmod
    from scrapex.jobs import _CrawlAdmission

    db_path = str(tmp_path / "two_hosts.db")
    setup = dbmod.connect(db_path)
    dbmod.migrate(setup)
    ref_a = create_job(setup, ["AA"], RunMode.UPDATE)
    ref_b = create_job(setup, ["BB"], RunMode.UPDATE)
    setup.commit()
    setup.close()

    manifest = _HostedManifest({"AA": "https://a.example.com/",
                                "BB": "https://b.example.net/"})
    events: list = []
    # A barrier both crawls must reach together: it only releases once BOTH are
    # inside, so the test deadlocks (and fails on timeout) if they cannot overlap.
    both_inside = threading.Barrier(2, timeout=10)
    admission = _CrawlAdmission(2)
    _run_two_jobs(db_path, [ref_a, ref_b], manifest,
                  _timed_capture(events, both_inside, 10), admission)

    intervals = _intervals(events)
    assert len(intervals) == 2
    (_, a_in, a_out), (_, b_in, b_out) = sorted(intervals, key=lambda item: item[1])
    assert b_in < a_out, "different hosts should crawl at the same time"


def test_the_budget_bounds_how_many_sites_crawl_at_once(tmp_path):
    """Even on distinct hosts, no more than the budget crawl together — the
    setting is a real ceiling, not a suggestion. Budget 1 keeps it strictly
    sequential, which is the shipped default's behaviour unchanged."""
    import threading

    from scrapex import db as dbmod
    from scrapex.jobs import _CrawlAdmission

    db_path = str(tmp_path / "budget.db")
    setup = dbmod.connect(db_path)
    dbmod.migrate(setup)
    refs = [create_job(setup, [key], RunMode.UPDATE) for key in ("AA", "BB", "CC")]
    setup.commit()
    setup.close()

    manifest = _HostedManifest({"AA": "https://a.example.com/",
                                "BB": "https://b.example.net/",
                                "CC": "https://c.example.org/"})
    events: list = []
    gate = threading.Event()
    admission = _CrawlAdmission(1)          # one site at a time
    _run_two_jobs(db_path, refs, manifest, _timed_capture(events, gate, 0.2), admission)

    intervals = sorted(_intervals(events), key=lambda item: item[1])
    for (_, _prev_in, prev_out), (_, next_in, _next_out) in zip(intervals, intervals[1:]):
        assert prev_out <= next_in, f"budget 1 let two sites overlap: {events}"


def test_the_sweep_records_that_it_ran_even_when_it_found_nothing(conn):
    """OP-19's fix, guarded at its root rather than through the chaos test.

    The chaos test above cannot prove this: it is a race whose outcome depends
    on machine load, and removing the wait passed three runs in three on the
    afternoon it was written while failing three in four that morning. A test
    that cannot be made to fail on demand proves nothing when it passes.

    So the property is asserted where it IS deterministic: the marker exists
    after a sweep, and it exists even when the sweep found no orphans.

    THE SECOND HALF IS THE LOAD-BEARING ONE. A marker written only when
    something was reclaimed would be absent on every healthy start — and a
    caller waiting for it would wait for ever on exactly the machines where
    nothing had gone wrong.
    """
    from scrapex.jobs import RECLAIM_KEY, reclaim_orphaned_jobs

    before = conn.execute(
        "SELECT value FROM scrapex_meta WHERE key = ?", (RECLAIM_KEY,)).fetchone()
    assert before is None, "the marker exists before any sweep has run"

    reclaimed = reclaim_orphaned_jobs(conn)

    after = conn.execute(
        "SELECT value FROM scrapex_meta WHERE key = ?", (RECLAIM_KEY,)).fetchone()
    assert reclaimed == 0, "the fixture warehouse had orphans to reclaim"
    assert after is not None, (
        "the sweep found nothing and recorded nothing, so anyone waiting "
        "for it to finish waits for ever on a healthy engine")
    assert after[0].endswith("Z")


def test_a_second_sweep_moves_the_marker_forward(conn):
    """A caller distinguishes "this runtime has swept" from "some runtime once
    swept" by the value CHANGING. A marker written once and never updated would
    let a restart look like a completed sweep it never performed."""
    import sqlite3
    import time

    from scrapex.jobs import RECLAIM_KEY, reclaim_orphaned_jobs

    reclaim_orphaned_jobs(conn)
    first = conn.execute(
        "SELECT value FROM scrapex_meta WHERE key = ?", (RECLAIM_KEY,)).fetchone()[0]
    # The stamp is whole seconds, so a same-second second sweep is a
    # real possibility and must not be mistaken for a stalled one.
    time.sleep(1.1)
    reclaim_orphaned_jobs(conn)
    second = conn.execute(
        "SELECT value FROM scrapex_meta WHERE key = ?", (RECLAIM_KEY,)).fetchone()[0]

    assert second > first, (
        f"the marker did not move: {first!r} then {second!r}. A caller "
        "waiting for THIS runtime's sweep would accept a previous one's.")

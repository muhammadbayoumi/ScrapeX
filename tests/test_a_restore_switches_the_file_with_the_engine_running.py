"""A restore puts its copy in place with the engine running, on Windows too (#2035, #982).

Windows refuses to rename a file anyone holds open, and SQLite opens its files without
`FILE_SHARE_DELETE`, so one handle anywhere in the engine defeats the switch: the job
worker's, or any request's. His restore of 2026-11-28 failed that way on an idle engine
("[WinError 32] ... stop any running crawl"), with no crawl anywhere, and was finished by
hand with the engine stopped.

Linux, where CI runs, renames an open file without a word. So every test that switches a
file runs under `windows_renames`: on Windows it is the operating system itself, and
elsewhere a model that refuses `os.replace` and `os.unlink` on a file this process holds
open, read from the process's own descriptors in `/proc`.
"""
from __future__ import annotations

import inspect
import os
import shutil
import sqlite3
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from scrapex import cli, storage  # noqa: E402
from scrapex import db as dbmod  # noqa: E402
from scrapex.config import MANIFEST_FILE  # noqa: E402
from scrapex.databases import DatabaseRegistry, EngineDatabase  # noqa: E402
from scrapex.jobs import HEARTBEAT_KEY, JobRunner  # noqa: E402
from scrapex.webui import app as appmod  # noqa: E402
from scrapex.webui.app import create_app  # noqa: E402

#: The worker's poll, read from the class rather than copied: the race is "a copy that
#: outlasts one poll", and a copied number would stop describing it the day it changes.
POLL_S = inspect.signature(JobRunner).parameters["poll_interval_s"].default

SHARING_VIOLATION = ("The process cannot access the file because it is being used by "
                     "another process")


# ---- Windows' rule, as a fixture ---------------------------------------------------

def _descriptors_on(path) -> int:
    """How many of this process's open descriptors refer to `path` (Linux `/proc`)."""
    target = os.path.realpath(path)
    count = 0
    for fd in os.listdir("/proc/self/fd"):
        try:
            if os.readlink(f"/proc/self/fd/{fd}") == target:
                count += 1
        except OSError:
            continue        # a descriptor closed while the list was being read
    return count


@pytest.fixture()
def windows_renames(monkeypatch):
    """`os.replace` and `os.unlink` refuse a file this process holds open, as Windows does.

    Both sides of a rename are asked, because Windows refuses to replace an open
    destination as well as to move an open source.
    """
    if sys.platform == "win32":
        return "windows"
    if not os.path.isdir("/proc/self/fd"):
        pytest.skip("this platform has neither Windows' rule nor /proc to model it")
    real_replace, real_unlink = os.replace, os.unlink

    def held(path) -> bool:
        return os.path.exists(path) and _descriptors_on(path) > 0

    def replace(src, dst, *args, **kwargs):
        for side in (src, dst):
            if held(side):
                raise PermissionError(13, SHARING_VIOLATION, os.fspath(side))
        return real_replace(src, dst, *args, **kwargs)

    def unlink(path, *args, **kwargs):
        if held(path):
            raise PermissionError(13, SHARING_VIOLATION, os.fspath(path))
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "unlink", unlink)
    monkeypatch.setattr(os, "remove", unlink)
    return "model"


def test_the_rule_refuses_an_open_file_and_lets_a_closed_one_move(tmp_path, windows_renames):
    """The fixture is itself a claim, so it is checked before anything leans on it."""
    held = tmp_path / "held.db"
    conn = sqlite3.connect(held)
    conn.execute("CREATE TABLE t (x)")
    conn.commit()
    try:
        with pytest.raises(PermissionError):
            os.replace(held, tmp_path / "moved.db")
        with pytest.raises(PermissionError):
            os.unlink(held)
    finally:
        conn.close()
    os.replace(held, tmp_path / "moved.db")
    assert (tmp_path / "moved.db").is_file()


# ---- the engine as he runs it ------------------------------------------------------

@pytest.fixture(autouse=True)
def isolated_pointer(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "POINTER_FILE", tmp_path / "location.json")


@pytest.fixture(autouse=True)
def a_quiet_worker(monkeypatch):
    """The worker's first pass would fetch exchange rates from the internet, and its
    schedules are not what these tests are about."""
    monkeypatch.setattr(JobRunner, "_refresh_rates", lambda self, conn: None)
    monkeypatch.setattr(JobRunner, "_fire_schedules", lambda self, conn: None)


def _engine(tmp_path, *, worker: bool) -> SimpleNamespace:
    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    registry = DatabaseRegistry(EngineDatabase(tmp_path / "engine" / "scrapex-engine.db"),
                                pointer_file=tmp_path / "databases.json")
    registry.initialize()
    app = create_app(databases=registry, manifest_path=manifest, start_worker=worker)
    return SimpleNamespace(app=app, client=TestClient(app), path=registry.engine.path)


@pytest.fixture()
def engine(tmp_path):
    """A registry, a manifest, and the job worker polling, as `scrapex ui` serves him."""
    served = _engine(tmp_path, worker=True)
    try:
        yield served
    finally:
        served.app.state.runner.stop()


@pytest.fixture()
def served(tmp_path):
    """The same engine with no worker, so a test can isolate what the requests do."""
    return _engine(tmp_path, worker=False)


def _heartbeat(path: Path) -> str:
    probe = sqlite3.connect(path)
    try:
        row = probe.execute("SELECT value FROM scrapex_meta WHERE key = ?",
                            (HEARTBEAT_KEY,)).fetchone()
    finally:
        probe.close()
    return row[0] if row else ""


def _wait_for_a_heartbeat_after(path: Path, after: str, within_s: float = 10.0) -> str:
    """The worker's proof of life, written later than `after` -- it holds the file."""
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        beat = _heartbeat(path)
        if beat and beat > after:
            return beat
        time.sleep(0.05)
    raise AssertionError(f"no heartbeat newer than {after!r} within {within_s}s")


def _backup(engine) -> str:
    answer = engine.client.post("/api/storage/backup")
    assert answer.status_code == 200, answer.text
    return answer.json()["location"]


def _replaced(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.stem}.replaced-*{path.suffix}"))


def _alone(path: Path, folder: Path) -> Path:
    """The main file copied with no sidecar, so only what is IN it can be read."""
    folder.mkdir(exist_ok=True)
    lone = folder / "carried-alone.db"
    shutil.copyfile(path, lone)
    return lone


# ---- the race of #982: the worker comes back while the copy is made ----------------

def test_a_restore_lands_while_the_worker_polls_through_a_long_copy(
        engine, windows_renames, monkeypatch):
    """`release_database` was a flag, not a lease: the worker let go for one poll and
    reopened, while `restore()` read, copied and re-read his 2.5 GB for about two
    minutes before it renamed anything. A copy that outlasts one poll is that race."""
    _wait_for_a_heartbeat_after(engine.path, "")
    backup = _backup(engine)
    real_copy = shutil.copy2

    def a_copy_longer_than_a_poll(src, dst, *args, **kwargs):
        time.sleep(4 * POLL_S)
        return real_copy(src, dst, *args, **kwargs)

    monkeypatch.setattr(storage.shutil, "copy2", a_copy_longer_than_a_poll)
    started = _heartbeat(engine.path)
    answer = engine.client.post("/api/storage/restore", json={"backup_path": backup})

    assert answer.status_code == 200, answer.json()
    assert answer.json()["ok"] is True
    assert _replaced(engine.path), "the database that was live was not kept aside"
    # AND THE WORKER COMES BACK, to the restored file. The copy carries the heartbeat
    # of the moment it was taken, which is older than `started`; only a worker that
    # reopened the restored file writes a newer one. A hold that never ended would
    # leave a port that answers and a worker that never crawls again.
    _wait_for_a_heartbeat_after(engine.path, started)


def test_start_fresh_lands_while_the_worker_polls_through_a_slow_build(
        engine, windows_renames, monkeypatch):
    """Start fresh is restore's twin: the same switch, the same worker, the same race."""
    _wait_for_a_heartbeat_after(engine.path, "")
    real_initialize = EngineDatabase.initialize

    def a_build_longer_than_a_poll(self):
        time.sleep(4 * POLL_S)
        return real_initialize(self)

    monkeypatch.setattr(EngineDatabase, "initialize", a_build_longer_than_a_poll)
    answer = engine.client.post("/api/storage/start-fresh", json={"confirm": "start fresh"})

    assert answer.status_code == 200, answer.json()
    assert answer.json()["ok"] is True


def test_the_worker_lets_go_and_stays_away_until_the_switch_is_done(
        tmp_path, windows_renames):
    """The lease itself, below the route: several polls pass while it is held, and the
    file can be moved throughout -- then the worker returns to whatever is there."""
    path = tmp_path / "scrapex-engine.db"
    EngineDatabase(path).initialize()
    runner = JobRunner(str(path), lambda: None, path_provider=lambda: str(path))
    runner.start()
    try:
        first = _wait_for_a_heartbeat_after(path, "")
        with runner.database_held(timeout_s=5):
            time.sleep(4 * POLL_S)           # a flag would have reopened by now
            aside = tmp_path / "aside.db"
            os.replace(path, aside)           # refused while the worker holds it
            os.replace(aside, path)
        _wait_for_a_heartbeat_after(path, first)
    finally:
        runner.stop()


def test_a_running_job_keeps_its_connection_and_the_lease_says_so(tmp_path):
    """A job thread holds its own connection and cannot be torn mid-wave, so the lease
    is refused within its bound, and it names what holds the file."""
    from scrapex.jobs import DatabaseStillHeld

    path = tmp_path / "scrapex-engine.db"
    EngineDatabase(path).initialize()
    runner = JobRunner(str(path), lambda: None, path_provider=lambda: str(path))
    stop = threading.Event()
    crawl = threading.Thread(target=stop.wait, args=(10,), daemon=True)
    crawl.start()
    runner._running["job-crawling-now"] = crawl
    runner.start()
    try:
        began = time.monotonic()
        with pytest.raises(DatabaseStillHeld) as refused:
            with runner.database_held(timeout_s=4 * POLL_S):
                pass
        assert time.monotonic() - began < 10 * POLL_S, "the lease waited past its bound"
        assert refused.value.jobs == ["job-crawling-now"]
    finally:
        stop.set()
        runner.stop()


# ---- the requests: in flight at the switch, and arriving during it -----------------

def test_a_request_in_flight_at_the_switch_is_waited_for(
        served, windows_renames, monkeypatch):
    """The panel polls while he restores, and a request that holds its connection at
    the moment of the rename is the handle Windows refuses over. The rename's own
    patience is cut below the request's second, so only the wait for it can pass."""
    backup = _backup(served)
    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.2, raising=False)
    entered = threading.Event()
    real_status = appmod.storage_status

    def a_slow_storage_page(conn, db_path):
        entered.set()
        time.sleep(1.0)                       # holding this request's connection
        return real_status(conn, db_path)

    monkeypatch.setattr(appmod, "storage_status", a_slow_storage_page)
    answers: dict = {}
    real_copy = shutil.copy2

    def copy_then_the_panel_asks(src, dst, *args, **kwargs):
        made = real_copy(src, dst, *args, **kwargs)
        asking = threading.Thread(
            target=lambda: answers.__setitem__("storage", served.client.get("/api/storage")))
        asking.start()
        answers["thread"] = asking
        assert entered.wait(10), "the panel's request never reached its handler"
        return made

    monkeypatch.setattr(storage.shutil, "copy2", copy_then_the_panel_asks)
    answer = served.client.post("/api/storage/restore", json={"backup_path": backup})
    answers["thread"].join(30)

    assert answer.status_code == 200, answer.json()
    assert answers["storage"].status_code == 200, "the request waited for was not answered"


def test_no_request_opens_the_warehouse_while_the_file_is_switched(
        served, windows_renames, monkeypatch):
    """Between the fold and the last rename no handler may open the file: a request
    arriving then waits, and is answered once the copy is in place."""
    backup = _backup(served)
    live = os.path.normcase(os.path.realpath(served.path))
    switching: dict = {}
    opened_meanwhile = threading.Event()
    real_connect = sqlite3.connect

    def connect(database, *args, **kwargs):
        if (switching.get("thread") not in (None, threading.get_ident())
                and os.path.normcase(os.path.realpath(os.fspath(database))) == live):
            opened_meanwhile.set()
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    answers: dict = {}
    model_replace = os.replace

    def replace(src, dst, *args, **kwargs):
        if (not switching and os.path.normcase(os.path.realpath(os.fspath(src))) == live):
            # The live file is about to be moved aside: the panel's poll arrives now.
            switching["thread"] = threading.get_ident()
            asking = threading.Thread(
                target=lambda: answers.__setitem__("health", served.client.get("/api/health")))
            asking.start()
            answers["thread"] = asking
            opened_meanwhile.wait(1.5)
            return model_replace(src, dst, *args, **kwargs)
        done = model_replace(src, dst, *args, **kwargs)
        if (switching.get("thread") == threading.get_ident()
                and os.path.normcase(os.path.realpath(os.fspath(dst))) == live):
            switching["thread"] = None         # the copy has the name: the switch is over
        return done

    monkeypatch.setattr(os, "replace", replace)
    answer = served.client.post("/api/storage/restore", json={"backup_path": backup})
    answers["thread"].join(30)

    assert answer.status_code == 200, answer.json()
    assert not opened_meanwhile.is_set(), \
        "a request opened the warehouse while the file was being switched"
    assert answers["health"].status_code == 200, "the held request was never answered"


def test_a_request_that_outlasts_the_wait_is_named_and_nothing_moves(
        served, windows_renames, monkeypatch):
    """A bounded wait, and a refusal that says which request holds the file -- then the
    engine answers again at once, because a door left shut is an engine that is down."""
    backup = _backup(served)
    monkeypatch.setattr(appmod, "QUIET_WAIT_S", 0.5, raising=False)
    entered, release = threading.Event(), threading.Event()
    real_status = appmod.storage_status

    def a_storage_page_that_takes_its_time(conn, db_path):
        entered.set()
        release.wait(20)
        return real_status(conn, db_path)

    monkeypatch.setattr(appmod, "storage_status", a_storage_page_that_takes_its_time)
    answers: dict = {}
    real_copy = shutil.copy2

    def copy_then_the_panel_asks(src, dst, *args, **kwargs):
        made = real_copy(src, dst, *args, **kwargs)
        asking = threading.Thread(
            target=lambda: answers.__setitem__("storage", served.client.get("/api/storage")))
        asking.start()
        answers["thread"] = asking
        assert entered.wait(10)
        return made

    monkeypatch.setattr(storage.shutil, "copy2", copy_then_the_panel_asks)
    try:
        answer = served.client.post("/api/storage/restore", json={"backup_path": backup})
        began = time.monotonic()
        health = served.client.get("/api/health")
        assert health.status_code == 200
        assert time.monotonic() - began < 2.0, "the engine stayed shut after the refusal"
    finally:
        release.set()
        answers["thread"].join(30)

    detail = answer.json()["detail"]
    assert answer.status_code == 409, answer.json()
    assert "GET /api/storage" in detail, detail
    assert "crawl" not in detail.lower(), detail
    assert detail.count("Nothing was changed") == 1, detail
    assert not _replaced(served.path), "the live database moved although the restore was refused"
    assert not list(served.path.parent.glob("*.restore-incoming")), \
        "a refused restore left a full copy of the warehouse behind"


# ---- what is said when something holds the file -------------------------------------

def _a_running_crawl(engine) -> threading.Event:
    """A job thread of this runtime, holding its own connection as a crawl does."""
    stop, holding = threading.Event(), threading.Event()

    def crawl():
        conn = dbmod.connect(engine.path)
        try:
            holding.set()
            stop.wait(30)
        finally:
            conn.close()

    thread = threading.Thread(target=crawl, daemon=True)
    thread.start()
    assert holding.wait(10)
    engine.app.state.runner._running["job-crawling-now"] = thread
    return stop


def test_a_running_crawl_is_named_before_anything_is_copied(
        engine, windows_renames, monkeypatch):
    """A crawl really does hold the file, and restoring under it would tear it. That is
    said first, before two and a half gigabytes are copied for nothing, with the page
    where the crawl can be stopped."""
    _wait_for_a_heartbeat_after(engine.path, "")
    backup = _backup(engine)
    copies: list = []
    monkeypatch.setattr(storage.shutil, "copy2",
                        lambda *args, **kwargs: copies.append(args))
    stop = _a_running_crawl(engine)
    try:
        answer = engine.client.post("/api/storage/restore", json={"backup_path": backup})
    finally:
        stop.set()

    detail = answer.json()["detail"]
    assert answer.status_code == 409, answer.json()
    assert "job is running" in detail.lower(), detail
    assert "Jobs" in detail, "the refusal must say where the crawl can be stopped"
    assert detail.count("Nothing was changed") == 1, detail
    assert copies == [], "the backup was copied although the restore could not happen"
    assert not _replaced(engine.path)


def test_a_worker_busy_past_the_bound_is_not_called_a_crawl(
        engine, windows_renames, monkeypatch):
    """The worker's loop can sit in a lock wait of its own longer than the hold waits.
    That is refused, in words that say so -- not as a crawl, when no crawl runs."""
    from scrapex import jobs

    _wait_for_a_heartbeat_after(engine.path, "")
    backup = _backup(engine)
    monkeypatch.setattr(jobs, "HOLD_WAIT_S", 4 * POLL_S)
    monkeypatch.setattr(JobRunner, "_dispatch",
                        lambda self, conn: self._stop.wait(20 * POLL_S))
    time.sleep(2 * POLL_S)                     # the loop is now inside the long pass
    answer = engine.client.post("/api/storage/restore", json={"backup_path": backup})

    detail = answer.json()["detail"]
    assert answer.status_code == 409, answer.json()
    assert "crawl" not in detail.lower(), detail
    assert "job worker" in detail, detail
    assert detail.count("Nothing was changed") == 1, detail
    assert not _replaced(engine.path)


def test_a_file_another_program_holds_is_said_so_once_and_no_crawl_is_blamed(
        served, windows_renames, monkeypatch):
    """After the engine has let go, a handle that stays is another program's -- DB
    Browser for SQLite, a second engine. The sentence says that, says it cannot tell
    which, and says "Nothing was changed" once, where it used to blame a crawl that
    did not exist and say it twice."""
    backup = _backup(served)
    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.5, raising=False)
    outsider = sqlite3.connect(served.path, check_same_thread=False)
    try:
        answer = served.client.post("/api/storage/restore", json={"backup_path": backup})
    finally:
        outsider.close()

    detail = answer.json()["detail"]
    assert answer.status_code == 400, answer.json()
    assert "crawl" not in detail.lower(), detail
    assert "another program" in detail.lower(), detail
    assert detail.count("Nothing was changed") == 1, detail
    assert storage.health(served.path)["ok"], "the live database must survive"
    assert not _replaced(served.path)
    assert not list(served.path.parent.glob("*.restore-incoming"))


def test_a_handle_that_lets_go_within_moments_does_not_fail_the_restore(
        served, windows_renames, monkeypatch):
    """A virus scanner or the search indexer opens a file for a moment after it
    changes; one refused rename is retried briefly, not reported."""
    backup = _backup(served)
    live = os.path.normcase(os.path.realpath(served.path))
    scanner = sqlite3.connect(served.path, check_same_thread=False)
    model_replace = os.replace
    attempts: list = []

    def replace(src, dst, *args, **kwargs):
        if os.path.normcase(os.path.realpath(os.fspath(src))) == live:
            if not attempts:
                threading.Timer(0.3, scanner.close).start()
            attempts.append(time.monotonic())
        return model_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)
    answer = served.client.post("/api/storage/restore", json={"backup_path": backup})

    assert answer.status_code == 200, answer.json()
    assert len(attempts) > 1, "the first attempt cannot have succeeded with the file held"


# ---- the old database's log, folded before the switch ------------------------------

MARKERS = [(f"written-after-the-backup-{n}", "only in the log") for n in range(25)]


def _a_warehouse_killed_mid_write(folder: Path) -> tuple[Path, Path]:
    """The files a hard kill leaves: rows committed to the `-wal` and never folded into
    the main file, and a listed backup taken before those rows existed."""
    build = folder / "build"
    build.mkdir()
    live = build / "scrapex-engine.db"
    EngineDatabase(live).initialize()
    conn = dbmod.connect(live)
    try:
        backup = Path(storage.backup_now(conn, live).location)
        conn.commit()
        conn.execute("PRAGMA wal_autocheckpoint = 0")
        conn.executemany("INSERT INTO scrapex_meta (key, value) VALUES (?, ?)", MARKERS)
        conn.commit()
        killed = folder / "engine"
        killed.mkdir()
        # The disk at the instant of the kill: the open connection never closes here.
        for name in (live.name, live.name + "-wal"):
            shutil.copyfile(build / name, killed / name)
        shutil.copyfile(backup, killed / backup.name)
    finally:
        conn.close()
    assert (killed / (live.name + "-wal")).stat().st_size > 0, "the fixture built no log"
    return killed / live.name, killed / backup.name


def _markers_in(path: Path) -> int:
    probe = sqlite3.connect(path)
    try:
        return probe.execute(
            "SELECT COUNT(*) FROM scrapex_meta WHERE key LIKE 'written-after-the-backup-%'"
        ).fetchone()[0]
    finally:
        probe.close()


def _sound(path: Path) -> bool:
    probe = sqlite3.connect(path)
    try:
        return probe.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        probe.close()


def test_the_copy_a_restore_keeps_aside_holds_what_was_still_in_its_log(
        tmp_path, windows_renames):
    """The route deleted the old `-wal` after the switch, so the database it promised to
    keep "still on disk" lost every transaction the log had not folded yet."""
    live, backup = _a_warehouse_killed_mid_write(tmp_path)

    storage.restore(live, backup)

    (kept,) = _replaced(live)
    assert _markers_in(_alone(kept, tmp_path / "carried")) == len(MARKERS), \
        "the database kept aside is missing what was still in its log"
    assert _markers_in(live) == 0, "the restored copy holds rows the backup never had"
    assert _sound(live)


@pytest.mark.skipif(sys.platform == "win32", reason=(
    "Windows refuses the rename itself while another program holds the file, so the "
    "state this guards cannot arise there"))
def test_off_windows_the_old_sidecars_do_not_stay_beside_the_copy(served):
    """Off Windows a rename succeeds under another program's open handle. That program
    keeps the old `-wal` and `-shm` open, so the fold cannot delete them; left at the old
    names, the copy that takes the name would share a log index with a different
    database."""
    backup = _backup(served)
    other = sqlite3.connect(served.path, check_same_thread=False)
    try:
        other.execute("SELECT COUNT(*) FROM scrapex_meta").fetchone()   # its log is open
        answer = served.client.post("/api/storage/restore", json={"backup_path": backup})
        assert answer.status_code == 200, answer.json()
        for suffix in ("-wal", "-shm"):
            assert not served.path.with_name(served.path.name + suffix).exists(), \
                f"the old database's {suffix} stayed beside the restored copy"
    finally:
        other.close()
    assert storage.health(served.path)["ok"]


def test_the_command_line_folds_the_old_log_before_the_switch(tmp_path, windows_renames):
    """`scrapex restore-database` moved the main file and left its `-wal` and `-shm`
    beside the copy that took its name, where the next open replays them into it."""
    live, backup = _a_warehouse_killed_mid_write(tmp_path)

    kept = EngineDatabase(live).restore(backup)

    assert _markers_in(_alone(kept, tmp_path / "carried")) == len(MARKERS), \
        "the database kept aside is missing what was still in its log"
    assert _markers_in(live) == 0, "the old log was replayed into the restored copy"
    assert _sound(live)


# ---- the command line restores what the panel restores -----------------------------

@pytest.fixture()
def one_migration_behind(tmp_path, monkeypatch):
    """A real warehouse made by the real stream with its newest migration held back --
    a backup from the build before this one, as his 26 October bundle was."""
    real = sorted(dbmod.MIGRATIONS_DIR.glob("*.sql"))
    assert real, "the stream has no migration above the baseline to hold back"
    held_back = tmp_path / "migrations-held-back"
    held_back.mkdir()
    for file in real[:-1]:
        shutil.copy2(file, held_back / file.name)
    # SCOPED, not `monkeypatch.undo()`: that would also undo the autouse fixtures'
    # patches, which share this monkeypatch.
    with monkeypatch.context() as scoped:
        scoped.setattr(dbmod, "MIGRATIONS_DIR", held_back)
        older = EngineDatabase(tmp_path / "older" / "scrapex-engine.db")
        older.initialize()
    return older.path, older.latest_schema_version


def _version(path: Path) -> int:
    probe = sqlite3.connect(path)
    try:
        return int(probe.execute("PRAGMA user_version").fetchone()[0])
    finally:
        probe.close()


def test_the_command_line_restores_a_backup_only_behind_this_build(
        tmp_path, one_migration_behind, capsys):
    """The panel's route restored his v26 bundle; `scrapex restore-database` refused the
    same file ("expected v27; use the Upgrade database button"). One rule decides what
    is restorable, and a backup only behind this build is: its next start upgrades it."""
    older, behind = one_migration_behind
    registry = DatabaseRegistry(EngineDatabase(tmp_path / "engine" / "scrapex-engine.db"),
                                pointer_file=tmp_path / "databases.json")
    registry.initialize()
    assert behind == registry.engine.latest_schema_version - 1
    backup = registry.engine.path.with_name("scrapex-engine.bundle-20261128T100613Z.backup.db")
    shutil.copyfile(older, backup)

    code = cli.main(["restore-database", str(backup),
                     "--registry", str(registry.pointer_file)])

    assert code == 0, capsys.readouterr()
    assert _version(registry.engine.path) == behind, "the backup is restored as it is"
    assert _replaced(registry.engine.path), "the database that was live was not kept aside"


def test_the_command_line_still_refuses_a_database_of_another_kind(tmp_path):
    """Accepting a backup that is behind is not accepting anything: a foreign file is
    refused before the live one moves."""
    from scrapex.databases import DatabaseKindError
    from tests.databaserigs import foreign_database

    engine = EngineDatabase(tmp_path / "scrapex-engine.db")
    engine.initialize()
    original = engine.path.read_bytes()

    with pytest.raises(DatabaseKindError, match="expected a engine database"):
        engine.restore(foreign_database(tmp_path / "someone-elses.db"))

    assert engine.path.read_bytes() == original
    assert not _replaced(engine.path)
# ---- what the gate's architecture pass found (#2041), kept as guards ---------------
# Each failed on the PR's first head and passed on main: a failed switch that removed
# the copy before putting the original back, a damaged live file refused as if a
# program held it, and start fresh opening the file in the middle of a restore.

def _a_warehouse_with_a_listed_backup(folder: Path) -> tuple[Path, Path]:
    """A live warehouse, a backup it lists, then a row written after the backup -- so
    the original is told apart from the backup by what it holds."""
    live = folder / "engine" / "scrapex-engine.db"
    EngineDatabase(live).initialize()
    conn = dbmod.connect(live)
    try:
        backup = Path(storage.backup_now(conn, live).location)
        conn.commit()
        conn.execute("INSERT INTO scrapex_meta (key, value) VALUES (?, ?)",
                     ("only-in-the-original", "x"))
        conn.commit()
    finally:
        conn.close()
    return live, backup


def _holds_the_original(path: Path) -> bool:
    if not path.exists():
        return False
    probe = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return probe.execute("SELECT COUNT(*) FROM scrapex_meta WHERE key = "
                             "'only-in-the-original'").fetchone()[0] == 1
    except sqlite3.DatabaseError:
        return False
    finally:
        probe.close()


def _tables_at(path: Path) -> list[str]:
    if not path.exists():
        return []
    probe = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return [r[0] for r in probe.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")]
    except sqlite3.DatabaseError as exc:
        return [f"unreadable: {exc}"]
    finally:
        probe.close()


def _a_scanner_opens_the_copy_once_verified(monkeypatch, incoming: Path, for_s: float):
    """A virus scanner, the indexer or a sync client reading the file that was just
    written -- the handle RENAME_PATIENCE_S exists for -- held a little past it."""
    real = storage._same_contents
    held: dict = {}

    def verify_then_the_scanner_opens_it(src, dst):
        verdict = real(src, dst)
        held["handle"] = open(incoming, "rb")
        held["timer"] = threading.Timer(for_s, held["handle"].close)
        held["timer"].start()
        return verdict

    monkeypatch.setattr(storage, "_same_contents", verify_then_the_scanner_opens_it)
    return held


def test_a_copy_held_past_the_patience_still_puts_the_original_back(
        tmp_path, windows_renames, monkeypatch):
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    incoming = live.with_name(live.name + ".restore-incoming")
    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.2)
    held = _a_scanner_opens_the_copy_once_verified(monkeypatch, incoming, 1.5)
    try:
        storage.restore(live, backup)
        raised = None
    except Exception as exc:                    # whatever the caller is handed
        raised = exc
    finally:
        if "timer" in held:
            held["timer"].join()
    state = {"raised": f"{type(raised).__name__}: {raised}",
             "live_path_exists": live.exists(),
             "kept_aside": [(p.name, _holds_the_original(p)) for p in _replaced(live)],
             "incoming_left_behind": incoming.exists()}
    assert _holds_the_original(live), state
    # A refusal the dialog can read, never a raw error from removing the held copy --
    # and it names that copy. The sentence itself: the bare name is also inside the
    # quoted WinError text, so a check for the name alone would pass without it.
    assert isinstance(raised, storage.StorageRefused), state
    assert f"is still at {incoming.name}" in str(raised), state
    assert str(raised).count("Nothing was changed") == 1, state
    # THE COPY WAS HELD, NOT THE DATABASE, and the sentence says which: a scanner on the
    # file just written lets go by itself, where a program holding the database must be
    # closed.
    assert "Something is still reading the file ScrapeX prepared" in str(raised), state
    assert "has the database open" not in str(raised), state


def test_after_that_failure_the_running_engine_still_has_its_warehouse(
        engine, windows_renames, monkeypatch):
    _wait_for_a_heartbeat_after(engine.path, "")
    backup = _backup(engine)
    incoming = engine.path.with_name(engine.path.name + ".restore-incoming")
    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.2)
    held = _a_scanner_opens_the_copy_once_verified(monkeypatch, incoming, 1.5)
    client = TestClient(engine.app, raise_server_exceptions=False)
    answer = client.post("/api/storage/restore", json={"backup_path": backup})
    held["timer"].join()
    time.sleep(10 * POLL_S)                     # the worker's first passes afterwards
    health = client.get("/api/health")
    state = {"restore": (answer.status_code, answer.text[:160]),
             "then /api/health": (health.status_code, health.text[:160]),
             "tables_at_the_live_path": _tables_at(engine.path)[:5],
             "kept_aside": [p.name for p in _replaced(engine.path)],
             "incoming_left_behind": incoming.exists()}
    assert "scrapex_meta" in _tables_at(engine.path), state
    assert answer.status_code == 400, state


def _header_gone(path: Path) -> None:
    with open(path, "r+b") as file:
        file.write(b"\0" * 100)                 # SQLite: "file is not a database"


def test_an_unreadable_live_file_can_still_be_restored_over(tmp_path, windows_renames):
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    _header_gone(live)
    assert storage.health(live)["status"] == "unreadable"
    try:
        result = storage.restore(live, backup)
    except storage.StorageRefused as exc:
        pytest.fail(f"route's restore refused: {exc}")
    assert result.ok and storage.health(live)["ok"]


def test_an_unreadable_live_file_can_still_be_started_fresh(tmp_path, windows_renames):
    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    _header_gone(live)
    try:
        result = storage.start_fresh(live, lambda p: EngineDatabase(p).initialize())
    except storage.StorageRefused as exc:
        pytest.fail(f"start fresh refused: {exc}")
    assert result.ok and storage.health(live)["ok"]


def test_the_command_line_can_still_restore_over_an_unreadable_live_file(
        tmp_path, windows_renames):
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    _header_gone(live)
    try:
        EngineDatabase(live).restore(backup)
    except storage.StorageRefused as exc:
        pytest.fail(f"command line refused: {exc}")
    assert storage.health(live)["ok"]


def test_a_start_fresh_pressed_during_a_restore_does_not_open_the_file_mid_switch(
        served, windows_renames, monkeypatch):
    backup = _backup(served)
    live = os.path.normcase(os.path.realpath(served.path))
    switching: dict = {}
    opened_meanwhile = threading.Event()
    real_connect = sqlite3.connect

    def connect(database, *args, **kwargs):
        if (switching.get("thread") not in (None, threading.get_ident())
                and os.path.normcase(os.path.realpath(os.fspath(database))) == live):
            opened_meanwhile.set()
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    answers: dict = {}
    model_replace = os.replace
    second_tab = TestClient(served.app, raise_server_exceptions=False)

    def replace(src, dst, *args, **kwargs):
        if not switching and os.path.normcase(os.path.realpath(os.fspath(src))) == live:
            switching["thread"] = threading.get_ident()
            asking = threading.Thread(target=lambda: answers.__setitem__(
                "fresh", second_tab.post("/api/storage/start-fresh",
                                         json={"confirm": "start fresh"})))
            asking.start()
            answers["thread"] = asking
            opened_meanwhile.wait(1.5)
            return model_replace(src, dst, *args, **kwargs)
        done = model_replace(src, dst, *args, **kwargs)
        if (switching.get("thread") == threading.get_ident()
                and os.path.normcase(os.path.realpath(os.fspath(dst))) == live):
            switching["thread"] = None         # the copy has the name: the switch is over
        return done

    monkeypatch.setattr(os, "replace", replace)
    answer = served.client.post("/api/storage/restore", json={"backup_path": backup})
    answers["thread"].join(30)
    assert answer.status_code == 200, answer.json()
    fresh = answers.get("fresh")
    assert not opened_meanwhile.is_set(), (
        "POST /api/storage/start-fresh opened the warehouse while the restore was "
        f"switching it; it then answered {fresh.status_code} {fresh.text[:200]}")


def test_a_crawl_that_starts_during_the_copy_is_refused_and_nothing_stays_shut(
        engine, windows_renames, monkeypatch):
    from scrapex import jobs

    _wait_for_a_heartbeat_after(engine.path, "")
    backup = _backup(engine)
    monkeypatch.setattr(jobs, "HOLD_WAIT_S", 1.0)
    real_copy = shutil.copy2
    crawl: dict = {}

    def copy_while_a_crawl_starts(src, dst, *args, **kwargs):
        made = real_copy(src, dst, *args, **kwargs)
        crawl["stop"] = _a_running_crawl(engine)
        return made

    monkeypatch.setattr(storage.shutil, "copy2", copy_while_a_crawl_starts)
    try:
        answer = engine.client.post("/api/storage/restore", json={"backup_path": backup})
        began = time.monotonic()
        health = engine.client.get("/api/health")
        waited = time.monotonic() - began
        held_after = engine.app.state.runner._hold.is_set()
        shut_after = engine.app.state.door._shut
    finally:
        crawl["stop"].set()
    assert answer.status_code == 409, answer.json()
    assert "job is running" in answer.json()["detail"].lower(), answer.json()
    assert health.status_code == 200 and waited < 2.0, (health.status_code, waited)
    assert not held_after and not shut_after
    assert not _replaced(engine.path)
    assert not list(engine.path.parent.glob("*.restore-incoming"))
    _wait_for_a_heartbeat_after(engine.path, _heartbeat(engine.path))


def test_the_door_never_holds_a_refused_origin_or_host(served, monkeypatch):
    monkeypatch.setattr(appmod, "HELD_REQUEST_WAIT_S", 1.0)
    timed: dict = {}

    def ask(name, method, url, **kwargs):
        began = time.monotonic()
        reply = served.client.request(method, url, **kwargs)
        timed[name] = (reply.status_code, round(time.monotonic() - began, 2))

    with served.app.state.door.shut(0.5):
        ask("foreign origin", "GET", "/api/health",
            headers={"Origin": "https://evil.example"})
        ask("foreign origin, switch path", "POST", "/api/storage/start-fresh",
            headers={"Origin": "https://evil.example"}, json={"confirm": "start fresh"})
        ask("rebinding host", "GET", "/api/health", headers={"Host": "evil.example"})
        ask("own request", "GET", "/api/health")
    assert timed["foreign origin"][0] == 403 and timed["foreign origin"][1] < 0.5, timed
    assert timed["foreign origin, switch path"][0] == 403, timed
    assert timed["foreign origin, switch path"][1] < 0.5, timed
    assert timed["rebinding host"][0] == 400 and timed["rebinding host"][1] < 0.5, timed
    assert timed["own request"][0] == 409 and timed["own request"][1] >= 1.0, timed


def test_two_restores_pressed_together_both_answer(engine, windows_renames, monkeypatch):
    _wait_for_a_heartbeat_after(engine.path, "")
    backup = _backup(engine)
    real_copy = shutil.copy2

    def a_copy_that_takes_a_second(src, dst, *args, **kwargs):
        time.sleep(1.0)
        return real_copy(src, dst, *args, **kwargs)

    monkeypatch.setattr(storage.shutil, "copy2", a_copy_that_takes_a_second)
    answers: list = []
    presses = [threading.Thread(target=lambda: answers.append(engine.client.post(
        "/api/storage/restore", json={"backup_path": backup}))) for _ in range(2)]
    for press in presses:
        press.start()
    for press in presses:
        press.join(60)
    assert len(answers) == 2, "a press never answered"
    assert sorted(a.status_code for a in answers) == [200, 200], [a.text for a in answers]
    assert len(_replaced(engine.path)) == 2
    _wait_for_a_heartbeat_after(engine.path, _heartbeat(engine.path))


def test_a_sidecar_that_cannot_be_removed_puts_the_original_back(
        tmp_path, windows_renames, monkeypatch):
    """After the move-aside, the old `-wal` is held (a scanner on it): the unlink fails."""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    wal = live.with_name(live.name + "-wal")
    real_fold = storage._fold_log
    held: dict = {}

    def fold_then_the_log_is_held(path):
        folded = real_fold(path)
        assert folded == "folded", folded
        wal.touch()
        held["handle"] = open(wal, "rb")
        return folded

    monkeypatch.setattr(storage, "_fold_log", fold_then_the_log_is_held)
    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.2)
    try:
        storage.restore(live, backup)
        raised = None
    except Exception as exc:
        raised = exc
    finally:
        if "handle" in held:
            held["handle"].close()
    state = {"raised": f"{type(raised).__name__}: {raised}"[:160],
             "kept_aside": [p.name for p in _replaced(live)],
             "incoming_left_behind": live.with_name(live.name + ".restore-incoming").exists()}
    assert isinstance(raised, storage.StorageRefused), state
    assert _holds_the_original(live) and not _replaced(live), state




def _a_job_the_warehouse_holds(path: Path, status: str) -> str:
    """A job row in `status`, written as a worker in another process would leave it."""
    from scrapex.jobs import create_job

    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        ref = create_job(conn, ["ELSEWEDYSHOP"])
        conn.execute("UPDATE crawl_job SET status = ? WHERE job_ref = ?", (status, ref))
        conn.commit()
    finally:
        conn.close()
    return ref


def test_a_job_the_warehouse_says_is_running_refuses_both_switches(
        served, windows_renames, monkeypatch):
    """A crawl in another process holds the file, and this runtime has no thread to see
    it by: the warehouse's own record is the only witness. One rule for both switches,
    and it is said before anything is copied."""
    backup = _backup(served)
    _a_job_the_warehouse_holds(served.path, "running")
    copies: list = []
    monkeypatch.setattr(storage.shutil, "copy2",
                        lambda *args, **kwargs: copies.append(args))

    restore = served.client.post("/api/storage/restore", json={"backup_path": backup})
    fresh = served.client.post("/api/storage/start-fresh", json={"confirm": "start fresh"})

    for answer in (restore, fresh):
        assert answer.status_code == 409, answer.json()
        assert "job is running" in answer.json()["detail"].lower(), answer.json()
    assert restore.json()["detail"] == fresh.json()["detail"], "two rules, two sentences"
    assert copies == [] and not _replaced(served.path)


@pytest.mark.parametrize("status", ["queued", "paused"])
def test_a_queued_or_paused_job_does_not_stop_a_switch(served, windows_renames, status):
    """A job waiting or paused holds nothing, and it goes aside with the file it is in.
    Start fresh refused over one with "A crawl is running", which was false (#2042)."""
    ref = _a_job_the_warehouse_holds(served.path, status)

    answer = served.client.post("/api/storage/start-fresh", json={"confirm": "start fresh"})

    assert answer.status_code == 200, answer.json()
    (sealed,) = sorted(served.path.parent.glob(f"{served.path.stem}.reset-backup-*"))
    probe = sqlite3.connect(sealed)
    try:
        kept = probe.execute("SELECT status FROM crawl_job WHERE job_ref = ?",
                             (ref,)).fetchone()
    finally:
        probe.close()
    assert kept == (status,), "the job did not go aside with the file it was in"


# ---- what the gate's second architecture pass found (#2041), kept as guards -----------
# A job a worker is still stopping, a file another program has locked, start fresh's
# refusal words, `drain_wal`'s answers to `_retire` against main's, and the carry
# branch with real SQLite.

@pytest.mark.parametrize("status", ["pausing", "cancelling"])
def test_a_job_a_worker_is_still_stopping_holds_the_file_too(
        served, windows_renames, status):
    """`reclaim_orphaned_jobs` settles `pausing` and `cancelling` as states only a live
    worker leaves: the worker still holds the job until its next boundary. A crawl in
    another process that was just asked to stop is still crawling."""
    _a_job_the_warehouse_holds(served.path, status)
    answer = served.client.post("/api/storage/start-fresh", json={"confirm": "start fresh"})
    assert answer.status_code == 409, (status, answer.status_code, answer.json())


def test_a_file_another_program_has_locked(tmp_path, windows_renames):
    """A file another program holds an exclusive SQLite lock on is BUSY: the switch
    refuses it and nothing moves. Called unreadable, its log would be carried aside
    under a program that is writing to it."""
    from scrapex import jobs

    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    locker = sqlite3.connect(live, isolation_level=None, check_same_thread=False)
    locker.execute("PRAGMA locking_mode = EXCLUSIVE")
    locker.execute("BEGIN EXCLUSIVE")
    locker.execute("INSERT INTO scrapex_meta (key, value) VALUES ('locked', 'x')")
    state: dict = {}
    try:
        began = time.monotonic()
        state["held_job_refs"] = (jobs.held_job_refs(live), round(time.monotonic() - began, 1))
        began = time.monotonic()
        state["_fold_log"] = (storage._fold_log(live), round(time.monotonic() - began, 1))
        began = time.monotonic()
        try:
            storage.restore(live, backup)
            state["restore"] = "ok"
        except Exception as exc:
            state["restore"] = f"{type(exc).__name__}: {str(exc)[:150]}"
        state["restore_s"] = round(time.monotonic() - began, 1)
    finally:
        locker.execute("ROLLBACK")
        locker.close()
    state["original_in_place"] = _holds_the_original(live)
    assert state["_fold_log"][0] == "busy", state
    assert state["restore"].startswith("StorageRefused"), state
    assert "is reading the database right now" in state["restore"], state
    assert state["original_in_place"], state


def test_a_held_fresh_copy_is_not_called_a_copy_of_a_backup(
        tmp_path, windows_renames, monkeypatch):
    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.2)
    held: dict = {}

    def build_then_a_scanner_opens_it(path):
        EngineDatabase(path).initialize()
        held["handle"] = open(path, "rb")

    try:
        storage.start_fresh(live, build_then_a_scanner_opens_it)
        raised = None
    except Exception as exc:
        raised = exc
    finally:
        if "handle" in held:
            held["handle"].close()
    message = str(raised)
    assert _holds_the_original(live)
    assert f"The prepared file is still at {live.name}.fresh-incoming" in message, message
    assert "copy" not in message.split("(")[0], "start fresh builds its file; it copies nothing"
    # The sentence's own words, not the operating system's: its quoted paths include
    # the name the original was to be kept under, `.reset-backup-*`.
    said = message.split("(")[0] + message.rsplit(")", 1)[-1]
    assert "backup" not in said and "next restore" not in said, message


def _old_drain_wal(db_path) -> bool:
    """main's `drain_wal`, verbatim, to compare `_retire`'s answer."""
    try:
        conn = sqlite3.connect(str(db_path))
    except sqlite3.DatabaseError:
        return False
    try:
        row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        return bool(row) and row[0] == 0
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


def _a_db_killed_mid_write(folder: Path, name: str, *, page_size: int = 4096,
                           touch_page_one: bool = True) -> Path:
    """A WAL database with committed frames never folded, as a hard kill leaves it."""
    build = folder / f"build-{name}"
    build.mkdir()
    src = build / "x.db"
    conn = sqlite3.connect(src, isolation_level=None)
    conn.execute(f"PRAGMA page_size = {page_size}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE t (k INTEGER PRIMARY KEY, v TEXT)")
    conn.executemany("INSERT INTO t (v) VALUES (?)", [("a" * 50,)] * 20)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    if touch_page_one:
        conn.executemany("INSERT INTO t (v) VALUES (?)", [("b" * 500,)] * 200)
    else:
        conn.execute("UPDATE t SET v = ? WHERE k = 1", ("c" * 50,))
    dest = folder / name
    dest.mkdir()
    for suffix in ("", "-wal", "-shm"):
        shutil.copyfile(str(src) + suffix, str(dest / "x.db") + suffix)
    conn.close()
    return dest / "x.db"


def test_drain_wal_answers_retire_as_main_did(tmp_path):
    states = {}
    states["log with frames"] = _a_db_killed_mid_write(tmp_path, "frames")
    nolog = _a_db_killed_mid_write(tmp_path, "nolog")
    for s in ("-wal", "-shm"):
        Path(str(nolog) + s).unlink()
    states["no log"] = nolog
    empty = _a_db_killed_mid_write(tmp_path, "empty")
    Path(str(empty) + "-wal").write_bytes(b"")
    states["empty log"] = empty
    badhdr = _a_db_killed_mid_write(tmp_path, "badwalheader")
    with open(str(badhdr) + "-wal", "r+b") as f:
        f.write(b"\0" * 32)
    states["damaged log header"] = badhdr
    badmain = _a_db_killed_mid_write(tmp_path, "badmain", touch_page_one=False)
    with open(badmain, "r+b") as f:
        f.write(b"\0" * 100)
    states["damaged main, log without page 1"] = badmain
    answers = {}
    for label, path in states.items():
        twin = path.with_name("twin.db")
        for s in ("", "-wal", "-shm"):
            if Path(str(path) + s).exists():
                shutil.copyfile(str(path) + s, str(twin) + s)
        answers[label] = (storage.drain_wal(path), _old_drain_wal(twin))
    busy = _a_db_killed_mid_write(tmp_path, "busy")
    twin = busy.with_name("twin.db")
    for s in ("", "-wal", "-shm"):
        shutil.copyfile(str(busy) + s, str(twin) + s)
    out = []
    for p, fn in ((busy, storage.drain_wal), (twin, _old_drain_wal)):
        reader = sqlite3.connect(p)
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM t").fetchone()
        try:
            out.append(fn(p))
        finally:
            reader.close()
    answers["a reader mid-read"] = tuple(out)
    assert all(new == old for new, old in answers.values()), answers


def test_a_real_log_sqlite_could_not_fold_goes_aside_with_its_file(
        tmp_path, windows_renames):
    """The carry branch with real SQLite, no monkeypatch: a damaged main file whose log
    holds no page 1 and has a page size that is not SQLite's default, so the probe's
    close cannot fold it."""
    killed = _a_db_killed_mid_write(tmp_path, "carry", page_size=8192, touch_page_one=False)
    live = tmp_path / "engine" / "scrapex-engine.db"
    live.parent.mkdir()

    def lay_down() -> bytes:
        for s in ("", "-wal", "-shm"):
            Path(str(live) + s).unlink(missing_ok=True)
            shutil.copyfile(str(killed) + s, str(live) + s)
        with open(live, "r+b") as f:
            f.write(b"\0" * 100)
        return Path(str(live) + "-wal").read_bytes()

    log_before = lay_down()
    folded = storage._fold_log(live)
    wal_after_probe = Path(str(live) + "-wal").exists()
    lay_down()
    result = storage.start_fresh(live, lambda p: EngineDatabase(p).initialize())
    (kept,) = sorted(live.parent.glob(f"{live.stem}.reset-backup-*{live.suffix}"))
    kept_wal = Path(str(kept) + "-wal")
    state = {"_fold_log": folded, "wal_left_after_probe": wal_after_probe,
             "result": result.detail[:80],
             "kept_wal_is_the_log": kept_wal.exists() and kept_wal.read_bytes() == log_before,
             "log_beside_new_copy": Path(str(live) + "-wal").exists()
             and Path(str(live) + "-wal").stat().st_size > 0,
             "new_copy_ok": storage.health(live)["ok"]}
    assert state["kept_wal_is_the_log"] and not state["log_beside_new_copy"], state
    assert state["new_copy_ok"], state


# ---- what the gate's tests pass found (#2041), kept as guards ------------------------
# The copy's own rename is patient, nothing new starts while a hold waits, a dead loop
# is not waited for, and three small branches: no live file, a missing file asked for
# its jobs, a finished thread.

def test_a_scanner_on_the_new_copy_for_a_moment_does_not_fail_the_restore(
        tmp_path, windows_renames, monkeypatch):
    """The copy's own rename is patient too: a scanner opens the file it just saw written,
    held 0.3 s, well inside RENAME_PATIENCE_S. replace`."""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    incoming = live.with_name(live.name + ".restore-incoming")
    held = _a_scanner_opens_the_copy_once_verified(monkeypatch, incoming, 0.3)
    try:
        result = storage.restore(live, backup)
    finally:
        if "timer" in held:
            held["timer"].join()
    assert result.ok and _replaced(live) and not _holds_the_original(live)


def test_while_a_hold_waits_for_a_wave_nothing_new_starts(tmp_path, monkeypatch):
    """`database_held`: "NOTHING NEW STARTS WHILE THIS IS ASKED", and no schedule takes the
    lock the switch holds -- the loop's `continue` while a hold waits for a wave, and
    `_dispatch`'s own hold guard behind it."""
    from scrapex import jobs
    from scrapex.jobs import DatabaseStillHeld

    path = tmp_path / "scrapex-engine.db"
    EngineDatabase(path).initialize()
    monkeypatch.setattr(jobs, "job_capacity", lambda conn: 2)        # a slot is free
    asked: list = []
    stop = threading.Event()
    wave = threading.Thread(target=stop.wait, args=(30,), daemon=True)
    wave.start()

    def start_job(self, ref, admission):
        asked.append(("start", self._hold.is_set()))
        self._running[ref] = wave

    monkeypatch.setattr(JobRunner, "_fire_schedules",
                        lambda self, conn: asked.append(("schedules", self._hold.is_set())))
    monkeypatch.setattr(JobRunner, "_start_job", start_job)
    runner = JobRunner(str(path), lambda: None, path_provider=lambda: str(path))
    runner._running["job-crawling-now"] = wave
    runner.start()
    outcome: dict = {}

    def hold():
        try:
            with runner.database_held(timeout_s=8 * POLL_S):
                outcome["granted"] = True
        except DatabaseStillHeld as exc:
            outcome["refused"] = exc

    holder = threading.Thread(target=hold)
    try:
        holder.start()
        deadline = time.monotonic() + 5
        while not runner._hold.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)
        _a_job_the_warehouse_holds(path, "queued")      # queued while the hold waits
        holder.join(30)
    finally:
        stop.set()
        runner.stop()
    assert "refused" in outcome, outcome
    assert not [what for what in asked if what[1]], asked


def test_a_worker_that_died_holds_nothing_and_does_not_delay_a_restore(
        engine, windows_renames, monkeypatch):
    """A loop that is not running is not waited for. """
    from scrapex import jobs

    _wait_for_a_heartbeat_after(engine.path, "")
    backup = _backup(engine)
    monkeypatch.setattr(jobs, "HOLD_WAIT_S", 2.0)
    engine.app.state.runner.stop()          # the loop is gone; the runner object stays
    assert not engine.app.state.runner.is_alive
    answer = engine.client.post("/api/storage/restore", json={"backup_path": backup})
    assert answer.status_code == 200, answer.json()


def test_a_restore_with_no_live_file_does_not_claim_one_was_kept(
        tmp_path, windows_renames):
    """"""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    for suffix in ("", "-wal", "-shm"):
        Path(str(live) + suffix).unlink(missing_ok=True)
    result = storage.restore(live, backup)
    assert result.ok and storage.health(live)["ok"]
    assert "still on disk" not in result.detail, result.detail
    assert not _replaced(live)


def test_asking_a_missing_file_for_its_jobs_creates_nothing(tmp_path):
    from scrapex import jobs

    missing = tmp_path / "engine" / "scrapex-engine.db"
    missing.parent.mkdir()
    assert jobs.held_job_refs(missing) == []
    assert not missing.exists(), "the question created a file at the live path"


def test_a_finished_job_thread_is_not_a_running_job(tmp_path):
    runner = JobRunner(str(tmp_path / "x.db"), lambda: None)
    finished = threading.Thread(target=lambda: None)
    finished.start()
    finished.join()
    runner._running["job-that-finished"] = finished
    assert runner.running_jobs() == []


def test_a_copy_that_fails_verification_says_nothing_changed_in_the_dialogs_words(
        tmp_path, windows_renames, monkeypatch):
    """The restore dialog adds "Nothing has been changed." unless the engine already said
    "Nothing was changed" (#2035). This refusal said it in other words ("the live
    database was not changed"), so the dialog said it twice."""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    monkeypatch.setattr(storage, "_same_contents", lambda src, dst: False)

    with pytest.raises(storage.StorageRefused) as refused:
        storage.restore(live, backup)

    assert str(refused.value).endswith("Nothing was changed."), str(refused.value)
    assert "not changed" not in str(refused.value), str(refused.value)
    assert _holds_the_original(live) and not _replaced(live)


# ---- the coordinator's last read: three ways a switch could leave his data behind ----

def _a_log_without_its_file(folder: Path) -> tuple[Path, Path]:
    """A hard kill's `-wal`, frames and all, and its `-shm` -- with NO main file beside
    them: the file was moved away after the kill, or a carry of its sidecars was
    interrupted. And a listed backup taken before the log's rows existed."""
    live, backup = _a_warehouse_killed_mid_write(folder)
    live.with_name(live.name + "-shm").write_bytes(b"\0" * 32768)
    live.unlink()
    return live, backup


@pytest.mark.parametrize("switch", ["restore", "start fresh"])
def test_a_log_left_without_its_file_is_not_replayed_into_what_takes_the_name(
        tmp_path, windows_renames, switch):
    """SQLite replays whatever `-wal` sits beside a file into it on the first open. With
    no live main file there was nothing to fold, and the old log stayed where the new
    file landed: the restored copy then opened malformed, or held 400 rows its backup
    never had (coordinator's read of a4594d20, finding 1)."""
    live, backup = _a_log_without_its_file(tmp_path)
    log = live.with_name(live.name + "-wal")
    frames = log.read_bytes()

    if switch == "restore":
        storage.restore(live, backup)
    else:
        storage.start_fresh(live, lambda p: EngineDatabase(p).initialize())

    beside = [p.name for p in (log, live.with_name(live.name + "-shm")) if p.exists()]
    assert not beside, f"the old sidecars stayed beside the new file: {beside}"
    assert _sound(live) and _markers_in(live) == 0
    (aside,) = live.parent.glob(f"{live.stem}.log-without-its-file-*{live.suffix}-wal")
    assert aside.read_bytes() == frames, "the log was not kept aside whole"


@pytest.mark.parametrize("held_s, lands", [(0.15, True), (1.0, False)])
def test_the_live_path_is_never_empty_while_a_held_copy_is_waited_for(
        tmp_path, windows_renames, monkeypatch, held_s, lands):
    """The original was moved aside FIRST, and then the copy was waited for: the live path
    stood empty for up to `RENAME_PATIENCE_S`, and a kill there started him on an empty
    warehouse (finding 2). The copy now proves it can move before the original does."""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    incoming = live.with_name(live.name + ".restore-incoming")
    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.5)
    held = _a_scanner_opens_the_copy_once_verified(monkeypatch, incoming, held_s)
    seen: list[bool] = []
    real_sleep = time.sleep

    def every_wait_looks_at_the_live_path(seconds):
        seen.append(live.exists())
        real_sleep(seconds)

    monkeypatch.setattr(storage.time, "sleep", every_wait_looks_at_the_live_path)
    try:
        if lands:
            storage.restore(live, backup)
        else:
            with pytest.raises(storage.StorageRefused):
                storage.restore(live, backup)
    finally:
        held["timer"].join()
        monkeypatch.setattr(storage.time, "sleep", real_sleep)

    assert seen, "the scanner's handle was never waited for"
    assert all(seen), f"the live path was empty during {seen.count(False)} waits"
    assert _holds_the_original(live) is not lands
    assert _holds_the_original(_replaced(live)[0]) if lands else not _replaced(live)


def _a_switch_that_never_finished(live: Path, kind: str) -> Path:
    """What a switch killed between its last two renames leaves, or one refused twice
    (#2053): the live name empty, the original under its kept name, and the prepared file
    parked as `<that kept name>.switching`. Returns the file to put back."""
    kept = {"restore": f"{live.stem}.replaced-20261201T090000Z{live.suffix}",
            "start fresh": f"{live.stem}.reset-backup-20261201T090000Z{live.suffix}"}
    original = live.with_name(kept["restore" if kind == "nothing was live" else kind])
    parked = original.with_name(original.name + ".switching")
    shutil.copyfile(live, parked)               # stands in for the prepared file
    if kind == "nothing was live":
        live.unlink()
        return parked
    os.replace(live, original)
    return original


KINDS = ["restore", "start fresh", "nothing was live"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_start_creates_no_warehouse_beside_a_switch_that_never_finished(tmp_path, kind):
    """A start creates the warehouse when its file is missing -- and a switch stopped
    between its renames leaves it missing with his data a name away the Restore picker
    does not list. That start began him on an empty warehouse (finding 2). It now refuses
    and names the file to put back: the original, or with none the prepared file."""
    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    put_back = _a_switch_that_never_finished(live, kind)
    registry = DatabaseRegistry(EngineDatabase(live),
                                pointer_file=tmp_path / "databases.json")

    report = registry.ensure_ready(integrity=False)

    assert not live.exists(), "an empty warehouse was created beside his data"
    assert report["ok"] is False and report["created"] == [], report
    (state,) = report["databases"].values()
    assert f"rename {put_back.name} to {live.name}" in state["action"], state


def test_an_old_original_does_not_outrank_the_switch_that_stopped(tmp_path):
    """A restore that FINISHED months ago left its `.replaced-*`; a start fresh stopped
    today left his warehouse at `.reset-backup-*`. Naming the newest `.replaced-*` told
    him to put months-old data live (data-safety re-read of a7771218)."""
    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    stale = live.with_name(f"{live.stem}.replaced-20260601T090000Z{live.suffix}")
    shutil.copyfile(live, stale)
    put_back = _a_switch_that_never_finished(live, "start fresh")

    action = EngineDatabase(live).health(integrity=False).action

    assert f"rename {put_back.name} to {live.name}" in action, action
    assert stale.name not in action, action


def test_an_original_from_a_restore_that_finished_proves_nothing(tmp_path):
    """Kept originals stay after every restore. Beside a file missing for any other
    reason they say nothing about now, so the first start still creates the warehouse."""
    live = tmp_path / "engine" / "scrapex-engine.db"
    live.parent.mkdir()
    for kept in ("replaced", "reset-backup"):
        (live.parent / f"{live.stem}.{kept}-20261101T090000Z{live.suffix}").write_bytes(
            b"an original a finished switch kept")
    registry = DatabaseRegistry(EngineDatabase(live),
                                pointer_file=tmp_path / "databases.json")
    report = registry.ensure_ready(integrity=False)
    assert report["ok"] and report["created"] == ["engine"], report


@pytest.mark.parametrize("switch", ["restore", "start fresh"])
def test_a_second_switch_does_not_fill_the_name_a_stopped_one_emptied(
        tmp_path, windows_renames, switch):
    """After a double refusal the picker is still on screen. Pressing Restore again filled
    the empty live name, said only "Restored from X.", and his warehouse stayed at
    `.replaced-*`, unlisted and never named again (data-safety re-read of a7771218)."""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    put_back = _a_switch_that_never_finished(live, "restore")

    with pytest.raises(storage.StorageRefused) as refused:
        if switch == "restore":
            storage.restore(live, backup)
        else:
            storage.start_fresh(live, lambda p: EngineDatabase(p).initialize())

    assert f"rename {put_back.name} to {live.name}" in str(refused.value)
    assert not live.exists() and _holds_the_original(put_back)


def test_no_connection_makes_a_file_beside_a_switch_that_never_finished(tmp_path):
    """The worker waits now -- and a panel request (Capture, Run) still reached
    `db.connect` with create=True and made a 4 KB file the next start refused without
    naming his (data-safety re-read of a7771218). Nothing creates one there."""
    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    put_back = _a_switch_that_never_finished(live, "restore")

    with pytest.raises(sqlite3.OperationalError, match=f"rename {put_back.name}"):
        dbmod.connect(live)

    assert not live.exists()


def test_without_create_a_file_is_opened_by_its_path_not_a_uri(tmp_path, monkeypatch):
    """A `file:` URI built from a network-share path carries a host, and SQLite refuses
    every URI with one -- so the worker's reconnect failed on every pass for a warehouse
    on a share (data-safety re-read of a7771218)."""
    path = tmp_path / "scrapex-engine.db"
    EngineDatabase(path).initialize()
    real, asked = sqlite3.connect, []

    def connect(database, *args, **kwargs):
        asked.append((str(database), kwargs.get("uri", False)))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    dbmod.connect(path, create=False).close()

    assert asked == [(str(path), False)], asked


def test_the_worker_never_creates_a_warehouse_where_a_switch_left_none(
        tmp_path, windows_renames):
    """A refused switch whose put-back is refused too (#2053) leaves the live path empty
    with the engine running. The worker's next pass reconnected, `sqlite3.connect`
    created a 4 KB file there, and the next start refused it without naming the file that
    held his data (finding 3). The worker now waits for a file instead of making one."""
    path = tmp_path / "scrapex-engine.db"
    EngineDatabase(path).initialize()
    runner = JobRunner(str(path), lambda: None, path_provider=lambda: str(path))
    runner.start()
    try:
        _wait_for_a_heartbeat_after(path, "")
        with runner.database_held(timeout_s=5):
            os.replace(path, path.with_name(f"{path.stem}.replaced-x{path.suffix}"))
        time.sleep(10 * POLL_S)                 # several passes that each reconnect
        assert not path.exists(), "the worker created a file at the live path"
    finally:
        runner.stop()


def test_a_put_back_refused_too_says_where_his_file_is_and_keeps_the_record(
        tmp_path, monkeypatch):
    """#2053's double refusal answered a bare 500 and named nothing. It now says where
    the original is, and keeps the parked file whose name a start reads."""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    real = os.replace

    def replace(src, dst, *args, **kwargs):
        if Path(src).name.endswith(".switching") or (
                Path(dst) == live and ".replaced-" in Path(src).name):
            raise PermissionError(13, SHARING_VIOLATION, os.fspath(src))
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.1)
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(storage.StorageRefused) as refused:
        storage.restore(live, backup)
    monkeypatch.setattr(os, "replace", real)

    (kept,) = _replaced(live)
    assert f"it is still at {kept.name}" in str(refused.value), str(refused.value)
    assert f"rename {kept.name} to {live.name}" in str(refused.value), str(refused.value)
    assert storage.unfinished_switch(live) == kept, "the record a start reads is gone"
    assert _holds_the_original(kept)


def test_when_a_log_cannot_go_back_its_file_already_has(tmp_path, monkeypatch):
    """A put-back refused part-way must not be the main file's: it goes back FIRST,
    because its absence is what a start would fill with an empty warehouse."""
    live, backup = _a_warehouse_with_a_listed_backup(tmp_path)
    _header_gone(live)
    for suffix in ("-wal", "-shm"):
        live.with_name(live.name + suffix).write_bytes(b"\1" * 4096)
    original = live.read_bytes()
    real, moves = os.replace, []

    def replace(src, dst, *args, **kwargs):
        moves.append((Path(src).name, Path(dst).name))
        if (Path(src).name.endswith(".switching")
                or Path(dst) == live.with_name(live.name + "-wal")):
            raise PermissionError(13, SHARING_VIOLATION, os.fspath(src))
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(storage, "RENAME_PATIENCE_S", 0.1)
    # SQLite deletes a log it cannot read when it closes, so "a log nothing could fold"
    # is stated rather than hoped for: it is the case that carries the log aside.
    monkeypatch.setattr(storage, "_fold_log", lambda path: "unreadable")
    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(storage.StorageRefused):
        storage.restore(live, backup)
    monkeypatch.setattr(os, "replace", real)

    assert any(dst.endswith(".db-wal") and ".replaced-" in dst for _src, dst in moves), \
        f"the premise: the log was carried aside with its file -- {moves}"
    assert live.exists() and live.read_bytes() == original, \
        "the main file waited behind a log that could not go back"


def test_of_two_stopped_switches_the_newest_is_named(tmp_path):
    """A `.switching` something held long ago can outlive its switch. The newest stamp
    decides, not the name: `.replaced-` sorts before `.reset-backup-` whatever its date."""
    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    old = live.with_name(f"{live.stem}.reset-backup-20260601T090000Z{live.suffix}.switching")
    shutil.copyfile(live, old)
    put_back = _a_switch_that_never_finished(live, "restore")

    assert storage.unfinished_switch(live) == put_back


def test_starts_preflight_names_a_switch_that_never_finished(tmp_path, monkeypatch):
    """The panel's preflight passed a Missing database as "the engine creates it", so
    Start spawned an engine that refused and exited, and the sentence naming his file
    reached only engine.log -- never the setup card built for it (data-safety re-read of
    a7771218). It blocks now, with the engine's own sentence."""
    from scrapex import native

    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    put_back = _a_switch_that_never_finished(live, "restore")
    registry = DatabaseRegistry(EngineDatabase(live),
                                pointer_file=tmp_path / "databases.json")
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: registry))

    answer = native.startup_check(port=None)

    assert answer["ok"] is False and answer["error"] == "startup_blocked", answer
    assert answer["action"] == "check_storage", answer
    assert f"rename {put_back.name} to {live.name}" in answer["detail"], answer


def test_starts_preflight_still_passes_a_first_start(tmp_path, monkeypatch):
    from scrapex import native

    live = tmp_path / "engine" / "scrapex-engine.db"
    registry = DatabaseRegistry(EngineDatabase(live),
                                pointer_file=tmp_path / "databases.json")
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: registry))

    assert native.startup_check(port=None)["ok"] is True


def test_init_db_makes_no_warehouse_beside_a_switch_that_never_finished(
        tmp_path, monkeypatch, capsys):
    """`init-db` -- the creator the command line's own messages point to -- opened
    through `EngineDatabase`'s connection, not `db.connect`, and made the empty
    warehouse every other door refuses to. Once that file existed nothing read the
    record again, and the next start was Healthy on 0 rows (data-safety re-check of
    340e0a93)."""
    live, _ = _a_warehouse_with_a_listed_backup(tmp_path)
    put_back = _a_switch_that_never_finished(live, "restore")
    registry = DatabaseRegistry(EngineDatabase(live),
                                pointer_file=tmp_path / "databases.json")
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: registry))

    code = cli.main(["init-db"])

    assert code == 1 and not live.exists(), "init-db created a warehouse beside his data"
    assert f"rename {put_back.name} to {live.name}" in capsys.readouterr().err

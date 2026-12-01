"""Spec 17: where the warehouse lives, and keeping it healthy.

Every test redirects POINTER_FILE and works on a temp database. A test that
touched the real pointer would move the machine's actual warehouse.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from scrapex import db as dbmod
from scrapex import settings, storage
from scrapex.databases.domain import EngineDatabase
from scrapex.ingest import ingest_payloads
from tests.test_ingest import make_entry, make_payload, one_row


@pytest.fixture(autouse=True)
def isolated_pointer(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "POINTER_FILE", tmp_path / "location.json")


@pytest.fixture()
def db_path(tmp_path) -> Path:
    path = tmp_path / "home" / "harvest.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    ingest_payloads(conn, make_entry(), [make_payload([one_row()])])
    conn.commit()
    conn.close()
    return path


@pytest.fixture()
def conn(db_path):
    c = dbmod.connect(db_path)
    try:
        yield c
    finally:
        c.close()


# ---- the pointer, and refusing to invent a warehouse -------------------------

def test_without_a_pointer_the_default_location_is_used():
    assert storage.current_location() == dbmod.DEFAULT_DB_PATH


def test_the_pointer_is_written_atomically_and_read_back(tmp_path):
    storage.write_pointer(tmp_path / "elsewhere" / "harvest.db")
    assert storage.read_pointer() == tmp_path / "elsewhere" / "harvest.db"
    assert not (storage.POINTER_FILE.with_suffix(".json.tmp")).exists()


def test_a_recorded_database_that_vanished_is_an_error_not_a_fresh_start(tmp_path):
    """The hazard this guards: a pointer at an unplugged drive would otherwise
    let db.connect mint an empty warehouse, and the next crawl would fork into
    it while five years of history sat unreachable on the disconnected disk."""
    storage.write_pointer(tmp_path / "unplugged" / "harvest.db")
    with pytest.raises(storage.StorageUnavailableError, match="not there"):
        storage.resolve_db_path()


def test_a_missing_default_path_is_a_normal_first_run(tmp_path, monkeypatch):
    """Only a POINTER makes a location 'recorded'. A default that does not exist
    yet must still start cleanly, or a new install cannot begin."""
    monkeypatch.setattr(dbmod, "DEFAULT_DB_PATH", tmp_path / "new" / "harvest.db")
    assert storage.resolve_db_path() == tmp_path / "new" / "harvest.db"


def test_a_corrupt_pointer_falls_back_instead_of_crashing(tmp_path):
    storage.POINTER_FILE.parent.mkdir(parents=True, exist_ok=True)
    storage.POINTER_FILE.write_text("{not json", encoding="utf-8")
    assert storage.read_pointer() is None


# ---- measuring and health ----------------------------------------------------

def test_size_and_health_report_a_real_database(db_path):
    sizes = storage.measure(db_path)
    assert sizes["db_bytes"] > 0 and sizes["total_bytes"] >= sizes["db_bytes"]
    verdict = storage.health(db_path)
    assert verdict["status"] == "healthy" and verdict["ok"] is True


def test_health_names_a_missing_database_without_creating_one(tmp_path):
    absent = tmp_path / "nothing.db"
    assert storage.health(absent)["status"] == "missing"
    assert not absent.exists(), "checking health must never create a database"


def test_health_reports_an_unreadable_file_as_a_word_not_a_crash(tmp_path):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is definitely not a sqlite database" * 20)
    verdict = storage.health(junk)
    assert verdict["ok"] is False and verdict["status"] == "unreadable"


def test_health_refuses_an_empty_sqlite_file(tmp_path):
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    verdict = storage.health(empty)
    assert verdict["ok"] is False and verdict["status"] == "not_scrapex"
    assert "empty" in verdict["detail"].lower()


def test_health_distinguishes_foreign_sqlite_from_a_scrapex_warehouse(tmp_path):
    foreign = tmp_path / "foreign.db"
    conn = sqlite3.connect(str(foreign))
    try:
        conn.execute("CREATE TABLE contacts(name TEXT)")
        conn.commit()
    finally:
        conn.close()
    verdict = storage.health(foreign)
    assert verdict["ok"] is False and verdict["status"] == "not_scrapex"
    assert "not a ScrapeX warehouse" in verdict["detail"]


def test_repair_refuses_a_foreign_sqlite_database(tmp_path):
    foreign = tmp_path / "foreign.db"
    conn = sqlite3.connect(str(foreign))
    conn.execute("CREATE TABLE contacts(name TEXT)")
    conn.execute("INSERT INTO contacts VALUES ('Ada')")
    conn.commit()
    conn.close()

    with pytest.raises(storage.StorageRefused, match="Refusing to repair"):
        storage.repair(foreign)

    check = sqlite3.connect(str(foreign))
    try:
        assert check.execute("SELECT name FROM contacts").fetchall() == [("Ada",)]
    finally:
        check.close()


def test_health_refuses_a_warehouse_older_than_the_baseline_and_says_why(tmp_path):
    """THIS TEST RECORDED A PROMISE AND `R-84` RETIRES IT FOR ONE PERIOD.

    It was `test_health_accepts_a_legacy_v1_scrapex_warehouse_for_migration`, and it
    asserted that a warehouse behind this code is reported as upgradable rather than
    as damaged. That promise held while every version below the head had a migration
    leading upwards. The squash collapsed those migrations into the baseline, so
    before publication there is no path from below it -- «قبل الاصدار لا اريد اراكم
    الكود باختبارات وترحيلات لن تستخدم سوى مرة واحدة وهى لى».

    IT IS NOT DELETED AND IT IS NOT A PERMANENT REFUSAL. `R-84` restores the promise
    at the other end -- «عند نشر الاداة ساريد الحفاظ على كافة الترحيلات» -- so the
    refusal has to SAY that, or the next reader takes it for a capability the squash
    quietly dropped.

    AND THE OLD BODY HAD STOPPED TESTING ITS OWN NAME. It built a database by
    executing `SCHEMA_FILE`, which was a v1 database while the baseline declared 1
    and is a HEAD database now. Measured: it reached `health()` at v16 with an empty
    ledger and no contract marker, and failed as `not_scrapex` -- a third thing,
    neither the promise nor its retirement.
    """
    old = tmp_path / "older.db"
    EngineDatabase(old).initialize()
    conn = sqlite3.connect(str(old))
    try:
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    finally:
        conn.close()

    verdict = storage.health(old)

    assert verdict["ok"] is False
    assert verdict["status"] == "too_old", (
        f"reported {verdict['status']!r}. `incompatible` renders as \"Made by a newer "
        "ScrapeX\" and this file was made by an older one.")
    assert "R-84" in verdict["detail"]
    assert "Nothing has been changed" in verdict["detail"]
    assert "From publication onwards" in verdict["detail"], (
        "the refusal does not say the promise returns, so it reads as a capability "
        "the squash dropped")
    for command in ("scrapex ", "python -m", "init-db"):
        assert command not in verdict["detail"], (
            f"the detail names {command!r}, a command line -- R-81")


def test_health_refuses_a_warehouse_from_a_newer_engine(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA user_version = 999")
        conn.commit()
    finally:
        conn.close()
    verdict = storage.health(db_path)
    assert verdict["ok"] is False and verdict["status"] == "incompatible"
    assert "Update ScrapeX" in verdict["detail"]


# ---- backups -----------------------------------------------------------------

def test_a_backup_is_a_usable_database_not_a_torn_copy(conn, db_path):
    result = storage.backup_now(conn, db_path)
    assert result.ok
    assert storage.health(result.location)["ok"] is True


def test_a_backup_beside_the_database_says_so(conn, db_path):
    """An owner who reads 'backed up' and loses the drive has been misled."""
    assert "does not survive that drive failing" in storage.backup_now(conn, db_path).detail


def test_a_backup_folder_on_another_disk_is_honoured(conn, db_path, tmp_path):
    settings.save(conn, {"backup_folder": str(tmp_path / "elsewhere")})
    result = storage.backup_now(conn, db_path)
    assert str(tmp_path / "elsewhere") in result.location
    assert storage.list_backups(db_path, tmp_path / "elsewhere")


def test_backing_up_nothing_is_refused(conn, tmp_path):
    with pytest.raises(storage.StorageRefused, match="no database"):
        storage.backup_now(conn, tmp_path / "absent.db")


# ---- restore -----------------------------------------------------------------

def test_a_restore_moves_the_current_database_aside_rather_than_overwriting(conn, db_path):
    backup = Path(storage.backup_now(conn, db_path).location)
    conn.close()
    result = storage.restore(db_path, backup)
    assert result.ok and "still on disk as" in result.detail
    displaced = list(db_path.parent.glob("harvest.replaced-*.db"))
    assert displaced, "the database that was replaced must still exist"


def test_an_unhealthy_backup_is_never_put_in_place(db_path, tmp_path):
    # In the backups folder under a name `list_backups` matches, so the list rule
    # lets it through and the health check is what has to refuse it.
    junk = db_path.with_name(
        f"{storage.base_stem(db_path)}.bad-20260904T101010Z.backup.db")
    junk.write_bytes(b"corrupt" * 100)
    with pytest.raises(storage.StorageRefused, match="health check"):
        storage.restore(db_path, junk)
    assert storage.health(db_path)["ok"], "the live database must be untouched"


def test_a_foreign_but_healthy_sqlite_file_is_never_restored(db_path, tmp_path):
    """The health check, tested on a file that gets PAST the list rule.

    `restore` now asks first whether the file is one the product listed, so a
    foreign database dropped anywhere else is refused before health is consulted
    — which would leave this guard passing for the wrong reason. The decoy is
    therefore written into the backups folder under a name `list_backups`
    matches, so the only thing left to refuse it is what this test is named for.
    """
    foreign = db_path.with_name(
        f"{storage.base_stem(db_path)}.decoy-20260904T101010Z.backup.db")
    conn = sqlite3.connect(str(foreign))
    try:
        conn.execute("CREATE TABLE contacts(name TEXT)")
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(storage.StorageRefused, match="health check"):
        storage.restore(db_path, foreign)

    assert storage.health(db_path)["ok"], "the live warehouse must remain in place"
    conn = sqlite3.connect(str(db_path))
    try:
        triggers = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    finally:
        conn.close()
    assert "trg_price_obs_no_update" in triggers


def test_only_a_backup_the_product_listed_can_be_restored(conn, db_path, tmp_path):
    """A healthy backup of THIS warehouse, moved out of the folder, is refused.

    `backup_path` reaches `restore` from the network — the Storage page posts what
    its select holds, and the engine listens on localhost, which any page in the
    browser can reach. Every other guard asks whether the file is a healthy
    ScrapeX warehouse; this is the one that asks whether it is one of ours.
    """
    backup = Path(storage.backup_now(conn, db_path).location)
    conn.close()
    assert storage.health(backup)["ok"], "the decoy has to be a GOOD backup"
    moved = tmp_path / "elsewhere" / backup.name
    moved.parent.mkdir()
    backup.replace(moved)

    with pytest.raises(storage.StorageRefused, match="only a backup it listed"):
        storage.restore(db_path, moved)

    assert storage.health(db_path)["ok"], "the live warehouse must remain in place"
    assert not db_path.with_name(db_path.name + ".restore-incoming").exists(), (
        "refused before anything was copied")


def test_a_refused_restore_says_nothing_about_whether_the_path_exists(db_path, tmp_path):
    """One answer for both, so the refusal is not a way to read the filesystem.

    A caller who can name paths could otherwise map the disk by the difference
    between "no longer at" and "does not pass a health check". Both cases are the
    same sentence now, and it is the sentence that tells a real user what to do.
    """
    real = tmp_path / "real-but-not-listed.db"
    real.write_bytes(b"not a database")
    missing = tmp_path / "no-such-file-at-all.db"

    answers = set()
    for candidate in (real, missing):
        with pytest.raises(storage.StorageRefused) as raised:
            storage.restore(db_path, candidate)
        answers.add(str(raised.value))

    assert len(answers) == 1, f"the refusals differ and can be told apart: {answers}"
    assert "only a backup it listed" in answers.pop()


def test_a_restore_goes_on_with_the_listings_path_never_the_callers(conn, db_path,
                                                                    monkeypatch):
    """A listed copy spelled another way passes the guard, and what reaches the rest of
    `restore` is the path the listing holds, so what was sent steers nothing after it."""
    backup = Path(storage.backup_now(conn, db_path).location)
    conn.close()
    spelled = str(backup.parent / "elsewhere" / os.pardir / backup.name)
    seen = []

    def refusing_health(path, **_):
        seen.append(str(path))
        return {"ok": False, "status": "seen", "detail": "stopped here by the test."}

    monkeypatch.setattr(storage, "health", refusing_health)

    with pytest.raises(storage.StorageRefused, match="health check"):
        storage.restore(db_path, spelled)

    assert seen == [str(backup.resolve())], "the caller's spelling reached the health check"


def test_a_refused_restore_never_asks_the_disk_about_that_path(db_path, tmp_path, monkeypatch):
    """Resolving a path touches whatever it names, so a guard that resolves the caller's
    path first has already acted on it by the time it refuses."""
    unlisted = str(tmp_path / "somewhere" / "not-ours.db")
    asked_of_the_disk = []
    real = os.path.realpath

    def spying(path, *args, **kwargs):
        asked_of_the_disk.append(os.fspath(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os.path, "realpath", spying)

    with pytest.raises(storage.StorageRefused, match="only a backup it listed"):
        storage.restore(db_path, unlisted)

    assert unlisted not in asked_of_the_disk


@pytest.mark.parametrize("asked", [12345, ["a", "list"], "", ".", "a\0b"],
                         ids=["a number", "a list", "empty", "a dot", "a NUL byte"])
def test_a_path_that_is_not_one_gets_the_same_refusal(db_path, asked):
    """JSON can carry anything in `backup_path`. A shape nobody offered is one more thing
    that was not listed, and it answers in the same sentence rather than as a crash."""
    with pytest.raises(storage.StorageRefused, match="only a backup it listed"):
        storage.restore(db_path, asked)


def test_listed_backup_answers_with_the_entry_it_found(tmp_path):
    first = str((tmp_path / "a.backup.db").resolve())
    second = str((tmp_path / "b.backup.db").resolve())
    listing = [{"path": first}, {"path": second}]

    assert str(storage.listed_backup(second, listing)) == second
    assert str(storage.listed_backup(Path(second), listing)) == second
    assert storage.listed_backup(second + ".part", listing) is None, "a longer name matched"
    assert storage.listed_backup(second[:-1], listing) is None, "a shorter name matched"
    assert storage.listed_backup(second, []) is None, "an empty listing offered something"


def test_listed_backup_ignores_case_only_where_the_filesystem_does(tmp_path):
    listed = str((tmp_path / "a.backup.db").resolve())

    found = storage.listed_backup(listed.upper(), [{"path": listed}])

    assert found == (Path(listed) if os.name == "nt" else None)


def test_restore_validates_the_copy_before_moving_the_live_database(conn, db_path,
                                                                    tmp_path, monkeypatch):
    backup = Path(storage.backup_now(conn, db_path).location)
    conn.close()
    real_copy = storage.shutil.copy2

    def corrupt_copy(source, destination):
        real_copy(source, destination)
        Path(destination).write_bytes(b"copy failed partway")

    monkeypatch.setattr(storage.shutil, "copy2", corrupt_copy)
    with pytest.raises(storage.StorageRefused, match="copied backup"):
        storage.restore(db_path, backup)

    assert storage.health(db_path)["ok"], "validation happens before the live switch"
    assert not db_path.with_name(db_path.name + ".restore-incoming").exists()


def test_a_copy_that_stayed_a_valid_warehouse_but_lost_rows_is_refused(conn, db_path,
                                                                      monkeypatch):
    """The other half of the same check, and the half health() cannot answer.

    The test above tears the copy into something that is not SQLite at all, so
    `health(incoming)` refuses it and the byte-identity term never decides. This
    is the copy that passes health: `quick_check` is perfectly happy with a
    warehouse that is intact and EMPTY. Installed, it renames the real database
    aside to `.replaced-<stamp>` and the next publish pushes a thinned warehouse
    to the Sheet — prices missing rather than wrong, which is the harder kind to
    notice.
    """
    backup = Path(storage.backup_now(conn, db_path).location)
    conn.close()
    verdicts = []

    def copy_a_valid_but_empty_warehouse(source, destination):
        """What a copy that silently dropped rows looks like on disk."""
        dest = Path(destination)
        dest.unlink(missing_ok=True)
        fresh = dbmod.connect(dest)
        try:
            dbmod.migrate(fresh)
            fresh.commit()
        finally:
            fresh.close()
        verdicts.append(storage.health(dest))

    monkeypatch.setattr(storage.shutil, "copy2", copy_a_valid_but_empty_warehouse)
    with pytest.raises(storage.StorageRefused, match="copied backup"):
        storage.restore(db_path, backup)

    assert verdicts and verdicts[0]["ok"] is True, (
        "the substitute has to PASS the health check, or the identity half of the "
        f"guard is never the deciding term: {verdicts}")
    live = sqlite3.connect(str(db_path))
    try:
        assert live.execute(
            "SELECT COUNT(*) FROM price_observation").fetchone()[0] > 0
    finally:
        live.close()
    assert not list(db_path.parent.glob("harvest.replaced-*.db")), \
        "the live warehouse was moved aside for a copy that had lost its rows"
    assert not db_path.with_name(db_path.name + ".restore-incoming").exists()


def test_copy_verification_includes_generic_catalogue_tables(db_path, tmp_path):
    source = db_path
    copied = tmp_path / "copied.db"
    source_conn = dbmod.connect(source)
    try:
        source_conn.execute(
            "INSERT INTO source_site (source_key, source_name, base_url) VALUES (?,?,?)",
            ("example_site", "Example", "https://example.com/"),
        )
        source_conn.commit()
        destination_conn = sqlite3.connect(str(copied))
        try:
            source_conn.backup(destination_conn)
        finally:
            destination_conn.close()
    finally:
        source_conn.close()

    assert storage._same_contents(source, copied) is True
    copied_conn = sqlite3.connect(str(copied))
    try:
        copied_conn.execute("DELETE FROM source_site")
        copied_conn.commit()
    finally:
        copied_conn.close()
    assert storage._same_contents(source, copied) is False


# ---- maintenance -------------------------------------------------------------

def test_compacting_keeps_every_row(conn, db_path):
    before = conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0]
    storage.compact(conn, db_path)
    after = conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0]
    assert after == before > 0


def test_repair_on_a_healthy_database_says_it_was_already_healthy(db_path):
    assert "already healthy" in storage.repair(db_path).detail


def test_repair_refuses_to_claim_it_fixed_real_damage(tmp_path, monkeypatch):
    """An index rebuild cannot recover damaged pages, and must not imply it did."""
    monkeypatch.setattr(storage, "health", lambda p: {
        "ok": False, "status": "damaged", "problems": ["page 4 is broken"], "detail": "x"})
    path = tmp_path / "h.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    conn.commit()
    conn.close()
    result = storage.repair(path)
    assert result.ok is False and "Restore from a backup" in result.detail


def test_export_puts_a_consistent_copy_where_asked(conn, db_path, tmp_path):
    result = storage.export_database(conn, db_path, tmp_path / "usb")
    assert result.ok and storage.health(result.location)["ok"]


# ---- moving the warehouse ----------------------------------------------------

def test_a_move_never_overwrites_a_database_already_there(db_path, tmp_path):
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "harvest.db").write_bytes(b"someone else's data")
    check = storage.check_move(db_path, occupied)
    assert check.ok is False and "will not overwrite" in check.reason


def test_a_move_refuses_a_folder_it_cannot_write_to(db_path, tmp_path, monkeypatch):
    def refuse(*_a, **_k):
        raise OSError("permission denied")
    monkeypatch.setattr(Path, "write_bytes", refuse)
    check = storage.check_move(db_path, tmp_path / "locked")
    assert check.ok is False and "cannot write" in check.reason


def test_a_move_without_room_says_both_figures(db_path, tmp_path, monkeypatch):
    target = tmp_path / "small"
    monkeypatch.setattr(storage.shutil, "disk_usage",
                        lambda folder: SimpleNamespace(total=10, used=0, free=10))
    needed = int(storage._size(db_path) * storage.FREE_SPACE_MARGIN)
    check = storage.check_move(db_path, target)
    assert check.ok is False
    assert check.reason == (f"{target} has 10 bytes free but the move needs about "
                            f"{needed:,}."), check.reason


def test_a_move_to_a_drive_that_cannot_be_asked_says_so_in_words(db_path, tmp_path,
                                                                 monkeypatch):
    """`free_space` answers 0 when the disk cannot be asked, and this refusal printed it
    as "has 0 bytes free" (#2057). Still refused -- nobody can say the copy fits."""
    def disk_usage(folder):
        raise PermissionError(13, "Permission denied")

    target = tmp_path / "unasked"
    monkeypatch.setattr(storage.shutil, "disk_usage", disk_usage)
    check = storage.check_move(db_path, target)
    assert check.ok is False
    assert "bytes free" not in check.reason, "a figure nobody measured was printed"
    assert (f"could not read how much space is free in {target} (Permission denied)"
            in check.reason), check.reason
    assert "the move needs about" in check.reason, check.reason


def test_a_move_warns_about_a_removable_drive_but_still_allows_it(db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "drive_kind", lambda p: "removable")
    check = storage.check_move(db_path, tmp_path / "usb")
    assert check.ok is True
    assert "removable drive" in check.warning and "crawl in progress will fail" in check.warning


def test_moving_carries_every_observation_and_leaves_the_original_on_disk(conn, db_path, tmp_path):
    before = conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0]
    conn.close()

    result = storage.migrate_location(db_path, tmp_path / "newhome")
    assert result.ok

    moved = tmp_path / "newhome" / "harvest.db"
    assert storage.read_pointer() == moved, "the pointer is the commit point"
    check = dbmod.connect(moved)
    try:
        assert check.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == before
    finally:
        check.close()
    assert list(db_path.parent.glob("harvest.moved-*.db")), "the original is kept, not deleted"


def test_a_failed_copy_leaves_the_database_exactly_where_it_was(conn, db_path, tmp_path, monkeypatch):
    """Everything before the pointer write must be undone by deleting a file we
    created — the warehouse never stops being at the old path."""
    conn.close()

    # sqlite3.Connection is immutable, so the failure is injected by arming a
    # dying connect() only AFTER the rollback backup has been taken for real —
    # otherwise the move aborts one step earlier and this proves nothing about
    # the copy step it is meant to cover.
    armed = []
    real_connect = sqlite3.connect
    real_backup_database = storage.backup_database

    class DyingConnection:
        """A real connection whose online backup fails partway, as a full disk
        or a drive pulled mid-write would."""

        def __init__(self, real):
            self._real = real

        def backup(self, *_a, **_k):
            raise sqlite3.OperationalError("disk gave up")

        def __enter__(self):
            return self._real.__enter__()

        def __exit__(self, *exc):
            return self._real.__exit__(*exc)

        def __getattr__(self, name):
            return getattr(self._real, name)

    def take_backup_then_arm(*a, **k):
        made = real_backup_database(*a, **k)
        armed.append(True)
        return made

    monkeypatch.setattr(storage, "backup_database", take_backup_then_arm)
    monkeypatch.setattr(storage.sqlite3, "connect", lambda *a, **k: (
        DyingConnection(real_connect(*a, **k)) if armed else real_connect(*a, **k)))

    with pytest.raises(sqlite3.OperationalError):
        storage.migrate_location(db_path, tmp_path / "newhome")

    monkeypatch.setattr(storage.sqlite3, "connect", real_connect)
    assert db_path.exists() and storage.health(db_path)["ok"]
    assert storage.read_pointer() is None, "nothing committed, so nothing points away"
    assert not (tmp_path / "newhome" / "harvest.db.incoming").exists()


def test_a_copy_that_does_not_match_is_refused_before_the_switch(conn, db_path, tmp_path, monkeypatch):
    conn.close()
    monkeypatch.setattr(storage, "_same_contents", lambda a, b: False)
    with pytest.raises(storage.StorageRefused, match="did not match"):
        storage.migrate_location(db_path, tmp_path / "newhome")
    assert storage.read_pointer() is None
    assert db_path.exists()


# ---- the status the interface renders ----------------------------------------

def test_status_carries_everything_a_screen_needs(conn, db_path):
    status = storage.storage_status(conn, db_path)
    for key in ("path", "folder", "sizes", "health", "backups", "backup_folder",
                "drive_kind", "ready", "blocker"):
        assert key in status, f"storage_status is missing {key}"
    assert status["ready"] is True and status["blocker"] == ""


# ---- spec 17/18: open a folder, and warn before the disk becomes the problem --

def test_opening_a_folder_refuses_a_path_that_is_not_one(tmp_path):
    """Narrow on purpose: it opens a DIRECTORY, never a file, so this can never
    become a way to launch whatever happens to be sitting in it."""
    with pytest.raises(storage.StorageRefused, match="no folder"):
        storage.open_folder(tmp_path / "not-there")


def test_opening_a_folder_reports_where_it_went(db_path, monkeypatch):
    opened = []
    monkeypatch.setattr(storage.os, "startfile", lambda p: opened.append(p),
                        raising=False)
    monkeypatch.setattr(storage.sys, "platform", "linux")
    monkeypatch.setattr("subprocess.run", lambda *a, **k: opened.append(a[0][-1]))
    result = storage.open_folder(db_path.parent)
    assert result.ok and str(db_path.parent) in result.detail
    assert opened, "nothing was actually asked to open"


def test_a_disk_with_no_room_for_a_second_copy_is_warned_about(db_path, monkeypatch):
    """Spec 18. Said beside the number it is about, rather than discovered when a
    compaction refuses to start."""
    monkeypatch.setattr(storage, "free_space", lambda folder: 10)
    warning = storage.space_warning(db_path)
    assert "free" in warning and "second copy" in warning


def test_a_healthy_amount_of_space_says_nothing(db_path, monkeypatch):
    monkeypatch.setattr(storage, "free_space", lambda folder: 10**12)
    assert storage.space_warning(db_path) == ""


def test_the_warning_reaches_the_status_the_page_renders(conn, db_path, monkeypatch):
    monkeypatch.setattr(storage, "free_space", lambda folder: 10)
    assert storage.storage_status(conn, db_path)["space_warning"]


# ---- start fresh: the owner's reset, which must never actually delete --------

def _fresh_marketlens(path):
    from scrapex.databases.domain import EngineDatabase
    EngineDatabase(path).initialize()


def test_start_fresh_seals_the_full_database_aside_and_installs_an_empty_one(db_path):
    before = sqlite3.connect(db_path)
    had = before.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0]
    before.close()
    assert had > 0, "the fixture lost its seed row; the test would prove nothing"

    result = storage.start_fresh(db_path, _fresh_marketlens)

    assert result.ok
    live = sqlite3.connect(db_path)
    assert live.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == 0
    live.close()
    sealed = list(db_path.parent.glob("harvest.reset-backup-*.db"))
    assert len(sealed) == 1, "the old database is not on disk — that is a delete"
    kept = sqlite3.connect(sealed[0])
    assert kept.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == had
    kept.close()


def test_the_sealed_reset_file_appears_in_the_restore_picker(db_path):
    """Undo must be the same one click as any restore. list_backups globs
    `stem.*backup*`, so the reset file's NAME is the mechanism — this pins it."""
    storage.start_fresh(db_path, _fresh_marketlens)

    names = [b["name"] for b in storage.list_backups(db_path)]
    assert any(n.startswith("harvest.reset-backup-") for n in names), names


def test_a_failed_fresh_build_leaves_the_live_database_untouched(db_path):
    def broken(path):
        raise RuntimeError("migration stream exploded")

    with pytest.raises(RuntimeError):
        storage.start_fresh(db_path, broken)

    live = sqlite3.connect(db_path)
    assert live.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] > 0
    live.close()
    assert not list(db_path.parent.glob("*.fresh-incoming")), "debris left behind"


def test_a_fresh_file_that_fails_health_is_refused_before_the_switch(db_path):
    def not_a_warehouse(path):
        Path(path).write_bytes(b"not sqlite at all")

    with pytest.raises(storage.StorageRefused):
        storage.start_fresh(db_path, not_a_warehouse)

    live = sqlite3.connect(db_path)
    assert live.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] > 0
    live.close()


# ---- wipe-source: a delete that is not committed did not happen --------------

def test_a_wipe_that_reports_success_has_committed_the_delete(conn, db_path):
    """`wipe_source` opens its own BEGIN IMMEDIATE, so it owes its own commit.

    Asked on the caller's connection, the rows look gone either way. The panel
    happens to commit again after calling it, so its own surface survives the
    mistake; the CLI closes the connection in a `finally` and sqlite3 discards
    an open transaction, which turns this into `ok=True, rows=N` over a database
    that lost nothing. That is the worst shape: the recrawl that follows then
    merges the old USD-converted observations with the new local-price ones on
    the same offers — the fictional price jump this function exists to prevent.
    A FRESH connection is the only witness that the rows actually went.
    """
    assert conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] > 0, \
        "the fixture lost its seed row; the test would prove nothing"

    result = storage.wipe_source(conn, db_path, "ELSEWEDYSHOP")

    assert result.ok and result.rows > 0
    witness = sqlite3.connect(str(db_path))
    try:
        remaining = witness.execute(
            "SELECT COUNT(*) FROM price_observation").fetchone()[0]
    finally:
        witness.close()
    assert remaining == 0, (
        "the wipe reported success with its transaction still open — a caller "
        "that closes rather than commits loses the whole delete silently")

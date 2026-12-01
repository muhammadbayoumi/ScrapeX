"""An upgrade asks for room for its backup before it copies anything (#2039).

The owner's ruling of 2026-11-28 is that a database only behind this build is upgraded
without his press. What must stay true when it is automatic: a backup first, named; free
space checked first; a failure that leaves the original in place and says why. The
backup is a whole copy beside the file -- 2.5 GB of his warehouse -- and a disk that
filled half-way through failed only after minutes of copying, in SQLite's own words.
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from scrapex import db as dbmod
from scrapex import native, storage
from scrapex.databases import DatabaseRegistry
from scrapex.databases.domain import EngineDatabase
from scrapex.dbupgrade import upgrade_what_is_only_behind


@pytest.fixture()
def behind(tmp_path, monkeypatch):
    """A real warehouse made by the stream with its newest migration held back, then the
    newest migration on disk: a database only behind this build."""
    real = sorted(dbmod.MIGRATIONS_DIR.glob("*.sql"))
    assert real, "the stream has no migration above the baseline to hold back"
    held_back = tmp_path / "migrations-held-back"
    held_back.mkdir()
    for file in real[:-1]:
        shutil.copy2(file, held_back / file.name)
    path = tmp_path / "engine" / "scrapex-engine.db"
    with monkeypatch.context() as scoped:
        scoped.setattr(dbmod, "MIGRATIONS_DIR", held_back)
        EngineDatabase(path).initialize()
    registry = DatabaseRegistry(EngineDatabase(path), pointer_file=tmp_path / "databases.json")
    assert registry.engine.health(integrity=False).status == "Needs upgrade"
    return registry


def _version(path) -> int:
    probe = sqlite3.connect(path)
    try:
        return int(probe.execute("PRAGMA user_version").fetchone()[0])
    finally:
        probe.close()


def _room(monkeypatch, path, free: int) -> None:
    """`free` bytes on the drive holding `path` -- and only that drive: the copy is
    written beside the database, so a question asked of any other folder is a bug.
    Answered at the operating system's own door, so the check is tested whatever
    `storage` function reads it."""
    def disk_usage(folder):
        assert Path(folder) == path.parent, f"asked about {folder}, not {path.parent}"
        return SimpleNamespace(total=free, used=0, free=free)

    monkeypatch.setattr(shutil, "disk_usage", disk_usage)


def _a_drive_that_cannot_be_asked(monkeypatch, path) -> None:
    """The drive refuses the question itself -- a folder this account may not read, a
    removable drive pulled out. `PermissionError(13, ...)` reads the same on every
    platform, so the reason the sentence carries is known."""
    def disk_usage(folder):
        assert Path(folder) == path.parent, f"asked about {folder}, not {path.parent}"
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(shutil, "disk_usage", disk_usage)


def _too_little_room(monkeypatch, path) -> None:
    _room(monkeypatch, path, int(path.stat().st_size * storage.FREE_SPACE_MARGIN) - 1)


def _a_warehouse_of(monkeypatch, path, size: int) -> None:
    """The warehouse's size as the check reads it. Safe in a refusal: nothing is copied."""
    real = storage._size
    monkeypatch.setattr(storage, "_size", lambda p: size if Path(p) == path else real(p))


def test_too_little_room_refuses_before_any_copy_and_says_how_much(behind, monkeypatch):
    path = behind.engine.path
    before = _version(path)
    _too_little_room(monkeypatch, path)

    _report, outcome = upgrade_what_is_only_behind(behind, behind.ensure_ready())

    assert outcome.refused, "an upgrade with no room for its backup went ahead"
    assert "MB free" in outcome.refused and "needs about" in outcome.refused, outcome.refused
    assert str(path.parent) in outcome.refused, "the refusal must say which drive"
    assert not list(path.parent.glob("*pre-upgrade*")), "a copy was started anyway"
    assert _version(path) == before, "the database was migrated without its backup"
    assert outcome.backups == ()


def test_the_refusal_names_both_figures_in_the_database_pages_unit(behind, monkeypatch):
    """His 2.5 GB warehouse on a drive with 1.2 GB free. The figures are megabytes of
    1,048,576 bytes to one decimal, as the Database page prints the size rows beside
    this sentence (`fmtMegabytes`), each in its own place in the sentence."""
    path = behind.engine.path
    _a_warehouse_of(monkeypatch, path, 2_500 * 1_048_576)       # the copy: 3,000 MB
    _room(monkeypatch, path, 1_200 * 1_048_576)

    _report, outcome = upgrade_what_is_only_behind(behind, behind.ensure_ready())

    assert "has 1200.0 MB free and" in outcome.refused, outcome.refused
    assert "needs about 3000.0 MB, so" in outcome.refused, outcome.refused


def test_a_byte_short_never_reads_as_enough_room(behind, monkeypatch):
    """One byte short of the copy printed both figures as "3.2 GB" when they were
    rounded alike. Free rounds down and need rounds up, so they cannot meet."""
    path = behind.engine.path
    size = 2_560 * 1_048_576
    need = int(size * storage.FREE_SPACE_MARGIN)                 # 3,072 MB exactly
    _a_warehouse_of(monkeypatch, path, size)
    _room(monkeypatch, path, need - 1)

    _report, outcome = upgrade_what_is_only_behind(behind, behind.ensure_ready())

    assert "has 3071.9 MB free and" in outcome.refused, outcome.refused
    assert "needs about 3072.0 MB, so" in outcome.refused, outcome.refused


def test_a_byte_short_need_rounds_up_even_off_a_half_megabyte(behind, monkeypatch):
    """The test above cannot tell the roundings apart: a need that is a multiple of
    524,288 bytes reads the same rounded down, to nearest or up (#2057). Here the need
    is 3,000,000,000 bytes -- 28,610.2 tenths of a MB -- so rounding it down or to
    nearest prints "2861.0", the free figure, and the sentence reads as enough room."""
    path = behind.engine.path
    size = 2_500_000_000
    need = int(size * storage.FREE_SPACE_MARGIN)
    assert need == 3_000_000_000 and need % 524_288, "the need must sit off a half-MB"
    _a_warehouse_of(monkeypatch, path, size)
    _room(monkeypatch, path, need - 1)

    _report, outcome = upgrade_what_is_only_behind(behind, behind.ensure_ready())

    assert "has 2861.0 MB free and" in outcome.refused, outcome.refused
    assert "needs about 2861.1 MB, so" in outcome.refused, outcome.refused


def test_a_drive_that_cannot_be_asked_is_said_in_words_not_as_no_space(behind, monkeypatch):
    """`free_space` answers 0 when the disk cannot be asked, and the refusal printed it:
    "has 0.0 MB free" about a drive nobody measured (#2057). Refusing stays right -- no
    room anyone can count on -- but the sentence says what happened, and why."""
    path = behind.engine.path
    before = _version(path)
    _a_warehouse_of(monkeypatch, path, 2_560 * 1_048_576)        # the copy: 3,072 MB
    _a_drive_that_cannot_be_asked(monkeypatch, path)

    _report, outcome = upgrade_what_is_only_behind(behind, behind.ensure_ready())

    assert outcome.refused, "an upgrade went ahead on a drive nobody could measure"
    assert "MB free" not in outcome.refused, "a figure nobody measured was printed"
    assert (f"could not read how much space is free in {path.parent} (Permission denied)"
            in outcome.refused), outcome.refused
    assert "needs about 3072.0 MB, so" in outcome.refused, "the need is still known"
    assert "Free some space" not in outcome.refused, "freeing space is not the remedy"
    assert not list(path.parent.glob("*pre-upgrade*")), "a copy was started anyway"
    assert _version(path) == before and outcome.backups == ()


def test_nothing_to_copy_is_not_refused_for_a_drive_that_cannot_be_asked(behind, monkeypatch):
    """A file `stat` cannot size counts as nothing to copy, so the copy -- not the space
    check -- is what speaks for it. An unreadable drive must not change that."""
    path = behind.engine.path
    _a_warehouse_of(monkeypatch, path, 0)
    _a_drive_that_cannot_be_asked(monkeypatch, path)

    _report, outcome = upgrade_what_is_only_behind(behind, behind.ensure_ready())

    assert "space" not in (outcome.refused or ""), outcome.refused


def test_room_for_the_copy_lets_it_upgrade_behind_a_named_backup(behind, monkeypatch):
    path = behind.engine.path
    _room(monkeypatch, path, int(path.stat().st_size * storage.FREE_SPACE_MARGIN))

    _report, outcome = upgrade_what_is_only_behind(behind, behind.ensure_ready())

    assert not outcome.refused, outcome.refused
    assert outcome.upgraded
    assert _version(path) == behind.engine.latest_schema_version
    (kind, made), = outcome.backups
    assert "pre-upgrade" in made


def test_the_helper_says_the_refusal_in_words(behind, monkeypatch):
    """The door the panel reaches with no engine running: the host's UPGRADE_DATABASE."""
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: behind))
    _too_little_room(monkeypatch, behind.engine.path)

    answer = native.upgrade_database()

    assert answer["ok"] is False
    assert answer["error"] == "database_upgrade_failed"
    assert "MB free" in answer["detail"], answer

"""Where the warehouse lives, and how it is kept healthy (spec section 17).

Two ideas carry this module.

**The pointer is the commit point.** The database's location is recorded in one
small JSON file. Moving the warehouse never renames the live file first: the copy
is made and verified while the original stays live, and the move commits by
atomically rewriting the pointer. Before that write the old path is authoritative;
after it the new one is. There is no instant where neither is.

Since the databases were split there are TWO records of that location — this
pointer and `databases.json`, which is the one the engine reads at startup — so
the commit point is `commit_live_database`, which writes both. Writing only the
pointer leaves the engine opening yesterday's file after the next restart; that
is what `write_pointer` alone does, and it is why nothing outside this module
should call it.

**A missing database is an error, not an invitation.** `db.connect` creates what
it does not find, which is right for a first run and catastrophic for a fifth
year: a pointer aimed at an unplugged drive would silently mint an empty
warehouse and the next crawl would fork into it. `resolve_db_path` therefore
refuses when a *recorded* location has gone missing, and says which path and why.

Nothing here deletes a database. Backups, the moved-aside original and sealed
archives are all left on disk for the owner to remove themselves.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path

from . import db as dbmod
from . import settings
from .archive import backup_database
from .databases.registry import DATABASE_ROOT
from .settings import RunResult

# The pointer lives next to the default database, never inside it: it must be
# readable when the database itself is unreachable.
POINTER_FILE = Path(
    os.environ.get("SCRAPEX_LOCATION_FILE", str(DATABASE_ROOT / "location.json"))
)

# A move needs room for the copy plus headroom for the WAL and normal growth.
FREE_SPACE_MARGIN = 1.2

# HOW LONG A REFUSED RENAME IS RETRIED (#2035). A virus scanner or the search indexer
# opens a file for a moment after it changes, and Windows refuses to rename a file
# anyone holds. A handle that stays longer than this belongs to a program that has the
# database open, and that is said rather than waited out.
RENAME_PATIENCE_S = 3.0

# Windows drive types (winbase.h). Used only to warn, never to refuse.
_DRIVE_REMOVABLE, _DRIVE_REMOTE = 2, 4

# A readable SQLite file is not necessarily a ScrapeX warehouse. These objects
# are the smallest durable identity shared by the original schema and every
# migration since: accepting a foreign SQLite file during restore would move the
# real warehouse aside and put unrelated data in its place.
_WAREHOUSE_TABLES = frozenset({
    "source_site", "source_product", "source_variant", "source_offer",
    "price_observation", "crawl_run", "raw_snapshot",
})
_WAREHOUSE_TRIGGERS = frozenset({
    "trg_price_obs_no_update", "trg_price_obs_no_delete",
})


class StorageUnavailableError(RuntimeError):
    """The recorded database location cannot be reached right now.

    Deliberately distinct from "no database yet": the caller must not treat this
    as a first run and create a new one.
    """


class StorageRefused(RuntimeError):
    """A pre-flight check refused the operation. Carries the owner-facing reason."""


# ---- where the database is ---------------------------------------------------

def read_pointer() -> Path | None:
    try:
        data = json.loads(POINTER_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    recorded = str(data.get("db_path") or "").strip()
    return Path(recorded) if recorded else None


def write_pointer(db_path: Path | str) -> None:
    """Point at a database. Written atomically — a torn pointer is a lost warehouse."""
    POINTER_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = POINTER_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"db_path": str(Path(db_path)), "at": settings.utc_now()},
                              indent=2), encoding="utf-8")
    os.replace(tmp, POINTER_FILE)


def clear_pointer() -> None:
    POINTER_FILE.unlink(missing_ok=True)


def commit_live_database(db_path: Path | str, *, previous: Path | str | None = None) -> None:
    """Make `db_path` the live warehouse — in BOTH records, or in neither.

    Two files answer "where is the warehouse": this module's pointer
    (location.json), and the database registry (databases.json) the engine
    actually reads at startup. Every operation that RELOCATES the warehouse —
    move, compact, undo-compaction — used to write only the pointer and leave
    the registry to its CALLER. Two web routes then did that reconciliation with
    the same eight lines copy-pasted between them, and `undo_compaction`, which
    is written and tested and simply has no route yet, did not do it at all: the
    day a button is wired to it the pointer would move, the registry would not,
    and the next engine start would open the pre-compaction file with nothing
    anywhere saying why.

    So the reconciliation lives at the commit point, not at the call site. The
    registry import is local on purpose: `databases/` is the newer layer and
    imports downward to here, so an eager import would close a cycle.

    `previous` is the path being superseded, and the registry follows ONLY if it
    is currently pointing there. That is not defensiveness, it is the actual
    rule: this function relocates THE LIVE WAREHOUSE, so a registry aimed at
    some other database is not stale, it is a different database and must not be
    dragged along. It also makes the function safe by construction rather than
    by the caller's care — without it, any test that compacts a temporary
    database would repoint the owner's real registry at a file under /tmp.
    """
    write_pointer(db_path)
    _point_registry_at(Path(db_path), Path(previous) if previous else None)


def _point_registry_at(db_path: Path, previous: Path | None) -> None:
    """Follow the warehouse in databases.json, when it was following it before.

    A legacy `--db` session has no registry, and that is not a failure: there
    the pointer IS the whole truth. A registry that cannot be READ is left alone
    rather than rebuilt from a guess — it names the General database too, and
    inventing that path is precisely how one would be lost.
    """
    from .databases.domain import EngineDatabase
    from .databases.registry import REGISTRY_FILE, DatabaseRegistry

    # Passed explicitly, never left to the default: `read`'s default argument is
    # bound at definition time, so a process that redirects REGISTRY_FILE — a
    # test, a --registry session — would have had this function reading the real
    # one on the owner's disk while every other part of the run used the
    # redirected one. The `previous` guard below is what stopped that being a
    # rewrite rather than merely a read.
    if previous is None or not Path(REGISTRY_FILE).is_file():
        return
    try:
        registry = DatabaseRegistry.read(REGISTRY_FILE)
    except Exception:
        return
    if registry.engine.path.resolve() != previous.resolve():
        return                      # a different warehouse: not ours to move
    if registry.engine.path.resolve() == db_path.resolve():
        return
    DatabaseRegistry(EngineDatabase(db_path), registry.pointer_file).write()


def current_location() -> Path:
    """The database path in force: pointer, then SCRAPEX_DB_PATH, then default."""
    return read_pointer() or dbmod.DEFAULT_DB_PATH


# ---- sealing: a superseded database says so from the inside ------------------

SEALED_KEY = "sealed_at"
SEALED_REASON_KEY = "sealed_reason"


def mark_sealed(db_path: Path | str, reason: str, successor: Path | str = "") -> bool:
    """Record inside a database that it has been superseded.

    Renaming the predecessor is not enough, and on Windows usually does not even
    happen: an open handle blocks the rename, so a compacted-away database keeps
    the name `harvest.db` — which is the DEFAULT path. Lose the pointer and the
    fallback would then open the pre-compaction archive as live, and the next
    crawl would append into it. The mark travels inside the file, so the guard
    works no matter what the file ends up being called.
    """
    try:
        conn = sqlite3.connect(str(db_path))
    except sqlite3.DatabaseError:
        return False
    try:
        with conn:
            conn.execute(
                "INSERT INTO scrapex_meta (key, value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (SEALED_KEY, settings.utc_now()))
            conn.execute(
                "INSERT INTO scrapex_meta (key, value) VALUES (?,?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (SEALED_REASON_KEY, f"{reason} -> {successor}" if successor else reason))
        return True
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


def unseal(db_path: Path | str) -> None:
    """Make a sealed database live again (the undo path)."""
    try:
        conn = sqlite3.connect(str(db_path))
    except sqlite3.DatabaseError:
        return
    try:
        with conn:
            conn.execute("DELETE FROM scrapex_meta WHERE key IN (?,?)",
                         (SEALED_KEY, SEALED_REASON_KEY))
    except sqlite3.DatabaseError:
        pass
    finally:
        conn.close()


def sealed_at(db_path: Path | str) -> str:
    if not Path(db_path).exists():
        return ""
    try:
        conn = sqlite3.connect(str(db_path))
    except sqlite3.DatabaseError:
        return ""
    try:
        row = conn.execute("SELECT value FROM scrapex_meta WHERE key = ?",
                           (SEALED_KEY,)).fetchone()
        return row[0] if row else ""
    except sqlite3.DatabaseError:
        return ""
    finally:
        conn.close()


def resolve_db_path() -> Path:
    """The path to open, refusing to invent or resurrect the wrong warehouse.

    Two distinct hazards, two guards:
    - A RECORDED location that vanished is an error, not a first run.
    - The fallback path may hold a database that a move or compaction superseded.
      Opening it silently would hide every observation gathered since, and the
      next crawl would fork into the archive.

    A default path that simply does not exist yet is a normal first run.
    """
    pointed = read_pointer()
    if pointed is not None:
        if pointed.exists():
            return pointed
        raise StorageUnavailableError(
            f"The database recorded at {pointed} is not there. If it is on a drive "
            "that is unplugged, reconnect it; ScrapeX will not start an empty "
            "warehouse in its place."
        )
    fallback = dbmod.DEFAULT_DB_PATH
    when = sealed_at(fallback)
    if when:
        raise StorageUnavailableError(
            f"The database at {fallback} was superseded on {when} and is kept only "
            "as an archive. ScrapeX will not open it as the live warehouse, because "
            "everything gathered since would be invisible and the next crawl would "
            "write into the archive. Point ScrapeX at the current database, or "
            "restore this one deliberately from Settings - Storage."
        )
    if not fallback.exists():
        # Nothing at the default path, but a sealed sibling means this machine
        # HAS a warehouse — it moved. Starting an empty one here would leave the
        # real history sitting somewhere the owner is never told about.
        why, went_to = _successor_recorded_nearby(fallback)
        if went_to:
            # A compaction and a move leave the same absence behind and mean two
            # different things. Saying "moved" for a compaction sends the owner
            # looking for a decision they never made.
            became = ("was superseded by a compacted database at" if why == "sealed"
                      else "was moved to")
            raise StorageUnavailableError(
                f"There is no database at {fallback}, but this machine's warehouse "
                f"{became} {went_to}. ScrapeX will not start an empty one in "
                "its place. Reconnect that location, or point ScrapeX at it."
            )
    return fallback


def _successor_recorded_nearby(fallback: Path) -> tuple[str, str]:
    """(why, where) a retired sibling says the warehouse went, if one is there.

    The REASON is returned, not discarded. `mark_sealed` stores it as
    "{reason} -> {successor}" and there are two that reach here: `moved`, a
    deliberate relocation the owner asked for, and `sealed`, a compaction that
    replaced this file with a smaller successor. Reading only the target made
    both of them read as "was moved to", so a compacted-away warehouse told the
    owner something that had not happened — and a compaction genuinely is not a
    move.
    """
    folder = fallback.parent
    if not folder.is_dir():
        return "", ""
    for candidate in sorted(folder.glob(f"{base_stem(fallback)}.*-*{fallback.suffix}"),
                            reverse=True):
        if not sealed_at(candidate):
            continue
        try:
            conn = sqlite3.connect(str(candidate))
        except sqlite3.DatabaseError:
            continue
        try:
            row = conn.execute("SELECT value FROM scrapex_meta WHERE key = ?",
                               (SEALED_REASON_KEY,)).fetchone()
        except sqlite3.DatabaseError:
            row = None
        finally:
            conn.close()
        if row and " -> " in row[0]:
            reason, target = row[0].split(" -> ", 1)
            return reason.strip(), target
    return "", ""


# ---- measuring and checking --------------------------------------------------

def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def measure(db_path: Path | str, backups_in: Path | None = None) -> dict:
    """Sizes that add up to what the warehouse really occupies.

    `backups_in` matters: an owner who pointed backups at another disk — which
    is the arrangement this product recommends — was shown "0 backups" while
    holding a folder full of them.
    """
    path = Path(db_path)
    wal, shm = path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")
    backups = list_backups(path, backups_in)
    return {
        "db_bytes": _size(path),
        "wal_bytes": _size(wal),
        "shm_bytes": _size(shm),
        "backup_bytes": sum(b["bytes"] for b in backups),
        "backup_count": len(backups),
        "free_bytes": free_space(path.parent),
        "total_bytes": _size(path) + _size(wal) + _size(shm),
    }


def free_space(folder: Path | str) -> int:
    """Bytes free where `folder` lives, or 0 when the disk cannot be asked."""
    return free_space_or_why(folder)[0]


def free_space_or_why(folder: Path | str) -> tuple[int, str]:
    """Bytes free where `folder` lives, and why they could not be read.

    `(free, "")` when the disk answered, `(0, reason)` when it could not be asked. The
    0 keeps every comparison against a need refusing -- nobody can say the copy fits --
    but it is not a measurement, so a sentence that prints the figure says the reason
    in words instead: "has 0.0 MB free" about a drive nobody measured was false (#2057).
    """
    try:
        return shutil.disk_usage(str(folder)).free, ""
    except OSError as exc:
        return 0, exc.strerror or str(exc)


def _same_volume(left: Path | str, right: Path | str) -> bool:
    """Do these two folders share a disk?

    The anchor ('C:\\', '/') is the honest answer on Windows. On POSIX every
    path shares '/', so st_dev decides — a mounted external disk has its own.
    """
    left_path, right_path = Path(left), Path(right)
    if os.name == "nt":
        return left_path.anchor.upper() == right_path.anchor.upper()
    try:
        return left_path.stat().st_dev == right_path.stat().st_dev
    except OSError:
        return left_path.anchor == right_path.anchor


def drive_kind(folder: Path | str) -> str:
    """'removable', 'network', 'fixed' or 'unknown'.

    Used to WARN, never to refuse: an external drive is a legitimate place to
    keep a warehouse, as long as the owner is told what happens if it vanishes.
    """
    if os.name != "nt":
        return "unknown"
    try:
        import ctypes

        root = str(Path(folder).resolve().anchor)
        kind = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
    except Exception:                      # a warning is never worth a crash
        return "unknown"
    return {_DRIVE_REMOVABLE: "removable", _DRIVE_REMOTE: "network"}.get(kind, "fixed")


def _warehouse_identity(conn: sqlite3.Connection) -> tuple[str, str] | None:
    """Return ``(status, reason)`` when this is not a compatible warehouse.

    Integrity and identity are deliberately separate checks. ``quick_check``
    answers whether SQLite can read the file; this answers whether ScrapeX may
    safely interpret and restore it.
    """
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version <= 0:
        return (
            "not_scrapex",
            "The file is SQLite, but it is not a ScrapeX warehouse; it has no "
            "ScrapeX schema version.",
        )
    latest = dbmod.latest_schema_version()
    if version > latest:
        return (
            "incompatible",
            f"The file uses ScrapeX schema v{version}, but this engine only "
            f"understands through v{latest}. Update ScrapeX before restoring it.",
        )

    # THE FLOOR, AND IT HAD ONLY A CEILING. Anything between 1 and `latest` read as
    # fine, because before `R-84` every version in that range could be migrated
    # upwards. The squash collapsed the chain into the baseline, so versions below it
    # have no upgrade path at all -- and this function went on answering
    # "healthy / No problems found" about a database `EngineDatabase.initialize()`
    # refuses to open. Measured before this check existed, on a warehouse rewound to
    # v9 with a v16 baseline:
    #
    #     health()      status: healthy   ok: True   "No problems found."
    #     initialize()  REFUSED -- no upgrade path between v9 and v16
    #
    # That is worse than advising a command that fails: it says nothing is wrong.
    # `incompatible` was not reusable for it -- the interface renders that as "Made
    # by a newer ScrapeX", and this file was made by an OLDER one.
    baseline = dbmod.declared_schema_version(dbmod.SCHEMA_FILE)
    if version < baseline:
        # THE SENTENCE IS SHARED WITH THE TWO SURFACES THAT TELL THE SAME FACT --
        # `EngineDatabase.health()` and the exception `_migrate` raises. It was
        # written here first and copied by hand into one of them; the copy that was
        # never written is the one that answered with a terminal command instead.
        from .dbupgrade import no_upgrade_path

        return (
            "too_old",
            no_upgrade_path(version, baseline, "The file")
            + " From publication onwards every migration is kept, so this cannot "
              "happen to a released build.",
        )

    objects = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT name, type FROM sqlite_master WHERE type IN ('table','trigger')"
        )
    }
    missing_tables = sorted(name for name in _WAREHOUSE_TABLES
                            if objects.get(name) != "table")
    missing_triggers = sorted(name for name in _WAREHOUSE_TRIGGERS
                              if objects.get(name) != "trigger")
    if missing_tables or missing_triggers:
        missing = missing_tables + missing_triggers
        return (
            "not_scrapex",
            "The file is SQLite, but it is not a ScrapeX warehouse; required "
            f"objects are missing: {', '.join(missing)}.",
        )

    # Migration 0002 introduced the contract marker. A v1 warehouse is a valid
    # legacy ScrapeX database and can be migrated after restore; v2+ without the
    # marker is either foreign or incomplete and must be refused.
    if version >= 2:
        if objects.get("scrapex_meta") != "table":
            return "not_scrapex", "The ScrapeX contract marker table is missing."
        row = conn.execute(
            "SELECT value FROM scrapex_meta WHERE key = 'contract_version'"
        ).fetchone()
        if row is None:
            return "not_scrapex", "The ScrapeX contract version marker is missing."
        from .contract import CONTRACT_VERSION
        try:
            stored_contract = int(row[0])
        except (TypeError, ValueError):
            return "not_scrapex", "The ScrapeX contract version marker is invalid."
        if stored_contract != CONTRACT_VERSION:
            return (
                "incompatible",
                f"The warehouse uses contract v{stored_contract}, but this engine "
                f"uses v{CONTRACT_VERSION}. Use a compatible engine or migrate it.",
            )
    return None


def open_folder(folder: Path | str) -> RunResult:
    """Show a folder in the platform's file manager (spec 17/19).

    Deliberately narrow: it opens a DIRECTORY and never a file, so this can
    never become a way to launch whatever happens to be sitting in it.
    """
    import subprocess

    target = Path(folder).expanduser()
    if not target.is_dir():
        raise StorageRefused(f"There is no folder at {target} to open.")
    try:
        if os.name == "nt":
            os.startfile(str(target))
        elif sys.platform == "darwin":
            subprocess.run(["open", str(target)], check=True)
        else:
            subprocess.run(["xdg-open", str(target)], check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise StorageRefused(
            f"ScrapeX could not open {target} ({exc}). Open it yourself from your "
            "file manager.")
    return RunResult(ok=True, location=str(target), detail=f"Opened {target}.")


# Spec 18: warn before the disk becomes the problem. Compaction and a move both
# need room for a second copy, so "enough space" means more than "not zero".
LOW_SPACE_FACTOR = 2.0


def space_warning(db_path: Path | str) -> str:
    """A sentence when the disk is tight, or "" when it is not."""
    path = Path(db_path)
    size, free = _size(path), free_space(path.parent)
    if not size or not free:
        return ""
    if free < size:
        return (f"Only {free:,} bytes are free where the database lives, and the "
                f"database is {size:,}. A backup, a compaction or a move each need "
                "room for a second copy and will be refused until you free space.")
    if free < size * LOW_SPACE_FACTOR:
        return (f"{free:,} bytes free against a {size:,} byte database. That is "
                "enough to keep crawling, but a compaction or a move needs room "
                "for a full second copy.")
    return ""


def undeclared_sources(conn) -> list[str]:
    """Sources this warehouse holds data for that the manifest no longer names.

    SPARK_ESHOP was crawled on 2026-08-03 — 1,789 products, 3,149 offers, 3,149
    observations, a successful run — and its manifest entry was deleted
    afterwards while the rows stayed, marked active. That was 22% of every offer
    here belonging to a source no code could crawl, update or explain, and it
    was found by hand-censusing the database two days later.

    The manifest is the definition; the warehouse is the consequence. A
    consequence with no definition is not a small untidiness: every count
    includes it, every table shows it, and nothing can ever refresh it.

    Reads the CURRENT manifest each call rather than a cached one, because the
    failure mode is precisely that the manifest changed.
    """
    from . import directories, tenders
    from .config import MANIFEST_FILE, load_manifest
    try:
        declared = {entry.source_key for entry in load_manifest(MANIFEST_FILE).sources}
    except Exception:
        return []
    # AND THE OTHER REGISTRY, because this product has two and this check knew one.
    # `sources.yaml` declares what `scrapex crawl` can take; a contractor directory
    # is declared in `directories.py` and crawled by `scrapex contractors`, which
    # `cli.py` says in as many words where that command is registered. So the
    # largest dataset in his warehouse -- 17,304 organizations under `muqawil_org`,
    # registered there and refreshable today -- was being reported as a source
    # nothing can ever refresh, on every visit to the Database page. A warning that
    # cries wolf on the biggest thing in the warehouse is how the real one below
    # gets ignored. A tender source is declared in `tenders.py`, for the same reason.
    declared |= set(directories.keys()) | set(tenders.keys())
    try:
        # NO `WHERE active = 1`. That filter was here and did nothing: the column
        # is written once on insert and never set to 0, so every row matched it
        # and the clause only suggested a maintenance that was not happening.
        # It is also the wrong question — a source deleted from the manifest is
        # undeclared whatever flag its rows carry.
        # LIVE ROWS ONLY, BY THE WAREHOUSE'S OWN CLOCK. `valid_to` is the
        # temporal column every other reader here filters on (`catalog.py`), and
        # unlike `active` above it really is written when a source ends. A record
        # the warehouse has already closed is not an undeclared source -- it is a
        # source that is over, and reporting it reads the closure as the problem.
        stored = {row[0] for row in conn.execute(
            "SELECT source_key FROM source_site WHERE valid_to IS NULL")}
    except sqlite3.DatabaseError:
        return []                      # not a warehouse; health says so already
    return sorted(stored - declared)


def reconcile_active(conn, manifest=None) -> dict[str, bool]:
    """Write each source's EFFECTIVE `active` into the warehouse that describes it.

    `manifest` is the one the caller runs on -- the engine passes the manifest it loaded
    from its own path. It was read from `config.MANIFEST_FILE` here whatever the engine
    had loaded, so an engine started on another manifest (`SCRAPEX_SOURCES`, a test)
    reconciled against the repository's file. Without one, that file is still read.

    EFFECTIVE, NOT THE MANIFEST'S (#1584): his choice for a source, from
    `source_setting`, else what `sources.yaml` ships -- the same answer the scheduler
    fires on (`source_settings.effective`), so `lifecycle` cannot say a source is on
    while the schedule treats it as off.

    THE WAREHOUSE WAS LYING, and measured on the owner's own database on
    2026-08-10 it claimed all twelve sources were active while sources.yaml had
    five of them switched off: ELBUROJ, HEIDELBERG_EG, MADAR, SIKAEGSHOP and
    SPARK_ESHOP.

    Nothing was broken by it — the scheduler decided from the manifest, not from
    this column, so the right sources were crawled. The damage is to anyone who
    reads the DATABASE: the owner with a query, an export, a future page, or the
    Console when it arrives. A column called `active` that is always 1 is worse
    than no column, because it answers a question it does not know.

    `undeclared_sources` above states the rule this enforces: "The manifest is
    the definition; the warehouse is the consequence."

    Returns only what CHANGED, so a caller can say so rather than reporting a
    reconciliation nobody needed.
    """
    from . import source_settings
    from .config import MANIFEST_FILE, load_manifest

    # A manifest that fails to load -- including one whose robots rules `SourceEntry`
    # refuses -- is not read as "every source is off".
    if manifest is None:
        try:
            manifest = load_manifest(MANIFEST_FILE)
        except Exception:
            return {}                            # no manifest to obey

    changed: dict[str, bool] = {}
    try:
        # `lifecycle` REPLACED `active` IN `0014`, on his ruling: `active = 0` could not
        # tell "never configured" from "you switched it off". The manifest still speaks in
        # booleans, so the mapping happens here and NOTHING ELSE CHANGES -- the first draft
        # of this also refused to move a `draft` row, which is a new policy nobody asked
        # for and which this function is not the place to invent.
        stored = dict(conn.execute("SELECT source_key, lifecycle FROM source_site"))
        wanted: dict[str, bool] = {}
        for key in stored:
            # WHAT IT SHIPS WITH: its manifest entry, or its directory.
            shipped = source_settings.shipped_with(manifest, key)
            if shipped is not None:
                # No refusal can come out of this, BECAUSE THE MANIFEST REFUSES AT LOAD:
                # every entry passed `SourceEntry`, whose checks are the ones
                # `effective` applies, and a directory ships `active` alone.
                wanted[key] = source_settings.effective(conn, key, shipped).active
            elif "active" in (chosen := source_settings.read(conn, key)):
                # A source neither the manifest nor the directory registry names
                # follows his choice when he has made one.
                wanted[key] = chosen["active"]
            # Otherwise a source the release no longer names is left ALONE,
            # deliberately. Its rows are `undeclared_sources`' business, and silently
            # marking them inactive would hide the very thing that function exists to
            # surface.
        for key, lifecycle in stored.items():
            is_active = lifecycle == "active"
            if key in wanted and bool(is_active) != wanted[key]:
                conn.execute(
                    "UPDATE source_site SET lifecycle = ?, "
                    "       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                    " WHERE source_key = ?",
                    ("active" if wanted[key] else "paused", key))
                changed[key] = wanted[key]
        if changed:
            conn.commit()
    except sqlite3.DatabaseError:
        return {}
    return changed


def health(db_path: Path | str, *, integrity: bool = True) -> dict:
    """SQLite's own verdict, reported as a word plus the raw findings.

    `quick_check` rather than `integrity_check`: it catches the corruption that
    matters at a fraction of the cost.

    `integrity=False` SKIPS THE CORRUPTION SCAN, AND THE SENTENCE THAT USED TO STAND
    HERE WAS THIS FUNCTION'S OWN DEFENCE OF NOT HAVING THE FLAG: *"which means the
    Storage page can run it on every visit instead of hiding it behind a button nobody
    presses."* That was true at some file size and is now false. Measured 2026-09-06 on
    the owner's warehouse at 2,080,395,264 bytes:

        health()                      5.73 s
          PRAGMA quick_check          2.89 s
          PRAGMA foreign_key_check    1.50 s
        everything else here          0.048 s
        GET /api/storage end to end   7.81 s
        the deadline that path gets   5.000 s  (`STARTUP_DEADLINES.destinationData`)

    So the page did not run it on every visit -- it FAILED on every visit, and the
    panel's Database page showed `unreadable` with an empty card under it. Both pragmas
    are O(FILE SIZE), so raising the deadline buys time and not a fix.

    THE SPLIT IS A RULE THIS CODEBASE ALREADY STATES, and this is the caller that was
    missed. `EngineDatabase.health` took the same flag, with the same name, for the same
    reason and off the same measurement at 1,067 MB -- and `_warehouse_identity` below
    says in terms: *"Integrity and identity are deliberately separate checks."* This
    function asked both questions under one name and charged a full file scan for it.

    `integrity_checked` rides on every verdict so the two answers are never confused:
    "healthy" without a scan is a NARROWER CLAIM than "healthy" with one, and a caller
    that needs the wider one asks for it -- `POST /api/storage/integrity`, which is what
    the Database page's Check integrity control presses.
    """
    path = Path(db_path)
    if not path.exists():
        return {"status": "missing", "ok": False,
                "detail": "There is no database at this location yet.",
                "problems": [], "foreign_key_problems": 0,
                "integrity_checked": False}
    if _size(path) == 0:
        # SQLite opens a zero-byte file as a valid EMPTY database and every
        # check passes, so "healthy" was technically true and completely
        # misleading. It is reported as not_scrapex rather than as its own
        # status, because the remedy is the same one: this is not a warehouse.
        return {"status": "not_scrapex", "ok": False,
                "detail": "The file is empty and is not a ScrapeX warehouse.",
                "problems": ["empty file"], "foreign_key_problems": 0,
                "reclaimable_bytes": 0, "integrity_checked": False}
    conn = sqlite3.connect(str(path))
    try:
        if integrity:
            problems = [r[0] for r in conn.execute("PRAGMA quick_check")]
            problems = [p for p in problems if p != "ok"]
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        else:
            # THE TWO SCANS ARE THE WHOLE COST, and skipping them is not the same as
            # finding nothing: an unscanned file reports no problems because none was
            # LOOKED FOR. `integrity_checked` below is what tells the two apart.
            problems, fk = [], []
        freelist = conn.execute("PRAGMA freelist_count").fetchone()[0]
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        identity_problem = _warehouse_identity(conn)
        forgotten = undeclared_sources(conn)
    except sqlite3.DatabaseError as exc:
        return {"status": "unreadable", "ok": False,
                "detail": f"SQLite could not read this file: {exc}",
                "problems": [str(exc)], "foreign_key_problems": 0,
                "integrity_checked": integrity}
    finally:
        conn.close()

    reclaimable = freelist * page_size
    if problems or fk:
        return {"status": "damaged", "ok": False, "problems": problems,
                "foreign_key_problems": len(fk), "integrity_checked": integrity,
                "detail": "SQLite reported problems. Back up first, then run Repair."}
    if identity_problem is not None:
        status, detail = identity_problem
        return {"status": status, "ok": False, "problems": [detail],
                "foreign_key_problems": 0, "reclaimable_bytes": reclaimable,
                "integrity_checked": integrity, "detail": detail}
    # A forgotten source is not corruption — the file is sound and `ok` stays
    # true — but it is the one thing quick_check can never see, so it rides the
    # verdict the Storage page already reads on every visit rather than waiting
    # for someone to think of censusing the database again.
    return {
        "status": "healthy", "ok": True, "problems": [], "foreign_key_problems": 0,
        "reclaimable_bytes": reclaimable, "integrity_checked": integrity,
        "undeclared_sources": forgotten,
        "prunable_backup_bytes": sum(b["bytes"] for b in prunable_backups(path)),
        # THE SENTENCE NARROWS WITH THE CLAIM. "No problems found" after no scan reads
        # as a clean bill of health for a question nobody asked, and this string is
        # what both the panel and the engine's own page print.
        "detail": (("No problems found." if integrity else
                    "Readable, at the expected version, and the right kind of file. "
                    "Corruption has not been checked.") + (
            f" Compacting would return about {reclaimable:,} bytes of free pages."
            if reclaimable else "") + (
            f" {len(forgotten)} source(s) hold data here but are not in the "
            f"manifest and can never be refreshed: {', '.join(forgotten)}."
            if forgotten else "")),
    }


# ---- backups -----------------------------------------------------------------

def backup_folder(conn: sqlite3.Connection, db_path: Path | str) -> Path:
    saved = settings.get(conn, "backup_folder")
    return Path(saved).expanduser() if saved else Path(db_path).parent


# Suffixes this product appends when it supersedes a database. Stripping them
# recovers the ORIGINAL warehouse name, which is what backups are named after.
# Tolerant of both stamp forms: files written before file_stamp() existed carry
# dashes, and they must keep resolving to the same warehouse name.
_LINEAGE_SUFFIX = re.compile(
    r"\.(compact|building|preview|sealed|moved|replaced)-[\d-]{8,10}T[\d:]{6,8}Z(-\d+)?$")


def base_stem(db_path: Path | str) -> str:
    """The warehouse's original name, whatever the live file is called now.

    After a compaction the live file is `harvest.compact-<stamp>.db`. Globbing on
    THAT stem found nothing, so every backup the owner had silently vanished from
    the Storage page and from Restore — at exactly the moment they most needed
    one.
    """
    # Repeated, not single: a second compaction produces
    # harvest.compact-A.compact-B, and stripping one suffix would still miss
    # every backup taken before the first one.
    stem, previous = Path(db_path).stem, None
    while stem != previous:
        stem, previous = _LINEAGE_SUFFIX.sub("", stem), stem
    return stem


def list_bundles(db_path: Path | str, folder: Path | None = None) -> list[dict]:
    """Bundle archives in the backup folder, newest first.

    A BUNDLE IS NOT A BACKUP THIS FILE CAN RESTORE, and keeping them in
    separate lists is the whole point. `list_backups` returns databases the
    engine can put in place; these are zips that have to be unpacked first, and
    a screen that mixed them would offer Restore on a file `restore` refuses.

    WHY THEY ARE LISTED AT ALL: a bundle downloaded from Drive on another
    machine has no way into this product. The panel cannot hand the engine 625
    MB, and it must never hand it a path -- so the engine looks in the one
    folder it already owns and reports what it finds by NAME.
    """
    path = Path(db_path)
    where = Path(folder) if folder else path.parent
    if not where.is_dir():
        return []
    found = [{"name": p.name, "bytes": _size(p),
              "modified_at": _mtime_iso(p)}
             for p in where.glob("*.zip") if p.is_file()]
    return sorted(found, key=lambda b: (b["modified_at"], b["name"]),
                  reverse=True)


def row_counts(db_path: Path | str) -> dict[str, int]:
    """Every table and how many rows it holds.

    WHY THIS EXISTS BESIDE `health`. `PRAGMA quick_check` passes on a database
    that is intact and EMPTY, and an empty warehouse restored over a full one is
    the disaster a restore check is for. So the file has to be asked a question
    it can only answer with its contents.

    EVERY TABLE, NOT A CHOSEN FEW. `quick_check` has already read every page by
    the time this runs, so the counts come off a warm cache: MEASURED on the
    owner's machine 2026-09-09, all 67 tables of a 2,148,061,184-byte file cost
    123 ms against that file's 6,953 ms health check -- 2%. A hand-picked list
    would cost the same and go stale at the next migration.

    A table this build cannot read is reported as -1 rather than skipped. A
    missing count and a count of zero are different findings, and silently
    dropping the unreadable one is how a broken table reads as an absent one.

    THE PATH IS ESCAPED INTO THE URI, NEVER INTERPOLATED. `file:{path}?mode=ro`
    hands SQLite's URI parser a filesystem path to read as a URI, and it does:
    `#` starts a fragment, so `…/Drive #2/harvest.db` truncated to `…/Drive`
    and swallowed `?mode=ro` whole -- the connection was NOT read-only, SQLite
    CREATED an empty database at the truncated name, and a warehouse of 412,903
    rows reported `{}`. A `%` decoded into a path that does not exist and raised
    instead. `as_uri()` percent-escapes both, which is the one place that
    knowledge belongs.
    """
    counts: dict[str, int] = {}
    conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro",
                           uri=True)
    try:
        named = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for table in named:
            try:
                # The name comes from `sqlite_master`, never from a caller, and
                # it is quoted anyway: this file's rule is that all SQL is
                # parameterised and an identifier cannot be a parameter.
                counts[table] = conn.execute(
                    f'SELECT count(*) FROM "{table}"').fetchone()[0]
            except sqlite3.DatabaseError:
                counts[table] = -1
    finally:
        conn.close()
    return counts


def list_backups(db_path: Path | str, folder: Path | None = None) -> list[dict]:
    """Backups produced by this product, newest first.

    ONE SPELLING OF EACH PATH LEAVES HERE, resolved. The folder prefix is
    whatever `backup_folder` or the pointer file holds -- a string somebody
    typed, expanded no further than `expanduser()` -- and `listed_backup` compares
    a caller's spelling against this one. The panel compares too: the copy check
    echoes the path it checked so a caller can tell understanding from
    politeness, and a panel holding a path under a folder spelled `backups`
    against an echo of the same file under `Backups` reported a working engine
    as too old to check a copy. Resolving at the source is what keeps the offer
    and every rule that reads it in the same words.
    """
    path = Path(db_path)
    where = Path(folder) if folder else path.parent
    if not where.is_dir():
        return []
    found = [{"path": str(p.resolve()), "name": p.name, "bytes": _size(p),
              "modified_at": _mtime_iso(p),
              # WHEN THE PRODUCT ACTED, falling back to the file's clock only for a
              # name that carries no stamp — the hand-named copies, which are never
              # grouped and never pruned anyway. `backup_taken_at` returns
              # `_mtime_iso`'s own format, so one comparison orders both kinds.
              "taken_at": backup_taken_at(p, path) or _mtime_iso(p),
              "tag": backup_tag(p, path)}
             # SQLite leaves `-shm` and `-wal` beside a database it has opened,
             # and the glob was matching them: the Restore list offered a
             # write-ahead log as something you could make live again.
             for p in where.glob(f"{base_stem(path)}.*backup*")
             if p.suffix == Path(path).suffix or p.suffix == ".db"]
    # ORDERED BY WHEN IT WAS TAKEN, AND TIES BROKEN BY NAME (`OP-141`). This decides a
    # DELETION: `prunable_backups` keeps the first N of each lineage, so an order that
    # is merely stable — which is what `sorted` gives equal keys — kept whichever file
    # the glob happened to return first. With the name descending as the second key, a
    # tie keeps the newest, which is the answer that is right when both keys are.
    return sorted(found, key=lambda b: (b["taken_at"], b["name"]), reverse=True)


def listed_backup(asked: Path | str, listing: list[dict]) -> Path | None:
    """The copy `listing` holds under the spelling `asked`, or None.

    The rule `restore` and `POST /api/storage/integrity` share. THE LISTING'S PATH GOES
    ON, NEVER THE CALLER'S, and the spellings are compared WITHOUT ASKING THE DISK:
    resolving `asked` first touched a path nobody had yet said was ours.
    """
    wanted = os.path.normcase(os.path.normpath(str(asked)))
    for entry in listing:
        if os.path.normcase(entry["path"]) == wanted:
            return Path(entry["path"])
    return None


# What backup_database writes: <stem>.<tag>-<stamp>.backup<suffix>. Reset writes
# <stem>.reset-backup-<stamp><suffix>, which is the same fact in a different
# order and predates the helper. Both are read, and ANYTHING ELSE IS NOT OURS —
# a file a person named by hand has no tag, is never grouped, and is never
# pruned. That is the whole safety rule: the policy removes only what this
# product itself wrote.
_STAMP = r"(?:\d{8}T\d{6}Z|\d{8}-\d{6}|[\d-]{10}T[\d:]{8}Z)"


def _named_backup(backup_path: Path | str, db_path: Path | str) -> re.Match | None:
    """The match this product's own naming makes on a file, or None.

    ONE MATCHER, because there are now two questions to ask of a name — which lineage
    it belongs to, and WHEN it was taken — and the answer to both is in the same
    string. Two regexes over one naming rule is the shape where a name the product
    writes stops being recognised by half the code that reads it.
    """
    stem = re.escape(base_stem(db_path))
    return re.match(
        rf"^{stem}\.(?:(?P<tag>.+?)-(?P<stamp>{_STAMP})\.backup"
        rf"|reset-backup-(?P<reset>{_STAMP}))$",
        Path(backup_path).stem)


def backup_tag(backup_path: Path | str, db_path: Path | str) -> str:
    """Which lineage this backup belongs to, or "" if this product did not name it."""
    match = _named_backup(backup_path, db_path)
    if match is None:
        return ""
    return match.group("tag") or "reset"


#: The three spellings `_STAMP` admits, in the order they are tried. They do NOT sort
#: against each other as text — `20260904-101112` < `20260904T101112Z` because `-` is
#: 0x2D and `T` is 0x54 — so a stamp is parsed and re-formatted rather than compared
#: raw. The output format is `_mtime_iso`'s exactly, which is what lets one comparison
#: order stamped and unstamped files together.
_STAMP_FORMATS = ("%Y%m%dT%H%M%SZ", "%Y%m%d-%H%M%S", "%Y-%m-%dT%H:%M:%SZ")


def backup_taken_at(backup_path: Path | str, db_path: Path | str) -> str:
    """When the product MADE this copy, read out of the name it wrote, or "".

    WHY NOT THE FILE'S OWN CLOCK, which is what this used to be ordered by. A backup's
    mtime is not the backup's: `start_fresh` does not copy the warehouse aside, it
    RENAMES it (`os.replace` preserves the last-write time), so a `reset-backup`
    carries the warehouse's own last-write time — and `restore` copies that same time
    back onto the live file with `shutil.copy2`. A reset / undo / reset cycle therefore
    produces several reset-backups sharing ONE mtime, at one-second resolution.

    MEASURED, and it is why this function exists: four reset-backups sharing an mtime,
    names spanning 2026-01-01 to 2026-09-04, `keep=3` — the file the policy deleted was
    **today's**, the only copy of everything the reset had just wiped, and the three it
    kept were the oldest. The name is the only record of when the product acted.
    """
    from datetime import datetime

    match = _named_backup(backup_path, db_path)
    if match is None:
        return ""
    raw = match.group("stamp") or match.group("reset")
    for form in _STAMP_FORMATS:
        try:
            parsed = datetime.strptime(raw, form)
        except ValueError:
            continue
        return parsed.replace(tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ""


BACKUPS_KEPT_PER_TAG = 3


def backups_kept(conn: sqlite3.Connection) -> int:
    """How many of each lineage to keep. Three, unless the owner says otherwise.

    Three rather than one because the reason to keep a backup at all is that
    the newest one might be the one carrying the defect: measured on the
    owner's warehouse, a rebuild backup taken minutes before a bad crawl is
    indistinguishable from a good one until the data is read.
    """
    try:
        saved = int(settings.get(conn, "backups_kept_per_tag") or BACKUPS_KEPT_PER_TAG)
    except (TypeError, ValueError):
        return BACKUPS_KEPT_PER_TAG
    return max(1, saved)


def prunable_backups(db_path: Path | str, folder: Path | None = None,
                     keep: int = BACKUPS_KEPT_PER_TAG,
                     only: str | None = None) -> list[dict]:
    """The backups a keep-N-per-lineage policy would remove, newest kept.

    Untagged files are absent by construction — see backup_tag. Grouping by
    lineage rather than by age is what stops a run of rebuild backups evicting
    the one pre-wipe copy of a source that was erased months ago: measured on
    the owner's warehouse, `rebuild` alone held 10 files and 491 MB while
    `pre-wipe-SIKAEGSHOP` held the only copy of 13.7 MB nothing else has.

    `only` NARROWS IT TO ONE LINEAGE, for a caller that made one copy and has no
    business judging the others. The upgrade path is that caller: it writes a
    `pre-upgrade` copy and must not decide the fate of a `reset-backup`, whose
    ordering is not even reliable (`OP-141`). The Storage button passes nothing and
    keeps governing everything, as it always has.
    """
    by_tag: dict[str, list[dict]] = {}
    for backup in list_backups(db_path, folder):
        if backup.get("tag") and (only is None or backup["tag"] == only):
            by_tag.setdefault(backup["tag"], []).append(backup)
    drop: list[dict] = []
    for entries in by_tag.values():
        # list_backups is already newest-first, so the tail is the old ones.
        drop.extend(entries[max(1, keep):])
    return sorted(drop, key=lambda b: b["modified_at"], reverse=True)


def _mtime_iso(path: Path) -> str:
    from datetime import datetime

    try:
        stamp = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
    except OSError:
        return ""
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def prune_backups_at(db_path: Path | str, folder: Path | None = None,
                     keep: int = BACKUPS_KEPT_PER_TAG,
                     only: str | None = None) -> tuple[int, list[str]]:
    """The removal itself, WITH NO DATABASE OPEN. Returns (bytes freed, names).

    THE ENTRY POINT WITHOUT A CONNECTION, and it exists because the one path that
    reliably produces copies could not use the entry point with one. Every guarded
    upgrade takes a full copy of the warehouse before migrating it
    (`dbupgrade.upgrade_what_is_only_behind`) and nothing removed those: measured on
    the owner's machine 2026-09-04, five copies totalling **963,768,320 bytes**
    beside a 316 MB warehouse.

    AND THE POLICY WAS ALREADY HERE. `backup_tag` already classifies a
    `pre-upgrade-<stamp>` file, so this rule already governed them — it simply had
    ONE caller, `backup_now`, which the upgrade path never reaches. The gap was
    never a missing policy; it was a policy with no caller on the path that makes
    the copies, which is not a thing a search for the word "prune" can show you.

    A CONNECTION IS EXACTLY WHAT THAT PATH CANNOT OFFER. The database is still at
    its old schema while the copy is being taken, and below the baseline (`R-84`) it
    cannot be opened at all — which is the state that was making a copy per launch.

    `only` is passed by that caller and is not optional politeness: see
    `prunable_backups` and `OP-141`.
    """
    doomed = prunable_backups(db_path, folder, keep, only=only)
    freed, removed = 0, []
    for backup in doomed:
        target = Path(backup["path"])
        try:
            size = _size(target)
            target.unlink()
        except OSError:
            # A backup held open by another process is not an error worth
            # failing a crawl — or an upgrade — over: it is simply still there
            # next time. Housekeeping never fails the work it is tidying after.
            continue
        # AND ITS SIDECARS. `list_backups` deliberately never offers a `-wal` as
        # something restorable, and a journal without the file it journalled is
        # meaningless: three orphan pairs sit beside the owner's warehouse now,
        # left by copies whose `.db` was removed by hand.
        for sidecar in (Path(f"{target}-wal"), Path(f"{target}-shm")):
            try:
                sidecar.unlink(missing_ok=True)
            except OSError:
                pass
        freed += size
        removed.append(target.name)
    return freed, removed


def prune_backups(conn: sqlite3.Connection, db_path: Path | str,
                  keep: int | None = None) -> RunResult:
    """Remove the backups the policy no longer keeps. Returns what it freed.

    The owner's warehouse reached 1.61 GB of backups against a 100 MB database
    — 16x — because nothing ever removed one. He asked for a policy rather than
    a one-off sweep, and this is it: it runs after each new backup, so a
    lineage cannot grow past its keep count in the first place.

    Deliberately NOT a sweep of everything old. It only ever removes files this
    product named (backup_tag), it keeps the newest of every lineage, and it
    never touches the live database or its sidecars.

    This is the entry point that reads the owner's number and his backup folder;
    `prune_backups_at` above is the same removal for a caller that has no database
    open to read them from.
    """
    keep = backups_kept(conn) if keep is None else keep
    folder = backup_folder(conn, db_path)
    freed, removed = prune_backups_at(db_path, folder, keep)
    return RunResult(
        ok=True, rows=len(removed), location=str(folder),
        detail=(f"Removed {len(removed)} superseded backup(s), freeing "
                f"{freed:,} bytes; keeping the {keep} newest of each kind."
                if removed else
                f"Nothing to remove: every kind is within its {keep} newest."))


def backup_now(conn: sqlite3.Connection, db_path: Path | str, tag: str = "manual") -> RunResult:
    """A consistent copy, taken through SQLite's online backup API."""
    path = Path(db_path)
    if not path.exists():
        raise StorageRefused("There is no database to back up yet.")
    destination = backup_folder(conn, path)
    destination.mkdir(parents=True, exist_ok=True)
    if free_space(destination) < _size(path) * FREE_SPACE_MARGIN:
        raise StorageRefused(
            f"Not enough free space in {destination} for a backup of "
            f"{_size(path):,} bytes. Free some space or choose another folder.")

    made = backup_database(path, tag=tag)
    if destination != path.parent:
        moved = destination / made.name
        os.replace(made, moved)
        made = moved
    result = RunResult(ok=True, rows=0, location=str(made),
                       detail=f"Backed up {_size(made):,} bytes to {made}.")
    if _same_volume(destination, path.parent):
        # Saying "backed up" while both copies share one failing disk is the
        # kind of half-truth that is only discovered when it is too late.
        result.detail += (" This backup is on the same disk as the database, so it "
                          "does not survive that drive failing. Set a backup folder "
                          "on another disk to protect against that.")
    # Pruned AFTER the new copy exists, never before: a policy that made room
    # first would, on the one run where the backup then failed, have deleted
    # the old one for nothing.
    swept = prune_backups(conn, path)
    if swept.rows:
        result.detail += f" {swept.detail}"
    settings.set_state(conn, "storage_last", result.as_state())
    return result


#: Said whenever the file stays held after this process let go of it: the holder is a
#: program ScrapeX cannot see into. One sentence for restore, start fresh and the
#: command line, which all switch the file through `_switch`.
_HELD_ELSEWHERE = ("ScrapeX cannot tell which program; DB Browser for SQLite and a "
                   "ScrapeX engine that is still running are the usual ones. Close the "
                   "one that has it open and try again. Nothing was changed.")


#: The backup's copy while it is made and verified (`put_in_place`).
_RESTORE_INCOMING = ".restore-incoming"
#: The prepared file, once it has shown it can move, waits under the name the original is
#: about to be kept under plus this (`_switch`): a switch that never finished says, in one
#: file name, both what it was putting in place and where the original went.
_SWITCHING = ".switching"


def unfinished_switch(path: Path) -> Path | None:
    """The file to put back at a MISSING live `path`, when a switch of it did not finish.

    Only the switch's last rename removes its `.switching` file, so one beside a missing
    live file is proof a switch stopped part-way -- killed between its renames, or refused
    twice (#2053) -- and its name says where the original went. That file, if it is there,
    is his warehouse; if not, the live file was already missing and the prepared file is
    what was to be put in place. Anything else beside a missing file -- an old
    `.replaced-*` from a restore that finished -- proves nothing about now.
    """
    if path.exists():
        return None
    # Newest by the stamp in the name: `.replaced-` and `.reset-backup-` do not sort
    # together by name, and a file's times do not change when it is renamed. Both are
    # written by `settings.file_stamp()`, one spelling, so the stamps compare as text.
    parked = sorted(path.parent.glob(f"{path.stem}.*{path.suffix}{_SWITCHING}"),
                    key=lambda p: re.findall(_STAMP, p.name)[-1:], reverse=True)
    if not parked:
        return None
    original = parked[0].with_name(parked[0].name[:-len(_SWITCHING)])
    return original if original.is_file() else parked[0]


def put_back_sentence(path: Path) -> str:
    """What to tell him when `unfinished_switch` finds something, and "" when it does not.

    Every place that would otherwise make or fill the live file says this instead: a
    start (`EngineDatabase.health`), a connection that would create it (`db.connect`),
    and a second restore or start fresh (`put_in_place`, `start_fresh`). Making an empty
    warehouse there began him on one, with his data under a name nothing lists.
    """
    found = unfinished_switch(path)
    if found is None:
        return ""
    if found.name.endswith(_SWITCHING):
        return (f"The database is not at {path.name}: a restore or start fresh stopped "
                f"before it finished, and the file it was putting in place is {found.name}. "
                f"In {path.parent}, rename {found.name} to {path.name}, then start again.")
    return (f"The database is not at {path.name}: a restore or start fresh stopped before "
            f"it finished, and your database is {found.name}. ScrapeX will not put an "
            f"empty or another database in its place. In {path.parent}, rename "
            f"{found.name} to {path.name}, then start again.")


def _replace_patiently(src: Path, dst: Path) -> None:
    """`os.replace`, retried for `RENAME_PATIENCE_S` while the file is refused as in use."""
    deadline = time.monotonic() + RENAME_PATIENCE_S
    pause = 0.05
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() + pause > deadline:
                raise
            time.sleep(pause)
            pause = min(pause * 2, 0.5)


def _switch(path: Path, incoming: Path, displaced: Path) -> bool:
    """Put `incoming` where `path` is, keeping what was there at `displaced`.

    Returns whether there was a live file to keep. The one place a restore, a start
    fresh and `scrapex restore-database` replace the warehouse, so all three treat its
    log the same way (#2035).

    THE LOG IS FOLDED FIRST. SQLite folds the `-wal` into the main file only when the
    last connection closes, and a rename carries the main file alone. The route used to
    delete the old log after the switch, so the database it promised to keep "still on
    disk" lost every transaction the log had not folded; the command line left the log
    where it was, beside the copy that took the name, and SQLite replays a log into
    whatever file has its name. `_fold_log` folds it, or says that a reader stopped it.

    A FILE SQLITE CANNOT READ IS NOT REFUSED: it is what a restore exists to replace.
    Nothing can fold its log, so the log and its index go aside WITH it, under the kept
    file's name, and the copy takes a name with no log beside it.

    A LOG WITH NO FILE IS SET ASIDE TOO. With the main file gone -- moved after a hard
    kill, or a carry of its sidecars interrupted -- nothing folds its `-wal`, and SQLite
    replayed it into the copy that took the name: malformed, or holding rows its backup
    never had. It goes aside whole, under a name that says what it is.

    THE LIVE NAME IS NEVER EMPTY WHILE ANYTHING IS WAITED FOR. The copy moves first, to
    `<displaced>.switching`, patiently -- the handles `RENAME_PATIENCE_S` is for are on
    the file just written -- while the original still holds the live name. Only then does
    the original move, and the copy takes its name at once, with nothing left to wait
    for. Moving the original first and then waiting on the copy left the live path empty
    for up to the patience, and a kill there started him on an empty warehouse. A kill
    between those last two renames leaves the `.switching` name, which is how a start
    knows where the original went (`unfinished_switch`).

    The caller keeps everything of its own off the file meanwhile; what still holds it
    after that is another program, and the refusal says so. On a failure THE ORIGINAL GOES
    BACK FIRST, and only then is the copy removed: a copy something still holds cannot be
    removed, and removing it first left the original at `displaced` and nothing at
    `path`, where the job worker's next connection created an empty warehouse. If the
    put-back is refused too (#2053), the `.switching` file is kept as that record, and the
    refusal names where his file is.
    """
    switching = displaced.with_name(displaced.name + _SWITCHING)
    kept: list[tuple[Path, Path]] = []         # his files: (where it was, where it went)
    try:
        _replace_patiently(incoming, switching)
        if path.exists():
            folded = _fold_log(path)
            if folded == "busy":
                raise StorageRefused(
                    "Another program is reading the database right now, so it could not "
                    "be set aside safely. " + _HELD_ELSEWHERE)
            # The sidecars before the main file, so the main file is never away from
            # the live name while one of them is waited for.
            for suffix in ("-wal", "-shm"):
                sidecar = path.with_name(path.name + suffix)
                if folded == "folded":
                    # Empty after the fold, so it describes nothing now -- and a log
                    # beside the copy about to take this name is replayed into it.
                    sidecar.unlink(missing_ok=True)
                elif sidecar.exists():
                    kept_beside = displaced.with_name(displaced.name + suffix)
                    _replace_patiently(sidecar, kept_beside)
                    kept.append((sidecar, kept_beside))
            _replace_patiently(path, displaced)
            kept.append((path, displaced))
        else:
            orphan = path.with_name(
                f"{path.stem}.log-without-its-file-{settings.file_stamp()}{path.suffix}")
            for suffix in ("-wal", "-shm"):
                sidecar = path.with_name(path.name + suffix)
                if sidecar.exists():
                    _replace_patiently(sidecar, orphan.with_name(orphan.name + suffix))
                    kept.append((sidecar, orphan.with_name(orphan.name + suffix)))
        os.replace(switching, path)            # once: it has just shown it can move
    except OSError as exc:
        # The main file first: it is the one whose absence a start would fill.
        for was, went in sorted(kept, key=lambda move: move[0] != path):
            if was.exists():
                continue
            try:
                _replace_patiently(went, was)
            except OSError as stuck:
                raise StorageRefused(
                    f"ScrapeX could not put the new file in place ({exc}), and then could "
                    f"not move {went.name} back to {was.name} either ({stuck}). Nothing is "
                    f"lost: it is still at {went.name}. Close the program that has it open, "
                    f"then in {path.parent} rename {went.name} to {was.name}.") from stuck
        # WHICH FILE WAS HELD DECIDES THE SENTENCE. A refused rename names its source, and
        # when that is the prepared file, something is almost always reading the file
        # just written -- a virus scanner or the search indexer, the handles
        # `RENAME_PATIENCE_S` is for -- and it lets go by itself. (Windows also names the
        # source when the live path it was to take is held, which only #2053's race
        # reaches.) "File", not "copy": start fresh builds its file, it copies nothing.
        copy_held = (os.path.normcase(os.fspath(getattr(exc, "filename", None) or ""))
                     in {os.path.normcase(os.fspath(p)) for p in (incoming, switching)})
        still = [p.name for p in (incoming, switching) if not _discard(p)]
        left = "".join(f" The prepared file is still at {name}, because something "
                       "holds it." for name in still)
        if copy_held:
            raise StorageRefused(
                "Something is still reading the file ScrapeX prepared, so it could not be "
                f"put in place ({exc}). A virus scanner or the search indexer often opens "
                "a file just written; try again in a minute. Nothing was changed."
                + left) from exc
        raise StorageRefused(
            f"Another program on this computer has the database open, so it could not "
            f"be replaced ({exc}). " + _HELD_ELSEWHERE + left) from exc
    except StorageRefused:
        _discard(incoming)
        _discard(switching)
        raise
    return any(was == path for was, _went in kept)


def _discard(copy: Path) -> bool:
    """Remove a copy that will not be used. False when something still holds it.

    Never raises: it runs on the way out of a failure, and an error raised here would
    replace the refusal that says why, as it did when a scanner held the copy.
    """
    try:
        copy.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def restore(db_path: Path | str, backup_path: Path | str, *,
            quiet: Callable[[], AbstractContextManager] = nullcontext) -> RunResult:
    """Make a backup live again WITHOUT overwriting the current database.

    The current file is moved aside under a name that says what it is; only then
    does the backup take its place. Nothing is destroyed, so a restore chosen by
    mistake is undone by moving one file back.

    `quiet` keeps the rest of the process off the file while it is switched -- the
    engine's own requests and job worker (`webui.app`) -- and is entered only for the
    switch, never for the copy before it.
    """
    path = Path(db_path)

    # ONLY A BACKUP THIS PRODUCT LISTED, and this is the first thing asked.
    #
    # `backup_path` arrives from the network: the Storage page posts whatever its
    # select holds, and the engine listens on localhost, which any page in the
    # browser can reach. Every other guard below asks whether the file is a
    # HEALTHY ScrapeX warehouse — none of them asks whether it is one of OURS, so
    # without this an arbitrary path could be named, and the refusals told the
    # caller whether it existed.
    #
    # The permitted set comes from `list_backups`, which is also what fills the
    # select, so the rule cannot drift away from the offer: one function decides
    # what a backup is. A file that vanished between the listing and the click
    # lands here too, and gets the same answer, which is the right one for both —
    # refresh the list and pick again.
    try:
        source = listed_backup(backup_path, list_backups(path))
    except OSError:
        source = None
    if source is None:
        raise StorageRefused(
            "ScrapeX restores only a backup it listed for this database. Reopen "
            "the Storage page to refresh the list, then pick the backup again.")
    displaced = put_in_place(path, source, quiet=quiet)
    detail = f"Restored from {source.name}."
    if displaced:
        detail += (f" The database that was here is still on disk as "
                   f"{displaced.name} — delete it yourself once you have "
                   "confirmed the restore.")
    return RunResult(ok=True, location=str(path), detail=detail)


def put_in_place(path: Path, source: Path, *,
                 quiet: Callable[[], AbstractContextManager] = nullcontext) -> Path | None:
    """Make `source` the live database at `path`. Returns where the old one was kept.

    The restore itself, for the panel's route and for `scrapex restore-database` alike,
    so both accept the same backups (#2035): the command line opened the copy with
    `EngineDatabase.connect()`, which demands this build's exact schema, and refused
    his 26 October bundle that the route restored. A backup only behind this build is
    restorable, and the engine's next start upgrades it.

    WHO MAY NAME `source` IS THE CALLER'S QUESTION. The route accepts only a backup it
    listed, because a path posted to it can come from any page in the browser; the
    command line is a person naming a file on their own machine.
    """
    try:
        if Path(source).resolve() == path.resolve():
            raise StorageRefused("The selected backup is already the live database.")
    except OSError:
        pass
    # NOT OVER A SWITCH THAT NEVER FINISHED. Its live name is empty, so this would fill it
    # and leave his database under a name nothing lists, with nothing said (#2041).
    if said := put_back_sentence(path):
        raise StorageRefused(said)
    # health() now answers BOTH questions — can SQLite read this file, and may
    # ScrapeX interpret it — so one refusal covers a corrupt backup, a foreign
    # database, and one written by a newer engine.
    verdict = health(source)
    if not verdict["ok"]:
        raise StorageRefused(
            f"That backup does not pass a health check ({verdict['status']}): "
            f"{verdict['detail']} ScrapeX will not put it in place.")
    if free_space(path.parent) < _size(source) * FREE_SPACE_MARGIN:
        raise StorageRefused(f"Not enough free space in {path.parent} to restore.")

    # Copy and validate while the current warehouse remains authoritative. Only
    # a fully copied, re-checked file is allowed to reach the switch below.
    incoming = path.with_name(path.name + _RESTORE_INCOMING)
    incoming.unlink(missing_ok=True)
    try:
        shutil.copy2(source, incoming)
    except OSError:
        incoming.unlink(missing_ok=True)
        raise
    copied_verdict = health(incoming)
    if not copied_verdict["ok"] or not _same_contents(source, incoming):
        incoming.unlink(missing_ok=True)
        raise StorageRefused(
            "The copied backup did not pass verification. Try an older backup or "
            "another storage device. Nothing was changed."
        )

    displaced = path.with_name(f"{path.stem}.replaced-{settings.file_stamp()}{path.suffix}")
    # Unguarded, a refused switch escaped as a bare 500 and stranded a full-size copy
    # of the warehouse at .restore-incoming that nothing ever counted: whatever
    # stops it -- the switch, or `quiet` refusing to clear the way -- removes the copy.
    try:
        with quiet():
            kept = _switch(path, incoming, displaced)
    except BaseException:
        _discard(incoming)        # never raises, so the refusal is what he is told
        raise
    return displaced if kept else None


def start_fresh(db_path: Path | str,
                initialize: Callable[[Path], None], *,
                quiet: Callable[[], AbstractContextManager] = nullcontext) -> RunResult:
    """Put an EMPTY warehouse in place. The full one is sealed aside, not erased.

    Restore's shape exactly, with the incoming file built by `initialize`
    (the caller supplies the migration stream — storage knows files,
    not schemas) instead of copied from a backup. The displaced database keeps
    every row and is named like a backup on purpose: it appears in the Restore
    picker, so undoing a reset is the same one click as any other restore.

    Same commit discipline as restore, through the same `_switch` and the same
    `quiet`: the switch is the only destructive-LOOKING step and it is a rename; on
    failure the original is put back and nothing has changed.
    """
    path = Path(db_path)
    if said := put_back_sentence(path):        # as `put_in_place`: not over one unfinished
        raise StorageRefused(said)
    incoming = path.with_name(path.name + ".fresh-incoming")
    incoming.unlink(missing_ok=True)
    try:
        initialize(incoming)
    except Exception:
        incoming.unlink(missing_ok=True)
        raise
    verdict = health(incoming)
    if not verdict["ok"]:
        incoming.unlink(missing_ok=True)
        raise StorageRefused(
            f"The fresh database did not pass a health check ({verdict['status']}): "
            f"{verdict['detail']} The current database was not touched.")

    displaced = path.with_name(
        f"{path.stem}.reset-backup-{settings.file_stamp()}{path.suffix}")
    try:
        with quiet():
            kept = _switch(path, incoming, displaced)
    except BaseException:
        _discard(incoming)        # never raises, so the refusal is what he is told
        raise
    detail = "Started fresh with an empty database."
    if kept:
        detail += (f" Everything that was here is intact in "
                   f"{displaced.name}, listed under Restore — restoring "
                   "it undoes this completely.")
    return RunResult(ok=True, location=str(path), detail=detail)


# ---- maintenance -------------------------------------------------------------

def repair(db_path: Path | str) -> RunResult:
    """Rebuild indexes and refresh planner statistics.

    Repair here never rewrites rows. If SQLite reports structural damage the
    honest answer is a restore from backup, and this says so rather than
    pretending an index rebuild fixed a corrupt page.
    """
    path = Path(db_path)
    verdict = health(path)
    if verdict["status"] in {"missing", "unreadable", "not_scrapex", "incompatible"}:
        raise StorageRefused(
            f"Refusing to repair {path.name}: {verdict['detail']}"
        )
    conn = dbmod.connect(path)
    try:
        conn.execute("REINDEX")
        conn.execute("PRAGMA optimize")
        # `PRAGMA optimize` only analyses tables THIS connection has queried,
        # and before SQLite 3.46 it never analyses one that has no statistics
        # yet. This connection has issued no queries, so on SQLite 3.45 —
        # ubuntu-24.04's, which is what CI runs — it analysed nothing at all,
        # and the "statistics refreshed" reported below was simply not true.
        #
        # ANALYZE is the unconditional form. Run it only when optimize left
        # nothing behind, so a newer SQLite keeps its cheaper incremental path
        # and this costs nothing where it is already correct.
        if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone():
            conn.execute("ANALYZE")
        conn.commit()
    finally:
        conn.close()
    if verdict["ok"]:
        return RunResult(ok=True, location=str(path),
                         detail="Indexes rebuilt and statistics refreshed. "
                                "The database was already healthy.")
    return RunResult(
        ok=False, location=str(path),
        detail="Indexes were rebuilt, but SQLite still reports damage: "
               f"{'; '.join(verdict['problems'][:3])}. Restore from a backup — "
               "an index rebuild cannot recover damaged pages.")


def compact(conn: sqlite3.Connection, db_path: Path | str) -> RunResult:
    """VACUUM: reclaim free pages in place.

    Safe and non-destructive — SQLite rewrites the file with the same rows. It
    needs room for a second copy while it runs, so the space is checked first.
    """
    path = Path(db_path)
    # Measure AFTER a checkpoint. This product runs in WAL mode, where recent
    # writes sit in the -wal file: reading the main file first reports a size
    # that has not caught up yet, so a real reduction could be reported as
    # growth — or a no-op as a saving.
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before = _size(path)
    if free_space(path.parent) < before * FREE_SPACE_MARGIN:
        raise StorageRefused(
            f"Compacting rewrites the database, so it needs about {before:,} bytes "
            f"free in {path.parent} while it runs. Free some space first.")
    conn.execute("VACUUM")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    after = _size(path)
    result = RunResult(
        ok=True, location=str(path),
        detail=(f"Compacted: {before:,} -> {after:,} bytes "
                f"({max(0, before - after):,} returned to the disk)."
                if after < before else
                f"Compacted. The file was already tightly packed ({after:,} bytes)."))
    settings.set_state(conn, "storage_last", result.as_state())
    return result


def export_database(conn: sqlite3.Connection, db_path: Path | str,
                    dest_dir: Path | str) -> RunResult:
    """A consistent copy in a folder of the owner's choosing."""
    path, destination = Path(db_path), Path(dest_dir).expanduser()
    if not path.exists():
        raise StorageRefused("There is no database to export yet.")
    try:
        destination.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageRefused(f"ScrapeX cannot create {destination}: {exc}")
    if free_space(destination) < _size(path) * FREE_SPACE_MARGIN:
        raise StorageRefused(f"Not enough free space in {destination}.")

    made = backup_database(path, tag="export")
    target = destination / made.name
    os.replace(made, target)
    return RunResult(ok=True, location=str(target),
                     detail=f"Exported {_size(target):,} bytes to {target}.")


# ---- moving the warehouse ----------------------------------------------------

@dataclass
class MoveCheck:
    ok: bool
    reason: str = ""
    warning: str = ""
    resumable: bool = False          # a verified copy from an interrupted move


def _is_stranded_copy(source: Path, candidate: Path) -> bool:
    """Is this the copy an interrupted move already made, rather than someone
    else's database? Judged on content, never on the filename.

    `health` covers warehouse identity as well as readability, so a foreign
    database sitting at the destination can never be mistaken for our own.
    """
    return health(candidate)["ok"] and _same_contents(source, candidate)


def check_move(db_path: Path | str, new_dir: Path | str) -> MoveCheck:
    """Everything that can refuse a move, decided before anything is written."""
    path, target = Path(db_path), Path(new_dir).expanduser()
    destination = target / path.name

    if target == path.parent:
        return MoveCheck(False, "The database is already in that folder.")
    try:
        if path.parent.resolve() in target.resolve().parents or \
           target.resolve() in path.parent.resolve().parents:
            return MoveCheck(False, "Choose a folder that is not inside the current "
                                    "database folder, and does not contain it.")
    except OSError:
        pass

    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".scrapex-write-probe"
        probe.write_bytes(b"scrapex")
        if probe.read_bytes() != b"scrapex":
            raise OSError("readback mismatch")
        probe.unlink()
    except OSError as exc:
        return MoveCheck(False, f"ScrapeX cannot write to {target} ({exc}). Choose a "
                                "folder you own, or fix its permissions.")

    if destination.exists():
        # A previous move that died between the file landing and the pointer
        # write leaves a complete, verified copy here. Refusing outright would
        # permanently block the retry and leave the owner staring at a folder
        # they were told not to touch — so offer to finish instead.
        if _is_stranded_copy(path, destination):
            return MoveCheck(True, resumable=True,
                             warning="A complete copy from an interrupted move is "
                                     f"already at {destination}. Moving again will "
                                     "finish that switch rather than copy it twice.")
        return MoveCheck(False, f"A database already exists at {destination}. ScrapeX "
                                "will not overwrite it. Move or rename it first, or "
                                "pick another folder.")

    needed = int(_size(path) * FREE_SPACE_MARGIN)
    available, unread = free_space_or_why(target)
    if available < needed:
        if unread:
            return MoveCheck(False, "ScrapeX could not read how much space is free in "
                                    f"{target} ({unread}), and the move needs about "
                                    f"{needed:,} bytes.")
        return MoveCheck(False, f"{target} has {available:,} bytes free but the move "
                                f"needs about {needed:,}.")

    verdict = health(path)
    if not verdict["ok"] and verdict["status"] != "missing":
        return MoveCheck(False, "The database does not pass a health check "
                                f"({verdict['status']}). Run Repair or restore a "
                                "backup before moving it.")

    kind = drive_kind(target)
    warning = ""
    if kind in {"removable", "network"}:
        warning = (f"{target} looks like a {kind} drive. If it is disconnected while "
                   "ScrapeX is running, the database becomes unreadable and a crawl "
                   "in progress will fail.")
    return MoveCheck(True, warning=warning)


def migrate_location(db_path: Path | str, new_dir: Path | str, *,
                     progress=None) -> RunResult:
    """Move the warehouse, committing on the pointer write and never before.

    Ordering: copy, verify, commit, tidy. Steps before the commit are undone by
    deleting a file this function created; the commit is a single atomic write;
    the step after it is cosmetic. The original is renamed aside, never deleted.
    """
    path, target = Path(db_path), Path(new_dir).expanduser()
    check = check_move(path, target)
    if not check.ok:
        raise StorageRefused(check.reason)
    destination = target / path.name
    incoming = target / (path.name + ".incoming")

    def step(name: str, done: int = 0, total: int = 0) -> None:
        if progress is not None:
            progress({"step": name, "done": done, "total": total})

    if check.resumable:
        # The copy already exists and already matched. Finishing is just the
        # commit, and repeating the copy would only risk a fresh failure.
        step("switching")
        commit_live_database(destination, previous=path)
        _retire(path, "moved", destination)
        return RunResult(ok=True, location=str(destination),
                         detail=f"Finished an interrupted move to {destination}. The "
                                "copy that was already there is now the live database.")

    step("backing up")
    rollback_copy = backup_database(path, tag="move")

    step("copying")
    incoming.unlink(missing_ok=True)
    source_conn = sqlite3.connect(str(path))
    try:
        target_conn = sqlite3.connect(str(incoming))
        try:
            def on_progress(status, remaining, total):
                step("copying", done=total - remaining, total=total)

            with target_conn:
                source_conn.backup(target_conn, pages=2048, progress=on_progress)
        finally:
            target_conn.close()
    except Exception:
        incoming.unlink(missing_ok=True)   # ours, never live, safe to remove
        raise
    finally:
        source_conn.close()

    step("verifying")
    verdict = health(incoming)
    if not verdict["ok"] or not _same_contents(path, incoming):
        incoming.unlink(missing_ok=True)
        raise StorageRefused(
            "The copy did not match the original, so nothing was moved. The "
            f"database is still at {path}. A rollback copy is at {rollback_copy}.")

    os.replace(incoming, destination)      # atomic within the volume
    step("switching")
    commit_live_database(destination, previous=path)   # ---- the commit point ----

    step("tidying")
    left_behind, marked = _retire(path, "moved", destination)
    return RunResult(
        ok=True, location=str(destination),
        detail=(f"Moved to {destination}. The old database is still on disk as "
                f"{Path(left_behind).name} and is marked inside as superseded, so "
                "it can never be opened as the live warehouse by accident. Delete "
                "it yourself once you have confirmed everything works."
                if marked else
                " Its contents are intact, but ScrapeX could not mark it as "
                "superseded — do not point ScrapeX back at it by hand."))


def drain_wal(db_path: Path | str) -> bool:
    """Fold a database's write-ahead log into the file itself.

    WHY THIS EXISTS, and it is not housekeeping.

    Every connection here is WAL-mode (`db.connect` sets `PRAGMA journal_mode =
    WAL`), and SQLite only folds the log back into the main file when the LAST
    connection closes. During a compaction or a move the caller still holds the
    warehouse open, so nothing folds — and measured on a real warehouse at the
    moment of sealing, the main file was 4 KB while the log was 1.7 MB. The
    whole warehouse was in the log.

    That is what made the two lines below a DATA-LOSS bug: `_retire` renamed the
    main file and then deleted the `-wal` beside it. On Windows the rename fails
    (the caller's open handle blocks it) so the log survived and nobody noticed.
    On macOS and Linux the rename SUCCEEDS while handles are open, the log is
    orphaned by the new name and then unlinked, and the archive `compaction.py`
    promises never to delete becomes a husk with no schema, no seal and no rows.

    Returns True when the log is drained and the file stands alone. False when
    SQLite reported the checkpoint BUSY — another connection is mid-read, the
    log still holds rows, and the file must not be renamed away from it — and
    False when SQLite cannot read the file at all (`_fold_log` tells the two
    apart, for the callers that must).
    """
    return _fold_log(Path(db_path)) == "folded"


def _fold_log(path: Path) -> str:
    """`drain_wal`, saying which of its answers it is: "folded", "busy" or "unreadable".

    A restore cannot treat the last two alike (#2035): a reader in the way is a
    refusal, but a file SQLite cannot read is exactly what a restore replaces, and
    its log goes aside WITH it rather than being folded.
    """
    try:
        conn = sqlite3.connect(str(path))
    except sqlite3.DatabaseError as exc:
        return "busy" if dbmod.another_app_holds_it(exc) else "unreadable"
    try:
        row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        # (busy, log_pages, checkpointed_pages). `busy` is 1 when the checkpoint
        # could not run to completion — the one answer that must stop a rename.
        if not row:
            return "unreadable"
        return "busy" if row[0] != 0 else "folded"
    except sqlite3.DatabaseError as exc:
        # A FILE ANOTHER PROGRAM HAS LOCKED IS BUSY, NOT UNREADABLE: "database is
        # locked" is the SQLITE_BUSY family, asked by its code. Called unreadable, its
        # log would be carried aside under a program that is writing to it.
        return "busy" if dbmod.another_app_holds_it(exc) else "unreadable"
    finally:
        conn.close()


def _retire(path: Path, reason: str, successor: Path) -> tuple[str, bool]:
    """Mark a superseded database, then TRY to rename it. Returns where it is.

    The mark is what matters and always happens; the rename is cosmetic and
    fails routinely on Windows, where the caller's own open handle blocks it.
    Relying on the rename alone left a superseded database sitting at the
    default path, ready to be opened as live if the pointer were ever lost.

    THE ORDER IS THE POINT: drain the log BEFORE renaming. A rename carries one
    file, and until the log is folded in that file is not the archive — see
    `drain_wal`. If the log cannot be drained the file stays exactly where it
    is: a superseded database that still READS is worth more than a tidy name
    over an empty one, and the seal inside it is what the guards actually read.
    """
    marked = mark_sealed(path, reason, successor)
    if not drain_wal(path):
        return str(path), marked
    retired = path.with_name(
        f"{path.stem}.{reason}-{settings.file_stamp()}{path.suffix}")
    try:
        os.replace(path, retired)
        for suffix in ("-wal", "-shm"):
            path.with_name(path.name + suffix).unlink(missing_ok=True)
        return str(retired), marked
    except OSError:
        return str(path), marked


def _same_contents(src: Path, dst: Path) -> bool:
    """Every user table and row count agrees, including future generic data.

    A fixed table allowlist silently stopped protecting data as soon as a new
    migration added a first-class dataset. Schema names come from SQLite itself;
    values remain parameterized and identifiers are quoted before use.
    """
    try:
        a, b = sqlite3.connect(str(src)), sqlite3.connect(str(dst))
    except sqlite3.DatabaseError:
        return False
    try:
        table_sql = (
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        tables_a = [row[0] for row in a.execute(table_sql)]
        tables_b = [row[0] for row in b.execute(table_sql)]
        if tables_a != tables_b:
            return False
        for table in tables_a:
            quoted = table.replace('"', '""')
            count_sql = f'SELECT COUNT(*) FROM "{quoted}"'
            if a.execute(count_sql).fetchone()[0] != b.execute(count_sql).fetchone()[0]:
                return False
        return a.execute("PRAGMA user_version").fetchone()[0] == \
            b.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.DatabaseError:
        return False
    finally:
        a.close()
        b.close()


# ---- the status the interface renders ----------------------------------------

def storage_status(conn: sqlite3.Connection, db_path: Path | str) -> dict:
    path = Path(db_path)
    folder = backup_folder(conn, path)
    sizes = measure(path, folder)
    # THE NARROW QUESTION, BECAUSE THIS ROUTE IS DRAWN ON PAGE OPEN. `health`'s
    # docstring carries the measurement: the two corruption pragmas are 5.68 s of a
    # 5.73 s call on a 2 GB warehouse, against the 5,000 ms deadline the panel gives
    # `/api/storage` -- so the whole page failed rather than the scan being slow. The
    # wide verdict is `POST /api/storage/integrity`, and `integrity_checked` on this one
    # is what lets a page say which answer it is holding.
    verdict = health(path, integrity=False)
    found = settings.get_state(conn, "storage_integrity") or {}
    ready = bool(verdict["ok"]) and found.get("ok", True) is not False
    return {
        "key": "local_storage",
        "label": "Local storage",
        # A FINDING NOBODY HAS CLEARED STILL COUNTS. The routine verdict no longer looks
        # for corruption, so on its own it would report a file the owner was told last
        # week was damaged as ready -- "Enabled" on the same screen that said "damaged".
        # The last WIDE verdict is the last thing anybody actually learned about this
        # file, and it holds until another check replaces it.
        "ready": ready,
        "blocker": "" if ready else (verdict["detail"] if not verdict["ok"]
                                     else str(found.get("detail", ""))),
        "path": str(path),
        "folder": str(path.parent),
        "pointer": str(read_pointer()) if read_pointer() else "",
        "drive_kind": drive_kind(path.parent),
        "sizes": sizes,
        "health": verdict,
        "backups": list_backups(path, folder),
        # THE ZIPS BESIDE THEM, AS A SEPARATE LIST. A bundle has to be unpacked
        # before `restore` will look at it, so offering the two in one list would
        # put a Restore button on a file that route refuses.
        "bundles": list_bundles(path, folder),
        "backup_folder": str(folder),
        "space_warning": space_warning(path),
        "last": settings.get_state(conn, "storage_last"),
        "migration": settings.get_state(conn, "storage_migration"),
        # THE LAST WIDE VERDICT, so a page can say WHEN corruption was last looked for
        # rather than leaving the reader to assume it just was.
        "integrity": settings.get_state(conn, "storage_integrity"),
        # AND THE LAST COPY THAT WAS CHECKED, for the same reason one step further
        # out: until this existed, `0 restore errors` was not a measurement but an
        # assumption -- no copy had ever been opened to find out. It carries the
        # path it checked, so a reader can tell a verdict about THIS copy from a
        # verdict about another one.
        "copy_check": settings.get_state(conn, "storage_copy_check"),
        # THE SCHEMA, BECAUSE THE PANEL'S DATABASE PAGE HAS TO SAY MORE THAN "HEALTHY".
        # `_about` reported these to the ENGINE'S OWN WEB PAGE and nowhere else, so the
        # panel could show the file's size and its health and not the one number that
        # decides whether the owner has an upgrade to press. `R-81`: the panel is the
        # only interface, so a fact only the web page carries is a fact he does not have.
        #
        # BOTH NUMBERS, NOT A BOOLEAN. "behind" is a comparison the reader can make and
        # a flag is not: `v17 of v18` says how far and which way, and a build that
        # somehow sits BELOW its own file says so instead of quietly reading as fine.
        # `pending` names the files rather than counting them, because the answer to
        # "what would pressing it do" is their names.
        "schema": _schema_facts(conn),
    }


def _schema_facts(conn: sqlite3.Connection) -> dict:
    """What version this database is at, what this build expects, and what is waiting.

    READ THROUGH `db`, NEVER RE-DERIVED. `schema_version` is one PRAGMA and
    `pending_migrations` is the stream comparison `EngineDatabase` itself uses to decide
    whether to migrate -- so this route reports the same answer the upgrade would act on
    rather than a second opinion about it.

    A FAULT HERE IS NOT A FAULT OF THE PAGE. An unreadable ledger is reported by
    `health` above with its own detail; this returns what it can and leaves the rest
    empty, because a storage page that 500s tells the owner less than one that shows a
    size and admits it could not read a version.
    """
    from . import db as dbmod

    facts: dict = {"version": None, "expected": None, "pending": []}
    try:
        facts["expected"] = dbmod.declared_schema_version(dbmod.SCHEMA_FILE)
        stream = dbmod._migration_files()
        if stream:
            facts["expected"] = max(number for number, _path in stream)
    except (OSError, ValueError):
        pass
    try:
        facts["version"] = dbmod.schema_version(conn)
        facts["pending"] = [name for _number, name in dbmod.pending_migrations(conn)]
    except (sqlite3.DatabaseError, OSError, ValueError):
        pass
    return facts


def wipe_source(conn: sqlite3.Connection, db_path: Path | str,
                source_key: str) -> RunResult:
    """Erase everything one source ever ingested. The registration survives.

    Exists for exactly one situation: a source's stored rows were collected
    under semantics the owner has since changed (GPP's USD conversions versus
    the published local price), and letting the two meanings share offers would
    record fictional price jumps. The owner decided a clean recrawl over
    identity surgery; this is that decision, made loud and reversible.

    Reversible because a BACKUP IS TAKEN FIRST, unconditionally — a wipe that
    cannot be undone is not a dev tool, it is a trap. The append-only trigger
    on price_observation is dropped and recreated FROM ITS OWN STORED SQL
    inside the same transaction, so the guard cannot come back different from
    how it was, and no other connection ever sees the table unguarded.
    """
    source_id = conn.execute(
        "SELECT source_id FROM source_site WHERE source_key = ?",
        (source_key,)).fetchone()
    if source_id is None:
        raise StorageRefused(f"No source named {source_key!r} has ever ingested here.")
    source_id = source_id[0]

    backup = backup_now(conn, db_path, tag=f"pre-wipe-{source_key}")
    # backup_now records its own state, which leaves sqlite3's implicit
    # transaction open; the explicit BEGIN below needs a clean slate.
    conn.commit()

    guard = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='trigger' "
        "AND name='trg_price_obs_no_delete'").fetchone()
    products = "SELECT source_product_id FROM source_product WHERE source_id = ?"
    variants = ("SELECT source_variant_id FROM source_variant WHERE "
                f"source_product_id IN ({products})")
    offers = ("SELECT offer_id FROM source_offer WHERE "
              f"source_variant_id IN ({variants})")
    counts: dict[str, int] = {}
    try:
        conn.execute("BEGIN IMMEDIATE")
        if guard:
            conn.execute("DROP TRIGGER trg_price_obs_no_delete")
        for table, where in (
            ("change_event", f"source_product_id IN ({products})"),
            ("price_period", f"offer_id IN ({offers})"),
            ("offer_state", f"offer_id IN ({offers})"),
            ("price_observation", f"offer_id IN ({offers})"),
            ("source_offer", f"source_variant_id IN ({variants})"),
            ("source_variant_match", f"source_variant_id IN ({variants})"),
            ("source_product_match", f"source_product_id IN ({products})"),
            ("identity_alias", f"source_product_id IN ({products})"),
            # Added with migration 0024; forgetting a child here fails the whole
            # wipe on its FOREIGN KEY — which is the correct failure mode, and
            # exactly what happened live the first time.
            ("source_product_attribute", f"source_product_id IN ({products})"),
            ("source_variant", f"source_product_id IN ({products})"),
            ("source_product", "source_id = ?"),
        ):
            cur = conn.execute(f"DELETE FROM {table} WHERE {where}", (source_id,))
            counts[table] = cur.rowcount
        if guard:
            conn.execute(guard[0])
        conn.commit()
    except BaseException:
        conn.rollback()
        raise

    wiped = ", ".join(f"{name} {n}" for name, n in counts.items() if n)
    result = RunResult(
        ok=True, rows=sum(counts.values()), location=backup.location,
        detail=(f"Wiped {source_key}: {wiped or 'nothing to delete'}. "
                f"Backup first: {backup.location}"))
    settings.set_state(conn, "storage_last", result.as_state())
    return result

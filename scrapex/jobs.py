"""Job store + background worker (spec sections 4, 23, 24, 25).

The side panel NEVER owns or executes a crawl: it enqueues a job and polls. A
single worker thread owns execution, so writes stay serialized (A10 single-writer)
while API requests only do short reads and control writes.

Everything needed to recover after the panel closes lives in crawl_job — status,
stage, progress, counters, checkpoint, and the owner's pause/cancel intent. The
worker applies that intent only at a SAFE BOUNDARY (between sources), never
mid-write, so a pause can never tear a half-ingested source.

`run_job_once` is the testable seam: fully synchronous, no threads, with the
capture step injected. JobRunner is a thin thread loop on top of it.
"""
from __future__ import annotations

import importlib
import json
import re
import sqlite3
import sys
import threading
import traceback
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import db as dbmod
from .archive import backup_database
from .capture import CaptureResult, capture_source
from .connectors.base import (
    CrawlBlocked,
    CrawlInterrupted,
    HostRefused,
    stopped_because,
    stopped_brief,
)
from .ingest import canary_breach, previous_rows_seen
from .payload import utc_now_iso
from .vocab import (
    LIVE_WORKER_STATUSES,
    SETTLED_WITHOUT_ITS_WORKER,
    TERMINAL_JOB_STATUSES,
    WORKER_HELD_STATUSES,
    JobControl,
    JobStage,
    JobStatus,
    LogLevel,
    RunMode,
)

_COUNTER_FIELDS = ("observations", "duplicates", "products", "variants",
                   "attributes", "skipped_ignored", "rejected_out_of_scope")

#: `job_kind` -> `(module, attribute)` for the kinds that are NOT the price crawl.
#:
#: THE PRICE CRAWL IS THE ABSENT ENTRY, deliberately: `run_job_once` takes a manifest,
#: an injected capture, a backup, a connect factory and an admission, so it does not fit
#: `(conn, job_ref)` and pretending it did would mean five parameters travelling through
#: a table that has nowhere to put them. `runner_for` returning `None` MEANS the price
#: path, and `_start_job` reads it that way.
#:
#: RESOLVED ON USE. `enrichment.service` imports this module, so naming these at module
#: scope is a cycle -- which `_start_job` already worked around with a function-local
#: import. Paths also keep `import scrapex.jobs` from pulling the enrichment providers
#: and an HTTP fetcher into every process that only wants to read a job row.
#:
#: THE CONTRACT IS `(conn, job_ref, admission=None)` SINCE 2026-09-03, AND THE THIRD
#: ARGUMENT IS NOT OPTIONAL IN SPIRIT. It was `(conn, job_ref)`, so `_start_job` handed
#: the cross-job admission to `run_job_once` and to nothing else -- and `directory_crawl`
#: is a job that fetches one site at a fixed pace, which is exactly what the per-host
#: reservation exists for. Measured on his warehouse: `job_capacity` is 3, so two
#: `muqawil_org` jobs would have run together at 1.0 s each and doubled the request rate.
#: `OP-128`, `R-21`, `SR-8`.
#:
#: A RUNNER MAY IGNORE IT, and one does -- see `run_enrichment_job_once`. What it may not
#: do is fail to ACCEPT it, because then the dispatch cannot offer it and the omission is
#: invisible again.
SPECIALISED_RUNNERS: dict[str, tuple[str, str]] = {
    "organization_enrichment": (".enrichment.service", "run_enrichment_job_once"),
    "directory_crawl": (".directoryjob", "run_directory_crawl_job_once"),
    "dataset_interpret": (".datasetjob", "run_dataset_interpret_job_once"),
    "profile_crawl": (".profilejob", "run_profile_crawl_job_once"),
    "tender_crawl": (".tenderjob", "run_tender_crawl_job_once"),
}

#: DERIVED, NEVER LISTED TWICE. This used to be a literal set of the same strings a
#: thousand lines above the branch that dispatched them, so a kind added to one and
#: forgotten in the other was either refused at the door or handed to the price
#: collector in silence.
JOB_KINDS = frozenset({"crawl", *SPECIALISED_RUNNERS})


def runner_for(job_kind: str):
    """The function that runs one job of this kind, or `None` for the price crawl."""
    target = SPECIALISED_RUNNERS.get(job_kind)
    if target is None:
        return None
    module, attribute = target
    return getattr(importlib.import_module(module, __package__), attribute)


# ---- store -------------------------------------------------------------------

def create_job(conn: sqlite3.Connection, source_keys: Iterable[str],
               run_mode: RunMode | str = RunMode.UPDATE,
               status: JobStatus | str = JobStatus.QUEUED,
               checkpoint: dict | None = None,
               job_kind: str = "crawl",
               *,
               commit: bool = True) -> str:
    """Persist a new job and return its public job_ref.

    `checkpoint` seeds the job with a resume point it did not earn by being
    paused. That is the ONE way a journal outlives the job that filled it: a
    pause writes `partial_source` here, but cancelling the paused job — or a
    runtime that dies — leaves the kept pages on disk with no non-terminal job
    left to carry them. Without this, resume was reachable only for as long as
    the original job stayed alive, which is exactly how 871 elburoj pages ended
    up stranded.

    `commit=False` lets a caller attach job-specific rows and an immutable work
    snapshot in the same transaction. Ordinary crawl callers retain the
    historical immediate-commit behavior.
    """
    keys = [str(k) for k in source_keys]
    if not keys:
        raise ValueError("a job needs at least one source_key")
    if job_kind not in JOB_KINDS:
        raise ValueError(f"unknown job kind {job_kind!r}")
    job_ref = f"job_{uuid.uuid4().hex[:12]}"
    columns = {row[1] for row in conn.execute("PRAGMA table_info(crawl_job)")}
    if "job_kind" in columns:
        conn.execute(
            "INSERT INTO crawl_job (job_ref, run_mode, status, source_keys, "
            "progress_total, checkpoint_json, job_kind) VALUES (?,?,?,?,?,?,?)",
            (job_ref, str(run_mode), str(status), json.dumps(keys), len(keys),
             json.dumps(checkpoint) if checkpoint else None, job_kind),
        )
    else:
        if job_kind != "crawl":
            raise ValueError(
                "organization enrichment needs the current Engine database schema"
            )
        conn.execute(
            "INSERT INTO crawl_job (job_ref, run_mode, status, source_keys, "
            "progress_total, checkpoint_json) VALUES (?,?,?,?,?,?)",
            (job_ref, str(run_mode), str(status), json.dumps(keys), len(keys),
             json.dumps(checkpoint) if checkpoint else None),
        )
    if commit:
        conn.commit()
    return job_ref


def get_job(conn: sqlite3.Connection, job_ref: str) -> dict | None:
    row = conn.execute("SELECT * FROM crawl_job WHERE job_ref = ?", (job_ref,)).fetchone()
    return _as_job(row) if row is not None else None


def list_jobs(conn: sqlite3.Connection, limit: int = 20, active_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM crawl_job"
    params: tuple = ()
    if active_only:
        marks = ",".join("?" for _ in TERMINAL_JOB_STATUSES)
        sql += f" WHERE status NOT IN ({marks})"
        params = tuple(s.value for s in TERMINAL_JOB_STATUSES)
    sql += " ORDER BY job_id DESC LIMIT ?"
    return [_as_job(r) for r in conn.execute(sql, (*params, limit))]


def held_job_refs(db_path) -> list[str]:
    """The jobs the warehouse itself says a worker is still in (`LIVE_WORKER_STATUSES`).

    Asked before a switch replaces the file (#2035): a crawl in another process holds
    it, and this runtime's `JobRunner.running_jobs()` cannot see one. A job that worker
    is still pausing or cancelling holds it too, until its next boundary. A queued or
    paused job holds nothing and goes aside with the file it is in (#2042).

    READ WITHOUT VERIFYING THE FILE, because the file being replaced may be behind this
    build or damaged, and a verified open refuses both -- the very cases a restore is
    for. A file SQLite cannot read has no job anyone is running in it, so it answers
    none rather than refusing the restore that replaces it; a file another program has
    locked answers none here too, and the switch's own fold then refuses it as busy.
    """
    path = Path(db_path)
    if not path.is_file():
        return []
    marks = ",".join("?" for _ in LIVE_WORKER_STATUSES)
    try:
        with closing(sqlite3.connect(str(path))) as conn:
            return [row[0] for row in conn.execute(
                f"SELECT job_ref FROM crawl_job WHERE status IN ({marks}) ORDER BY job_id",
                tuple(sorted(LIVE_WORKER_STATUSES)))]
    except sqlite3.DatabaseError:
        return []


def set_control(conn: sqlite3.Connection, job_ref: str, control: JobControl | str) -> bool:
    """Record the owner's intent. Returns False for an unknown or finished job.

    A job the worker is ACTUALLY HOLDING gets a transitional status and settles at
    its next safe boundary. A job the worker is NOT holding is settled RIGHT HERE.

    That distinction is load-bearing: the worker only ever picks up `queued`, so
    parking a queued job in `cancelling` would strand it in a non-terminal status
    forever — and because `_source_is_busy` treats any non-terminal job as busy,
    that source's schedules would silently stop firing for good.

    The write is a compare-and-swap on the status we read, so a job that reaches a
    terminal state concurrently can never be resurrected by a late control click.
    """
    job = get_job(conn, job_ref)
    if job is None or job["status"] in {s.value for s in TERMINAL_JOB_STATUSES}:
        return False

    control = JobControl(str(control))
    current = job["status"]
    held = current in WORKER_HELD_STATUSES

    # RESUME IS ONLY MEANINGFUL ON A PAUSED JOB, and nothing checked that. The panel held
    # the whole status->control rule by itself (`extension/jobsview.js`'s `controlsFor`),
    # and the compare-and-swap below swaps on the status read two lines up -- inside this
    # same call -- so it cannot see a caller working from a stale draw.
    #
    # THE JOBS PAGE MADE THAT STALENESS A DESIGN PROPERTY: it has no poll, while the
    # mini-player above it repolls every 1.5s and draws its own Resume for the same job.
    # Press the stale row after resuming from the player and a RUNNING job was recorded
    # as QUEUED -- which re-creates the defect this page exists to fix, because
    # `ADOPTION_ORDER` ranks `queued` below `running` and the player then adopts a
    # different job than the one doing the work.
    #
    # Refusing here returns False, which the route already turns into the 409 the panel
    # already reports. The rule lives once, where the write happens.
    if control is JobControl.RESUME and current != JobStatus.PAUSED.value:
        return False

    if control is JobControl.RESUME:
        target, next_control, finishing = JobStatus.QUEUED, JobControl.NONE, False
    elif control is JobControl.CANCEL:
        target, next_control, finishing = (
            (JobStatus.CANCELLING, JobControl.CANCEL, False) if held
            else (JobStatus.CANCELLED, JobControl.NONE, True))
    elif control is JobControl.PAUSE:
        target, next_control, finishing = (
            (JobStatus.PAUSING, JobControl.PAUSE, False) if held
            else (JobStatus.PAUSED, JobControl.NONE, False))
    else:  # NONE — just clear a pending intent
        target, next_control, finishing = JobStatus(current), JobControl.NONE, False

    sql = "UPDATE crawl_job SET status = ?, control = ?"
    params: list = [target.value, next_control.value]
    if finishing:
        sql += ", finished_at = ?"
        params.append(utc_now_iso())
    sql += " WHERE job_ref = ? AND status = ?"     # compare-and-swap
    params += [job_ref, current]

    cur = conn.execute(sql, params)
    conn.commit()
    return cur.rowcount == 1


def append_log(conn: sqlite3.Connection, job_id: int, message: str,
               level: LogLevel | str = LogLevel.INFO, source_key: str | None = None) -> None:
    conn.execute(
        "INSERT INTO job_log_entry (job_id, level, source_key, message) VALUES (?,?,?,?)",
        (job_id, str(level), source_key, message),
    )


def job_logs(conn: sqlite3.Connection, job_ref: str,
             limit: int | None = None) -> list[dict]:
    """The job's log, oldest first. `limit` keeps only the newest that many.

    None means EVERY entry, and that is now the default. A tail was the wrong
    shape for the one job the log exists for: reading why a run went wrong.
    Capped at 200 (here and again in the route), the line that explained a
    failure was thrown away by the display for any run long enough to need it —
    and the panel's own heading called the 200 it was given "the last 200",
    which reads as a complete list.
    """
    sql = ("SELECT l.* FROM job_log_entry l JOIN crawl_job j ON j.job_id = l.job_id "
           "WHERE j.job_ref = ? ORDER BY l.job_log_id DESC")
    params: tuple = (job_ref,)
    if limit is not None:
        sql += " LIMIT ?"
        params += (limit,)
    return [dict(r) for r in reversed(conn.execute(sql, params).fetchall())]


def job_log_count(conn: sqlite3.Connection, job_ref: str) -> int:
    """How many entries this job's log actually holds.

    So a display can state what it is showing OUT OF what exists. A viewer that
    cannot say that is a viewer that cannot be trusted not to be hiding
    something — which is precisely what it was doing.
    """
    row = conn.execute(
        "SELECT COUNT(*) FROM job_log_entry l JOIN crawl_job j ON j.job_id = l.job_id "
        "WHERE j.job_ref = ?", (job_ref,)).fetchone()
    return int(row[0]) if row is not None else 0


# ---- what each source is fetching, and what it is a fraction OF --------------
#
# THE BAR WAS ANSWERING A QUESTION NOBODY ASKED (2026-07-30).
#
# progress_total is the number of SOURCES, so a one-source job reads 0/1 — 0% —
# for its entire duration. Measured: an ELBUROJ run sat at "0% (0/1)" for
# 18m23s while its Requests counter climbed past 1,030 and everything was fine.
# Nothing was broken; the fraction was of the wrong thing.
#
# So each source gets a slot under counters_json.$.sources, carrying the count
# and — the whole point — WHAT THE COUNT IS A FRACTION OF, plus where that
# denominator came from. Three bases, in descending order of what they claim:
#
#   declared  a connector enumerated its frontier before fetching it, so this
#             is a count and not a guess (salla's sitemap, magento's
#             total_pages). Replaces an estimate the moment it arrives.
#   estimate  this source's last SUCCESSFUL run spent this many requests. Dated,
#             and shown as an estimate, because it is one. It improves by itself
#             every crawl, which is exactly what was asked for.
#   measured  the source has finished. Its expectation is now its actual count,
#             because history is not a prediction.
#
# A source with none of the three has `expected: null`, and every screen must
# say the total is not known rather than draw a bar at 0% — that bar is the
# original complaint, and an honest indeterminate one is better than a precise
# lie. A first-ever crawl of a site with no sitemap is genuinely this case.
#
# It lives in counters_json rather than a new column or table because it is a
# counter on the job, migration 0056 is the last one applied, and none of this
# is worth a schema change. _merge_counters never touches this key.
SOURCES_KEY = "sources"

# What may appear in a json path fragment. Deliberately narrower than anything
# SQLite would accept: see _slot_path.
_SOURCE_KEY_SAFE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")


def _slot_path(source_key: str) -> str:
    """The json path for one source's slot.

    Interpolated, not bound: SQLite takes the json PATH as a literal and a bound
    parameter cannot be a path fragment. Safe because source_key is validated
    against ^[A-Z][A-Z0-9_]{2,63}$ before anything reaches the warehouse
    (config.py:21) — no quote, dot or bracket can occur in one. Asserted rather
    than assumed, because the day that regex loosens this becomes injection.
    """
    if not _SOURCE_KEY_SAFE.match(source_key or ""):
        raise ValueError(f"unsafe source_key for a json path: {source_key!r}")
    return f"$.{SOURCES_KEY}.{source_key}"


def record_source_fetch(conn: sqlite3.Connection, job_id: int, source_key: str,
                        **fields) -> None:
    """Merge `fields` into one source's slot, and beat the job's heartbeat.

    The WRITE is a json_set that touches ONLY this source's subtree
    ($.sources.<key>), so two per-host lanes updating DIFFERENT sources from
    their own connections cannot clobber each other however they interleave —
    SQLite applies each json_set to the column's current value. The Python read
    just above is only to carry this source's own prior fields forward (keep
    `expected` when updating `requests`), and it is safe because a source is
    written by exactly one lane: it lives in one host-lane, whose sources run
    strictly in order, and the fetch tick and the boundary update for it are
    sequential on that lane.

    Called from the fetch tick (live, every tenth request) and from the job loop
    at each source boundary. Both go through here so the slot has exactly one
    writer's worth of rules.
    """
    if not fields:
        return
    row = conn.execute("SELECT counters_json FROM crawl_job WHERE job_id = ?",
                       (job_id,)).fetchone()
    if row is None:
        return
    current = json.loads(row[0] or "{}") if row[0] else {}
    slot = dict((current.get(SOURCES_KEY) or {}).get(source_key) or {})
    slot.update(dict(fields.items()))
    conn.execute(
        "UPDATE crawl_job SET last_heartbeat_at = strftime('%Y-%m-%dT%H:%M:%SZ','now'), "
        f"counters_json = json_set(COALESCE(NULLIF(counters_json,''),'{{}}'), "
        f"'{_slot_path(source_key)}', json(?)) WHERE job_id = ?",
        (json.dumps(slot, ensure_ascii=False), job_id))


def _merge_counters_column(conn: sqlite3.Connection, job_id: int,
                           counters: dict) -> None:
    """Write the aggregate counters WITHOUT erasing the per-source slots.

    The slots live in the same JSON column, written by a different statement
    (and, with per-host lanes, by a different thread on a different connection).
    A plain `counters_json = ?` here would take the whole column with an
    in-memory dict that has never held them — so every source's denominator
    would vanish at the first source boundary, and the bar would go back to
    being a fraction of nothing exactly when it started to matter.

    json_patch is RFC-7386 merge semantics: the named keys are replaced, keys it
    says nothing about (`sources`) are left alone.
    """
    conn.execute(
        "UPDATE crawl_job SET counters_json = "
        "json_patch(COALESCE(NULLIF(counters_json,''),'{}'), ?) WHERE job_id = ?",
        (json.dumps(counters, ensure_ascii=False), job_id))


def _seed_source_expectations(conn: sqlite3.Connection, job_id: int,
                             source_keys: Iterable[str]) -> None:
    """Give every source a denominator BEFORE it starts, where one exists.

    Seeded up front rather than when each source begins, because a job's bar is
    a fraction of the whole job: with three sources, a denominator that only
    covered the one currently fetching would read 100% while two sites had not
    been touched.
    """
    from .ingest import last_successful_run

    for source_key in source_keys:
        previous = last_successful_run(conn, source_key)
        spent = (previous or {}).get("requests_count") or 0
        record_source_fetch(
            conn, job_id, source_key, state="waiting", requests=0,
            # A previous SUCCESS that spent 0 requests means that run predates
            # requests_count ever being recorded (ingest.py wrote the column for
            # the first time on 2026-07-30) — an absence, so it must not become
            # a denominator of zero.
            expected=spent or None,
            basis="estimate" if spent else None,
            as_of=((previous or {}).get("started_at") or "")[:10] if spent else None)


# HIS RULING ON #1449, 2026-10-25: kept pages are NEVER deleted for being old. Past this
# many days a continuing run says so and advises an update (a fresh crawl) instead. Every
# kept page carries its own `scraped_at` and ingest stamps each row with it
# (`ingest.py`), so continuing never misdates a row; the advice is about freshness.
KEPT_PAGES_STALE_DAYS = 7


def kept_pages_age_days(source_key: str, now: datetime | None = None) -> float | None:
    """How many days ago this source's kept pages stopped, or None when it keeps none."""
    from . import localinbox

    stopped = localinbox.journal_state(localinbox.JOURNAL_DIR, source_key)["stopped_at"]
    if not stopped:
        return None
    then = datetime.strptime(stopped, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return ((now or datetime.now(UTC)) - then).total_seconds() / 86400


def _warn_if_kept_pages_are_stale(conn: sqlite3.Connection, job_id: int,
                                  source_key: str) -> None:
    age = kept_pages_age_days(source_key)
    if age is None or age <= KEPT_PAGES_STALE_DAYS:
        return
    append_log(conn, job_id,
               f"continuing from pages kept {int(age)} days ago, more than "
               f"{KEPT_PAGES_STALE_DAYS} -- run an update for fresh data",
               level=LogLevel.WARNING, source_key=source_key)


def site_stop_job(conn: sqlite3.Connection, source_key: str,
                  kept_pages: int | None = None) -> str | None:
    """The job a source would continue from, or None: THE ONE RULE (#1772, #1449).

    A source continues from its kept pages when its newest finished crawl job ended with
    its SITE stopping it and the pages are still on disk. The scheduler asks this before a
    firing (his ruling 2026-10-25), and `/api/sources` reports it, so the panel offers
    Continue on exactly that job and no older one (stage 5, must fix D). Read from the
    newest crawl job naming the source, so a later clean run, cancel or failure answers
    None, and so does a run still queued or going, whose pages they now are. And from the
    journal, so pages already ingested or cleared answer None.

    A SKIPPED FIRING IS NOT A RUN. A slot that comes due while the crawl is going writes a
    finished `skipped` job newer than it; counted, it hid the stop that came after, and
    the next firing then cleared the pages.
    `kept_pages` is that journal's count from a caller that has just read it.
    """
    from . import localinbox

    if kept_pages is None:
        kept_pages = localinbox.journal_state(localinbox.JOURNAL_DIR, source_key)["pages"]
    if not kept_pages:
        return None
    row = conn.execute(
        "SELECT job_ref, counters_json, finished_at FROM crawl_job "
        "WHERE job_kind = 'crawl' AND status <> ? AND EXISTS ("
        "  SELECT 1 FROM json_each(crawl_job.source_keys) WHERE value = ?) "
        "ORDER BY job_id DESC LIMIT 1", (JobStatus.SKIPPED.value, source_key)).fetchone()
    if row is None or row[2] is None:
        return None
    slot = ((json.loads(row[1] or "{}").get(SOURCES_KEY) or {}).get(source_key) or {})
    return row[0] if slot.get("state") == "stopped_by_site" else None


def _as_job(row: sqlite3.Row) -> dict:
    job = dict(row)
    job.setdefault("job_kind", "crawl")
    job["source_keys"] = json.loads(job["source_keys"] or "[]")
    job["counters"] = json.loads(job["counters_json"] or "{}")
    job["checkpoint"] = json.loads(job["checkpoint_json"] or "{}")
    return job


def _update(conn: sqlite3.Connection, job_id: int, **fields) -> None:
    if not fields:
        return
    sets = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(f"UPDATE crawl_job SET {sets} WHERE job_id = ?",
                 (*fields.values(), job_id))


def _control_of(conn: sqlite3.Connection, job_id: int) -> str:
    row = conn.execute("SELECT control FROM crawl_job WHERE job_id = ?", (job_id,)).fetchone()
    return row[0] if row is not None else JobControl.NONE.value


def _merge_counters(counters: dict, result: CaptureResult) -> dict:
    for name in _COUNTER_FIELDS:
        counters[name] = counters.get(name, 0) + getattr(result.ingest, name)
    counters["errors"] = (counters.get("errors", 0)
                          + len(result.ingest.errors) + len(result.ingest.contained))
    counters["requests"] = counters.get("requests", 0) + result.requests_count
    return counters



# A ceiling the setting cannot exceed. Concurrency here costs one HTTP session
# and one database connection per lane, and every lane still waits out its own
# site's pace — so past a handful the wall-clock stops improving while the
# failure modes (open handles, contended write lock) keep growing. Eight is
# generous for a manifest of ten sources on ten hosts.
MAX_PARALLEL_SOURCES = 8

# The same ceiling for whole JOBS. The owner's scheduled crawls are one job per
# source (scheduler.fire_due), so ten sites firing daily is ten single-source
# jobs — and within-job lane concurrency does nothing for a job that has one
# lane. Running the JOBS concurrently is what actually crawls those ten sites at
# once; this bounds how many at a time, and the per-host reservation below keeps
# it polite.
MAX_PARALLEL_JOBS = 8


def job_capacity(conn: sqlite3.Connection) -> int:
    """How many jobs the engine will run at once — the owner's site budget, capped.

    ONE definition, read by the worker that enforces it AND by the API that
    explains the queue, so the panel can never promise a concurrency the worker
    will not deliver. At 1 (the shipped default) the engine runs exactly one job
    at a time and the panel says so.
    """
    try:
        from . import settings
        width = int(settings.get(conn, "crawl_parallel_sources") or 1)
    except (ValueError, TypeError, sqlite3.DatabaseError):
        return 1
    return max(1, min(width, MAX_PARALLEL_JOBS))


# ---- admission: the two rules that make concurrent JOBS safe ----------------

def last_settled_crawls(conn: sqlite3.Connection, job_kinds: tuple[str, ...]) -> dict[str, dict]:
    """Each source's newest settled crawl of these kinds: what its row says went wrong.

    ONE QUERY FOR THE LISTING, and crawl kinds only: the newest job of three of his four
    directories is an interpretation, which says nothing about the site (#1872). A skip
    fetched nothing, so it is no crawl's outcome.
    """
    settled = sorted(status.value for status in TERMINAL_JOB_STATUSES
                     if status.value != "skipped")
    rows = conn.execute(
        f"SELECT job_ref, status, finished_at, error_summary, source_keys FROM crawl_job "
        f"WHERE job_kind IN ({','.join('?' * len(job_kinds))}) "
        f"AND status IN ({','.join('?' * len(settled))}) ORDER BY job_id DESC",
        (*job_kinds, *settled)).fetchall()
    found: dict[str, dict] = {}
    for row in rows:
        for key in json.loads(row[4] or "[]"):
            found.setdefault(key, {"job_ref": row[0], "status": row[1], "finished_at": row[2],
                                   "error_summary": row[3]})
    return found


def host_of_url(base_url: str, fallback: str) -> str:
    """The politeness identity of a source: its host, www-stripped, lowercased.

    EXTRACTED FROM `_host_of` 2026-09-03 SO A SECOND CALLER CANNOT WRITE IT AGAIN, which
    is the crack `_host_of`'s own docstring names: a source filed under one host name for
    grouping and a different one for reservation is two jobs crawling a site together.
    `scrapex/directoryjob.py` reserves its host from a registry source the manifest cannot
    resolve, so it needs the RULE without needing the lookup -- and re-deriving
    `urlsplit(...).netloc.lower()` there would have been the copy this prevents.
    """
    try:
        host = urlsplit(base_url).netloc.lower()
    except Exception:
        return fallback
    return host.removeprefix("www.") or fallback


def _host_of(manifest, key: str, fallback: str) -> str:
    """The host of a manifest source. A key it cannot resolve gets `fallback`, and the
    caller passes a value unique to that source so two unknowns never collide."""
    try:
        base_url = manifest.get(key).base_url
    except Exception:
        return fallback
    return host_of_url(base_url, fallback)


class _CrawlAdmission:
    """The rules that let several JOBS crawl at once without a site feeling it.

    Held by the worker and shared — the SAME object — by every concurrent job.
    That sharing is the whole point: a rule that lived inside one job could only
    ever govern that job's own lanes, and the risk here is precisely the one
    that spans jobs. A lane handed no admission (the sequential default, every
    test, the CLI) admits itself and the code path is exactly as it was.

    per-host reservation
        Two lanes on one host serialise, whichever JOB each belongs to. This is
        the rule `_host_lanes` already enforces inside a job — that two sources
        of one site never run together — lifted to span jobs, so a scheduled
        crawl and a hand-started one of the same site cannot double the load it
        asked to be spared. This is the safety property the task calls the whole
        risk, and the test `two jobs never crawl one host together` pins it.

    budget
        At most N sites crawl at once across the ENTIRE engine, N being the
        owner's existing "Sites crawled at the same time" setting. Without it, J
        concurrent jobs of W lanes each would open J×W sessions at once and the
        setting would bound nothing.
    """

    def __init__(self, budget: int | None) -> None:
        self._budget = threading.Semaphore(budget) if budget and budget > 0 else None
        self._hosts: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _host_lock(self, host: str) -> threading.Lock:
        with self._guard:
            lock = self._hosts.get(host)
            if lock is None:
                lock = self._hosts[host] = threading.Lock()
            return lock

    @contextmanager
    def lane(self, host: str):
        """Admit one lane to crawl `host`: reserve the host, then take a slot.

        HOST FIRST, THEN SLOT — one global acquisition order, so the wait graph
        has no cycle and cannot deadlock. Holding an (almost always uncontended,
        since the owner's hosts are distinct) host reservation while waiting for
        a slot is harmless; the reverse would let a lane that cannot run yet sit
        on a scarce slot and starve one that can.

        The reservation and the slot both span the lane's whole run — a host
        with several sources is one site being crawled, and holds one of each
        for the duration of its sequential sources.
        """
        host_lock = self._host_lock(host) if host else nullcontext()
        with host_lock:
            if self._budget is None:
                yield
                return
            self._budget.acquire()
            try:
                yield
            finally:
                self._budget.release()


# ---- lanes: concurrency that a site can never feel --------------------------

@dataclass
class _SourceRun:
    """Everything one source needs, and everywhere its result accumulates.

    A plain object rather than a pile of nonlocals because the accumulators are
    now written from several threads: one place to see what is shared, and one
    lock guarding all of it.
    """

    # The ORCHESTRATOR's connection, and usable ONLY from its thread. sqlite3
    # refuses a connection across threads, so a lane must use the one its own
    # _run_lane opened — never this. Reaching for it inside a lane is what
    # killed a 3,490-request crawl the moment a pause was asked for: the brake
    # path wrote the job row through this handle and the worker died with
    # "SQLite objects created in a thread can only be used in that same thread".
    # Kept because the sequential path (width 1) legitimately passes it down.
    conn: sqlite3.Connection
    job: dict
    job_id: int
    manifest: object
    capture: Callable
    rebuilding: bool
    checkpoint: dict
    done: list
    errors: list
    counters: dict
    succeeded: int
    # Sources whose SITE stopped them (`CrawlBlocked` that is neither the owner's
    # pause nor our own refusal), each keeping its fetched pages. Not errors: #1448
    # ruled a site's block is not a failure, and #1772 (a) gave such a job its own
    # ending, `stopped_by_site`, when nothing else in it failed.
    stopped_sites: list = field(default_factory=list)
    # Set by whichever lane first honours a pause or a cancel. Its presence is
    # what stops the others starting anything new, and what tells the caller
    # the job already reached a terminal state and must not be finished twice.
    stopped: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def _host_lanes(manifest, source_keys: list[str]) -> list[list[str]]:
    """Sources bucketed by HOST, first-seen order preserved.

    The bucket is the unit of concurrency, so two sources on one site can never
    run at the same time however wide the fan-out is set. A key the manifest
    does not know gets a lane of its own — the failure belongs in that source's
    own error, not in a crash here that would take the whole job with it.
    """
    lanes: dict[str, list[str]] = {}
    for index, key in enumerate(source_keys):
        lanes.setdefault(_host_of(manifest, key, f"?{index}"), []).append(key)
    return list(lanes.values())


def _parallel_width(conn: sqlite3.Connection, connect, lanes: int) -> int:
    """How many sites to crawl at once — 1 unless BOTH halves say otherwise.

    `connect` is the half that cannot be configured away: a worker thread needs
    a database connection of its OWN (sqlite3 refuses one across threads), and
    without a factory to make one there is no safe concurrency to have. Absent
    it — every existing caller, and every test holding an in-memory database
    that a second thread could not reopen — this returns 1 and the job runs
    exactly as it did before.
    """
    if connect is None or lanes < 2:
        return 1
    try:
        from . import settings
        width = int(settings.get(conn, "crawl_parallel_sources") or 1)
    except (ValueError, TypeError, sqlite3.DatabaseError):
        return 1
    return max(1, min(width, lanes, MAX_PARALLEL_SOURCES))


def _drive_lanes(run: _SourceRun, lanes: list[list[str]], width: int, connect,
                 admission: _CrawlAdmission | None = None) -> None:
    """Run each lane to completion; lanes concurrently when asked.

    `admission` (when present) is the cross-job gate every lane passes through —
    it is threaded down here rather than consulted per source, because a lane is
    already one host's worth of work and the reservation is a fact about the
    host, not the source. width<=1 is NOT a shortcut past it: a single-lane job
    still competes with OTHER jobs for the same host and the same budget, so it
    is admitted the same way, just without an executor of its own.
    """
    if width <= 1:
        for lane in lanes:
            _run_lane(run, lane, None, admission)
        return
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="scrapex-lane") as pool:
        futures = [pool.submit(_run_lane, run, lane, connect, admission)
                   for lane in lanes]
        for future in futures:
            future.result()      # a lane that raised must not vanish silently


def _run_lane(run: _SourceRun, lane: list[str], connect,
              admission: _CrawlAdmission | None = None) -> None:
    """One host's sources, strictly in order, on a connection of this lane's own.

    The admission is acquired around the WHOLE lane, held across its sequential
    sources: they are all the same site, and reserving it once is what stops
    another job's lane touching that site until this one is done with it.
    """
    host = _host_of(run.manifest, lane[0], lane[0]) if lane else ""
    admit = admission.lane(host) if admission is not None else nullcontext()
    with admit:
        conn = connect() if connect is not None else run.conn
        try:
            for source_key in lane:
                with run.lock:
                    if run.stopped is not None:
                        return          # another lane already hit the brakes
                if not _run_source(run, conn, source_key):
                    return
        finally:
            if connect is not None:
                conn.close()


def _run_source(run: _SourceRun, conn: sqlite3.Connection, source_key: str) -> bool:
    """Capture one source. False means the JOB stopped, not that this failed.

    The body is the one the sequential loop always had, moved rather than
    rewritten: one implementation serves both widths, so a fix can never land
    on the fast path and miss the slow one.
    """
    control = _control_of(conn, run.job_id)   # safe boundary: between sources
    if control in (JobControl.CANCEL.value, JobControl.PAUSE.value):
        with run.lock:
            if run.stopped is not None:
                return False
            run.stopped = control
        if control == JobControl.CANCEL.value:
            append_log(conn, run.job_id, "cancelled by owner")
            _finish(conn, run.job_id, JobStatus.CANCELLED, None)
        else:
            append_log(conn, run.job_id, "paused by owner")
            _update(conn, run.job_id, status=JobStatus.PAUSED.value,
                    control=JobControl.NONE.value, stage=None,
                    last_heartbeat_at=utc_now_iso())
        conn.commit()
        return False

    _update(conn, run.job_id, status=JobStatus.RUNNING.value, stage=JobStage.FETCHING.value,
            current_source_key=source_key, last_heartbeat_at=utc_now_iso())
    record_source_fetch(conn, run.job_id, source_key, state="fetching")
    conn.commit()
    spent: int | None = None      # requests this source cost, once it is known
    try:
        entry = run.manifest.get(source_key)
        previous = previous_rows_seen(conn, source_key)
        # Keywords travel only when the situation asks for them, so every
        # existing capture fake with the plain (conn, entry, job_id)
        # signature keeps working untouched. `resume` fires for exactly
        # the source a pause interrupted MID-fetch: its journaled pages
        # are still on disk and the connector may skip them.
        extras: dict = {}
        if run.rebuilding:
            # The archive travels WITH the write, into the same lock —
            # doing it here meant a failed capture (a held lock, a dead
            # site) left the catalogue archived and nothing re-crawled.
            extras["archive_first"] = True
        if run.job["run_mode"] == RunMode.HISTORY_BACKFILL.value:
            extras["history"] = True
        if run.checkpoint.get("partial_source") == source_key:
            extras["resume"] = True
            _warn_if_kept_pages_are_stale(conn, run.job_id, source_key)
        result = (run.capture(conn, entry, run.job_id, **extras) if extras
                  else run.capture(conn, entry, run.job_id))
        spent = int(result.requests_count)
        _merge_counters(run.counters, result)
        append_log(conn, run.job_id,
                   f"{result.ingest.observations} observations, "
                   f"{result.ingest.products} new products, {result.requests_count} requests",
                   source_key=source_key)
        # Ingest errors used to be folded into a bare counter here, so the
        # job finished 'completed' with error_summary NULL and the MESSAGE —
        # the only thing that could explain a degraded run — was discarded.
        # Each one is now a job-level error (it degrades the job's outcome)
        # and a log line the owner can actually read.
        for issue in result.ingest.errors:
            run.errors.append(f"{source_key}: {issue}")
            append_log(conn, run.job_id, issue, level=LogLevel.WARNING,
                       source_key=source_key)
        # Contained side-effect failures did not degrade the run and must
        # not degrade the job — but silent is not an option either.
        for note in result.ingest.contained:
            append_log(conn, run.job_id, note, level=LogLevel.WARNING,
                       source_key=source_key)
        # Notices are neither: a normal outcome the owner can see, logged at
        # INFO so it never reads as trouble and never touches the counters.
        for note in result.ingest.notices:
            append_log(conn, run.job_id, note, level=LogLevel.INFO,
                       source_key=source_key)
        # What the connector could NOT collect belongs in this log too. The
        # CLI printed these warnings; here they were dropped, so the run
        # that lost NATURAL_GAS entirely — 47 country pages publishing no
        # local price, every one skipped — logged three clean lines and
        # read as a full success. Capped so a systemic failure cannot bury
        # the log; the cap itself is stated.
        shown = getattr(result, "warnings", None) or []
        for warning in shown[:30]:
            append_log(conn, run.job_id, warning, level=LogLevel.WARNING,
                       source_key=source_key)
        # AND ON THE RUN ITSELF. The log has always had them — SPARK_ESHOP's
        # "en locale unavailable ... 404" is sitting in job_log_entry right now
        # and it is the one sentence that explains 1,789 mislabelled products.
        # But a run row could not answer "what went wrong in THIS run" without
        # someone knowing to go and join a log by job id, and nobody did for
        # two days. The count is what makes a clean run visibly clean; the
        # first line is what makes a dirty one worth opening.
        if shown:
            conn.execute(
                "UPDATE crawl_run SET warning_count = ?, first_warning = ? "
                "WHERE run_id = ?",
                (len(shown), str(shown[0])[:500], result.ingest.run_id))
        if len(shown) > 30:
            append_log(conn, run.job_id,
                       f"...and {len(shown) - 30} more warnings like these "
                       "(the CLI crawl prints them all)",
                       level=LogLevel.WARNING, source_key=source_key)
        # Politeness disclosures ride at INFO — the owner's robots ruling
        # (docs/robots-policy.md): how we behaved toward the site is worth
        # a line, never a warning that suggests the run needs review.
        for note in (getattr(result, "notes", None) or []):
            append_log(conn, run.job_id, note, source_key=source_key)
        # F6: a rotted connector fails QUIETLY — treat a volume breach as a
        # real failure, never a clean success.
        breach = canary_breach(entry, result.rows, previous)
        if breach is None:
            run.succeeded += 1
        else:
            run.errors.append(breach)
            append_log(conn, run.job_id, breach, level=LogLevel.WARNING, source_key=source_key)
    except CrawlInterrupted as stop:
        with run.lock:
            if run.stopped is not None:
                return False
            run.stopped = stop.control
        # The owner pressed the brakes MID-FETCH. Nothing was ingested for
        # this source (fetch aborts before ingest), but every fetched page
        # is already in the job journal — a pause keeps it and marks this
        # source in the checkpoint so the resume skips those pages; a
        # cancel abandons the source and discards the journal, which would
        # otherwise sit as stale state for a future job to trip over.
        from . import localinbox
        kept = len(localinbox.list_tokens(localinbox.JOURNAL_DIR, source_key))
        if stop.control == JobControl.CANCEL.value:
            localinbox.clear(localinbox.JOURNAL_DIR, source_key)
            append_log(conn, run.job_id,
                       "cancel honoured mid-fetch — nothing from this source "
                       "was ingested and the partial fetch was discarded",
                       source_key=source_key)
            _finish(conn, run.job_id, JobStatus.CANCELLED, None)
        else:
            if kept:
                append_log(conn, run.job_id,
                           f"pause honoured mid-fetch — {kept} fetched "
                           "page(s) kept; resume continues with the "
                           "remaining pages",
                           source_key=source_key)
            else:
                append_log(conn, run.job_id,
                           "pause honoured mid-fetch — nothing from this "
                           "source was ingested; it restarts from the top "
                           "if resumed",
                           source_key=source_key)
            _update(conn, run.job_id, status=JobStatus.PAUSED.value,
                    control=JobControl.NONE.value, stage=None,
                    checkpoint_json=json.dumps(
                        {"completed_source_keys": run.done,
                         "errors": run.errors,
                         "succeeded": run.succeeded,
                         "stopped_by_site": run.stopped_sites,
                         # WHICH source the brakes caught, so the resume hands
                         # its journaled pages back to the connector instead of
                         # re-fetching them. With lanes in flight this is the
                         # one that stopped FIRST; the others had not started.
                         "partial_source": source_key}),
                    last_heartbeat_at=utc_now_iso())
        conn.commit()
        return False
    except HostRefused as refused:
        # OURS, NOT THE SITE'S, AND NOT A PAUSE: a Resume would only be refused again.
        # This source fails alone and the job carries on with the others, as any
        # other source's failure does; the sentence names the host and its record.
        # THE JOURNAL GOES TOO: the panel offers Resume wherever `kept_pages` is
        # non-zero, whatever the job's status, so a page kept here would offer the
        # resume this failure exists to withhold.
        from . import localinbox
        dropped = len(localinbox.list_tokens(localinbox.JOURNAL_DIR, source_key))
        localinbox.clear(localinbox.JOURNAL_DIR, source_key)
        run.errors.append(f"{source_key}: {refused}")
        append_log(conn, run.job_id, f"failed: {refused}", level=LogLevel.ERROR,
                   source_key=source_key)
        if dropped:
            append_log(conn, run.job_id,
                       (f"{dropped} pages fetched before the refusal were discarded: "
                        "continuing from them would only be refused again."
                        if dropped > 1 else
                        "1 page fetched before the refusal was discarded: continuing "
                        "from it would only be refused again."),
                       level=LogLevel.WARNING, source_key=source_key)
    except CrawlBlocked as blocked:
        # THE SITE STOPPED THIS SOURCE, NOT THE OWNER -- and his ruling on #1448
        # is that it pauses rather than fails. A pause for THIS source only: the
        # job carries on with the others, because one site's block is that site's
        # (CLAUDE.md: one source failing never kills a run). Its fetched pages are
        # already in the journal and nothing clears them here, so the panel's
        # Resume -- offered wherever `kept_pages` is non-zero -- continues from
        # the last kept page instead of hammering the site from page 1, which is
        # what the breaker exists to stop. Still an error on the job, so the job
        # reads partially completed and the source is named.
        from . import localinbox
        kept = len(localinbox.list_tokens(localinbox.JOURNAL_DIR, source_key))
        # A STOP, NOT AN ERROR (#1772, his ruling (a)). The job's ending is decided from
        # `stopped_sites` below, and the panel draws this source from its slot: what
        # stopped it and how many pages it kept, so the sentence it shows is the
        # engine's own and not a cause the panel guessed.
        with run.lock:
            run.stopped_sites.append(source_key)
        record_source_fetch(conn, run.job_id, source_key, kept_pages=kept,
                            stopped_because=stopped_brief(blocked))
        append_log(conn, run.job_id,
                   f"{stopped_because(blocked)} — "
                   + (f"{kept} fetched page(s) kept; Continue goes on from them"
                      if kept else
                      "no page was kept; a new run fetches it from the top")
                   + ("; the job carries on with its other sources"
                      if len(run.job["source_keys"]) > 1 else ""),
                   level=LogLevel.WARNING, source_key=source_key)
    except Exception as exc:
        run.errors.append(f"{source_key}: {exc}")
        append_log(conn, run.job_id, f"failed: {exc}", level=LogLevel.ERROR, source_key=source_key)

    run.done.append(source_key)
    # This source is history now, so its expectation becomes its actual count:
    # a finished source contributes a MEASUREMENT to the job's denominator, and
    # leaving a guess in there would keep the job's total wrong for the rest of
    # the run. `requests` is left as the final figure for display; the job-wide
    # numerator stops counting this slot and reads the merged total instead
    # (see _job_view), so nothing is double-counted.
    record_source_fetch(conn, run.job_id, source_key,
                        state=("stopped_by_site" if source_key in run.stopped_sites
                               else "done"),
                        **({"requests": int(spent), "expected": int(spent),
                            "basis": "measured", "as_of": None}
                           if spent is not None else {}))
    _update(conn, run.job_id, progress_done=len(run.done),
            checkpoint_json=json.dumps({"completed_source_keys": run.done,
                                        "errors": run.errors, "succeeded": run.succeeded,
                                        "stopped_by_site": run.stopped_sites}),
            last_heartbeat_at=utc_now_iso())
    _merge_counters_column(conn, run.job_id, run.counters)
    conn.commit()
    return True


# ---- execution (the testable seam) -------------------------------------------

def run_job_once(conn: sqlite3.Connection, job_ref: str, manifest,
                 capture: Callable[[sqlite3.Connection, object], CaptureResult] = capture_source,
                 backup: Callable[[], object] | None = None,
                 connect: Callable[[], sqlite3.Connection] | None = None,
                 admission: _CrawlAdmission | None = None) -> dict:
    """Execute one job to completion, or until a pause/cancel boundary.

    `connect` opens a database connection of the caller's choosing. It is the
    ONLY thing that unlocks crawling several sites at once, because a worker
    thread cannot borrow this function's connection — sqlite3 refuses one
    across threads, and an in-memory database could not be reopened anyway.
    Omit it (every test does) and the job runs one source at a time exactly as
    it always has, whatever crawl_parallel_sources says.

    `admission` is the CROSS-JOB gate: when the worker runs several jobs at
    once, it hands every one the SAME admission, and that shared object is what
    keeps two jobs off one host and bounds the total sites in flight. Omit it
    and the job answers to no one but itself — which is every caller that runs a
    job alone.

    Still the testable seam, and still synchronous from the caller's side: it
    returns when the job has reached a boundary, threads or no threads.
    Per-source failures are isolated and recorded (Q3): one dead site downgrades
    the job to partially_completed, it never kills the other sources.
    """
    job = get_job(conn, job_ref)
    if job is None:
        raise KeyError(f"unknown job_ref {job_ref!r}")
    if job.get("job_kind", "crawl") != "crawl":
        raise ValueError(f"job {job_ref!r} is not a crawl job")
    if job["status"] in {s.value for s in TERMINAL_JOB_STATUSES}:
        return job

    job_id = job["job_id"]
    checkpoint = job["checkpoint"]
    done: list[str] = list(checkpoint.get("completed_source_keys", []))
    counters: dict = job["counters"]
    # The per-source slots are NOT aggregate counters and must not ride in this
    # dict: they are written per source, from per-lane connections, straight into
    # the column. Carried here they would be re-written stale at every boundary
    # by whichever lane finished last.
    counters.pop(SOURCES_KEY, None)
    # Failures must survive a pause the same way counters do — rehydrating them
    # from the checkpoint is what stops a resumed job that already lost a source
    # from reporting a clean COMPLETED.
    errors: list[str] = list(checkpoint.get("errors", []))
    succeeded = int(checkpoint.get("succeeded", 0))
    # Stops by a site survive a pause for the same reason: without them a resumed job
    # whose first source its site stopped would end `completed` (#1772).
    stopped_sites: list[str] = list(checkpoint.get("stopped_by_site", []))

    # NB: `control` is deliberately NOT cleared here — a cancel/pause requested
    # while the job was still queued must survive into the first boundary check.
    _update(conn, job_id, status=JobStatus.PREPARING.value, stage=JobStage.PREPARING.value,
            last_heartbeat_at=utc_now_iso(),
            **({} if job["started_at"] else {"started_at": utc_now_iso()}))
    append_log(conn, job_id, f"job started ({job['run_mode']}, {len(job['source_keys'])} sources)")

    # FULL REBUILD: the backup is the rollback path, so a failure to take one
    # must stop the rebuild — proceeding would archive the catalogue with no way
    # back. Archiving itself happens PER SOURCE, after that source's boundary
    # check, so a cancel leaves the catalogue untouched.
    rebuilding = job["run_mode"] == RunMode.FULL_REBUILD.value
    if rebuilding and not done and backup is not None:
        try:
            append_log(conn, job_id, f"backup created: {backup()}")
        except Exception as exc:
            append_log(conn, job_id, f"backup failed: {exc}", level=LogLevel.ERROR)
            _finish(conn, job_id, JobStatus.FAILED, f"backup failed, rebuild aborted: {exc}")
            return get_job(conn, job_ref)
    conn.commit()

    # ONE SOURCE AT A TIME WAS COSTING THE OTHER NINE (2026-07-29).
    #
    # elburoj publishes 3,874 products behind a 10-second Crawl-delay: an
    # eleven-hour crawl, scheduled DAILY, and listed first. Nine of its jobs
    # were measured and every one was cancelled — job_694e92dc1e8b sat on it
    # with done=0/10, so ten sources starved behind one. The schedule could
    # not converge, which is why the owner's data stopped moving.
    #
    # Sources reach DIFFERENT SITES, so waiting on one teaches us nothing
    # about the others. Fetching holds no database lock (capture takes the
    # write lock around the ingest alone), so the expensive part — hours of
    # network — is exactly the part that parallelises, while the writes still
    # serialise on the lock that already exists.
    #
    # TWO SOURCES ON ONE SITE NEVER RUN TOGETHER. Today all ten hosts are
    # distinct, but the rule is in the code and not in that fact: masdaronline
    # already serves advancedcastle content on its homepage, and the day two
    # entries share a host, concurrency would double the load we put on it and
    # halve the delay it asked for. Sources are bucketed into per-host LANES;
    # lanes run concurrently, and within a lane strictly in order.
    pending = [k for k in job["source_keys"] if k not in done]
    # Every pending source gets whatever denominator exists BEFORE it starts, so
    # the bar has something true to be a fraction of from the first second
    # rather than after the first source finishes. Sources that have never
    # succeeded get `expected: null`, which the panel reads as "the total is not
    # known yet" — not as zero.
    _seed_source_expectations(conn, job_id, pending)
    conn.commit()
    lanes = _host_lanes(manifest, pending)
    width = _parallel_width(conn, connect, len(lanes))
    run = _SourceRun(conn=conn, job=job, job_id=job_id, manifest=manifest,
                     capture=capture, rebuilding=rebuilding, checkpoint=checkpoint,
                     done=done, errors=errors, counters=counters,
                     succeeded=succeeded, stopped_sites=stopped_sites)
    if width > 1:
        append_log(conn, job_id,
                   f"crawling {len(lanes)} site(s), up to {width} at a time")
        conn.commit()
    _drive_lanes(run, lanes, width, connect, admission)
    done, errors, counters = run.done, run.errors, run.counters
    succeeded = run.succeeded
    if run.stopped is not None:
        return get_job(conn, job_ref)

    stopped = run.stopped_sites
    if not errors and not stopped:
        status = JobStatus.COMPLETED
    elif not errors and not succeeded:
        # EVERY SOURCE THAT DID NOT FINISH WAS STOPPED BY ITS SITE, AND NONE FAILED:
        # #1772 (a). This read `failed` (`succeeded == 0` below), which #1448 ruled
        # a block is not. Each keeps its pages and continues from them on its next run.
        status = JobStatus.STOPPED_BY_SITE
    elif not errors:
        # Some sources finished and the rest were stopped by their sites: part of the
        # job completed, which is what this status already says. The stopped ones are
        # named on their slots, not in `error_summary`, because they are not errors.
        status = JobStatus.PARTIALLY_COMPLETED
    elif succeeded == len(job["source_keys"]):
        # Every source ran and passed its canary, yet a run degraded (partial
        # ingest). That is not 'completed' — the owner has something to read —
        # and not 'partially_completed' either, which means a whole source died.
        status = JobStatus.COMPLETED_WITH_ERRORS
    elif succeeded:
        status = JobStatus.PARTIALLY_COMPLETED
    else:
        status = JobStatus.FAILED
    _finish(conn, job_id, status, "; ".join(errors) or None)
    return get_job(conn, job_ref)


HEARTBEAT_KEY = "runtime_heartbeat"
#: When this runtime last finished sweeping jobs left behind by a dead one. It
#: is the answer to "has the engine tidied up yet?", which /api/health cannot
#: give: health is the HTTP thread's answer and the sweep is the worker's.
RECLAIM_KEY = "orphans_reclaimed_at"
HEARTBEAT_MAX_AGE_S = 30.0

# How long the worker loop waits for the write lock to fire due schedules. Short:
# the loop also reaps and dispatches, and a slot that does not get the lock this
# poll is still due on the next one, half a second later.
SCHEDULE_LOCK_TIMEOUT_S = 2.0

# HOW LONG A SWITCH OF THE FILE WAITS FOR THE WORKER TO LET GO (#982, #2035). An idle
# worker lets go at the top of its next pass, but the pass it is in may first sit out a
# lock wait of its own -- SCHEDULE_LOCK_TIMEOUT_S, or `write_lock`'s ten seconds on the
# pass that refreshes the rates -- and the switch holds the write lock throughout. Past
# this the answer is a refusal that says why, never a rename under the worker's handle.
HOLD_WAIT_S = 15.0

# How often a worker that has let go looks whether the hold has ended.
_HOLD_POLL_S = 0.05

# A JOB may go quiet for far longer than a loop pass and still be healthy:
# a polite crawler waits out a Crawl-delay between requests, and job 40
# logged progress every ~8 minutes against a rate-limited shop. Judging a
# job by the loop's 30s window is what made a working crawl look dead.
JOB_HEARTBEAT_MAX_AGE_S = 15 * 60.0

# Where the worker writes WHY it stopped. It used to write that to stderr
# only, and the engine runs under pythonw so there is no console and no
# redirect: the diagnosis was produced and discarded in the same breath.
# The owner then saw pages answering on the port — which proves the web
# server, never the worker — and waited for crawls that could not start.
# A fault that hides itself costs more than the fault.
WORKER_ERROR_KEY = "runtime_worker_error"

# The last exchange-rate refresh: when, how many landed, and any
# per-currency warning. A rate that silently stopped refreshing would
# leave the USD column quietly converting at last month's number.
RATES_NOTE_KEY = "runtime_rates_note"


def record_worker_failure(conn: sqlite3.Connection, exc: BaseException,
                          *, fatal: bool) -> None:
    """Write the failure where a PERSON can find it: the warehouse.

    On its own connection, because the caller's is usually the thing that
    just broke — recording the failure inside the failed transaction is how
    a failure record gets rolled away with what it was reporting.
    """
    payload = json.dumps({
        "at": utc_now_iso(),
        "fatal": fatal,       # fatal = the loop is gone, not just this pass
        "error": f"{type(exc).__name__}: {exc}",
        "traceback": "".join(traceback.format_exception(exc))[-4000:],
    }, ensure_ascii=False)
    try:
        conn.rollback()
        conn.execute(
            "INSERT INTO scrapex_meta (key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (WORKER_ERROR_KEY, payload))
        conn.commit()
    except Exception:
        traceback.print_exc(file=sys.stderr)


def clear_worker_failure(conn: sqlite3.Connection) -> None:
    """A pass that completes clears the last error, so a recovered worker
    does not go on showing a fault it already survived."""
    conn.execute("DELETE FROM scrapex_meta WHERE key = ?", (WORKER_ERROR_KEY,))


def _age_s(stamp: str | None) -> float | None:
    """Seconds since an ISO stamp, or None when it is missing or unreadable.

    An unparseable stamp is NOT treated as fresh: a clock we cannot read is a
    clock we cannot trust.
    """
    if not stamp:
        return None
    try:
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None
    return (datetime.now(UTC) - then).total_seconds()


def worker_health(conn: sqlite3.Connection) -> dict:
    """Is the WORKER alive — a different question from whether the port answers,
    and the difference once cost the owner an afternoon.

    TWO heartbeats, because there are two ways to be alive and only one of them
    was being read. `runtime_heartbeat` is written at the top of each worker
    pass; `crawl_job.last_heartbeat_at` is written by a job while it works. The
    loop then hands its whole pass to run_job_once, so ANY crawl longer than
    HEARTBEAT_MAX_AGE_S left the runtime stamp stale and this function called a
    perfectly healthy worker dead — the harder the engine worked, the deader it
    looked.

    Measured on 2026-07-28: job 40 had been crawling ELBUROJ for three hours,
    850 requests in, its own heartbeat 4 seconds old, and /api/health said
    worker_alive false with failure null. The message it printed then —
    "Pages may still open, that is the web server, not the worker" — was an
    actively WRONG explanation, and `thread_alive: true` sat beside
    `alive: false` with nothing to reconcile them.

    A busy worker is therefore alive, and says what it is busy WITH.
    """
    rows = dict(conn.execute(
        "SELECT key, value FROM scrapex_meta WHERE key IN (?,?)",
        (HEARTBEAT_KEY, WORKER_ERROR_KEY)).fetchall())
    note = conn.execute("SELECT value FROM scrapex_meta WHERE key = ?",
                        (RATES_NOTE_KEY,)).fetchone()
    beat = rows.get(HEARTBEAT_KEY)
    failure = json.loads(rows[WORKER_ERROR_KEY]) if rows.get(WORKER_ERROR_KEY) else None
    age = _age_s(beat)
    idle_alive = age is not None and age <= HEARTBEAT_MAX_AGE_S

    # The job's own proof of life. Its window is wider on purpose: a polite
    # crawler waits out a Crawl-delay between requests, so a job legitimately
    # goes quiet for longer than a loop pass ever should.
    running = conn.execute(
        "SELECT job_ref, current_source_key, stage, last_heartbeat_at, started_at "
        "FROM crawl_job WHERE status = 'running' "
        "ORDER BY job_id DESC LIMIT 1").fetchone()
    busy = None
    if running is not None:
        # Read by INDEX: this function is called with plain connections as well
        # as Row ones, and name access would raise on the plain kind — inside
        # the very call that is meant to report whether anything is wrong.
        job_ref, source_key, stage, job_beat, started_at = running[:5]
        job_age = _age_s(job_beat)
        if job_age is not None and job_age <= JOB_HEARTBEAT_MAX_AGE_S:
            busy = {"job_ref": job_ref, "source_key": source_key, "stage": stage,
                    "age_s": job_age, "started_at": started_at}

    alive = idle_alive or busy is not None
    if busy:
        where = busy["source_key"] or "a source"
        detail = (f"The worker is busy: {busy['stage'] or 'working'} {where} "
                  f"(reported {int(busy['age_s'])}s ago). The idle heartbeat is "
                  "stale because the job holds the loop — that is the job "
                  "running, not the worker stopping.")
    elif idle_alive:
        detail = "The worker is running."
    elif failure:
        detail = f"The worker stopped: {failure['error']}"
    elif beat:
        detail = (f"The worker last reported {int(age)}s ago, should report every "
                  f"{int(HEARTBEAT_MAX_AGE_S)}s, and no job is reporting either. "
                  "Pages may still open — that is the web server, not the worker.")
    else:
        detail = "The worker has never reported. Nothing can crawl until it does."
    return {"rates": json.loads(note[0]) if note and note[0] else None,
            "alive": alive, "busy": busy, "last_beat": beat, "age_s": age,
            "detail": detail, "failure": failure}


def touch_runtime_heartbeat(conn: sqlite3.Connection) -> None:
    """Proof of life from the ONLY process that can execute jobs."""
    conn.execute(
        "INSERT INTO scrapex_meta (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (HEARTBEAT_KEY, utc_now_iso()))


def worker_is_alive(conn: sqlite3.Connection, max_age_s: float = HEARTBEAT_MAX_AGE_S) -> bool:
    """Is a job worker actually running right now?

    Queueing a job into a database no worker is draining looks like success and
    then hangs forever with a healthy-looking 'queued' status — the worst failure
    mode available. Callers that can only ENQUEUE (the native bridge) must check
    this first and refuse loudly instead.

    IT HAS NO CALLERS. Measured 2026-08-12: `scrapex/native.py` — the caller this
    docstring names — does not call it, and the last caller in the tree (`_about`
    in webui/app.py) was moved to `worker_health` because THIS function reads
    only the runtime heartbeat and therefore calls a busy worker dead. It is left
    here rather than deleted because the refusal it describes is still missing
    and still wanted; if the bridge is ever given that guard, it wants
    `worker_health`'s two-heartbeat verdict, not this one.
    """
    row = conn.execute("SELECT value FROM scrapex_meta WHERE key = ?", (HEARTBEAT_KEY,)).fetchone()
    if row is None or not row[0]:
        return False
    try:
        beat = datetime.strptime(row[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (ValueError, TypeError):
        return False
    return (datetime.now(UTC) - beat).total_seconds() <= max_age_s


def note_a_re_entry(conn: sqlite3.Connection, job: dict, *, unit: str,
                    consequence: str, source_key: str | None = None,
                    opening: str = "starting again from the beginning") -> int:
    """Say that this pass is not the job's first, and what the previous one had done.

    ISSUE 796, MEASURED ON HIS WAREHOUSE 2026-09-07. Two `dataset_interpret` jobs logged
    their opening preamble FIVE times each, one second after an orphan sweep named them:

        job_5155b86ba455  entered 14:31:42, then 14:31:54, 14:32:47, 14:33:35, 14:36:31

    He was updating the engine through that window, so the sweep was right and requeueing
    was right -- `reclaim_orphaned_jobs` at loop startup passes no `keep` because at
    startup nothing of that runtime is running. What was wrong is that every runner then
    writes `progress_done = 0` and says nothing, so **his progress bar went back to zero
    eight times across the two jobs** with no line anywhere explaining it. The panel is
    his only surface and it looked like a job that kept failing to start.

    `started_at` IS THE SIGNAL AND IT WAS ALREADY THERE. All three runners guard their
    entry write with `{} if job["started_at"] else {"started_at": ...}` -- so the fact
    that this is a re-entry is a value they already read and discard. This turns it into
    a sentence.

    THE COUNT COMES FROM THE SNAPSHOT HANDED IN, NOT FROM THE ROW, and that is what makes
    it safe. `_as_job` returns a plain `dict(row)` and `_update` only issues an UPDATE
    against `crawl_job`, so the caller's own `progress_done = 0` never reaches this dict
    and the number survives it whichever order the two run in. The call still sits above
    the reset at both sites because that is the order the sentence describes; what would
    actually break it is re-reading the row here, which is exactly what
    `test_the_count_survives_the_callers_reset` pins by doing the reset FIRST and still
    expecting the number back.

    `consequence` IS THE CALLER'S AND NOT THIS FUNCTION'S. What a re-entry COSTS differs
    by kind -- an interpretation re-reads pages off disk and asks the site for nothing, a
    sweep skips what is already stored under its own run ref -- and one sentence for all
    three would be wrong for two of them. What is shared is that a re-entry must be said
    at all, and with the number he watched disappear.

    AND IT NAMES NO CAUSE, WHICH IS THE CORRECTION A REVIEW EARNED. The line said
    "re-entered after a restart", and `started_at` cannot tell a restart from a resume:
    `set_control(RESUME)` sets the status to QUEUED and touches neither `started_at` nor
    `progress_done`, so a pause he ended himself fired a sentence blaming a restart that
    never happened. This PR makes that the COMMON path -- `controlsFor` draws Resume on
    every paused row of a 173-row list -- and `jobWaitingLine` two files away refuses to
    name a job it cannot identify for exactly the same reason. So the line states what it
    knows: this pass is not the first, and here is where the last one got to.

    `opening` IS THE RUNNER'S WHEN IT DOES NOT START AGAIN. The tender crawl goes on from a
    page its record holds, and "from the beginning" would name a cost he is not paying.

    Returns what the previous pass had reached, or 0 when this is a first entry and
    nothing was said.
    """
    if not job.get("started_at"):
        return 0
    done = int(job.get("progress_done") or 0)
    append_log(
        conn, int(job["job_id"]),
        f"{opening}: this is not this job's first pass"
        + (f", and the last one had reached {done:,} {unit}" if done else "")
        + f". {consequence}",
        # A WARNING, LIKE THE SWEEP LINE IT FOLLOWS. It is news rather than a fault, and
        # `orphan sweep: ... is now queued` is the line immediately above it in his log.
        level=LogLevel.WARNING, source_key=source_key)
    return done


def still_wanted(conn: sqlite3.Connection, job_ref: str) -> bool:
    """Whether this job is still one the owner wants run. Read AFTER a wait.

    THE TERMINAL CHECK AT A RUNNER'S ENTRY IS NOT ENOUGH, and 2026-09-07 measured the
    cost. Two `profile_crawl` jobs were queued 18 seconds apart. The second entered its
    runner at 10:33:44, passed the entry check, and then BLOCKED on the per-host
    politeness lane for 33 minutes. He cancelled it at 11:02:54 -- thirty minutes after
    the only check that would have stopped it. At 11:06:23 the lane freed, it woke up,
    and it fetched 938 profile pages he had stopped: 938 requests at muqawil.org and 38
    minutes, for pages another job had already stored.

    AND THE IN-FLIGHT CANCEL GUARD DID NOT CATCH IT EITHER. `between_pages` reads
    `control`, and `_finish` clears `control` to `none` when it settles a job -- so by
    the time the sweep was running there was no pending instruction left to find, and its
    log never mentioned the cancel at all. The hole is BEFORE the first page, not between
    pages.

    SO A WAIT MAKES A DECISION STALE, and any runner that waits has to re-read. A lane
    wait is unbounded by design: it exists so two jobs do not ask one host for pages at
    once, which means it lasts exactly as long as the other job does.

    `None` FROM `get_job` COUNTS AS NOT WANTED, the same reading `page_closed` already
    takes: a job whose row has gone is a job whose database this worker was told to drop.
    """
    job = get_job(conn, job_ref)
    if job is None:
        return False
    return job["status"] not in {status.value for status in TERMINAL_JOB_STATUSES}


def reclaim_orphaned_jobs(conn: sqlite3.Connection, *,
                          keep: Iterable[str] = ()) -> int:
    """Settle jobs left mid-flight by a runtime that died. Returns how many.

    At startup any in-flight job is ours and nobody else's -- nothing can be legitimately
    running -- and without this sweep a crash mid-crawl left a job 'running' for ever,
    with `_source_is_busy` blocking that source's schedules permanently and no error
    anywhere.

    Re-queueing is safe because the checkpoint records which sources already completed,
    so the resumed run skips them.

    `keep` NAMES THE JOBS THIS RUNTIME IS ACTUALLY RUNNING, AND THAT PREMISE IS THE FIX.
    The sentence above justifies the sweep with "at startup", and `_loop` also calls it
    MID-LIFE, on the path that reopens a dropped connection. There, a job whose thread is
    still working is not an orphan, and requeueing it makes `_dispatch` start it a SECOND
    time on a SECOND thread against the same rows.

    MEASURED ON THE OWNER'S WAREHOUSE, 2026-09-06. One `dataset_interpret` job logged its
    entry preamble three times -- 14:01:15, then again at 14:06:51 and 14:07:05, five and
    six minutes into a pass that had announced itself at 14:01:21 and did not report until
    14:07:16. That line is written once per entry to the runner, immediately after it sets
    the job `preparing` with `progress_done=0`, so his progress bar went back to zero
    twice mid-run. Nothing was corrupted that time, because the extra entries did not get
    past the preamble; a longer sweep would have started a second concurrent pass.

    AND THE CAUSE WAS NOT RECOVERABLE AFTER THE FACT, which is why this also SAYS what it
    did. `clear_worker_failure` runs on every healthy pass, so a loop that died and
    restarted leaves no trace by the next poll -- and a restarted loop has an empty
    `_running` while the old daemon thread is still alive, which is the one mechanism
    `keep` cannot see. A reclaim that names each job it requeues turns the next occurrence
    into a fact instead of a deduction.
    """
    held = {str(one) for one in keep}
    reclaimed = 0
    for stuck, target in SETTLED_WITHOUT_ITS_WORKER.items():
        # READ BEFORE WRITING, so each row can be named and each decision logged. The
        # blanket `UPDATE ... WHERE status = ?` this replaces could not tell anybody
        # WHICH job it had moved, which is how a reclaim of a live job left a duplicated
        # preamble as its only evidence.
        rows = conn.execute(
            "SELECT job_id, job_ref FROM crawl_job WHERE status = ? ORDER BY job_id",
            (stuck.value,)).fetchall()
        for job_id, job_ref in rows:
            if job_ref in held:
                # NOT AN ORPHAN. A thread of this runtime is working on it, so the
                # status is the truth and the sweep is the thing that is wrong.
                append_log(
                    conn, int(job_id),
                    f"orphan sweep: left {job_ref} at {stuck.value} — this runtime is "
                    "running it, so it is not an orphan",
                    level=LogLevel.INFO)
                continue
            conn.execute(
                "UPDATE crawl_job SET status = ?, control = ?, "
                " finished_at = CASE WHEN ? = 'cancelled' THEN ? ELSE finished_at END "
                "WHERE job_id = ?",
                (target.value, JobControl.NONE.value, target.value, utc_now_iso(),
                 job_id))
            append_log(
                conn, int(job_id),
                f"orphan sweep: {job_ref} was {stuck.value} with no runtime behind it, "
                f"so it is now {target.value}",
                level=LogLevel.WARNING)
            reclaimed += 1
    # THE SWEEP SAYS WHEN IT RAN, and it says so even when it reclaimed nothing.
    #
    # OP-19. `Engine.start()` in the chaos test waited for /api/health and then
    # read crawl_job.status immediately — but health is answered by the HTTP
    # thread the moment the server binds, while this sweep runs on the WORKER
    # thread after it connects. Which of the two won was a coin toss: the test
    # failed three runs in four on a loaded Windows machine and passed reliably
    # on the Linux runner, so it read as "works in CI, broken locally" and
    # invited exactly the wrong diagnosis.
    #
    # Nothing here needed fixing — the reclaim was always correct. What was
    # missing is that the engine knew it had finished and nobody could ask.
    #
    # Written UNCONDITIONALLY, before the `if reclaimed` above would have
    # returned early: "no orphans found" is a completed sweep, and a marker that
    # only appears when there was damage cannot be waited on by anyone.
    conn.execute(
        "INSERT INTO scrapex_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (RECLAIM_KEY, utc_now_iso()))
    conn.commit()
    return reclaimed


def _finish(conn: sqlite3.Connection, job_id: int, status: JobStatus, error_summary: str | None) -> None:
    _update(conn, job_id, status=status.value, stage=None, current_source_key=None,
            finished_at=utc_now_iso(), last_heartbeat_at=utc_now_iso(),
            control=JobControl.NONE.value, error_summary=error_summary)
    append_log(conn, job_id, f"job {status.value}",
               level=LogLevel.ERROR if status == JobStatus.FAILED else LogLevel.INFO)
    conn.commit()


# ---- the background worker ---------------------------------------------------

class DatabaseStillHeld(RuntimeError):
    """The worker did not let go of the warehouse within the hold's bound.

    `jobs` names the jobs of this runtime whose threads hold their own connections; it
    is empty when the loop itself was still busy, so a caller never blames a crawl that
    is not there (#2035).
    """

    def __init__(self, jobs: list[str], waited_s: float) -> None:
        self.jobs = jobs
        self.waited_s = waited_s
        super().__init__(
            f"jobs {', '.join(jobs)} hold the database" if jobs else
            f"the job worker did not let go of the database within {waited_s:g}s")


class JobRunner:
    """One poll loop that dispatches queued jobs, running several at once.

    The LOOP is single-threaded and owns scheduling, the heartbeat and the rate
    refresh. Each JOB runs on its own thread with its own connection, up to the
    owner's "Sites crawled at the same time" setting — so ten single-source
    schedules firing together crawl ten sites at once instead of nine waiting on
    one. The single-WRITER invariant (A10) is unchanged: it was never the single
    thread that guaranteed it — the process-wide write lock did, and it now
    serialises those job threads' ingests the same way it always serialised the
    crawl against the HTTP process. Two jobs never touch one site together
    because every lane passes the shared _CrawlAdmission's per-host reservation.

    At budget 1 (the shipped default) this is exactly one job at a time, byte
    for byte the old behaviour; raising the setting is what turns it on.
    """

    def __init__(self, db_path, manifest_provider: Callable[[], object],
                 poll_interval_s: float = 0.5, capture: Callable | None = None,
                 path_provider: Callable[[], str] | None = None) -> None:
        self._db_path = db_path
        # Where the warehouse is NOW. The worker used to open one connection at
        # start and hold it forever, so after a move or a compaction it kept
        # crawling into the superseded file and everything it gathered landed
        # where nothing else in the product would ever read it.
        self._path_provider = path_provider or (lambda: db_path)
        self._manifest_provider = manifest_provider
        self._poll_interval_s = poll_interval_s
        self._capture = capture          # injectable so the thread itself is testable
        self._stop = threading.Event()
        # A SWITCH OF THE FILE NEEDS IT LET GO OF, AND KEPT LET GO OF (#982). `_hold` is
        # set by whoever is about to rename the warehouse; `_let_go` is the loop's answer
        # that it has closed its connection and is staying away. See `database_held`.
        self._hold = threading.Event()
        self._let_go = threading.Event()
        self._thread: threading.Thread | None = None
        # job_ref -> its running thread. The loop launches into this and reaps
        # from it; the SAME admission below is shared by every job in it, which
        # is the only way its per-host rule can span jobs rather than one.
        self._running: dict[str, threading.Thread] = {}
        self._admission: _CrawlAdmission | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="scrapex-jobs", daemon=True)
        self._thread.start()

    @property
    def is_alive(self) -> bool:
        """Whether the crawl worker, not merely the HTTP process, is running."""
        return bool(
            self._thread is not None
            and self._thread.is_alive()
            and not self._stop.is_set()
        )

    def stop(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
            self._thread = None

    def _locked_capture(self, conn: sqlite3.Connection, entry,
                        job_id: int | None = None, **extras) -> CaptureResult:
        # Whatever run_job_once decided the capture needs — history, resume,
        # archive_first — travels straight through: this seam only ADDS the
        # write lock, so it must not enumerate (and stale-out on) the keyword
        # set capture_source accepts. Forwarding **extras is why a full_rebuild's
        # archive_first reaches capture instead of dying here (owner-reported:
        # every rebuild failed on an unexpected 'archive_first').
        #
        # The lock is passed DOWN so it wraps only the ingest write, not the
        # network crawl. Holding it across the whole fetch made every unrelated
        # UI write fail with a conflict for the duration of a crawl.
        return capture_source(conn, entry, job_id,
                              lock=lambda: dbmod.write_lock(self._db_path),
                              **extras)

    def running_jobs(self) -> list[str]:
        """The jobs this runtime is executing now, each on a thread that holds its own
        connection to the warehouse."""
        return sorted(ref for ref, thread in dict(self._running).items()
                      if thread.is_alive())

    @contextmanager
    def database_held(self, timeout_s: float | None = None):
        """Close the worker's connection, and keep it closed until the block ends.

        `release_database` stood here and was a flag, not a lease (#982): the loop
        dropped its handle and reopened it one poll later, while a restore spent about
        two minutes reading, copying and re-reading his 2.5 GB before the rename that
        needs the file unheld. On Windows every restore of a warehouse that size failed
        with WinError 32 on an idle engine (#2035).

        NOTHING NEW STARTS WHILE THIS IS ASKED. A job thread holds its own connection and
        cannot be torn mid-wave, so the loop lets go only once the wave is empty, and
        dispatches nothing meanwhile. A wave that outlasts `timeout_s` is a refusal that
        names its jobs (`DatabaseStillHeld`), never a rename attempted under its handles.

        A loop that is not running holds nothing, so there is nothing to wait for.
        `timeout_s` defaults to `HOLD_WAIT_S`, read when asked rather than when defined.
        """
        if timeout_s is None:
            timeout_s = HOLD_WAIT_S
        if not self.is_alive:
            yield
            return
        self._let_go.clear()
        self._hold.set()
        try:
            if not self._let_go.wait(timeout_s):
                raise DatabaseStillHeld(self.running_jobs(), timeout_s)
            yield
        finally:
            self._hold.clear()

    def _stay_away(self, conn: sqlite3.Connection | None) -> None:
        """Let go of the warehouse and stay away while a switch of the file is held.

        The caller holds no connection afterwards, so the first pass after the hold
        reopens whatever file is there then -- the restored one -- through the loop's
        reconnect, which reclaims what that file says was mid-flight.
        """
        if conn is not None:
            conn.close()
        while self._hold.is_set() and not self._stop.is_set():
            self._let_go.set()       # every turn: a later holder clears it before asking
            self._stop.wait(_HOLD_POLL_S)

    def _follow_the_warehouse(self, conn: sqlite3.Connection) -> sqlite3.Connection:
        """Reopen if the database moved under us; otherwise return `conn` as is.

        Checked between jobs, never during one: a crawl that started against one
        file must finish against it, and the switch is only safe at the same
        boundary the pause and cancel controls already use.

        NOTHING IS COMMITTED UNTIL THE NEW HANDLE EXISTS. Moving `_db_path` up front
        meant that a connect which raised (a migration mismatch, a locked file, an
        unplugged drive) left the loop holding a CLOSED connection that the guard
        above then returned on every later pass: no crawls, no scheduler, no
        heartbeat, and the failure recorder's own rollback raising on the same dead
        handle, so nothing was written anywhere. It is now committed only on
        success, and the caller drops the dead handle — so a transient fault stays
        transient.

        A RESTORE DOES NOT COME THROUGH HERE: its file keeps the same path, and the
        worker stays away from it while it is switched (`database_held`).
        """
        current = str(self._path_provider())
        if current == str(self._db_path):
            return conn
        conn.commit()
        conn.close()
        fresh = dbmod.connect(current)
        # ANYTHING LEFT RUNNING BELONGS TO THE OLD FILE -- and `keep` is passed anyway.
        # `_loop` only reaches this when `self._running` is empty, so the set is empty and
        # the behaviour is unchanged; but that guard is forty lines away and invisible
        # from here, and this call would requeue a live job the day it moves.
        reclaim_orphaned_jobs(fresh, keep=set(self._running))
        fresh.commit()
        self._db_path = current
        return fresh

    def _refresh_rates(self, conn) -> None:
        """Keep the USD column's exchange rates current, quietly.

        Rate-limited to six hours, so a poll costs the small reads in
        rates.refresh_is_due and stops there. Isolated from the job loop: a
        Google Finance outage must never stop a crawl from running — the USD
        column is an aid to ranking, and the prices are the product.

        THE DECLINE HAS TO BE CHEAP, and for a long time it was not. The
        six-hour throttle lives inside refresh_if_due, so this read as free —
        but `HttpFetcher()` was built to be passed IN, before that function
        could decline, and its httpx.Client reloads the OS certificate store:
        1.3s of CPU, twice a second, for a client no request was ever made
        with. An idle `scrapex ui` sat at ~44% of a core and quietly stretched
        everything else on the machine, including this suite's own timings
        (a migrate() measured 5.9s under two idle engines against 1.9s beside
        none). Asking first is the whole fix.
        """
        from . import rates

        # Before the lock and before the fetcher: a decline must touch nothing
        # but small reads. Taking the write lock 172,800 times a day to be told
        # no was the cheaper half of the same mistake.
        try:
            if not rates.refresh_is_due(conn):
                return
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            self._record_failure(conn, exc)
            return

        from .connectors.base import HttpFetcher

        try:
            # The write lock, like every other write. Without it this blocked a
            # job the owner queued: the refresh runs on the worker's FIRST pass,
            # and this warehouse prices in 93 currencies (GPP's global fuel
            # data), so it held the database through 93 fetch-and-store cycles
            # while /api/jobs was trying to insert a row.
            with dbmod.write_lock(self._db_path):
                batch = rates.refresh_if_due(conn, HttpFetcher())
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            self._record_failure(conn, exc)
            return
        if batch is None:
            return
        # NOT the job log: job_log_entry.job_id is NOT NULL with a foreign key,
        # and a rate refresh is not a job. It goes to scrapex_meta beside the
        # heartbeat, where /api/health can read it — the same reasoning that put
        # the worker's failure there rather than on a stderr nobody sees under
        # pythonw. Warnings are per-currency by design (the Turkey rule), so one
        # bad quote page is reported and the rest still land.
        conn.execute(
            "INSERT INTO scrapex_meta (key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (RATES_NOTE_KEY, json.dumps({
                "at": utc_now_iso(),
                "stored": len(batch.rates),
                "warnings": batch.warnings[:20],
            }, ensure_ascii=False)))
        conn.commit()

    def _fire_schedules(self, conn: sqlite3.Connection) -> None:
        """Fire what is due, under the write lock and never around it (#1596, D5).

        `scheduler.fire_due_under_lock` is the rule, shared with `run-due`. A slot it
        could not decide this poll -- another app writing, or our own ingest holding
        the gate past the wait -- is in its held-out record, so the next poll, or a
        restarted engine, decides it.
        """
        # Imported lazily: scheduler imports this module, so a top-level import
        # here would be circular.
        from .scheduler import HeldOutUnreadable, fire_due_under_lock

        try:
            fire_due_under_lock(conn, self._db_path, self._manifest_provider(),
                                SCHEDULE_LOCK_TIMEOUT_S)
        except dbmod.DbLockedError:
            return                      # recorded; decided on a later poll
        except (OSError, HeldOutUnreadable) as exc:
            # THE SCHEDULE'S FAULT, NOT EVERY JOB'S (#1609's class): a held-out record
            # that cannot be read or written -- a sharing violation, an ACL, a directory
            # at its path -- is recorded where /api/health reads it, and the loop goes
            # on to `_dispatch`, so a job he started by hand still starts.
            traceback.print_exc(file=sys.stderr)
            self._record_failure(conn, exc)

    def _loop(self) -> None:
        conn = dbmod.connect(self._db_path)
        try:
            reclaim_orphaned_jobs(conn)     # a previous runtime may have died mid-run
            while not self._stop.wait(self._poll_interval_s):
                try:
                    self._reap_finished()
                    # A SWITCH OF THE FILE IS WAITING (`database_held`), and nothing of
                    # this runtime still holds it: let go, and stay away until it is
                    # done. Before the reconnect below, which is how the first pass
                    # afterwards opens the file the switch left in place.
                    if self._hold.is_set() and not self._running:
                        try:
                            self._stay_away(conn)
                        finally:
                            conn = None
                        continue
                    if conn is None:
                        # A previous pass released the handle and could not get
                        # a new one, or a switch of the file has just ended.
                        # Retrying here is the whole recovery: the fault that broke
                        # the reopen (an unplugged drive, a locked file) is usually
                        # over by the next poll.
                        # NEVER CREATES (#2041): a switch refused twice leaves the
                        # live path empty with his data one name away, and a file
                        # made here is what the next start would have trusted.
                        conn = dbmod.connect(self._db_path, create=False)
                        # `keep` IS THE DIFFERENCE BETWEEN A CRASH AND A RECONNECT.
                        # `reclaim_orphaned_jobs` justifies itself with "at startup any
                        # in-flight job is ours and nobody else's" -- true there, and
                        # false HERE: this pass runs while job threads of this same
                        # runtime are working, and requeueing one makes `_dispatch` start
                        # it a second time on a second thread over the same rows. The
                        # startup call twenty lines up passes nothing, which is correct:
                        # at startup nothing of ours is running.
                        reclaim_orphaned_jobs(conn, keep=set(self._running))
                    # A database move changes the live file, which cannot happen
                    # under a live crawl handle — so the reopen
                    # waits until every job thread has let its connection go.
                    # This is the same boundary the single-job worker used
                    # ("between jobs"); with several jobs it is "between waves".
                    if not self._running:
                        try:
                            conn = self._follow_the_warehouse(conn)
                        except BaseException:
                            # The old handle is closed and the new one never
                            # opened. Holding the dead object is what turned a
                            # passing fault into a permanently silent worker.
                            conn = None
                            raise
                    touch_runtime_heartbeat(conn)   # proof of life for enqueue-only clients
                    # Reaching here IS the recovery: the loop is running and
                    # the warehouse is writable. Clearing later would leave an
                    # idle worker showing a fault it already survived, because
                    # an idle pass `continue`s before it gets there.
                    clear_worker_failure(conn)
                    conn.commit()
                    if self._hold.is_set():
                        # A switch of the file waits for this wave to end: start
                        # nothing new, and take no lock it is holding.
                        continue
                    # The local runtime IS the scheduler (spec 26) — browser
                    # alarms cannot be relied on to wake anything.
                    self._fire_schedules(conn)
                    self._refresh_rates(conn)
                    self._dispatch(conn)
                except Exception as exc:
                    # ...but NEVER silently. Swallowing this used to leave a job
                    # 'running' forever (blocking its source's schedules) or spin
                    # the loop on it at poll speed with nothing written anywhere.
                    # A job that blew up records and parks ITSELF (see _start_job);
                    # this handler is for the loop's own scheduling work.
                    traceback.print_exc(file=sys.stderr)
                    self._record_failure(conn, exc)
        except BaseException as exc:
            # The loop itself is gone — the connect, the orphan reclaim, or
            # anything the inner handler could not hold. This is the case
            # that produced a live port and a dead worker with nothing said
            # anywhere, so it is recorded before the thread unwinds.
            traceback.print_exc(file=sys.stderr)
            try:
                record_worker_failure(dbmod.connect(self._db_path, create=False), exc,
                                      fatal=True)
            except Exception:
                traceback.print_exc(file=sys.stderr)
            raise
        finally:
            if conn is not None:
                conn.close()

    # ---- concurrent job dispatch --------------------------------------------

    def _reap_finished(self) -> None:
        """Drop the threads of jobs that have returned. Cheap; every poll.

        A finished job thread has already recorded its own outcome and closed
        its own connection (see _start_job); reaping is only bookkeeping, so the
        wave can shrink and let the next queued job in.
        """
        for job_ref, thread in list(self._running.items()):
            if not thread.is_alive():
                thread.join()
                del self._running[job_ref]

    def _next_startable(self, conn: sqlite3.Connection) -> str | None:
        """The lowest-id queued job that is not already in flight.

        Membership in `_running` — not a status flip — is what stops the same
        job being picked twice in the window before its thread sets 'preparing'.
        That keeps run_job_once the single place a job's status changes, so its
        careful "control is not cleared here" invariant is never second-guessed
        from the loop.
        """
        running = set(self._running)
        for row in conn.execute(
                "SELECT job_ref FROM crawl_job WHERE status = ? ORDER BY job_id",
                (JobStatus.QUEUED.value,)):
            if row[0] not in running:
                return row[0]
        return None

    def _dispatch(self, conn: sqlite3.Connection) -> None:
        """Fill the wave up to the budget with queued jobs.

        A move pending, or a hold (`database_held`), means a switch of the file is
        waiting on our handles, so nothing new starts until the wave drains — see
        the loop. The admission is created
        once per wave and reused while any job runs, because a NEW admission per
        job would give each its own host locks and the cross-job rule would
        govern nothing. Its budget is re-read only when the wave is empty, so a
        setting change takes effect between waves rather than mid-crawl.
        """
        if str(self._path_provider()) != str(self._db_path) or self._hold.is_set():
            return
        capacity = job_capacity(conn)
        if not self._running or self._admission is None:
            self._admission = _CrawlAdmission(capacity)
        while len(self._running) < capacity:
            job_ref = self._next_startable(conn)
            if job_ref is None:
                return
            self._start_job(job_ref, self._admission)

    def _start_job(self, job_ref: str, admission: _CrawlAdmission) -> None:
        """Run one job on its own thread, with its own connection.

        A job thread cannot borrow the loop's connection (sqlite3 forbids one
        across threads), so it opens and closes its own. It records and parks
        ITSELF on failure — the loop's handler cannot, because the loop no longer
        waits on the job. Registered in `_running` BEFORE it starts so the very
        next poll cannot re-pick it.
        """
        def run() -> None:
            conn = None
            try:
                conn = dbmod.connect(str(self._db_path))
                job = get_job(conn, job_ref)
                if job is None:
                    raise KeyError(f"unknown job_ref {job_ref!r}")
                # ONE LOOKUP, NOT A CHAIN. `runner_for` returning `None` means the
                # price crawl, which is the only kind whose runner needs more than
                # `(conn, job_ref)` -- see `SPECIALISED_RUNNERS`.
                runner = runner_for(job.get("job_kind", "crawl"))
                if runner is not None:
                    # THE ADMISSION GOES TO EVERY KIND, NOT ONLY THE PRICE CRAWL. It used
                    # to reach `run_job_once` alone, so a `directory_crawl` job crawled
                    # outside the per-host reservation -- and `test_two_jobs_never_crawl_
                    # one_host_at_the_same_time` could not see it, because its helper
                    # drives `run_job_once` directly rather than coming through here.
                    runner(conn, job_ref, admission=admission)
                else:
                    run_job_once(conn, job_ref, self._manifest_provider(),
                                 capture=self._capture or self._locked_capture,
                                 backup=lambda: backup_database(self._db_path),
                                 # Only the worker knows a real path to reopen, so
                                 # only the worker can offer concurrency.
                                 connect=lambda: dbmod.connect(str(self._db_path)),
                                 admission=admission)
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                self._record_failure(conn, exc)
                if conn is not None:
                    self._fail_orphan(conn, job_ref, exc)
            finally:
                if conn is not None:
                    conn.close()

        thread = threading.Thread(target=run, name=f"scrapex-job-{job_ref}",
                                  daemon=True)
        self._running[job_ref] = thread
        thread.start()

    def _record_failure(self, conn: sqlite3.Connection | None, exc: BaseException) -> None:
        """Write the failure even when the worker no longer holds a connection.

        The pass that has no handle is exactly the pass whose reason the owner
        most needs — a reopen that failed — and it was the one pass that
        recorded nothing, because the recorder was handed the closed handle and
        its rollback raised on the way in.
        """
        if conn is not None:
            record_worker_failure(conn, exc, fatal=False)
            return
        try:
            spare = dbmod.connect(self._db_path, create=False)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            return
        try:
            record_worker_failure(spare, exc, fatal=False)
        finally:
            spare.close()

    @staticmethod
    def _fail_orphan(conn: sqlite3.Connection, job_ref: str, exc: BaseException) -> None:
        """Park a job whose execution blew up, on a fresh transaction so the
        failure record cannot be rolled away with the thing that failed."""
        try:
            # THE RECORDER BEFORE THIS LEAVES ITS FAILED `BEGIN` OPEN, and a write inside it
            # is an upgrade SQLite refuses at once, with no wait: on a warehouse another app
            # held, that left the row `running` with no worker (#1802).
            conn.rollback()
            job = get_job(conn, job_ref)
            if job is None or job["status"] in {s.value for s in TERMINAL_JOB_STATUSES}:
                return
            append_log(conn, job["job_id"], f"worker error: {exc}", level=LogLevel.ERROR)
            _finish(conn, job["job_id"], JobStatus.FAILED, f"worker error: {exc}")
        except Exception:
            conn.rollback()
            traceback.print_exc(file=sys.stderr)

    @staticmethod
    def _next_queued(conn: sqlite3.Connection) -> str | None:
        row = conn.execute(
            "SELECT job_ref FROM crawl_job WHERE status = ? ORDER BY job_id LIMIT 1",
            (JobStatus.QUEUED.value,),
        ).fetchone()
        return row[0] if row is not None else None

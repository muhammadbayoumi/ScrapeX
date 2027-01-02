"""ScrapeX local web app: HTML browse UI + a JSON API for the Chrome extension.

Read routes go through reports.py (zero SQL in the web layer, DRY). The one
WRITE route (/api/capture) runs a connector + ingest under the DB write lock
(A10) — the extension triggers it but never parses anything itself; extraction
stays in the Python connectors.

Bound to 127.0.0.1 by the CLI — a local, single-machine surface.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import shutil
import sqlite3
import threading
import time
import zipfile
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import anyio
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .. import (
    bundle,
    catalog,
    compaction,
    datasetjob,
    dieselsheet,
    directories,
    directoryjob,
    exchangerates,
    interpreter,
    lightfile,
    localinbox,
    nativehost,
    pricehistory,
    profilejob,
    provenance,
    rates,
    retention,
    source_settings,
    sourceboard,
    taxonomy,
    tenderjob,
    tenders,
)
from .. import db as dbmod
from .. import tax as taxes
from .. import jobs as jobs_module
from .. import version as engine_version
from ..capture import capture_source, crawl_settings
from ..catalog_models import SiteCreate
from ..changes import CHANGE_TYPE_WORDS, change_summary, recent_changes
from ..config import (
    RefusedHostError,
    SourceEntry,
    canonical_host,
    checked_host,
    load_manifest,
    resolve_manifest_path,
)
from ..connectors.base import CrawlBlocked, HostRefused, HttpFetcher, resolve_user_agent
from ..connectors.factory import _BUILDERS, supports_history
from ..databases import (
    DatabaseKindError,
    DatabaseMigrationError,
    DatabaseRegistry,
    DatabaseUnavailableError,
    EngineDatabase,
)
from ..enrichment.matching import registrable_domain
from ..extract import service as extract_service
from ..extract.api import create_extraction_router
from ..features import manifest as feature_manifest
from ..fields import (
    arranged,
    delete_view,
    ensure_fields,
    fields_as_seeded,
    list_fields,
    list_views,
    promotable_attributes,
    reorder,
    reset_view,
    save_view,
    set_display_name,
    set_promotion,
    set_visibility,
    visible_columns,
    with_card_columns,
)
from ..ingest import get_source_id
from ..jobs import (
    JobRunner,
    create_job,
    get_job,
    host_of_url,
    job_log_count,
    job_logs,
    list_jobs,
    set_control,
    worker_health,
)
from ..localsheets import workbook_bytes
from ..manifest_io import DuplicateSourceError, add_source, remove_source, update_source
from ..matching import (
    ConflictError,
    Decision,
    decide,
    pending_reviews,
    suggest_for_source,
    undo_decision,
)
from ..outputs import (
    NotConfiguredError,
    all_destinations,
    apps_script_script_text,
    apps_script_send,
    apps_script_status,
    apps_script_test,
    excel_export,
    excel_status,
    rotate_funnel_token,
)
from ..paths import name_inside
from ..payload import utc_now_iso
from ..probe import probe as probe_url
from ..publish import UnexportableCell, workbook_tables
from ..reports import (
    BROWSE_COLUMNS,
    FILTERABLE,
    SORTABLE,
    SourceSummary,
    browse_google_finance_rates,
    browse_observations,
    column_presence,
    column_seed,
    crawl_history,
    data_model_report,
    export_source_table,
    facet_options,
    google_finance_status,
    history_counts,
    list_sources,
    offer_card,
    offer_identity,
    offer_observations,
    parse_filters,
    price_extremes,
    registered_source_keys,
    schema_report,
    table_payload,
    watch,
)
from ..scheduler import get_schedule, list_schedules, upsert_schedule, zone_exists
from ..settings import UnknownSettingError, get_state, public_settings
from ..settings import get as settings_get
from ..settings import save as save_settings
from ..settings import set_state as set_settings_state
from ..snapshotcrawl import stored_under_run
from ..sourceresolver import RefusedSource, SourceResolver
from ..sources_admin import SourceKeyInUse, rename_source, source_footprint
from ..storage import (
    FREE_SPACE_MARGIN,
    StorageRefused,
    backup_folder,
    backup_now,
    base_stem,
    check_move,
    export_database,
    free_space,
    list_backups,
    list_bundles,
    listed_backup,
    migrate_location,
    open_folder,
    reconcile_active,
    repair,
    resolve_db_path,
    restore,
    start_fresh,
    storage_status,
    wipe_source,
)
from ..storage import compact as storage_compact
from ..storage import health as storage_health
from ..storage import row_counts as storage_row_counts
from ..ui_manifest import ui_manifest, workspace_navigation_groups
from ..vocab import (
    TERMINAL_JOB_STATUSES,
    Authority,
    Cadence,
    ConnectorFamily,
    ExtractKind,
    ExtractScope,
    Fetcher,
    JobControl,
    JobStatus,
    MissedRunPolicy,
    OverlapPolicy,
    RunMode,
    ScheduleFrequency,
    VatMode,
)
from .catalog_api import create_catalog_router
from .database_api import create_database_router, create_domain_health_router
from .update_api import create_update_router

#: The appearance registry, server side, and it MUST agree with the Map in
#: `design/appearance.js`. Two surfaces cannot import from each other at
#: runtime, so agreement is asserted by a test rather than achieved by sharing:
#: `tests/test_the_appearance_registry_agrees_across_both_surfaces.py` parses the
#: JavaScript and compares it with these two names, because the failure mode of a
#: divergence is silent in a way that is worth spelling out.
#:
#: WHAT USED TO HAPPEN WHEN THESE DISAGREED, measured on this code: the panel
#: POSTs the new palette, this function raises 400, and `pushRemote` in
#: appearance.js returns `response.ok` from inside a try block whose value both
#: call sites discard -- so nothing is reported. Meanwhile `pullRemote` keeps
#: succeeding, because GET answers 200 with `{"appearance": null}`, which resets
#: `consecutiveFailures` on every tick and means the QUIET_AFTER_FAILURES backoff
#: never engages. The result is a 2-second write loop that runs for as long as the
#: panel is open, tells the user nothing, and never persists their choice.
#:
#: R-59 decision 3: `whatsapp` and `github` are legacy compatibility ALIASES for
#: `brand` and `blue`. Before R-73 this function enforced only the aliases while
#: the registry they alias did not exist -- OP-82, now closed. Both spellings are
#: accepted here because every appearance stored before 2026-08-28 uses the old
#: one, and the value is canonicalised on the way in so the warehouse ends up
#: holding one name per palette rather than two.
# R-85, 2026-08-31: one colour choice. `brand`, `blue` and device colours were
# deleted -- «احذف الثلاثة وابق supabase وحده». The retired ids stay ACCEPTED rather
# than refused, because every appearance stored before that date carries one of
# them: the panel resolves them to `supabase` client-side, and a 400 here would
# make an old stored record un-saveable instead of quietly current.
APPEARANCE_PALETTES = ("supabase",)
# R-85, 2026-08-31: all four retired ids resolve to the one choice that remains.
# `test_both_surfaces_resolve_the_same_legacy_aliases` compares this map against
# design/appearance.js's, because a disagreement loses a real user's stored choice
# on one surface and keeps it on the other.
APPEARANCE_PALETTE_ALIASES = {
    "whatsapp": "supabase",
    "github": "supabase",
    "brand": "supabase",
    "blue": "supabase",
}


def _appearance_value(body: dict | None) -> dict:
    """Validate the small cross-surface appearance contract.

    Keeping this allowlist at the boundary prevents an old or modified extension
    from persisting arbitrary CSS values for the Workspace to consume.
    """
    candidate = body if isinstance(body, dict) else {}
    mode = candidate.get("mode")
    scheme = candidate.get("scheme")
    palette = candidate.get("palette")
    device_colors = candidate.get("deviceColors")
    updated_at = candidate.get("updatedAt")
    if mode not in {"manual", "device"}:
        raise HTTPException(status_code=400, detail="mode must be manual or device")
    if scheme not in {"light", "dark"}:
        raise HTTPException(status_code=400, detail="scheme must be light or dark")
    palette = APPEARANCE_PALETTE_ALIASES.get(palette, palette)
    if palette not in APPEARANCE_PALETTES:
        raise HTTPException(
            status_code=400,
            detail="palette must be one of " + ", ".join(APPEARANCE_PALETTES))
    if not isinstance(device_colors, bool):
        raise HTTPException(status_code=400, detail="deviceColors must be true or false")
    if isinstance(updated_at, bool) or not isinstance(updated_at, (int, float)) or updated_at < 0:
        raise HTTPException(status_code=400, detail="updatedAt must be a positive timestamp")
    return {
        "mode": mode,
        "scheme": scheme,
        "palette": palette,
        "deviceColors": device_colors,
        "updatedAt": int(updated_at),
    }


def _google_finance_setting_values(body: dict) -> dict:
    """Validate and canonicalise the two public rate-control settings."""
    values = dict(body or {})
    if "google_finance_auto_refresh" in values:
        raw = values["google_finance_auto_refresh"]
        accepted = isinstance(raw, (bool, int, str)) and raw in {
            True, False, "0", "1", "true", "false",
        }
        if not accepted:
            raise HTTPException(
                status_code=400,
                detail="google_finance_auto_refresh must be true or false",
            )
        values["google_finance_auto_refresh"] = (
            "1" if raw in {True, "1", "true"} else "0"
        )
    if "google_finance_refresh_hours" in values:
        try:
            hours = float(values["google_finance_refresh_hours"])
        except (TypeError, ValueError):
            hours = math.nan
        if (not math.isfinite(hours)
                or not rates.MIN_REFRESH_HOURS <= hours <= rates.MAX_REFRESH_HOURS):
            raise HTTPException(
                status_code=400,
                detail=("google_finance_refresh_hours must be between "
                        f"{rates.MIN_REFRESH_HOURS:g} and "
                        f"{rates.MAX_REFRESH_HOURS:g}"),
            )
        values["google_finance_refresh_hours"] = f"{hours:g}"
    return values
def _time_zone_value(body: dict | None) -> dict:
    """Validate the shared display time zone (spec 33 §6.4).

    An unknown identifier is REFUSED rather than stored: a zone that cannot
    resolve here would show every timestamp in the fallback zone forever while
    the saved preference claimed otherwise, which is the one failure the owner
    could not diagnose from the screen. `zone_exists` is the scheduler's own
    check — the same tz database, so a zone that can be scheduled can be
    displayed and the two can never disagree.

    An empty string is valid and means "follow the zone each browser detects".
    """
    candidate = body if isinstance(body, dict) else {}
    zone = candidate.get("zone")
    updated_at = candidate.get("updatedAt")
    if zone is None:
        zone = ""
    if not isinstance(zone, str):
        raise HTTPException(status_code=400, detail="zone must be an IANA identifier")
    zone = zone.strip()
    if zone and not zone_exists(zone):
        raise HTTPException(
            status_code=400,
            detail=f"{zone!r} is not a known IANA time zone identifier")
    if isinstance(updated_at, bool) or not isinstance(updated_at, (int, float)) \
            or updated_at < 0:
        raise HTTPException(status_code=400, detail="updatedAt must be a positive timestamp")
    return {"zone": zone, "updatedAt": int(updated_at)}


def database_state(request: Request) -> dict:
    """Runtime status for every page, derived from the request's own app.

    A context processor rather than a template global: the state is read from
    `request.app.state`, so two apps in one test process cannot report each
    other's databases.

    Every page carries it because the database is what every page is made of. A
    status the owner has to go looking for is a status they find out about from
    a failure instead.
    """
    runner = getattr(request.app.state, "runner", None)
    try:
        engine_connected = bool(runner and runner.is_alive)
    except Exception:
        engine_connected = False
    runtime = {"engine_state": {"connected": engine_connected}}

    registry = getattr(request.app.state, "databases", None)
    if registry is None:
        return {**runtime, "db_state": None}
    try:
        states = registry.health()
    except Exception:
        return {**runtime, "db_state": None}
    failed = {kind: item for kind, item in states.items() if not item["ok"]}
    return {
        **runtime,
        "db_state": {"ok": not failed, "all": states, "failed": failed},
    }


TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"),
                            context_processors=[database_state])


def _source_domain(value: str | None) -> str:
    """Presentation-only host label: no scheme, path, credentials, port, or www."""
    raw = (value or "").strip()
    if not raw:
        return ""
    parsed = urlsplit(raw if "://" in raw else f"//{raw}")
    host = (parsed.hostname or "").strip(".")
    return host[4:] if host.lower().startswith("www.") else host


def _dataset_freshness(conn, dataset_id: int) -> dict | None:
    """A dataset's freshness in the shape both source surfaces already read.

    THE FIELD NAMES ARE `ingest.last_successful_run`'s, ON PURPOSE, and one of
    them earns a word. `started_at` is what `freshnessLine` (extension/app.js)
    and `_source_list.html` print after *"Last crawled"*, so it holds the NEWEST
    capture. For a price run that instant is when the run began, because the run
    and its ingest are one transaction; the generic pipeline separates fetching
    from interpreting by design (docs/GENERIC-FETCH-SEAM.md), so there is no run
    interval to report and the honest instant is the last moment a page arrived.
    Its oldest page would understate the freshness by the length of the crawl —
    on his `contractors` dataset, by a day and twelve hours.

    AND IT CARRIES NO MEASURE BESIDE THE DATE, WHICH IS A DECISION. Both
    surfaces print `rows_seen` after the date, then fall back to
    `requests_count`; a dataset has an honest number for neither.

    * **Not `rows_seen`.** The obvious candidate is the dataset's own row count —
      and *seen* already means something else in this warehouse. `dataset_sighting`
      is *what the site showed us*, and on his `contractors` the two differ:
      **17,417 sighted against 17,304 stored**. Printing the stored count under
      the word `seen` would put a wrong answer to a question this schema can
      answer exactly. The card states the count on its own line anyway.
    * **Not `requests_count`.** The stored pages behind a dataset are not the
      requests its crawl spent: retries, 304s and the Arabic half of every
      muqawil page are all requests that leave no second row.

    So both stay 0, which `last_successful_run` already documents as an absence
    rather than a measurement of zero, and the line reads *"Last crawled …"* and
    stops.

    None when nothing has ever been ingested. The card then says "no successful
    crawl yet", which at that point is true.
    """
    captured_at = extract_service.last_evidence_captured_at(conn, dataset_id)
    if not captured_at:
        return None
    return {"started_at": captured_at, "finished_at": captured_at,
            "rows_seen": 0, "requests_count": 0,
            "products_discovered": 0, "errors_count": 0}


TEMPLATES.env.filters["source_domain"] = _source_domain
# The sidebar renders from the shared UI contract (scrapex/ui_manifest.py) —
# the same module /api/ui serves to the panel, so the surfaces cannot drift.
TEMPLATES.env.globals["workspace_navigation_groups"] = workspace_navigation_groups
# The job-status vocabulary reaches the templates from vocab.py rather than being
# re-typed in each of them. Four hand-copied sets had accumulated - two JS Sets
# used as polling stop-conditions and two Jinja tuples - and a status added to
# JobStatus but forgotten in one copy makes that page poll a finished job every
# eight seconds forever while painting the wrong badge. Exactly that happened
# once already, when completed_with_errors was introduced (migration 0020).
TEMPLATES.env.globals["TERMINAL_JOB_STATUSES"] = sorted(
    status.value for status in TERMINAL_JOB_STATUSES)
# "Did not finish cleanly": every terminal status but the two that are not trouble. A
# skip (#1596) is a schedule passing over a busy source, so it raises no danger tile and
# wears no `off` badge -- the panel draws it neutral too (`extension/jobsview.js`).
TEMPLATES.env.globals["UNCLEAN_JOB_STATUSES"] = sorted(
    status.value for status in TERMINAL_JOB_STATUSES
    if status not in (JobStatus.COMPLETED, JobStatus.SKIPPED))
# The one status /jobs draws differently by name: a skip never ran, so it states no
# progress and its reason is a note, not an error (#1596).
TEMPLATES.env.globals["SKIPPED_JOB_STATUS"] = JobStatus.SKIPPED.value
STATIC_DIR = Path(__file__).parent / "static"
PAGE_SIZE = 50
AVAILABILITY_OPTIONS = ("in_stock", "out_of_stock", "unknown")
# The page sizes offered. The largest is the cap browse_observations already
# enforces (reports.py) — offering a number the server would silently clamp
# would be a lie told by a dropdown.
PER_PAGE_OPTIONS = (25, 50, 100, 200)

# ---- who may talk to this engine ---------------------------------------------
# Binding to 127.0.0.1 keeps the port off the network. It does NOT keep the port
# away from the internet: every page the owner opens runs inside the browser that
# can reach it, so any site could fetch() this API. That is why the origin is
# checked here rather than trusted.

# Chrome extension ids are 32 characters drawn from a-p.
_ANY_EXTENSION = r"^chrome-extension://[a-p]{32}$"
# Hosts a loopback URL can carry. A DNS-rebinding page resolves its OWN name to
# 127.0.0.1 and so arrives with `Host: attacker.example`, which is refused.
# "testserver" is Starlette's TestClient default and resolves nowhere.
LOOPBACK_HOSTS = ["127.0.0.1", "localhost", "::1", "testserver"]


def allowed_extension_ids() -> list[str]:
    """The extension ids the native-messaging manifest already trusts.

    Reusing that file means there is ONE allowlist deciding which extension may
    drive this machine, instead of a second one here to keep in step with it —
    and the READER of it lives beside the file too, for the same reason: this
    module used to carry its own copy of the parsing.
    """
    return nativehost.allowed_extension_ids()


def extension_origin_regex() -> str:
    """One pattern, used both to answer CORS and to refuse everything else.

    With no manifest the owner has not run the one-time installer yet — a state
    transport.js deliberately supports — so any extension origin is accepted and
    every web origin is still refused. That leaves the attack that mattered
    closed (a page on the internet reaching this port) without stranding a panel
    whose engine is reachable only over HTTP.
    """
    ids = allowed_extension_ids()
    if not ids:
        return _ANY_EXTENSION
    return r"^chrome-extension://(%s)$" % "|".join(re.escape(i) for i in sorted(set(ids)))


class RefuseForeignOrigins(BaseHTTPMiddleware):
    """Refuse a browser origin that is not the extension, BEFORE any handler.

    CORS alone is not enough: the browser blocks the attacker from READING the
    reply, but the request has already run by then — and the routes that matter
    here are writes (start-fresh, restore, settings, native-host/register), where
    doing the work IS the damage. A request with no Origin header at all is the
    engine's own pages and local tools, and is left alone.
    """

    # The one exception, and why it has to exist: when the helper's allowlist no
    # longer names this extension — a reload from another folder gives it a new
    # id — the panel repairs that by posting its own id to the re-link route. Held
    # to the same stale allowlist, the repair would be locked out by the exact
    # fault it repairs, and the owner would be left with a dead panel and no
    # route back. Any EXTENSION may reach it. No web page can.
    RELINK_PATH = "/api/native-host/register"

    def __init__(self, app, pattern: str) -> None:
        super().__init__(app)
        self._pattern = re.compile(pattern)
        self._any_extension = re.compile(_ANY_EXTENSION)

    async def dispatch(self, request: Request, call_next):
        origin = request.headers.get("origin")
        pattern = (self._any_extension if request.url.path == self.RELINK_PATH
                   else self._pattern)
        # Browsers include Origin on same-origin writes as well as cross-origin
        # requests. The engine's own page is safe only when its scheme, host and
        # port match this request exactly; TrustedHostMiddleware independently
        # guarantees that this Host is loopback before the request reaches us.
        engine_origin = f"{request.url.scheme}://{request.url.netloc}"
        is_engine_page = origin == engine_origin
        if origin and not is_engine_page and not pattern.fullmatch(origin):
            return JSONResponse(
                status_code=403,
                content={"detail": "This engine answers its own pages and the ScrapeX "
                                   "extension only. A page from another site may not "
                                   "drive the warehouse on this machine."})
        return await call_next(request)


#: HOW LONG A SWITCH OF THE FILE WAITS FOR THE REQUESTS ALREADY INSIDE (#2035). A panel
#: request takes milliseconds; one that waits on the write lock the switch holds gives
#: up within `write_lock`'s ten seconds. One still inside after this holds the file,
#: and the refusal names it.
QUIET_WAIT_S = 15.0

#: How long a request that arrives while the door is shut waits outside before it is
#: answered as busy: past the longest a switch takes -- the wait above, the worker's
#: (`jobs.HOLD_WAIT_S`), SQLite's five seconds to fold the log, and the switch's patient
#: renames (`storage.RENAME_PATIENCE_S` each; seven at most, with a carried log and a
#: put-back), about 56 s in all.
HELD_REQUEST_WAIT_S = 60.0

#: The routes that shut the door themselves, so they never queue in front of it.
SWITCH_PATHS = frozenset({"/api/storage/restore", "/api/storage/start-fresh"})

#: Said when a job holds the file: before a restore copies anything, and when one starts
#: while the copy is made. "A JOB", not "a crawl": an interpretation or an enrichment
#: holds the file the same way, and Jobs is where each of them is stopped.
A_JOB_HOLDS_THE_FILE = ("A job is running, and it has the database open. Let it finish, "
                        "or cancel it on Jobs, then try again. Nothing was changed.")


class WarehouseDoor:
    """The requests inside the engine, and a door it shuts while it switches the file.

    Every handler opens the warehouse its own way -- `read_conn`, the registry's
    routers, `storage.health`'s own `sqlite3.connect` -- so the one place that sees all
    of them is the request itself. On Windows one open handle anywhere refuses the
    rename a restore makes (#2035), so a switch shuts the door, waits for the requests
    already inside, and opens it again once the copy is in place. A request that
    arrives meanwhile waits outside (`HoldAtTheDoor`) and is answered after.
    """

    def __init__(self) -> None:
        self._state = threading.Condition()
        self._inside: dict[int, tuple[str, float]] = {}
        self._tickets = itertools.count(1)
        self._shut = False

    def enter(self, what: str) -> int | None:
        """A ticket for a request to go in, or None while the door is shut."""
        with self._state:
            if self._shut:
                return None
            ticket = next(self._tickets)
            self._inside[ticket] = (what, time.monotonic())
            return ticket

    def leave(self, ticket: int) -> None:
        with self._state:
            self._inside.pop(ticket, None)
            self._state.notify_all()

    @contextmanager
    def shut(self, wait_s: float):
        """Keep new requests out, wait for those inside, and open again afterwards.

        A request still inside after `wait_s` holds the file: the door opens again at
        once and the refusal names it, because a door left shut is an engine that
        answers nothing.
        """
        with self._state:
            if self._shut:
                raise RuntimeError("the door is already shut; switches of the file are "
                                   "serialised by the write lock, so this is a defect")
            self._shut = True
            deadline = time.monotonic() + wait_s
            while self._inside:
                left = deadline - time.monotonic()
                if left <= 0:
                    self._shut = False
                    what, since = min(self._inside.values(), key=lambda one: one[1])
                    raise HTTPException(status_code=409, detail=(
                        "The database could not be set aside: the engine is still "
                        f"answering {what}, which started "
                        f"{time.monotonic() - since:.0f} s ago and may have it open. "
                        "Try again in a moment. Nothing was changed."))
                self._state.wait(left)
        try:
            yield
        finally:
            with self._state:
                self._shut = False


class HoldAtTheDoor:
    """Requests wait outside while the door is shut, then go in (`WarehouseDoor`).

    PURE ASGI, NOT `BaseHTTPMiddleware`: a request counts as inside until its last
    byte is sent, so a response that streams after its handler has returned is still
    a request holding what it reads.
    """

    def __init__(self, app, door: WarehouseDoor) -> None:
        self.app = app
        self.door = door

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] in SWITCH_PATHS:
            await self.app(scope, receive, send)
            return
        what = f"{scope['method']} {scope['path']}"
        deadline = time.monotonic() + HELD_REQUEST_WAIT_S
        while (ticket := self.door.enter(what)) is None:
            if time.monotonic() >= deadline:
                busy = JSONResponse(status_code=409, content={
                    "ok": False, "error": "database_busy",
                    "detail": "The engine is putting a database in place. Try again "
                              "in a moment."})
                await busy(scope, receive, send)
                return
            await anyio.sleep(0.02)
        try:
            await self.app(scope, receive, send)
        finally:
            self.door.leave(ticket)


def create_app(
    db_path: Path | str | None = None,
    # None, not MANIFEST_FILE: a default evaluated at import time cannot see
    # `SCRAPEX_SOURCES`, so the running engine read the repository's own twelve
    # shops whatever the environment said, and no test could drive it against a
    # shop it controls. `load_manifest(None)` resolves the variable, then the
    # repository file. An explicit path still wins over both.
    manifest_path: Path | str | None = None,
    start_worker: bool = False,
    *,
    databases: DatabaseRegistry | None = None,
    general_db_path: Path | str | None = None,
) -> FastAPI:
    # Identity only, as on the rest of the way up: see `cli._cmd_ui` (#1747).
    if databases is None and db_path is None:
        databases = DatabaseRegistry.defaults()
        databases.verify(integrity=False)
    if databases is not None:
        databases.verify(integrity=False)
        price_path = databases.engine.path
        general_database = databases.engine
    else:
        price_path = Path(db_path)  # explicit legacy-compatible test/session path
        # One database now, so the generic half is the same file as the price
        # half. `general_db_path` survives only as a legacy test/session knob
        # and names an engine database like any other.
        general_database = EngineDatabase(general_db_path) if general_db_path else None
        if general_database is not None:
            general_database.initialize()
    app = FastAPI(title="ScrapeX", docs_url=None, redoc_url=None)
    app.state.db_path = str(price_path)
    app.state.databases = databases
    app.state.general_database = general_database
    # RESOLVED TO A CONCRETE PATH, and not left as None: `add_source`,
    # `update_source` and `remove_source` are all handed this value
    # and all three default to MANIFEST_FILE, so a None reaching them becomes
    # `Path(None)` — every source edit in the panel would raise. Resolving once,
    # here, also means every later reload reads the same file this one did.
    app.state.manifest_path = str(resolve_manifest_path(manifest_path))
    app.state.manifest = load_manifest(app.state.manifest_path)

    def _follow_the_manifest() -> list[str]:
        """Write the manifest's `active` into the warehouse. Returns what moved.

        THE MANIFEST IS THE DEFINITION; THE WAREHOUSE IS THE CONSEQUENCE. An
        inactive source is never crawled, so its stored flag is never touched by
        a crawl either — which is exactly how the database came to claim all
        twelve sources were live while sources.yaml had five switched off.

        CALLED FROM EVERY PATH THAT RELOADS THE MANIFEST, and that is the fix
        rather than the reconciliation itself, which already existed. It had one
        caller: the panel's active toggle. So the warehouse followed the manifest
        only when the owner used that one control, and drifted silently whenever
        sources.yaml changed any other way — an edit by hand, an add, a rename, a
        remove, or a `git checkout`.

        That last one is not hypothetical. BACKLOG OP-2 records a manifest edit
        that existed on one machine, was reverted by a checkout, and went
        unnoticed for eleven days.

        Nothing reads the stored flag to decide a crawl — the scheduler asks
        `source_settings.effective`, the same answer written here (#1584) — so this
        repairs no behaviour. It repairs what the owner's own
        database SAYS, which is what he queries, exports, and will read from the
        Console.
        """
        conn = read_conn()
        try:
            return sorted(reconcile_active(conn, app.state.manifest))
        except Exception:
            # A warehouse that cannot be reconciled is a warehouse health
            # already reports on. Refusing to start over it would be worse.
            return []
        finally:
            conn.close()

    # The job worker owns ALL long-running crawls (spec 4). Tests drive the
    # synchronous seam instead, so the thread is opt-in.
    # The worker follows the warehouse: a move or a compaction changes
    # app.state.db_path, and a worker still holding the old file would crawl
    # into a database nothing else reads.
    # `R-78`: THE SCHEDULER RESOLVES A SOURCE THROUGH THE REGISTRY, NOT A FILE.
    # This is the whole wire. `SourceResolver` answers `.get(key)` for the manifest
    # first and `source_site` second, and it is duck-compatible with `Manifest` on
    # purpose -- `jobs.py` takes the manifest as a bare object and calls `.get`, so
    # passing a resolver here needs NO change to the scheduler and a contractor source
    # inherits host lanes, cross-job admission, pause/resume and per-source failure
    # isolation, none of which the CLI path has.
    app.state.runner = JobRunner(
        str(price_path),
        lambda: SourceResolver(app.state.manifest, lambda: dbmod.connect(app.state.db_path)),
        path_provider=lambda: app.state.db_path) if start_worker else None
    # Start the worker only after every route has been registered. The final
    # boundary below keeps app construction out of the orphan-resume race.

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # "Local-only" was never a boundary. Every page the owner browses runs in the
    # same browser that can reach 127.0.0.1, so allow_origins=["*"] handed every
    # site on the internet this engine's whole command surface: one fetch() to
    # POST /api/storage/start-fresh wipes the warehouse, /api/native-host/register
    # re-points the helper's allowlist, /api/outputs/apps-script/token mints the
    # funnel token AND — with the wildcard — lets the calling page read it back.
    #
    # A web origin is now refused before any handler runs. The extension is not:
    # its own id is read from the native-messaging manifest, the file that
    # already decides which extension may drive this machine, so there is one
    # allowlist rather than a second one to keep in step.
    origin_pattern = extension_origin_regex()
    # THE DOOR, added FIRST so it runs LAST, right in front of the handlers: a request
    # the origin or host checks refuse never waits at it (#2035, `WarehouseDoor`).
    app.state.door = WarehouseDoor()
    app.add_middleware(HoldAtTheDoor, door=app.state.door)
    # CORS answers any extension origin so the re-link route's reply is readable
    # by the panel that needs it; which origins may actually DO anything is
    # decided below, before a handler runs.
    app.add_middleware(
        CORSMiddleware, allow_origin_regex=_ANY_EXTENSION,
        allow_methods=["*"], allow_headers=["*"],
    )
    # Added last, so it runs first: a refused origin never reaches a handler.
    app.add_middleware(RefuseForeignOrigins, pattern=origin_pattern)
    # And the Host header, against DNS rebinding — Starlette's own, not a
    # hand-rolled check (X8: the dependency already ships one).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOOPBACK_HOSTS)

    if databases is not None:
        app.include_router(create_database_router(lambda: app.state.databases))
        app.include_router(create_domain_health_router(lambda: app.state.databases))

    # UNCONDITIONAL, unlike the two above. Update is the one surface that has to
    # answer when everything else is broken: a database this build cannot open is
    # a reason to want a newer engine, not a reason to hide the way to get one.
    # It touches no database at all -- see scrapex/webui/update_api.py.
    app.include_router(create_update_router())

    # A database can become unusable while the engine is running: a drive is
    # unplugged, a file is replaced, a schema stops being the one this build
    # reads. Every page then opened a connection and threw, so the owner met a
    # stack trace instead of the status — the exact opposite of a notification.
    # Serving the status is not "hiding an error": nothing is written and no
    # request succeeds; the page just says which database, what state, what to do.
    def _database_unavailable(request: Request, exc: Exception):
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"ok": False, "error": "database_unavailable", "detail": str(exc)},
                status_code=503,
            )
        return TEMPLATES.TemplateResponse(
            request=request, name="database_unavailable.html",
            context={"tab": None, "source_key": None, "detail": str(exc)},
            status_code=503,
        )

    for failure in (DatabaseUnavailableError, DatabaseMigrationError, DatabaseKindError):
        app.add_exception_handler(failure, _database_unavailable)

    # CONTENTION IS NOT A FAULT, and it was reaching him as one. `DbLockedError`
    # says another app holds the single write permission; the thing to do is wait
    # and press again, which is a 409. Eighteen of the twenty-one `write_lock`
    # sites in this file had no catch of their own — `restore` and `start-fresh`
    # among them — so pressing one during a crawl answered with an unhandled
    # failure about a database that was working perfectly.
    #
    # REGISTERED, NOT REPEATED: a per-route catch is a nineteenth chance to
    # forget one. The three that remain (`_write`, `_general_write`, `/api/capture`)
    # keep their own sentences, and `_general_write`'s names a DIFFERENT database.
    #
    # NO PAGE BRANCH, unlike the handler above: every `write_lock` site in this
    # file is reached through an `/api/` route — measured, 21 of 21 — so an HTML
    # branch here would be a screen nothing can open.
    def _database_busy(request: Request, exc: Exception):
        return JSONResponse(
            {"ok": False, "error": "database_busy", "detail": str(exc)},
            status_code=409,
        )

    app.add_exception_handler(dbmod.DbLockedError, _database_busy)

    def read_conn():
        if app.state.databases is not None:
            return app.state.databases.engine.connect()
        return dbmod.connect(app.state.db_path)

    # AT STARTUP, and here rather than beside the manifest load thirty lines
    # above: `_follow_the_manifest` closes over `read_conn`, which is defined on
    # the line above this one. Calling it earlier raised
    # "cannot access free variable 'read_conn'" — a closure reads its enclosing
    # scope when it RUNS, and at that point the name was still unbound.
    #
    # This is the only path that notices a manifest changed outside the panel:
    # an edit by hand, a restore, or a `git checkout` that reverts one.
    _follow_the_manifest()

    def ensure_schema(conn) -> None:
        """Migrate ONLY a legacy single-file warehouse.

        A registry database has its own numbered migration stream and was
        already migrated when it was created. Running the unified stream over it
        re-applies migration 1 and dies on "table offer_state already exists" —
        which is what happened the moment the owner pressed Run, because two
        request paths called dbmod.migrate() unconditionally.

        One helper rather than a check at each call site: the next route that
        needs a writable connection should not have to remember this.
        """
        if app.state.databases is None:
            dbmod.migrate(conn)

    def general_read_conn():
        if app.state.general_database is None:
            return read_conn()
        return app.state.general_database.connect()

    # ---- HTML browse UI ----------------------------------------------------

    def _display_sources(conn):
        """Warehouse counts with the manifest's current display identity."""
        sources = list_sources(conn)
        entries = {entry.source_key: entry for entry in app.state.manifest.sources}
        for source in sources:
            entry = entries.get(source.source_key)
            if entry is None:
                continue
            source.source_name = entry.source_name or source.source_name
            source.source_name_ar = entry.source_name_ar or source.source_name_ar
            source.base_url = entry.base_url or source.base_url
        return sources

    def _work_waiting(general, site_key: str, dataset_key: str, *,
                      defined: bool = True, stopped_by_site: dict | None = None) -> dict:
        """What this directory has on disk that needs a press, and nothing else.

        HIS REQUIREMENT, in his words: *«اريد الظهور على الكارت انه يحتاج لعمل interpret
        store pages عند الحاجة لذلك حتى لا انتظر شى يحتاج اكشن منى»* -- show it on the
        card, so he is not waiting for something that is waiting for him. Measured on his
        warehouse the day the interpret door shipped: a listing crawl had finished with
        6,713 stored pages and the card went on showing the 17,304 rows it showed before
        the crawl started, with nothing anywhere saying a press was owed.

        TWO STATES, AND EACH IS THE THING ITS OWN BUTTON ACTS ON. `interpret` is due when
        a listing crawl has finished MORE RECENTLY than the last interpretation of this
        source; `profiles` is due when contractors are sighted with no profile page.

        `defined` IS FALSE FOR A REGISTERED DIRECTORY WITH NO `dataset_definition` YET
        (`_registered_directories`). Its row stands for the dataset its first
        interpretation will create, so it is asked about `interpret` and not `profiles`.

        A COMPARISON OF FINISH TIMES, NOT A COUNT OF UNINTERPRETED PAGES, and that is a
        deliberate limit rather than a shortcut. Counting what an interpretation would
        act on means running its frontier, which decodes and parses every stored page --
        measured at over two minutes for the listing frontier and killed before it
        finished. So this answers "a crawl has completed since the last interpretation",
        which is exactly the state that needs a press, and it does not claim a number.
        #684 is why a number would be worse than none here: two counts of one run shared
        a word and read as 5,804 lost pages.

        MEASURED COST: `/api/sources` answered in 0.35 s before this and the three
        queries here add about 0.09 s of it on a 2.08 GB warehouse -- against the
        5,000 ms `STARTUP_DEADLINES.destinationData` gives this path. `/api/storage` is
        the cautionary tale one file over: it ran a full-file integrity scan on every
        page open and failed the deadline every time.
        """
        waiting: dict = {"interpret": None, "interpretation_live": False,
                         "profiles": None, "resumable": None}
        if site_key not in directories.BUILDERS:
            return waiting
        directory = directories.get(site_key)
        # A STOPPED RUN IS A PROPERTY OF THE SITE, NOT OF A DATASET, so it is answered
        # BEFORE the dataset guard below. It is the one of the three that every row of
        # the site carries -- and a `kind: "directory"` card is where the pages are most
        # at risk: no dataset exists, so no crawl of this source was ever interpreted,
        # and a run cancelled before that is the one nothing else on the screen mentions.
        # A test caught the omission by failing on the row that branch builds.
        #
        # PAGES A STOPPED CRAWL ALREADY BOUGHT. Measured twice in three days: a cancelled
        # run held 3,138 stored readings over 802 distinct page URLs, and the next crawl
        # re-fetched 3,429 of the same readings over about four hours. The newest run is
        # offered because its frontier is closest to now; the others stay reachable
        # through the route.
        #
        # ASKED ONCE PER SITE, NOT ONCE PER CARD (#1769). The answer is the site's, and
        # muqawil's three datasets asked for it three times in one listing: 159 ms each
        # on his warehouse, in a route the panel gives 5,000 ms. `stopped_by_site` holds
        # the answers the caller's listing has already been given.
        if stopped_by_site is None:
            stopped_by_site = {}
        if site_key not in stopped_by_site:
            stopped_by_site[site_key] = directoryjob.resumable_runs(
                general, site_key, limit=1)
        stopped = stopped_by_site[site_key]
        if stopped:
            waiting["resumable"] = stopped[0]
        if directory.dataset_key != dataset_key:
            # NOT THE PRIMARY DATASET OF THIS SITE. The panel folds a site's tables into
            # one card, and putting the same badge on the folded rows would say a press
            # is owed three times for one press.
            return waiting
        like = f'%"{site_key}"%'
        # NO PRESS IS OWED WHILE AN INTERPRETATION OF THIS SOURCE IS LIVE, so the badge
        # below is withheld for as long as one is. This is the badge's own question --
        # "should I offer a press?" -- and it is not the chain's: a RUNNING one withholds
        # the badge here but does not stop a crawl queueing another, because it planned
        # its reading before those pages existed (`datasetjob.waiting_interpretation`).
        #
        # WITHHELD, NOT EXPLAINED. What is running is said where running jobs are
        # already described correctly: the mini-player, on every tab, and the Jobs page.
        # An earlier version sent this job's status to the card and had the card narrate
        # it, and every sentence it wrote claimed a state the code was not in. And a
        # press cannot now make a duplicate anyway: `POST /api/jobs` refuses one while an
        # interpretation of the source is waiting (issue 779).
        marks_j = ",".join("?" for _ in TERMINAL_JOB_STATUSES)
        on_its_way = general.execute(
            "SELECT 1 FROM crawl_job "
            f" WHERE job_kind = ? AND source_keys LIKE ? "
            f"   AND status NOT IN ({marks_j}) LIMIT 1",
            (datasetjob.JOB_KIND, like,
             *(one.value for one in TERMINAL_JOB_STATUSES))).fetchone()
        # A YES/NO, AND ONLY THAT. The panel withholds BOTH producers of the
        # "Interpret stored pages" badge on it; this function withholds only
        # `interpret`, and `profiles.rowless` below would otherwise go on offering
        # the press. It carries no status and no ref, so the card has nothing to
        # narrate and no sentence to get wrong.
        waiting["interpretation_live"] = on_its_way is not None
        # ANY KIND THAT COLLECTS PAGES, NOT THE LISTING CRAWL ALONE -- issue 792, which
        # is issue 782's filter in the other place. This check asked "has a LISTING crawl
        # finished since the last interpretation?", so a profile sweep finishing with 938
        # uninterpreted pages set nothing: the button worked and the card stayed silent.
        # Measured on his warehouse the day it happened -- newest listing crawl
        # 2026-09-06T05:01:44Z, newest interpretation 2026-09-06T14:07:16Z, newest profile
        # sweep 2026-09-07T14:23:50Z -- and `"interpret": null`.
        #
        # `datasetjob.COLLECTING_KINDS` IS THE ONE PLACE THE NAMES LIVE, because this is
        # the second reader of the same fact and the first one having been widened alone
        # is precisely the defect.
        # NO STATUS FILTER HERE, AND THE READING HALF BELOW HAS ONE. The asymmetry is
        # the point: a crawl that was CANCELLED still bought pages -- 3,138 stored
        # readings over 802 URLs, measured on one -- so they are on disk and unread, and
        # this badge is the only thing that says so. An interpretation that was cancelled
        # may have stopped part-way, with runs it planned still unread, so it may not
        # count as a reading. Same column, opposite answers, because "did it leave pages
        # behind" and "did it read them all" are not one fact.
        #
        # EXCEPT A SKIP (#1596): a scheduled firing that did not run bought no pages,
        # though `jobs._finish` stamps its finish time like any other.
        marks = ",".join("?" for _ in datasetjob.COLLECTING_KINDS)
        crawled = general.execute(
            "SELECT finished_at FROM crawl_job "
            f" WHERE job_kind IN ({marks}) AND source_keys LIKE ? "
            "   AND finished_at IS NOT NULL AND status != ? "
            " ORDER BY finished_at DESC LIMIT 1",
            (*datasetjob.COLLECTING_KINDS, like, JobStatus.SKIPPED.value)).fetchone()
        if crawled:
            # `completed`, NOT "it has a finish time" -- and the difference is a silent
            # one. `jobs._finish` stamps `finished_at` for EVERY terminal status, so a
            # CANCELLED or FAILED interpretation used to count here as a reading that
            # happened: he cancels one, its finish time lands AFTER the crawl's, and
            # this comparison concludes the pages have been read. The badge goes out
            # and stays out until the next crawl of that source.
            #
            # THE CHAIN ABOVE IS WHY THIS STOPPED BEING RARE. An interpretation now
            # exists after every crawl without him asking, so cancelling one is an
            # ordinary thing to do -- and it was the one action that put the badge out
            # for good. Before the chain he had to have started one by hand first.
            #
            # An interpretation ends as one of four: COMPLETED, COMPLETED_WITH_ERRORS,
            # CANCELLED or FAILED, written by its runner, by a Cancel (`jobs.set_control`)
            # or by the worker (`JobRunner._fail_orphan`). The first two read every run
            # they planned to the end, so either answers this question -- a cancel lands
            # between page pairs, after some runs are already read, and a failure either
            # stopped part-way or stored nothing (#1738).
            #
            # COMPLETED WITH ERRORS ANSWERS IT TOO, because the badge's words name the
            # newest crawl: "a crawl finished <then> and its pages are not rows yet". A
            # walk that read it to the end and refused page pairs on the way made those
            # pages rows; counted as no reading, the card said otherwise beside them (the
            # merge gate of #1999 measured 20 rows under that sentence). The refused pairs
            # are said where they belong: in the job's summary on Jobs, and in the ledger,
            # which leaves their runs unread for the next interpretation (his ruling).
            read = general.execute(
                "SELECT finished_at FROM crawl_job "
                " WHERE job_kind = ? AND source_keys LIKE ? AND status IN (?, ?) "
                "   AND finished_at IS NOT NULL "
                " ORDER BY finished_at DESC LIMIT 1",
                (datasetjob.JOB_KIND, like, JobStatus.COMPLETED.value,
                 JobStatus.COMPLETED_WITH_ERRORS.value)).fetchone()
            # A JOB ALREADY ON ITS WAY IS AN ANSWER. Both queries here require
            # `finished_at IS NOT NULL`, so a QUEUED or RUNNING interpretation counted as
            # none at all and the badge offered a press that one was already doing.
            if on_its_way is None and (
                    read is None or str(crawled[0]) > str(read[0])):
                waiting["interpret"] = {"crawl_finished_at": crawled[0],
                                        "interpreted_at": read[0] if read else None}
        if not defined and waiting["interpret"] is not None:
            # A SITE WITH NO DATASET YET MAY HAVE STORED NOTHING, and then this badge
            # would offer a press that can only fail: the runner refuses a source no
            # crawl stored a page for (`datasetjob.runs_to_interpret`), the trap issue
            # 1196 records. A dataset row cannot be in that state -- its rows came from
            # stored pages -- but a directory whose one crawl failed before its first
            # page can. So the runner's own question is asked, and only once the finish
            # times above already say a press is owed: its join scans the snapshot index
            # once per collecting job of the source, measured at about 18 ms a job on a
            # synthetic warehouse of 112,000 snapshots and 190 jobs.
            try:
                unread = datasetjob.runs_to_interpret(general, site_key)
            except datasetjob.NothingToInterpret:
                unread = []
            if not unread:
                waiting["interpret"] = None
        # NOT FOR A SITE WITH NO DATASET YET. Every contractor it sighted is rowless
        # there, so `fetch` would be the whole frontier -- the ~87-hour press his ruling
        # keeps off the button -- and its card offers no profiles control to press.
        if defined and directory.profiles is not None:
            # TWO NUMBERS, BECAUSE THEY ARE TWO QUESTIONS AND THE CARD OFFERS TWO
            # BUTTONS. `rowless` is who has no profile ROW -- the coverage figure, and
            # what an INTERPRETATION would close. `fetch` is who still needs a REQUEST,
            # which is the subset whose pages are not on disk.
            #
            # THEY DIVERGED THE MOMENT HE PRESSED FETCH. 469 rowless, 938 pages fetched,
            # and `rowless` did not move -- storing a page writes no row. The card went
            # on saying "469 contractors have no profile page stored", which had become
            # false: they had pages. Saying it in ROWS is the honest version, and
            # carrying `fetch` separately is what stops the button offering a request
            # that would buy the same pages again.
            rowless = profilejob.missing_profile_ids(general, directory)
            waiting["profiles"] = {
                "rowless": len(rowless),
                "fetch": len(profilejob.still_to_fetch(general, directory, rowless)),
            }
        return waiting

    def _dataset_rows():
        """Every listed dataset, in the shape a source listing already speaks.

        WHICH DATASETS, AND THE FLAG THAT GATES THEM, are
        `extract_service.listed_datasets`'s: one list for this listing, the engine's
        own `/source/{key}` page and the light file (#1199). This adds what only a
        listing needs: the freshness and the work waiting.

        `kind` MARKS THEM, and the panel needs it: the row menu offers Update,
        Wipe and Rename, and every one of those is a price-path action that would
        answer 400 or worse for a dataset. A button that cannot work is worse
        than no button, so the panel hides them on this marker.
        """
        general = general_read_conn()
        try:
            catalogue = extract_service.listed_datasets(general)
            stopped_by_site: dict = {}
            return [{
                "kind": "dataset",
                "site_key": row["site_key"],
                "source_key": row["dataset_key"],
                "source_name": row["display_name"] or row["original_name"],
                "source_name_ar": "", "base_url": row["base_url"],
                # NO `active`: no schedule fires a dataset's site yet, and his ruling
                # (2026-10-09) is that the panel draws no automation switch for it until
                # directory scheduling is built. `True` here was drawn as "Automation on".
                "family": "generic", "implemented": True,
                "supports_history": False,
                # `observations` is what the Data screen filters on, and for a
                # directory the honest number is its rows. `products` has no
                # meaning for a company, so it carries the same count rather
                # than a zero that would read as an empty dataset.
                #
                # THE PANEL NO LONGER READS THIS KEY FOR A DATASET, and the note
                # above now describes exactly one surviving reader: the engine's
                # own `/source/{key}` page, which fills `SourceSummary.products`
                # from it in its handler, `source`, and prints it as a "Products" tile
                # (`templates/_source_overview.html`). So a contractor directory
                # still reads "Products 17,304" THERE — the same defect this
                # branch fixed on the panel, on the surface this branch did not
                # touch. Recorded as `OP-63` rather than fixed here, because
                # that page shows four tiles and two of them are meaningless for
                # a directory, which is a design question and not a noun.
                "observations": row["rows"], "products": row["rows"],
                # WHEN THE DATA ON SCREEN WAS GATHERED, and it is DERIVED rather
                # than recorded. The card printed "no successful crawl yet"
                # under 17,304 rows, because this key was the literal `None` and
                # `freshnessLine` says so in words when it is. A price source
                # gets it from `crawl_run`; a dataset can have no row there at
                # all — `crawl_run.source_id` is NOT NULL into `source_site` and
                # muqawil is in `source_site`, which is the split `REQ-25`
                # holds — so this reads the evidence the crawl already stored.
                # Same SHAPE as `ingest.last_successful_run`, deliberately: the
                # panel and `_source_list.html` both draw `last_success`, and a
                # second shape would be a second code path in each of them.
                "last_success": _dataset_freshness(
                    general, int(row["dataset_definition_id"])),
                # WHAT IS WAITING FOR A PRESS, so the card can say so instead of leaving
                # him to wait for something that is waiting for him.
                "work_waiting": _work_waiting(general, row["site_key"],
                                              row["dataset_key"],
                                              stopped_by_site=stopped_by_site),
                "kept_pages": 0, "kept_at": None,
            } for row in catalogue]
        finally:
            general.close()

    def _registered_directories(shown: list[dict]) -> list[dict]:
        """Directories this BUILD can crawl, listed before they hold a single row.

        HIS REQUIREMENT, in his words, after muqawil was missing from `Choose sites`
        on a warehouse created an hour earlier: *«المفروض المصادر تظهر بدون بيانات فهى
        مسجلة ومحفوظة فى الكود»* — a source registered in the code should appear
        without data. It is the state `sourceboard` already names, from his own
        earlier sentence: `registered`, *"on the list and waiting its turn"*.

        WHY IT WAS MISSING, measured. `/api/sources` was the manifest plus
        `_dataset_listing()`, and `_dataset_listing` groups `dataset_definition` rows —
        so a directory appeared only AFTER its first crawl had stored something. On a
        fresh warehouse (`dataset_definition` 0, `generic_record` 0) muqawil was in no
        list at all, on either screen, while `directories.BUILDERS` had known how to
        crawl it the whole time.

        AND THE ENGINE WAS ALREADY READY FOR IT, which is what makes this a listing
        gap and not a feature: `POST /api/jobs` resolves keys through
        `SourceResolver` — *"asked of the registry, not the file"*, `R-78` — so
        `muqawil_org` is accepted there today, and `directory_keys` already routes it
        to the directory collector rather than the price one. The button had a target
        and the panel drew no row for it.

        `source_key` IS THE SITE KEY, deliberately, and this is the half that makes
        the row pressable. A dataset card carries `dataset_key` (`contractors`), which
        `POST /api/jobs` refuses; `BUILDERS` is keyed by `site_key`, which it accepts.
        So a registered row names the thing that can actually be run.

        IT IS SUPPRESSED ONCE THE SITE HAS A CARD. `REQ-37` and `R-47` are about
        muqawil being drawn TWICE on one screen; a registered row beside its own
        dataset card would be that defect again, so anything already listed — by
        `source_key` or by `site_key` — wins.
        """
        listed = {row.get("source_key") for row in shown}
        listed |= {row.get("site_key") for row in shown if row.get("site_key")}
        rows = []
        # ASKED OF `sourceboard`, NOT OF `directories` DIRECTLY (`ENGINEERING` P1/Q1).
        # This function knew `BUILDERS` for a few hours and the cost was immediate: the
        # panel listed muqawil and `scrapex sources` did not, so the product had two
        # answers to "which sources exist". `sourceboard.from_code()` is the one answer;
        # this route decorates it with the per-row facts the cards draw.
        for source in sourceboard.from_code():
            key = source.key
            # A TENDER SOURCE IS DRAWN AS ITS OWN KIND, by `_registered_tenders`: the
            # decoration below asks `directories` for a dataset it does not have.
            if key in listed or key not in directories.BUILDERS:
                continue
            rows.append({
                # `directory`, NOT `dataset`, and the difference is a dead button.
                # The panel gates "Open the data table" on `kind == "dataset"`
                # (`app.js` `sourceActions`), and that action reaches
                # `/api/table/{key}` -- which 404s for a site holding no dataset yet.
                # Borrowing the dataset marker to get the crawl control would have
                # brought a dead one with it, which is the rule this codebase states
                # as "a button that cannot work is worse than no button". The panel
                # admits this kind only to what needs no dataset: the crawl, continuing
                # a stopped one, and interpreting the pages one stored.
                "kind": "directory",
                "site_key": key,
                "source_key": key,
                "source_name": source.name,
                "source_name_ar": "",
                "base_url": source.base_url,
                # `generic` is the marker the panel reads to hide the price-path row
                # actions (Update, Wipe, Rename) that answer 400 for anything but a
                # price source. Same value a dataset card carries, for the same
                # reason, rather than a second word meaning the same thing.
                "family": "generic",
                # NO `active`: nothing schedules a directory yet, and his ruling
                # (2026-10-09) is that the panel draws no automation switch for it until
                # that is built. `implemented` is True and that is the point of the row
                # — a collector exists in this build, so it is runnable by hand today.
                "implemented": True,
                "supports_history": False,
                # Zero, and zero is the honest number. `_dataset_rows` carries the row
                # count into both of these; there are no rows yet.
                "observations": 0,
                "products": 0,
                # None, because there are no rows to date, whether or not a crawl has
                # run. A card whose pages are not rows yet is dated from
                # `work_waiting.interpret` instead (`app.js` `loadDatasets`).
                "last_success": None,
                # A DIRECTORY CARD CAN HOLD A STOPPED RUN TOO, and this is the case where
                # the pages are MOST at risk. `kind: "directory"` means no dataset exists
                # -- so no crawl of this source has ever been interpreted into rows -- and
                # a run cancelled before that happened is exactly the run whose evidence
                # nothing else on this screen mentions. A test caught the omission by
                # failing on the row this branch builds.
                #
                "kept_pages": 0,
                "kept_at": None,
            })
        # WHAT IS WAITING, DECORATED AFTER THE ROWS RATHER THAN INSIDE THE LOOP, so the
        # handle is opened once and closed on every path including a raise. A leaked
        # handle on this file is what blocks a restore from renaming it.
        #
        # `interpret` IS THE ONE PRESS THAT TURNS THIS ROW INTO A DATASET CARD, so it is
        # asked here as it is for the dataset it will become. It used to come back `None`
        # on the reasoning that no dataset exists -- backwards, because no dataset exists
        # BECAUSE nothing has interpreted the pages. Measured on his office machine: the
        # Oman register's crawl completed with 2,838 stored pages, no `dataset_definition`
        # was ever born, and nothing on any screen could start the interpretation.
        # `profiles` stays `None` (see `_work_waiting`), and `resumable` is a property of
        # the SITE -- this is the card where a stopped run's pages are most at risk.
        if rows:
            with closing(general_read_conn()) as general:
                for row in rows:
                    row["work_waiting"] = _work_waiting(
                        general, row["site_key"],
                        directories.get(row["site_key"]).dataset_key, defined=False)
        return rows

    def _registered_tenders(shown: list[dict]) -> list[dict]:
        """Tender sources this build can collect, each drawn as its own kind (#1701).

        `kind: "tender"` IS WHAT THE CONFIRMED CONTROL READS. A tender source has no
        dataset, so it is not a dataset card; and it is not a directory, so the
        directory's controls (continue a stopped run, interpret its pages) do not apply.
        It carries what the control draws from: the modes it does not run, with the
        sentence (`runs_blocked`); the tenders compiled from its notices
        (`observations`); and a first crawl that ended partway (`first_crawl`), sent
        only when one did and no crawl of it is unsettled. No `active`: no Auto switch
        is drawn for a tender row, so nothing unattended meets the cost question.
        Nothing here reaches the Bank.
        """
        listed = {row.get("source_key") for row in shown}
        keys = [key for key in sorted(tenders.BUILDERS) if key not in listed]
        if not keys:
            return []
        rows = []
        with closing(read_conn()) as conn:
            for key in keys:
                source = tenders.get(key)
                held = tenderjob.compiled(conn, key)
                row = {"kind": "tender", "site_key": key, "source_key": key,
                       "source_name": source.display_name, "source_name_ar": "",
                       "base_url": source.base_url, "family": "generic",
                       "implemented": True, "supports_history": False,
                       "runs_blocked": source.runs_blocked,
                       "observations": held, "products": held, "last_success": None,
                       "kept_pages": 0, "kept_at": None}
                partial = tenderjob.first_crawl(tenderjob.source_state(conn, key))
                if partial is not None:
                    row["first_crawl"] = partial
                rows.append(row)
        return rows

    def _dataset_listing():
        """The same datasets, as ONE CARD PER SITE. `R-47`, and `REQ-37` before it.

        HIS COMPLAINT, twice, with a screenshot each time: «المفروض مصدر مقاول يظهر
        مرة واحدة فقط واختيارات الزحف الخاصة به تكون متعغددة». The Data screen drew
        `muqawil.org` twice, once per `dataset_definition` row, and neither card knew
        the other existed.

        **ONLY THE PRESENTATION COLLAPSES, and that is the whole of `R-47`.** The two
        `dataset_definition` rows stay two — `contractors._approval` refuses to put a
        27-field profile and a 28-field listing under one approved schema, because a
        subset is what a broken parser looks like (`R-31`). So this folds the LISTING
        and `_dataset_rows` is left alone, which is not a stylistic split: it has a
        second caller. `/source/{key}` resolves ONE dataset out of it by key, so
        folding in place would have made `/source/contractor_profiles` answer 404
        again — the exact regression #212 was built to close.

        THE GROUPING KEY IS NOT THE SITE ALONE, and measuring it is what settled
        that. `REQ-37` names `source_id`, and both muqawil datasets do share
        one (id 2, `muqawil_org`) — but `R-47`'s own justification is narrower than
        the site: *"the join is the thing that makes the single card honest rather
        than a label over two unrelated tables."* Two datasets that happen to sit on
        one site and are NOT related are two populations, and one card over them
        would state a number nobody could act on. So the key is the site **plus a
        confirmed one-to-one relationship**, which is the thing he had already asked
        for by name — «اربطهم فى dataset_relationship» — and which is `confirmed` in
        his warehouse today.

        MEASURED READ-ONLY ON HIS WAREHOUSE, 2026-08-23:

            dataset_definition   1 contractors         source_id 2
                                 2 contractor_profiles source_id 2
            dataset_relationship parent 1, child 2, one_to_one, confirmed
            active rows          17,304 and 704

        AND `base_url` WOULD HAVE BEEN THE WRONG KEY, which only the measurement
        shows: `source_site` holds TWO muqawil rows — id 1 `https://muqawil.org/ar/
        contractors` and id 2 `https://muqawil.org/` — so the host is shared and the
        base URL is not. Grouping on the URL works today only because id 1 carries no
        datasets.

        WHAT IS NOT BUILT HERE, deliberately: the two crawl OPTIONS on the card,
        which is `R-47`'s third point. `POST /api/jobs` answers 404
        `unknown source_key 'contractors'` — measured, `OP-52` — so there is no panel
        path to a dataset crawl, and offering two menu entries that cannot run is the
        "button that cannot work is worse than no button" rule #258 built a guard
        for. The profile crawl reaches the card as COVERAGE instead, which is
        `R-47`'s second point and the number he actually wants.
        """
        rows = _dataset_rows()
        if len(rows) < 2:
            return rows
        entries = {row["source_key"]: row for row in rows}
        # WHICH CARD FOLDS INTO WHICH is `extract_service.dataset_folds`'s rule, so
        # the light file's `folded_into` names the same ones.
        general = general_read_conn()
        try:
            folded_into = extract_service.dataset_folds(general, entries)
        finally:
            general.close()
        listing = []
        for row in rows:
            key = row["source_key"]
            if key in folded_into:
                continue
            children = [entries[child] for child, parent in folded_into.items()
                        if parent == key]
            if not children:
                listing.append(row)
                continue
            # THE SECOND NUMBER STOPS BEING A POPULATION. Today the cards read
            # 17,304 and 704 as if they were two populations; they are one —
            # 17,304 contractors, of whom 704 have an approved profile. A LIST
            # because a site may grow a second detail crawl, and one line each is
            # the shape that does not have to be rewritten when it does.
            listing.append(dict(row, coverage=[{
                "dataset_key": child["source_key"],
                # The child's own stored `display_name`, never a word of ours:
                # `R-45` — «ما يقوله الموقع هو مصدر الحقيقة الوحيد» — and this is
                # the label the approval recorded from the site.
                "label": child["source_name"],
                "stored": child["observations"],
                "population": row["observations"],
            } for child in children]))
        return listing

    def _active_by_source(conn) -> dict[str, bool]:
        """Every manifest source's EFFECTIVE `active` (#1584): his choice, else what it
        ships with -- the answer `scheduler.fire_due` acts on, so every page that says
        "on" or "off" says what the schedule will do."""
        return {entry.source_key: source_settings.effective(
                    conn, entry.source_key, entry).active
                for entry in app.state.manifest.sources}

    def _source_catalog(conn):
        """Every configured source, split by whether it has warehouse data."""
        sources = _display_sources(conn)
        # `active` is the effective one (#1584): his choice, else what it ships with.
        active = _active_by_source(conn)
        source_sites = {entry.source_key: entry.base_url
                        for entry in app.state.manifest.sources}
        known = {source.source_key for source in sources}
        pending = [
            # A source with no warehouse row yet has only the manifest to be
            # named from, so its English name comes from there too — otherwise
            # the "never run" half of the list would read Arabic-only while the
            # half above it reads both.
            {"source_key": key, "source_name": entry.source_name,
             "source_name_ar": entry.source_name_ar,
             "base_url": entry.base_url,
             "family": entry.family.value, "active": active[key]}
            for entry in sorted(app.state.manifest.sources, key=lambda item: item.source_key)
            for key in [entry.source_key]
            if key not in known
        ]
        return sources, pending, source_sites

    @app.get("/", response_class=HTMLResponse)
    def overview(request: Request):
        conn = read_conn()
        try:
            sources, pending, _ = _source_catalog(conn)
            review_items = pending_reviews(conn, None, limit=200)
            schedules = list_schedules(conn)
            recent_jobs = [_job_view(job) for job in list_jobs(conn, limit=6)]
            active_jobs = [_job_view(job) for job in list_jobs(
                conn, limit=20, active_only=True)]
            changes = recent_changes(conn, None, limit=6)
        finally:
            conn.close()
        scheduled = [
            item for item in schedules
            if item.get("enabled")
            and (item.get("frequency") or "manual") != "manual"
        ]
        attention_sources = [
            source for source in sources
            if not source.last_run or source.last_status != "success"
        ]
        totals = {
            "configured": len(sources) + len(pending),
            "ready": len(sources),
            "products": sum(source.products for source in sources),
            "variants": sum(source.variants for source in sources),
            "observations": sum(source.observations for source in sources),
            "matched": sum(source.matched_variants for source in sources),
            "reviews": len(review_items),
            "reviews_capped": len(review_items) == 200,
            "scheduled": len(scheduled),
            "active_jobs": len(active_jobs),
            "attention": len(attention_sources) + len(pending),
        }
        shown_sources = sources[:6]
        shown_pending = pending[:max(0, 6 - len(shown_sources))]
        return TEMPLATES.TemplateResponse(request=request, name="overview.html",
                                          context={"sources": sources, "pending": pending,
                                                   "totals": totals,
                                                   "shown_sources": shown_sources,
                                                   "shown_pending": shown_pending,
                                                   "remaining_datasets": (
                                                       totals["configured"]
                                                       - len(shown_sources)
                                                       - len(shown_pending)),
                                                   "recent_changes": changes,
                                                   "recent_jobs": recent_jobs,
                                                   "tab": "overview",
                                                   "source_key": None})

    @app.get("/data", response_class=HTMLResponse)
    def data_landing(request: Request):
        """Dataset selection remains a first-class workspace below Overview."""
        conn = read_conn()
        try:
            sources, pending, _ = _source_catalog(conn)
            rate_dataset = google_finance_status(conn)
        finally:
            conn.close()
        return TEMPLATES.TemplateResponse(request=request, name="data.html",
                                          context={"sources": sources, "pending": pending,
                                                   "rate_dataset": rate_dataset,
                                                   "tab": "data", "source_key": None,
                                                   "wide_page": True})

    @app.get("/data/google-finance", response_class=HTMLResponse)
    def google_finance_dataset(request: Request, page: int = 1, per_page: int = 50):
        """The provider's stored rate history as a first-class dataset."""
        page = max(1, page)
        per_page = per_page if per_page in {25, 50, 100, 200} else 50
        conn = read_conn()
        try:
            sources, pending, _ = _source_catalog(conn)
            rate_dataset = google_finance_status(conn)
            page_data = browse_google_finance_rates(
                conn, offset=(page - 1) * per_page, limit=per_page,
            )
        finally:
            conn.close()
        return TEMPLATES.TemplateResponse(
            request=request, name="google_finance_dataset.html",
            context={"sources": sources, "pending": pending,
                     "rate_dataset": rate_dataset, "page_data": page_data,
                     "page": page, "per_page": per_page,
                     "tab": "data", "source_key": None,
                     "rate_dataset_active": True,
                     "wide_page": True},
        )

    def _view_defaults(source_key: str, view_id: int) -> dict:
        """A saved view as query parameters. Unknown keys never reach SQL.

        A view can name a column this source no longer publishes, or a filter
        key that has since been removed. Both are dropped HERE, before anything
        is queried, and the page says which — a filter silently disappearing
        makes the answer bigger than the question with no way to tell.
        """
        conn = read_conn()
        try:
            saved = next((v for v in list_views(conn, source_key)
                          if v["saved_view_id"] == view_id), None)
        finally:
            conn.close()
        if saved is None:
            return {}
        config = saved.get("config") or {}
        out: dict = {}
        dropped: list[str] = []
        for key in ("q", "direction", "per_page"):
            if config.get(key):
                out[key] = str(config[key])
        # E3: the SORT is validated too, and its loss is announced.
        #
        # It was copied straight through while filters were checked, so a view
        # saved on a column that was later renamed or hidden silently fell back
        # to the default order. _order_by does the same fallback, so nothing
        # broke — it just answered a different question than the one the owner
        # saved, with nothing on screen to say so. The moment to fix it is now:
        # zero saved views exist, so no owner arrangement is disturbed.
        sort = str(config.get("sort") or "")
        if sort and sort in SORTABLE:
            out["sort"] = sort
        elif sort:
            dropped.append(f"sort by {sort}")
        for key, spec in (config.get("filters") or {}).items():
            if key in FILTERABLE and FILTERABLE[key][1] != "derived":
                out[f"f.{key}"] = str(spec)
            else:
                dropped.append(f"filter {key}")
        out["__dropped__"] = dropped
        return out

    def build_query(current: dict, **overrides) -> str:
        """One query-string builder for sort links, the pager, chips and Reset.

        Everything that builds a URL on the data page routes through here. The
        hand-concatenated links it replaces listed q/availability/sort/direction
        and already dropped `page` — with per-column filters added, every sort
        click would have silently discarded the filters the reader had set, and
        the page would have looked like it simply found different rows.

        A changed filter or sort always returns to page 1: staying on page 7 of
        a result set that no longer has seven pages shows an empty table and
        blames the data.
        """
        merged = dict(current)
        merged.update(overrides)
        if any(k != "page" for k in overrides):
            merged.pop("page", None)
        pairs = [(k, v) for k, v in merged.items() if v not in (None, "", [])]
        return "?" + urlencode(pairs, doseq=True) if pairs else ""

    @app.get("/source/{source_key}", response_class=HTMLResponse)
    def source(request: Request, source_key: str, q: str = "", availability: str = "",
               page: int = 1, sort: str = "", direction: str = "asc",
               per_page: int = PAGE_SIZE, edit: str = "", said: str = "",
               focus: str = "", view_id: int = 0):
        page = max(1, page)
        # Clamped against the same cap browse_observations enforces, so a
        # hand-typed ?per_page=40000 cannot ask the warehouse for everything.
        per_page = per_page if per_page in PER_PAGE_OPTIONS else PAGE_SIZE
        # f.* cannot be expressed as typed FastAPI arguments — the number of
        # filters is not known in advance — so they are read from the raw query
        # string and validated against the allow-list before anything else.
        raw = dict(request.query_params)
        # A saved view supplies DEFAULTS. Anything explicitly in the URL wins,
        # so opening a view and then changing a filter does what it looks like
        # rather than snapping back to the saved state.
        dropped_from_view: list[str] = []
        if view_id:
            with_view = _view_defaults(source_key, view_id)
            dropped_from_view = with_view.pop("__dropped__", [])
            for key, value in with_view.items():
                raw.setdefault(key, value)
            q = q or raw.get("q", "")
            sort = sort or raw.get("sort", "")
            direction = raw.get("direction", direction) if "direction" not in request.query_params else direction
        column_filters, ignored_filters = parse_filters(raw)
        # The state every URL on this page is built from.
        state = {k: v for k, v in raw.items()
                 if k.startswith("f.") and k[2:] in column_filters}
        state.update({"q": q, "availability": availability, "sort": sort,
                      "direction": direction, "per_page": per_page})
        if edit:
            state["edit"] = edit
        if view_id:
            state["view_id"] = view_id
        conn = read_conn()
        try:
            sources, pending, source_sites = _source_catalog(conn)
            rate_dataset = google_finance_status(conn)
            summary = next((source for source in sources
                            if source.source_key == source_key), None)
            # A DATASET IS NOT IN THE MANIFEST, and this page asked the manifest
            # alone: `/source/contractors` answered 404 for a table that
            # `/api/table/contractors` was already serving in full. The price
            # machinery below stays behind `is_dataset` because none of it means
            # anything for a company — there is no availability, no offer and no
            # price history to count. The GRID does not need any of it:
            # `grid.js` fetches `/api/table/{key}` itself and builds the language
            # switch from `payload.bilingual`, which is generic and not
            # product-specific.
            is_dataset = summary is None
            if is_dataset:
                dataset = next((row for row in _dataset_rows()
                                if row["source_key"] == source_key), None)
                if dataset is not None:
                    summary = SourceSummary(
                        source_key=dataset["source_key"],
                        source_name=dataset["source_name"],
                        source_name_ar=dataset["source_name_ar"],
                        base_url=dataset["base_url"],
                        products=dataset["products"],
                        observations=dataset["observations"])
            page_data, fields, views, columns = None, [], [], []
            changes_by_offer, facets, watch_counts = {}, {}, {}
            absent_columns = []
            if summary is not None and not is_dataset:
                page_data = browse_observations(
                    conn, source_key, search=q or None, availability=availability or None,
                    sort=sort or None, direction=direction,
                    column_filters=column_filters,
                    offset=(page - 1) * per_page, limit=per_page)
                # THIS SOURCE's columns — not a constant header shared by every
                # site — so "manage columns" manages what the table shows, and a
                # source with no variants is never given a Variant column.
                #
                # READ, NOT REGISTERED. This page used to `ensure_fields` and
                # commit, so opening it wrote to the warehouse without the write
                # lock (#1192). The rows are written by the writes that need them
                # — his first change, or a publish — and until then the page
                # reads them as they would be.
                present = column_presence(conn, source_key)
                seed = column_seed(present)
                fields, views = (fields_as_seeded(conn, source_key, seed),
                                 list_views(conn, source_key))
                # The owner's arrangement wins; the per-source seed fills in
                # whatever has never been registered.
                shown = visible_columns(conn, source_key, seed)
                # A column registered once and no longer published is NOT the
                # same as one the owner hid; conflating them sends them hunting
                # for a control that was never there.
                absent_columns = [f["field_key"] for f in fields
                                  if f["field_key"] not in present
                                  and f["field_key"] in dict(BROWSE_COLUMNS)]
                labels = dict(BROWSE_COLUMNS)
                renamed = {f["field_key"]: f["display_name"] for f in fields
                           if f.get("display_name")}
                columns = [{"key": key, "label": renamed.get(key) or labels.get(key, key)}
                           for key in shown if key in labels]
                # One bounded query for the whole page, never one per row.
                changes_by_offer = history_counts(
                    conn, [r["offer_id"] for r in page_data.rows if r.get("offer_id")])
                # A <select> only where the schema bounds the domain. Free-text
                # columns get a text box, because listing every distinct product
                # name is the unbounded read A8 forbids.
                watch_counts = watch(conn, source_key)
                facets = {key: facet_options(conn, source_key, key)
                          for key in shown
                          if FILTERABLE.get(key, ("", ""))[1] == "exact"}
        finally:
            conn.close()
        return TEMPLATES.TemplateResponse(
            request=request, name="source.html",
            context={"summary": summary, "page_data": page_data, "source_key": source_key,
                     "sources": sources, "pending": pending,
                     "rate_dataset": rate_dataset,
                     "source_sites": source_sites,
                     "source_site": source_sites.get(source_key, ""),
                     "wide_page": True,
                     "q": q, "availability": availability, "page": page, "tab": "data",
                     "sort": sort or "name", "direction": direction,
                     "sortable": list(SORTABLE), "fields": fields, "views": views,
                     "columns": columns, "changes_by_offer": changes_by_offer,
                     # When the Unit column is hidden the unit rides on the price
                     # instead: a price may lose its column, never its unit.
                     "shows_unit": any(c["key"] == "unit" for c in columns),
                     "availability_options": AVAILABILITY_OPTIONS,
                     "per_page_options": PER_PAGE_OPTIONS,
                     "watch": watch_counts, "edit": bool(edit), "view_id": view_id,
                     "dropped_from_view": dropped_from_view,
                     "said": said, "focus": focus, "absent_columns": absent_columns,
                     "filters": column_filters, "ignored_filters": ignored_filters,
                     "facets": facets, "filter_kinds": {k: v[1] for k, v in FILTERABLE.items()},
                     "query": lambda **kw: build_query(state, **kw)},
            status_code=200 if summary is not None else 404)

    @app.get("/api/table/{source_key}")
    def api_table(
        source_key: str,
        fold: bool | None = None,
        site_key: str | None = None,
        nodes: str = "",
        nodes_mode: str = "any",
    ):
        """The whole table for one source, for a grid that filters it in place.

        Bounded at reports.TABLE_ROW_CAP — a large number, but a number. A source
        past it reports truncated=true, because a prefix presented as the whole
        is exactly the failure the bound exists to prevent.
        """
        # Whether this source's same-priced variations fold into one row has a
        # per-source DEFAULT in the manifest and a live switch above the table.
        # `fold` absent means "whatever this source is set to"; ?fold=1 or 0 is
        # the reader saying otherwise for this view, which is why it wins.
        if fold is None:
            try:
                fold = bool(app.state.manifest.get(source_key).fold_variants)
            except KeyError:
                fold = False

        # A GENERIC DATASET IS A TABLE LIKE ANY OTHER TABLE. The key is looked
        # up in the catalogue FIRST, and the price path answers everything the
        # catalogue does not know — so a contractor directory renders on the
        # page the owner already has, with its filters, its column menus, its
        # export and its AR|EN toggle, and `grid.js` never learns it exists.
        #
        # The catalogue goes first rather than second because a dataset key is
        # lower-case with underscores and a source key is upper-case
        # (`^[A-Z][A-Z0-9_]{2,63}$`), so the two sets cannot collide — and
        # asking the cheaper, smaller table first costs nothing when it misses.
        general = general_read_conn()
        try:
            dataset = extract_service.dataset_table_payload(
                general, source_key, site_key=site_key,
                # A COMMA LIST BECAUSE IT ARRIVES IN A URL, and unreadable ids are
                # DROPPED rather than 400: the selection is a view, and a stale
                # bookmark carrying one deleted node must still draw the table.
                nodes=[int(one) for one in str(nodes).split(",") if one.strip().isdigit()],
                nodes_mode=nodes_mode,
            )
        finally:
            general.close()
        if dataset is not None:
            return dataset

        conn = read_conn()
        try:
            return table_payload(conn, source_key, fold_variants=fold)
        finally:
            conn.close()

    @app.get("/data-model", response_class=HTMLResponse)
    def data_model_page(request: Request):
        """Every live relational model, drawn from its own SQLite schema.

        ONE FILE IS REPORTED ONCE, and until 2026-08-30 it was reported twice.
        `create_app` sets `general_database = databases.engine` whenever a
        registry is present, so both handles opened the SAME database — and
        `data_model_report` selects every non-`sqlite_` table from
        `sqlite_master` with no `database_key` predicate, so both reports listed
        every table. Measured: 67 tables each, identical lists, and the page
        summing them to **134**. One of the two was labelled *MarketLens*, after
        a database `R-72` retired.

        THE UNCONDITIONAL DELETION WOULD HAVE BEEN WRONG, which is why this is a
        path comparison rather than one report. `general_db_path` is still a
        parameter, and this module's own comment calls it "a legacy
        test/session knob" that "names an engine database like any other" — with
        it set the two handles are two different files and both belong here. The
        page reports what is actually distinct, which is right in both cases
        instead of right in today's.
        """
        reports = []
        price_conn = read_conn()
        try:
            reports.append(data_model_report(
                price_conn, database_key="engine", database_label="Engine"))
        finally:
            price_conn.close()

        second = app.state.general_database
        if second is not None and Path(second.path) != Path(app.state.db_path):
            general_conn = general_read_conn()
            try:
                reports.append(data_model_report(
                    general_conn, database_key="general", database_label="General"))
            finally:
                general_conn.close()

        model = {
            "databases": reports,
            "table_count": sum(len(report["tables"]) for report in reports),
            "relationship_count": sum(
                len(report["relationships"]) for report in reports),
            "row_count": sum(report["row_count"] for report in reports),
        }
        return TEMPLATES.TemplateResponse(
            request=request, name="data_model.html",
            context={"model": model, "tab": "data-model", "source_key": None,
                     "wide_page": True})

    @app.post("/api/engine/restart")
    def restart_engine(request: Request) -> dict:
        """Replace this engine with one running the current code.

        The fault only this can repair: a database written by a NEWER build than
        the process reading it. Migrations go forward only, so Upgrade database
        cannot help, and the guard is right to refuse rather than guess — which
        left exactly one route out, and it was a terminal command. The owner
        does not use a terminal, so it is a button.

        A process cannot free its own port and then bind it, so the work goes to
        a detached helper that outlives this one (scrapex/relaunch.py). This
        answers FIRST and exits a moment later, so the browser gets a reply
        instead of a dropped connection.
        """
        from .. import relaunch as relaunch_module

        port = int(request.url.port or 8000)
        try:
            helper = relaunch_module.spawn_helper(port)
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail=(f"could not start the helper that brings the engine back ({exc}). "
                        "The engine is still running; start a new one from the Startup "
                        "folder if you need the newer code.")) from exc

        def bow_out() -> None:
            # Long enough for the response to reach the browser, short enough
            # that the helper is not left waiting on a port nobody released.
            time.sleep(1.5)
            os._exit(0)

        threading.Thread(target=bow_out, daemon=True).start()
        return {"ok": True, "helper_pid": helper, "port": port,
                "message": ("Restarting. This page will not answer for a few seconds — "
                            "reload it once the engine is back.")}

    @app.post("/api/native-host/register")
    def register_native_host(payload: dict) -> dict:
        """Re-link the Chrome helper to THIS extension id.

        Reloading an unpacked extension from a different folder gives it a new
        id, and the installed host allows only the id it was installed for — so
        the panel's Start engine starts failing with nothing visibly broken.
        The panel knows its own id; this writes it into the host, so the repair
        needs no command and no reinstall.

        It ADDS the id — see nativehost.install. Any extension may reach this
        route (that exception is what keeps the repair reachable), so replacing
        the list here let one extension evict another, and the two could take
        the helper from each other indefinitely with nothing said anywhere. The
        write is now additive, capped, and printed: stdout is the engine log,
        which is where the owner is already sent when the helper misbehaves.
        """
        extension_id = str(payload.get("extension_id") or "").strip()
        if not extension_id.isalnum() or not (24 <= len(extension_id) <= 40):
            raise HTTPException(status_code=400,
                                detail="that does not look like a Chrome extension id")
        from ..nativehost import install

        before = allowed_extension_ids()
        try:
            written = install([extension_id])
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        after = allowed_extension_ids()
        print(f"[native-host] {extension_id} asked to be recognised; "
              f"allowlist {before or '[]'} -> {after}", flush=True)
        return {"ok": True, "manifest": str(written), "extension_id": extension_id,
                "allowed_extension_ids": after,
                "message": "The helper now recognises this extension. Try Start engine again."}

    @app.get("/schema", response_class=HTMLResponse)
    def schema_page(request: Request):
        """What every column is, derived from the code and the warehouse.

        The owner asked for a page he could read and review with me. Written by
        hand it would be wrong within a week, so nothing here is written by
        hand: the names come from the same lists the table and the export are
        built from, and the counts from the warehouse as it is right now.
        """
        conn = read_conn()
        try:
            return TEMPLATES.TemplateResponse(
                request=request, name="schema.html",
                context={"schema": schema_report(conn)})
        finally:
            conn.close()

    @app.get("/export/{source_key}.xlsx")
    def export_workbook(source_key: str):
        """One download carrying the WHOLE record for a source.

        The owner exported to Excel and got the price table alone. Two separate
        reasons, both fixed here: the details, the history and the provenance
        were published to Google and reachable from nowhere else, and the Data
        page's Excel button called Tabulator's browser-side xlsx writer, which
        needs a SheetJS library this project has never vendored — so it logged
        a console error and produced no file at all.

        Built on the server, where those tabs actually live, from the same
        publish.workbook_tables the CLI and the Google push use, so one export
        cannot answer differently from another.
        """
        conn = read_conn()
        general = general_read_conn()
        try:
            tabs = workbook_tables(conn, source_key, general=general)
        except UnexportableCell as exc:
            # A SHAPE NO CELL CAN CARRY, AND IT SAYS WHICH FIELD. Before this
            # the button navigated to a bare `500 Internal Server Error` with
            # an empty body, so the owner pressed Export and got nothing to
            # read and nothing to act on.
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except ValueError as exc:      # nothing ingested for this source yet
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        finally:
            general.close()
            conn.close()
        try:
            body = workbook_bytes(tabs)
        except UnexportableCell as exc:
            # THE SECOND TRY NEEDS ITS OWN CLAUSE. `workbook_tables` above
            # refuses a nested SHAPE; the writer refuses a CHARACTER no cell can
            # carry, and that refusal is raised in here — so without this the
            # named column is built and then thrown away, and the button is back
            # to the bare 500 with an empty body that the clause four lines above
            # exists to remove.
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except RuntimeError as exc:    # openpyxl absent: name the install
            raise HTTPException(status_code=501, detail=str(exc)) from exc
        name = f"{source_key}-{utc_now_iso()[:10]}.xlsx"
        return Response(
            content=body,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/source/{source_key}/offer/{offer_id}", response_class=HTMLResponse)
    def offer_history(request: Request, source_key: str, offer_id: int):
        """One offer's price story: every change, and what was recorded.

        A real page at a real URL, not a dialog, so it can be linked, bookmarked
        and read with scripting off. pricehistory.timeline() has been callable
        since migration 0016 and no screen could reach it — the row on the data
        page carried no offer_id to ask about.
        """
        conn = read_conn()
        try:
            offer = offer_identity(conn, source_key, offer_id)
            if offer is None:
                # Either the offer does not exist or it belongs to another
                # source. Both are "not here" from this URL, and saying which
                # would confirm the existence of an id the caller may not own.
                raise HTTPException(status_code=404,
                                    detail=f"no offer {offer_id} in {source_key}")
            periods = pricehistory.timeline(conn, offer_id)
            observations = offer_observations(conn, offer_id)
        finally:
            conn.close()
        return TEMPLATES.TemplateResponse(
            request=request, name="offer.html",
            context={"tab": "data", "source_key": source_key, "offer": offer,
                     "periods": periods, "observations": observations})

    @app.get("/api/offer/{source_key}/{offer_id}")
    def api_offer(source_key: str, offer_id: int):
        """One offer's story as JSON, for the panel the Data page opens INLINE.

        The same ownership rule as the HTML page: an offer that is not this
        source's answers 404 without confirming whether the id exists at all.
        `reports.offer_card` builds it, so the light file stores this same body.
        """
        conn = read_conn()
        try:
            card = offer_card(conn, source_key, offer_id)
        finally:
            conn.close()
        if card is None:
            raise HTTPException(status_code=404,
                                detail=f"no offer {offer_id} in {source_key}")
        return card

    # ---- Workspace tabs (spec 21) ------------------------------------------
    # Each tab is a thin render over logic that already exists and is tested;
    # `source_key` rides along so switching tabs keeps the dataset in view.

    def _page(request: Request, name: str, tab: str, source_key: str | None, **ctx):
        return TEMPLATES.TemplateResponse(request=request, name=name,
                                          context={"tab": tab, "source_key": source_key, **ctx})

    @app.get("/changes", response_class=HTMLResponse)
    def page_changes(request: Request, source_key: str | None = None, limit: int = 100):
        conn = read_conn()
        try:
            return _page(request, "changes.html", "changes", source_key,
                         summary=change_summary(conn, source_key) if source_key else {},
                         changes=recent_changes(conn, source_key, limit=limit),
                         extremes=price_extremes(conn, source_key, limit=2000) if source_key else [],
                         offers=_offers_with_history(conn, source_key) if source_key else [],
                         change_words=CHANGE_TYPE_WORDS,
                          sources=_display_sources(conn))
        finally:
            conn.close()

    @app.get("/history", response_class=HTMLResponse)
    def page_history(request: Request, source_key: str | None = None):
        conn = read_conn()
        try:
            return _page(request, "history.html", "history", source_key,
                         runs=crawl_history(conn, source_key),
                          sources=_display_sources(conn))
        finally:
            conn.close()

    @app.get("/review", response_class=HTMLResponse)
    def page_review(request: Request, source_key: str | None = None):
        conn = read_conn()
        try:
            return _page(request, "review.html", "review", source_key,
                         pending=pending_reviews(conn, source_key, limit=100),
                          sources=_display_sources(conn))
        finally:
            conn.close()

    @app.get("/jobs", response_class=HTMLResponse)
    def page_jobs(request: Request):
        conn = read_conn()
        try:
            return _page(request, "jobs.html", "jobs", None,
                         jobs=[_job_view(j) for j in list_jobs(conn, limit=50)],
                         sources=_display_sources(conn))
        finally:
            conn.close()

    @app.get("/schedules", response_class=HTMLResponse)
    def page_schedules(request: Request):
        """THE central editor for automation (owner's ruling) — one editable
        row per implemented source, its saved schedule merged in. The page was
        a read-only table that said "set one from the side panel", which is
        the opposite of central."""
        conn = read_conn()
        try:
            saved = {s["source_key"]: s for s in list_schedules(conn)}
            # The schedule fires on the EFFECTIVE `active` (#1584), so the page says it.
            active = _active_by_source(conn)
        finally:
            conn.close()
        rows = []
        for entry in app.state.manifest.sources:
            if not _is_implemented(entry):
                continue
            rows.append({
                "source_key": entry.source_key,
                "source_name": entry.source_name,
                "source_name_ar": entry.source_name_ar,
                "base_url": entry.base_url,
                "active": active[entry.source_key],
                "supports_history": supports_history(entry.family),
                "sched": saved.get(entry.source_key) or {},
            })
        return _page(request, "schedules.html", "schedules", None, rows=rows)

    @app.get("/logs", response_class=HTMLResponse)
    def page_logs(request: Request, job_ref: str | None = None):
        conn = read_conn()
        try:
            jobs = list_jobs(conn, limit=50)
            job_ref = job_ref or (jobs[0]["job_ref"] if jobs else None)
            # Every entry, same as the panel and the API: this page's whole job
            # is reading why a run went wrong, and the line that says so is
            # exactly the one a tail drops.
            return _page(request, "logs.html", "logs", None,
                         jobs=[_job_view(j) for j in jobs], job_ref=job_ref,
                         entries=job_logs(conn, job_ref) if job_ref else [],
                         entry_total=job_log_count(conn, job_ref) if job_ref else 0)
        finally:
            conn.close()

    @app.get("/exports", response_class=HTMLResponse)
    def page_exports(request: Request, source_key: str = ""):
        conn = read_conn()
        try:
            return _page(request, "excel.html", "exports", source_key or None,
                         status=excel_status(conn), settings=public_settings(conn),
                          sources=_display_sources(conn))
        finally:
            conn.close()

    @app.get("/settings", response_class=HTMLResponse)
    def page_settings(request: Request):
        """Settings remain collapsed and display the engine's current truth."""
        conn = read_conn()
        try:
            return _page(request, "settings.html", "settings", None,
                         settings=public_settings(conn),
                         storage=storage_status(conn, app.state.db_path),
                         retention=_retention_view(conn),
                         excel=excel_status(conn), funnel=apps_script_status(conn),
                         google_finance=google_finance_status(conn),
                         engines=_engine_rows(),
                         schedule_count=len(list_schedules(conn)),
                         about=_about(conn))
        finally:
            conn.close()

    @app.get("/sync", response_class=HTMLResponse)
    def page_sync(request: Request, source_key: str = ""):
        conn = read_conn()
        try:
            return _page(request, "sync.html", "sync", source_key or None,
                         funnel=apps_script_status(conn),
                          settings=public_settings(conn), sources=_display_sources(conn))
        finally:
            conn.close()

    # ---- JSON API (the Chrome extension) -----------------------------------

    @app.get("/api/ui")
    def api_ui(source_key: str | None = None):
        """Shared presentation metadata for the workspace and the Chrome panel.

        One contract (scrapex/ui_manifest.py) feeds the sidebar AND this
        endpoint; the panel overlays its run-mode copy from here and falls
        back to its built-ins when the engine is unreachable."""
        if source_key:
            try:
                app.state.manifest.get(source_key)
            except KeyError:
                raise HTTPException(status_code=404,
                                    detail=f"unknown source_key {source_key!r}")
        return ui_manifest(source_key)

    @app.get("/api/health")
    def api_health():
        from .. import __version__
        # Health must survive the thing it reports on. Counting sources needs a
        # readable database, and when that failed this endpoint failed with it —
        # so the panel's only timed poll went silent exactly when it had
        # something to say.
        #
        # THE KEYS, NOT THE SUMMARIES (#1764). `len(list_sources(conn))` built
        # every source's summary to count them: nine statements a source, 154 on
        # his 17, and 0.444 s of this endpoint's 0.506 s on a copy of his 2.48 GB
        # warehouse. His engine paid about four times that (#1767), answered in 2.1 s,
        # and the panel's 2.5 s deadline (`extension/startup.js`, `engineHealth`)
        # called a running engine unreachable. Same number, one statement.
        try:
            conn = read_conn()
            try:
                n = len(registered_source_keys(conn))
            finally:
                conn.close()
        except (DatabaseUnavailableError, DatabaseMigrationError,
                DatabaseKindError, sqlite3.DatabaseError):
            n = 0
        # IS THE DATABASE BEHIND THE CODE? The panel polls this and nothing else
        # on a timer, so the answer rides along.
        #
        # CI was green and the Data page was broken at the same moment, and both
        # were right: CI builds a database from every migration, so a query
        # reading a new column passes there by construction, while the owner's
        # machine had the code and not the migration and answered
        # "no such column: so.weight". Nothing said the database was one
        # migration behind — the product just broke, and raw SQLite text was the
        # only clue. A lag the engine can measure must not be something the
        # owner discovers from a stack trace.
        schema_lag = None
        try:
            conn = read_conn()
            try:
                waiting = dbmod.pending_migrations(conn)
            finally:
                conn.close()
            if waiting:
                # AN ENGINE OLDER THAN THE DISK, which is the only way an engine running
                # on a registry has a lag: `create_app` refuses one behind its plan.
                # Its Upgrade database refuses a plan it does not know, so sending him
                # there was #1634's trap; the remedy is the Restart it names.
                from ..dbupgrade import RESTART_UPGRADES, newer_plan_on_disk

                stale = (app.state.databases is not None
                         and newer_plan_on_disk(app.state.databases.engine) is not None)
                schema_lag = {
                    "pending": [name for _n, name in waiting],
                    # NAMED SO IT CAN BE ACTED ON, AND THAT MEANS A BUTTON.
                    # This field held a terminal command until 2026-09-02, and
                    # `POST /api/databases/upgrade` had been built for exactly
                    # this remedy -- its own docstring in `database_api.py` says
                    # the database-attention page's identical instruction was
                    # replaced by that button because the owner does not use a
                    # terminal (`R-81`). The command was removed from one page
                    # and went on living in this field, which the panel renders.
                    # The button works on either start: the panel tries the
                    # route and falls back to the native host on a 404
                    # (`app.js`, `upgradeDatabaseFromPanel`), so naming it here
                    # is safe in both configurations -- checked, because a
                    # remedy that is itself conditional is `OP-119` again.
                    # THE PAGE THAT HOLDS THE BUTTON, and it moved on 2026-09-06.
                    # An instruction naming the wrong screen is worse than none: he
                    # looks, does not find it, and concludes the feature is gone.
                    "fix": (RESTART_UPGRADES if stale
                            else "press Upgrade database on the Database page"),
                    "message": (
                        f"{len(waiting)} migration(s) on disk are not applied to "
                        f"this database — {waiting[0][1]} onward. "
                        + ("This engine started before they arrived, so it cannot "
                           "apply them." if stale else
                           "Pages that read the newer columns will fail until they "
                           "are applied.")),
                }
        except (DatabaseUnavailableError, DatabaseMigrationError,
                DatabaseKindError, sqlite3.DatabaseError):
            schema_lag = None      # unreadable is a different fault, reported above
        # The panel polls this and nothing else on a timer, so database status
        # rides along: a reachable engine sitting on an unusable database looked
        # exactly like a healthy one from the panel.
        databases = None
        if app.state.databases is not None:
            try:
                # NO CORRUPTION SCAN ON A TIMED POLL. `quick_check(1)` and
                # `foreign_key_check` are O(file size) — measured at 0.879 s and
                # 0.398 s on a 1,067 MB warehouse — and the panel polls this
                # endpoint on a timer with a 2.5 s deadline
                # (`extension/startup.js`, `engineHealth`). At 796 MB the whole
                # endpoint fitted inside it; after a merge took the file to
                # 1,067 MB it answered in 3.8 s, the deadline expired, and the
                # panel reported the engine as "Not detected" — while it was
                # healthy and serving 0.3.0.
                #
                # The poll asks IDENTITY: readable, right version, right kind.
                # Corruption is the Storage page's question, it does not develop
                # between two polls seconds apart, and the result carries
                # `integrity_checked=False` so the narrower claim is visible
                # rather than implied.
                states = app.state.databases.health(integrity=False)
                databases = {
                    "ok": all(item["ok"] for item in states.values()),
                    "detail": ", ".join(
                        f"{item['kind']} {item['status'].lower()}"
                        for item in states.values() if not item["ok"]
                    ),
                }
            except Exception:
                databases = {"ok": False, "detail": "status unavailable"}
        runner = getattr(app.state, "runner", None)
        try:
            thread_alive = bool(runner and runner.is_alive)
        except Exception:
            thread_alive = False
        # The THREAD being alive is not the same question as the worker
        # doing its work, and neither is the port answering. The heartbeat
        # is written by the loop itself, so it is the only one of the three
        # that can prove a crawl could start — and when it cannot, the
        # reason the loop recorded travels with it instead of dying on a
        # stderr that pythonw discards.
        try:
            conn = read_conn()
            try:
                worker = worker_health(conn)
            finally:
                conn.close()
        except Exception as exc:
            # NOT `pass` onto a fallback seeded with thread_alive. That published
            # the thread flag AS the worker's liveness - the one conflation the
            # comment above forbids - and it did it on exactly the failure the
            # loop had already recorded: a worker spinning on a dead handle read
            # as "running" because its thread object was still alive. Unknown is
            # now said as unknown, and the reason for not knowing travels with it.
            worker = {"alive": None, "failure": None,
                      "detail": "the worker's state could not be read: "
                                f"{type(exc).__name__}: {exc}"}
        worker["thread_alive"] = thread_alive
        from ..native import PROTOCOL_VERSION
        from ..version import MINIMUM_EXTENSION_VERSION, VERSION
        return {"ok": True, "app": "scrapex", "version": __version__,
                # The panel polls THIS and nothing else on a timer, so the two
                # numbers a stale extension needs to notice itself ride along.
                # The full ledger does not: it is fetched once from /api/version
                # and would otherwise be re-sent every few seconds to answer a
                # question whose answer only changes when the engine restarts.
                #
                # `version` above is the engine's. These two say whose they are
                # in their own names, which is the whole complaint behind issue
                # 32: a number displayed without its owner is the bug.
                "latest_extension_version": VERSION,
                "minimum_extension_version": MINIMUM_EXTENSION_VERSION,
                # The version handshake belongs on the transport that carries
                # the traffic. It lived only on native messaging, which carries
                # four control commands, while THIS path carries every record
                # the panel shows — so an extension newer than its engine met a
                # 404 and read it as a broken feature rather than a stale engine.
                "protocol_version": PROTOCOL_VERSION,
                "sources_with_data": n,
                # Kept for the panel that already reads it. Unknown answers false:
                # this endpoint may never claim a health it could not read.
                "worker_alive": worker.get("alive") is True,
                "worker": worker,
                "databases": databases,
                # None when the database is level with the code, which is the
                # normal case — so the panel shows nothing rather than a badge
                # that is always there and therefore never read.
                "schema_lag": schema_lag,
                # IS THE CODE BEHIND THE DISK? `schema_lag` above asks whether the
                # DATABASE is behind the code, and it was written because a lag the
                # engine can measure must not be something the owner discovers from
                # a stack trace. This is the same sentence about the other pair, and
                # it had no answer at all until 2026-08-23: `version` above says
                # "0.3.0" for ten different trees, so it can say what this engine
                # ADVERTISES and never what it IS. The compact form rides the timed
                # poll; the module list is on /api/version with the ledger, for the
                # reason stated there.
                "build": provenance.summary(),
                # WHICH SQLITE THIS PROCESS LOADED, and whether it carries the
                # WAL-reset fix (#1207). The engine applies the rule and the
                # panel only draws it, the split `/api/version` already makes.
                # It needs no database, so it answers when the database cannot.
                "sqlite": {"version": sqlite3.sqlite_version,
                           "wal_reset_bug": dbmod.wal_reset_bug()},
                # WHICH PYTHON THIS PROCESS RUNS, against the pin (#1321). The
                # launcher names its interpreter once, so a pin move leaves a
                # source engine below it; the same split as `sqlite` above, and
                # it needs no database either.
                "python": interpreter.report()}

    @app.get("/api/version")
    def api_version(extension_version: str | None = None):
        """Which version this engine is, and what it deploys (issue 32 §1.3–§1.6).

        ONE implementation of "is this extension outdated", and it is here
        rather than in the panel: the panel states its own version, the engine
        applies the rule, and the same answer is available to the web page. Two
        surfaces computing one verdict from one ledger is what §2.5 asks for,
        and it is also the only way the web page can display a state it has no
        other way of knowing.

        A malformed version is refused rather than treated as "very old": an
        unreadable number is a bug in the caller, and answering it with
        "everything is missing" would send the owner to reload an extension
        that is perfectly current.
        """
        from ..version import version_report

        try:
            # An absent or empty parameter is "the caller did not say", which is
            # a different answer from "the caller said something unreadable".
            report = version_report(extension_version or None)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        # WHAT THIS ENGINE IS, beside what it advertises. Every number above is a
        # declaration read out of `scrapex/version.py`; this is the only field on
        # either endpoint that is MEASURED from the running process. It carries the
        # changed-module list that `/api/health` deliberately leaves out, because
        # this endpoint is fetched once rather than polled — the same split the
        # capability ledger already makes.
        report["provenance"] = provenance.report()
        return report

    @app.get("/api/features")
    def api_features():
        """What is genuinely usable, separate from what the roadmap names."""
        return feature_manifest()

    #: `crawl_run` says `success`, `partial`, `failed`; the panel's job words are these.
    _RUN_STATUS = {"success": "completed", "partial": "partially_completed", "failed": "failed"}

    def _declared(entry: SourceEntry) -> dict:
        """Country, currency and tax as the manifest declares and proves them (#1956).

        `default_region` DEFAULTS to "*": a source that leaves it there carries country and
        currency on each row (config.py), and its own `currency` is only a fallback --
        globalpetrolprices.com declares USD and its stored prices are in 131 currencies. Tax is
        what its evidence proves, in the Data page's own sentence: `vat_mode` alone is a claim.
        """
        one_market = "default_region" in entry.model_fields_set
        named = {region for rule in entry.extract if "regions" in rule.model_fields_set
                 for region in rule.regions}
        proved = [taxes.TaxState(spec.evidence, (spec.vat_mode or entry.vat_mode).value,
                                 spec.rate_pct, "", "", "*", "*").label() for spec in entry.tax]
        return {"countries": [entry.default_region] if one_market else sorted(named),
                "currency_per_row": not one_market,
                "tax": " and ".join(dict.fromkeys(proved)) or taxes.UNVERIFIED.label()}

    def _source_table_facts(rows: list[dict]) -> list[dict]:
        """What the Library's sources table reads and no other screen does (#1956).

        NO ROW NEEDS A WRITE: this reads the registries and a read connection, so a source
        named and never crawled has no `source_site` row and needs none. `last_job` stays the
        answer for a source crawled by a job of its own (`sourceboard.with_domains`, #1872).
        A price source shares its jobs, so its newest `crawl_run` says how it ended.
        """
        categories = {one.key: one.category.value for one in sourceboard.from_code()}
        conn = read_conn()
        try:
            runs: dict[str, dict] = {}
            for run in conn.execute(
                    "SELECT s.source_key AS key, r.status, r.finished_at, r.first_warning "
                    "FROM crawl_run AS r "
                    "JOIN source_site AS s ON s.source_id = r.source_id "
                    "WHERE r.status != 'running' AND r.finished_at IS NOT NULL ORDER BY r.run_id"):
                runs[run["key"]] = {"status": _RUN_STATUS.get(run["status"], run["status"]),
                                    "finished_at": run["finished_at"],
                                    "error_summary": run["first_warning"]}
            # A CENTRAL BANK'S RATES ARE IN A TABLE OF THEIR OWN (#2185), so the price count
            # beside them is 0 and says nothing of what is stored.
            rates = dict(conn.execute(
                "SELECT source_key, COUNT(*) FROM exchange_rate GROUP BY source_key").fetchall())
            for row in rows:
                site = row.get("site_key") or row["source_key"]
                row["last_run"] = runs.get(site)
                if row.get("family") == ConnectorFamily.CENTRAL_BANK_RATES.value:
                    row["rates"] = rates.get(site, 0)
                if "category" in row:
                    continue
                shipped = source_settings.shipped_with(app.state.manifest, site)
                rules = source_settings.effective(conn, site, shipped) if shipped else None
                row.update(category=categories.get(site, ""),
                           robots=rules.robots.value if rules else "",
                           crawl_pace_s=rules.crawl_pace_s if rules else None)
        finally:
            conn.close()
        return rows

    @app.get("/api/sources")
    def api_sources():
        conn = read_conn()
        try:
            summaries = {s.source_key: s for s in list_sources(conn)}
            # `active` IS THE EFFECTIVE ONE (#1584): his choice for the source, else
            # what it ships with -- the answer the scheduler acts on. The dataset and
            # directory cards below keep their own: no schedule fires a directory yet.
            rules = {entry.source_key: source_settings.effective(conn, entry.source_key, entry)
                     for entry in app.state.manifest.sources}
        finally:
            conn.close()
        out = []
        for entry in app.state.manifest.sources:
            s = summaries.get(entry.source_key)
            # Widened rather than given a route of its own: the panel already
            # redraws every source row from THIS answer, and a second request
            # per source would arrive after the rows were painted — the kept
            # pages would appear a beat late, next to a Start button that was
            # already live. One answer, one paint.
            kept = localinbox.journal_state(localinbox.JOURNAL_DIR, entry.source_key)
            out.append({
                "source_key": entry.source_key, "source_name": entry.source_name,
                "source_name_ar": entry.source_name_ar,
                "base_url": entry.base_url, "family": entry.family.value,
                "active": rules[entry.source_key].active,
                "implemented": _is_implemented(entry),
                "category": entry.category.value,
                "robots": rules[entry.source_key].robots.value,
                "crawl_pace_s": rules[entry.source_key].crawl_pace_s,
                **_declared(entry),
                # A per-source CAPABILITY, not a universal mode: the panel
                # offers History backfill only where this is true.
                "supports_history": supports_history(entry.family),
                # The editable facts, carried because the panel's source editor
                # renders FROM this list. Without them it painted an empty
                # currency over a real one and offered to save it back — an
                # edit of the name would have erased the currency, the cadence
                # and the tax position.
                "currency": entry.currency or "",
                "cadence": entry.cadence.value,
                "vat_mode": entry.vat_mode.value,
                "fold_variants": entry.fold_variants,
                "observations": s.observations if s else 0,
                "products": s.products if s else 0,
                # When the data on screen was last actually gathered, and by what
                # measure — the freshness fact the cards were missing. None where
                # a source has never had a successful crawl, which the card says
                # in words rather than showing a blank or a zero.
                "last_success": s.last_success if s else None,
                # An interrupted crawl's pages, still on disk. A resume skips
                # exactly these; a fresh run deletes them (capture.py).
                "kept_pages": kept["pages"],
                "kept_at": kept["stopped_at"],
            })

        # A GENERIC DATASET IS A SOURCE THE OWNER CAN OPEN, and until now it was
        # invisible here: this route walked the manifest alone, so a
        # `source_site` row could never reach the panel however much data it
        # held. The Data screen lists what this answers and opens it through
        # /api/table/{key}, which already serves a dataset — so listing them is
        # the whole of what was missing.
        #
        # `kind` MARKS THEM, and the panel needs it: the row menu offers Update,
        # Wipe and Rename, and every one of those is a price-path action that
        # would answer 400 or worse for a dataset. A button that cannot work is
        # worse than no button, so the panel hides them on this marker.
        #
        # `_dataset_listing` AND NOT `_dataset_rows`, which is `R-47`: this is the
        # LISTING, where one site is one card, and `/source/{key}` is the resolver,
        # where the two stored datasets stay two. The same function serving both is
        # what drew `muqawil.org` twice on his Data screen (`REQ-37`).
        out.extend(_dataset_listing())
        # REGISTERED IN THE CODE, LISTED WITHOUT DATA. His requirement, and the reason
        # `Choose sites` had no muqawil row on a warehouse an hour old. Appended after
        # the dataset listing so a site that already has a card keeps it and is not
        # drawn twice (`REQ-37`).
        out.extend(_registered_directories(out))
        out.extend(_registered_tenders(out))
        # THE CRAWL KINDS THE DESIGN NAMES (#1872, round 5): "`directory_crawl` today;
        # #1802's `tender_crawl` joins the tuple at build". #1802 is on main, so it joins
        # here, and a tender row (3b-2b, #1996) says what its last crawl did. A profile sweep
        # is not one: a part is not a pass.
        conn = read_conn()
        try:
            last_crawls = jobs_module.last_settled_crawls(
                conn, (directoryjob.JOB_KIND, tenderjob.JOB_KIND))
        finally:
            conn.close()
        return {"sources": _source_table_facts(sourceboard.with_domains(out, last_crawls))}

    @app.get("/api/taxonomy/{dataset_key}")
    def api_taxonomy(dataset_key: str):
        """The vocabularies a dataset's rows point at, with what holds each node.

        ISSUE 543. 407,384 memberships are stored and no surface reads them:
        `taxonomy.memberships` has no caller in `scrapex/` outside its tests, so a
        contractor's 22.9 interests are invisible on every screen. This is the read
        half of the filter his ruling asked for.

        WHICH GROUPS, AND WHY NOT A 404, is `taxonomy.dataset_taxonomy`'s, so the
        light file stores this same body.

        WHOLE AND UNPAGED, because it is 214 nodes. The membership table it counts
        against is 407,384 rows and is scanned once, not once per node.
        """
        general = general_read_conn()
        try:
            return taxonomy.dataset_taxonomy(general, dataset_key)
        finally:
            general.close()

    @app.get("/api/resolve")
    def api_resolve(url: str):
        # WHAT THE CODE HOLDS IS HIS TOO, and it runs: "Add it" here would file a second key
        # on its host, and an unbuilt entry added there must not hide it (#1872).
        host = jobs_module.host_of_url(url, "")
        coded = next((one for one in sourceboard.from_code()
                      if jobs_module.host_of_url(one.base_url, "") == host), None)
        if coded is not None:
            return {"matched": True, "source_key": coded.key, "source_name": coded.name,
                    "implemented": True}
        entry = app.state.manifest.resolve_by_url(url)
        if entry is None:
            # THE DOMAIN, so the panel can say this tab belongs to a source he has (#1872).
            return {"matched": False, "domain": registrable_domain(url)}
        return {"matched": True, "source_key": entry.source_key,
                "source_name": entry.source_name, "implemented": _is_implemented(entry)}

    @app.get("/manage", response_class=HTMLResponse)
    def manage(request: Request):
        conn = read_conn()
        try:
            summaries = {s.source_key: s for s in list_sources(conn)}
            # The status column says the EFFECTIVE `active` (#1584), not the manifest's.
            active = _active_by_source(conn)
        finally:
            conn.close()
        rows = []
        for entry in app.state.manifest.sources:
            s = summaries.get(entry.source_key)
            rows.append({"entry": entry, "implemented": entry.family in _BUILDERS,
                         "active": active[entry.source_key],
                         "observations": s.observations if s else 0})
        return TEMPLATES.TemplateResponse(request=request, name="manage.html", context={
            "rows": rows, "tab": "data", "source_key": None,
            "families": [f.value for f in ConnectorFamily],
            "cadences": [c.value for c in Cadence],
            "authorities": [a.value for a in Authority],
            "vat_modes": [v.value for v in VatMode],
            "kinds": [k.value for k in ExtractKind],
            "scopes": [s.value for s in ExtractScope],
        })

    @app.post("/api/probe")
    def api_probe(body: dict):
        url = (body or {}).get("url", "").strip()
        if not url:
            raise HTTPException(status_code=400, detail="url is required")
        # TWO REFUSALS, TOLD APART BY TYPE. The typed address itself is refused before
        # anything is asked. A harmless address whose pages redirect to a refused host
        # surfaces from inside the probe (`probe.py` re-raises it rather than read it as
        # silence), and the sentence then names the address he typed, which is the one
        # fact he can act on: he never typed the refused host.
        try:
            checked_host(url)
            return probe_url(url).to_json()
        except RefusedHostError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except HostRefused as exc:
            raise HTTPException(status_code=400,
                                detail=f"{exc} {canonical_host(url)} redirects to it.")

    @app.post("/api/sources/{source_key}/active")
    def api_set_active(source_key: str, body: dict):
        """Flip one source's automation switch, from the panel.

        HIS CHOICE, IN THE WAREHOUSE (#1584), and no longer a write to `sources.yaml`:
        the packaged engine deletes that file at exit, so a switch flipped here was gone
        at the next restart (#1583). It is `POST /rules` with `active` alone, kept as
        its own route because the source rows' Auto button calls it. Manual runs are
        never gated by this — active means "may run WITHOUT me".
        """
        wanted = (body or {}).get("active")
        if type(wanted) is not bool:
            raise HTTPException(status_code=400,
                                detail=f"active must be true or false, not {wanted!r}")
        answer = _save_rules(source_key, {"active": wanted})
        return {"source_key": source_key, "active": answer["fields"]["active"]["value"],
                "warehouse_updated": answer["warehouse_updated"]}

    @app.post("/api/sources")
    def api_add_source(body: dict):
        # HIS PER-SOURCE CHOICES ARE NOT WRITTEN BY ADDING A SOURCE (#1584), for the
        # reason /edit refuses them: they live in the warehouse, and a second writer
        # for one field is how the copies drifted. Only `active: false` passes -- what
        # the add form has always sent, and a new source's default anyway.
        theirs = sorted(field for field in set(body or {}) & set(source_settings.FIELDS)
                        if not (field == "active" and body[field] is False))
        if theirs:
            raise HTTPException(
                status_code=400,
                detail=f"{', '.join(theirs)} are your per-source choices and are saved "
                       "in the warehouse: add the source first, then choose them in "
                       "its editor")
        try:
            entry = _entry_from_form(body or {})
        except RefusedHostError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=f"invalid source: {exc}")
        try:
            add_source(entry, app.state.manifest_path)
        except DuplicateSourceError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        app.state.manifest = load_manifest(app.state.manifest_path)  # reflect the new source
        _follow_the_manifest()
        return {"ok": True, "source_key": entry.source_key,
                "implemented": entry.family in _BUILDERS}

    @app.get("/api/sources/{source_key}")
    def api_source_detail(source_key: str):
        """One source's manifest entry PLUS what it actually holds.

        The footprint is not decoration. The owner asked for "stop this source"
        and "erase its data" to be two separate buttons, and a button that says
        how many products and observations it is about to erase is the
        difference between a choice and a guess.
        """
        try:
            entry = app.state.manifest.get(source_key)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown source {source_key!r}")
        conn = read_conn()
        try:
            holds = source_footprint(conn, source_key)
        finally:
            conn.close()
        return {"source": json.loads(entry.model_dump_json()), "holds": holds,
                "implemented": entry.family in _BUILDERS}

    # ---- his choices for one source (#1584): read with their origin, write them ----

    def _shipped_or_404(source_key: str):
        """What a source ships with: its manifest entry or its directory. A key neither
        names is not a source this build can crawl, so there is nothing to choose for."""
        shipped = source_settings.shipped_with(app.state.manifest, source_key)
        if shipped is None:
            raise HTTPException(status_code=404, detail=f"unknown source {source_key!r}")
        return shipped

    def _rules_answer(conn, source_key: str, shipped) -> dict:
        """Each field's value, its origin and what clearing returns to, beside the
        general rules a field marked `general` follows."""
        crawl = crawl_settings(conn)
        fields = source_settings.explained(conn, source_key, shipped)
        return {
            "source_key": source_key,
            "kind": ("price" if isinstance(shipped, SourceEntry)
                     else "tender" if isinstance(shipped, tenders.TenderSource)
                     else "directory"),
            "fields": fields,
            "general": {"user_agent": resolve_user_agent(None, crawl),
                        "crawl_pace_s": crawl["min_interval_s"],
                        "obey_disallow": bool(crawl.get("obey_disallow"))},
            # The agent the crawl presents: his, else the source's, else the general.
            "agent_sent": resolve_user_agent(fields["user_agent"]["value"], crawl),
        }

    def _store_choices(conn, source_key: str, shipped, changes: dict) -> None:
        """Register the source if it never was, then store his choices. No commit: the
        caller's transaction holds it, so a schedule saved beside `active` is one write.

        A SCHEDULE TURNED ON GETS A SLOT. Migration 0024 folded each paused schedule into
        `active = 0` and left it `enabled` with no `next_run_at`; `fire_due` passes over
        a NULL slot, so an activation from any route -- /active, /rules, or clearing his
        choice where the source ships on -- would read as on and never fire. So one that
        leaves the source active re-arms such a schedule from what it stores."""
        if conn.execute("SELECT 1 FROM source_site WHERE source_key = ?",
                        (source_key,)).fetchone() is None:
            if isinstance(shipped, SourceEntry):
                get_source_id(conn, shipped, shipped.currency)
            else:
                catalog.register_site(conn, SiteCreate(
                    site_key=shipped.key, display_name=shipped.display_name,
                    base_url=shipped.base_url))
        source_settings.save(conn, source_key, shipped, changes)
        sched = get_schedule(conn, source_key)
        if ("active" in changes and sched and sched["enabled"]
                and sched["frequency"] != ScheduleFrequency.MANUAL.value
                and sched["next_run_at"] is None
                and source_settings.effective(conn, source_key, shipped).active):
            upsert_schedule(
                conn, source_key, frequency=sched["frequency"], run_at=sched["run_at"],
                tz_name=sched["timezone"], weekday=sched["weekday"],
                run_mode=sched["run_mode"], missed_run_policy=sched["missed_run_policy"],
                overlap_policy=sched["overlap_policy"])

    def _save_rules(source_key: str, changes: dict) -> dict:
        """Store a partial set of his choices and answer as `GET /rules` does.

        A SOURCE NEVER CRAWLED HAS NO `source_site` ROW, and his choice hangs off one,
        so it is registered first, the way its first crawl would: a price source by
        `ingest.get_source_id`, a directory by `catalog.register_site`. Then
        `reconcile_active` keeps `lifecycle` saying what the schedule acts on.
        """
        shipped = _shipped_or_404(source_key)

        def write(conn):
            _store_choices(conn, source_key, shipped, changes)
            conn.commit()
            moved = reconcile_active(conn, app.state.manifest)
            return dict(_rules_answer(conn, source_key, shipped),
                        warehouse_updated=sorted(moved))

        try:
            return _write(write)
        except source_settings.SourceSettingError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/sources/{source_key}/rules")
    def api_source_rules(source_key: str):
        """His per-source choices for any source, price or directory, each with its
        origin: `choice` (his), `source` (what it ships with) or `general` (the
        Settings page's rule, where the source ships no opinion)."""
        shipped = _shipped_or_404(source_key)
        conn = read_conn()
        try:
            return _rules_answer(conn, source_key, shipped)
        except source_settings.SourceSettingError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        finally:
            conn.close()

    @app.post("/api/sources/{source_key}/rules")
    def api_save_source_rules(source_key: str, body: dict):
        """Store some of his choices for one source; a field sent as null clears his
        choice and the field returns to what the source ships with.

        THE WAREHOUSE AND NOT `sources.yaml` (#1583, #1584): these five fields are no
        longer written to the manifest from anywhere. A refusal is a 400 with the
        shared checker's sentence -- the one `SourceEntry` gives for the same value.
        """
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="send the choices as an object")
        return _save_rules(source_key, body)

    @app.get("/api/sources/{source_key}/robots")
    def api_source_robots(source_key: str):
        """LOOK BEFORE CHOOSING: what this site's robots.txt actually says.

        Its own route, and a GET, because it is the one step of the three that
        changes nothing. A choice offered before the facts is a guess with a
        dropdown around it — the owner cannot sensibly pick "obey" for a site
        until he knows whether obeying means a five-second delay or an empty
        crawl, and the only honest way to tell him is to read the file.

        `would_block_everything` is the field that decides the answer: when it
        is true, choosing obey does not make this source polite, it makes it
        collect nothing while reporting success.
        """
        from ..connectors.base import general_fetcher, source_fetcher
        from ..robots import RobotsChoice, RobotsCustom, decide, inspect

        # ANY SOURCE THIS BUILD CRAWLS, a directory as well as a price source (#1584):
        # this answered 404 for muqawil_org and the Oman register, whose crawls read
        # robots.txt like any other.
        shipped = _shipped_or_404(source_key)

        conn = read_conn()
        try:
            crawl = crawl_settings(conn)
            # THE CRAWL'S OWN ANSWER for this source -- his choice, else what it shipped
            # with (#1584) -- so the choice, rule and agent shown are the ones
            # `capture_source` fetches with, not the manifest's alone. A rule that cannot
            # be acted on is said, as a 400 with its sentence, never a 500.
            try:
                rules = source_settings.effective(conn, source_key, shipped)
            except source_settings.SourceSettingError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            agent = resolve_user_agent(rules.user_agent, crawl)
            obeys_by_default = bool(crawl.get("obey_disallow"))
            # Absent reads as HONOUR, exactly as `resolve_fetcher` reads it: the
            # delay shown here is the delay the crawl applies (#1413).
            honours_delay = crawl.get("honour_crawl_delay") is not False
        finally:
            conn.close()

        # READ THROUGH THE CRAWL'S OWN FETCHER (#1585), so the pause reported here
        # is the pause the crawl takes. This built its own client -- a 15s timeout
        # against the crawl's 30s default, no browser headers, no HTTP/2, no
        # retries -- and a slow or header-sensitive site read one way here and the
        # other way in the crawl. `read_robots` is the read `_load_robots` makes:
        # the same timeout, agent, headers, retries and classification.
        #
        # A BROWSER SOURCE GETS THE GENERAL FETCHER: `resolve_fetcher` would start
        # Playwright for it. And the browser transport reads no robots.txt at all, so
        # for that source the file is SHOWN and nothing is claimed about its crawl:
        # no pause, no Disallow, no delay -- saying "the crawl pauses" there would be
        # the disagreement this route exists to remove.
        #
        # ONE HOST: `base_url`'s. A source that reads another host too (heidelberg's
        # API and corporate hosts) has each read by the crawl on first contact, and
        # `robots_url` below says which one this answer is about.
        #
        # BUILT FROM `rules`, the crawl's own per-source answer (#1584): his agent,
        # pace and robots choice where he set them, else what the source shipped with.
        # A DIRECTORY IS FETCHED AS A PRICE SOURCE OVER HTTP IS: `source_fetcher(rules)`
        # is what both `resolve_fetcher` and `contractors.make_fetch` build.
        browser = (isinstance(shipped, SourceEntry)
                   and shipped.fetcher == Fetcher.BROWSER)
        fetcher = (general_fetcher(crawl, source_user_agent=rules.user_agent)
                   if browser else source_fetcher(rules, crawl))
        try:
            # PROMPTLY: the panel is waiting, with no timeout of its own. A long
            # Retry-After is reported instead of waited (`retry_after_s`), and the
            # retries stop at one timeout's budget (`cut_short`).
            read = fetcher.read_robots(shipped.base_url, answer_promptly=True)
        except HostRefused as exc:
            # THE SOURCE'S robots.txt REDIRECTS INTO A REFUSED HOST: said as the probe
            # says it, naming the host he can act on, rather than a bare 500.
            raise HTTPException(
                status_code=400,
                detail=f"{exc} {canonical_host(shipped.base_url)} redirects to it.")
        finally:
            fetcher.close()

        report = inspect(shipped.base_url, read.text, user_agent=agent,
                         unreadable=read.unreadable,
                         unreachable=read.unreachable and not browser)
        choice = rules.robots
        custom = None
        if choice is RobotsChoice.CUSTOM and rules.robots_custom:
            custom = RobotsCustom(**rules.robots_custom)
        # Shown as "what would happen on a disallowed path", because that is the
        # only case where the three choices differ at all.
        if browser:
            outcome = {"may_fetch": True, "delay_s": None,
                       "reason": f"{source_key} is crawled by a real browser, which "
                                 "reads no robots.txt: no rule of this file, and no "
                                 "pause, applies to its crawl"}
        else:
            try:
                verdict = decide(report, choice, custom=custom,
                                 tool_default_obeys=obeys_by_default,
                                 honour_site_delay=honours_delay, url_disallowed=True)
                outcome = {"may_fetch": verdict.may_fetch,
                           "delay_s": verdict.delay_s, "reason": verdict.reason}
            except ValueError as exc:
                outcome = {"may_fetch": None, "delay_s": None, "error": str(exc)}
        said = [report.summary()]
        if read.retry_after_s is not None:
            said.append(f"The site asked to be retried after {read.retry_after_s:g}s; "
                        "the crawl waits that long and retries before this answer "
                        "is final.")
        if read.cut_short:
            said.append("This check stopped retrying at its time limit; the crawl "
                        "keeps retrying before this answer is final.")
        if browser:
            said.append(outcome["reason"] + ".")

        return {
            "source_key": source_key,
            "host": report.host,
            "found": report.found,
            "unreadable": report.unreadable,
            # TRUE MEANS THE CRAWL PAUSES on this site (a 5xx or no answer, ES-2);
            # `on_a_disallowed_path.reason` says so in words.
            "unreachable": report.unreachable,
            # WHICH FILE was read: a source whose crawl touches a second host has
            # that host's robots.txt read by the crawl, not by this route.
            "robots_url": read.url,
            # The site asked to be retried after this many seconds -- longer than
            # this route waits. The crawl waits it and retries before deciding.
            "retry_after_s": read.retry_after_s,
            # The retries ran out of this route's time budget before their attempts;
            # the crawl would have kept going.
            "cut_short": read.cut_short,
            # FALSE for a browser source: its crawl reads no robots.txt.
            "crawl_reads_robots": not browser,
            "names_us": report.names_us,
            "user_agent": agent,
            # NULL FOR A BROWSER SOURCE: its crawl applies no Crawl-delay, so a
            # number here would be a pace the crawl never keeps.
            "crawl_delay_s": None if browser else report.crawl_delay_s,
            "would_block_everything": (report.obeying_would_block_everything
                                       and not browser),
            "summary": " ".join(said),
            "rules": [{"kind": r.kind, "value": r.value, "agent": r.agent}
                      for r in report.rules],
            "choice": str(choice),
            "custom": rules.robots_custom,
            "tool_default_obeys": obeys_by_default,
            "on_a_disallowed_path": outcome,
        }

    @app.post("/api/sources/{source_key}/edit")
    def api_edit_source(source_key: str, body: dict):
        """Replace one source's manifest block.

        Every field may change EXCEPT source_key, refused here with the reason:
        the warehouse joins on it, so changing it in the manifest alone orphans
        the data rather than renaming it. /rename does both together.

        A cost the owner should be told rather than discover: comments written
        INSIDE this source's block do not survive an edit. An edit can add or
        remove any field, so there is no single line to rewrite the way the
        active flip has — the block is replaced whole. Comments elsewhere in the
        manifest are untouched.
        """
        if source_key not in {s.source_key for s in app.state.manifest.sources}:
            raise HTTPException(status_code=404, detail=f"unknown source {source_key!r}")
        # HIS PER-SOURCE CHOICES ARE NOT MANIFEST FIELDS ANY MORE (#1584). Refused here,
        # by name, rather than routed: a request that wrote some fields to the file and
        # others to the warehouse would succeed halfway when either refused, and two
        # writers for one field is how the copies drifted. They have one route.
        theirs = sorted(set(body or {}) & set(source_settings.FIELDS))
        if theirs:
            raise HTTPException(
                status_code=400,
                detail=f"{', '.join(theirs)} are your per-source choices and are saved "
                       f"in the warehouse: send them to POST /api/sources/{source_key}"
                       "/rules")
        current = json.loads(app.state.manifest.get(source_key).model_dump_json())
        # MERGE, never rebuild: an edit that named two fields would otherwise
        # drop every field it did not mention, which is a wipe wearing the word
        # "edit". Only what the form actually sends changes.
        form = {**current, **{k: v for k, v in (body or {}).items() if v is not None}}
        form.setdefault("source_key", source_key)
        if str(form.get("source_key")) != source_key:
            raise HTTPException(
                status_code=400,
                detail="use /rename to change a source_key: the warehouse joins "
                       "on it, so editing it here would orphan the rows")
        try:
            entry = _entry_from_form(form)
            update_source(source_key, entry, app.state.manifest_path)
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:  # pydantic refusals reach the panel as a message
            raise HTTPException(status_code=400, detail=str(exc))
        app.state.manifest = load_manifest(app.state.manifest_path)
        _follow_the_manifest()
        return {"ok": True, "source_key": source_key}

    @app.post("/api/sources/{source_key}/rename")
    def api_rename_source(source_key: str, body: dict):
        """Rename a source AND move every row that joins on it, together.

        source_key appears in nine tables. Renaming the manifest alone would
        leave it describing a shop the warehouse has never heard of while the
        products sat under a name nothing points at — so the rows move first, in
        one transaction, all of them or none.
        """
        new_key = str((body or {}).get("source_key") or "").strip()
        if not new_key:
            raise HTTPException(status_code=400, detail="a new source_key is required")
        known = {s.source_key for s in app.state.manifest.sources}
        if source_key not in known:
            raise HTTPException(status_code=404, detail=f"unknown source {source_key!r}")
        if new_key in known:
            raise HTTPException(status_code=409,
                                detail=f"{new_key!r} already names another source")

        entry = app.state.manifest.get(source_key)
        renamed = entry.model_copy(update={"source_key": new_key})
        # The write lock, like every other route that changes the warehouse: a
        # rename racing an ingest would leave rows arriving under the old name
        # while the transaction moved the rest.
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                moved = rename_source(conn, source_key, new_key)
            except SourceKeyInUse as exc:
                raise HTTPException(status_code=409, detail=str(exc))
            except KeyError:
                moved = {}      # never crawled: nothing to move, the name is free
            finally:
                conn.close()
        # The manifest moves only AFTER the rows did. A manifest renamed while
        # the data failed to move is precisely the orphaning this prevents.
        try:
            remove_source(source_key, app.state.manifest_path)
            add_source(renamed, app.state.manifest_path)
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail=f"the rows moved to {new_key!r} but the manifest did not: "
                       f"{exc}. The warehouse is consistent; fix the manifest.")
        app.state.manifest = load_manifest(app.state.manifest_path)
        _follow_the_manifest()
        return {"ok": True, "source_key": new_key, "moved": moved}

    @app.delete("/api/sources/{source_key}")
    def api_remove_source(source_key: str):
        """Take a source off the crawl list. Its DATA is untouched.

        The owner's ruling: stopping a source and erasing its data are two
        separate actions with two clear outcomes, so neither can be mistaken for
        the other. This is the first. The rows, the price history and the crawl
        audit trail all survive — they are evidence of what a shop published,
        and removing the entry is not a claim that none of it happened.
        """
        if not remove_source(source_key, app.state.manifest_path):
            raise HTTPException(status_code=404, detail=f"unknown source {source_key!r}")
        app.state.manifest = load_manifest(app.state.manifest_path)
        _follow_the_manifest()
        return {"ok": True, "source_key": source_key, "data_kept": True}

    @app.post("/api/sources/{source_key}/wipe")
    def api_wipe_source(source_key: str, body: dict | None = None):
        """Erase every row this source ever ingested. The ENTRY survives.

        The second of the owner's two actions. A backup is taken first,
        unconditionally — the CLI has done that since wipe-source existed, and a
        button is not a reason to be braver than a command line.

        Registration and crawl audit history are kept, matching wipe-source
        exactly: a button must not quietly mean something different from the
        command that does the same job.
        """
        # THE MANIFEST'S OWN KEY GOES ON, never the request's: it names a backup file.
        source = next((s for s in app.state.manifest.sources
                       if s.source_key == source_key), None)
        if source is None:
            raise HTTPException(status_code=404, detail=f"unknown source {source_key!r}")
        if not bool((body or {}).get("confirm")):
            raise HTTPException(
                status_code=400,
                detail="this erases every row this source ever ingested; send "
                       "confirm=true to proceed (a backup is taken first)")
        # NO separate backup call: wipe_source takes one itself, unconditionally,
        # and says why in its own docstring ("a wipe that cannot be undone is not
        # a dev tool, it is a trap"). Taking a second would make the guarantee
        # look like the caller's to remember.
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                result = wipe_source(conn, app.state.db_path, source.source_key)
                conn.commit()
            finally:
                conn.close()
        return {"ok": True, "source_key": source_key,
                "detail": getattr(result, "detail", "") or str(result),
                "entry_kept": True}

    # ---- schedules (spec 26: the LOCAL RUNTIME schedules, not the browser) --

    @app.get("/api/schedules")
    def api_schedules():
        conn = read_conn()
        try:
            return {
                "schedules": list_schedules(conn),
                # Stated plainly in the API itself so no UI can imply otherwise.
                "note": ("Schedules run only while the ScrapeX engine is running. "
                         "Nothing can wake a sleeping or powered-off machine; a slot "
                         "missed while it was off follows the missed-run policy."),
            }
        finally:
            conn.close()

    @app.post("/api/schedules/{source_key}")
    def api_set_schedule(source_key: str, body: dict):
        """Save one source's schedule and, when `active` is sent, its Active switch.

        THE SWITCH ON THE SCHEDULES ROW (#1596, D1 option 2): `active` is still
        `source_setting.active`, checked by `source_settings.save` -- so a TBD-probe
        source is refused with the manifest's sentence -- and written in the SAME
        transaction as the schedule, which is then always `enabled` (migration 0024
        folded every `enabled = 0` into `active = 0`). The answer carries the effective
        `active`, because `next_run_at` is armed either way and only that says the slot
        will not fire. Without `active` the route saves as it did before.
        """
        body = body or {}
        try:
            entry = app.state.manifest.get(source_key)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown source_key {source_key!r}")
        active = body.get("active")
        if "active" in body and type(active) is not bool:
            raise HTTPException(status_code=400,
                                detail=f"active must be true or false, not {active!r}")
        frequency = body.get("frequency", ScheduleFrequency.MANUAL.value)
        if frequency not in {f.value for f in ScheduleFrequency}:
            raise HTTPException(status_code=400, detail="frequency must be "
                                f"{[f.value for f in ScheduleFrequency]}")
        tz_name = body.get("timezone", "UTC")
        if not zone_exists(tz_name):
            # Saving would silently mean UTC and 09:00 would fire at a
            # different hour, unexplained forever. Refuse with the name.
            raise HTTPException(status_code=400,
                                detail=f"unknown timezone {tz_name!r} — use an "
                                       "IANA name like Africa/Cairo")

        def write(c):
            if active is not None:
                _store_choices(c, source_key, entry, {"active": active})
            saved = upsert_schedule(
                c, source_key, frequency=frequency,
                run_at=body.get("run_at", "09:00"), tz_name=body.get("timezone", "UTC"),
                weekday=body.get("weekday"), run_mode=body.get("run_mode", RunMode.UPDATE.value),
                missed_run_policy=body.get("missed_run_policy",
                                           MissedRunPolicy.RUN_WHEN_AVAILABLE.value),
                overlap_policy=body.get("overlap_policy", OverlapPolicy.QUEUE.value),
                enabled=True if active is not None else bool(body.get("enabled", True)))
            if active is not None:
                reconcile_active(c, app.state.manifest)
            saved["active"] = source_settings.effective(c, source_key, entry).active
            return saved

        try:
            return _write(write)
        except source_settings.SourceSettingError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    # ---- columns + saved views (spec 22: hiding is never deleting) ----------

    def _write(fn):
        """Run a short write under the process lock, then commit.

        A crawl in progress holds that lock, which is normal contention rather
        than a server fault — so it becomes a retryable 409, never an opaque 500.
        """
        try:
            with dbmod.write_lock(app.state.db_path):
                conn = read_conn()
                try:
                    result = fn(conn)
                    conn.commit()
                    return result
                finally:
                    conn.close()
        except dbmod.DbLockedError:
            raise HTTPException(
                status_code=409,
                detail="a crawl is currently writing to the database — try again shortly")

    def _general_write(fn):
        if app.state.general_database is None:
            return _write(fn)
        try:
            return app.state.general_database.write(fn)
        except dbmod.DbLockedError:
            raise HTTPException(
                status_code=409,
                detail="the General database is busy — try again shortly",
            )

    # The namespaced route is authoritative. The old catalogue path stays as a
    # compatibility alias during G2's rebase and writes to the same General DB.
    app.include_router(create_catalog_router(
        general_read_conn, _general_write, prefix="/api/general/catalog"
    ))
    app.include_router(create_catalog_router(
        general_read_conn, _general_write, prefix="/api/catalog"
    ))
    app.include_router(create_extraction_router(general_read_conn, _general_write))
    from ..enrichment.api import create_enrichment_router

    app.include_router(create_enrichment_router(general_read_conn, _general_write))

    def _dataset_seed(source_key: str) -> list[str] | None:
        """A DATASET's own field keys in its schema's order, or None for a price source.

        The catalogue is asked FIRST, for the reason `/api/table` asks it first:
        a dataset key is lower-case with underscores and a source key is
        upper-case, so the two cannot collide, and the cheaper table costs
        nothing when it misses. ONE answer for the chooser's read and for the
        POST that registers what the chooser showed (#1192).
        """
        general = general_read_conn()
        try:
            resolved = extract_service.dataset_schema_fields(general, source_key)
        finally:
            general.close()
        return None if resolved is None else [row["field_key"] for row in resolved[1]]

    def _dataset_fields(source_key: str, keys: list[str]):
        """Choose-Columns for a DATASET: its own fields, and only its own.

        Two rules, and each answers a defect measured on 2026-08-22.

        SEEDED FROM THE SCHEMA, never from `browse_columns()`. The dataset's
        `field_definition` rows are what it actually publishes, so the panel can
        only offer columns the directory has.

        AND LISTED BY INTERSECTION, because `ensure_fields` is additive and the
        eleven price-path rows already written against `contractors` cannot be
        un-written by seeding correctly — they would simply be joined by the 28
        real ones. Filtering here makes them inert without deleting anything:
        `COMPATIBILITY.md` puts a destructive migration behind a review gate that
        is HIS, and old data is never rewritten just to make the model look
        clean. The rows stay on disk; the panel stops believing them.
        """
        conn = read_conn()
        try:
            # READ, NOT REGISTERED (#1192): the POST registers these same keys,
            # in this same order, when he first changes one.
            wanted = set(keys)
            return {"source_key": source_key,
                    "fields": [field for field in fields_as_seeded(conn, source_key, keys)
                               if field["field_key"] in wanted],
                    "views": list_views(conn, source_key),
                    "order_source": ("yours" if arranged(conn, source_key)
                                     else "agreed")}
        finally:
            conn.close()

    @app.get("/api/fields/{source_key}")
    def api_fields(source_key: str):
        # A GENERIC DATASET IS A TABLE LIKE ANY OTHER TABLE, and the catalogue is
        # asked FIRST for exactly the reason `/api/table` asks it first: a
        # dataset key is lower-case with underscores and a source key is
        # upper-case, so the two sets cannot collide, and the cheaper table costs
        # nothing when it misses.
        #
        # WITHOUT THIS BRANCH THIS ENDPOINT LIED, and it wrote its lie down.
        # Falling through to the price path asked `column_presence` — "which
        # BROWSE columns does this source populate" — about a contractor
        # directory, and `ensure_fields` is additive by design, so merely
        # opening Choose-Columns on the muqawil table registered ELEVEN
        # price-path keys against `contractors`: display_method, price,
        # minimum_quantity, quantity_increment, stock_quantity, tax,
        # category_leaf, category_leaf_ar, price_changed_on, last_confirmed_on,
        # curation. Measured in the live warehouse 2026-08-22 — all eleven are
        # there, and not one of the directory's own 28 fields was.
        dataset_keys = _dataset_seed(source_key)
        if dataset_keys is not None:
            return _dataset_fields(source_key, dataset_keys)

        conn = read_conn()
        try:
            # Seeded from THIS SOURCE's present columns, the same way the page
            # does it. It used to seed from export_source_table's constant
            # header, so merely opening the panel registered columns the source
            # does not publish — and they then showed up in the manage list
            # forever, because ensure_fields is additive by design.
            #
            # AND NOW NOT REGISTERED AT ALL (#1192). Opening the chooser
            # committed these rows without the write lock; the POST that first
            # changes a column registers the same `column_seed`, in the same
            # agreed order, so the list he saw is the list that is written.
            #
            # EVERY REGISTERED COLUMN, the export's own included: the panel's Columns
            # list reads this route too, and a publish registers what it wrote so he
            # can hide it there. Choose Columns lists only what the table draws
            # (design/grid.js), which is the screen's question, not this route's.
            seed = column_seed(column_presence(conn, source_key))
            return {"source_key": source_key,
                    "fields": with_card_columns(conn, source_key,
                                                fields_as_seeded(conn, source_key, seed)),
                    "views": list_views(conn, source_key),
                    # Whose order this is. The panel says it out loud, because an
                    # owner who arranged his columns should never have to wonder
                    # whether an update replaced them.
                    "order_source": "yours" if arranged(conn, source_key) else "agreed"}
        finally:
            conn.close()

    @app.get("/api/promotable/{source_key}")
    def api_promotable(source_key: str):
        """Every detail this source publishes that COULD be a column.

        The owner asked whether the exported tables are not already assembled
        from the system's own tables. They are: madar's export is 56 declared
        columns plus 64 pivoted straight out of the details table. What he could
        not do was CHOOSE — an attribute rose only where the shop published it
        as a facet, so sika, whose shop publishes none, got none of its 18.
        """
        conn = read_conn()
        try:
            return {"source_key": source_key,
                    "attributes": promotable_attributes(conn, source_key)}
        finally:
            conn.close()

    @app.post("/api/promotable/{source_key}")
    def api_promote(source_key: str, body: dict):
        """Promote a detail to a column, or send it back. Reversible: the row
        IS the promotion, so demoting deletes it and nothing has to remember a
        previous shape."""
        body = body or {}
        code = str(body.get("attribute_code") or "").strip()
        if not code:
            raise HTTPException(status_code=422, detail="attribute_code is required")
        promote = bool(body.get("promote", True))

        def apply(conn):
            set_promotion(conn, source_key, code, promote)
            return {"attribute_code": code, "promoted": promote,
                    "attributes": promotable_attributes(conn, source_key)}
        return _write(apply)

    @app.post("/api/fields/{source_key}")
    def api_update_fields(source_key: str, body: dict):
        """Rename / hide / reorder / reset — all reversible, none destructive."""
        body = body or {}
        # Asked before the write lock is taken: it reads the catalogue, and a
        # read has no business inside the one writer's window.
        dataset_keys = _dataset_seed(source_key)
        def apply(conn):
            # ONE OF THE TWO WRITES THAT REGISTER COLUMNS, both under the write
            # lock; the other is a publish (`publish.workbook_tables(register=
            # True)`), and `reports.column_seed` is what both register first.
            # Opening the page or the chooser no longer registers anything
            # (#1192); they read `fields_as_seeded` instead. So this registers
            # exactly the list they showed, in the order they showed it, before
            # changing one column of it — otherwise the first column he hid
            # would be written first and jump to the top of his list.
            #
            # A DATASET REGISTERS ITS OWN SCHEMA. This used to take the price
            # path for every key, and `column_presence` answers the eleven
            # ungated price keys for a key it does not know — so hiding one
            # contractor column also wrote `price`, `tax` and nine more against
            # the directory.
            #
            # A PRICE SOURCE is presence-gated, like the reads, and for the same
            # reason: seeding every BROWSE_COLUMNS key registered columns the
            # source does not publish (Category L1-L4 on a flat-label shop), and
            # they then sat in the manage list forever. The one key the caller
            # is touching is included even when absent, so hiding a column that
            # just lost its data still works.
            if dataset_keys is not None:
                wanted = dataset_keys
            else:
                wanted = column_seed(column_presence(conn, source_key),
                                      touching=body.get("field_key"))
            ensure_fields(conn, source_key, wanted)
            if "reset" in body:
                reset_view(conn, source_key)
            if "display_name" in body:
                if not set_display_name(conn, source_key, body.get("field_key", ""),
                                        body["display_name"]):
                    raise KeyError(body.get("field_key"))
            # A CARD COLUMN IS A PRICE TABLE'S (#1828). A dataset's field can share
            # its name, and the card rule hid nothing there: the POST answered
            # hidden and stored nothing (#2140's merge gate).
            if "hidden" in body:
                if not set_visibility(conn, source_key, body.get("field_key", ""),
                                      bool(body["hidden"]),
                                      price_table=dataset_keys is None):
                    raise KeyError(body.get("field_key"))
            if "order" in body:
                reorder(conn, source_key, list(body["order"]))
            listed = list_fields(conn, source_key)
            if dataset_keys is not None:
                return listed
            return with_card_columns(conn, source_key, listed)
        try:
            return {"source_key": source_key, "fields": _write(apply)}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"unknown field {exc.args[0]!r}")

    @app.post("/api/views/{source_key}")
    def api_save_view(source_key: str, body: dict):
        name = (body or {}).get("view_name", "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="view_name is required")
        view_id = _write(lambda c: save_view(c, source_key, name, (body or {}).get("config", {})))
        return {"saved_view_id": view_id, "view_name": name}

    @app.delete("/api/views/{saved_view_id}")
    def api_delete_view(saved_view_id: int):
        if not _write(lambda c: delete_view(c, saved_view_id)):
            raise HTTPException(status_code=404, detail=f"unknown view {saved_view_id}")
        return {"saved_view_id": saved_view_id, "deleted": True}

    # ---- review queue (spec 14: the human gate — nothing auto-approves) -----

    @app.get("/api/review")
    def api_review(source_key: str | None = None, limit: int = 50):
        conn = read_conn()
        try:
            return {"pending": pending_reviews(conn, source_key, limit=limit)}
        finally:
            conn.close()

    @app.post("/api/review/suggest")
    def api_review_suggest(body: dict):
        source_key = (body or {}).get("source_key")
        if not source_key:
            raise HTTPException(status_code=400, detail="source_key is required")
        with dbmod.write_lock(app.state.db_path):
            conn = read_conn()
            try:
                written = suggest_for_source(conn, source_key)
                conn.commit()
            finally:
                conn.close()
        return {"source_key": source_key, "suggested": written}

    @app.post("/api/review/{match_id}")
    def api_review_decide(match_id: int, body: dict):
        decision = (body or {}).get("decision", "")
        if decision not in (Decision.APPROVE, Decision.NEW, Decision.SEPARATE, Decision.LATER):
            raise HTTPException(status_code=400, detail="decision must be "
                                f"{[Decision.APPROVE, Decision.NEW, Decision.SEPARATE, Decision.LATER]}")
        with dbmod.write_lock(app.state.db_path):
            conn = read_conn()
            try:
                result = decide(conn, match_id, decision, (body or {}).get("material_id"))
                conn.commit()
            except KeyError:
                raise HTTPException(status_code=404, detail=f"unknown match {match_id}")
            except ConflictError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
            finally:
                conn.close()
        return result

    @app.post("/api/review/{match_id}/undo")
    def api_review_undo(match_id: int):
        with dbmod.write_lock(app.state.db_path):
            conn = read_conn()
            try:
                undone = undo_decision(conn, match_id)
                conn.commit()
            finally:
                conn.close()
        if not undone:
            raise HTTPException(status_code=409, detail=f"match {match_id} has no active link to undo")
        return {"match_id": match_id, "undone": True}

    # ---- output destinations (spec 9/21/22/23) ------------------------------
    # Every route below reports the destination's REAL state, and every action
    # returns what actually happened rather than an optimistic acknowledgement.

    @app.get("/api/outputs")
    def api_outputs():
        """Real status of every output destination.

        Each entry reports whether it is usable RIGHT NOW and, when it is not,
        exactly what is missing — so the panel can say "needs setup" with a
        reason instead of offering a destination that will fail at write time.
        """
        conn = read_conn()
        try:
            destinations = all_destinations(conn)
        finally:
            conn.close()
        # `detail` stays populated for older panel builds that render it.
        return {"outputs": [{**d, "detail": d.get("detail") or d.get("blocker", "")}
                            for d in destinations]}

    def _write_conn():
        """A connection for routes that persist settings or run status."""
        return read_conn()

    def _integration(fn, *args, state_after=None, **kwargs):
        """Run one integration action under the write lock, mapping the
        destination's own refusal sentence onto a 400 instead of a traceback."""
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                result = fn(conn, *args, **kwargs)
                conn.commit()
                extra = state_after(conn) if state_after else {}
            except NotConfiguredError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            finally:
                conn.close()
        body = result.as_state() if hasattr(result, "as_state") else result
        return {**body, **extra} if isinstance(body, dict) else body

    @app.get("/api/settings")
    def api_settings():
        conn = read_conn()
        try:
            return {"settings": public_settings(conn)}
        finally:
            conn.close()

    @app.get("/api/appearance")
    def api_appearance():
        conn = read_conn()
        try:
            raw = settings_get(conn, "ui_appearance")
        finally:
            conn.close()
        if not raw:
            return {"appearance": None}
        try:
            return {"appearance": _appearance_value(json.loads(raw))}
        except (json.JSONDecodeError, HTTPException):
            # A stale preference must never keep either interface from opening.
            return {"appearance": None}

    @app.post("/api/appearance")
    def api_save_appearance(body: dict):
        appearance = _appearance_value(body)
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                save_settings(conn, {
                    "ui_appearance": json.dumps(
                        appearance, separators=(",", ":"), sort_keys=True,
                    ),
                })
                conn.commit()
            finally:
                conn.close()
        return {"appearance": appearance}

    # The display time zone travels the same road as the appearance, for the
    # same reason (spec 33 §6.9): one preference, read and written by both the
    # side panel and this web page, so the two can never disagree about what
    # time it is. Nothing here converts or writes a timestamp — the value is a
    # zone name and the conversion happens in the browser, on the way to the
    # screen.
    @app.get("/api/timezone")
    def api_time_zone():
        conn = read_conn()
        try:
            raw = settings_get(conn, "ui_time_zone")
        finally:
            conn.close()
        if not raw:
            return {"timezone": None}
        try:
            return {"timezone": _time_zone_value(json.loads(raw))}
        except (json.JSONDecodeError, HTTPException):
            # A stale or since-removed zone must never keep either interface
            # from opening; the browser's own fallback chain takes over.
            return {"timezone": None}

    @app.post("/api/timezone")
    def api_save_time_zone(body: dict):
        timezone_value = _time_zone_value(body)
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                save_settings(conn, {
                    "ui_time_zone": json.dumps(
                        timezone_value, separators=(",", ":"), sort_keys=True,
                    ),
                })
                conn.commit()
            finally:
                conn.close()
        return {"timezone": timezone_value}

    @app.post("/api/settings")
    def api_save_settings(body: dict):
        body = _google_finance_setting_values(body)
        try:
            with dbmod.write_lock(app.state.db_path):
                conn = _write_conn()
                try:
                    changed = save_settings(conn, body or {})
                    conn.commit()
                    current = public_settings(conn)
                finally:
                    conn.close()
        except UnknownSettingError as exc:
            raise HTTPException(status_code=400, detail=f"unknown setting {exc}")
        return {"changed": changed, "settings": current}

    @app.get("/api/rates/google-finance")
    def api_google_finance_status():
        conn = read_conn()
        try:
            return google_finance_status(conn)
        finally:
            conn.close()

    @app.post("/api/rates/google-finance/refresh")
    def api_refresh_google_finance():
        """Owner-requested refresh, independent of automatic cadence."""
        try:
            with dbmod.write_lock(app.state.db_path):
                conn = _write_conn()
                fetcher = None
                try:
                    wanted = rates.currencies_in_use(conn)
                    if not wanted:
                        status = google_finance_status(conn)
                        return {
                            "ok": True, "updated": 0, "warnings": [],
                            "detail": "No non-USD currencies are in use yet.",
                            **status,
                        }
                    # NAMED, not `HttpFetcher(**crawl_settings(conn))`. The
                    # splat tied this call to crawl_settings' exact key set,
                    # which nothing enforced, and it hid a live defect: it
                    # passed `user_agent=""` — the shipped default, since the
                    # owner has typed none — straight into the client, so every
                    # rate refresh went out with an EMPTY User-Agent header
                    # while every crawl sent a real one. `resolve_user_agent`
                    # is the same chain the crawl uses, and naming the rest
                    # means the next key added to crawl_settings lands here as
                    # nothing at all rather than as a TypeError.
                    crawl = crawl_settings(conn)
                    fetcher = HttpFetcher(
                        user_agent=resolve_user_agent(None, crawl),
                        # Same rule as the crawl: the panel's hints ride only
                        # with the panel's own agent.
                        client_hints=("" if crawl.get("user_agent")
                                      else crawl.get("client_hints", "")),
                        min_interval_s=crawl["min_interval_s"],
                        timeout_s=crawl["timeout_s"],
                        honour_crawl_delay=crawl["honour_crawl_delay"],
                        obey_disallow=crawl["obey_disallow"],
                    )
                    batch = rates.refresh_now(conn, fetcher)
                    status = google_finance_status(conn)
                finally:
                    if fetcher is not None:
                        fetcher.close()
                    conn.close()
        except CrawlBlocked as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        updated = len(batch.rates)
        detail = f"Updated {updated} of {len(wanted)} currencies."
        return {
            "ok": True, "updated": updated, "warnings": batch.warnings,
            "detail": detail, **status,
        }

    @app.get("/api/outputs/excel")
    def api_excel_status():
        conn = read_conn()
        try:
            return excel_status(conn)
        finally:
            conn.close()

    @app.post("/api/outputs/excel/export")
    def api_excel_export(body: dict):
        keys = _source_keys(body)
        return _integration(excel_export, keys, state_after=excel_status)

    @app.get("/api/outputs/apps-script")
    def api_apps_script_status():
        conn = read_conn()
        try:
            return apps_script_status(conn)
        finally:
            conn.close()

    @app.get("/api/outputs/apps-script/script")
    def api_apps_script_source():
        """The script to paste into the sheet (spec 22: Copy Script)."""
        text = apps_script_script_text()
        if not text:
            raise HTTPException(status_code=404, detail="the Apps Script source is not bundled")
        return {"script": text}

    @app.post("/api/outputs/apps-script/test")
    def api_apps_script_test():
        return _integration(apps_script_test, state_after=apps_script_status)

    @app.post("/api/outputs/apps-script/send")
    def api_apps_script_send(body: dict):
        keys = _source_keys(body)
        return _integration(apps_script_send, keys[0], state_after=apps_script_status)

    @app.post("/api/outputs/apps-script/token")
    def api_apps_script_token():
        """Mint a new shared token and show it ONCE, for pasting into the script."""
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                token = rotate_funnel_token(conn)
                conn.commit()
            finally:
                conn.close()
        return {"token": token, "shown_once": True,
                # The name must match the property StagingAppScript.txt reads:
                # naming it anything else makes every send fail "unauthorized".
                "next_step": "Paste this into the Apps Script property FUNNEL_TOKEN "
                             "(Project Settings -> Script Properties). It takes effect "
                             "at once — no redeploy needed. The old token stops working "
                             "immediately."}

    # The four /api/outputs/google/* routes were here until 2026-08-11, together
    # with app.state.google_connect and the background thread that ran a desktop
    # OAuth flow on this machine. They are gone because the owner ruled that the
    # engine fetches and saves locally while the extension owns every Google
    # operation: the panel already holds a token from chrome.identity, and a
    # second sign-in on the engine meant one owner signing in twice, a
    # client_secret.json they had to create, and the SENSITIVE `spreadsheets`
    # scope — which Google's own Sheets documentation says drive.file replaces.
    #
    # See extension/drive.js and extension/sheets.js.

    # ---- storage and retention (spec 17/18/25) -----------------------------
    # Everything that can rewrite the warehouse lives here and nowhere else, so
    # a destructive control is never one stray click away inside a data screen.

    def _storage_action(run):
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                result = run(conn)
                conn.commit()
            except StorageRefused as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            finally:
                conn.close()
        return result.as_state()

    def _log_cutoff(conn) -> str:
        """The date before which job logs and change events may be removed.

        Driven by the Logs and diagnostics setting, because that is what the
        owner set it for — and because a diagnostic window has nothing to do
        with how long price history is kept.
        """
        from datetime import date, timedelta

        try:
            days = max(1, int(settings_get(conn, "log_retention_days")))
        except (TypeError, ValueError):
            days = 30
        return (date.fromisoformat(_today()) - timedelta(days=days)).isoformat()

    def _offers_with_history(conn, source_key: str) -> list[dict]:
        """Offers whose timeline has more than one period — the ones with a story.

        Bounded like every other read. An offer whose price has never moved has
        nothing to show on a CHANGES page, and listing it would bury the ones
        that do.
        """
        return [dict(r) for r in conn.execute(
            "SELECT so.offer_id, sp.product_name_ar AS source_name, so.country_code_alpha2, "
            "       COUNT(pp.price_period_id) AS periods, "
            "       MAX(pp.last_confirmed_at) AS last_confirmed "
            "FROM price_period pp "
            "JOIN source_offer so ON so.offer_id = pp.offer_id "
            "JOIN source_variant sv ON sv.source_variant_id = so.source_variant_id "
            "JOIN source_product sp ON sp.source_product_id = sv.source_product_id "
            "JOIN source_site ss ON ss.source_id = sp.source_id "
            "WHERE ss.source_key = ? AND so.status = 'active' GROUP BY so.offer_id "
            "HAVING COUNT(pp.price_period_id) > 1 "
            "ORDER BY periods DESC, sp.product_name_ar LIMIT 50", (source_key,))]

    def _engine_rows() -> list[dict]:
        """Every connector family, with whether it is actually built.

        Read from the registry rather than a list in a template, so a family that
        lands tomorrow appears here without anyone remembering to add it.
        """
        used: dict[str, int] = {}
        for entry in app.state.manifest.sources:
            used[entry.family.value] = used.get(entry.family.value, 0) + 1
        return [{"name": family.value, "implemented": family in _BUILDERS,
                 "sources": used.get(family.value, 0)}
                for family in ConnectorFamily]

    def _about(conn) -> dict:
        from .. import __version__
        from ..contract import CONTRACT_VERSION
        from ..version import LATEST_SOURCE, MINIMUM_EXTENSION_VERSION, UPDATE_INSTRUCTIONS, VERSION

        worker = worker_health(conn)
        return {
            "version": __version__,
            # DISPLAY, never a control (the owner's standing rule, and
            # tests/test_settings_live_in_the_extension.py enforces it). The web
            # page cannot know which extension is installed in a browser it does
            # not run in, so it shows what the engine ships with and what it
            # requires, each named for the side it belongs to, and leaves the
            # installed-versus-required verdict to the panel that can see both.
            "extension_version": VERSION,
            "extension_version_source": LATEST_SOURCE,
            "minimum_extension_version": MINIMUM_EXTENSION_VERSION,
            "update_instructions": UPDATE_INSTRUCTIONS,
            "contract_version": CONTRACT_VERSION,
            "schema_version": dbmod.schema_version(conn),
            # THE SAME VERDICT /api/health PUBLISHES, from the `worker` dict
            # already computed above. It used to call worker_is_alive(), which
            # reads ONLY the runtime heartbeat — the single-heartbeat answer
            # worker_health() was written to supersede. So the Settings page
            # this feeds declared "Not running", and advised the owner to check
            # whether the engine had started at all, WHILE it was crawling. The
            # panel read the corrected one and was right; the engine's own page
            # read the old one and was wrong, which is the worse way round.
            "worker_alive": worker.get("alive") is True,
            # Says WHY when the answer is no, instead of leaving the owner
            # to infer it from a port that answers regardless.
            "worker": worker,
            # The agent a crawl WOULD use, resolved here rather than rebuilt in
            # the template. The page used to render
            # `crawl_user_agent.value or default_user_agent`, a third copy of
            # the chain that knew nothing of the panel's reported browser and
            # so would have displayed an agent no crawl uses.
            "effective_user_agent": resolve_user_agent(None, crawl_settings(conn)),
            "db_path": str(app.state.db_path),
            "log_entries": conn.execute(
                "SELECT COUNT(*) FROM job_log_entry").fetchone()[0],
        }

    def _policy_digest() -> str:
        conn = read_conn()
        try:
            return retention.policy_digest(retention.get_policies(conn))
        finally:
            conn.close()

    def _retention_view(conn) -> dict:
        policies = retention.get_policies(conn)
        # Diagnostics have their OWN window. Inheriting the price-history one
        # meant the default (ten years) offered to prune logs older than 2016 —
        # arithmetically right, and read by anyone as a bug.
        prune_before = _log_cutoff(conn)
        return {
            "policies": [
                {"source_key": p.source_key, "detail_days": p.detail_days,
                 "older_than_action": p.older_than_action, "excluded": p.excluded,
                 "action_label": retention.ACTIONS[p.older_than_action]}
                for p in sorted(policies.values(), key=lambda p: p.source_key)],
            "actions": retention.ACTIONS,
            "sources": retention.sources_with_data(conn),
            "protected": retention.protected_reasons(conn),
            "prunable": retention.prunable_counts(conn, prune_before),
            "prune_before": prune_before,
            "pins": retention.list_pins(conn, limit=50),
            "digest": retention.policy_digest(policies),
            "last": get_state(conn, "retention_last"),
            # Stated in the API itself, so no screen can imply otherwise.
            "promise": ("ScrapeX never deletes price history. A retention run copies "
                        "what you are keeping into a new database and seals the current "
                        "one beside it. Space is only freed once you delete that sealed "
                        "file yourself."),
            "prune_caveat": ("Change events are safe to remove while the observations "
                             "behind them are still here, because they can be "
                             "recomputed from them. After a summarising compaction they "
                             "cannot — so prune before you compact, not after."),
        }

    @app.get("/api/storage")
    def api_storage():
        conn = read_conn()
        try:
            return storage_status(conn, app.state.db_path)
        finally:
            conn.close()

    def _counted(path: Path | str) -> dict[str, int]:
        """Row counts, or none at all when SQLite cannot open the file.

        `row_counts` opens the database itself, so on the exact file this check
        exists to catch -- a copy whose header is gone -- it raised
        `sqlite3.DatabaseError` past the three handlers registered at the top of
        this module and the request became a 500. `health` had already produced
        the correct structured verdict two lines above, and it was thrown away;
        downstream the panel took its catch, called the file merely unverified
        and RE-ENABLED Restore on a file that is not a database.

        NOT SWALLOWED. For the file this route checked, the reason is `status`
        and `detail` in this same reply. For the live warehouse counted beside a
        copy, it is that warehouse's own verdict on `GET /api/storage`, which is
        the card the restore dialog opens over. An empty set of counts is the
        honest report of a file there is nothing to count in, and the panel says
        so rather than comparing against it.
        """
        try:
            return storage_row_counts(path)
        except (sqlite3.DatabaseError, OSError):
            return {}

    @app.post("/api/storage/integrity")
    def api_storage_integrity(body: dict | None = None):
        """The WIDE verdict, because somebody asked for it.

        `GET /api/storage` stopped running the corruption scan: it is O(file size) and
        cost 5.68 s of a 5.73 s call on the owner's 2 GB warehouse, against the 5,000 ms
        deadline the panel gives that path -- so the page it draws failed entirely
        instead of being slow. `storage.health`'s docstring carries the measurement.

        POST BECAUSE IT RECORDS WHAT IT FOUND, not because it changes the warehouse. The
        verdict is stored so a page can say WHEN corruption was last looked for; without
        that, a card showing no problems is indistinguishable from a card that never
        asked.

        THE SCAN DOES NOT HOLD THE WRITE LOCK, and that is deliberate rather than
        incidental. `health` opens its own read connection, so a 5.7 s scan taken under
        the lock would stall a running crawl's writes for its whole duration for the
        sake of a status card. The lock is taken for the one small write at the end.

        `backup_path` ASKS THE SAME QUESTION OF A COPY, and it is this route rather
        than a new one because it is the same knowledge: is this file a healthy
        ScrapeX warehouse, and record the answer. A change to what `healthy` means
        has to change both, so they are one thing. Until this existed nothing had
        ever opened a backup to find out -- `0 restore errors` was an assumption,
        and `verifyLatest` only asks Drive whether an object of the right size is
        there.

        THE REPLY ECHOES WHAT IT CHECKED, and that is not decoration. An older
        engine ignores an unknown body field and answers about the LIVE warehouse,
        so a panel that trusted the reply would show a verdict about the wrong
        file -- a silently wrong answer, which is worse than a refusal. `checked`
        lets the caller confirm the engine understood, without a version gate that
        would drift out of step with what the engine can actually do.
        """
        asked = str((body or {}).get("backup_path") or "").strip()
        if not asked:
            verdict = storage_health(app.state.db_path, integrity=True)
            state = dict(verdict)
            state["at"] = utc_now_iso()
            state["checked"] = str(app.state.db_path)
            state["rows"] = _counted(app.state.db_path)
            key = "storage_integrity"
        else:
            # ONLY A BACKUP THIS PRODUCT LISTED, asked first and for the reason
            # `storage.restore` gives at greater length: `backup_path` arrives from
            # the network on a loopback port every page in the browser can reach,
            # and every other check below asks whether the file is a healthy
            # warehouse rather than whether it is one of ours. Both guards derive
            # the permitted set from `list_backups`, so one function decides what a
            # backup is and the rule cannot drift away from the offer.
            #
            # AND IT IS ASKED WITH THE CONFIGURED FOLDER, which is the argument
            # `storage_status` fills the panel's list with. Without it the
            # permitted set is whatever sits beside the warehouse, so every copy
            # the page offered failed this guard the moment the owner moved his
            # backups anywhere else.
            conn = read_conn()
            try:
                where = backup_folder(conn, app.state.db_path)
            finally:
                conn.close()
            try:
                chosen = listed_backup(asked, list_backups(app.state.db_path, where))
            except OSError:
                chosen = None
            if chosen is None:
                raise HTTPException(
                    status_code=400,
                    detail=("ScrapeX checks only a backup it listed for this "
                            "database. Reopen the page to refresh the list, then "
                            "pick the copy again."))
            verdict = storage_health(chosen, integrity=True)
            state = dict(verdict)
            state["at"] = utc_now_iso()
            state["checked"] = str(chosen)
            # BOTH SIDES, because a count on its own says nothing. 17,274 rows is
            # a healthy copy beside 17,300 live and a catastrophe beside 400,000,
            # and only the reader knows which. The comparison is not made here.
            state["rows"] = _counted(chosen)
            state["live_rows"] = _counted(app.state.db_path)
            key = "storage_copy_check"
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                set_settings_state(conn, key, state)
                conn.commit()
            finally:
                conn.close()
        return state

    @app.post("/api/storage/backup")
    def api_storage_backup():
        return _storage_action(lambda conn: backup_now(conn, app.state.db_path))

    # ---- the bundle the panel puts in Drive --------------------------------
    #
    # THE OWNER'S RULING, 2026-08-11: the engine fetches and saves locally, and
    # the extension owns every Google operation. So these two routes are the
    # whole of the engine's part in a Drive backup — it builds the bundle on
    # its own disk and hands over the bytes. It never sees the Google token, and
    # there is deliberately no route here that would accept one.
    #
    # That is not merely tidier. A token lent to this process would be a
    # credential living in a second place, on disk or in memory, for a job the
    # panel can do itself; the ruling removes it rather than protecting it.

    #: Built bundles are named so the newest can be found without keeping any
    #: state between the two requests. A build followed by a restart must still
    #: be downloadable, and app.state would not survive one.
    #: The export ceiling, named once. reports.export_source_table defaults to
    #: the same number and extension/sheets.js mirrors it as MAX_EXPORT_ROWS —
    #: three places that must agree, held together by the test beside this.
    EXPORT_ROW_LIMIT = 40_000

    BUNDLE_PREFIX = "scrapex-bundle-"

    #: What a bundle fetched from Drive is called once it lands. NOT
    #: `scrapex-bundle-`: that prefix is what `_newest` serves as THIS engine's
    #: own archive and what `_prune_old_bundles` deletes, so a file downloaded
    #: from Drive wearing it would be uploaded back as a local build and pruned
    #: as one. It still ends `.zip`, which is what `list_bundles` globs, so the
    #: Bundles card lists it and `adopt-bundle` accepts it by name -- and it has
    #: its own retention in `_prune_fetched_bundles`, which is the other half of
    #: that decision.
    RECEIVED_PREFIX = "from-drive-"

    #: The panel pack lifted out of the bundle, named so the files of one backup
    #: share a stamp and sort together.
    PANEL_SUFFIX = "-panel.jsonl.gz"

    #: How many built bundles stay on disk. NOTHING pruned these before
    #: 2026-08-29 and each one is now 372.6 MB, so they accumulated for as long
    #: as the feature has existed. Two, not one: `/api/bundle/archive` serves the
    #: newest, and the predecessor survives so that rebuilding while the previous
    #: upload is still running does not delete the file that upload was named for.
    BUNDLE_KEEP = 2

    #: A staging directory younger than this may belong to a build still running,
    #: so the sweep leaves it alone. `start_engine` (scrapex/native.py) refuses to
    #: spawn a second engine on a held port, so within one port there is never a
    #: second builder -- but an engine started by hand elsewhere would share this
    #: folder, and deleting a live foreign build is worse than the leak it fixes.
    STAGING_ORPHAN_AGE_S = 6 * 3600

    #: Serialises the build. The panel re-enables its button the moment a request
    #: fails, so the 10-second deadline that used to fire mid-build invited a
    #: second click while the first was still packing -- two copies of the
    #: warehouse, two staging trees, and `_newest` free to hand the panel an
    #: archive from one build while it holds the manifest of the other.
    #:
    #: IN-PROCESS ON PURPOSE, and per app rather than per module so tests do not
    #: share one. A build is a thread inside this process; it cannot outlive a
    #: crash, so there is never a survivor to lock against. An on-disk lock would
    #: only add a stale one to clear.
    _bundle_build_lock = threading.Lock()

    #: `%Y%m%d-%H%M%S`, the stamp every file of a backup shares.
    _BUNDLE_STAMP = re.compile(rf"^{re.escape(BUNDLE_PREFIX)}(\d{{8}}-\d{{6}})")

    def _bundle_folder(conn) -> Path:
        return backup_folder(conn, app.state.db_path)

    def _newest(folder: Path, suffix: str) -> Path | None:
        """The newest COMPLETE artefact of its kind, never one being written.

        THE SECOND HALF OF THAT SENTENCE IS THE WHOLE FUNCTION'S JOB, and it did
        not used to be. On 2026-08-30 this returned a `.zip` that a concurrent
        build had created and not yet filled — newest by mtime, zero bytes long —
        and the panel uploaded it to Drive as the owner's backup.

        WHAT ENFORCES IT IS THE NAMING, not a filter here. `bundle.pack` writes
        to `<name>.zip.part` and renames, and `*.zip` does not match `*.zip.part`
        — measured, not assumed. A guard was written here as well and then taken
        out again: it could not fire, and a condition that can never be true
        reads as a hazard that is still live.

        Two properties this relies on, both measured 2026-08-30:
        `Path.replace` is atomic on one filesystem, so this glob sees the name
        either not at all or complete; and it carries the write-completion mtime
        across the rename, so a renamed archive still sorts by when its bytes
        finished rather than by when its name first appeared.
        """
        made = sorted(folder.glob(f"{BUNDLE_PREFIX}*{suffix}"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        return made[0] if made else None

    def _prune_old_bundles(folder: Path, keep: int = BUNDLE_KEEP) -> None:
        """Keep the newest `keep` backups; delete every file of the older ones.

        BY STAMP RATHER THAN BY MTIME, because the files of one backup do not
        share an mtime: `shutil.copy2` gives the panel pack the timestamp of the
        staged file it was copied from, minutes before the archive beside it is
        closed. Pruning each suffix on its own could therefore keep an archive
        from one build and a panel pack from another, and the panel uploads the
        pair as though they described the same warehouse.
        """
        stamps: dict[str, list[Path]] = {}
        for path in folder.glob(f"{BUNDLE_PREFIX}*"):
            found = _BUNDLE_STAMP.match(path.name)
            if path.is_file() and found:
                stamps.setdefault(found.group(1), []).append(path)
        for stamp in sorted(stamps, reverse=True)[keep:]:
            for path in stamps[stamp]:
                try:
                    path.unlink()
                except OSError:
                    # Windows refuses to unlink a file another process holds
                    # open. Housekeeping must never fail a backup that worked.
                    pass

    def _prune_fetched_bundles(folder: Path, keep: int = 1) -> None:
        """Bound the archives fetched FROM Drive, and reap abandoned transfers.

        `_prune_old_bundles` above cannot do this: it groups by the build stamp in
        `scrapex-bundle-<stamp>`, and a fetched archive is named from its digest
        because it must never be served or pruned AS a local build. The naming
        that protects it from that pruner is what left it outside every one --
        so it gets its own rule rather than a share of one that means something
        else.

        KEEP ONE, where a build keeps two: a fetched archive is the most
        replaceable file in the folder, because the copy it came from is still in
        Drive. What is not replaceable is the room it takes on the machine he is
        restoring onto -- 625 MB of it per distinct backup, for ever, until this.
        """
        made = sorted((path for path in folder.glob(f"{RECEIVED_PREFIX}*.zip")
                       if path.is_file()),
                      key=lambda path: path.stat().st_mtime, reverse=True)
        for path in made[keep:]:
            try:
                path.unlink()
            except OSError:
                # Windows refuses to unlink a file another process holds open.
                # Housekeeping must never fail the transfer that just worked.
                pass
        # AND THE TRANSFERS THAT NEVER FINISHED. An engine restarted mid-fetch
        # leaves a `.part` as large as whatever had arrived, and only a later
        # press of that exact digest would ever have removed it.
        cutoff = time.time() - STAGING_ORPHAN_AGE_S
        for path in folder.glob(f"{RECEIVED_PREFIX}*{bundle.PARTIAL_SUFFIX}"):
            try:
                if not path.is_file() or path.stat().st_mtime > cutoff:
                    continue
                path.unlink()
            except OSError:
                pass

    def _land_fetched_bundle(partial: Path, archive: Path, folder: Path,
                             total: int) -> dict:
        """Turn a `.part` already PROVED to be the archive into the archive.

        ONE LANDING, TWO ENTRANCES. A transfer lands here on its last chunk, and
        a `.part` an engine was killed beside lands here on the press that finds
        it at full length -- the same rename, the same retention bound, the same
        four keys. Two copies of it meant `keep=1` was enforced twice and pinned
        once: deleting the prune from the second copy left the whole suite green.

        AND A RENAME IS NOT A WRITE, which is why it is lifted out of the caller's
        `except OSError`. That arm deletes the `.part` and reports that a piece
        could not be written -- correct for the append it was derived for, and
        inverted here: the digest matched one line ago, so this file IS his
        backup, and hashing 625 MB is exactly what wakes a scanner or a sync
        client whose handle makes `replace` raise on Windows. Losing the whole
        transfer to that, on the machine he is restoring onto, and calling it a
        piece that could not be written -- about a press that carried no bytes at
        all. The bytes stay where they are and the next press finishes the job.
        """
        try:
            partial.replace(archive)
        except OSError as exc:
            raise HTTPException(
                status_code=409,
                detail=(f"The backup arrived complete and verified, and could "
                        f"not be renamed into place: {exc}. Every byte is still "
                        f"here as {partial.name} -- press again to finish it."))
        _prune_fetched_bundles(folder)
        return {"received": total, "total": total, "complete": True,
                "name": archive.name, "already_here": False}

    def _sweep_orphan_staging(folder: Path) -> None:
        """Remove staging trees left by a build that never reached its `finally`.

        The rmtree below runs in a `finally`, so an engine killed mid-build skips
        it and leaves the bundle expanded on disk -- a second full copy of the
        warehouse, 1.5 GB on the owner's machine. That is what actually survives
        a crash here; the build itself cannot.
        """
        cutoff = time.time() - STAGING_ORPHAN_AGE_S
        for path in folder.glob(f"{BUNDLE_PREFIX}*"):
            if not path.is_dir() or not _BUNDLE_STAMP.match(path.name):
                continue
            try:
                if path.stat().st_mtime > cutoff:
                    continue
            except OSError:
                continue
            shutil.rmtree(path, ignore_errors=True)

    @app.post("/api/bundle")
    def api_bundle_build():
        """Build a bundle, verify it, pack it, and describe what was made.

        `pack` refuses an unverified bundle, so a reply from this route is a
        promise that what the panel is about to upload reads back correctly.
        The alternative — pack now, check later — is how `latest.json` ends up
        naming an archive nobody can open.

        ONE AT A TIME. This route answers only when the whole job is done -- it
        does not stream, so on the owner's warehouse the panel waits 104 seconds
        for a first byte. Anything that makes him press the button twice used to
        start a second build over the top of the first.
        """
        if not _bundle_build_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail=(
                "a backup is already being built — try again shortly"))
        try:
            return _build_one_bundle()
        finally:
            _bundle_build_lock.release()

    def _build_one_bundle() -> dict:
        conn = read_conn()
        try:
            folder = _bundle_folder(conn)
        finally:
            conn.close()

        # Under the lock, so the only staging trees old enough to match are the
        # ones no build in this process is using.
        _sweep_orphan_staging(folder)
        _prune_fetched_bundles(folder)

        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        staging = folder / f"{BUNDLE_PREFIX}{stamp}"
        archive = folder / f"{BUNDLE_PREFIX}{stamp}.zip"
        light, light_error = None, None
        try:
            report = bundle.build(app.state.db_path, staging)
            if not report.ok:
                raise HTTPException(status_code=400, detail=(
                    "the bundle did not verify, so nothing was packed: "
                    + "; ".join(f"{f.path}: {f.problem}" for f in report.faults[:3])))
            described = bundle.pack(staging, archive)
            # THE PANEL PACK IS LIFTED OUT OF THE BUNDLE BEFORE THE STAGING
            # DIRECTORY GOES, and this is the whole reason this block exists.
            #
            # A browser has DecompressionStream for gzip and no zip reader at
            # all, and this repository ships no npm dependency on purpose. So
            # `panel.jsonl.gz` inside the archive is unreachable to the very
            # reader it was written for: extension/bundleview.js.
            #
            # MEASURED on the owner's warehouse, 2026-08-12: the bundle is
            # 207.9 MB raw and 36.0 MB zipped — the zip earns its 1.8 seconds
            # many times over and is not going anywhere. But panel.jsonl.gz is
            # 4.0 MB and ALREADY gzipped, so copying it out beside the archive
            # costs 11% more upload and removes the need for a zip reader
            # entirely. Compressing it again would be the mistake; carrying it
            # separately is the fix.
            pack_source = staging / bundle.PANEL_PACK
            panel_pack = folder / f"{BUNDLE_PREFIX}{stamp}{PANEL_SUFFIX}"
            if pack_source.is_file():
                # COPIED ASIDE AND RENAMED, for the reason `bundle.pack` is now
                # written the same way: a destination being copied INTO is a
                # file that exists, is newest by mtime, and is the wrong length,
                # and `_newest` would hand it to the panel as this backup's pack.
                # Four megabytes copy fast, but "fast" is not "atomic".
                building = panel_pack.with_name(
                    panel_pack.name + bundle.PARTIAL_SUFFIX)
                try:
                    shutil.copy2(pack_source, building)
                    building.replace(panel_pack)
                except BaseException:
                    building.unlink(missing_ok=True)
                    raise
            # THE LIGHT FILE (#1199), written from the copy inside this very zip and
            # before the staging folder goes, so its parts describe exactly the
            # warehouse.db the archive carries. It never fails the backup: the zip IS
            # the backup, so a light file that could not be written is reported in
            # the reply rather than raised. A table that failed is in its `faults`.
            try:
                light = lightfile.write(
                    staging / "warehouse.db", folder / f"{BUNDLE_PREFIX}{stamp}",
                    price_sources=app.state.manifest.sources)
            except (OSError, sqlite3.Error) as error:
                light_error = f"{type(error).__name__}: {error}"
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        finally:
            # The staging directory is the bundle expanded; once packed it is a
            # second full copy of the warehouse sitting on the owner's disk.
            shutil.rmtree(staging, ignore_errors=True)

        # AFTER the build succeeded, never before: a build that fails must not
        # take the last archive that worked with it.
        _prune_old_bundles(folder)

        return {
            "name": archive.name,
            "bytes": described["bytes"],
            "sha256": described["sha256"],
            "files": described["files"],
            "uncompressed_bytes": described["uncompressed_bytes"],
            "bundle_format": bundle.BUNDLE_FORMAT,
            "engine_version": engine_version.VERSION,
            "created_at": utc_now_iso(),
            "panel_pack": {
                "name": panel_pack.name,
                "bytes": panel_pack.stat().st_size,
                "sha256": bundle.sha256_of(panel_pack),
            } if panel_pack.is_file() else None,
            # The light file's index, or None and the reason it was not written.
            "light": light.index if light is not None else None,
            "light_error": light_error,
        }

    @app.get("/api/bundle/archive")
    def api_bundle_archive():
        """Stream the newest built bundle so the panel can upload it.

        The path is derived here and never taken from the caller: this route
        reads from the backup folder and nowhere else, so no request can ask it
        for a file outside one directory.
        """
        conn = read_conn()
        try:
            folder = _bundle_folder(conn)
        finally:
            conn.close()

        archive = _newest(folder, ".zip")
        if archive is None:
            raise HTTPException(status_code=404, detail=(
                "no bundle has been built yet — POST /api/bundle first"))
        return FileResponse(
            archive, media_type="application/zip", filename=archive.name)

    @app.get("/api/exchange-rates/sheet")
    def api_exchange_rate_sheet(after_id: int = 0, peek: bool = False):
        """The exchange-rate sheet the Finance page writes (#2185, design #2186).

        `history` holds the RATE_KEYs stored after `after_id`, each at its newest reading:
        the panel appends a key T_EXCHANGE_RATES does not hold and rewrites one it does.
        `latest` replaces T_EXCHANGE_RATES_LATEST whole. `last_id` is what the panel sends
        as `after_id` next time; `more` says another piece waits past this one, and
        `pending` counts the rows still to come, this piece's included. `summary` is what
        the card states before and after a write. `peek` answers all of it but the
        history, for the card to draw itself without reading a piece it will not write.
        """
        conn = read_conn()
        try:
            try:
                exchangerates.assert_keys_unique(conn)
                latest = exchangerates.latest_table(conn)
                remaining = exchangerates.pending(conn, after_id)
                history, last_id = ([], after_id) if peek else exchangerates.history_after(
                    conn, after_id, limit=exchangerates.HISTORY_PAGE_ROWS)
                held = exchangerates.summary(conn)
            except exchangerates.DuplicateRateKey as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from None
            except ValueError as exc:  # a negative after_id
                raise HTTPException(status_code=400, detail=str(exc)) from None
        finally:
            conn.close()
        return {
            "title": exchangerates.SHEET_TITLE,
            "header": exchangerates.SHEET_HEADER,
            "history_tab": exchangerates.HISTORY_TAB,
            "latest_tab": exchangerates.LATEST_TAB,
            "latest": latest,
            "history": history,
            "last_id": last_id,
            "more": remaining > exchangerates.HISTORY_PAGE_ROWS,
            "pending": remaining,
            "summary": held,
        }

    @app.get("/api/diesel/sheet")
    def api_diesel_sheet(peek: bool = False):
        """The diesel sheet the service worker writes for the add-in (#2198).

        `rows` is the whole tab, one row per country per price change; the worker
        rewrites the tab only when `digest` differs from the one it last wrote. `peek`
        answers all of it but the rows, which the hourly check asks first, so an unchanged
        sheet costs no 3 MB answer. 409 when a
        stored row cannot be stated truthfully (no alpha-3 key, not per litre, two rows
        for one country and date): nothing is written rather than a wrong row.
        """
        conn = read_conn()
        try:
            try:
                rows = dieselsheet.sheet_rows(conn)
            except dieselsheet.DieselSheetError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from None
        finally:
            conn.close()
        return {
            "title": dieselsheet.SHEET_TITLE,
            "tab": dieselsheet.TAB,
            "header": dieselsheet.SHEET_HEADER,
            "rows": [] if peek else rows,
            "digest": dieselsheet.digest(rows),
            "summary": dieselsheet.summary(rows),
        }

    @app.get("/api/export/{source_key}")
    def api_export_rows(source_key: str):
        """The rows the panel writes into a Google Sheet.

        THE LAST GAP IN THE OWNER'S RULING OF 2026-08-11. The extension owns
        every Google operation, and extension/sheets.js could already create a
        spreadsheet and fill a tab — but the rows had nowhere to come from. The
        panel's own /api/records is paginated at 100 and carries the COMPACT
        card shape; /export/{key}.xlsx is a binary workbook the panel will not
        ship a library to parse. So the menu entry sat disabled, saying so.

        This is the same `export_source_table` the .xlsx and the Apps Script
        funnel already use — one expression of what an export IS, rather than a
        third. A separate query here would drift from those two, which is the
        drift `fields.column_order` exists to prevent.

        BOUNDED (A8) at the same 40,000 rows the function's own default sets and
        the panel's MAX_EXPORT_ROWS mirrors. `truncated` is reported rather than
        left to be inferred from a row count nobody compares — a spreadsheet
        that quietly stops at forty thousand looks exactly like a business with
        forty thousand products.
        """
        conn = read_conn()
        try:
            # THE MANIFEST, which is what /api/sources answers from and
            # therefore what the panel's Data page offers. The first version of
            # this checked `list_sources`, which reads `source_site` in the
            # WAREHOUSE — a different set. On a database that has been
            # initialised but not yet crawled the manifest names twelve sources
            # and the warehouse none, so every export the panel offered was
            # refused with "no source called MADAR" while the card for MADAR sat
            # on the screen. Validating against a set the caller cannot see is
            # worse than not validating.
            known = {entry.source_key for entry in app.state.manifest.sources}
            if source_key not in known:
                raise HTTPException(status_code=404, detail=(
                    f"no source called {source_key!r} — the panel asked for "
                    "something the warehouse does not have"))
            header, rows = export_source_table(conn, source_key)
        finally:
            conn.close()
        return {
            "source_key": source_key,
            "header": header,
            "rows": rows,
            "truncated": len(rows) >= EXPORT_ROW_LIMIT,
            "limit": EXPORT_ROW_LIMIT,
        }

    @app.get("/api/bundle/panel-pack")
    def api_bundle_panel_pack():
        """Stream the newest panel pack — the one file a browser can read.

        Separate from the archive above rather than a parameter on it, for the
        same reason that route takes no arguments at all: two fixed routes
        cannot be pointed anywhere, and a `?which=` would be the first place a
        path would eventually arrive from the caller.
        """
        conn = read_conn()
        try:
            folder = _bundle_folder(conn)
        finally:
            conn.close()

        pack = _newest(folder, PANEL_SUFFIX)
        if pack is None:
            raise HTTPException(status_code=404, detail=(
                "no panel pack has been built yet — POST /api/bundle first"))
        # `application/gzip`, and the encoding is NOT declared as a Content-
        # Encoding: this is a gzip FILE being transferred, not a response the
        # browser should transparently inflate. Getting that wrong would hand
        # bundleview.js already-decompressed bytes it would then try to
        # decompress again.
        return FileResponse(
            pack, media_type="application/gzip", filename=pack.name)

    @app.get("/api/bundle/light")
    def api_bundle_light():
        """Stream the newest light file's parts (#1199), for the panel to carry to Drive.

        Fixed, with no parameters, for the reason the two routes above give: a route
        that takes no argument cannot be pointed at another file. Its index is not
        served here; it travels in the reply of `POST /api/bundle`, so the panel holds
        what the engine described and can compare it with what this sends.

        `application/gzip` and no Content-Encoding, as the panel pack: it is a gzip
        FILE of independent members, and the browser must not inflate it in transit.
        """
        conn = read_conn()
        try:
            folder = _bundle_folder(conn)
        finally:
            conn.close()

        parts = _newest(folder, lightfile.PARTS_SUFFIX)
        if parts is None:
            raise HTTPException(status_code=404, detail=(
                "no light file has been built yet — POST /api/bundle first"))
        return FileResponse(
            parts, media_type="application/gzip", filename=parts.name)

    @contextmanager
    def _quiet_warehouse():
        """Nothing in this engine has the warehouse open while the file is switched.

        The door keeps requests out and waits for those inside; the worker lets go and
        stays away (#982). `storage` enters this for the switch alone, so neither is
        held while two and a half gigabytes are copied and checked.
        """
        with app.state.door.shut(QUIET_WAIT_S):
            runner = app.state.runner
            if runner is None:
                yield
                return
            try:
                with runner.database_held():
                    yield
            except jobs_module.DatabaseStillHeld as exc:
                raise HTTPException(status_code=409, detail=(
                    A_JOB_HOLDS_THE_FILE if exc.jobs else
                    "The engine's job worker did not let go of the database within "
                    f"{exc.waited_s:g} s. Try again in a moment. Nothing was changed."
                )) from exc

    def _refuse_under_a_crawl() -> None:
        """No switch of the file while a crawl holds it: ONE rule for both switches.

        A crawl holds it when one of this runtime's job threads is running, or when the
        warehouse itself says a worker holds a job -- another process's crawl, which
        this runtime cannot see (`jobs.held_job_refs`). A queued or paused job holds
        nothing and goes aside with the file it is in (#2042).

        ASKED UNDER THE WRITE LOCK, by both switches. A switch holds that lock from its
        copy to its last rename, so this can never open the file in the middle of the
        other's switch -- start fresh's own check did, from outside the door (#2041's
        gate) -- and it reads without verifying, so a damaged or behind file, the very
        thing a restore replaces, is not refused by the question.
        """
        busy = (app.state.runner is not None and app.state.runner.running_jobs()) \
            or jobs_module.held_job_refs(app.state.db_path)
        if busy:
            raise HTTPException(status_code=409, detail=A_JOB_HOLDS_THE_FILE)

    @app.post("/api/storage/restore")
    def api_storage_restore(body: dict):
        """Put a backup in place.

        Deliberately NOT run through _storage_action: that holds a connection to
        the very file restore has to move aside. On Windows an open handle makes
        the rename fail outright. Giving up this route's own connection, and then
        the worker's for one poll, was not enough (#982, #2035): every request the
        panel sends opens the file too, and the worker reopened it long before a
        2.5 GB copy was ready to switch. `_quiet_warehouse` clears all of them for
        the switch.
        """
        backup_path = (body or {}).get("backup_path", "")
        if not backup_path:
            raise HTTPException(status_code=400, detail="backup_path is required")
        with dbmod.write_lock(app.state.db_path):
            # A crawl really does hold the file, and restoring under it would tear it.
            # Said before the copy rather than after two minutes of it.
            _refuse_under_a_crawl()
            try:
                result = restore(app.state.db_path, backup_path, quiet=_quiet_warehouse)
            except StorageRefused as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        return result.as_state()

    @app.post("/api/storage/start-fresh")
    def api_storage_start_fresh(body: dict):
        """Seal the warehouse aside and put an empty one in its place.

        The most destructive-LOOKING action here, so the guards are explicit:
        the exact phrase must be typed (a checkbox is one habitual click; typing
        is a decision), and a running crawl refuses it — resetting mid-ingest
        would tear the run, by restore's own rule (`_refuse_under_a_crawl`). Like
        restore, no connection of ours may be open during the switch, or Windows
        fails the rename outright: the same `_quiet_warehouse` clears them.
        """
        if (body or {}).get("confirm", "") != "start fresh":
            raise HTTPException(status_code=400,
                                detail='Type "start fresh" to confirm.')
        with dbmod.write_lock(app.state.db_path):
            _refuse_under_a_crawl()
            try:
                result = start_fresh(
                    app.state.db_path,
                    lambda path: EngineDatabase(path).initialize(),
                    quiet=_quiet_warehouse)
            except StorageRefused as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        return result.as_state()

    #: One transfer at a time. Two presses writing one `.part` interleave their
    #: chunks and produce a file whose digest cannot match anything.
    _receive_lock = threading.Lock()

    #: `fullmatch` and no anchors, because `$` in Python also matches BEFORE
    #: a trailing newline -- and the gate proved where that lands: a digest
    #: with one `%0A` on the end passed this, produced the SAME 16-character
    #: file name, then failed the comparison against the real file and
    #: deleted a verified archive.
    _SHA256_TEXT = re.compile(r"[0-9a-f]{64}")

    @app.post("/api/storage/receive-bundle")
    def api_storage_receive_bundle(
        # DEFAULT EMPTY, so a body-less press is a QUESTION rather than a
        # 422: at offset 0 with no bytes this answers whether the archive is
        # already here, which is what lets the panel skip 625 MB it has
        # already fetched instead of reading Drive to find out.
        body: bytes = Body(default=b""),
        offset: int = Query(...),
        total: int = Query(...),
        sha256: str = Query(...),
    ):
        """Take one piece of a backup the panel is reading out of Drive.

        THE PANEL HOLDS GOOGLE AND THE ENGINE HOLDS THE DISK, which is his
        ruling of 2026-08-11, and it is why the bytes arrive here rather than
        the engine fetching them: no Google credential exists on this side and
        none is accepted here. What crosses is opaque bytes plus three numbers.

        AND THE PANEL NEVER HOLDS THE WHOLE ARCHIVE. 625 MB through a side-panel
        document is what returned 0 bytes four times (#788); a 4 MB piece at a
        time is the same shape as the upload that has actually worked.

        NO NAME AND NO PATH FROM THE CALLER, for the reason `open-folder` gives
        below: this page is on a loopback port every tab in the browser can
        reach. The file is named from the digest the caller DECLARES, so two
        different archives cannot collide and no request can choose where
        anything is written.

        THE DIGEST IS DECLARED BEFORE THE FIRST BYTE, not computed from what
        arrived. Drive's pointer carries the digest the engine wrote at build
        time, so a file that verifies here is provably the archive this product
        packed -- a guarantee the manual download it replaces never had.
        """
        if not _SHA256_TEXT.fullmatch(sha256 or ""):
            raise HTTPException(
                status_code=400,
                detail="A backup is identified by its sha256, and that is not one.")
        if total <= 0:
            raise HTTPException(
                status_code=400,
                detail="A transfer has to say how many bytes it is bringing.")
        if offset < 0:
            raise HTTPException(
                status_code=400, detail="An offset cannot be negative.")

        conn = read_conn()
        try:
            folder = _bundle_folder(conn)
        finally:
            conn.close()
        folder.mkdir(parents=True, exist_ok=True)
        archive = name_inside(folder, f"{RECEIVED_PREFIX}{sha256[:16]}.zip")
        partial = archive.with_name(archive.name + bundle.PARTIAL_SUFFIX)

        if not _receive_lock.acquire(blocking=False):
            raise HTTPException(
                status_code=409,
                detail=("A backup is already being fetched -- wait for it to "
                        "finish and press again."))
        try:
            # ALREADY HERE, AND PROVED SO RATHER THAN ASSUMED. A press that
            # repeats a transfer that already finished should not spend fifteen
            # minutes re-reading Drive -- but a file the right length under the
            # right name is not the same as the right file, so the digest
            # decides and nothing is skipped on a name alone.
            if offset == 0 and archive.is_file() and archive.stat().st_size == total:
                if bundle.sha256_of(archive) == sha256:
                    return {"received": total, "total": total, "complete": True,
                            "name": archive.name, "already_here": True}
                archive.unlink()

            have = partial.stat().st_size if partial.is_file() else 0
            if have and have == total:
                # A `.part` AT FULL LENGTH THAT WAS NEVER SEALED, and only this
                # side can end it. The digest is computed as a side effect of a
                # write (below), so a transfer killed between the last chunk and
                # the rename leaves a file the one check that could finish it
                # never looks at: a real chunk is refused as an overrun, and a
                # question is answered without changing anything. The panel then
                # asks Drive to continue from `total`, which is a backwards range
                # -- and the owner reads a refusal in Google's name about a file
                # on his own disk. The pruner's docstring names this state, six
                # hours later; this ends it on the next press.
                if bundle.sha256_of(partial) == sha256:
                    return _land_fetched_bundle(partial, archive, folder, total)
                partial.unlink(missing_ok=True)
                have = 0
            # A QUESTION CHANGES NOTHING, and this one used to change everything:
            # the panel opens every fetch by asking at offset 0 with no bytes, and
            # the rule below read that as "starting over" and deleted the tail of
            # the last attempt. So the route carried a resume protocol -- a `.part`
            # kept, a 409 naming the offset -- that its only caller destroyed on
            # its way in. Answering where the transfer stands is what makes the
            # resume reachable, and it is what the comment on `body` already
            # claimed this did.
            if not body:
                return {"received": have, "total": total, "complete": False}
            if offset == 0 and have:
                # A PREVIOUS ATTEMPT LEFT A TAIL, and this is a real chunk asking
                # to start from the beginning rather than continue. Keeping the
                # old bytes would append one archive to another.
                partial.unlink()
                have = 0
            if offset != have:
                raise HTTPException(
                    status_code=409,
                    detail=(f"This transfer is at {have} bytes, not {offset}. "
                            "Send from there, or start again from zero."))
            if have + len(body) > total:
                raise HTTPException(
                    status_code=400,
                    detail=(f"That piece would take the file past the "
                            f"{total} bytes it was declared to be."))
            # ROOM FIRST, AND ONLY ONCE. Checking every chunk would ask the
            # filesystem 160 times for an answer that cannot change enough to
            # matter; checking none is how a 625 MB transfer fills a disk and
            # reports it at the last chunk.
            if have == 0 and free_space(folder) < int(total * FREE_SPACE_MARGIN):
                raise HTTPException(
                    status_code=400,
                    detail=(f"Fetching this backup needs about "
                            f"{int(total * FREE_SPACE_MARGIN) // (1024 * 1024)} MB "
                            f"free in {folder} and there is less than that. "
                            "Remove an older copy first."))

            with partial.open("ab") as fh:
                fh.write(body)
            received = partial.stat().st_size
            if received < total:
                return {"received": received, "total": total, "complete": False}

            digest = bundle.sha256_of(partial)
            if digest != sha256:
                # NOTHING PARTIAL KEEPS A NAME THAT LOOKS FINISHED. A file that
                # does not match what Drive says it is has no use here, and
                # leaving it would put a corrupt archive in the Bundles card.
                partial.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=400,
                    detail=("The backup arrived complete and does not match the "
                            "digest Drive recorded for it, so it was discarded. "
                            "Press again."))
            return _land_fetched_bundle(partial, archive, folder, total)
        except OSError as exc:
            partial.unlink(missing_ok=True)
            raise HTTPException(
                status_code=400,
                detail=(f"The piece could not be written into {folder}: {exc}. "
                        "Nothing was kept."))
        finally:
            _receive_lock.release()

    @app.post("/api/storage/adopt-bundle")
    def api_storage_adopt_bundle(body: dict):
        """Unpack a bundle into a copy the restore path already understands.

        THIS IS THE STEP THAT HAD NO WAY IN. A bundle in Drive is the only copy
        that survives losing this machine, and on a second machine there was no
        path from it to a working warehouse: the panel cannot carry 625 MB
        through a side-panel document -- that is what returned 0 bytes on
        2026-09-03 -- and `bundle.unpack` had no caller anywhere in the product.

        A NAME, NEVER A PATH, for the reason `open-folder` gives below: the page
        is on a loopback port every tab in the browser can reach. The engine
        resolves its own backup folder and accepts only a file it found there,
        so nothing outside it can be named.

        IT DOES NOT RESTORE. The unpacked database is written into the backup
        folder under this product's own naming, which is what `list_backups`
        reads -- so it appears as a copy, gets checked like any other copy, and
        is put in place by the SAME confirmation and the same guards. Unpacking
        and replacing a warehouse are two decisions, and running them together
        would take the second one away from him.
        """
        asked = str((body or {}).get("name") or "").strip()
        conn = read_conn()
        try:
            folder = backup_folder(conn, app.state.db_path)
        finally:
            conn.close()

        offered = {entry["name"]
                   for entry in list_bundles(app.state.db_path, folder)}
        if asked not in offered:
            raise HTTPException(
                status_code=400,
                detail=("ScrapeX unpacks only a bundle it found in the backup "
                        "folder. Put the .zip there, reopen this page, then "
                        "pick it again."))
        archive = folder / asked

        # THE UNPACKED DATABASE IS AS BIG AS THE WAREHOUSE, and the zip is
        # already on this disk -- so this needs room for a second full copy
        # before it starts, not halfway through. MEASURED on the owner's
        # machine: a 655,174,914-byte bundle holds a 2,148,061,184-byte
        # database, and his drive had 26.1 GB free with 12 GB already taken by
        # copies. `startup.js` predicted this: the disk runs out before the
        # deadline does.
        # AND A BUNDLE FROM DRIVE IS A FILE THAT CROSSED A NETWORK. Reading its
        # directory is the first thing done with its contents, and a
        # half-downloaded zip -- the likeliest state of one -- raised
        # `BadZipFile` outside every try. `backend.js` can only lift a `detail`
        # out of a JSON body and Starlette's 500 page is not JSON, so that
        # reached the owner as "Internal Server Error": the route spends four
        # careful refusals on the failures it anticipated and answered the one a
        # second machine actually hits with a status line.
        try:
            needed = int(bundle.unpacked_size(archive) * FREE_SPACE_MARGIN)
        except (zipfile.BadZipFile, OSError) as exc:
            raise HTTPException(
                status_code=400,
                detail=(f"{asked} could not be read as a bundle, so nothing was "
                        f"taken from it: {exc}. Download it from Drive again --"
                        " a part-downloaded zip looks like this."))
        if free_space(folder) < needed:
            raise HTTPException(
                status_code=400,
                detail=(f"Unpacking {asked} needs about "
                        f"{needed // (1024 * 1024)} MB free in {folder} and "
                        f"there is less than that. Remove an older copy first."))

        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        staging = folder / f"adopt-{stamp}"
        try:
            report = bundle.unpack(archive, staging)
            if not report.ok:
                spoken = "; ".join(
                    f"{fault.path}: {fault.problem}" for fault in report.faults[:4])
                raise HTTPException(
                    status_code=400,
                    detail=(f"{asked} did not verify, so nothing was taken from "
                            f"it: {spoken}"))
            inside = staging / "warehouse.db"
            if not inside.is_file():
                raise HTTPException(
                    status_code=400,
                    detail=(f"{asked} verified but carries no warehouse.db, so "
                            "there is no database in it to adopt."))
            # THE NAME IS WHAT MAKES IT REACHABLE. `list_backups` decides what a
            # backup is by naming, and `restore` refuses anything that listing
            # did not return -- so writing it under this product's own pattern is
            # what lets every guard downstream apply, rather than a special case
            # that would have to be trusted instead.
            adopted = folder / f"{base_stem(app.state.db_path)}.bundle-{stamp}"
            adopted = adopted.with_name(adopted.name + ".backup"
                                        + Path(app.state.db_path).suffix)
            inside.replace(adopted)
        except (zipfile.BadZipFile, ValueError, OSError) as exc:
            # THE SAME REFUSAL, ONE STEP LATER. `unpack` raises ValueError for an
            # entry that would escape the destination and OSError when the disk
            # answers -- a bundle truncated past its directory reaches here
            # rather than the read above. The `finally` still removes the staging
            # tree, and an `HTTPException` raised inside this try is not caught
            # by it: the two refusals above keep their own words.
            raise HTTPException(
                status_code=400,
                detail=(f"{asked} could not be unpacked, so nothing was taken "
                        f"from it: {exc}"))
        finally:
            shutil.rmtree(staging, ignore_errors=True)

        # WHAT IT BECAME, ANSWERED HONESTLY. `bundle.verify` checks the
        # manifest's digests -- that the zip arrived whole -- and says nothing
        # about whether the database inside is one THIS engine can open: a bundle
        # built by a newer engine verifies perfectly and then fails
        # `_warehouse_identity`, and a second machine running a different engine
        # is precisely what this route exists for. `ok: True` over a verdict
        # computed two lines above it announced that file in the success colour,
        # on the Restore list, where `storage.restore` refuses it.
        verdict = storage_health(adopted, integrity=False)
        return {
            "ok": bool(verdict["ok"]),
            "name": adopted.name,
            "path": str(adopted),
            "bytes": adopted.stat().st_size,
            "from_bundle": asked,
            "health": verdict,
            "detail": (
                f"{asked} is unpacked as {adopted.name}. It is listed as a copy "
                "now -- check it, then restore it from the same card."
                if verdict["ok"] else
                f"{asked} is unpacked as {adopted.name}, but the database in it "
                f"is not one this engine can use ({verdict['status']}): "
                f"{verdict['detail']} It is listed as a copy so you can find it, "
                "and Restore will refuse it."),
        }

    @app.post("/api/storage/open-folder")
    def api_storage_open_folder(body: dict):
        """Show a folder in the file manager. `which` picks WHICH folder, so a
        caller can never hand this an arbitrary path from the page."""
        which = (body or {}).get("which", "database")
        conn = read_conn()
        try:
            folders = {
                "database": Path(app.state.db_path).parent,
                "backups": backup_folder(conn, app.state.db_path),
                "exports": excel_status(conn)["folder"],
            }
        finally:
            conn.close()
        if which not in folders:
            raise HTTPException(status_code=400,
                                detail=f"which must be one of {sorted(folders)}")
        try:
            return open_folder(folders[which]).as_state()
        except StorageRefused as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/storage/repair")
    def api_storage_repair():
        return _storage_action(lambda conn: repair(app.state.db_path))

    @app.post("/api/storage/compact")
    def api_storage_compact():
        return _storage_action(lambda conn: storage_compact(conn, app.state.db_path))

    @app.post("/api/storage/export")
    def api_storage_export(body: dict):
        folder = (body or {}).get("folder", "")
        if not folder:
            raise HTTPException(status_code=400, detail="folder is required")
        return _storage_action(
            lambda conn: export_database(conn, app.state.db_path, folder))

    @app.post("/api/storage/check-move")
    def api_storage_check_move(body: dict):
        """Every refusal and warning, decided before anything is written."""
        folder = (body or {}).get("folder", "")
        if not folder:
            raise HTTPException(status_code=400, detail="folder is required")
        check = check_move(app.state.db_path, folder)
        return {"ok": check.ok, "reason": check.reason, "warning": check.warning}

    @app.post("/api/storage/move")
    def api_storage_move(body: dict):
        folder = (body or {}).get("folder", "")
        if not folder:
            raise HTTPException(status_code=400, detail="folder is required")
        result = _storage_action(lambda conn: migrate_location(app.state.db_path, folder))
        # The pointer moved, so this process follows it. Otherwise the server
        # keeps writing to a file the owner has been told is no longer live.
        app.state.db_path = str(resolve_db_path())
        _follow_the_committed_location(app)
        return result

    def _follow_the_committed_location(app_) -> None:
        """This PROCESS catches up with a location that has already been committed.

        Both records on disk — the pointer and the registry — are written
        together by storage.commit_live_database, at the commit point. What is
        left for a route is only the in-memory half: the running engine keeps a
        DatabaseRegistry object and a db_path string, and a move or a compaction
        that did not refresh them would leave this server writing into a file the
        owner has been told is no longer live.

        This used to be eight lines duplicated between the move route and the
        compact route, and absent from every other caller of those operations —
        which is why undo_compaction, written and tested and merely unrouted,
        would have shipped broken the day a button reached it.
        """
        if app_.state.databases is None:
            return
        app_.state.databases = DatabaseRegistry(
            EngineDatabase(app_.state.db_path),
            app_.state.databases.pointer_file,
        )
        # Written here as well as at the commit point, and not instead of it:
        # storage only knows the registry named by the process-wide
        # REGISTRY_FILE, while THIS app may have been handed a different one
        # (a --registry session, a test). The one it was handed is the one that
        # must end up correct, so the object that owns it writes it.
        app_.state.databases.write()

    @app.get("/api/retention")
    def api_retention():
        conn = read_conn()
        try:
            return _retention_view(conn)
        finally:
            conn.close()

    @app.post("/api/retention/policy")
    def api_retention_policy(body: dict):
        body = body or {}
        source_key = body.get("source_key") or retention.DEFAULT_KEY
        try:
            with dbmod.write_lock(app.state.db_path):
                conn = _write_conn()
                try:
                    retention.save_policy(
                        conn, source_key,
                        detail_days=int(body.get("detail_days", 3650)),
                        older_than_action=body.get("older_than_action", retention.KEEP_ALL),
                        excluded=bool(body.get("excluded", False)))
                    conn.commit()
                    return _retention_view(conn)
                finally:
                    conn.close()
        except (retention.PolicyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/retention/preview")
    def api_retention_preview():
        """Measure a real rebuild. Slow on a big warehouse, and true."""
        conn = read_conn()
        try:
            result = compaction.preview(conn, app.state.db_path, today=_today())
        except compaction.CompactionAborted as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        finally:
            conn.close()
        return {**result.as_state(),
                "observations_before": result.observations_before,
                "observations_after": result.observations_after,
                "observations_left_behind": result.observations_left_behind,
                "protected_count": result.protected_count,
                "bytes_before": result.bytes_before, "bytes_after": result.bytes_after,
                "problems": result.problems, "digest": _policy_digest()}

    @app.post("/api/retention/compact")
    def api_retention_compact(body: dict):
        digest = (body or {}).get("digest", "")
        if not digest:
            raise HTTPException(
                status_code=400,
                detail="Run a preview first: a compaction is only authorised by the "
                       "numbers you were actually shown.")
        # The lock spans build, verify and switch. An observation committed in
        # between would land in the file about to be sealed, and be unreachable
        # from the database that is live a moment later.
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                result = compaction.compact_warehouse(
                    conn, app.state.db_path, today=_today(), expected_digest=digest)
            except compaction.CompactionAborted as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            finally:
                conn.close()
        app.state.db_path = str(resolve_db_path())
        _follow_the_committed_location(app)
        return {**result.as_state(), "sealed_path": result.sealed_path,
                "observations_after": result.observations_after}

    @app.post("/api/retention/prune")
    def api_retention_prune(body: dict):
        """Remove old derived rows in place. Never touches an observation."""
        before_date = (body or {}).get("before_date", "")
        if not before_date:
            raise HTTPException(status_code=400, detail="before_date is required")
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                removed = retention.prune_derived(conn, before_date)
                conn.commit()
            finally:
                conn.close()
        return {"removed": removed, "ok": True,
                "detail": "Removed " + ", ".join(f"{n:,} {t}" for t, n in removed.items())
                          + ". No price observation was touched."}

    # ---- price history (spec: price-history storage semantics) --------------

    @app.get("/api/prices/timeline")
    def api_price_timeline(offer_id: int, limit: int = 200):
        """The first price and each real change. Unchanged confirmations are not
        history rows and do not appear here."""
        conn = read_conn()
        try:
            return {"offer_id": offer_id,
                    "periods": pricehistory.timeline(conn, offer_id, limit=limit)}
        finally:
            conn.close()

    @app.get("/api/prices/on")
    def api_price_on(offer_id: int, date: str):
        """What an offer cost on a date — and, when nothing confirms that date,
        what is actually known instead."""
        conn = read_conn()
        try:
            return pricehistory.price_on(conn, offer_id, date)
        finally:
            conn.close()

    @app.post("/api/prices/rebuild")
    def api_price_rebuild(body: dict):
        """Rebuild the derived timeline. Safe by construction: it reads the
        append-only evidence and cannot alter it."""
        source_key = (body or {}).get("source_key") or None
        with dbmod.write_lock(app.state.db_path):
            conn = _write_conn()
            try:
                result = pricehistory.rebuild_all(conn, source_key)
                conn.commit()
            finally:
                conn.close()
        return {**result, "detail":
                f"Rebuilt {result['periods']} price periods across "
                f"{result['offers']} offers from the stored observations."}

    @app.get("/api/records")
    def api_records(source_key: str, q: str = "", availability: str = "",
                    cursor: int = 0, limit: int = 25):
        """Compact, paginated records for the panel's Browse Data screen.

        Bounded like every other read (A8): the panel shows cards, never a table,
        so it asks for a page at a time and stops when next_cursor is null.
        """
        conn = read_conn()
        try:
            page = browse_observations(conn, source_key, search=q or None,
                                       availability=availability or None,
                                       offset=max(0, cursor), limit=max(1, min(limit, 100)))
        finally:
            conn.close()
        nxt = max(0, cursor) + len(page.rows)
        return {"source_key": source_key, "records": page.rows, "total": page.total,
                "next_cursor": nxt if nxt < page.total else None}

    @app.get("/api/changes")
    def api_changes(source_key: str | None = None, limit: int = 50):
        """What changed since last time (spec 15/20) — summary + a bounded feed."""
        conn = read_conn()
        try:
            summary = change_summary(conn, source_key) if source_key else {}
            feed = recent_changes(conn, source_key, limit=limit)
        finally:
            conn.close()
        return {"source_key": source_key, "summary": summary, "changes": feed}

    # ---- the dry route: what a source WOULD do, for every source type ---------

    @app.get("/api/dry/{source_key}")
    def api_dry(source_key: str):
        """«اعمل مسار dry لكل المصادر مهما اختلفت نوعها» — one route, both registries.

        `POST /api/jobs` below validates against `app.state.manifest` alone, so
        muqawil answered `404 unknown source_key 'contractors'` while
        `/api/table/contractors` served 11,059 rows. This route asks both, and a key
        either register knows answers 200.

        BOTH CONNECTIONS ARE SEALED BEFORE ANY PAYLOAD WORK. `refuse_writes` denies
        every statement able to change the warehouse, which matters on exactly one
        call: `disown_impostors` deletes when `dry_run=False`.

        IMPORTED HERE AND NOT AT MODULE SCOPE, and the reason is measured rather than
        stylistic: one import line at the top of this 3,800-line module renumbers
        every line below it, and 26 citations across six of the nine documents
        `tests/test_the_documents_cite_what_they_claim.py` guards point into this
        file. Adding it there moved 36 documented lines, six of them RECORDS of past
        drift that must not be renumbered. This route sits below every cited line, so
        the import belongs where the route is.
        """
        # DO NOT MOVE THIS TO MODULE SCOPE. It is deliberate, it is measured, and the
        # primary session ruled on 2026-08-27 that the trade is not worth a style
        # point: see the paragraph above for the 36 documented lines it would shift.
        from ..dryrun import dry_payload, refuse_writes, unknown_key_detail

        general = general_read_conn()
        price = read_conn()
        try:
            refuse_writes(general)
            refuse_writes(price)
            payload = dry_payload(source_key, general=general, price=price,
                                  manifest=app.state.manifest)
        except source_settings.SourceSettingError as exc:
            # His rules for this source cannot be read: said as a 400, never a 500.
            raise HTTPException(status_code=400, detail=str(exc))
        finally:
            general.close()
            price.close()
        if payload is None:
            raise HTTPException(status_code=404, detail=unknown_key_detail(
                source_key, manifest=app.state.manifest))
        return payload

    # ---- jobs (spec 4/23/24: the panel enqueues and polls, never executes) ---

    @app.post("/api/jobs")
    def api_create_job(body: dict):
        body = body or {}
        source_keys = body.get("source_keys") or []
        if isinstance(source_keys, str):
            source_keys = [source_keys]
        if not source_keys:
            raise HTTPException(status_code=400, detail="source_keys is required")
        # `R-78`: ASKED OF THE REGISTRY, NOT THE FILE. `muqawil_org` lives in
        # `source_site` since `0014` and answered 404 here -- `REQ-45`, and the reason
        # every muqawil crawl to date ran from a terminal. `UnknownSource` subclasses
        # `LookupError` alongside `KeyError`, so this still fails BEFORE queueing: a key
        # accepted here and refused inside the run is the delayed failure `R-71`
        # measured and `OP-92` records.
        sources = SourceResolver(app.state.manifest,
                                 lambda: dbmod.connect(app.state.db_path))
        for key in source_keys:  # fail before queueing, not mid-crawl
            # A DIRECTORY THIS BUILD CAN CRAWL IS KNOWN BEFORE ITS ROW EXISTS, and
            # that is not a hole in the check -- it is where the row comes from.
            # `SourceResolver` asks the manifest and `source_site`; a directory's
            # `source_site` row is written by `catalog.register_site` from inside the
            # collector's own first run (`contractors._run_for`, "registering the site
            # first if it is not there"), because approval happens after pages are
            # stored and the first crawl of a new source necessarily precedes it.
            #
            # SO ON A FRESH WAREHOUSE THIS ROUTE ANSWERED 404 FOR THE ONE KEY IT WAS
            # TAUGHT TO ACCEPT. Measured 2026-09-04 on a warehouse an hour old:
            # `{"detail": "unknown source_key 'muqawil_org'"}` -- while
            # `directories.BUILDERS` held a collector for it and `directory_keys`
            # below was ready to route it. His requirement is that a source
            # registered in the code is listed («المفروض المصادر تظهر بدون بيانات فهى
            # مسجلة ومحفوظة فى الكود»), and a listed source that 404s on the one
            # action it offers is the "button that cannot work" this file rejects
            # everywhere else.
            if key in directories.BUILDERS or key in tenders.BUILDERS:
                continue
            try:
                sources.get(key)
            except RefusedSource as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except LookupError:
                raise HTTPException(status_code=404, detail=f"unknown source_key {key!r}")
        # AND WHICH COLLECTOR READS IT, decided here for the same reason the key is
        # validated here. `REQ-45` made this route accept `muqawil_org`; the worker then
        # handed it to `capture_source`, the PRICE collector, whose result carries
        # observations, duplicates, products and variants -- none of which a contractor
        # listing crawl produces. So the key was accepted and the wrong thing ran.
        #
        # `directories.BUILDERS` IS THE REGISTRY AND NOT A NEW COLUMN. It is keyed by
        # `site_key`, it is what `--source` already names, and it already refuses a
        # mistyped key rather than defaulting. A `source_site.collector` column would be
        # a second place for a fact this one holds.
        tender_keys = [key for key in source_keys if key in tenders.BUILDERS]
        if tender_keys:
            # A TENDER SOURCE RUNS ON ITS OWN, AND ITS REFUSALS COME IN #1701'S ORDER:
            # with anything else (400), beside a crawl of it that has not finished (409),
            # in a mode it does not run (400), and before it reads areas it does not hold
            # whole, the cost question (409) unless he accepted the figure the engine
            # would run now. Every refusal comes before the question, so he is never asked
            # for a run the engine would refuse anyway.
            source = tenders.get(tender_keys[0])
            others = [key for key in source_keys if key != source.key]
            if others:
                hosts = []
                for key in others:
                    if key in tenders.BUILDERS:
                        hosts.append(tenders.get(key).host)
                        continue
                    base = (directories.get(key).base_url if key in directories.BUILDERS
                            else next((entry.base_url for entry in app.state.manifest.sources
                                       if entry.source_key == key), ""))
                    hosts.append(host_of_url(base, key))
                named = (" and ".join(hosts) if len(hosts) < 3
                         else f"{', '.join(hosts[:-1])} and {hosts[-1]}")
                raise HTTPException(
                    status_code=400,
                    detail=f"{source.host} collects tenders and runs on its own. Start "
                           f"{named} separately.")
            run_mode = _run_mode(body).value
            conn = read_conn()
            try:
                # UNDER THE WRITE LOCK UNTIL THE JOB IS WRITTEN, for the reason the
                # interpretation below gives: two presses a moment apart would each hear
                # "nothing unfinished" before the other had written its job.
                #
                # ANOTHER APP HOLDING IT IS CONTENTION, NOT A FAULT (`CLAUDE.md`: wait for
                # it). SQLite's own busy answer is not a `DbLockedError`, so past the busy
                # timeout it reached him as "Couldn't start: Internal Server Error"; as one,
                # it gets the 409 `database_busy` every other press gets (the merge gate of
                # #1996 held the lock from a second connection to measure it). The schema
                # check writes too (it stamps the contract), so it is inside.
                try:
                    ensure_schema(conn)
                    conn.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as exc:
                    if not dbmod.another_app_holds_it(exc):
                        raise
                    raise dbmod.DbLockedError(
                        "another app is writing to the database; wait for it to finish "
                        "and retry — nothing was queued") from exc
                state = tenderjob.source_state(conn, source.key)
                if state.unsettled:
                    # WORDED TO HOLD AT EVERY STATUS NOT SETTLED: running, paused, or
                    # queued behind another job. Every one has Cancel on Jobs.
                    raise HTTPException(
                        status_code=409,
                        detail=f"{source.host} already has a crawl that has not finished. "
                               "Follow or cancel it on Jobs.")
                if run_mode in source.runs_blocked:
                    raise HTTPException(status_code=400, detail=source.runs_blocked[run_mode])
                if run_mode not in tenderjob.RUNS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"{source.host} runs {' or '.join(tenderjob.RUNS)}, not "
                               f"{run_mode}")
                pace = (source_settings.effective(conn, source.key, source).crawl_pace_s
                        or source.crawl_pace_s)
                question = tenderjob.cost(state, source, run_mode, pace)
                accepted = (body.get("accept_cost") or {}).get("requests")
                if question is not None and accepted != question["requests"]:
                    # NOTHING IS QUEUED. If the figure moved while he read, the next press
                    # carries the old figure and is asked again with the new one.
                    return JSONResponse(status_code=409, content={
                        "question": "cost", "detail": "confirm the cost to start",
                        "cost": question})
                job_ref = create_job(conn, [source.key], run_mode,
                                     job_kind=tenderjob.JOB_KIND)
            finally:
                conn.close()
            return {"job_ref": job_ref, "status": "queued", "source_keys": [source.key],
                    "run_mode": run_mode, "resume": False}
        directory_keys = [key for key in source_keys if key in directories.BUILDERS]
        if directory_keys and len(directory_keys) != len(source_keys):
            # ONE DENOMINATOR PER JOB. A price job counts sources, a directory job counts
            # cells, and a progress bar mixing them cannot say what is left of either.
            raise HTTPException(
                status_code=400,
                detail="a directory crawl and a price crawl are different jobs: "
                       f"{directory_keys} are directories and "
                       f"{[k for k in source_keys if k not in directory_keys]} are not. "
                       "Queue them separately.")
        job_kind = directoryjob.JOB_KIND if directory_keys else "crawl"
        # THREE VERBS OVER ONE KEY, so the verb is the one thing a caller may NAME.
        # `muqawil_org` supports crawling its listing, fetching the profiles that listing
        # named, and interpreting what either stored -- and no registry lookup can say
        # which of the three a request means. What stays INFERRED is the collector:
        # crawling comes from `directories.BUILDERS`, and a caller free to name `crawl`
        # or `directory_crawl` would be a second place deciding which collector runs,
        # which is the drift that registry exists to remove.
        NAMEABLE = (datasetjob.JOB_KIND, profilejob.JOB_KIND)
        asked_kind = (body or {}).get("job_kind")
        if asked_kind is not None:
            if asked_kind not in NAMEABLE:
                raise HTTPException(
                    status_code=400,
                    detail=f"job_kind may only be one of {list(NAMEABLE)}; the crawl "
                           "kinds are chosen by the source registry, not by the caller")
            if not directory_keys:
                raise HTTPException(
                    status_code=400,
                    detail=f"{asked_kind!r} acts on a directory's own pages, and "
                           f"{source_keys} names no directory")
            job_kind = asked_kind
        if job_kind in (directoryjob.JOB_KIND, *NAMEABLE) and len(source_keys) != 1:
            # The runner refuses this too. Refused here as well because the message a
            # person reads should come from the door they knocked on, not from a job
            # that started and stopped.
            raise HTTPException(
                status_code=400,
                detail=f"a {job_kind} runs one directory at a time, and this names "
                       f"{len(source_keys)}: {source_keys}")
        run_mode = _run_mode(body)
        # RESUME: continue an interrupted crawl from the pages it already kept,
        # instead of from the top. The worker reads `partial_source` out of the
        # checkpoint (jobs.run_job_once) and hands capture `resume=True`, which
        # is what turns the journal into a skip set instead of rubbish to clear.
        # Seeding it here — rather than reviving the paused job — is deliberate:
        # the job that filled the journal is usually gone (cancelled, or lost
        # with the runtime) while its pages are still on disk.
        resume = bool(body.get("resume"))
        checkpoint = None
        if resume:
            if len(source_keys) != 1:
                # One checkpoint holds one partial_source, so a two-source
                # resume could only be honoured for one of them. Refusing beats
                # silently starting the other from the top.
                raise HTTPException(status_code=400,
                                    detail="resume takes exactly one source_key")
            kept = localinbox.journal_state(localinbox.JOURNAL_DIR, source_keys[0])
            if not kept["pages"]:
                # Nothing to continue. Queueing a full crawl under the word
                # 'resume' would be the opposite of what was asked for.
                raise HTTPException(
                    status_code=409,
                    detail=f"{source_keys[0]} has no kept pages to resume — "
                           "start a run instead")
            checkpoint = {"completed_source_keys": [], "errors": [], "succeeded": 0,
                          "partial_source": source_keys[0]}
        if job_kind == directoryjob.JOB_KIND and body.get("resume_run_ref"):
            # CONTINUING ANOTHER RUN'S EVIDENCE, which `already_stored` makes free: the
            # ref IS the resume key by `snapshotcrawl`'s own design, and a cancelled job
            # never gets its ref back, so without this the pages under it are unreachable
            # for ever. Issue 642.
            asked = str(body["resume_run_ref"])
            if run_mode == RunMode.FULL_REBUILD:
                # REFUSED AT THE DOOR AS WELL AS IN THE RUNNER. The runner refuses it
                # too, but the message a person reads should come from the door they
                # knocked on rather than from a job that started and stopped.
                raise HTTPException(
                    status_code=400,
                    detail=f"a {RunMode.FULL_REBUILD.value} crawl may not continue "
                           f"{asked!r}: the mode exists to re-read the site, and "
                           "skipping what is already stored would make it a no-op that "
                           "reports success")
            probe = read_conn()
            try:
                # `stored_under_run`, NOT `already_stored`. The exact match is right
                # for a cell attempt asking about its own derived ref, and returns ZERO
                # for a run ref -- measured on his warehouse, 0 against 802 distinct
                # URLs for the cancelled run this exists to rescue. Asking the wrong
                # one refused every real ref.
                held = len(stored_under_run(probe, asked))
                offered = {run["run_ref"]
                           for run in directoryjob.resumable_runs(probe, source_keys[0],
                                                                  limit=50)}
            finally:
                probe.close()
            if not held:
                # A REF WITH NOTHING UNDER IT IS A TYPO, and accepting it would queue a
                # crawl that stores its pages where nothing will look for them again.
                raise HTTPException(
                    status_code=404,
                    detail=f"no pages are stored under {asked!r}, so there is nothing "
                           "to continue")
            if asked not in offered:
                # A COMPLETED RUN IS NOT RESUMABLE. Inheriting its ref would make this
                # crawl skip every page it stored -- a crawl that reads nothing and
                # reports success, which is the trap issue 642 rejected by name. Nor is
                # a stopped run that a later crawl has completed past (issue 1503): what
                # it kept was read again by that crawl, so there is nothing to save.
                raise HTTPException(
                    status_code=409,
                    detail=f"{asked!r} is not resumable for {source_keys[0]!r}: it "
                           "completed, or a crawl created after it has completed since, "
                           "so there is nothing left for it to continue. Start a new "
                           "crawl instead")
            checkpoint = {**(checkpoint or {}), "resume_run_ref": asked}
        if job_kind == profilejob.JOB_KIND:
            # WHICH PROFILES, PASSED THROUGH RATHER THAN DECIDED HERE. The runner reads
            # these three and its docstring holds the rule; this route's job is to let a
            # caller say which of the three it means, not to have an opinion.
            #
            # NOTHING MEANS THE MISSING SET, which is what the panel's control sends and
            # what he ruled the default should be: the whole frontier is about 35,700
            # pages -- roughly 87 hours -- and a control whose only question takes 87
            # hours is one he cannot safely press.
            #
            # AND THE OTHER TWO ARE REACHABLE FROM HERE SO THEY ARE NOT DEAD BRANCHES. A
            # runner path with no caller is a path no test exercises and nobody trusts;
            # these are the `OP-64` remediation (name the contractors) and the full
            # sweep, and neither is drawn as a button.
            asked = {}
            if body.get("ids"):
                asked["ids"] = [str(one) for one in body["ids"]]
            if body.get("whole_frontier"):
                asked["whole_frontier"] = True
            if body.get("ceiling"):
                asked["ceiling"] = int(body["ceiling"])
            if asked.get("ids") and asked.get("whole_frontier"):
                raise HTTPException(
                    status_code=400,
                    detail="ids and whole_frontier are different frontiers: named ids "
                           "REPLACE the frontier rather than filtering it, so asking "
                           "for both cannot mean anything. Choose one.")
            checkpoint = {**(checkpoint or {}), **asked} if asked else checkpoint
        conn = read_conn()
        try:
            ensure_schema(conn)
            # THE REFUSAL LIVES WHERE THE WRITE HAPPENS -- issue 779. Before it, this
            # route accepted a second interpretation of a source that already had one
            # waiting, so a press on the card made a job that read nothing the first
            # would not. The panel was left to explain the gap in copy, and each sentence
            # it tried claimed a state the code was not in. Refusing here means the card
            # needs to explain nothing.
            #
            # THE SAME RULE THE CRAWL'S CHAIN READS, not a second one: `datasetjob.
            # waiting_interpretation` decides both whether a crawl queues another and
            # whether a press is refused, so the two cannot disagree. A RUNNING one does
            # not refuse -- it planned its reading before this press, so a second one
            # reads the runs the first did not plan for.
            #
            # ASKED UNDER THE WRITE LOCK, AND HELD UNTIL THE JOB IS WRITTEN. Two presses a
            # moment apart run on two threads of this engine, and so does the crawl's
            # chain. Asked without the lock, each can hear "nothing is waiting" before the
            # other has written its job, and both write one. `BEGIN IMMEDIATE` makes the
            # second asker wait for the first to commit, so it hears the truth.
            # `create_job` commits; a refusal leaves it to `conn.close()`, which rolls
            # back.
            if job_kind == datasetjob.JOB_KIND:
                conn.execute("BEGIN IMMEDIATE")
                for source_key in source_keys:
                    waiting = datasetjob.waiting_interpretation(conn, source_key)
                    if waiting:
                        raise HTTPException(
                            status_code=409,
                            detail=f"{waiting['job_ref']} is already waiting to interpret "
                                   f"{source_key}, and it will read every stored run "
                                   f"nobody has read, so a second one would read "
                                   f"nothing new")
            job_ref = create_job(conn, source_keys, run_mode, checkpoint=checkpoint,
                                 job_kind=job_kind)
        finally:
            conn.close()
        return {"job_ref": job_ref, "status": "queued", "source_keys": source_keys,
                "run_mode": run_mode.value, "resume": resume}

    @app.get("/api/jobs")
    def api_list_jobs(limit: int = 20, active_only: bool = False):
        conn = read_conn()
        try:
            jobs = list_jobs(conn, limit=limit, active_only=active_only)
            # A queued job needs to say WHY it is queued, and that answer is not
            # in its own row: it is in the row of the job holding the worker.
            # Computed here, where the whole list is in hand.
            queue = _queue_state(conn)
        finally:
            conn.close()
        return {"jobs": [_job_view(j, queue) for j in jobs], "queue": queue}

    @app.get("/api/jobs/{job_ref}")
    def api_get_job(job_ref: str):
        conn = read_conn()
        try:
            job = get_job(conn, job_ref)
            queue = _queue_state(conn) if job is not None else None
        finally:
            conn.close()
        if job is None:
            raise HTTPException(status_code=404, detail=f"unknown job {job_ref!r}")
        return _job_view(job, queue)

    @app.post("/api/jobs/{job_ref}/control")
    def api_control_job(job_ref: str, body: dict):
        try:
            control = JobControl((body or {}).get("control", ""))
        except ValueError:
            raise HTTPException(status_code=400, detail="control must be "
                                f"{[c.value for c in JobControl]}")
        conn = read_conn()
        try:
            if get_job(conn, job_ref) is None:
                raise HTTPException(status_code=404, detail=f"unknown job {job_ref!r}")
            applied = set_control(conn, job_ref, control)
            job = get_job(conn, job_ref)
        finally:
            conn.close()
        if not applied:  # already finished — a control request is meaningless
            raise HTTPException(status_code=409,
                                detail=f"job {job_ref!r} is {job['status']}")
        return _job_view(job)

    @app.get("/api/jobs/{job_ref}/logs")
    def api_job_logs(job_ref: str, limit: int | None = None):
        """Every entry by default.

        THE CAP WAS IN TWO PLACES and removing either alone changes nothing.
        The panel asked for `?limit=200` (app.js) and this route then clamped
        whatever it was given to 200 as well — so a run whose 400th log line
        explains the failure had that line silently discarded twice over, under
        a heading that read "Last 200 log entries" as though 200 were all there
        were.

        `total` travels with the entries so the panel can state what it is
        showing out of what exists, and an explicit `limit` still works for a
        caller that genuinely wants a tail.
        """
        conn = read_conn()
        try:
            if get_job(conn, job_ref) is None:
                raise HTTPException(status_code=404, detail=f"unknown job {job_ref!r}")
            entries = job_logs(conn, job_ref,
                               limit=None if limit is None else max(int(limit), 1))
            total = job_log_count(conn, job_ref)
        finally:
            conn.close()
        return {"job_ref": job_ref, "entries": entries, "total": total,
                "truncated": len(entries) < total}

    @app.post("/api/capture")
    def api_capture(body: dict):
        source_key = (body or {}).get("source_key")
        if not source_key:
            raise HTTPException(status_code=400, detail="source_key is required")
        try:
            entry = app.state.manifest.get(source_key)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown source_key {source_key!r}")
        try:
            with dbmod.write_lock(app.state.db_path):
                conn = dbmod.connect(app.state.db_path)
                try:
                    ensure_schema(conn)
                    result = capture_source(conn, entry)
                    conn.commit()
                finally:
                    conn.close()
        except dbmod.DbLockedError:
            raise HTTPException(status_code=409,
                                detail="a crawl is already running — try again shortly")
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc))
        r = result.ingest
        return {
            "source_key": r.source_key, "run_id": r.run_id, "status": r.status.value,
            "observations": r.observations, "duplicates": r.duplicates,
            "products": r.products, "variants": r.variants,
            "requests": result.requests_count, "errors": len(r.errors),
            "notices": list(r.notices),
        }

    # WHICH CODE IS THIS PROCESS RUNNING? Sealed HERE, on the last line before the
    # app is handed to the server, because this is the moment every module the
    # engine will serve with has been imported and none of them can have changed
    # yet. Sealing earlier misses `webui.app` itself — the module the incident of
    # 2026-08-23 was actually about; sealing later takes the baseline after the
    # edit it exists to notice. See `scrapex/provenance.py`.
    if app.state.runner is not None:
        app.state.runner.start()
    provenance.seal()
    return app


def _is_implemented(entry) -> bool:
    return entry.family in _BUILDERS


# Which basis wins when a job's denominator is assembled from several sources.
# A total that mixes a measurement with an estimate IS an estimate — the weakest
# contributor names the whole, because claiming otherwise is how an undated guess
# gets displayed as a fact.
_BASIS_RANK = {"measured": 0, "declared": 1, "estimate": 2}


def _fetch_progress(job: dict) -> dict:
    """Requests fetched, what that is a fraction OF, and where the total came from.

    THE ONE PLACE this is computed. The panel's bar, its counters and the web
    Jobs page all read this, so they cannot drift into disagreeing about how far
    along a crawl is — and there is exactly one definition of the numerator to
    get wrong.

    `progress_total` (the number of SOURCES) is not this and never was: a
    one-source job is 0/1 for its whole duration, which is the 0% the owner
    watched for 18 minutes while 1,030 requests succeeded behind it. Sites done
    remains reported, separately and honestly, as its own count.

    `expected` is None when nothing knows the total — a source's first ever
    crawl. Callers MUST render that as unknown; a bar drawn at 0% against it is
    the original defect.
    """
    counters = job.get("counters") or {}
    slots = counters.get("sources") or {}
    # Sources already merged at their boundary, plus whatever the ones still
    # fetching have counted so far. A finished source is in the merged total, so
    # its slot is deliberately not added again.
    merged = int(counters.get("requests") or 0)
    in_flight = sum(int((slot or {}).get("requests") or 0)
                    for slot in slots.values()
                    if (slot or {}).get("state") == "fetching")
    requests = merged + in_flight

    expectations = [slot for slot in slots.values()
                    if slot and slot.get("expected")]
    unknown = [key for key, slot in slots.items()
               if not (slot or {}).get("expected")]
    expected = sum(int(slot["expected"]) for slot in expectations) or None
    basis = None
    as_of = None
    if expected is not None:
        basis = max((slot.get("basis") or "estimate" for slot in expectations),
                    key=lambda name: _BASIS_RANK.get(name, 2))
        # The OLDEST date among the estimates, because an estimate is only as
        # fresh as its stalest part.
        dates = sorted(slot["as_of"] for slot in expectations if slot.get("as_of"))
        as_of = dates[0] if dates else None
    return {
        "requests": requests,
        "expected": expected,
        "basis": basis,               # measured | declared | estimate | None
        "as_of": as_of,               # the estimate's date, when it is one
        # Sources with no denominator at all. Named so the panel can say which
        # site it cannot predict rather than quietly leaving it out of the total.
        "unknown_sources": sorted(unknown),
        "sources": slots,
    }


def _queue_state(conn) -> dict:
    """Which jobs hold the worker, and which wait behind them, in firing order.

    The engine runs up to `capacity` jobs at once (jobs.job_capacity — the
    owner's "Sites crawled at the same time" setting). A second run waits only
    when that budget is full, and until now the panel said "queued" with no
    reason at all: the concurrency added in 63dc24b is WITHIN a job across its
    sources, so a crawl-behind-a-crawl looked like the parallel feature failing.

    Both facts are stated here, from the one place that knows them, so the panel
    can say "running alongside N others" or "waiting for a slot" and never
    disagree with what the worker will actually do.
    """
    from ..jobs import job_capacity

    capacity = job_capacity(conn)
    holders = conn.execute(
        "SELECT job_ref, source_keys FROM crawl_job "
        "WHERE status IN ('running','preparing','resuming','pausing','cancelling') "
        "ORDER BY job_id").fetchall()
    waiting = conn.execute(
        "SELECT job_ref, source_keys FROM crawl_job WHERE status = 'queued' "
        "ORDER BY job_id").fetchall()
    return {
        "capacity": capacity,
        "running": [{"job_ref": row[0], "source_keys": json.loads(row[1] or "[]")}
                    for row in holders],
        # Position 1 is the next job to start. A slot is free the moment fewer
        # than `capacity` jobs are running, and the worker fills it on its next
        # poll (half a second) — so a job whose position is within the free slots
        # is starting now, not waiting.
        "waiting": [{"job_ref": row[0], "source_keys": json.loads(row[1] or "[]"),
                     "position": index + 1}
                    for index, row in enumerate(waiting)],
    }


def _queued_behind(job: dict, queue: dict | None) -> dict | None:
    """What this queued job is waiting for, or None if it is not waiting.

    Everything here is a fact from the queue, never a reassurance: which jobs
    hold the budget, which sites they are crawling, this job's place in line, and
    whether a slot is already free for it (the worker starts it on the next
    poll). The panel turns it into a sentence; nothing invents a finish time for
    a job ahead, because that job's own denominator may be unknown and a
    made-up wait is worse than an honest "when a slot frees".
    """
    if queue is None or job["status"] != JobStatus.QUEUED.value:
        return None
    mine = next((item for item in queue["waiting"]
                 if item["job_ref"] == job["job_ref"]), None)
    if mine is None:
        return None
    free_slots = max(0, queue["capacity"] - len(queue["running"]))
    return {
        "position": mine["position"],
        "capacity": queue["capacity"],
        "running_count": len(queue["running"]),
        "running": queue["running"],
        # True when this job is within the free slots — it is not really waiting,
        # it starts on the next poll. The panel must not call that "queued".
        "starting_now": mine["position"] <= free_slots,
    }


#: WHAT EACH KIND'S `progress` PAIR COUNTS. A kind absent from here counts sources,
#: which is what the pair originally meant and still means for a price crawl -- and a
#: price crawl is now the only kind absent. The listing crawl was missing from this table
#: and does NOT count sources: it writes cells (`directoryjob.py:18`, `:283`), so a
#: finished listing crawl read "56 of 56 source(s)" against one source -- the same defect
#: this table exists to remove, left in place for the third runner. It also regressed the
#: mini-player, which said "starting…" for that job before this page routed it here.
#:
#: KEYED ON THE JOB KIND AND NOT ON THE RUNNER, because this is the wire contract: the
#: panel draws whatever word arrives, and `jobsview.progressLine` deliberately has no
#: opinion of its own about what a job counts.
#: AND THE KINDS ARE READ FROM THE MODULES THAT DEFINE THEM, not re-typed here.
#: `test_the_two_collecting_kinds_are_named_once` caught the literals within the hour:
#: issue 792 happened because two readers held the same fact and only one was widened,
#: and a third place spelling a kind out as a string literal is how that repeats. That
#: guard reads this file as TEXT, so quoting the literal even in a comment trips it --
#: which it did, and the comment is why this sentence names none.
PROGRESS_UNITS: dict[str, str] = {
    "organization_enrichment": "organizations",
    # `profilejob.py:29` -- "progress is counted in PAGES", and `:296` writes
    # `progress_total = wanted * 2`, which is one page per locale per contractor.
    profilejob.JOB_KIND: "page(s)",
    # `datasetjob` counts page PAIRS: `approve` collapses the en/ar halves of one page,
    # so 469 pairs is 938 stored readings and neither number is the other.
    datasetjob.JOB_KIND: "page pair(s)",
    # `directoryjob.py:18` -- "progress is counted in cells", and `:283` writes
    # `progress_total=cells`. Its own sentences already use this word (`:288`, `:479`).
    directoryjob.JOB_KIND: "cell(s)",
}

#: THE KINDS THAT DECLARE A UNIT AND WHOSE PAIR IS STILL `create_job`'S SEED UNTIL A RUNNER
#: REPLACES IT, which is what `claimed` below is asking about. Those three crawl runners
#: write their own total at PREPARING or later, so before that the pair genuinely counts
#: SOURCES and naming a runner's unit over it would be a lie about the seed.
#:
#: A PRICE CRAWL IS SEEDED TOO AND IS STILL NOT LISTED, because it never stops counting
#: sources -- it declares no unit above, so the question below never reaches it and
#: listing it would only suggest it might one day answer differently.
#:
#: `organization_enrichment` IS DELIBERATELY ABSENT. Its total is written at CREATION
#: (`enrichment/service.py:1173-1176`), not by a runner, so the seed is never what a
#: reader sees. Treating it like the others made its unit conditional on a heuristic that
#: cannot hold for it: an update run finding ONE changed organization has
#: `total == len(source_keys) == 1` -- an enrichment job carries exactly one source key,
#: always -- so a true "0 of 1 organizations" became "0 of 1 source(s)" until the job
#: finished. That was unconditional before this page existed, and this keeps it so.
SEEDED_UNTIL_A_RUNNER_CLAIMS_IT = frozenset({
    profilejob.JOB_KIND, datasetjob.JOB_KIND, directoryjob.JOB_KIND,
})


def _job_view(job: dict, queue: dict | None = None) -> dict:
    """The shape the side panel polls: aggregated progress only (spec 25) — never
    raw records, and everything needed to redraw the mini-player from scratch
    after the panel was closed."""
    total = job.get("progress_total") or 0
    done = job.get("progress_done") or 0
    # WHOSE NUMBER THIS IS, WHICH DECIDES WHETHER ITS UNIT MAY BE NAMED AT ALL.
    #
    # `create_job` seeds `progress_total` with the number of SOURCES, and that is a
    # true statement about a job nobody has picked up yet: 0 of 1 source. The runner
    # replaces it with its own count later -- `profilejob` in the same UPDATE that
    # sets PREPARING, `datasetjob` not until its first page pair closes, and never at
    # all for an interpretation that finds no pairs to read.
    #
    # So a kind's unit describes the RUNNER's number and is a lie about the seed:
    # declared unconditionally, a queued sweep read "0 of 1 page(s)" for a job that
    # was about to fetch 938. Naming the unit only once the seed is gone leaves the
    # queued row saying "0 of 1 source(s)", which is what that pair still means.
    #
    # A MULTI-SOURCE JOB WHOSE RUNNER HAPPENS TO COUNT EXACTLY AS MANY PAGES AS IT HAS
    # SOURCES, at zero done, is read as unclaimed for that one poll. Both numbers are
    # the same there, so the row states the right figure under the wider word.
    #
    # AND ONLY FOR THE KINDS WHOSE PAIR IS A SEED AT ALL. Asking this of a kind that
    # never had one silently withdrew a unit that used to be unconditional; see
    # SEEDED_UNTIL_A_RUNNER_CLAIMS_IT.
    seed = not done and total == len(job.get("source_keys") or [])
    claimed = job.get("job_kind") not in SEEDED_UNTIL_A_RUNNER_CLAIMS_IT or not seed
    fetch = _fetch_progress(job)
    if job.get("job_kind") == tenderjob.JOB_KIND:
        # A TENDER CRAWL'S UNIT MOVES WITH ITS PHASE (#1701, row 19): areas, then pages;
        # and the bar says what its total was counted from (row 18). NOT WHILE THE PAIR IS
        # STILL THE SEED: queued, it is `create_job`'s one source, and naming its unit said
        # "0 of 1 areas" for as long as it waited (the merge gate of #1996). Its unit is
        # not a `PROGRESS_UNITS` entry, so it asks the seed question here, not by joining
        # SEEDED_UNTIL_A_RUNNER_CLAIMS_IT.
        unit = None if seed else tenderjob.progress_unit(job)
        if fetch["basis"] == "declared":
            fetch["counted_from"] = tenderjob.COUNTED_FROM
    else:
        unit = PROGRESS_UNITS.get(job.get("job_kind")) if claimed else None
    return {
        "job_ref": job["job_ref"],
        "job_kind": job.get("job_kind", "crawl"),
        "status": job["status"],
        "run_mode": job["run_mode"],
        "source_keys": job["source_keys"],
        "current_source_key": job["current_source_key"],
        "stage": job["stage"],
        # WHAT THIS PAIR COUNTS, PER KIND, AND IT IS NOT ALWAYS SITES.
        #
        # It began as sites done -- 0/1 is a true statement about a one-source crawl
        # where "0%" was not -- and `organization_enrichment` already declared its own
        # unit here. The two kinds this warehouse actually runs write something else
        # into the same pair and said so nowhere: `profilejob` counts PAGES
        # (`progress_total = wanted * 2`) and `datasetjob` counts page PAIRS.
        #
        # MEASURED ON HIS LIVE ENGINE, 2026-09-10. `GET /api/jobs` for every
        # `profile_crawl` and `dataset_interpret` job returns `fetch.requests = 0` and
        # `fetch.expected = null` -- neither runner is among `record_source_fetch`'s
        # callers -- so a reader falls through to this pair and had nothing to name it
        # by. The Jobs page then printed "150 of 150 source(s)" for a 150-page sweep and
        # "469 of 469 source(s)" for 469 page pairs, against 12 registered sources: two
        # orders of magnitude out, in the one unit he can check himself.
        #
        # DECLARED HERE RATHER THAN GUESSED IN THE PANEL, because the runner that writes
        # the number is the only thing that knows what it counted -- and a second guess
        # in the reader is how `organization_enrichment` came to be the only kind that
        # said so.
        "progress": {
            "done": done,
            "total": total,
            **({"unit": unit} if unit else {}),
        },
        # PAGES fetched against a stated denominator — what the bar draws.
        "fetch": fetch,
        # Why this job is not moving, when it is not. None for the job that holds
        # the worker and for anything already finished.
        "queued_behind": _queued_behind(job, queue),
        "counters": job["counters"],
        "created_at": job["created_at"],
        "started_at": job["started_at"],
        "finished_at": job["finished_at"],
        "last_heartbeat_at": job["last_heartbeat_at"],
        "error_summary": job["error_summary"],
    }


def _today() -> str:
    """Today's date, as the retention cutoffs measure from.

    A single function so a test can freeze it, rather than each caller reaching
    for the clock and drifting apart across a midnight boundary.
    """
    from datetime import datetime

    return datetime.now(UTC).date().isoformat()


def _source_keys(body: dict) -> list[str]:
    """Read source_keys/source_key off a request body, refusing an empty pick.

    Refusing here means a destination action can never be dispatched with an
    empty selection and then report a cheerful "0 rows written".
    """
    body = body or {}
    keys = body.get("source_keys") or body.get("source_key") or []
    keys = _csv(keys) if not isinstance(keys, list) else [str(k) for k in keys if str(k).strip()]
    if not keys:
        raise HTTPException(status_code=400, detail="source_keys is required")
    return keys


def _run_mode(body: dict) -> RunMode:
    """A request's `run_mode`: an update when none is named, a 400 naming the modes when it
    is not one. ONE PARSE FOR `POST /api/jobs`' TWO PATHS, the tender one and the rest (the
    merge gate of #1996), each calling it where its own order of refusals puts it."""
    try:
        return RunMode(body.get("run_mode", RunMode.UPDATE.value))
    except ValueError:
        raise HTTPException(status_code=400, detail="run_mode must be "
                            f"{[m.value for m in RunMode]}") from None


def _csv(value) -> list[str]:
    """Accept a comma/space list or an actual list from the form."""
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [part.strip() for part in str(value or "").replace(",", " ").split() if part.strip()]


def _entry_from_form(form: dict) -> SourceEntry:
    """Build (and validate) a SourceEntry from the add-source form fields."""
    extract = {
        "kind": form.get("kind", ExtractKind.PRODUCT_PRICES.value),
        "scope": form.get("scope", ExtractScope.CENSUS.value),
    }
    materials, regions = _csv(form.get("materials")), _csv(form.get("regions"))
    if materials:
        extract["materials"] = materials
    if regions:
        extract["regions"] = regions
    # An EDIT arrives as the whole existing entry merged with the changed
    # fields, so it carries `extract` as the manifest stores it — a list — and
    # not the form's flat kind/scope. Rebuilding from the defaults here would
    # quietly rewrite a commodity source into product_prices/census and drop
    # its materials and regions, on an edit that only renamed the shop.
    existing = form.get("extract")
    if isinstance(existing, list) and existing and "kind" not in form and "scope" not in form:
        extract = existing
    data = {
        "source_key": (form.get("source_key") or "").strip().upper(),
        "source_name": (form.get("source_name") or "").strip(),
        # Both keys, or a site added through the form with an Arabic name
        # has nowhere to put it. The form collects English as the primary
        # name (required) and Arabic beside it when the site has one.
        "source_name_ar": (form.get("source_name_ar") or "").strip(),
        "base_url": (form.get("base_url") or "").strip(),
        "family": form.get("family"),
        "cadence": form.get("cadence", Cadence.DAILY.value),
        "authority": form.get("authority", Authority.SHOP.value),
        "fetcher": form.get("fetcher", Fetcher.HTTP.value),
        "default_region": (form.get("default_region") or "*").strip() or "*",
        "vat_mode": form.get("vat_mode", VatMode.INCLUSIVE.value),
        "active": bool(form.get("active", False)),
        "extract": extract if isinstance(extract, list) else [extract],
    }
    currency = (form.get("currency") or "").strip()
    if currency:
        data["currency"] = currency
    # Advanced blocks (spec 11): persisted rather than silently dropped, so the
    # form never collects something it then throws away.
    fallbacks = _csv(form.get("fallback_families"))
    if fallbacks:
        data["fallback_families"] = fallbacks
    if form.get("auth_required"):
        data["auth_required"] = True
    if form.get("fold_variants"):
        data["fold_variants"] = True
    identity = {k: v for k, v in (form.get("identity") or {}).items() if v not in (None, "")}
    if identity:
        data["identity"] = identity

    # EVERYTHING ELSE THE MODEL HAS, carried rather than dropped. The block
    # above names seventeen fields and normalises them; SourceEntry has
    # twenty-nine, and an EDIT arrives as the whole stored entry merged with the
    # changed ones — so the twelve unnamed were rebuilt out of existence every
    # time the panel saved a rename. Measured, not guessed: api, brand,
    # default_language, max_drop_pct, min_expected_rows, notes, robots,
    # robots_custom, tax, taxonomy, unit_charter, user_agent.
    #
    # `user_agent` alone breaks a source outright — Zid 403s a non-browser
    # client, which is why that field exists — and `unit_charter` is days of
    # measured per-source rules. manifest_io.py already carries the same warning
    # about the WRITER, and was fixed there; the fields never reached it,
    # because they were gone before update_source was called.
    for field in SourceEntry.model_fields:
        if field not in data and field in form:
            data[field] = form[field]
    # The site's own address is refused HERE as well as by the model, so the panel
    # reads the one sentence and not pydantic's report of it.
    checked_host(data.get("base_url"))
    return SourceEntry.model_validate(data)

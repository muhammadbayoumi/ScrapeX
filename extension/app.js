// ScrapeX control panel — the single always-available UI (Chrome side panel).
//
// The panel is a REMOTE CONTROL: it queues jobs and polls. The engine (local
// Python) owns execution, so closing this panel never stops a run and reopening
// reconnects to whatever is already in flight.
//
// Scraped and user-entered values are UNTRUSTED: everything interpolated into
// markup goes through esc(), and content spans use unicode-bidi:plaintext so
// Arabic renders right-to-left without disturbing the English chrome around it.
import { checkEngine, getBackend, setBackend } from "./engine.js";
import { autostartStatus, checkStartup, ping, setAutostart, startEngine, upgradeDatabase } from "./transport.js";
import { capabilityProblem, deployedFrom, installedVersion, CAPABILITY_REPORTING_SINCE, isOlder } from "./version.js";
import { PROTOCOL_VERSION } from "./transport.js";
import { ENGINE_CANDIDATES, latestEngineRelease } from "./releases.js";
import {
  jobsCountLine, jobsNoun, domainOf, filterOptions, isSettled, jobLabel, jobLead, jobMatches,
  NO_LOG_LINE, statusChangeLine,
  jobWaitingLine, liveJob, menuControls, noResultsLine, observeRate, othersLine,
  primaryControl, progressFraction, progressLine, recentRate, refusalLine, sourceOf,
  sourceMatches, sourceTitle, statusLook, statusWords, summaryClass, timeLine,
} from "./jobsview.js";
import {
  getToken, accountFor, authorize, forgetToken, revokeToken, SIGNIN_WORDS, signsIn,
  fullText,
} from "./identity.js";
import {
  clearCurrentAccount, forgetAccount, readAccounts, rememberAccount,
} from "./accounts.js";
import {
  backUp, blobSource, fetchPanelPack, readLatestInPieces,
  FOLDER_NAME, KEEP, folderId, listing, readLatest, verifyLatest,
} from "./drive.js";
import { readPanelPack, datasetSummaries } from "./bundleview.js";
import {
  ensureFolder, ensureSpreadsheet, fileState, openChosen, restoreFile, writeTab,
  DEFAULT_WORKBOOK, SHEET_FOLDER,
} from "./sheets.js";
import {
  CHECK_KEY, LINK_KEY, NOT_CHECKED, NO_LINK, PUBLISH_STEPS, RECREATED_LINK, SAVED_HINT, STORE_KEY, addInLink,
  armAlarm, checkSavedLink, isLocked, linkNeedsAttention, linkText, outcomeOf, readEnginePage,
  readStored, refusalText, saveLink, sheetNote, sheetStatus, updateSheet, withLink,
  writeCheck, writeLink, writeStored,
} from "./ratesheet.js";
import {
  DS_ALARM, DS_PERIOD_MINUTES, DS_AUTO_KEY, DS_CHECK_KEY, DS_ENGINE_KEY, DS_LINK_KEY, DS_MESSAGE, DS_PUBLISH_STEPS,
  DS_RECREATED, DS_SAVED_HINT, DS_STORE_KEY, dieselLinkNeedsAttention, dieselLinkText,
  dieselRefusalText, dieselStatus, readDieselStored, saveDieselLink, writeDieselAuto,
  writeDieselLink,
} from "./dieselsheet.js";
// `deadlineForLocalRequest` and `fetchWithDeadline` left with the request path
// they belonged to; backend.js is their only caller now.
import { afterIdle, afterNextPaint, isTimeoutError, markStartup, STARTUP_DEADLINES }
  from "./startup.js";
// Where the engine is, and how this page asks it — shared with the Console and
// the Data page rather than private to the panel. The panel calls it by the
// shared name: an import alias would read differently in the DOM harness, which
// flattens modules by stripping imports and relies on the names matching.
import {
  abortBackend, activateBackend, api, backendBase, backendGeneration,
  backendSignal, del, pageController, post, sendBundleChunk,
  whenBackendChanges, bytes, raw, sourceFor,
} from "./backend.js";

const $ = (id) => document.getElementById(id);
// Called by renderSchemaLag since c4ea06b and DEFINED NOWHERE until now, so the
// banner that tells the owner his database is behind the engine threw
// ReferenceError instead of rendering -- and only ever in the one situation it
// exists for. Nothing caught it: the early return above it means the normal
// case never reaches these lines, and no test supplied a pending migration.
const el = (tag, className = "", text = "") => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
};
const esc = (v) => String(v ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const iconHref = (name) => `#${name}`; // app.html's inline symbols (issue 1110, #1056)
const icon = (name, className = "") =>
  `<svg class="sx-icon ${className}" aria-hidden="true">` +
  `<use href="${iconHref(name)}"></use></svg>`;
// THE ONE GLYPH MAP (design/glyph-map.json, #1056): which glyph each Workspace
// destination and each Engine-page candidate draws. app.html carries it beside
// its sprite, so it is here before this module runs. The engine still sends an
// `icon` per destination for panels older than the map; this panel never reads
// it, because the engine's id would be resolved against THIS panel's sprite, and
// a use element at an id the sprite lacks draws nothing. A key the map does not know
// (a destination from a newer engine) draws the map's declared fallback, which is
// null: no glyph and no use element at all, only the empty slot the glyph would
// fill, so the row's label stays in its column. A glyph is text read out of the
// DOM, so it goes through esc() where it meets markup.
const GLYPH_MAP = JSON.parse($("glyph-map").textContent);
// Own keys only: a key is engine data, and `constructor` is on every object.
const glyphFor = (table, key) => {
  const glyph = Object.hasOwn(GLYPH_MAP[table], key) ? GLYPH_MAP[table][key]
    : GLYPH_MAP.fallback;
  return glyph ? icon(esc(glyph)) : '<span aria-hidden="true"></span>';
};

// These two count the PANEL's own in-flight work — an engine check it is
// waiting on, an account lookup it is waiting on — so they stayed here when the
// backend's address and lifetime moved to backend.js. A second page has its own.
let accountGeneration = 0;
let engineGeneration = 0;

// The engine check in flight cannot outlive the backend it was asked of. This
// bump used to sit inside `activateBackend`; it is registered from here now, so
// backend.js does not have to know about a counter that is none of its business.
whenBackendChanges(() => { engineGeneration += 1; });

function out(id, html, cls) {
  $(id).innerHTML = html ? `<span class="${cls || ""}">${html}</span>` : "";
}
async function openTab(path) { chrome.tabs.create({ url: (await backendBase()) + path }); }
async function probeEngine() {
  return checkEngine({backend: await backendBase(), signal: backendSignal()});
}

// ---- state ----------------------------------------------------------------
const state = {
  sources: [], selected: new Set(), filter: "", sourceFilter: "",
  editingSourceKey: null,
  // THE KEY HIS CHOICES ARE FILED UNDER (#1584): a price source's own key, or a
  // dataset or directory card's SITE key -- `contractors` is muqawil_org's dataset,
  // and his choices are about the site. `sourceRules` is GET /rules' last answer.
  editingRulesKey: null, sourceRules: null,
  // GET /api/schedules by source key, for the schedule labels (#1596).
  schedules: null,
  job: null, jobRef: null, logs: [], logSignature: null, logAtBottom: true,
  // A Start press the engine has not answered yet (`startRun`).
  starting: false,
  // EVERY JOB NOT SETTLED, from the same tick `job` was adopted from. `job` is the one
  // doing the work; a queued or paused job of a selected source is in here only.
  activeJobs: [],
  financeRates: [], financeSavedSettings: null, financeStatus: null,
  engineUp: false, engineState: "checking",
  // The two versions and what the engine says it deploys. `versionReport` is
  // null for an engine too old to publish one, which is NOT the same as an
  // engine that has not been asked yet — every reader of it checks
  // state.engineVersion too, so silence is never read as a refusal.
  // Chrome holds the token; this is the copy the panel lends onward, and
  // it is never written to storage.
  token: "", account: null, accountStatus: null,
  // Whether `token` came from getAuthToken, Chrome's primary account, rather than the
  // web flow: only for that account does the next open sign in again by itself, which
  // is what a failed revoke must say (#1544).
  tokenFromChrome: false,
  // A grant without drive.file the last answer held. Under #858's option (a) it is
  // not a sign-in, and the next press drops it from Chrome's cache first, or Chrome
  // hands the same grant back without asking (identity.js ensureScope's step).
  partialToken: "",
  // The DIRECTORY, not a keyring: who this browser has seen, read from
  // chrome.storage.local by accounts.js. It holds names and addresses the panel
  // already paints and never a credential — the owner's ruling of 2026-08-11.
  accounts: [], currentAccountId: "",
  // Card state. `openAccountMenu` holds an id rather than a boolean so "exactly
  // one menu open" is a property of the state instead of a rule the handlers
  // have to remember to keep.
  accountsExpanded: true, openAccountMenu: null, pendingRemove: null,
  // ACCOUNTS KNOWN TO BE SIGNED OUT — not "accounts that are not the current
  // one". Signing in to a second account does not sign the first out of Google;
  // it only stops the panel ACTING as it, and a silent mint brings it straight
  // back. So an account is switchable until something proves otherwise: the
  // owner signed out of it, or a silent mint for it was refused.
  //
  // A SET IN MEMORY, NOT A FIELD ON DISK. accounts.js says adding to
  // REMEMBERED_FIELDS is a decision about what lands on storage, and this is
  // not a fact about the account — it is a fact about Google's session in this
  // browser right now, which is exactly as long as this panel lives.
  signedOutAccounts: new Set(),
  installedVersion: "", engineVersion: "", versionReport: null,
  // What the engine says it IS, as opposed to the number it advertises. `null`
  // means no engine has answered, or one answered that predates the field.
  engineBuild: null,
  // The SQLite the engine loaded, and its verdict on the WAL-reset bug; `null`
  // on the same two conditions.
  engineSqlite: null,
  // The Python the engine runs, and its verdict against the pin; `null` on the
  // same two conditions.
  enginePython: null,
  versionStatus: "pending",
  // null means the engine never said, which is a THIRD state and not a
  // mismatch: an engine built before the handshake moved here answers
  // nothing, and refusing it as incompatible would be a guess.
  engineProtocol: null, protocolMismatch: false,
  // WHICH DATABASE FILE THE RUNNING ENGINE HAS OPEN, and "" until one has said.
  // `/api/health` does not carry it and is deliberately not asked to; this is
  // filled from `GET /api/storage` once per engine. Empty is NOT a verdict about
  // the warehouse — the status line says nothing about it until this is known,
  // because a wrong reassurance here is the whole defect (see
  // `runningEngineSummary`).
  //
  // TWO SCREENS READ IT NOW: the Engines status summary, and the Databases row
  // in the Settings runtime grid, which cannot say Healthy about a path it has
  // not seen. So it is also filled by `loadStorage` on entry to Settings, off
  // the read that screen already makes.
  warehousePath: "",
  // WHAT THE NATIVE HELPER SAID WHEN NO ENGINE ANSWERED (#1556's N4): null until
  // the Engine page asks; then {kind: "ok", version} or {kind} for a refusal
  // (`absent`, `forbidden`, `crashed`, `timeout`). It tells "no engine here" from
  // "an engine here, stopped". Kept across a re-check, so the page keeps the last
  // answer while it asks again; dropped when an engine answers.
  engineHelper: null,
  // WHAT THE RELEASE FEED SAID, for the sentence that offers Download: its state
  // (`ok`, `none`, `offline`, `unreadable`, or "" before it is read) and whether it
  // names an installer the panel can hand to Chrome.
  releaseState: "",
  releaseInstallable: false,
};

// ---- views ----------------------------------------------------------------
// (one comment line, used to prove the CI split picks the extension gate)
const VIEWS = [
  // profile and engines lead: the agreed shape opens on "who am I" and "what is
  // installed" before anything can be run. console is the owner build's page and
  // is removed from the published one — see docs/PLATFORM-PLAN.md Decision 20.
  "profile", "engines", "database",
  // `jobs` SITS BEFORE `run` HERE FOR THE SAME REASON IT DOES IN THE RAIL: his ruling
  // of 2026-09-09, and this list is the order a reader of the file sees.
  "source", "jobs", "schedules", "run", "data", "sources", "source-edit", "appearance", "finance",
  "console", "settings",
  // A sub-view of Profile, like source-edit is of Sources: no rail button, and
  // showView maps it back to the Profile rail entry below. A name here with no
  // matching #view-<name> section takes down every navigation, so the two move
  // together.
  "manage-account",
  // A sub-view of Engine, reached from a catalogue row. Same contract as the two
  // above: no rail button, and showView maps it back to the Engine rail entry.
  "engine-detail",
];
// The panel's own pages, left out of the Workspace menu because the rail carries
// them. Their rail tab draws the map's glyph for the destination: its use element
// in app.html carries data-glyph-destination, and tools/sync_design_assets.py
// writes its href from design/glyph-map.json (#1056).
const PANEL_DESTINATIONS = new Set(["data", "settings"]);
// The local fallback keeps every web page reachable even while the engine is
// stopped. When /api/ui responds, its canonical navigation replaces this copy.
// NO GLYPHS HERE, and none read from /api/ui either: each row draws the map's
// glyph for its key (glyphFor, #1056).
const WORKSPACE_NAVIGATION_FALLBACK = [
  {key: "overview", label: "Overview", path: "/", group: "Browse",
    description: "Sources and warehouse totals."},
  {key: "data", label: "Data", path: "/data", group: "Browse",
    description: "Browse, search, and arrange saved records."},
  {key: "changes", label: "Changes", path: "/changes", group: "Browse",
    description: "Recent price and availability changes."},
  {key: "history", label: "Crawl history", path: "/history", group: "Browse",
    description: "Past runs and their outcomes."},
  {key: "review", label: "Review queue", path: "/review", group: "Browse",
    description: "Resolve proposed record matches."},
  {key: "jobs", label: "Jobs", path: "/jobs", group: "Automation",
    description: "Start and monitor collection jobs."},
  {key: "schedules", label: "Schedules", path: "/schedules", group: "Automation",
    description: "Review automatic collection times."},
  {key: "sync", label: "Google Sheets Synchronization", path: "/sync", group: "Outputs",
    description: "Synchronize saved data with Google Sheets and Drive."},
  {key: "exports", label: "Exports", path: "/exports", group: "Outputs",
    description: "Create and configure Excel exports."},
  {key: "logs", label: "Logs", path: "/logs", group: "System",
    description: "Inspect detailed job activity."},
  {key: "data-model", label: "Data Model", path: "/data-model",
    group: "System", description: "Tables, relationships, and how data moves."},
  {key: "schema", label: "Schema", path: "/schema", group: "System",
    description: "What every column means and who fills it."},
  {key: "settings", label: "Settings", path: "/settings", group: "System",
    description: "Runtime, storage, and policy."},
];

function renderWorkspaceNavigation(navigation) {
  const destinations = (navigation || WORKSPACE_NAVIGATION_FALLBACK)
    .filter((destination) => !PANEL_DESTINATIONS.has(destination.key));
  const box = $("workspace-links");
  const groups = new Map();
  destinations.forEach((destination) => {
    const group = destination.group || "Workspace";
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(destination);
  });
  box.innerHTML = [...groups.entries()].map(([group, items]) =>
    `<section class="workspace-menu-group" aria-labelledby="workspace-group-${
      esc(group.toLowerCase())}">
      <h3 id="workspace-group-${esc(group.toLowerCase())}">${esc(group)}</h3>
      ${items.map((destination) =>
        `<button type="button" class="workspace-destination" data-workspace-key="${
          esc(destination.key)}" data-workspace-path="${esc(destination.path)}">
          ${glyphFor("destinations", destination.key)}
          <span class="workspace-destination-copy">
            <strong>${esc(destination.label)}</strong>
            <small>${esc(destination.description || "Open in Workspace")}</small>
          </span>
          ${icon("material-open-in-new", "sm")}
        </button>`).join("")}
    </section>`).join("");
  box.querySelectorAll("[data-workspace-path]").forEach((button) =>
    button.addEventListener("click", () => {
      openTab(button.dataset.workspacePath);
      closeWorkspaceMenu(true);
    }));
}

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
let workspaceFocusFrame = null;

function positionRailIndicator(button, immediate = false) {
  if (!button) return;
  const rail = document.querySelector("nav.side-rail");
  const indicator = $("rail-indicator");
  rail.querySelectorAll(".rail-item").forEach((item) => {
    item.classList.toggle("is-rail-active", item === button);
  });
  if (immediate) indicator.style.transition = "none";
  rail.style.setProperty("--rail-indicator-y", `${button.offsetTop}px`);
  rail.classList.add("rail-ready");
  if (immediate) requestAnimationFrame(() => { indicator.style.transition = ""; });
}

function openWorkspaceMenu() {
  if (workspaceFocusFrame !== null) cancelAnimationFrame(workspaceFocusFrame);
  $("workspace-menu").classList.add("is-open");
  $("workspace-backdrop").classList.add("is-open");
  $("workspace-menu").setAttribute("aria-hidden", "false");
  $("workspace-toggle").setAttribute("aria-expanded", "true");
  positionRailIndicator($("workspace-toggle"));
  workspaceFocusFrame = requestAnimationFrame(() => {
    workspaceFocusFrame = null;
    if ($("workspace-toggle").getAttribute("aria-expanded") === "true") {
      $("workspace-links").querySelector("button")?.focus();
    }
  });
}

function closeWorkspaceMenu(returnFocus = false) {
  if (workspaceFocusFrame !== null) {
    cancelAnimationFrame(workspaceFocusFrame);
    workspaceFocusFrame = null;
  }
  const wasOpen = $("workspace-toggle").getAttribute("aria-expanded") === "true";
  $("workspace-menu").classList.remove("is-open");
  $("workspace-backdrop").classList.remove("is-open");
  $("workspace-menu").setAttribute("aria-hidden", "true");
  $("workspace-toggle").setAttribute("aria-expanded", "false");
  if (wasOpen) {
    positionRailIndicator(document.querySelector(
      'nav.side-rail button[data-view][aria-current="page"]'));
  }
  if (returnFocus && wasOpen) $("workspace-toggle").focus();
}

// The rail's Profile button wears whoever is signed in. M1 owns the sign-in and
// will call this with the account's `picture`; everything below it is already
// real, so M1 adds a caller and not a feature.
//
// A photo that fails to load must not leave a blank hole where a button was —
// Google's avatar URLs expire, and the panel is often opened offline — so the
// fallback comes back on `error` rather than being trusted to have worked.
function setProfileAvatar(url) {
  const photo = $("profile-avatar");
  const fallback = $("profile-avatar-fallback");
  if (!photo || !fallback) return;
  const wear = (showPhoto) => {
    photo.classList.toggle("hidden", !showPhoto);
    fallback.classList.toggle("hidden", showPhoto);
  };
  if (!url) {
    photo.removeAttribute("src");
    wear(false);
    return;
  }
  photo.onerror = () => { photo.removeAttribute("src"); wear(false); };
  photo.onload = () => wear(true);
  photo.src = url;
}

function showView(name, animate = true) {
  const current = VIEWS.find((view) => !$(`view-${view}`).classList.contains("hidden"));
  // Which RAIL entry stays lit. A sub-view has no button of its own, and
  // without an entry here every rail button loses aria-current and tabIndex,
  // leaving the rail with no keyboard entry point at all.
  const SUB_VIEW_RAIL = {"source-edit": "sources", "manage-account": "profile",
                         "engine-detail": "engines"};
  const navigationName = SUB_VIEW_RAIL[name] || name;
  runModeSelectUi?.close();
  closeWorkspaceMenu();
  // BUG FIXED HERE, introduced with the accounts card and merged in PR 168.
  // (Written without the number sign: the colour-literal guard reads a hash
  // followed by three hex digits as a colour, and 168 qualifies.)
  // state.openAccountMenu survived navigation, and while it was set the
  // capture-phase Escape handler swallowed Escape on EVERY other view. Nothing
  // was visibly open, so the only symptom was Escape quietly doing nothing
  // somewhere else entirely.
  closeAccountMenu();
  for (const v of VIEWS) $(`view-${v}`).classList.toggle("hidden", v !== name);
  const activeButton = document.querySelector(
    `nav.side-rail button[data-view="${navigationName}"]`);
  document.querySelectorAll("nav.side-rail button[data-view]").forEach((b) => {
    const selected = b.dataset.view === navigationName;
    b.setAttribute("aria-selected", String(selected));
    b.tabIndex = selected ? 0 : -1;
    if (selected) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  positionRailIndicator(activeButton, !animate);
  if (animate && current !== name && !reduceMotion.matches) {
    $(`view-${name}`).animate(
      [
        {opacity: 0, transform: "translateY(8px)"},
        {opacity: 1, transform: "translateY(0)"},
      ],
      {duration: 180, easing: "cubic-bezier(.2,.8,.2,1)"},
    );
  }
  const main = document.querySelector("main");
  if (main.scrollTop) {
    main.scrollTo({top: 0, behavior: reduceMotion.matches ? "auto" : "smooth"});
  }
  if (name === "database") loadDatabase();
  if (name === "jobs") loadJobs();
  if (name === "schedules") schedulesPage.loading = loadSchedulesPage({ sourcesToo: true });
  if (name === "data") loadDatasets();
  if (name === "sources") loadSources();
  if (name === "console") loadDieselSheet();
  if (name === "finance") {
    loadGoogleFinance();
    loadExchangeRateSheet();
  }
  if (name === "settings") {
    ensureTimeZoneControl();
    loadStorage();
    // THE OUTPUTS LIST LIVES ON THIS SCREEN AND WAS LOADED FROM THE OTHER ONE.
    // `loadOutputs` had exactly one caller — loadRunDestination — which returns
    // early unless the current view is "run" AND the engine is up. So the
    // destinations panel here showed its loading skeleton forever to anyone who
    // opened Settings without first visiting Run, and there was nothing on the
    // screen to say why. Found on 2026-08-11 while reading the panel to wire
    // Drive into it; guarded by test_every_screen_loads_what_it_shows.
    loadOutputs();
  }
  if (name === "run") {
    loadRunDestination();
    maybeRenderAutostart();
  }
  if (name === "source") loadCurrentPage();
  if (name === "engines") renderEngines();
  if (name === "manage-account") loadManageAccount();
  showBuildOnOpen(name);
}

function currentViewName() {
  return VIEWS.find((view) => !$(`view-${view}`).classList.contains("hidden")) || "";
}

/** Is the database behind the code that is reading it?
 *
 * ONE SHAPE, TWO READERS, AND THEY HAVE TO AGREE. `renderSchemaLag` draws the
 * banner that names the pending migrations and the button that applies them; the
 * Databases row refuses to call a lagging database Healthy. Two hand-written
 * copies of `lag.pending.length` would be two chances for the row to reassure
 * over a banner that is warning — which is the one failure this file's whole
 * Databases branch exists to end.
 */
const schemaIsBehind = (lag) => Boolean(lag && lag.pending && lag.pending.length);

// ---- runtime status --------------------------------------------------------
//
// EVERY ROW STATES ITS OWN TONE, and it used to be guessed back out of the words
// it had just written: `/Stopped|Unknown|Needs attention/i.test(value)`, with
// everything else falling through to GREEN. That is a renderer whose default is
// reassurance — any new phrase, however alarming, that failed to contain one of
// three hard-coded words rendered as ready, and the whole of this file's subject
// is a panel reassuring its owner about something it had not checked. A colour
// re-derived from a string is that same defect one layer down, waiting for the
// next wording. So the verdict and its colour are ONE object now and the
// renderer copies the colour rather than inferring it.
//
// `ready` AND `warning` ARE THE ONLY TWO THE TILE PAINTS (`extension/app.css`,
// `.engine-component[data-tone="ready"|"warning"]`); anything else, `neutral`
// included, gets the plain grey tile, which is what "no claim" looks like here.
const COMPONENTS = [
  ["Core service", "material-dns", (e) => (e.running
    ? {text: "Running", tone: "ready"} : {text: "Stopped", tone: "warning"})],
  ["Python runtime", "material-settings", (e) => (e.running
    ? {text: "Ready", tone: "ready"} : {text: "Unknown", tone: "warning"})],
  ["HTTP fetcher", "material-link", (e) => (e.running
    ? {text: "Ready", tone: "ready"} : {text: "Unknown", tone: "warning"})],
  // The engine creates and owns both databases; the panel only reports them. A
  // reachable engine sitting on an unusable database read as healthy from here.
  //
  // AND `Healthy` NOW HAS TO EARN THE WORD. It was one boolean — `databases.ok`,
  // which asks only "did the files open" — and for a whole working day it
  // answered yes about an empty 880,640-byte test database in `%TEMP%` while the
  // 2.1 GB warehouse sat unopened. Every part of that answer was true and the
  // sentence it formed was false. So the word is the CONJUNCTION of the four
  // questions it was always read as meaning, and any one of them false takes it
  // away:
  //
  //   the worker is alive         `e.running` — `worker_alive` from /api/health
  //   the databases opened        `e.databases.ok`
  //   the file is not disposable  `temporaryFolderIn(state.warehousePath)`
  //   the schema matches          `e.schema_lag`
  //
  // THE THIRD IS A HALF-ANSWER AND IS WRITTEN AS ONE. The panel cannot know
  // which path was CONFIGURED — nothing it is served carries the intent — but it
  // can know the case that actually happened, and here it MUST: the Engines
  // screen has refused this exact path as "Temporary database" since #992, and
  // this row sits on Settings. One panel calling a scratch folder Healthy on one
  // screen while another says "Not your data" about it is the contradiction
  // `updateEngineStatus` exists to make impossible, arriving through a second
  // screen instead.
  //
  // MEASURED, because the tile clips in silence: `.engine-component-copy small`
  // is `white-space: nowrap` with `text-overflow: ellipsis`, and the cell is
  // 172px at the 360px panel `tests/test_panel_dom.py` opens — 29 characters of
  // real text fit, 20 capital Ms do not. Every verdict below is inside that
  // except the engine's own failure detail, which is the payload and is left
  // whole.
  ["Databases", "material-storage", (e) => {
    // NOT RUNNING IS NOT A VERDICT ABOUT THE DATABASES, it is the absence of
    // one: `/api/health` is what carries `databases`, and a worker that is not
    // alive has said nothing about them. First, because everything below reads
    // an answer this branch proves we do not have.
    if (!e.running) return {text: "Unknown", tone: "warning"};
    // THE FILES THEMSELVES NEXT. Nothing further down is worth saying about a
    // database that did not open, and the engine's own detail is the only
    // sentence here that can name the fault.
    if (e.databases && !e.databases.ok) {
      return {text: `Needs attention — ${e.databases.detail}`, tone: "warning"};
    }
    // THE ENGINES SCREEN'S OWN WORDS, deliberately reused: the two surfaces are
    // read minutes apart and must never need reconciling. Ahead of the schema
    // check because it outranks it — a lagging schema is a database to repair,
    // a disposable folder is not his data at all.
    if (temporaryFolderIn(state.warehousePath)) {
      return {text: "Temporary database", tone: "warning"};
    }
    // The Run screen's banner says which migrations are pending and how to apply
    // them; this is the same fact in the width a grid cell has, so Settings
    // cannot read Healthy while that banner reads "Database is behind the
    // engine". Settings is the only screen where the lag is otherwise invisible.
    if (schemaIsBehind(e.schema_lag)) {
      return {text: "Behind the engine", tone: "warning"};
    }
    // AN ENGINE THAT REPORTED NO `databases` BLOCK AT ALL keeps the narrower
    // word it has always had. It is a build from before the block existed: it
    // said nothing about its databases, so neither does this — and "Ready" is
    // not "Healthy", which is the distinction the branch is for.
    //
    // BELOW THE TWO REFUSALS ABOVE, AND DELIBERATELY. The old code returned
    // "Ready" here the moment the block was missing, which would now let an old
    // build sit on a scratch folder wearing a green tile while the Engines
    // screen called the same path "Not your data" — the contradiction this
    // change exists to close, walking back in through the oldest branch. The
    // path and the schema are facts the panel holds on its own; neither is the
    // engine's to withhold by being old.
    if (!e.databases) return {text: "Ready", tone: "ready"};
    // THE PATH IS THE ONE QUESTION THAT CAN SIT UNANSWERED. It comes from
    // `GET /api/storage`, a different request from the health poll, which may
    // not have landed yet or may have failed outright. Saying Healthy here would
    // claim the file is his without having read its name — the incident exactly.
    // So the row states what it has and what it lacks, and wears the grey tile:
    // an unanswered question is not a fault, and a red one on every Settings
    // open before the answer lands is how a warning becomes furniture.
    if (!state.warehousePath) return {text: "Open — path unknown", tone: "neutral"};
    return {text: "Healthy", tone: "ready"};
  }],
  ["Browser automation", "material-language", () => ({text: "Optional", tone: "neutral"})],
];

// THE LAST HEALTH ANSWER, HELD. This row stopped being a pure function of the
// health poll the moment the Databases verdict began reading
// `state.warehousePath`: that path arrives from `GET /api/storage`, on its own
// schedule, after the poll that painted the row. With nothing to repaint from, a
// scratch folder went on reading Healthy here until something else happened to
// cause a health answer — the incident itself, reproduced on the one screen this
// change exists to repair.
let lastHealth = null;

function renderRuntime(engine) {
  lastHealth = engine;
  $("components").innerHTML = COMPONENTS.map(([label, componentIcon, fn]) => {
    // THE TONE IS TAKEN FROM THE VERDICT, never read back out of its words. The
    // block above COMPONENTS says what that cost.
    const {text, tone} = fn(engine);
    return `<article class="engine-component" data-tone="${tone}">` +
      `<span class="engine-component-icon">${icon(componentIcon, "sm")}</span>` +
      `<span class="engine-component-copy"><strong>${esc(label)}</strong>` +
      `<small>${esc(text)}</small></span></article>`;
  }).join("");
}

// The warehouse moved under a row that is already painted. Nothing is asked of
// any engine: this repaints from the answer already in hand, and does nothing at
// all before the first one has landed — so it is safe at module scope, where
// `whenBackendChanges` can reach it before any health answer exists.
function repaintRuntime() {
  if (lastHealth) renderRuntime(lastHealth);
}

function renderRuntimeCheckAction(engine) {
  const button = $("runtime-check-action");
  if (!button) return;
  const diagnostics = Boolean(engine.running);
  const label = diagnostics ? "Run diagnostics" : "Recheck status";
  button.dataset.action = diagnostics ? "diagnostics" : "recheck";
  button.setAttribute("aria-label", label);
  button.title = label;
  $("runtime-check-label").textContent = label;
  $("runtime-check-icon").setAttribute(
    "href", iconHref(diagnostics ? "material-tune" : "material-sync"));
}

function issueCopy(error) {
  const kind = error && error.kind;
  if (kind === "startup_blocked" || kind === "database_needs_upgrade") {
    return {
      title: "Engine cannot start yet",
      body: error.message || "The engine found a database that needs attention before it can start.",
      action: error.action === "upgrade_database" ? "upgrade" : "",
    };
  }
  if (kind === "database_upgrade_failed") {
    return {
      title: "Database upgrade failed",
      body: error.message || "The database could not be upgraded.",
      action: "",
    };
  }
  if (kind === "startup_check_failed") {
    return {
      title: "Startup check failed",
      body: error.message || "ScrapeX could not inspect its local databases.",
      action: "",
    };
  }
  if (kind === "timeout") {
    return {
      title: "Local helper did not answer",
      body: state.engineUp
        ? "The engine is online, but Chrome could not reach the native messaging helper."
        : (error.message || "The helper did not answer in time. It may still be starting."),
      action: "",
    };
  }
  return {
    title: "Engine action failed",
    body: error && error.message ? error.message : "The engine did not complete the requested action.",
    action: "",
  };
}

function renderIssueInto(box, error) {
  if (!box) return;
  if (!error) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  const copy = issueCopy(error);
  box.innerHTML = `<div><strong>${esc(copy.title)}</strong>` +
    `<p>${esc(copy.body)}</p>` +
    (copy.action === "upgrade"
      ? `<button type="button" class="ghost compact runtime-alert-action" data-runtime-upgrade>Upgrade database</button>`
      : "") + `</div>`;
  box.classList.remove("hidden");
  const action = box.querySelector("[data-runtime-upgrade]");
  if (action) {
    action.addEventListener("click", upgradeDatabaseFromPanel);
    // A card redrawn while an upgrade runs (by a Start) must not offer a press
    // the one-at-a-time guard would swallow without a word.
    action.disabled = upgradeRunning;
  }
}

function setRuntimeIssue(error) {
  const runtimeError = $("runtime-error");
  const engineError = $("engine-error");
  if (runtimeError || engineError) {
    renderIssueInto(runtimeError, error);
    renderIssueInto(engineError, error);
    return;
  }
  if (error) {
    const note = $("runtime-note");
    if (note) note.textContent = issueCopy(error).body;
  }
}

function clearRuntimeIssue() {
  setRuntimeIssue(null);
}

function setEngineChecking() {
  state.engineState = "checking";
  state.versionStatus = "pending";
  $("dot").className = "dot";
  $("estat-text").textContent = "Checking…";
  $("engine-note").textContent = "Checking the local engine independently…";
  // The Engine page's status row is rendered FROM `state`, never written to by
  // hand, so "checking" reaches it — and aria-busy with it — by the one road
  // every other answer takes.
  renderEngineStatusUI();
}

function renderSchemaLag(lag) {
  // Absent is the normal case, so the banner is absent too: a badge that is
  // always on screen is a badge nobody reads. When it IS there it must say the
  // three things the owner needs — what is wrong, what breaks, what fixes it —
  // because the alternative he met was a raw SQLite error on a broken page.
  const box = $("schema-lag");
  // THE SAME PREDICATE THE DATABASES ROW ASKS, so the banner here and the tile on
  // Settings cannot disagree about whether there is a lag at all.
  if (!schemaIsBehind(lag)) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  box.textContent = "";
  const title = el("div", "setup-title", "Database is behind the engine");
  const what = el("div", "muted steps mb-2", lag.message || "");
  const how = el("div", "muted text-xs");
  // THE FALLBACK IS A SECOND COPY AND IT WAS THE WORSE ONE: it survived a
  // terminal command being taken off the engine's own page, and this banner
  // could not appear at all until `OP-113` was fixed -- so repairing the
  // warning is what put the command on screen for the first time. Both halves
  // now name the button that already exists (`R-81`).
  // THE FALLBACK NAMES THE PAGE THAT HOLDS THE BUTTON. It said "the Settings screen"
  // until the control moved, and an instruction pointing at the wrong screen is worse
  // than none -- he would look, not find it, and conclude the feature is missing.
  how.textContent = "Fix: " + (lag.fix || "press Upgrade database on the Database page")
    + ".";
  const which = el("div", "muted text-xs tech", lag.pending.join(", "));
  box.append(title, what, which, how);
  box.classList.remove("hidden");
}

function setStatus(engine) {
  // Read BEFORE the write below, because "the engine has just come up" is the
  // one moment the warehouse has to be asked for again and it is only visible
  // here, in the difference between the two.
  const wasUp = state.engineUp;
  state.engineUp = engine.running;
  state.engineReachable = engine.reachable;
  // An engine answered, so what the helper said about a stopped one is history.
  if (engine.running) state.engineHelper = null;
  state.engineState = engine.running
    ? "ready"
    : engine.timedOut ? "timeout"
    : engine.reachable ? "stopped" : "unavailable";
  state.engineVersion = engine.version || "";
  // KEPT WHOLE, and not reduced to a boolean here. `mode`, `stale` and `moved`
  // are three separate answers and one of them is legitimately unknown on an
  // installed build — collapsing them at the door is how `null` becomes `false`
  // and an honest "cannot know" turns into a claim.
  state.engineBuild = engine.build || null;
  state.engineSqlite = engine.sqlite || null;
  state.enginePython = engine.python || null;
  // engine.js has computed `protocolMismatch` from /api/health since the
  // handshake moved onto the transport that carries the traffic. It reached
  // exactly one place: the Diagnostics output, which only appears when someone
  // presses it. So the one fact that can refuse an impossible pair was
  // available, correct, and shown to nobody — and a run started regardless.
  //
  // The VERDICT stays in engine.js so there is one rule; the numbers are kept
  // here because a refusal has to print them.
  state.engineProtocol = typeof engine.engineProtocol === "number"
    ? engine.engineProtocol : null;
  state.protocolMismatch = Boolean(engine.protocolMismatch);
  // THE HELD WAREHOUSE IS DROPPED HERE AND ASKED FOR ELSEWHERE, and the split is
  // not tidiness. Every health answer passes through this function, startup's
  // included, and `test_panel_startup` forbids `/api/storage` on the startup path
  // by name: the shell paints before remote work, and the owner narrowed that
  // rule once, for the reattach, rather than abandoning it. So this only forgets
  // — a stopped engine has no warehouse to name, and an engine that has just come
  // up may have a different one — and `renderEngines` asks, when the screen that
  // shows the answer is drawn. `runningEngineSummary` says why it is asked at all.
  if (!engine.running || !wasUp) forgetWarehouse();
  $("dot").className = "dot " + (engine.running ? "on" : "off");
  // The word carries the state; the dot only reinforces it. "v0.2.0" here is
  // the ENGINE's — said in full in About, where the extension's own version now
  // sits beside it, because one number under no label was the original defect.
  $("estat-text").textContent = engine.running
    ? `Ready${engine.version ? " · engine v" + engine.version : ""}`
    : engine.timedOut ? "Check timed out"
    : engine.reachable ? "Stopped" : "Unavailable";
  $("engine-note").textContent = engine.running
    ? "The local engine is ready."
    : engine.timedOut
      ? "The engine did not answer before its deadline. Check again when it is ready."
      : engine.reachable
        ? "The engine answered but is not running. Start it from here."
        : "The local engine is unavailable. Start it or check again.";
  renderRuntimeCheckAction(engine);
  $("about-version").textContent = engine.version || "—";
  renderSchemaLag(engine.schema_lag);
  renderRuntime(engine);
  // The Engine destination may have been opened while this independent check
  // was still pending. Repaint its status card when the answer arrives so it
  // cannot remain stuck on "Checking engine…" after Profile has already settled.
  //
  // The STATUS half only. `renderEngines` also fetches the release feed, and
  // pulling a network request into every health answer is exactly what the
  // Engine page was separated from. `renderEngineStatusUI` reads `state` and
  // writes DOM, so it is safe on a hidden view and costs nothing.
  //
  // aria-busy is deliberately NOT touched here: the check owns it, and the
  // version report it is still waiting for is part of that check.
  renderEngineStatusUI();
}

// ---- versions ---------------------------------------------------------------
// TWO versions, updated by TWO mechanisms that nothing keeps in step: the engine
// arrives with the repository, the extension only when someone presses Reload in
// chrome://extensions. They drift apart every working day, and until now the
// panel showed one of them and never its own — so a feature the installed
// extension could not reach looked exactly like a feature that was never built.
// That is issue 32 §1.2/§1.3, and it is what cost two sessions.

async function loadVersions(engine, stillCurrent = () => true) {
  const installed = installedVersion();
  state.installedVersion = installed;
  $("about-extension-version").textContent = installed || "unknown";
  if (!engine.reachable) {
    // Nothing to compare against. The setup card already says the engine is
    // down; inventing a version verdict on top of it would be noise.
    state.versionReport = null;
    state.versionStatus = "unavailable";
    renderVersionNotice(engine);
    return;
  }
  const query = installed ? `?extension_version=${encodeURIComponent(installed)}` : "";
  try {
    // Local version compatibility must not hang the whole Engine card if the
    // engine is slow or stuck. The health check already answered; this is a
    // secondary report, and `api` gives it its own 2500 ms deadline from
    // `deadlineForLocalRequest` — the same bound the hand-rolled
    // AbortController here used to apply, now stated once for every local
    // request instead of once per call site, and raised as a TimeoutError the
    // status below can actually name.
    const report = await api(`/api/version${query}`);
    if (!stillCurrent()) return;
    state.versionReport = report;
    state.versionStatus = "ready";
  } catch (error) {
    if (!stillCurrent()) return;
    // A 404 here is not a broken feature: it is an engine built before version
    // reporting existed. A timeout or any other failure is also a fact, not a
    // broken build. Recorded as null and SAID as such below, never silently
    // treated as "everything is fine".
    state.versionReport = null;
    state.versionStatus = error && error.status === 404
      ? "unsupported"
      : isTimeoutError(error) ? "timeout" : "unavailable";
  }
  renderVersionNotice(engine);
}

function renderVersionNotice(engine) {
  const report = state.versionReport;
  const installed = state.installedVersion;
  const notice = $("version-notice");
  $("about-latest-version").textContent = report ? report.latest_extension_version : "—";
  $("about-minimum-version").textContent = report ? report.minimum_extension_version : "—";
  $("about-latest-source").textContent = report
    ? `"Newest available" means ${report.latest_source}.` : "";
  // The feature-to-version ledger, in the panel (§1.5). It is the answer to the
  // question that started this: "has this shipped, and from which version?"
  $("about-capabilities").innerHTML = report
    ? `<div class="mt-2"><strong>What this engine deploys</strong></div>` +
      report.capabilities.map((c) =>
        `<div class="kv"><span>${esc(c.summary)}</span>` +
        `<span class="tech">${esc(c.since)}${c.commit ? " · " + esc(c.commit) : ""}</span></div>`
      ).join("")
    : "";

  if (!report && ["timeout", "unavailable"].includes(state.versionStatus)
      && engine.reachable) {
    notice.innerHTML = state.versionStatus === "timeout"
      ? `<div class="setup-title">The engine version check timed out</div>` +
        `<div class="muted text-sm">The engine health check succeeded, but its ` +
        `version endpoint did not answer before its own deadline. Recheck status to try again.</div>`
      : `<div class="setup-title">The engine version could not be checked</div>` +
        `<div class="muted text-sm">The engine is reachable, but its version endpoint ` +
        `is unavailable. Recheck status to try again.</div>`;
    notice.classList.remove("hidden");
    return;
  }

  if (report && report.outdated) {
    // The five facts §1.4 asks for, none of them optional: what is installed,
    // what is available, what is required, what is missing because of the gap,
    // and what to press to fix it.
    notice.innerHTML =
      `<div class="setup-title">This ScrapeX extension is older than the engine it is talking to</div>` +
      `<div class="kv"><span>Installed extension</span><span class="tech">${esc(installed || "unknown")}</span></div>` +
      `<div class="kv"><span>Latest available extension</span><span class="tech">${esc(report.latest_extension_version)}</span></div>` +
      `<div class="kv"><span>Minimum extension required</span><span class="tech">${esc(report.minimum_extension_version)}</span></div>` +
      `<div class="kv"><span>Engine</span><span class="tech">${esc(engine.version || "unknown")}</span></div>` +
      (report.missing.length
        ? `<div class="muted text-sm mt-2">Not available in this extension:</div><ul class="muted text-sm">` +
          report.missing.map((m) =>
            `<li>${esc(m.summary)} <span class="tech">(needs ${esc(m.since)})</span></li>`).join("") +
          `</ul>`
        : `<div class="muted text-sm mt-2">No capability is missing yet — the extension is simply behind.</div>`) +
      `<div class="muted text-sm mt-2">${esc(report.update_instructions)}</div>`;
    notice.classList.remove("hidden");
    return;
  }
  if (!report && engine.reachable && engine.version) {
    // The engine is silent about its features. That is ONE fact, and it has
    // three different causes, so it cannot have one sentence.
    //
    // The first version of this printed "the engine is older than this
    // extension" without ever comparing the two numbers, and prescribed
    // "update the engine to <the extension's own version>". With both sides at
    // 0.1.0 the owner got a card that contradicted itself twice: a claim of
    // "older" that the two numbers printed directly beneath it denied, and an
    // instruction to update to the version already installed. A remedy you
    // have already carried out is not a remedy.
    const engineIsOlder = installed && isOlder(engine.version, installed);
    const bothPredateReporting = isOlder(engine.version, CAPABILITY_REPORTING_SINCE);
    let title;
    let remedy;
    if (engineIsOlder) {
      title = "The ScrapeX engine is older than this extension";
      // Lead with the action, and name where it is. The engine runs on this
      // machine from the same checkout and reports the version of the code
      // RUNNING, not the code on disk — so after a pull it is behind until the
      // process restarts, which is the ordinary case. The reader cannot see
      // which version is on disk, so do not make the instruction depend on it:
      // restart first, because it is free and fixes the common case, and let
      // the number afterwards decide whether anything else is needed.
      remedy = `Press "Restart engine" on the ScrapeX Settings page. If it ` +
        `still reports ${esc(engine.version)} afterwards, its files really are ` +
        `older and need updating to ${esc(installed)}.`;
    } else if (bothPredateReporting) {
      // Same number, or a newer engine, and below the line where reporting
      // began. Nothing is "behind" anything; both sides are simply early.
      title = "This ScrapeX engine cannot say what it deploys";
      // Both sides are early, so both have to move — and each moves a different
      // way, so both ways are named.
      remedy = `Version reporting starts at ${esc(CAPABILITY_REPORTING_SINCE)}, ` +
        `and both sides are below it. Update the files, then press "Restart ` +
        `engine" on the ScrapeX Settings page and reload this extension from ` +
        `chrome://extensions.`;
    } else {
      // It claims a version that DOES report, and reported nothing: the files
      // on disk moved and the process did not. Restarting is the whole fix,
      // and sending the owner to download something would waste their time.
      title = "This ScrapeX engine is not reporting what it deploys";
      remedy = `Version ${esc(engine.version)} publishes a capability report and ` +
        `this one did not, so the running engine is older than its own files. ` +
        `Press "Restart engine" on the ScrapeX Settings page — there is nothing ` +
        `to download.`;
    }
    notice.innerHTML =
      `<div class="setup-title">${title}</div>` +
      `<div class="kv"><span>Installed extension</span><span class="tech">${esc(installed || "unknown")}</span></div>` +
      `<div class="kv"><span>Engine</span><span class="tech">${esc(engine.version)}</span></div>` +
      `<div class="muted text-sm mt-2">Nothing here can promise a feature will ` +
      `work until it does. ${remedy}</div>`;
    notice.classList.remove("hidden");
    return;
  }
  notice.innerHTML = "";
  notice.classList.add("hidden");
}

// Engine-only state refresh. Used by the Engine page recheck action so it does
// not pull in sources, outputs, jobs, or other destination data — and by
// render(), so the two can never run different checks or guard them differently.
//
// The generation guard is not decoration. The Engine check settles independently
// of the account and of whatever the owner does next: pressing Check again, or
// saving a new backend address, starts a second check while the first is still
// out, and without this the older answer overwrites the newer one whenever it
// happens to come back last. `{cancelled: true}` means SOMETHING ELSE IS NOW
// AUTHORITATIVE — every caller returns rather than painting.
async function updateEngineState() {
  const backend = await backendBase();
  const request = ++engineGeneration;
  const backendAtStart = backendGeneration();
  const current = () => request === engineGeneration
    && backendAtStart === backendGeneration()
    && !pageController.signal.aborted;
  setEngineChecking();
  markStartup("engine-check-start", {backend});
  const engine = await checkEngine({backend, signal: backendSignal()});
  if (!current() || engine.cancelled) return {cancelled: true};
  setStatus(engine);
  // NOTHING ANSWERED, WITH THE ENGINE PAGE OPEN, AND NO ONE ELSE WILL ASK THE HELPER: a
  // first check that settled after he opened the page, or a `render()`. So the page is
  // drawn the way entering it draws it, which asks. Check again asks for itself
  // (`refreshEngines`), and a restart's ending draws the page itself (#2014's gate).
  if (state.engineState === "unavailable" && !engineRecheckRunning && !restartRunning
      && ["engines", "engine-detail"].includes(currentViewName())) {
    renderEngines();
  }
  await loadVersions(engine, current);
  if (!current()) return {cancelled: true};
  // The Schedules page's switches and its old-engine note follow this answer, from what
  // the page last read: no read of its own.
  if (currentViewName() === "schedules" && schedulesPage.saved) drawSchedules();
  markStartup("engine-check-finish", {
    state: state.engineState, reachable: Boolean(engine.reachable),
  });
  return engine;
}

// The gate (§1.6). Called BEFORE a capability is used, never after the request
// has already come back wearing someone else's error message.
function capabilityRefusal(key) {
  if (!state.installedVersion) {
    // Chrome did not say what is loaded, and neither guess is safe: claiming
    // support we cannot prove is the silent failure this gate exists to remove,
    // and claiming a gap that may not exist sends the owner to reload for
    // nothing. Passing "unknown" down as if it were a version would throw
    // inside the comparison and lose the click entirely.
    return `«${key}» cannot be checked: this extension cannot read its own ` +
      `version from Chrome, so nothing here can promise the engine ` +
      `(${state.engineVersion || "unknown"}) supports it. Close and reopen ` +
      `the side panel, and reload ScrapeX in chrome://extensions if it persists.`;
  }
  return capabilityProblem(key, {
    extensionVersion: state.installedVersion,
    engineVersion: state.engineVersion || "unknown",
    deployed: deployedFrom(state.versionReport),
    updateInstructions: state.versionReport
      ? state.versionReport.update_instructions : "",
  });
}

// ---- crawl pace and engine control -----------------------------------------
// These settings were built, plumbed all the way to the fetcher, and rendered
// ONLY on the engine's own web page — which is display-only. So from the side
// panel, where the work actually happens, they did not exist: the owner asked
// for a feature that had been shipped weeks earlier. Settings belong here.

// FOUND BY THE LINTER: nothing reads this. loadCrawlSettings/saveCrawlSettings
// name their keys inline instead, so this list can drift from the real ones and
// nothing would say so. Left in place rather than deleted because "which keys
// are the crawl settings" is worth having in one place -- WIRING it is the fix,
// and that is a change to behaviour, not a lint tidy.
// eslint-disable-next-line no-unused-vars
const CRAWL_KEYS = ["crawl_honour_delay", "crawl_min_interval_s",
                    "crawl_parallel_sources", "crawl_timeout_s",
                    "crawl_user_agent"];

// The engine's own ceiling (jobs.py MAX_PARALLEL_SOURCES). Past a handful the
// wall-clock stops improving while the open handles and the contended write
// lock keep growing, so the field refuses what the engine would clamp anyway
// rather than accepting a number and silently ignoring it.
const MAX_PARALLEL_SOURCES = 8;

// A SEPARATE CEILING FOR A SEPARATE AXIS, and equal to it only by coincidence today.
// That one bounds how many SITES a wave crawls; this one bounds how many CELLS of one
// directory a single crawl reads at once (directoryjob.MAX_WORKERS). They would move
// for different reasons -- one is politeness across sites, the other is writer
// contention inside one warehouse (issue 367) -- so sharing a constant would make a
// change to either silently move the other. The issue number is written without its
// hash on purpose: 367 is three valid hex digits and the colour-literal guard reads
// it as one.
const MAX_DIRECTORY_WORKERS = 8;

function crawlPaceEffect() {
  // What the choice MEANS, in the units the owner thinks in. A checkbox that
  // silently decides whether a crawl takes one hour or eleven should say so.
  const honour = $("crawl_honour_delay").checked;
  const every = parseFloat($("crawl_min_interval_s").value) || 0;
  $("crawl-pace-effect").textContent = honour
    ? "Each site's own delay wins when it asks for more than " + every + "s."
    : "Our pace only: " + every + "s between requests, whatever a site asks for.";
}

function crawlParallelEffect() {
  // What the number MEANS, in the terms the owner asked in. elburoj starved
  // nine other sources for days because one slow site held the whole run; the
  // field that fixes that should say so, and should say the part people get
  // wrong — this is sites at once, never two pages of one site at once.
  const at = parseInt($("crawl_parallel_sources").value, 10) || 1;
  $("crawl-parallel-effect").textContent = at <= 1
    ? "One site at a time: a slow site holds up every source behind it."
    : at + " different sites at once. Two sources on the SAME site still take "
      + "turns, so no site is asked for more than it was before.";
}

async function loadCrawlSettings() {
  let settings;
  try { settings = (await api("/api/settings")).settings || {}; }
  catch (err) { out("crawl-msg", "could not read settings: " + err.message, "err"); return; }
  const value = (key) => {
    const raw = settings[key];
    return raw && typeof raw === "object" ? raw.value : raw;
  };
  $("crawl_honour_delay").checked = !["0", "false", false].includes(value("crawl_honour_delay"));
  $("crawl_min_interval_s").value = value("crawl_min_interval_s") || "1.0";
  $("crawl_parallel_sources").value = value("crawl_parallel_sources") || "1";
  // A rendering fallback, not a second definition of the default: the engine answers
  // with its own catalogue value, and this only shows when that answer has no such key
  // -- an engine older than this panel.
  $("directory_crawl_workers").value = value("directory_crawl_workers") || "3";
  $("crawl_timeout_s").value = value("crawl_timeout_s") || "30";
  $("crawl_user_agent").value = value("crawl_user_agent") || "";
  $("log_retention_days").value = value("log_retention_days") || "30";
  crawlPaceEffect();
  crawlParallelEffect();
}

async function saveCrawlSettings() {
  const interval = parseFloat($("crawl_min_interval_s").value);
  if (!(interval > 0)) {
    // Refused HERE, not at the server: zero seconds between requests is not a
    // pace, it is a flood, and the site that gets it blocks us for good.
    out("crawl-msg", "seconds between requests must be greater than zero", "err");
    return;
  }
  // §1.6, on the one case that is already in the wild. An engine that does not
  // know `crawl_parallel_sources` answers this POST with 400 "unknown setting
  // 'crawl_parallel_sources'" — a sentence about a typo, for what is a version
  // gap — and the panel printed it as "not saved: unknown setting". Every other
  // field in the same request would have saved. Ask the version question first,
  // and answer it naming both versions.
  const refusal = capabilityRefusal("crawl_parallel_sources");
  if (refusal) { out("crawl-msg", esc(refusal), "err"); return; }
  out("crawl-msg", "saving…");
  try {
    await post("/api/settings", {
      crawl_honour_delay: $("crawl_honour_delay").checked ? "1" : "0",
      crawl_min_interval_s: String(interval),
      directory_crawl_workers: String(Math.min(
        Math.max(parseInt($("directory_crawl_workers").value, 10) || 1, 1),
        MAX_DIRECTORY_WORKERS)),
      crawl_parallel_sources: String(Math.min(
        Math.max(parseInt($("crawl_parallel_sources").value, 10) || 1, 1),
        MAX_PARALLEL_SOURCES)),
      crawl_timeout_s: String(parseInt($("crawl_timeout_s").value, 10) || 30),
      crawl_user_agent: $("crawl_user_agent").value.trim(),
      log_retention_days: String(parseInt($("log_retention_days").value, 10) || 30),
    });
  } catch (err) { out("crawl-msg", "not saved: " + err.message, "err"); return; }
  out("crawl-msg", "saved — it applies to the next crawl, not one already running", "ok");
  crawlPaceEffect();
  crawlParallelEffect();
}

// ---- Google Finance rate control -----------------------------------------
function financeCurrencyName(currency) {
  if (currency === "USD") return "United States Dollar";
  try {
    return new Intl.DisplayNames(["en"], {type: "currency"}).of(currency) || currency;
  } catch (_) {
    return currency;
  }
}

function financeNumber(value) {
  return new Intl.NumberFormat("en-US", {
    maximumSignificantDigits: 8,
  }).format(value);
}

function financeUsdNumber(value) {
  let digits = 3;
  while (value !== 0 && Number(value.toFixed(digits)) === 0 && digits < 9) {
    digits += 2;
  }
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

function financeDateTime(value, empty) {
  if (!value) return empty;
  const time = window.ScrapeXTime;
  return time && time.isInstant(value) ? time.format(value, "datetime") : String(value);
}

function financeRelativeCheck(value) {
  const checkedAt = Date.parse(value || "");
  if (!Number.isFinite(checkedAt)) return "Not checked yet";
  const elapsedSeconds = Math.max(0, Math.round((Date.now() - checkedAt) / 1000));
  if (elapsedSeconds < 60) return "Checked just now";
  const elapsedMinutes = Math.round(elapsedSeconds / 60);
  if (elapsedMinutes < 60) {
    return `Checked ${elapsedMinutes.toLocaleString()} minute${elapsedMinutes === 1 ? "" : "s"} ago`;
  }
  const elapsedHours = Math.round(elapsedMinutes / 60);
  if (elapsedHours < 24) {
    return `Checked ${elapsedHours.toLocaleString()} hour${elapsedHours === 1 ? "" : "s"} ago`;
  }
  return `Checked ${financeDateTime(value, String(value))}`;
}

function setFinanceRateState(title, detail, tone = "neutral") {
  const surface = $("finance-rate-state");
  surface.dataset.tone = tone;
  surface.setAttribute("aria-busy", String(tone === "loading"));
  $("finance-rate-state-title").textContent = title;
  $("finance-last-check").textContent = detail;
}

function financeRefreshIsOverdue(status) {
  if (!status.automatic) return false;
  if (typeof status.due === "boolean") return status.due;
  const checkedAt = Date.parse(status.last_checked || "");
  const refreshHours = Number(status.refresh_hours);
  if (!Number.isFinite(checkedAt) || !Number.isFinite(refreshHours) || refreshHours <= 0) {
    return false;
  }
  return Date.now() - checkedAt >= refreshHours * 60 * 60 * 1000;
}

let financeCurrencySelectUi = null;
// FOUND BY THE LINTER: assigned at setup and never read again, while its twin
// `financeCurrencySelectUi` is re-synced every time the rates change. It may be
// harmless -- the target list is not repopulated the way the source list is --
// or it may be the sync nobody wrote. Answering that means knowing what the
// target select is meant to show, which is the owner's call, not a linter's.
// eslint-disable-next-line no-unused-vars
let financeTargetSelectUi = null;

function setupFinanceConverterSelect({selectId, triggerId, listId, labelPrefix}) {
  const select = $(selectId);
  const trigger = $(triggerId);
  const label = trigger.querySelector("[data-finance-select-label]");
  const list = $(listId);
  const row = trigger.closest(".finance-converter-row");
  let typed = "";
  let typeTimer = null;

  const buttons = () => [...list.querySelectorAll(".finance-converter-option")];

  function close({restoreFocus = false} = {}) {
    list.classList.add("hidden");
    list.classList.remove("opens-up");
    row.classList.remove("is-open");
    trigger.setAttribute("aria-expanded", "false");
    if (restoreFocus) trigger.focus({preventScroll: true});
  }

  function focusOption(direction = 1) {
    const choices = buttons();
    if (!choices.length) return;
    const current = choices.indexOf(document.activeElement);
    const selected = choices.findIndex(
      (button) => button.getAttribute("aria-selected") === "true");
    const start = current >= 0 ? current : Math.max(selected, 0);
    choices[(start + direction + choices.length) % choices.length]
      .focus({preventScroll: true});
  }

  function typeAhead(event) {
    if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return false;
    const key = event.key.toLocaleLowerCase();
    const nextTyped = typed + key;
    const repeatedKey = nextTyped.length > 1 && [...nextTyped].every(
      (character) => character === key);
    const query = repeatedKey ? key : nextTyped;
    typed = repeatedKey ? key : nextTyped;
    window.clearTimeout(typeTimer);
    typeTimer = window.setTimeout(() => { typed = ""; }, 700);
    const choices = buttons();
    const matches = choices.filter((button) =>
      button.textContent.trim().toLocaleLowerCase().startsWith(query));
    let match = matches[0];
    if (repeatedKey && matches.length > 1) {
      const current = choices.indexOf(document.activeElement);
      match = [...choices.slice(current + 1), ...choices.slice(0, current + 1)]
        .find((button) => matches.includes(button));
    }
    if (!match) return false;
    match.focus({preventScroll: true});
    match.scrollIntoView({block: "nearest"});
    return true;
  }

  function open() {
    if (select.disabled || !select.options.length) return;
    const bounds = row.getBoundingClientRect();
    const below = window.innerHeight - bounds.bottom;
    list.classList.toggle("opens-up", below < 250 && bounds.top > below);
    list.classList.remove("hidden");
    row.classList.add("is-open");
    trigger.setAttribute("aria-expanded", "true");
    requestAnimationFrame(() => {
      (buttons().find((button) => button.getAttribute("aria-selected") === "true") ||
        buttons()[0])?.focus({preventScroll: true});
    });
  }

  function choose(value) {
    if (![...select.options].some((option) => option.value === value)) return;
    select.value = value;
    select.dispatchEvent(new Event("change", {bubbles: true}));
    close({restoreFocus: true});
  }

  function sync() {
    const selected = select.selectedOptions[0];
    label.textContent = selected?.textContent || "Select a currency";
    trigger.disabled = select.disabled;
    trigger.setAttribute("aria-label", `${labelPrefix}: ${label.textContent}`);
    list.replaceChildren(...[...select.options].map((option) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "finance-converter-option";
      button.dataset.currency = option.value;
      button.tabIndex = -1;
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", String(option.selected));
      button.innerHTML = `<span>${esc(option.textContent)}</span>${icon("material-check", "sm")}`;
      button.addEventListener("click", () => choose(option.value));
      return button;
    }));
  }

  trigger.addEventListener("click", () => {
    if (list.classList.contains("hidden")) open();
    else close();
  });
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.classList.contains("hidden")) open();
      else focusOption(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      if (list.classList.contains("hidden")) open();
      else close();
    } else if (event.key === "Escape" && !list.classList.contains("hidden")) {
      // ESCAPE HAS TO BE HEARD HERE TOO, and the only other listener is on the
      // LIST. open() moves focus into the list inside a requestAnimationFrame,
      // so between the click that opens it and the frame that lands, focus is
      // still on this trigger and Escape reached NOTHING — the list stayed open
      // with no keyboard way out of it. The same holds afterwards for anyone
      // who shift-tabs back to the trigger.
      //
      // It surfaced as an intermittently red CI job and I first recorded it as
      // a race in the test, "not a defect in the panel". It is a defect in the
      // panel: waiting for the list properly did not make the test pass, it
      // made it fail for thirty seconds with the list resolved visible 63 times.
      event.preventDefault();
      close({restoreFocus: true});
    }
  });
  list.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      close({restoreFocus: true});
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      focusOption(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const choices = buttons();
      (event.key === "Home" ? choices[0] : choices[choices.length - 1])
        ?.focus({preventScroll: true});
    } else if (typeAhead(event)) {
      event.preventDefault();
    }
  });
  document.addEventListener("click", (event) => {
    if (!row.contains(event.target)) close();
  });
  select.addEventListener("change", sync);
  sync();
  return {close, sync};
}

function updateFinanceConverter() {
  const select = $("finance-converter-currency");
  const quote = state.financeRates.find((rate) => rate.currency === select.value);
  const amount = Number($("finance-converter-amount").value);
  if (!quote || !Number.isFinite(amount) || amount < 0) {
    $("finance-converter-equation").textContent = "No stored rate available";
    $("finance-converter-usd").textContent = "— United States Dollar";
    $("finance-converter-as-of").textContent = "Update rates to use the converter";
    $("finance-converter-output").textContent = "—";
    return;
  }
  const formattedAmount = financeNumber(amount);
  const formattedUsd = financeUsdNumber(amount / quote.per_usd);
  $("finance-converter-equation").textContent =
    `${formattedAmount} ${financeCurrencyName(quote.currency)} equals`;
  $("finance-converter-usd").textContent =
    `${formattedUsd} ${financeCurrencyName("USD")}`;
  $("finance-converter-as-of").textContent =
    `${financeDateTime(quote.as_of, "Unknown market time")} · Google Finance`;
  $("finance-converter-output").textContent = formattedUsd;
}

function renderFinanceConverter(status) {
  const select = $("finance-converter-currency");
  const previous = select.value;
  state.financeRates = (status.latest_rates || [])
    .map((rate) => ({
      currency: String(rate.currency || "").toUpperCase(),
      per_usd: Number(rate.per_usd),
      as_of: String(rate.as_of || ""),
    }))
    .filter((rate) => /^[A-Z]{3}$/.test(rate.currency) &&
      Number.isFinite(rate.per_usd) && rate.per_usd > 0);
  select.innerHTML = state.financeRates.length
    ? state.financeRates.map((rate) =>
      `<option value="${esc(rate.currency)}">${esc(financeCurrencyName(rate.currency))}</option>`).join("")
    : `<option value="">No stored currencies</option>`;
  select.disabled = !state.financeRates.length;
  if (state.financeRates.some((rate) => rate.currency === previous)) select.value = previous;
  financeCurrencySelectUi?.sync();
  updateFinanceConverter();
}

function renderGoogleFinanceStatus(status) {
  state.financeStatus = status;
  const tracked = status.tracked_currencies || [];
  const count = tracked.length;
  const rows = Number(status.rows || 0);
  $("finance-coverage-summary").textContent = count
    ? `The local engine currently has rates for ${count.toLocaleString()} currencies.`
    : "No non-USD currencies are using stored rates yet.";
  $("finance-currency-count").textContent =
    `${count.toLocaleString()} ${count === 1 ? "currency" : "currencies"}`;
  $("finance-currencies").textContent = tracked.length ? tracked.join(" · ") : "None yet";
  $("finance-latest-market").textContent =
    financeDateTime(status.latest_market_at, "No rates yet");
  $("finance-rows").textContent =
    `${rows.toLocaleString()} ${rows === 1 ? "rate" : "rates"}`;
  if (!status.automatic) {
    setFinanceRateState("Rates update manually", financeRelativeCheck(status.last_checked), "neutral");
  } else if (financeRefreshIsOverdue(status)) {
    setFinanceRateState("Rate update overdue", financeRelativeCheck(status.last_checked), "error");
  } else if (!rows) {
    setFinanceRateState("No stored rates yet", financeRelativeCheck(status.last_checked), "neutral");
  } else {
    setFinanceRateState("Rates are up to date", financeRelativeCheck(status.last_checked), "positive");
  }
  renderFinanceConverter(status);
}

function financeSettingsFromControls() {
  return {
    automatic: $("google_finance_auto_refresh").checked,
    refreshHours: Number($("google_finance_refresh_hours").value),
  };
}

function renderFinanceSaveState() {
  const saved = state.financeSavedSettings;
  const current = financeSettingsFromControls();
  const dirty = Boolean(saved) && (
    current.automatic !== saved.automatic ||
    current.refreshHours !== saved.refreshHours
  );
  const stateBox = $("finance-saved-state");
  const button = $("finance-save");
  const label = button.querySelector("span");
  const savedHours = saved
    ? saved.refreshHours.toLocaleString("en-US", {maximumFractionDigits: 2})
    : "";
  stateBox.dataset.dirty = String(dirty);
  $("finance-saved-summary").textContent = saved
    ? (saved.automatic
      ? `Rates refresh automatically every ${savedHours} hours.`
      : "Automatic refresh is off. Use Update now when needed.")
    : "Not loaded";
  button.disabled = !dirty;
  button.dataset.saveState = dirty ? "dirty" : "saved";
  // `ghost` off IS primary: the base button rule is the filled style. A
  // `primary` class was toggled here for years and no stylesheet ever
  // defined it.
  button.classList.toggle("ghost", !dirty);
  label.textContent = dirty ? "Apply changes" : "Saved";
}

async function loadGoogleFinance() {
  try {
    const status = await api("/api/rates/google-finance");
    $("google_finance_auto_refresh").checked = Boolean(status.automatic);
    $("google_finance_refresh_hours").value = String(status.refresh_hours ?? 6);
    state.financeSavedSettings = {
      automatic: Boolean(status.automatic),
      refreshHours: Number(status.refresh_hours ?? 6),
    };
    renderGoogleFinanceStatus(status);
    renderFinanceSaveState();
    out("finance-msg", "");
  } catch (err) {
    out("finance-msg", "could not read Google Finance status: " + esc(err.message), "err");
  }
}

async function saveGoogleFinance() {
  const hours = Number($("google_finance_refresh_hours").value);
  if (!Number.isFinite(hours) || hours < 0.25 || hours > 168) {
    out("finance-msg", "hours must be between 0.25 and 168", "err");
    return;
  }
  out("finance-msg", "saving...");
  const saveButton = $("finance-save");
  saveButton.disabled = true;
  saveButton.querySelector("span").textContent = "Applying...";
  try {
    await post("/api/settings", {
      google_finance_auto_refresh: $("google_finance_auto_refresh").checked,
      google_finance_refresh_hours: hours,
    });
    await loadGoogleFinance();
  } catch (err) {
    out("finance-msg", "not saved: " + esc(err.message), "err");
    renderFinanceSaveState();
    return;
  }
  out("finance-msg", "saved - the new cadence applies immediately", "ok");
}

async function refreshGoogleFinance() {
  const button = $("finance-refresh");
  const label = button.querySelector("span");
  button.disabled = true;
  setFinanceRateState("Checking for newer rates", "Please wait", "loading");
  const oldLabel = label.textContent;
  label.textContent = "Updating...";
  out("finance-msg", "requesting the latest rates...");
  try {
    const result = await post("/api/rates/google-finance/refresh", {});
    renderGoogleFinanceStatus(result);
    const warning = (result.warnings || []).length
      ? ` ${result.warnings.length} warning(s): ${esc(result.warnings.join("; "))}` : "";
    out("finance-msg", esc(result.detail || "Update complete.") + warning,
        warning ? "" : "ok");
  } catch (err) {
    setFinanceRateState("Rates could not be updated", err.message, "error");
    out("finance-msg", "update failed: " + esc(err.message), "err");
  } finally {
    button.disabled = false;
    label.textContent = oldLabel;
  }
}

// ---- the exchange-rate sheet (#2185, design #2186) ---------------------------
//
// The card's words and their order are ratesheet.js's (sheetStatus, sheetNote), shared
// with the hourly check the service worker runs; this draws them and runs the presses.
// What is kept between visits is in chrome.storage.local, never in this page.
//
// The add-in's link (#2196): `draft` is what the owner typed and has not saved (null when
// the field shows the saved link), `linkSeq` numbers each Save so an answer that arrives
// after a newer edit is dropped, `refusal` is the last Save's refusal, and `copied` is
// the Copy button's own word for a moment ("copied" or "failed").

const fxSheet = {stored: {}, peek: null, readError: null, file: null, busy: "",
                 copyTimer: null, draft: null, linkSeq: 0, checking: false, refusal: null,
                 copied: ""};

function fxSheetClock(iso) {
  const time = window.ScrapeXTime;
  return time && time.isInstant(iso) ? time.format(iso, "time") : String(iso || "");
}

/** A time with its day, "17 Dec, 09:02": every dated line of the card says it this way. */
function fxSheetWhen(iso) {
  const time = window.ScrapeXTime;
  return time && time.isInstant(iso) ? time.format(iso, "short") : String(iso || "");
}

function fxSheetWritten(stored) {
  if (isLocked(stored) && !stored.writtenAt) return "—";
  if (!stored.writtenAt) return "Not yet";
  return fxSheetWhen(stored.writtenAt);
}

function fxSheetRows(n, word = "row") {
  return `${Number(n || 0).toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;
}

function fxSheetAccount() {
  return (state.account && state.account.email) || "";
}

function setFxSheetBusyLabel(id, busy, words) {
  const button = $(id);
  const label = button.querySelector("span") || button;
  if (!button.dataset.idle) button.dataset.idle = label.textContent;
  // aria-disabled, not disabled: the button keeps its focus while it works, and a second
  // press is refused by the handler rather than by taking the control away (#2186).
  if (busy) button.setAttribute("aria-disabled", "true");
  else button.removeAttribute("aria-disabled");
  label.textContent = busy ? words : button.dataset.idle;
}

function renderExchangeRateSheet() {
  const stored = fxSheet.stored || {};
  const account = fxSheetAccount();
  const peek = fxSheet.peek;
  const file = fxSheet.file;
  const trashed = Boolean(stored.id && file && file.trashed);
  const missing = Boolean(stored.id && file && file.missing);
  let status;
  if (fxSheet.busy === "restoring") {
    status = {tone: "loading", title: "Restoring the sheet", detail: "In your Google Drive"};
  } else if (state.engineUp && fxSheet.readError && !isLocked(stored)) {
    status = {tone: "error", title: "The engine could not list the rates",
              detail: fxSheet.readError};
  } else {
    status = sheetStatus({
      engineUp: state.engineUp, account, stored, file,
      summary: peek && peek.summary, pending: peek ? peek.pending : 0,
      clock: fxSheetClock, when: fxSheetWhen,
    });
  }
  const surface = $("fx-sheet-state");
  surface.dataset.tone = status.tone;
  $("fx-sheet-state-title").textContent = status.title;
  $("fx-sheet-state-detail").textContent = status.detail;

  const summary = (peek && peek.summary) || null;
  $("fx-sheet-facts").classList.toggle("hidden", trashed);
  $("fx-sheet-history").textContent = fxSheetRows(summary ? summary.keys : 0);
  $("fx-sheet-latest").textContent = summary
    ? `${fxSheetRows(peek.latest.length)} · ${fxSheetRows(summary.banks, "bank")}`
    : fxSheetRows(0);
  $("fx-sheet-written").textContent = fxSheetWritten(stored);

  const locked = isLocked(stored) || Boolean(fxSheet.busy);
  const otherAccount = Boolean(stored.id && stored.account && account
                               && stored.account !== account);
  const ready = state.engineUp && Boolean(account);
  const showCreate = !stored.id || missing;
  $("fx-sheet-create").classList.toggle("hidden", !showCreate);
  $("fx-sheet-create").disabled = !ready || !summary || !summary.keys;
  setFxSheetBusyLabel("fx-sheet-create",
                      showCreate && locked && fxSheet.busy !== "restoring", "Creating…");
  $("fx-sheet-restore").classList.toggle("hidden", !trashed);
  $("fx-sheet-restore").disabled = !ready;
  setFxSheetBusyLabel("fx-sheet-restore", fxSheet.busy === "restoring", "Restoring…");
  const showUpdate = Boolean(stored.id) && !trashed && !missing;
  $("fx-sheet-update").classList.toggle("hidden", !showUpdate);
  $("fx-sheet-update").disabled = !ready || otherAccount;
  setFxSheetBusyLabel("fx-sheet-update", showUpdate && locked, "Updating…");

  const open = $("fx-sheet-open");
  open.classList.toggle("hidden", !stored.id || trashed || missing || !stored.url);
  if (stored.url) open.href = stored.url;
  $("fx-sheet-link").classList.toggle("hidden", !stored.id || trashed || missing);
  renderExchangeRateSheetLink(stored);

  const note = trashed || missing ? "" : sheetNote({account, stored});
  $("fx-sheet-publish-step").classList.toggle("hidden", !note);
  $("fx-sheet-publish-text").textContent = note;

  $("fx-sheet-auto").closest(".fx-sheet-auto-row")
    .classList.toggle("hidden", !stored.id || trashed);
  $("fx-sheet-auto").checked = Boolean(stored.auto);
}

/** The link field: one button that is Save until the link is kept, then Copy (#2196). */
function fxSheetLinkMode(stored) {
  if (fxSheet.checking) return "checking";
  const saved = addInLink(stored);
  if (fxSheet.draft !== null && fxSheet.draft.trim() !== saved) return "save";
  return saved ? "copy" : "save";
}

function renderExchangeRateSheetLink(stored) {
  const saved = addInLink(stored);
  const mode = fxSheetLinkMode(stored);
  const input = $("fx-sheet-tsv");
  // What he typed survives every redraw, the storage listener's included.
  const shown = fxSheet.draft !== null ? fxSheet.draft : saved;
  if (input.value !== shown) input.value = shown;

  const button = $("fx-sheet-copy");
  const words = mode === "checking" ? "Checking…"
    : mode === "save" ? "Save"
    : fxSheet.copied === "copied" ? "Copied"
    : fxSheet.copied === "failed" ? "Press Ctrl+C" : "Copy";
  button.querySelector("span").textContent = words;
  button.querySelector("use").setAttribute("href", mode === "checking" ? "#material-sync"
    : mode === "save" ? "#material-check" : "#material-content-copy");
  button.dataset.mode = mode;
  // aria-disabled while checking: the button keeps its focus, and the handler refuses a
  // second press (#2186's rule for the card's buttons).
  if (mode === "checking") button.setAttribute("aria-disabled", "true");
  else button.removeAttribute("aria-disabled");
  button.disabled = mode === "save" && !input.value.trim();

  const editing = mode !== "copy";
  $("fx-sheet-link-hint").textContent = editing ? PUBLISH_STEPS : SAVED_HINT;

  let text;
  let problem = false;
  if (mode === "checking") {
    text = "Checking the link…";
  } else if (fxSheet.refusal) {
    text = refusalText(fxSheet.refusal);
    problem = true;
  } else if (saved && mode === "save" && input.value.trim()) {
    text = NOT_CHECKED;
  } else if (saved) {
    text = linkText(stored, {when: fxSheetWhen});
    problem = linkNeedsAttention(stored);
  } else {
    text = stored.recreated ? RECREATED_LINK : NO_LINK;
  }
  const result = $("fx-sheet-copy-result");
  if (result.textContent !== text) result.textContent = text;
  result.classList.toggle("err", problem);
  // Invalid input is only a link he pasted and Save refused; a kept link that fails a
  // later check is not his input's fault, so it is described, not marked invalid.
  if (fxSheet.refusal) input.setAttribute("aria-invalid", "true");
  else input.removeAttribute("aria-invalid");
}

async function saveExchangeRateSheetLink() {
  if (fxSheet.checking) return;
  const seq = ++fxSheet.linkSeq;
  const text = $("fx-sheet-tsv").value;
  fxSheet.checking = true;
  fxSheet.refusal = null;
  renderExchangeRateSheet();
  try {
    const stored = await readStored();
    // A sheet written before #2196 has no header on record yet; the engine's answer has it.
    const header = stored.header || (fxSheet.peek && fxSheet.peek.header) || null;
    const answer = await saveLink(text, header ? {...stored, header} : stored);
    // He edited the field while Google answered: this answer is for text that is gone.
    if (seq !== fxSheet.linkSeq) return;
    if (answer.record) {
      // The link alone: a write run may be saving the sheet's record meanwhile (#2196).
      await writeLink(answer.record.link);
      fxSheet.stored = {...fxSheet.stored, link: answer.record.link};
      fxSheet.draft = null;
    } else {
      fxSheet.refusal = answer.refused;
    }
  } catch (err) {
    // A store that refused the write, or any other surprise: said under the field, and
    // the button is free again.
    if (seq === fxSheet.linkSeq) {
      fxSheet.refusal = {result: "failed", message: String((err && err.message) || err)};
    }
  } finally {
    if (seq === fxSheet.linkSeq) {
      fxSheet.checking = false;
      renderExchangeRateSheet();
    }
  }
}

function editExchangeRateSheetLink(event) {
  fxSheet.draft = event.target.value;
  fxSheet.refusal = null;
  fxSheet.copied = "";
  // A Save still in flight answers for the old text: drop it, and let him save again.
  if (fxSheet.checking) {
    fxSheet.linkSeq += 1;
    fxSheet.checking = false;
  }
  renderExchangeRateSheet();
}

function pressExchangeRateSheetLink() {
  const mode = $("fx-sheet-copy").dataset.mode;
  if (mode === "save") return saveExchangeRateSheetLink();
  if (mode === "copy") return copyExchangeRateSheetLink();
  return undefined;
}

async function loadExchangeRateSheet({askGoogle = true} = {}) {
  fxSheet.stored = await readStored();
  fxSheet.readError = null;
  if (state.engineUp) {
    try {
      fxSheet.peek = await readEnginePage(fxSheet.stored.lastId || 0,
                                          {base: await backendBase(), peek: true});
    } catch (err) {
      fxSheet.peek = null;
      fxSheet.readError = err.message;
    }
  }
  if (askGoogle && fxSheet.stored.id && state.token && !isLocked(fxSheet.stored)
      && fxSheet.stored.account === fxSheetAccount()) {
    try {
      fxSheet.file = await fileState(state.token, fxSheet.stored.id);
    } catch (err) {
      // Only Google's 404 says the file is gone; any other refusal is the last outcome's
      // business, and the card keeps what it knew.
      if (err.kind === "missing") fxSheet.file = {missing: true};
    }
  }
  renderExchangeRateSheet();
}

async function runExchangeRateSheet({recreate = false} = {}) {
  if (fxSheet.busy || isLocked(await readStored())) return;
  fxSheet.busy = "writing";
  renderExchangeRateSheet();
  const account = fxSheetAccount();
  const startedAt = new Date().toISOString();
  try {
    const base = await backendBase();
    const {record} = await updateSheet(state.token, {
      stored: await readStored(), account, recreate, startedAt,
      readPage: (afterId) => readEnginePage(afterId, {base}),
      save: async (record) => {
        await writeStored(record);
        // The record the run began from carries its link as it was then; the link saved
        // since is the card's, and a recreated sheet (a new id) drops it (#2196).
        fxSheet.stored = withLink(record, fxSheet.stored.link);
        renderExchangeRateSheet();
      },
    });
    await writeStored({...record, outcome: {at: new Date().toISOString(), ok: true,
                                            automatic: false}});
    fxSheet.file = {trashed: false};
  } catch (err) {
    const latest = await readStored();
    delete latest.running;
    if (err.kind === "trashed") fxSheet.file = {trashed: true};
    else if (err.kind === "missing") fxSheet.file = {missing: true};
    const gone = err.kind === "trashed" || err.kind === "missing";
    await writeStored(gone ? latest : {...latest, outcome: outcomeOf(err)});
  }
  // Update now checks the saved link too, whatever the write did (#2196).
  try {
    const checked = await checkSavedLink(await readStored(), {runStartedAt: startedAt});
    if (checked.link) await writeCheck(checked.link);
  } finally {
    fxSheet.busy = "";
    await loadExchangeRateSheet({askGoogle: false});
  }
}

async function restoreExchangeRateSheet() {
  if (fxSheet.busy) return;
  fxSheet.busy = "restoring";
  renderExchangeRateSheet();
  try {
    await restoreFile(state.token, fxSheet.stored.id);
    fxSheet.file = {trashed: false};
  } catch (err) {
    const latest = await readStored();
    await writeStored({...latest, outcome: outcomeOf(err)});
  } finally {
    fxSheet.busy = "";
  }
  if (fxSheet.file && !fxSheet.file.trashed) await runExchangeRateSheet();
  else await loadExchangeRateSheet({askGoogle: false});
}

/**
 * Copy says how it went on its own button, never in the result line, which keeps the
 * link's last check (#2196). A refused clipboard leaves the link selected for Ctrl+C.
 */
async function copyExchangeRateSheetLink() {
  const input = $("fx-sheet-tsv");
  clearTimeout(fxSheet.copyTimer);
  try {
    await navigator.clipboard.writeText(input.value);
    fxSheet.copied = "copied";
  } catch (_) {
    fxSheet.copied = "failed";
    input.focus();
    input.select();
  }
  renderExchangeRateSheet();
  fxSheet.copyTimer = setTimeout(() => {
    fxSheet.copied = "";
    renderExchangeRateSheet();
  }, 3000);
}

async function switchExchangeRateSheet() {
  const on = $("fx-sheet-auto").checked;
  const stored = await readStored();
  try {
    await armAlarm(on);
    await writeStored({...stored, auto: on});
    fxSheet.stored = {...stored, auto: on};
  } catch (err) {
    $("fx-sheet-auto").checked = Boolean(stored.auto);
    out("finance-msg", "the hourly check could not be " + (on ? "armed" : "stopped") +
        ": " + esc(err.message), "err");
  }
  renderExchangeRateSheet();
}

// ---- the diesel sheet (#2198, design #2204) -----------------------------------
//
// In the Console, which never calls the engine (console.js:4): this card reads
// chrome.storage only and asks the service worker (dieselalarm.js) by message, and the
// worker reads the engine and writes Google. The words and their order are
// dieselsheet.js's. `waiting` is a press the worker has not answered yet; `draft`,
// `linkSeq`, `checking` and `refusal` are the link field's, as the exchange-rate card's.

const dsSheet = {stored: {}, waiting: "", error: "", draft: null, linkSeq: 0, checking: false,
                 refusal: null};

function renderDieselSheet() {
  const stored = dsSheet.stored || {};
  const account = fxSheetAccount();
  const trashed = Boolean(stored.id && stored.file && stored.file.trashed);
  const missing = Boolean(stored.id && stored.file && stored.file.missing);
  const otherAccount = Boolean(stored.id && stored.account && account
                               && stored.account !== account);
  const status = dsSheet.error && !isLocked(stored)
    ? {tone: "error", title: dsSheet.error, detail: "Press Update now"}
    : dieselStatus({account, stored, waiting: Boolean(dsSheet.waiting),
                    clock: fxSheetClock, when: fxSheetWhen});
  $("ds-sheet-state").dataset.tone = status.tone;
  $("ds-sheet-state-title").textContent = status.title;
  $("ds-sheet-state-detail").textContent = status.detail;

  // The facts state the sheet as written; before the first write ends, what it will hold.
  const engine = stored.engine || {};
  const summary = engine.summary || {};
  const shown = Boolean(stored.id) && !trashed && !missing && !otherAccount;
  $("ds-sheet-facts").classList.toggle("hidden", !shown);
  $("ds-sheet-countries").textContent =
    Number(stored.writtenAt ? stored.countries : summary.countries || 0).toLocaleString("en-US");
  $("ds-sheet-rows").textContent =
    Number(stored.writtenAt ? stored.rows : summary.rows || 0).toLocaleString("en-US");
  $("ds-sheet-written").textContent = stored.writtenAt ? fxSheetWhen(stored.writtenAt) : "Not yet";

  const locked = isLocked(stored) || Boolean(dsSheet.waiting);
  const ready = Boolean(engine.up) && Boolean(account);
  const showCreate = !stored.id || missing;
  $("ds-sheet-create").classList.toggle("hidden", !showCreate);
  $("ds-sheet-create").disabled = !ready || !summary.rows;
  setFxSheetBusyLabel("ds-sheet-create", showCreate && locked && dsSheet.waiting !== "restore",
                      "Creating…");
  $("ds-sheet-restore").classList.toggle("hidden", !trashed);
  $("ds-sheet-restore").disabled = !ready;
  setFxSheetBusyLabel("ds-sheet-restore", trashed && locked, "Restoring…");
  const showUpdate = Boolean(stored.id) && !trashed && !missing && !otherAccount;
  $("ds-sheet-update").classList.toggle("hidden", !showUpdate);
  $("ds-sheet-update").disabled = !ready;
  setFxSheetBusyLabel("ds-sheet-update", showUpdate && locked, "Updating…");

  const open = $("ds-sheet-open");
  open.classList.toggle("hidden", !shown || !stored.url);
  if (stored.url) open.href = stored.url;
  // No link to give before the first write has made the rows a link would show.
  $("ds-sheet-link").classList.toggle("hidden", !shown || (!stored.writtenAt && locked));
  renderDieselSheetLink(stored);

  const note = trashed || missing ? "" : sheetNote({account, stored});
  $("ds-sheet-note").classList.toggle("hidden", !note);
  $("ds-sheet-note-text").textContent = note;
  $("ds-sheet-auto").closest(".fx-sheet-auto-row").classList.toggle("hidden", !shown);
  $("ds-sheet-auto").checked = Boolean(stored.auto);
}

function renderDieselSheetLink(stored) {
  const saved = (stored.link && stored.link.url) || "";
  const input = $("ds-sheet-tsv");
  // What he typed survives every redraw, the storage listener's included (state 25).
  const shown = dsSheet.draft !== null ? dsSheet.draft : saved;
  if (input.value !== shown) input.value = shown;
  const editing = dsSheet.draft !== null && dsSheet.draft.trim() !== saved;
  const button = $("ds-sheet-save");
  button.querySelector("span").textContent = dsSheet.checking ? "Checking…" : "Save";
  if (dsSheet.checking) button.setAttribute("aria-disabled", "true");
  else button.removeAttribute("aria-disabled");
  button.disabled = !dsSheet.checking && (!input.value.trim() || !editing);
  $("ds-sheet-link-hint").textContent = !saved || editing
    ? (stored.recreated && !saved ? DS_RECREATED : DS_PUBLISH_STEPS) : DS_SAVED_HINT;

  let text = "\u00a0";
  let problem = false;
  if (dsSheet.checking) {
    text = "Checking the link…";
  } else if (dsSheet.refusal) {
    text = dieselRefusalText(dsSheet.refusal);
    problem = true;
  } else if (editing && saved) {
    text = NOT_CHECKED;
  } else if (saved) {
    text = dieselLinkText(stored, {when: fxSheetWhen});
    problem = dieselLinkNeedsAttention(stored);
  } else if (!editing) {
    text = NO_LINK;
  }
  const result = $("ds-sheet-save-result");
  if (result.textContent !== text) result.textContent = text;
  result.classList.toggle("err", problem);
  if (dsSheet.refusal) input.setAttribute("aria-invalid", "true");
  else input.removeAttribute("aria-invalid");
}

async function loadDieselSheet({peek = true} = {}) {
  try {
    dsSheet.stored = await readDieselStored();
  } catch (err) {
    dsSheet.error = String((err && err.message) || err);
  }
  renderDieselSheet();
  if (peek) askDieselWorker("peek");
}

/** A message to the worker; its outcome lands in storage, and the listener redraws. */
async function askDieselWorker(action) {
  if (action !== "peek") {
    if (dsSheet.waiting || isLocked(dsSheet.stored)) return;
    dsSheet.waiting = action;
    dsSheet.error = "";
    renderDieselSheet();
  }
  try {
    const answer = await chrome.runtime.sendMessage({type: DS_MESSAGE, action});
    if (answer && answer.ok === false) dsSheet.error = answer.error;
  } catch (err) {
    dsSheet.error = `The background worker did not answer: ${(err && err.message) || err}`;
  } finally {
    if (action !== "peek") dsSheet.waiting = "";
  }
  await loadDieselSheet({peek: false});
}

async function saveDieselSheetLink() {
  if (dsSheet.checking) return;
  const seq = ++dsSheet.linkSeq;
  dsSheet.checking = true;
  dsSheet.refusal = null;
  renderDieselSheet();
  try {
    const answer = await saveDieselLink($("ds-sheet-tsv").value, await readDieselStored());
    if (seq !== dsSheet.linkSeq) return;  // he edited the field while Google answered
    if (answer.link) {
      await writeDieselLink(answer.link);
      dsSheet.stored = {...dsSheet.stored, link: answer.link};
      dsSheet.draft = null;
    } else {
      dsSheet.refusal = answer.refused;
    }
  } catch (err) {
    if (seq === dsSheet.linkSeq) {
      dsSheet.refusal = {result: "failed", message: String((err && err.message) || err)};
    }
  } finally {
    if (seq === dsSheet.linkSeq) {
      dsSheet.checking = false;
      renderDieselSheet();
    }
  }
}

function editDieselSheetLink(event) {
  dsSheet.draft = event.target.value;
  dsSheet.refusal = null;
  if (dsSheet.checking) {
    dsSheet.linkSeq += 1;
    dsSheet.checking = false;
  }
  renderDieselSheet();
}

async function switchDieselSheet() {
  const on = $("ds-sheet-auto").checked;
  try {
    await armAlarm(on, chrome.alarms, DS_ALARM, DS_PERIOD_MINUTES);
    await writeDieselAuto(on);
    dsSheet.stored = {...dsSheet.stored, auto: on};
  } catch (err) {
    $("ds-sheet-auto").checked = Boolean(dsSheet.stored.auto);
    dsSheet.error = `The daily check could not be ${on ? "armed" : "stopped"}: ` +
      `${(err && err.message) || err}`;
  }
  renderDieselSheet();
}

// ---- display time zone (spec 33) -------------------------------------------
//
// The panel owns the CONTROL; timezone.js owns the preference, the sharing and
// the one formatter. Everything here is the sentence around the select: what
// the current choice looks like on a real time, and whether it reached the
// engine — because a preference that silently failed to save would come back
// on the next crawl and look like the panel had forgotten it.

let timeZoneControlReady = false;

function ensureTimeZoneControl() {
  if (timeZoneControlReady) return true;
  const time = window.ScrapeXTime;
  const select = $("ui_time_zone");
  if (!time || !select) return false;

  const {zones: all, complete} = time.zones();
  const detected = time.detected();
  const auto = document.createElement("option");
  auto.value = "";
  auto.textContent = detected ? `Detected (${detected})` : "Detected";
  select.replaceChildren(auto);
  all.forEach((id) => {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = id;
    select.append(option);
  });
  select.dataset.timeZoneComplete = String(complete);
  select.value = time.get().zone;
  // Added only after the expensive option list exists. From this point the
  // shared module may keep the value synchronized without having built it at
  // DOMContentLoaded.
  select.setAttribute("data-time-zone-select", "");
  select.addEventListener("change", () => {
    time.set(select.value);
    timeZoneEffect();
    out("timezone-msg", "saving…");
    confirmTimeZoneShared();
  });
  timeZoneControlReady = true;
  timeZoneEffect();
  return true;
}

function timeZoneEffect() {
  const time = window.ScrapeXTime;
  // A LIVE example in the issue's own shape, on the moment he is reading it.
  // "Asia/Riyadh" tells him nothing he can check; "30 July 2026, 2:05 PM"
  // beside a clock he can see tells him everything.
  //
  // The caveat rides here and NOT in #timezone-msg, which belongs to the save:
  // this function runs on every zone change, so writing the status region would
  // wipe the "Saved" line it had just been given.
  const {zones, complete} = time.zones();
  const caveat = complete ? "" :
    " This browser publishes no full zone list, so only " + zones.length +
    " zones can be offered.";
  $("timezone-example").textContent =
    "Right now this reads " + time.label(new Date().toISOString()) + "." + caveat;
  return time.resolution();
}

/** Report whether a chosen zone actually reached the engine.
 *
 * The module pushes on its own and swallows the result, which is right for a
 * colour and wrong for this: if the engine refuses the identifier or is down,
 * the workspace keeps showing the old zone and only this line can say so. */
async function confirmTimeZoneShared() {
  const chosen = window.ScrapeXTime.get().zone;
  try {
    const remote = await api("/api/timezone");
    const shared = remote && remote.timezone ? remote.timezone.zone : "";
    if (shared === chosen) {
      out("timezone-msg", chosen
        ? "Saved — the workspace pages show " + esc(chosen) + " too."
        : "Saved — every surface follows the zone each browser detects.", "ok");
    } else {
      out("timezone-msg", "saved on this device; the engine still has " +
        esc(shared || "no zone") + ". It will catch up when the engine is reachable.");
    }
  } catch (err) {
    out("timezone-msg", "saved on this device — the engine is not reachable, " +
      "so the workspace pages will catch up later (" + esc(err.message) + ")");
  }
}

// ---- sites -----------------------------------------------------------------

// The one rule, in jobsview.js, so a job and a source are named by the same domain.
function sourceDomain(url) { return domainOf(url); }

function sourceIdentity(source, compact = false, metricValue = null, metricLabel = "Row",
  { wrap = false } = {}) {
  const key = source.source_key || "";
  // The unmarked name is English and is required; _ar is the site's own
  // Arabic name and may be absent. English leads, as it always did.
  const name = source.source_name || key.replaceAll("_", " ");
  const domain = sourceDomain(source.base_url);
  const arabic = source.source_name_ar && source.source_name_ar !== name
    ? `<span class="source-identity-name" dir="auto">${esc(source.source_name_ar)}</span>` : "";
  return `<span class="source-identity${compact ? " source-identity-compact" : ""}">
    <strong class="source-identity-domain" dir="${domain ? "ltr" : "auto"}">${
      // WRAP (his choice D: Jobs, Schedules and Activity): a break after each dot,
      // never inside a label.
      wrap ? (domain || name).split(".").map(esc).join(".<wbr>") : esc(domain || name)}</strong>
    ${domain || arabic ? `<span class="source-identity-names"><span class="source-identity-name-en" dir="ltr">${esc(name)}</span>${
      arabic ? '<span class="source-identity-separator" aria-hidden="true">·</span>' : ""
    }${arabic}</span>` : ""}
    <span class="source-identity-footer">
      <code class="source-identity-key">${esc(key)}</code>
      ${metricValue == null ? "" : sourceMetric(metricValue, metricLabel)}
    </span>
  </span>`;
}

function sourceMetric(value, label) {
  return `<span class="source-identity-meta">
    <span class="source-identity-meta-bracket" aria-hidden="true">[</span>
    <small>${esc(label)}</small><span class="source-identity-meta-value">${esc(value)}</span>
    <span class="source-identity-meta-bracket" aria-hidden="true">]</span>
  </span>`;
}

function visibleSources() {
  const term = state.filter.trim().toLowerCase();
  return state.sources.filter((s) =>
    !term || (s.source_name || "").toLowerCase().includes(term) ||
    (s.source_name_ar || "").toLowerCase().includes(term) ||
    (s.source_key || "").toLowerCase().includes(term) ||
    (s.base_url || "").toLowerCase().includes(term));
}

// ---- kept pages: an interrupted crawl the owner can continue ---------------
//
// The engine has journaled every fetched page and resumed from it for a while,
// but nothing here ever SAID so — a source holding 871 pages looked exactly
// like one holding none, and the only button on offer was the one that throws
// them away. That is how elburoj reached nine runs and zero completions.

const keptPages = (source) => Number(source?.kept_pages || 0);

/** The interrupted run's own stopping point, in the display time zone.
 *
 * A date and not "3 hours ago": a journal can sit for days, and the question
 * this answers is WHICH run stopped here, not how long ago it was.
 *
 * It used to call toLocaleString() itself, which meant this line and the rest
 * of the product could disagree about what zone they were in. There is one
 * formatter now (timezone.js) and this returns its markup, so the value also
 * carries its raw UTC in a title and re-renders on a zone change for free. */
const fmtStopped = (iso) => window.ScrapeXTime.markup(iso, "short");

const pageCount = (n) => `${n.toLocaleString()} page${n === 1 ? "" : "s"}`;

/** Start a run that CONTINUES the journal instead of clearing it. */
async function resumeSource(key, button) {
  const source = state.sources.find((s) => s.source_key === key);
  if (!source) return;
  button.disabled = true;
  try {
    // The mode is chosen the same way the run-mode select chooses it for a
    // fresh run. The engine treats update and initial_crawl identically, but
    // the job history should still say which of the two this was.
    const r = await post("/api/jobs", {
      source_keys: [key], resume: true,
      run_mode: source.observations > 0 ? "update" : "initial_crawl",
    });
    state.jobRef = r.job_ref;
    await pollJob();
  } catch (e) {
    button.disabled = false;
    $("run-blocked").textContent = "Couldn't resume: " + e.message;
  }
}

function renderSites() {
  const box = $("sites");
  const shown = visibleSources();

  if (!state.sources.length) {
    box.innerHTML = `<div class="srow"><span class="muted">No sites yet. Open Source to register your first one.</span></div>`;
  } else if (!shown.length) {
    box.innerHTML = `<div class="srow"><span class="muted">No site matches “${esc(state.filter)}”.</span></div>`;
  } else {
    box.innerHTML = shown.map((s) => {
      const ready = s.implemented;
      const checked = state.selected.has(s.source_key) ? "checked" : "";
      const reason = ready ? "" :
        `<span class="chip off" title="No connector has shipped for this platform yet">Not supported yet</span>`;
      // The automation switch. Words carry the state, never colour alone; the
      // title says exactly what the switch gates — schedules, not your hand.
      // A PRICE SOURCE ONLY: no schedule fires a dataset or directory card yet, and
      // his ruling (2026-10-09) is that no switch is drawn for it until one does.
      // WITH THE ONE SWITCH (#1596) the chip only shows the schedule and opens its row.
      const auto = ready && !s.kind && scheduleSwitchOn()
        ? (state.schedules ? `<button type="button" class="chip" data-sched-link="${esc(s.source_key)}"
            aria-label="Schedule for ${esc(siteName(s))}: ${esc(scheduleSummary(s))}"
            >${esc(scheduleSummary(s))}</button>` : "")
        : ready && !s.kind ? `<button type="button" class="chip ${s.active ? "accent" : ""}"
            data-auto="${esc(s.source_key)}" aria-pressed="${s.active ? "true" : "false"}"
            title="Scheduled runs fire only while this is on. Running manually from this panel always works.">Auto: ${
              s.active ? "on" : "off"}</button>` : "";
      // What an interrupted crawl left behind, with its count and the moment
      // it stopped: "partly crawled" carrying no number is not something the
      // owner can decide anything from.
      //
      // It takes a full-width line UNDER the site rather than joining the chip
      // column beside it — "Resume 871 pages" is wide and never wraps, and in
      // a 360px panel it squeezed the domain down to "elburoj....", hiding
      // which site the offer was even about. Control first and the sentence
      // that explains it second, the same shape as the run button and its
      // hint: the list is a short scrollport, and the half of this block that
      // has to survive being scrolled past is the half he came here to press.
      const kept = keptPages(s);
      const stopped = kept ? fmtStopped(s.kept_at) : "";
      const keptBlock = kept ? `<span class="source-row-kept">
          <button type="button" class="chip accent" data-resume="${esc(s.source_key)}"
            title="Continue this crawl from the ${esc(pageCount(kept))} already kept. None of them is fetched again.">Resume ${
              esc(pageCount(kept))}</button>
          <span><strong>${esc(pageCount(kept))} kept</strong> from a run that
          stopped${stopped ? " " + stopped : ""}. Resume continues from
          there and re-fetches none of them; starting a run discards them.</span>
        </span>` : "";
      // A FIRST CRAWL THAT STOPPED PARTWAY, said on its own row. The source holds rows, so
      // Run offers Update, and Update reads what changed; the engine reads the areas the
      // first crawl did not reach before that, and this line is where he learns so. The
      // numbers are the engine's (`first_crawl`: sent once part of it is read and while
      // it is incomplete; `stopped_at` is when the last crawl that left areas unread
      // ended, so the sentence holds after an update that read some of them too).
      const partial = s.first_crawl;
      const partialBlock = partial ? `<span class="source-row-kept">
          <span><strong>${fmtCount(partial.read)} of ${fmtCount(partial.of)} ${
            esc(partial.unit)} read</strong> when the last crawl stopped${
            partial.stopped_at ? " " + fmtStopped(partial.stopped_at) : ""}. An update
          reads ${partial.of - partial.read === 1 ? "the last one"
            : `the other ${fmtCount(partial.of - partial.read)}`} first.</span>
        </span>` : "";
      return `<div class="srow ${ready ? "" : "off"}">
        <label>
          <input type="checkbox" data-key="${esc(s.source_key)}" ${checked} ${ready ? "" : "disabled"}>
          ${sourceIdentity(s, true, Number(s.observations || 0).toLocaleString())}
        </label>
        <span class="source-row-actions">
          ${auto}${reason}
        </span>
        ${keptBlock}${partialBlock}
      </div>`;
    }).join("");
    box.querySelectorAll("input[data-key]").forEach((cb) =>
      cb.addEventListener("change", () => {
        cb.checked ? state.selected.add(cb.dataset.key) : state.selected.delete(cb.dataset.key);
        renderSelected();
        refreshRunButton();
      }));
    box.querySelectorAll("button[data-resume]").forEach((button) =>
      button.addEventListener("click", () =>
        resumeSource(button.dataset.resume, button)));
    box.querySelectorAll("button[data-sched-link]").forEach((button) =>
      button.addEventListener("click", () => openScheduleRow(button.dataset.schedLink)));
    box.querySelectorAll("button[data-auto]").forEach((button) =>
      button.addEventListener("click", async () => {
        const key = button.dataset.auto;
        const source = state.sources.find((s) => s.source_key === key);
        if (!source) return;
        button.disabled = true;
        try {
          await post("/api/sources/" + encodeURIComponent(key) + "/active",
                     { active: !source.active });
          await loadSources();               // re-render from the server's truth
        } catch (e) {
          button.disabled = false;
          button.textContent = "Auto: failed";
          button.title = e.message;          // e.g. a placeholder that refuses activation
        }
      }));
  }
  renderSelected();
  refreshRunButton();
}

function renderSourceManager() {
  const box = $("source-manager-list");
  const term = state.sourceFilter.trim().toLowerCase();
  const shown = state.sources.filter((source) => sourceMatches(source, term));

  $("source-manager-count").textContent = state.sources.length
    ? `${shown.length} of ${state.sources.length}`
    : "";

  if (!state.sources.length) {
    box.innerHTML = `<div class="source-manager-empty">
      No sources yet. Add your first source to start collecting data.
    </div>`;
    return;
  }
  if (!shown.length) {
    box.innerHTML = `<div class="source-manager-empty">
      No source matches “${esc(state.sourceFilter)}”.
    </div>`;
    return;
  }

  box.innerHTML = shown.map((source) => {
    const status = source.implemented ? "Ready" : "Connector unavailable";
    return `<article class="source-manager-card">
      <div class="source-manager-card-copy">
        ${sourceIdentity(
          source, false, Number(source.observations || 0).toLocaleString())}
        <span class="source-manager-card-meta muted text-xs">
          <span class="dot ${source.implemented ? "on" : "off"}" aria-hidden="true"></span>
          <span>${status}</span>
          ${source.kind ? "" : scheduleSwitchOn() ? (state.schedules
            ? `<span aria-hidden="true">·</span><span>${esc(scheduleSummary(source))}</span>` : "")
            : `<span aria-hidden="true">·</span>
          <span>Automation ${source.active ? "on" : "off"}</span>`}
        </span>
      </div>
      <button type="button" class="ghost source-manager-edit"
              data-edit-source="${esc(source.source_key)}"
              aria-label="Edit ${esc(sourceDomain(source.base_url) ||
                source.source_name || source.source_key)}">
        Edit
        ${icon("material-open-in-new", "sm")}
      </button>
    </article>`;
  }).join("");

  box.querySelectorAll("[data-edit-source]").forEach((button) =>
    button.addEventListener("click", () => openSourceEditor(button.dataset.editSource)));
}

// ---- which columns a source shows, from the panel ---------------------------
//
// Owner ruling, 2026-08-01: «انا عاوز extension غرفة التحكم فى كل شى — يعنى
// مينفعش يكون فى ميزة على الويب لا توجد فى extension».
//
// The same endpoint the web page's chooser uses — /api/fields/{source} — because
// two writers of one order is how the grid and the chooser came to disagree in
// the first place. The panel is the control room; it does not get its own path
// to the same fact.

async function loadSourceColumns(sourceKey) {
  const list = $("source-columns-list");
  const origin = $("source-columns-origin");
  if (!list) return;
  list.innerHTML = "";
  out("source-columns-result", "");
  try {
    const answer = await api("/api/fields/" + encodeURIComponent(sourceKey));
    const fields = answer.fields || [];
    // Whose order this is. The owner should never have to wonder whether an
    // update replaced an arrangement he made.
    origin.textContent = answer.order_source === "yours"
      ? "This is the order you arranged."
      : "This is the agreed order — identity, then the offer, then the filing.";
    if (!fields.length) {
      list.innerHTML = `<li class="muted text-xs">This source has no columns yet — it has not been crawled.</li>`;
      return;
    }
    fields.forEach((field, index) => {
      const item = document.createElement("li");
      item.className = "row source-column-row";
      const shown = !field.is_hidden;
      item.innerHTML =
        `<label class="row gap-1"><input type="checkbox" data-column-visible="${esc(field.field_key)}"` +
        `${shown ? " checked" : ""}> <span>${esc(field.display_name || field.original_name || field.field_key)}</span></label>` +
        `<span class="spacer"></span>` +
        `<button type="button" class="ghost compact" data-column-up="${esc(field.field_key)}"` +
        `${index === 0 ? " disabled" : ""} aria-label="Move up">↑</button>` +
        `<button type="button" class="ghost compact" data-column-down="${esc(field.field_key)}"` +
        `${index === fields.length - 1 ? " disabled" : ""} aria-label="Move down">↓</button>`;
      list.append(item);
    });
    state.sourceColumns = fields.map((field) => field.field_key);
  } catch (err) {
    list.innerHTML = "";
    out("source-columns-result", "could not read the columns: " + esc(err.message), "err");
  }
}

async function saveSourceColumns(sourceKey, body) {
  out("source-columns-result", "saving…");
  try {
    await post("/api/fields/" + encodeURIComponent(sourceKey), body);
  } catch (err) {
    out("source-columns-result", "not saved: " + esc(err.message), "err");
    return;
  }
  await loadSourceColumns(sourceKey);
  out("source-columns-result", "saved — the table and the export both follow this", "ok");
}

function wireSourceColumns() {
  const list = $("source-columns-list");
  if (!list) return;
  list.addEventListener("change", (event) => {
    const key = event.target.dataset && event.target.dataset.columnVisible;
    if (!key) return;
    saveSourceColumns(state.editingSourceKey,
                      {field_key: key, hidden: !event.target.checked});
  });
  list.addEventListener("click", (event) => {
    const button = event.target.closest("[data-column-up],[data-column-down]");
    if (!button) return;
    const key = button.dataset.columnUp || button.dataset.columnDown;
    const order = (state.sourceColumns || []).slice();
    const at = order.indexOf(key);
    const to = button.dataset.columnUp ? at - 1 : at + 1;
    if (at < 0 || to < 0 || to >= order.length) return;
    order[at] = order[to];
    order[to] = key;
    saveSourceColumns(state.editingSourceKey, {order});
  });
  const reset = $("source-columns-reset");
  if (reset) {
    reset.addEventListener("click", () =>
      saveSourceColumns(state.editingSourceKey, {reset: true}));
  }
}

/** The editor before its source is read, or when it cannot be: its heading and Back, and
 *  one card in place of the source's own -- a loader, a refusal (`warn`), or a fact. */
function sourceEditorPending(key, html, warn = false) {
  state.editingSourceKey = key;
  $("view-source-edit").classList.add("is-pending");
  const status = $("source-edit-status");
  status.className = warn ? "card warn" : "card";
  status.innerHTML = html;
  status.hidden = false;
  if (currentViewName() === "source-edit") return;
  showView("source-edit");
  requestAnimationFrame(() => $("source-edit-back").focus({preventScroll: true}));
}

function renderSourceEditor(source) {
  $("view-source-edit").classList.remove("is-pending");
  $("source-edit-status").hidden = true;
  state.editingSourceKey = source.source_key;
  state.editingRulesKey = source.site_key || source.source_key;
  state.sourceRules = null;
  // A PRICE SOURCE IS A MANIFEST ENTRY; a dataset or directory card has a `kind`.
  // Its name, URL, key, columns and the remove/erase actions are price-path routes
  // that answer 404 for it, and a control that cannot work is not drawn.
  const price = !source.kind;
  document.querySelectorAll("#view-source-edit [data-price-only]").forEach(
    (node) => { node.hidden = !price; });
  // AN ENGINE WITHOUT /rules (older than `source_rules`) still edits a price source
  // the way it always did: its name, URL and robots choice through /edit, the switch
  // through /active. What it cannot serve is not drawn -- the agent and pace, where
  // each value comes from, Clear -- and a directory, which it saves nothing for, gets
  // neither its robots choice nor a Save.
  const mode = sourceRulesMode();
  state.sourceRulesMode = mode;
  const legacy = mode === "legacy";
  document.querySelectorAll("#view-source-edit [data-rules-only]").forEach(
    (node) => { node.hidden = legacy; });
  $("source-edit-robots-card").hidden = legacy && !price;
  $("source-edit-form").hidden = legacy && !price;
  $("source-edit-identity").innerHTML = sourceIdentity(
    source, false, Number(source.observations || 0).toLocaleString());
  for (const id of ["active", "robots", "agent", "pace"]) {
    $(`source-edit-${id}-origin`).textContent =
      mode === "rules" ? "Reading where this comes from…" : "";
  }
  document.querySelectorAll("[data-clear-rule]").forEach((button) => { button.hidden = true; });
  // NOTHING LEFT FROM THE LAST SOURCE OPENED: the controls /rules fills start from
  // this source's own card, and stay held until /rules answers.
  renderRobotsChoice(source);
  $("source-edit-agent").value = "";
  $("source-edit-agent").placeholder = "";
  $("source-edit-pace").value = "";
  $("source-edit-pace").placeholder = "";

  const ready = Boolean(source.implemented);
  $("source-edit-readiness").innerHTML =
    `<span class="dot ${ready ? "on" : "off"}" aria-hidden="true"></span>
     <span>${ready ? "Ready" : "Connector unavailable"}</span>`;
  $("source-edit-domain").textContent = sourceDomain(source.base_url) || "—";
  $("source-edit-family").textContent = source.family || "—";
  // Editable now, not read-only text: the owner asked to change a registered
  // source rather than delete and re-add it.
  $("source-edit-name").value = source.source_name || "";
  $("source-edit-name-ar").value = source.source_name_ar || "";
  $("source-edit-url").value = source.base_url || "";
  $("source-edit-key").value = source.source_key || "";
  $("source-edit-currency").value = source.currency || "";
  if ($("source-edit-vat")) $("source-edit-vat").value = source.vat_mode || "incl";
  out("source-edit-rename-result", "");
  out("source-edit-danger-result", "");
  $("source-edit-wipe-scope").textContent = "";
  if (!price) {
    // What a card holds is on the card itself; this route is the manifest's.
    $("source-edit-holds").textContent = "—";
  } else {
    $("source-edit-holds").textContent = "…";
    loadSourceColumns(source.source_key);
    // What it HOLDS, fetched rather than guessed: a destructive button that says
    // how much it is about to erase is the difference between a choice and a
    // guess. Failure here must not block the editor, so it degrades to a dash.
    api("/api/sources/" + encodeURIComponent(source.source_key)).then((detail) => {
      if (state.editingSourceKey !== source.source_key) return;   // moved on
      const holds = detail.holds || {};
      const parts = [];
      if (holds.products) parts.push(`${holds.products.toLocaleString()} products`);
      if (holds.observations) parts.push(`${holds.observations.toLocaleString()} prices`);
      if (holds.details) parts.push(`${holds.details.toLocaleString()} details`);
      $("source-edit-holds").textContent = parts.length ? parts.join(" · ") : "nothing yet";
      $("source-edit-wipe-scope").textContent = parts.length
        ? `This would erase ${parts.join(", ")}.` : "";
    }).catch(() => { $("source-edit-holds").textContent = "—"; });
  }

  $("source-edit-fold").checked = Boolean(source.fold_variants);
  $("source-edit-active").checked = Boolean(source.active);
  holdRuleControls(!legacy);
  $("source-edit-save").disabled = !ready;
  $("source-edit-active-help").textContent = ready
    ? "Manual runs remain available when automation is off."
    : "Automation cannot be enabled until this connector is available.";
  // READ-ONLY WITH THE ONE SWITCH (#1596): the schedule, linked to its row, where the
  // switch was. A source with no connector keeps its sentence and a disabled switch.
  const linked = price && ready && scheduleSwitchOn();
  $("source-edit-active").closest("label").hidden = linked;
  $("source-edit-active-origin").parentElement.hidden = linked || legacy;
  $("source-edit-schedule").hidden = !linked;
  // Schedules unread: the reason, not a nameless button.
  const read = linked && Boolean(state.schedules);
  $("source-edit-schedule-link").hidden = !read;
  $("source-edit-schedule-link").textContent = read ? scheduleSummary(source) : "";
  $("source-edit-schedule-note").textContent = linked && !read
    ? "The schedules couldn't be read from the engine, so this one isn't shown." : "";
  out("source-edit-result", "");
  // AFTER the result line is emptied, so what reading the rules says -- or why they
  // cannot be read -- stays said. Unread, his crawl choices stay held.
  if (mode === "rules") loadSourceRules(state.editingRulesKey);
  if (mode === "refused") {
    out("source-edit-result", esc(capabilityRefusal("source_rules")), "err");
  }
}

// WHICH EDITOR THIS ENGINE GETS (§1.6, #1584). `rules`: it deploys /rules. `legacy`:
// it is KNOWN not to -- its version report lists no `source_rules`, or it is too old
// to report at all (404) -- so the editor saves as it did before /rules. `refused`:
// nothing can be known -- the report failed or timed out, this extension is older than
// the capability, or Chrome did not say its version -- so the refusal is said and his
// crawl choices are held. Guessing `legacy` there sends robots to an /edit that, on a
// new engine, refuses them.
function sourceRulesMode() {
  if (!capabilityRefusal("source_rules")) return "rules";
  const deployed = deployedFrom(state.versionReport);
  if ((deployed && !deployed.source_rules) || state.versionStatus === "unsupported") {
    return "legacy";
  }
  return "refused";
}

// The controls /rules fills, held while its answer is not in: anything typed into
// them would be drawn over by the answer, or saved against a value never read. The
// switch also waits for a connector that works.
function holdRuleControls(held) {
  for (const id of ["robots", "robots-enforce", "robots-delay", "agent", "pace"]) {
    $(`source-edit-${id}`).disabled = held;
  }
  const source = state.sources.find((item) => item.source_key === state.editingSourceKey);
  $("source-edit-active").disabled = held || !(source && source.implemented);
}

// robots.txt, per site. Kept together so the three steps read in the order the
// owner takes them: what the site says, what he chose, what that will do.
function renderRobotsChoice(source) {
  const choice = source.robots || "default";
  $("source-edit-robots").value = choice;
  const custom = source.robots_custom || {};
  $("source-edit-robots-enforce").checked = Boolean(custom.enforce_disallow);
  $("source-edit-robots-delay").value =
    custom.crawl_delay_s === null || custom.crawl_delay_s === undefined
      ? "" : String(custom.crawl_delay_s);
  $("source-edit-robots-custom").classList.toggle("hidden", choice !== "custom");
  // The consequence, in the same breath as the choice. A dropdown that does not
  // say what it will do is asking the owner to guess.
  const general = state.sourceRules && state.sourceRules.general;
  const says = {
    default: "Whatever the Settings page says. Today that is: "
           + (general && general.obey_disallow
             ? "disallowed paths are not fetched."
             : "disallowed paths are crawled and the run says so."),
    obey: "Disallowed paths are NOT fetched, and the site's own delay is used. "
        + "On a site that disallows this source's pages, that means it collects "
        + "nothing — check the site first.",
    custom: "This site only. Nothing else changes.",
  };
  $("source-edit-robots-consequence").textContent = says[choice] || "";
}

async function lookAtRobots() {
  // The SITE's key: a directory card's robots.txt is its site's (#1584).
  const key = state.editingRulesKey;
  if (!key) return;
  const box = $("source-edit-robots-report");
  const button = $("source-edit-robots-look");
  button.disabled = true;
  box.textContent = "Reading " + key + "'s robots.txt…";
  try {
    const report = await api("/api/sources/" + encodeURIComponent(key) + "/robots");
    const lines = [report.summary];
    if (report.names_us) {
      lines.push("This site names " + report.names_us + " specifically.");
    }
    if (report.would_block_everything) {
      // THE ONE THAT CHANGES THE ANSWER, said plainly and not as a footnote.
      lines.push("Obeying would leave this source with nothing to collect.");
    }
    // AN UNREACHABLE robots.txt PAUSES EVERY CRAWL OF THE SITE (#1585, RFC 9309),
    // not only a disallowed path, so the summary -- which already says so -- is the
    // whole answer. The disallowed-path line would repeat it under a heading that
    // suggests the other paths are fine.
    // NOR FOR A BROWSER SOURCE (`crawl_reads_robots` false): its crawl reads no
    // robots.txt, the summary already says so, and the line would say it again.
    if (!report.unreachable && report.crawl_reads_robots !== false
        && report.on_a_disallowed_path && report.on_a_disallowed_path.reason) {
      lines.push("On a disallowed path today: " + report.on_a_disallowed_path.reason);
    }
    box.textContent = lines.join(" ");
    box.classList.toggle("warn",
      Boolean(report.would_block_everything || report.unreachable));
  } catch (error) {
    box.textContent = "Could not read it: " + (error && error.message ? error.message : error);
  } finally {
    button.disabled = false;
  }
}

// ---- his choices for one source, and where each value comes from (#1584) -------
//
// His rulings: one system -- general rules on the Settings page, overridden per
// source; clearing a choice returns the field to what the source ships with; and the
// panel says where each value comes from. GET /api/sources/{key}/rules answers each
// field's value, its `origin` -- `choice` (his), `source` (its sources.yaml entry or
// its directory) or `general` (the Settings page) -- and the value it ships with.

//: Where a value comes from, in the words he reads.
const RULE_ORIGINS = {
  choice: "Your choice",
  source: "From the source",
  general: "Your general rule (Settings)",
};

//: The element ids each field is drawn in, under `source-edit-…`.
const RULE_IDS = {active: "active", robots: "robots", user_agent: "agent",
                  crawl_pace_s: "pace"};

const ROBOTS_WORDS = {
  default: "the tool default",
  obey: "obey this site's robots.txt",
  custom: "a custom rule for this site",
};

// A number typed into the panel, sent AS a number (#1584: the robots box sent the
// delay as text, which the engine refuses). What is not a finite number is sent as
// typed, so the engine's sentence says what is wrong rather than JSON turning NaN
// into null -- which would read as "clear my choice".
function ruleNumber(text) {
  const number = Number(text);
  return Number.isFinite(number) ? number : text;
}

// One value, in words: what the field does with it.
function ruleValueText(field, value) {
  if (field === "active") return value ? "on" : "off";
  if (field === "robots") return ROBOTS_WORDS[value] || String(value);
  if (field === "crawl_pace_s") return `${value} s between requests`;
  return String(value);
}

// What a field follows when nothing is chosen and the source ships nothing: the
// general rule, said with its value.
function ruleGeneralText(field, answer) {
  const general = answer.general || {};
  if (field === "user_agent") return general.user_agent || "the browser's own";
  if (field === "crawl_pace_s") return ruleValueText(field, general.crawl_pace_s);
  return general.obey_disallow ? "disallowed paths are not fetched"
    : "disallowed paths are crawled and the run says so";
}

// Whether the source ships an opinion on the field, and so what clearing returns to.
function ruleShipsOpinion(field, item) {
  if (field === "active") return true;
  if (field === "robots") return item.shipped !== "default";
  return item.shipped !== null && item.shipped !== undefined;
}

// The sentence under a field: where its value comes from, and -- for his choice --
// what clearing it returns to.
function ruleOrigin(field, answer) {
  const item = answer.fields[field];
  if (item.origin === "choice") {
    // Mid-sentence, so only its first letter drops: "Settings" names a page.
    const back = ruleShipsOpinion(field, item)
      ? `the source's: ${ruleValueText(field, item.shipped)}`
      : `${RULE_ORIGINS.general[0].toLowerCase()}${RULE_ORIGINS.general.slice(1)}: `
        + ruleGeneralText(field, answer);
    return `${RULE_ORIGINS.choice}. Clearing it returns to ${back}.`;
  }
  if (item.origin === "source") {
    return `${RULE_ORIGINS.source}: ${ruleValueText(field, item.value)}.`;
  }
  return `${RULE_ORIGINS.general}: ${ruleGeneralText(field, answer)}.`;
}

// What the editor's controls hold, read once. `active` is null where no switch is
// drawn -- a directory's -- so it is never sent from there.
function sourceRulesForm(answer) {
  return {
    active: answer.kind === "price" && !scheduleSwitchOn()
      ? $("source-edit-active").checked : null,
    robots: $("source-edit-robots").value,
    enforce: $("source-edit-robots-enforce").checked,
    delay: $("source-edit-robots-delay").value.trim(),
    agent: $("source-edit-agent").value.trim(),
    pace: $("source-edit-pace").value.trim(),
  };
}

// ONLY WHAT CHANGED, so a save that touched the pace never records a choice for the
// agent the field merely displayed. An emptied agent or pace is sent as null, which
// clears his choice; a field following its source or general rule is drawn empty, so
// leaving it empty sends nothing.
function ruleChanges(answer, form) {
  const fields = answer.fields;
  const changes = {};
  if (form.active !== null && form.active !== fields.active.value) {
    changes.active = form.active;
  }
  const custom = form.robots === "custom"
    ? {enforce_disallow: form.enforce,
       crawl_delay_s: form.delay === "" ? null : ruleNumber(form.delay)}
    : null;
  if (form.robots !== fields.robots.value
      || JSON.stringify(custom) !== JSON.stringify(fields.robots.custom)) {
    changes.robots = form.robots;
    if (custom) changes.robots_custom = custom;
  }
  const shown = (item) => (item.origin === "general" ? "" : String(item.value ?? ""));
  if (form.agent !== shown(fields.user_agent)) {
    changes.user_agent = form.agent === "" ? null : form.agent;
  }
  if (form.pace !== shown(fields.crawl_pace_s)) {
    changes.crawl_pace_s = form.pace === "" ? null : ruleNumber(form.pace);
  }
  return changes;
}

// Draw one field of GET /rules' answer: its control and the sentence under it. One
// field at a time, so clearing one choice leaves what he is typing into the others.
function renderRuleField(field, answer) {
  const item = answer.fields[field];
  const shown = item.origin === "general" ? "" : String(item.value ?? "");
  if (field === "active") {
    $("source-edit-active").checked = Boolean(item.value);
  } else if (field === "robots") {
    renderRobotsChoice({robots: item.value, robots_custom: item.custom});
  } else if (field === "user_agent") {
    $("source-edit-agent").value = shown;
    $("source-edit-agent").placeholder = (answer.general || {}).user_agent || "";
  } else {
    $("source-edit-pace").value = shown;
    $("source-edit-pace").placeholder = String((answer.general || {}).crawl_pace_s ?? "");
  }
  $(`source-edit-${RULE_IDS[field]}-origin`).textContent = ruleOrigin(field, answer);
  document.querySelector(`[data-clear-rule="${field}"]`).hidden = item.origin !== "choice";
}

// Draw the whole answer, and let go of the controls it fills.
function renderSourceRules(answer) {
  state.sourceRules = answer;
  for (const field of Object.keys(RULE_IDS)) renderRuleField(field, answer);
  holdRuleControls(false);
}

// Read his choices for a source and draw them. Answers what it drew, or null when the
// engine could not say -- and then the controls stay held, and Save reads again.
async function loadSourceRules(key) {
  try {
    const answer = await api("/api/sources/" + encodeURIComponent(key) + "/rules");
    if (state.editingRulesKey !== key) return null;     // moved on
    renderSourceRules(answer);
    return answer;
  } catch (error) {
    if (state.editingRulesKey !== key) return null;
    for (const id of Object.values(RULE_IDS)) $(`source-edit-${id}-origin`).textContent = "";
    out("source-edit-result", `${icon("material-close", "sm")} Could not read how this `
        + `source is crawled: ${esc(error.message)}. Its crawl choices stay locked until `
        + "it is read; Save changes reads it again.", "err icon-label");
    return null;
  }
}

// Clear one choice: the field returns to what the source ships with, or to his
// general rule where it ships nothing. `robots` clears its custom rule with it. Only
// that field is drawn again, and focus goes to it -- the button it was on is gone.
async function clearSourceRule(field) {
  const key = state.editingRulesKey;
  if (!key) return;
  out("source-edit-result", "Clearing your choice…", "muted");
  try {
    const answer = await post("/api/sources/" + encodeURIComponent(key) + "/rules",
                              {[field]: null});
    state.sourceRules = answer;
    renderRuleField(field, answer);
    $(`source-edit-${RULE_IDS[field]}`).focus({preventScroll: true});
    const source = state.sources.find((item) => item.source_key === state.editingSourceKey);
    if (field === "active" && source) {
      source.active = answer.fields.active.value;
      renderSites();
      renderSourceManager();
    }
    out("source-edit-result", `${icon("material-check", "sm")} Cleared. `
        + esc(ruleOrigin(field, answer)), "ok icon-label");
  } catch (error) {
    out("source-edit-result", `${icon("material-close", "sm")} ${esc(error.message)}`,
        "err icon-label");
  }
}

function openSourceEditor(sourceKey) {
  const source = state.sources.find((item) => item.source_key === sourceKey);
  if (!source) return;
  renderSourceEditor(source);
  showView("source-edit");
  requestAnimationFrame(() => $("source-edit-back").focus({preventScroll: true}));
}

async function saveSourceEditor() {
  const source = state.sources.find(
    (item) => item.source_key === state.editingSourceKey);
  if (!source) {
    out("source-edit-result", "This source is no longer available.", "err");
    return;
  }
  // ASKED AGAIN, not trusted from when the editor opened: an engine upgraded or
  // restarted since answers the other route's request with a 400 or a 404. Redrawn
  // for the engine now answering, and nothing written.
  if (sourceRulesMode() !== state.sourceRulesMode) {
    renderSourceEditor(source);
    out("source-edit-result", `${icon("material-close", "sm")} The engine changed `
        + "while this was open, so nothing was saved. The editor now shows what it "
        + "supports; check your changes and save again.", "err icon-label");
    return;
  }
  const button = $("source-edit-save");
  button.disabled = true;
  out("source-edit-result", "Saving changes…", "muted");

  // THE MANIFEST'S FIELDS, for a price source: what the site is and how it is read.
  const edits = {
    source_name: $("source-edit-name").value.trim(),
    source_name_ar: $("source-edit-name-ar").value.trim(),
    base_url: $("source-edit-url").value.trim(),
    currency: $("source-edit-currency").value.trim(),
    vat_mode: $("source-edit-vat").value,
    fold_variants: $("source-edit-fold").checked,
  };

  if (state.sourceRulesMode === "legacy") {
    // AN ENGINE WITHOUT /rules, exactly as the editor saved before it (#1584): the
    // robots choice is a manifest field there, and the switch has its own route.
    // Only a price source reaches here -- a directory's Save is not drawn.
    const wanted = $("source-edit-active").checked;
    edits.robots = $("source-edit-robots").value;
    // The custom rule rides along only when it is the chosen one.
    if (edits.robots === "custom") {
      const delay = $("source-edit-robots-delay").value.trim();
      edits.robots_custom = {
        enforce_disallow: $("source-edit-robots-enforce").checked,
        crawl_delay_s: delay === "" ? null : ruleNumber(delay),
      };
    } else {
      edits.robots_custom = null;
    }
    try {
      // robots_custom is an OBJECT, compared as JSON: String() of any two objects
      // differs, which would report a change on every save.
      const changed = Object.entries(edits).some(([field, value]) =>
        field === "robots_custom"
          ? JSON.stringify(source[field] ?? null) !== JSON.stringify(value ?? null)
          : String(source[field] ?? "") !== String(value));
      if (changed) {
        await post("/api/sources/" + encodeURIComponent(source.source_key) + "/edit", edits);
        Object.assign(source, edits);
      }
      const flipped = wanted !== Boolean(source.active);
      if (flipped) {
        await post("/api/sources/" + encodeURIComponent(source.source_key) + "/active",
                   {active: wanted});
        source.active = wanted;
      }
      if (changed || flipped) {
        renderSites();
        renderSourceManager();
      }
      renderSourceEditor(source);
      out("source-edit-result", `${icon("material-check", "sm")} Changes saved.`,
          "ok icon-label");
    } catch (error) {
      button.disabled = false;
      out("source-edit-result", `${icon("material-close", "sm")} ${esc(error.message)}`,
          "err icon-label");
    }
    return;
  }

  // His crawl rules are NOT manifest fields any more (#1584) -- the engine refuses
  // them on /edit and keeps them in the warehouse, where a restart cannot lose them.
  let detailsSaved = false;
  try {
    if (!source.kind && Object.entries(edits).some(([field, value]) =>
      String(source[field] ?? "") !== String(value))) {
      await post("/api/sources/" + encodeURIComponent(source.source_key) + "/edit", edits);
      Object.assign(source, edits);
      detailsSaved = true;
    }
    // AN ENGINE THAT CANNOT SAY whether it has /rules: the details are saved, his
    // crawl choices were held, and the refusal says what to do.
    if (state.sourceRulesMode === "refused") {
      if (detailsSaved) {
        renderSites();
        renderSourceManager();
      }
      button.disabled = false;
      out("source-edit-result", (detailsSaved ? "The name and details were saved. " : "")
          + esc(capabilityRefusal("source_rules")), "err");
      return;
    }
    // NOT YET READ: the rule controls were held, so nothing in them is his to save.
    // Read again, so the next Save can carry them.
    let answer = state.sourceRules;
    if (!answer) {
      answer = await loadSourceRules(state.editingRulesKey);
      if (!answer) {
        if (detailsSaved) {
          renderSites();
          renderSourceManager();
        }
        button.disabled = false;
        out("source-edit-result", `${icon("material-close", "sm")} `
            + (detailsSaved ? "The name and details were saved. " : "")
            + "How this source is crawled could not be read, so its crawl choices "
            + "cannot change yet.", "err icon-label");
        return;
      }
    }
    // HIS CHOICES FOR THE SOURCE, only what changed, in one request to the warehouse.
    const rules = ruleChanges(answer, sourceRulesForm(answer));
    if (Object.keys(rules).length) {
      const saved = await post(
        "/api/sources/" + encodeURIComponent(state.editingRulesKey) + "/rules", rules);
      renderSourceRules(saved);
      if ("active" in rules) source.active = saved.fields.active.value;
    }
    if (detailsSaved || "active" in rules) {
      renderSites();
      renderSourceManager();
    }
    button.disabled = false;
    out("source-edit-result", `${icon("material-check", "sm")} Changes saved.`, "ok icon-label");
  } catch (error) {
    // HALF SAVED IS SAID AS HALF: the name and details went in before the crawl
    // choices were refused, and the lists show the name he now has.
    if (detailsSaved) {
      renderSites();
      renderSourceManager();
    }
    button.disabled = false;
    out("source-edit-result", `${icon("material-close", "sm")} `
        + (detailsSaved ? "The name and details were saved; your crawl choices were "
          + "not: " : "") + esc(error.message), "err icon-label");
  }
}

async function renameSourceKey() {
  const source = state.sources.find((i) => i.source_key === state.editingSourceKey);
  if (!source) return;
  const wanted = $("source-edit-key").value.trim();
  if (!wanted || wanted === source.source_key) {
    out("source-edit-rename-result", "That is already its key.", "muted");
    return;
  }
  // Confirmed by TYPING, not a click: this moves every stored row, and a
  // habitual OK is not a decision.
  const typed = window.prompt(
    `Rename ${source.source_key} to ${wanted}?

` +
    "Every product, price, saved layout, schedule and log entry moves with " +
    "the name, in one step.\n\nType the NEW key to confirm:");
  if (typed !== wanted) {
    out("source-edit-rename-result", "Not renamed.", "muted");
    return;
  }
  out("source-edit-rename-result", "Moving the data…", "muted");
  try {
    const result = await post(
      "/api/sources/" + encodeURIComponent(source.source_key) + "/rename",
      {source_key: wanted});
    const moved = Object.entries(result.moved || {})
      .map(([table, n]) => `${n} in ${table}`).join(", ");
    state.editingSourceKey = wanted;
    await loadSources();
    const renamed = state.sources.find((i) => i.source_key === wanted);
    if (renamed) renderSourceEditor(renamed);
    out("source-edit-rename-result",
        `${icon("material-check", "sm")} Renamed. ${moved ? "Moved " + moved + "." : "No stored rows to move."}`,
        "ok icon-label");
  } catch (error) {
    out("source-edit-rename-result", `${icon("material-close", "sm")} ${esc(error.message)}`,
        "err icon-label");
  }
}

async function stopTrackingSource() {
  const source = state.sources.find((i) => i.source_key === state.editingSourceKey);
  if (!source) return;
  if (!window.confirm(
      `Stop tracking ${source.source_key}?

` +
      "It comes off the crawl list. Everything it has already collected stays " +
      "— you can still read its prices and history.")) return;
  out("source-edit-danger-result", "Removing…", "muted");
  try {
    await del("/api/sources/" + encodeURIComponent(source.source_key));
    await loadSources();
    showView("sources");
  } catch (error) {
    out("source-edit-danger-result", `${icon("material-close", "sm")} ${esc(error.message)}`,
        "err icon-label");
  }
}

async function wipeSourceData() {
  const source = state.sources.find((i) => i.source_key === state.editingSourceKey);
  if (!source) return;
  // Typed, like the rename and for the same reason: this one cannot be
  // undone except from the backup it takes on the way.
  const typed = window.prompt(
    `Erase every row ${source.source_key} has collected?

` +
    "The source itself stays, so the next run starts clean. A backup is taken " +
    "first.\n\nType ERASE to confirm:");
  if (typed !== "ERASE") {
    out("source-edit-danger-result", "Nothing was erased.", "muted");
    return;
  }
  out("source-edit-danger-result", "Erasing (taking a backup first)…", "muted");
  try {
    const result = await post(
      "/api/sources/" + encodeURIComponent(source.source_key) + "/wipe", {confirm: true});
    await loadSources();
    const same = state.sources.find((i) => i.source_key === source.source_key);
    if (same) renderSourceEditor(same);
    out("source-edit-danger-result",
        `${icon("material-check", "sm")} ${esc(result.detail || "Erased.")} The source is still registered.`,
        "ok icon-label");
  } catch (error) {
    out("source-edit-danger-result", `${icon("material-close", "sm")} ${esc(error.message)}`,
        "err icon-label");
  }
}

/** Reads sources (and, for the switch's labels, schedules); true when it read them.
 *  `ownsRun` false is a read for another page, which leaves Run's cards alone while he is
 *  on Run, as the Schedules page's read does: a redraw drops the focus he has there. */
async function loadSources({ ownsRun = true } = {}) {
  const drawsRun = () => ownsRun || currentViewName() !== "run";
  const wrote = schedulesPage.wrote;
  try {
    const [{ sources }, schedules] = await Promise.all([
      api("/api/sources"),
      // Only the switch's labels read it; unread, they are not drawn rather than guessed.
      scheduleSwitchOn() ? api("/api/schedules").catch(() => null) : null,
    ]);
    // A Remove on the Schedules page since this read left is newer than what it holds.
    if (scheduleSwitchOn() && wrote === schedulesPage.wrote) {
      state.schedules = schedules
        ? new Map(schedules.schedules.map((item) => [item.source_key, item])) : null;
    }
    adoptSources(sources, { run: drawsRun() });
    loadChangeSummaries(drawsRun);
    return true;
  } catch (_) {
    if (drawsRun()) {
      $("sites").innerHTML =
        `<div class="srow"><span class="err">Couldn&#39;t reach the engine.</span></div>`;
    }
    $("source-manager-count").textContent = "";
    $("source-manager-list").innerHTML =
      `<div class="source-manager-empty err">Couldn&#39;t reach the engine.</div>`;
    return false;
  }
}

/** THE PANEL'S ONE LIST, state.sources, written the same way by every read of
 *  /api/sources (this panel's and the Schedules page's): a selection of a site that left
 *  the manifest is dropped, and Run's cards and the Source manager follow. `run` false
 *  leaves Run's cards alone, for a read that lands while he is on Run. */
function adoptSources(sources, { run = true } = {}) {
  state.sources = sources;
  for (const key of [...state.selected]) {
    if (!sources.some((s) => s.source_key === key)) state.selected.delete(key);
  }
  if (run) renderSites();
  renderSourceManager();
}

const CHANGE_LABELS = {
  new: "new", price_increase: "price up", price_decrease: "price down",
  field_updated: "updated", unavailable: "unavailable", returned: "back", removed: "removed",
};

async function loadChangeSummaries(drawsRun = () => true) {
  // One request per source is what the engine offers, but they were awaited one
  // after another AND each answer re-rendered the entire source list — so ten
  // sources meant ten serial round-trips and ten full rebuilds of the DOM the
  // owner was already reading, with the rows shifting under the pointer as each
  // landed. The requests go out together and the list is drawn ONCE, when they
  // have all answered.
  const wanted = state.sources.filter((s) => s.observations);
  const summaries = await Promise.all(wanted.map(async (s) => {
    try {
      const { summary } = await api("/api/changes?limit=1&source_key=" +
        encodeURIComponent(s.source_key));
      return [s, Object.entries(summary || {}).filter(([, n]) => n > 0)
        .map(([k, n]) => `${n} ${CHANGE_LABELS[k] || k}`).join(" · ")];
    } catch (_) {
      return [s, ""];   // a missing summary is not worth surfacing
    }
  }));
  let changed = false;
  for (const [source, line] of summaries) {
    if (line && source.changes !== line) { source.changes = line; changed = true; }
  }
  if (changed && drawsRun()) renderSites();
}

// ---- run -------------------------------------------------------------------
const MODES = {
  update: ["Update existing data", "Collect current data and record what changed.", null],
  initial_crawl: ["Initial crawl", "Collect and save these sites for the first time.", null],
  full_rebuild: ["Full rebuild", "Archive the current dataset, then crawl again.",
    "Full rebuild archives the current catalogue and takes a database backup first. Nothing is deleted, and the backup is your rollback."],
  history_backfill: ["History backfill",
    "Collect the history this source itself publishes (e.g. ten years of weekly prices), recorded as the source's own dated claims. Safe to repeat — known points are skipped.",
    null],
};

let runModeSelectUi = null;

function setupRunModeSelect() {
  const shell = document.querySelector('[data-select-control="run-mode"]');
  const select = $("run-mode");
  const trigger = $("run-mode-trigger");
  const list = $("run-mode-list");
  const label = trigger.querySelector("[data-select-label]");

  function buttons() {
    return [...list.querySelectorAll("[data-select-value]")];
  }

  function close({restoreFocus = false} = {}) {
    if (list.classList.contains("hidden")) return;
    list.classList.add("hidden");
    trigger.setAttribute("aria-expanded", "false");
    shell.classList.remove("is-open");
    if (restoreFocus) trigger.focus({preventScroll: true});
  }

  function focusOption(direction = 1) {
    const enabled = buttons().filter((button) => !button.disabled);
    if (!enabled.length) return;
    const current = enabled.indexOf(document.activeElement);
    const selected = enabled.findIndex((button) => button.getAttribute("aria-selected") === "true");
    const start = current >= 0 ? current : Math.max(selected, 0);
    enabled[(start + direction + enabled.length) % enabled.length]
      .focus({preventScroll: true});
  }

  function open() {
    list.classList.remove("hidden");
    trigger.setAttribute("aria-expanded", "true");
    shell.classList.add("is-open");
    requestAnimationFrame(() => {
      const selected = list.querySelector('[aria-selected="true"]:not(:disabled)');
      (selected || buttons().find((button) => !button.disabled))
        ?.focus({preventScroll: true});
    });
  }

  function choose(value) {
    const option = [...select.options].find((candidate) => candidate.value === value);
    if (!option || option.disabled) return;
    select.value = value;
    select.dispatchEvent(new Event("change", {bubbles: true}));
    close({restoreFocus: true});
  }

  function sync() {
    const selected = select.selectedOptions[0];
    label.textContent = selected?.textContent || "";
    trigger.setAttribute("aria-label", `Run mode: ${label.textContent}`);
    list.replaceChildren(...[...select.options].map((option) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "sx-select-option";
      item.dataset.selectValue = option.value;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", String(option.selected));
      item.disabled = option.disabled;
      item.innerHTML = `<span>${esc(option.textContent)}</span>
        <svg class="sx-icon sm" aria-hidden="true">
          <use href="${iconHref("material-check")}"></use>
        </svg>`;
      item.addEventListener("click", () => choose(option.value));
      return item;
    }));
  }

  trigger.addEventListener("click", () => {
    if (list.classList.contains("hidden")) open();
    else close();
  });
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.classList.contains("hidden")) open();
      else focusOption(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Escape" && !list.classList.contains("hidden")) {
      // ESCAPE HAS TO BE HEARD HERE TOO, and the only other listener is on the
      // LIST. open() moves focus into the list inside a requestAnimationFrame,
      // so between the click that opens it and the frame that lands, focus is
      // still on this trigger and Escape reached NOTHING — the list stayed open
      // with no keyboard way out of it. The same holds afterwards for anyone
      // who shift-tabs back to the trigger.
      //
      // It surfaced as an intermittently red CI job and I first recorded it as
      // a race in the test, "not a defect in the panel". It is a defect in the
      // panel: waiting for the list properly did not make the test pass, it
      // made it fail for thirty seconds with the list resolved visible 63 times.
      event.preventDefault();
      close({restoreFocus: true});
    }
  });
  list.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      close({restoreFocus: true});
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      focusOption(event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const enabled = buttons().filter((button) => !button.disabled);
      const target = event.key === "Home" ? enabled[0] : enabled[enabled.length - 1];
      target?.focus({preventScroll: true});
    }
  });
  document.addEventListener("click", (event) => {
    if (!shell.contains(event.target)) close();
  });
  select.addEventListener("change", sync);
  sync();
  return {close, sync};
}

// The copy above ships BUILT-IN so the panel works with the engine down; when
// the engine answers, the shared UI contract (/api/ui — the same module the
// workspace sidebar renders from) overlays it, so the two surfaces can never
// hold two drifting wordings of the same mode.
async function adoptUiContract() {
  try {
    const manifest = await api("/api/ui");
    for (const mode of manifest.run_modes || []) {
      if (MODES[mode.key]) MODES[mode.key] = [mode.label, mode.detail, mode.warning || null];
    }
    renderWorkspaceNavigation(manifest.navigation);
    refreshMode();
  } catch (_) { /* engine down or older — the built-ins stand */ }
}

function renderModeTexts(availabilityNote) {
  const [label, help, warn] = MODES[$("run-mode").value];
  $("mode-help").textContent = help + (availabilityNote ? " " + availabilityNote : "");
  $("mode-warn").className = warn ? "card warn" : "hidden";
  $("mode-warn").innerHTML = warn ? `<span class="muted">${esc(warn)}</span>` : "";
  $("run").textContent = `Start ${label.toLowerCase()}`;
}

function refreshMode() {
  renderModeTexts("");
  refreshRunButton();
}

// Which modes the SELECTED sites' data can honestly support. "Update existing
// data" over a site with no data is not an update of anything, and a rebuild
// has nothing to archive; equally, "Initial crawl" over sites that all have
// data already happened. The option list states this instead of letting a
// meaningless choice be made and quietly reinterpreted.
function syncModeChoices() {
  const chosen = state.sources.filter((s) => state.selected.has(s.source_key));
  const withData = chosen.filter((s) => Number(s.observations) > 0).length;
  const without = chosen.length - withData;
  // Nothing selected: leave every mode open — the Run button is blocked anyway,
  // and greying the whole list would read as a fault rather than a state.
  // History backfill is a CAPABILITY, not a data state: only sources whose
  // connector knows where their site publishes history can run it, and a mixed
  // selection may not — running "history" on a shop that has none would be a
  // normal crawl wearing the wrong name.
  const allHistory = chosen.length > 0 && chosen.every((s) => s.supports_history);
  const allow = chosen.length === 0
    ? { update: true, initial_crawl: true, full_rebuild: true, history_backfill: true }
    : { update: withData > 0, initial_crawl: without > 0, full_rebuild: withData > 0,
        history_backfill: allHistory };
  // A MODE THE ENGINE SAYS A SOURCE CANNOT RUN, with the engine's sentence for why
  // (`runs_blocked`, mode → sentence). A tender source keeps every notice as it was read,
  // so a rebuild has nothing to archive; the route refuses it too. #1038's per-source
  // `runnable` list (`available`, `blocked_because`) is the whole of this idea, approved
  // and not built, and replaces this block when it lands.
  const blockedSay = [];
  for (const mode of Object.keys(allow)) {
    const why = chosen.map((s) => (s.runs_blocked || {})[mode]).filter(Boolean);
    // SAID ONLY WHERE IT CHANGES WHAT IS OFFERED: a source with no data has no rebuild on
    // offer anyway, and three lines at 320 px explaining an option already off is noise.
    if (why.length && allow[mode]) blockedSay.push(...why);
    if (why.length) allow[mode] = false;
  }
  const select = $("run-mode");
  for (const option of select.options) option.disabled = !allow[option.value];
  let note = "";
  if (chosen.length > 0 && withData === 0) {
    note = "The selected sites have no data yet, so this run is their first crawl.";
  } else if (chosen.length > 0 && without === 0) {
    note = "Every selected site already has data, so a first crawl is not on offer.";
  }
  // A FIRST CRAWL THAT STOPPED PARTWAY IS FINISHED BY THE UPDATE, and the row says so; the
  // note above, about data already held, would read as if nothing were left of it.
  const unfinished = chosen.filter((s) => s.first_crawl);
  if (unfinished.length) {
    note = unfinished.map((s) => {
      const left = s.first_crawl.of - s.first_crawl.read;
      return `Update finishes the initial crawl of ${sourceDomain(s.base_url) ||
        s.source_name} first: ${left === 1 ? `1 of its ${s.first_crawl.unit} is`
        : `${fmtCount(left)} ${s.first_crawl.unit} are`} not read yet.`;
    }).join(" ");
  }
  if (chosen.length > 0 && !allHistory) {
    const capable = state.sources.filter((s) => s.supports_history)
      .map((s) => s.source_name);
    if (capable.length) {
      note += (note ? " " : "") + "History backfill is available only for: " +
        capable.join(", ") + ".";
    }
  }
  if (blockedSay.length) note += (note ? " " : "") + blockedSay.join(" ");
  if (!allow[select.value]) {
    // The mode the owner had chosen stopped being meaningful for this
    // selection. Switching silently would run something they did not pick, so
    // the note above says what happened and why.
    select.value = withData > 0 ? "update" : "initial_crawl";
  }
  runModeSelectUi?.sync();
  renderModeTexts(note);
}

// ---- who is signed in -----------------------------------------------------
// The extension owns the token and lends it to the engine (the owner's ruling
// of 2026-08-05). Chrome holds it; nothing is stored here.
//
// The panel asks NON-INTERACTIVELY on open, so a returning owner is simply
// signed in and never sees the button again. Only the button itself is allowed
// to open a consent window — a panel that popped one on every open would be
// indistinguishable from a broken extension.

function setChecking(checking) {
  $("profile-stage").setAttribute("aria-busy", String(checking));
  $("welcome-checking").classList.toggle("hidden", !checking);
  if (checking) {
    $("welcome-signed-out").classList.add("hidden");
    $("welcome-signed-in").classList.add("hidden");
  } else {
    const signedIn = Boolean(state.token);
    $("welcome-signed-out").classList.toggle("hidden", signedIn);
    $("welcome-signed-in").classList.toggle("hidden", !signedIn);
  }
  updateRailLabel();
}

function updateRailLabel() {
  const tab = $("tab-profile");
  if (!tab) return;
  let suffix = "signed out";
  if (!$("welcome-checking").classList.contains("hidden")) {
    suffix = "checking account";
  } else if (state.token) {
    suffix = "signed in";
  }
  const label = `Profile, ${suffix}`;
  tab.setAttribute("aria-label", label);
  tab.title = label;
}

function focusAccountSummary() {
  const summary = $("welcome-summary");
  if (summary) summary.focus({ preventScroll: true });
}

function focusSignin() {
  const btn = $("signin");
  if (!btn) return;
  btn.focus({ preventScroll: true });
  keepSigninInView();
}

/** A card taller than a short panel scrolls inside itself; the button he
 *  presses next is brought into that view, never off it (WCAG 2.2 SC 2.4.11). The
 *  card is the scroller, so `nearest` moves only the card. */
function keepSigninInView() {
  const btn = $("signin");
  if (btn && document.activeElement === btn) btn.scrollIntoView({block: "nearest"});
}

function setGoogleButtonScheme() {
  const scheme = window.ScrapeXAppearance?.get?.().effectiveScheme || "light";
  // [data-scheme], not .profile-signin-img: the class is for styling, and a
  // JavaScript hook on a class means a CSS tidy can silently unwire the button.
  // The attribute is already what this function reads, so it is also what it
  // should select on.
  $("signin").querySelectorAll("img[data-scheme]").forEach((img) => {
    img.classList.toggle("hidden", img.dataset.scheme !== scheme);
  });
}

// ---- the remembered directory ---------------------------------------------
// Every call here is wrapped, and every failure is swallowed. The directory is
// what makes SWITCHING possible; signing in and using the panel does not depend
// on it. A storage fault must not turn a working account into a broken panel —
// so this layer is allowed to be absent, and nothing above it may assume it.

async function loadAccountDirectory() {
  try {
    const held = await readAccounts();
    state.accounts = held.accounts;
    state.currentAccountId = held.currentId;
  } catch (_) {
    state.accounts = [];
    state.currentAccountId = "";
  }
}

/** Keep the directory in step with whoever just proved who they are.
 *
 * Called on EVERY successful lookup, not only the first: a name or a photo that
 * changed at Google is the truth, and the row should be carrying it. An account
 * with no `sub` is not remembered — accounts.js refuses it, and a row nothing
 * can switch to is worse than no row.
 */
async function rememberSignedInAccount(account) {
  if (!account || !account.id) return;
  try {
    const held = await rememberAccount(account);
    state.accounts = held.accounts;
    state.currentAccountId = held.currentId;
  } catch (_) { /* the panel works without the directory */ }
}

/** Sign out: stop acting as the account, and KEEP it listed.
 *
 * The row becomes the design's signed-out row — the way back in without having
 * to type the address again. Removing it is a different button entirely, and
 * the only one that erases anything.
 */
async function endCurrentAccountSession() {
  try {
    // SIGNING OUT IS THE ONE THING THAT REALLY MAKES A ROW SIGNED OUT, and it
    // is the case the owner confirmed the design already draws correctly. Read
    // BEFORE the clear, because `clearCurrentAccount` reports the directory
    // after the change and does not name who was in it.
    const leaving = state.currentAccountId;
    const held = await clearCurrentAccount();
    if (leaving) state.signedOutAccounts.add(leaving);
    state.accounts = held.accounts;
    state.currentAccountId = held.currentId;
  } catch (_) { /* the panel works without the directory */ }
}


function clearAccountState() {
  state.token = "";
  state.account = null;
  state.accountStatus = null;
}

/** Write a status sentence into a region that is already on screen, so it is spoken.
 *  A sign-in line holds one sentence, so a newer one cancels a pending older one: a
 *  sentence never lands after a later one cleared it (#1544). The cancel is the sign-in
 *  lines' own, not announceIn's, which Jobs and Activity share (#2015's merge gate). */
const pendingSignInLines = new WeakMap();
function sayStatus(node, text) {
  clearTimeout(pendingSignInLines.get(node));
  pendingSignInLines.set(node, announceIn(node, text));
  node.classList.toggle("hidden", !text);
}

/** Studio's ShellFallback (ShellFallback.tsx@86c813ec:12-43). The loader stays,
 *  and under it a sentence and the way on appear once the check outlasts its deadline. */
function showCheckingHelp(text) {
  $("checking-help").append($("signin"));
  $("checking-help").classList.remove("hidden");
  // The page has something to say and a control to offer, so it is no longer busy:
  // ARIA lets assistive technology ignore changes inside a busy subtree.
  $("profile-stage").setAttribute("aria-busy", "false");
  sayStatus($("checking-help-text"), text);
}

function hideCheckingHelp() {
  const help = $("checking-help");
  if (!help || help.classList.contains("hidden")) return false;
  const hadFocus = help.contains(document.activeElement);
  help.classList.add("hidden");
  sayStatus($("checking-help-text"), "");
  $("signin-status").before($("signin"));
  return hadFocus;
}

/** The opening check says only what he can act on, or what is wrong; a press hears all. */
function visibleProblem(result, interactive) {
  if (interactive) return {...result, interactive: true};
  if (["failed", "offline", "partial"].includes(result.state)) {
    return {...result, interactive: false};
  }
  return null;
}

/** ONE way a token answer becomes the screen (#1544, #2005), whether it came
 *  on time or late, from the opening check or from a press. */
async function settleTokenAnswer(result, {interactive, current, late = false}) {
  if (!current()) return {state: "stale"};
  const focusWasOnAButton = document.activeElement === $("signin");
  // Focus that sat on the help's button must land somewhere when the help goes:
  // the summary on a sign-in, the card's own button otherwise (WCAG 2.2 SC 2.4.3).
  const helpHadFocus = hideCheckingHelp();
  if (!signsIn(result)) {
    clearAccountState();
    // #858 option (a): a partial grant is not a sign-in. The press that follows must
    // drop Chrome's cached token first, or Chrome returns it again without asking.
    state.partialToken = result.state === "partial" ? result.token : "";
    setChecking(false);
    renderAccount({tokenProblem: visibleProblem(result, interactive)});
    if (helpHadFocus) focusSignin();
    return result;
  }
  state.partialToken = "";
  // Busy again while Google is asked who this is (up to 6 s, startup.js:8).
  $("profile-stage").setAttribute("aria-busy", "true");
  const accountResult = await accountFor(result.token, window.fetch,
                                         {signal: pageController.signal});
  if (!current()) return {state: "stale"};
  if (accountResult.state === "unauthorized") {
    await forgetToken(result.token);
    if (!current()) return {state: "stale"};
    clearAccountState();
    setChecking(false);
    renderAccount({tokenProblem: {
      state: "authorization-required", interactive, detail: SIGNIN_WORDS.authRequired,
    }});
    if (helpHadFocus) focusSignin();
    return {state: "authorization-required"};
  }
  state.token = result.token;
  state.tokenFromChrome = true;
  state.account = accountResult.state === "ok" ? accountResult.account : null;
  state.accountStatus = accountResult.state === "ok" ? null : accountResult;
  // THE DIRECTORY IS UPDATED BEFORE THE CARD IS DRAWN (2026-08-12): rendering first
  // drew the account that had just signed in as a signed-out row under itself.
  if (state.account) await rememberSignedInAccount(state.account);
  if (!current()) return {state: "stale"};
  setChecking(false);
  renderAccount({});
  // A press's success moves focus in the click handler; an answer that arrives
  // while focus sits on a button that has just gone takes it to the summary.
  if (late && focusWasOnAButton) focusAccountSummary();
  return {...result, account: state.account};
}

/** ScrapeX's own code threw while settling an answer: said, never swallowed. */
function drawOwnError(error, interactive) {
  clearAccountState();
  hideCheckingHelp();
  setChecking(false);
  renderAccount({tokenProblem: {
    state: "failed", interactive, title: SIGNIN_WORDS.ownErrorTitle,
    detail: SIGNIN_WORDS.ownError((error && error.message) || String(error)),
  }});
}

async function loadAccount({ interactive = false } = {}) {
  const generation = ++accountGeneration;
  const current = () => generation === accountGeneration && !pageController.signal.aborted;
  markStartup("account-check-start", {interactive});
  // Only the opening check draws the loader. A press keeps the card
  // (connect-interstitials.mdx: one shell for loading, error and success).
  if (!interactive) setChecking(true);
  // Read before asking Chrome: the directory is what the switcher paints, and
  // it is known from storage alone — it must not wait on a network round trip.
  await loadAccountDirectory();
  let pending = false;
  try {
    if (interactive && state.partialToken) {
      await forgetToken(state.partialToken);
      state.partialToken = "";
    }
    const result = await getToken({
      interactive, signal: pageController.signal,
      // #2005: Chrome's answer after the deadline is still its answer.
      onLate: (late) => {
        const hadFocus = document.activeElement === $("signin");
        return settleTokenAnswer(late, {interactive, current, late: true})
          .catch((error) => {
            if (!current()) return;
            drawOwnError(error, interactive);
            if (hadFocus) focusSignin();
          });
      },
    });
    if (!current()) return {state: "stale"};
    if (!interactive && result.state === "timeout") {
      pending = true;
      showCheckingHelp(SIGNIN_WORDS.checkingHelp);
      return result;
    }
    return await settleTokenAnswer(result, {interactive, current});
  } catch (error) {
    if (!current()) return {state: "stale"};
    drawOwnError(error, interactive);
    return {state: "failed", detail: String(error && error.message)};
  } finally {
    if (current()) {
      markStartup("account-check-finish", {
        signedIn: Boolean(state.token), interactive, pending,
      });
    }
  }
}

async function loadAccountDetails() {
  const token = state.token;
  if (!token) return;
  const generation = ++accountGeneration;
  const current = () => generation === accountGeneration && !pageController.signal.aborted;
  const retry = $("retry-account");
  if (retry) retry.disabled = true;
  try {
    const result = await accountFor(token, window.fetch, {signal: pageController.signal});
    if (!current()) return;
    if (result.state === "ok") {
      state.account = result.account;
      state.accountStatus = null;
      renderAccount({});
      await rememberSignedInAccount(result.account);
      return;
    }
    if (result.state === "unauthorized") {
      await forgetToken(token);
      if (!current()) return;
      state.token = "";
      state.account = null;
      state.accountStatus = null;
      renderAccount({
        tokenProblem: {
          state: "authorization-required",
          detail: SIGNIN_WORDS.authRequired,
        },
      });
      focusSignin();
      return;
    }
    state.accountStatus = result;
    renderAccount({});
  } finally {
    if (retry && current()) retry.disabled = false;
  }
}

function renderAccount({ tokenProblem = null } = {}) {
  const signedIn = Boolean(state.token);
  $("welcome-signed-out").classList.toggle("hidden", signedIn);
  $("welcome-signed-in").classList.toggle("hidden", !signedIn);

  // A silent check that found nobody is not a problem to report: it is the
  // ordinary state of a machine nobody has signed in on yet.
  // The box appears only when it has something to say. An empty notice frame
  // reads as "something is wrong and we are not telling you".
  // connect-interstitials.mdx@86c813ec "Action feedback" (#1544).
  // A blocked or changed card is an Admonition above the button; a press that
  // failed is destructive text below it. The words are identity.js's.
  let actionError = "";
  let block = null;
  if (tokenProblem) {
    const {state: kind, title = "", detail = "", interactive: pressed} = tokenProblem;
    if (kind === "no-chrome-account" || kind === "partial") {
      block = {type: "warning", title, detail};
    } else if (kind === "misconfigured") {
      block = {type: "destructive", title, detail};
    } else if (kind === "signed-out-locally") {
      block = {type: "note", title, detail};
    } else if (pressed) {
      actionError = fullText({title, detail});
    } else if (kind === "authorization-required") {
      block = {type: "note", title: "", detail};
    } else {
      block = {type: "warning", title, detail};
    }
  }
  $("signin-problem").textContent = actionError;
  $("signin-problem-box").classList.toggle("hidden", !actionError);
  const blocked = $("signin-blocked");
  blocked.classList.toggle("hidden", !block);
  blocked.classList.toggle("warning", Boolean(block && block.type === "warning"));
  blocked.classList.toggle("destructive", Boolean(block && block.type === "destructive"));
  blocked.querySelector("use").setAttribute("href",
    block && block.type !== "note" ? "#material-warning" : "#material-info");
  // Admonition.tsx@86c813ec:43 names the alert by its type (TYPE_LABEL).
  blocked.setAttribute("aria-label",
    {warning: "Warning", destructive: "Danger", note: "Note"}[block ? block.type : "note"]);
  $("signin-blocked-title").textContent = block ? block.title : "";
  $("signin-blocked-description").textContent = block ? block.detail : "";
  // An Admonition drawn above a focused button pushes it down the card.
  keepSigninInView();

  const status = $("account-detail-status");
  const retry = $("retry-account");
  const summary = $("welcome-summary");

  if (!signedIn) {
    setProfileAvatar(null);
    if (status) status.classList.add("hidden");
    if (retry) retry.classList.add("hidden");
    if (summary) summary.setAttribute("aria-label", "Signed in");
    // Nothing is open on a card nobody can see, and a menu left open would
    // reappear over whichever account signs in next.
    state.openAccountMenu = null;
    state.pendingRemove = null;
    renderAccountsCard();
    setAccountsStatus("");
    updateRailLabel();
    return;
  }

  const account = state.account;
  const accountStatus = state.accountStatus;

  // Signed in with no network: the token is real and the profile is not
  // readable. Saying "Signed in" is true; inventing a name would not be.
  const name = (account && account.name) || "";
  $("welcome-name").textContent = name || "Signed in";
  // "Hi," is only true once there is someone to greet. Without this the line
  // reads "Hi, Signed in" in the two states that have a token but no profile:
  // the moment before Google answers, and every case where the lookup failed.
  $("welcome-greeting").classList.toggle("hidden", !name);
  const email = (account && account.email) || "";
  $("welcome-email").textContent = email;
  $("welcome-email").classList.toggle("hidden", !email);

  const photo = $("welcome-photo");
  if (account && account.picture) {
    photo.onerror = () => photo.classList.add("hidden");
    photo.onload = () => photo.classList.remove("hidden");
    photo.src = account.picture;
  } else {
    photo.removeAttribute("src");
    photo.classList.add("hidden");
  }
  setProfileAvatar(account ? account.picture : "");

  if (accountStatus && accountStatus.retryable) {
    status.textContent = `${accountStatus.detail} Try again in a moment.`;
    status.classList.remove("hidden");
    retry.classList.remove("hidden");
    retry.onclick = () => { loadAccountDetails(); };
  } else if (accountStatus) {
    status.textContent = accountStatus.detail;
    status.classList.remove("hidden");
    retry.classList.add("hidden");
  } else {
    status.classList.add("hidden");
    retry.classList.add("hidden");
  }

  summary.setAttribute("aria-label", name ? `Signed in as ${name}` : "Signed in");
  renderAccountsCard();
  updateRailLabel();
}

// ---- the accounts card -----------------------------------------------------
//
// Every row here is DATA, so none of it lives in app.html: the card is rendered
// from the remembered directory. Names and addresses come from Google and are
// therefore untrusted, so every one of them is written with `textContent` and
// nothing on this path builds markup by string concatenation. The only innerHTML
// below carries `icon()`, whose argument is a literal in this file.
//
// WHAT "SIGNED OUT" MEANS ON A ROW. The directory deliberately stores no session
// state — a cached "signed in" is a fact that goes stale on disk and then lies.
// So a row is drawn signed out only when this panel has LEARNED it is: either it
// ended that session itself, or a silent authorisation for it was refused.
// `state.signedOutAccounts` is that knowledge and it is in memory only, which is
// the point — it is reasoning about this session, not a record about the person.
//
// Everything else is offered as a switch. That is a claim the panel can make
// good on: `switchToAccount` mints silently through `WEB_CLIENT_ID`, and when
// Google will not answer, the row becomes a signed-out row at that moment.

function accountInitial(account) {
  const source = String(account.name || account.email || "").trim();
  return source ? source[0].toUpperCase() : "?";
}

function accountInitialFace(account, className) {
  const face = el("span", className, accountInitial(account));
  face.setAttribute("aria-hidden", "true");
  return face;
}

/** The face for a row: the photo when there is one, the initial when there is
 *  not — and the initial again the moment the photo fails, because Google's
 *  photo URLs expire and a broken image is worse than a letter. */
function accountFace(account, className) {
  if (!account.picture) return accountInitialFace(account, className);
  const img = document.createElement("img");
  img.className = className;
  img.alt = "";
  img.setAttribute("aria-hidden", "true");
  img.addEventListener("error", () => {
    img.replaceWith(accountInitialFace(account, className));
  }, { once: true });
  img.src = account.picture;
  return img;
}

function accountLabel(account) {
  return account.name || account.email || "Account";
}

/** One row. `signedIn` decides whether it can be switched to or must be
 *  re-authorised first. */
function accountRow(account, { signedIn }) {
  const row = el("div", `account-row${signedIn ? "" : " is-signed-out"}`);
  row.dataset.accountId = account.id;
  row.append(accountFace(account, "account-face"));

  const identity = el("div", "account-identity");
  const nameLine = el("div", "account-name-line");
  nameLine.append(el("span", "account-name", accountLabel(account)));
  if (!signedIn) nameLine.append(el("span", "account-badge", "Signed out"));
  identity.append(nameLine);
  const email = el("span", "account-email", account.email);
  email.setAttribute("dir", "ltr");
  identity.append(email);

  if (signedIn) {
    // The whole text column is the switch target, not a separate control: the
    // design has no "switch" button, and giving the row a click handler while
    // it looks like a button to nobody is how a control becomes undiscoverable.
    const target = el("button", "account-switch");
    target.type = "button";
    target.setAttribute("aria-label", `Use ${accountLabel(account)}`);
    target.append(identity);
    target.addEventListener("click", () => switchToAccount(account.id));
    row.append(target);
  } else {
    row.append(identity);
  }

  const menuButton = el("button", "icon-button compact account-menu-button");
  menuButton.type = "button";
  menuButton.setAttribute("aria-label", `Actions for ${accountLabel(account)}`);
  menuButton.setAttribute("aria-haspopup", "menu");
  menuButton.setAttribute("aria-expanded", String(state.openAccountMenu === account.id));
  menuButton.innerHTML = icon("material-more-vert");
  menuButton.addEventListener("click", (event) => {
    event.stopPropagation();
    toggleAccountMenu(account.id);
  });
  row.append(menuButton);

  if (!signedIn) {
    const actions = el("div", "account-actions");
    const signIn = el("button", "compact account-action", "Sign in");
    signIn.type = "button";
    signIn.addEventListener("click", () => signInToAccount(account.id));
    const remove = el("button", "ghost compact account-action", "Remove");
    remove.type = "button";
    // No confirm: this row holds no session and erases nothing. A confirm step
    // in front of a harmless action teaches people to click through the ones
    // that are not.
    remove.addEventListener("click", () => removeAccount(account.id));
    actions.append(signIn, remove);
    row.append(actions);
  }

  // The menu is NOT appended here. It belongs to the card, because this row
  // lives inside a clipping scroller — see renderAccountsCard.
  return row;
}

/** The per-row menu, and the confirm step that lives inside it.
 *
 * NOT A DIALOG, and not by preference: tests/test_panel_dom.py forbids
 * `[role="dialog"]` anywhere inside #view-profile. The confirm therefore
 * replaces the menu's own contents, which also keeps the question next to the
 * row it is about instead of floating over the whole panel.
 */
function accountMenu(account, { signedIn }) {
  const menu = el("div", "account-menu");
  menu.setAttribute("role", "menu");
  menu.dataset.accountId = account.id;

  if (state.pendingRemove === account.id) {
    // Says what it does AND what it does not. In a local-first tool "remove
    // account" reads as deleting the Google account, and it does not: nothing
    // leaves Google and no collected data is touched.
    menu.append(el("p", "account-menu-question",
      `Remove ${accountLabel(account)} from ScrapeX? The Google account is not `
      + "touched and no collected data is erased — this browser just stops "
      + "listing it."));
    const confirm = el("button", "account-menu-item is-destructive", "Remove");
    confirm.type = "button";
    confirm.setAttribute("role", "menuitem");
    confirm.addEventListener("click", () => removeAccount(account.id));
    const cancel = el("button", "account-menu-item", "Keep it");
    cancel.type = "button";
    cancel.setAttribute("role", "menuitem");
    cancel.addEventListener("click", () => {
      state.pendingRemove = null;
      renderAccountsCard();
      focusAccountMenuButton(account.id);
    });
    menu.append(confirm, cancel);
    return menu;
  }

  if (signedIn) {
    const signOut = el("button", "account-menu-item", "Sign out");
    signOut.type = "button";
    signOut.setAttribute("role", "menuitem");
    signOut.addEventListener("click", () => signOutOfAccount(account.id));
    menu.append(signOut);
  }
  const remove = el("button", "account-menu-item is-destructive", "Remove from ScrapeX");
  remove.type = "button";
  remove.setAttribute("role", "menuitem");
  remove.addEventListener("click", () => {
    state.pendingRemove = account.id;
    renderAccountsCard();
    // Focus the confirm, so a keyboard user is standing on the answer to the
    // question that just appeared rather than back at the top of the menu.
    const confirm = $("accounts-card").querySelector(".account-menu .is-destructive");
    if (confirm) confirm.focus({ preventScroll: true });
  });
  menu.append(remove);
  return menu;
}

function accountsAction(label, symbol, { quiet = false, onClick }) {
  const button = el("button", "accounts-action");
  button.type = "button";
  button.innerHTML = icon(symbol, `lg accounts-action-icon${quiet ? " is-quiet" : ""}`);
  button.append(el("span", "", label));
  button.addEventListener("click", onClick);
  return button;
}

function accountsCollapsedPill(others) {
  const pill = el("button", "accounts-pill");
  pill.type = "button";
  pill.setAttribute("aria-expanded", "false");
  pill.setAttribute("aria-controls", "accounts-list");
  pill.append(el("span", "", "Show more accounts"));

  const faces = el("span", "accounts-pill-faces");
  faces.setAttribute("aria-hidden", "true");
  for (const account of others.slice(0, 3)) {
    faces.append(accountFace(account, "account-face-mini"));
  }
  pill.append(faces);

  const chevron = el("span", "accounts-pill-chevron icon-button xs");
  chevron.setAttribute("aria-hidden", "true");
  chevron.innerHTML = icon("material-expand-more");
  pill.append(chevron);
  pill.addEventListener("click", () => toggleAccountsList());
  return pill;
}

function renderAccountsCard() {
  const card = $("accounts-card");
  if (!card) return;

  // WHERE THE LIST WAS. Every state change rebuilds this card from scratch,
  // which throws the scroller back to the top — and the row whose menu was just
  // opened goes with it. Measured: the menu ended 205px below the visible list,
  // clipped and unreachable, for a row the person had scrolled to.
  const previous = card.querySelector(".accounts-list");
  const scrollTop = previous ? previous.scrollTop : 0;

  const signedIn = Boolean(state.token);
  card.textContent = "";
  card.classList.toggle("hidden", !signedIn);
  card.classList.remove("is-bare");
  if (!signedIn) return;

  const others = state.accounts.filter((account) => account.id !== state.currentAccountId);

  // Nobody else is listed yet, so there is nothing to disclose and nothing to
  // sign out of "as well". One row, and it is the one that changes that.
  if (!others.length) {
    card.append(accountsAction("Add another account", "material-add", { onClick: addAnotherAccount }));
    return;
  }

  if (!state.accountsExpanded) {
    card.classList.add("is-bare");
    card.append(accountsCollapsedPill(others));
    return;
  }

  const disclosure = el("button", "accounts-disclosure");
  disclosure.type = "button";
  disclosure.setAttribute("aria-expanded", "true");
  disclosure.setAttribute("aria-controls", "accounts-list");
  disclosure.append(el("span", "", "Hide more accounts"));
  disclosure.insertAdjacentHTML("beforeend", icon("material-expand-more", "accounts-chevron"));
  disclosure.addEventListener("click", () => toggleAccountsList());
  card.append(disclosure);

  const list = el("div", "accounts-list");
  list.id = "accounts-list";
  for (const account of others) {
    // THE ONE LINE THIS WHOLE DEFECT WAS. It read `signedIn: false`, so every
    // other account was drawn signed-out and `accountRow`'s switch branch —
    // which was written, tested and correct — could never be reached. Signing
    // in to a second account made the first look signed out two inches below
    // the one that had replaced it.
    list.append(accountRow(account, {
      signedIn: !state.signedOutAccounts.has(account.id),
    }));
  }
  card.append(list);

  card.append(accountsAction("Add another account", "material-add", { onClick: addAnotherAccount }));
  card.append(accountsAction("Sign out of all accounts", "material-logout",
                             { quiet: true, onClick: signOutOfAllAccounts }));

  // Put the scroller back before deciding where the menu goes: where it can fit
  // depends on where its row currently sits, and that is not settled until now.
  list.scrollTop = scrollTop;

  const open = others.find((account) => account.id === state.openAccountMenu);
  if (open) {
    // THE SAME QUESTION THE ROW ASKS, and it was `false` written out literally
    // until 2026-08-16 — so `accountMenu`'s `if (signedIn)` branch never ran and
    // the Sign out item it guards had never once been drawn. The pull request
    // that repaired the ROW's argument left this one, which is why a row could
    // offer a switch while its own menu still could not offer a sign-out.
    //
    // (No PR number here on purpose: `#` plus three hex digits is a colour
    // literal to tests/test_vendor.py, and this comment cost a red build once.)
    card.append(accountMenu(open, {
      signedIn: !state.signedOutAccounts.has(open.id),
    }));
    placeOpenAccountMenu();
  }

  // The menu FOLLOWS its row; it is never closed from here.
  //
  // Closing on scroll was tried and is wrong, because scroll events are
  // ASYNCHRONOUS: restoring the scroll position two lines above queues an event
  // that arrives after this function returns, so the menu closed itself the
  // instant it was opened on any row the person had scrolled to. Repositioning
  // has no such race — and placeOpenAccountMenu clamps inside the card, so a
  // row scrolled out of view leaves the menu parked at the edge rather than
  // adrift.
  list.addEventListener("scroll", () => {
    if (state.openAccountMenu) placeOpenAccountMenu();
  }, { passive: true });
}

/** Put the open menu where it fits, measured against the card it hangs in.
 *
 * Preferred position is just under the ⋮ that opened it. When there is not room
 * below, it opens upward from just above it instead; when neither fits — a very
 * short panel with a tall menu — it is clamped inside the card, because a menu
 * half outside its surface is worse than one that does not quite line up.
 *
 * Everything here is read after layout, because it depends on where the row
 * currently is, and scrolling moves that.
 */
/** The ⋮ the open menu belongs to, or null when there is no menu open. */
function triggerForOpenMenu() {
  const card = $("accounts-card");
  if (!card || !state.openAccountMenu) return null;
  const row = card.querySelector(
    `.account-row[data-account-id="${CSS.escape(state.openAccountMenu)}"]`);
  return row ? row.querySelector(".account-menu-button") : null;
}

function placeOpenAccountMenu() {
  const card = $("accounts-card");
  const menu = card && card.querySelector(".account-menu");
  if (!menu) return;
  const trigger = triggerForOpenMenu();
  if (!trigger) return;

  const cardBox = card.getBoundingClientRect();
  const triggerBox = trigger.getBoundingClientRect();
  const gap = 4;
  const below = triggerBox.bottom - cardBox.top + gap;
  const above = triggerBox.top - cardBox.top - menu.offsetHeight - gap;
  const highest = gap;
  const lowest = card.clientHeight - menu.offsetHeight - gap;

  let top = below;
  if (below > lowest) top = above;
  menu.style.top = `${Math.round(Math.max(highest, Math.min(top, lowest)))}px`;
}

function focusAccountMenuButton(id) {
  const card = $("accounts-card");
  if (!card) return;
  const row = card.querySelector(`.account-row[data-account-id="${CSS.escape(id)}"]`);
  const button = row && row.querySelector(".account-menu-button");
  if (button) button.focus({ preventScroll: true });
}

function toggleAccountsList() {
  state.accountsExpanded = !state.accountsExpanded;
  // Collapsing hides the rows a menu is anchored to, and a menu left open would
  // be re-opened by the next expand for a row nobody is looking at any more.
  state.openAccountMenu = null;
  state.pendingRemove = null;
  renderAccountsCard();
}

function toggleAccountMenu(id) {
  const opening = state.openAccountMenu !== id;
  state.openAccountMenu = opening ? id : null;
  // A confirm belongs to the menu that raised it. Opening another one, or
  // closing this one, ends the question rather than carrying it around.
  state.pendingRemove = null;
  renderAccountsCard();
  if (!opening) focusAccountMenuButton(id);
}

function closeAccountMenu({ restoreFocus = false } = {}) {
  if (!state.openAccountMenu) return;
  const id = state.openAccountMenu;
  state.openAccountMenu = null;
  state.pendingRemove = null;
  renderAccountsCard();
  if (restoreFocus) focusAccountMenuButton(id);
}

function setAccountsStatus(detail) {
  const status = $("accounts-status");
  if (!status) return;
  status.textContent = detail || "";
  status.classList.toggle("hidden", !detail);
}

async function removeAccount(id) {
  state.pendingRemove = null;
  state.openAccountMenu = null;
  try {
    const held = await forgetAccount(id);
    state.accounts = held.accounts;
    state.currentAccountId = held.currentId;
  } catch (_) { /* the panel works without the directory */ }
  setAccountsStatus("");
  renderAccountsCard();
}

// The actions that need a token for an account this panel is not currently
// holding one for. Each is a call into identity.js, and each reports what came
// back rather than pretending it worked.
//
// THESE COMMENTS SAID THE BUILD HAD NO WEB OAUTH CLIENT until 2026-08-16, and
// by then it had had one since 2026-08-12 (`identity.js:WEB_CLIENT_ID`). A
// comment that describes a build two versions old is worse than none: it was
// still being read as a reason none of this could work.

async function switchToAccount(id) {
  const account = state.accounts.find((held) => held.id === id);
  if (!account) return;
  closeAccountMenu();
  const result = await authorize({ email: account.email, interactive: false });
  if (!signsIn(result)) {
    // GOOGLE REFUSED TO ANSWER SILENTLY, which is what "signed out" MEANS here
    // — the session this account needed is gone. Recording it turns the row
    // into the one the design already draws, with Sign in on it, instead of
    // leaving a switch that fails the same way every time it is pressed.
    state.signedOutAccounts.add(id);
    setAccountsStatus(fullText(result));
    renderAccountsCard();
    return;
  }
  state.signedOutAccounts.delete(id);
  await adoptAuthorizedAccount(result.token);
}

async function signInToAccount(id) {
  const account = state.accounts.find((held) => held.id === id);
  if (!account) return;
  closeAccountMenu();
  const result = await authorize({ email: account.email, interactive: true });
  if (!signsIn(result)) {
    setAccountsStatus(fullText(result));
    return;
  }
  state.signedOutAccounts.delete(id);
  await adoptAuthorizedAccount(result.token);
}

async function addAnotherAccount() {
  closeAccountMenu();
  const result = await authorize({ interactive: true });
  if (!signsIn(result)) {
    setAccountsStatus(fullText(result));
    return;
  }
  await adoptAuthorizedAccount(result.token);
}

/** Take a freshly authorised token as the panel's current identity. */
async function adoptAuthorizedAccount(token) {
  setAccountsStatus("");
  const lookup = await accountFor(token, window.fetch, {signal: pageController.signal});
  if (lookup.state !== "ok") {
    setAccountsStatus(lookup.detail);
    return;
  }
  state.token = token;
  state.tokenFromChrome = false;
  state.account = lookup.account;
  state.accountStatus = null;
  await rememberSignedInAccount(lookup.account);
  renderAccount({});
  renderAccountsCard();
}

/**
 * Really end the session of an account this panel is NOT holding a token for.
 *
 * MINT FIRST, AND NEVER `state.token`. The panel holds exactly ONE token and it
 * belongs to the CURRENT account. Handing that token to `revokeToken` because a
 * different row's menu was pressed would end the wrong grant entirely — the
 * owner presses Sign out on somebody else's row and is signed out of his own.
 * So the token to end is minted for THIS account, silently, and only then
 * revoked. It is the one ordering in here that cannot be got wrong twice.
 *
 * A REFUSED MINT IS ALREADY THE ANSWER, not a failure to report as one. A
 * `prompt=none` that Google will not answer means there is no live session for
 * this account — which is what signed out MEANS — so the row becomes the
 * signed-out row without any grant having to be ended.
 *
 * WHAT THIS CANNOT REACH, said plainly rather than left to be discovered: the
 * mint goes through `WEB_CLIENT_ID`, so the grant it ends is the WEB client's.
 * An account that also holds a grant under the manifest's Chrome-Extension
 * client — which only the Chrome profile's primary account can — keeps that
 * one. `revokeToken` has always had this limit; it is stated here because this
 * is the first caller that mints the token it revokes.
 */
async function endOtherAccountSession(account) {
  const minted = await authorize({ email: account.email, interactive: false });
  const marked = () => {
    state.signedOutAccounts.add(account.id);
    renderAccountsCard();
  };

  // Whether there is a grant to END, not whether this signs him in: a partial
  // grant is still a grant to revoke, so this is `token`, not signsIn().
  if (!minted.token) {
    marked();
    setAccountsStatus(`${accountLabel(account)} is signed out.`);
    return;
  }

  const ended = await revokeToken(minted.token);
  marked();
  // `revoked`, NOT `state`, and the honest reason rather than a grander one:
  // the two can differ in exactly ONE case — `revokeToken` answers
  // `{state: "ok", revoked: false}` when handed a falsy token, having asked
  // Google nothing. The early return above is what keeps a refused mint's
  // `undefined` from ever arriving here, so today the two cannot disagree.
  // This is the braces to that belt: if the return above is ever moved or
  // widened, `state` would report a grant ended that was never asked about,
  // and `revoked` cannot. A mutation confirms the pair — breaking either one
  // alone leaves the tests green, and breaking both does not.
  setAccountsStatus(ended.revoked
    ? `${accountLabel(account)} is signed out.`
    : `${accountLabel(account)} is signed out here. ${ended.detail} `
      + SIGNIN_WORDS.otherAccessStands);
}

async function signOutOfAccount(id) {
  closeAccountMenu();
  if (id === state.currentAccountId) {
    // The current account has a whole handler of its own, and its ordering —
    // the generation bumped before the await, the revoke before the clear, the
    // focus returned afterwards — is load-bearing and tested. Press it rather
    // than writing a second copy that drifts from it.
    const button = $("signout");
    if (button) button.click();
    return;
  }
  const account = state.accounts.find((held) => held.id === id);
  if (!account) return;
  setAccountsStatus(`Signing out of ${accountLabel(account)}…`);
  await endOtherAccountSession(account);
}

/**
 * Sign out of every account, and mean every.
 *
 * THE OTHERS FIRST, THE CURRENT ONE LAST, and the order is the whole of it:
 * signing out the current account clears `state.token`, and `renderAccountsCard`
 * returns early without a token — so the card, the rows and this button are all
 * gone before the loop could reach them.
 *
 * ONE AT A TIME rather than `Promise.all`. Each one opens a silent auth flow at
 * Google and then posts a revoke; firing five at once is a burst against
 * somebody else's service to save a second on an action taken once.
 *
 * NO ROW IS ERASED. Signing out ends sessions; removing an account is a
 * different button with a confirmation on it.
 */
async function signOutOfAllAccounts() {
  closeAccountMenu();
  const others = state.accounts.filter(
    (account) => account.id !== state.currentAccountId);

  for (const account of others) {
    setAccountsStatus(`Signing out of ${accountLabel(account)}…`);
    await endOtherAccountSession(account);
  }

  const button = $("signout");
  if (button) button.click();
}

// ---- Profile › Manage account ----------------------------------------------
//
// Everything on this screen is about the Drive side of the signed-in account.
// Every number is READ LIVE — the folder id, the listing and the pointer — and
// nothing is cached between visits: a count that is stale is a count that lies,
// and this screen exists to be believed.
//
// It is a sibling section of #view-profile rather than a child, because its
// confirmation is a real modal and tests/test_panel_dom.py forbids
// [role="dialog"] anywhere inside #view-profile.

const GOOGLE_PERMISSIONS_URL = "https://myaccount.google.com/permissions";
let manageAccountGeneration = 0;

function driveFolderUrl(id) {
  return `https://drive.google.com/drive/folders/${encodeURIComponent(id)}`;
}

/** One row of a Manage-account card. `onClick` makes it a button instead. */
function manageRow(title, {
  sub = "", figure = "", lead = "", symbol = "", onClick = null,
} = {}) {
  const row = el(onClick ? "button" : "div",
                 "manage-account-row"
                 + (onClick ? " manage-account-row-button" : "")
                 + (lead ? " has-lead" : ""));
  if (onClick) {
    row.type = "button";
    row.addEventListener("click", onClick);
  }
  // The leading icon is a column of its own. Appending it after the figure put
  // a third child in a two-column grid, which wrapped it onto its own line.
  if (lead) row.insertAdjacentHTML("beforeend", icon(lead, "lg manage-account-row-icon"));
  const text = el("span", "manage-account-row-text");
  text.append(el("span", "manage-account-row-title", title));
  if (sub) text.append(el("span", "manage-account-row-sub", sub));
  row.append(text);
  if (figure) row.append(el("span", "manage-account-figure", figure));
  if (symbol) row.insertAdjacentHTML("beforeend", icon(symbol, "lg manage-account-row-icon"));
  return row;
}

// The one sentence that says what a backup contains. Sourced from
// scrapex/bundle.py, not from the design draft, so a change to what is packed
// has one place to be corrected.
const BUNDLE_CONTENTS =
  "The database, a plain export of every dataset (JSON Lines and CSV), and a "
  + "manifest with row counts and checksums.";

function renderDriveFacts(
  { state: phase, pointer = null, count = 0, folder = "", detail = "" } = {}) {
  const card = $("drive-backups");
  if (!card) return;
  card.textContent = "";

  if (phase === "loading") {
    card.append(manageRow("Reading your Drive…"));
    return;
  }
  if (phase === "signed-out") {
    card.append(manageRow("Sign in to see what is in your Drive"));
    return;
  }
  if (phase === "error") {
    card.append(manageRow("Could not read your Drive", { sub: detail }));
    return;
  }

  if (pointer) {
    // financeDateTime despite the name: it is the panel's ONE instant formatter
    // and routes through ScrapeXTime, so this screen cannot invent a second date
    // format. fmtMegabytes is the same argument for sizes.
    card.append(manageRow("Latest backup", {
      sub: financeDateTime(pointer.created_at, "Time not recorded"),
      figure: fmtMegabytes(pointer.bytes),
      lead: "material-history",
    }));
    // The REAL count, not the policy. Pruning happens on the next backup, so a
    // folder can briefly hold more than KEEP; `Math.min(count, KEEP)` was tried
    // and it silently reported 3 while 4 were sitting there. The policy belongs
    // in the sentence beside it, where it is a promise rather than a miscount.
    card.append(manageRow("Backups kept", {
      sub: `In the folder ScrapeX created, ${FOLDER_NAME}. The newest ${KEEP} are kept.`,
      figure: String(count),
      lead: "material-storage",
    }));
  } else {
    // The card STAYS. Hiding it would leave the person with no way to learn
    // what a backup will contain before making one.
    card.append(manageRow("No backups in your Drive yet."));
  }

  card.append(manageRow("Each backup holds", { sub: BUNDLE_CONTENTS }));

  if (folder) {
    card.append(manageRow("Open the folder in Drive", {
      symbol: "material-open-in-new",
      onClick: () => window.open(driveFolderUrl(folder), "_blank", "noopener,noreferrer"),
    }));
  }
}

/** Say what went wrong in the words the person's next step depends on. */
function driveFailureDetail(error) {
  if (!error) return "Google did not say why.";
  if (error.kind === "unauthorized") {
    return "Google refused the token. Sign in again from the Profile page.";
  }
  if (error.kind === "forbidden") {
    return "Google refused the request — usually a full Drive or a rate limit.";
  }
  if (error.kind === "network") return "Could not reach Google.";
  if (error.kind === "malformed-pointer") {
    return "The backup pointer in your Drive could not be read.";
  }
  return error.message || "Google did not say why.";
}

function renderManageAccountIdentity() {
  const account = state.account;
  $("manage-account-name").textContent = (account && account.name) || "Signed in";
  const email = (account && account.email) || "";
  $("manage-account-email").textContent = email;
  $("manage-account-email").classList.toggle("hidden", !email);

  const photo = $("manage-account-photo");
  if (account && account.picture) {
    photo.onerror = () => photo.classList.add("hidden");
    photo.onload = () => photo.classList.remove("hidden");
    photo.src = account.picture;
  } else {
    photo.removeAttribute("src");
    photo.classList.add("hidden");
  }
}

async function loadManageAccount() {
  renderManageAccountIdentity();
  setDisconnectStatus("");
  if (!state.token) {
    renderDriveFacts({ state: "signed-out" });
    return;
  }

  // Generation guard, the same one loadAccount uses: leaving and returning
  // starts a second read, and the slower answer must not paint over the newer.
  const generation = ++manageAccountGeneration;
  const current = () => generation === manageAccountGeneration
    && !pageController.signal.aborted;
  renderDriveFacts({ state: "loading" });
  try {
    const folder = await folderId(state.token);
    if (!current()) return;
    const files = await listing(state.token, folder);
    if (!current()) return;
    const pointer = await readLatest(state.token, folder);
    if (!current()) return;
    // The pointer file is not a backup. Counting it would say 4 of 3.
    const bundles = files.filter((file) => file.name && file.name.endsWith(".zip"));
    renderDriveFacts({ state: "ok", pointer, count: bundles.length, folder });
  } catch (error) {
    if (!current()) return;
    renderDriveFacts({ state: "error", detail: driveFailureDetail(error) });
  }
}

function setDisconnectStatus(detail) {
  const status = $("disconnect-status");
  if (!status) return;
  status.textContent = detail || "";
  status.classList.toggle("hidden", !detail);
}

// ---- the confirmation ------------------------------------------------------
// A plain element, not <dialog>: the document keydown handler in this file
// calls preventDefault() on every Escape, which would stop the browser's own
// close and leave a dialog that only the mouse can dismiss.

let disconnectReturnFocus = null;

function disconnectDialogCopy() {
  const email = (state.account && state.account.email) || "your account";
  const veil = document.createDocumentFragment();
  const first = el("p", "", `Backups stop, and ScrapeX loses access to the folder it `
    + `created for ${email}. The backups already in your Drive stay where they are.`);
  const second = el("p", "");
  second.append(el("strong", "", "Nothing is deleted."),
                document.createTextNode(" Not in your Drive, not on this machine. "
                  + "Because the same Google grant carries your name and address, "
                  + "this also signs you out of ScrapeX."));
  veil.append(first, second);
  return veil;
}

function openDisconnectDialog() {
  const veil = $("disconnect-veil");
  if (!veil) return;
  disconnectReturnFocus = document.activeElement;
  const copy = $("disconnect-dialog-copy");
  copy.textContent = "";
  copy.append(disconnectDialogCopy());
  veil.classList.remove("hidden");
  $("disconnect-dialog").focus({ preventScroll: true });
}

function closeDisconnectDialog({ restoreFocus = true } = {}) {
  const veil = $("disconnect-veil");
  if (!veil || veil.classList.contains("hidden")) return;
  veil.classList.add("hidden");
  if (restoreFocus && disconnectReturnFocus && disconnectReturnFocus.isConnected) {
    disconnectReturnFocus.focus({ preventScroll: true });
  }
  disconnectReturnFocus = null;
}

function disconnectDialogIsOpen() {
  const veil = $("disconnect-veil");
  return Boolean(veil) && !veil.classList.contains("hidden");
}

/** Keep Tab inside the dialog while it is open. */
function trapDisconnectFocus(event) {
  if (event.key !== "Tab" || !disconnectDialogIsOpen()) return;
  const dialog = $("disconnect-dialog");
  const focusable = dialog.querySelectorAll("button:not(:disabled)");
  if (!focusable.length) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement;
  if (event.shiftKey && (active === first || active === dialog)) {
    event.preventDefault();
    last.focus({ preventScroll: true });
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus({ preventScroll: true });
  }
}

/** Disconnect Drive — which is the same act as signing out.
 *
 * `revokeToken` ends the WHOLE grant at Google, identity scopes included; there
 * is no Drive-only revoke. The button says so, and this reuses the sign-out path
 * rather than writing a second one: it is the tested one, and its ordering
 * (revoke while the token is still valid, then drop Chrome's copy) is
 * load-bearing.
 */
async function disconnectDrive() {
  const primary = $("drive-disconnect").querySelector(".split-button-primary");
  const confirm = $("disconnect-confirm");
  primary.disabled = true;
  confirm.disabled = true;
  setDisconnectStatus("Ending the grant at Google…");
  try {
    const signout = $("signout");
    if (signout) signout.click();
    setDisconnectStatus("");
    closeDisconnectDialog({ restoreFocus: false });
    showView("profile");
  } finally {
    primary.disabled = false;
    confirm.disabled = false;
  }
}

// ---- what is installed, and what is available -----------------------------
// The Engines page is the one page that has to work with NO ENGINE INSTALLED —
// that is its whole purpose, and it is the state every machine is in for its
// first minute. So the feed is read by the extension, and the page is filled
// whether or not anything is running.
//
// Asked once per panel open and remembered. Engine status and release status
// are checked independently: the local engine state is known immediately from
// `state`, while the remote release feed is fetched only when missing and
// never blocks the engine status from being shown.
let latestRelease = null;

// TWO regions, because the answer arrives while EITHER screen can be open: the
// catalogue row's badges and the detail screen's banner. Both are written from
// one summary by updateEngineStatus, so they cannot disagree, and only the
// visible one is announced — a display:none live region is not read out.
//
// The banner is skipped while a CANDIDATE is open: nothing about ScrapeX-Engine's
// health is being checked on Scrapy's screen, and a spinner there would be about
// the wrong engine.
function setEngineBusy(busy) {
  const regions = ["engine-status-region"];
  if (theInstalledEngineIsOnScreen()) regions.push("engine-state-banner");
  for (const id of regions) {
    const region = $(id);
    if (region) region.setAttribute("aria-busy", String(busy));
  }
}

// True for the whole of the Engine page's own Check again — the health answer,
// the version report AND the release feed — because that is what the owner
// pressed, and the button is disabled for exactly as long.
let engineRecheckRunning = false;

// aria-busy is DERIVED, never hand-set beside a status write. It was hand-set in
// four places once the Engine check began settling independently of the rest of
// startup, and they disagreed: entering this page mid-check announced a settled
// region over the words "Checking engine…", and clearing it when the health
// answer landed announced a finished recheck while Check again was still
// disabled and the release feed still out.
function refreshEngineBusy() {
  const checking = engineRecheckRunning || state.engineState === "checking";
  setEngineBusy(checking);
  // A CHECK HOLDS DOWNLOAD (#1556): the page keeps the last answer while it asks
  // again, and a press waits for the new one. `aria-disabled`, not `disabled`, so
  // focus stays on it (components.css, #1542). A browser download in flight owns
  // its button and is left alone.
  const download = $("engine-download");
  if (download && !installerDownloadRunning) {
    if (checking) download.setAttribute("aria-disabled", "true");
    else download.removeAttribute("aria-disabled");
  }
}

// ---- WHICH warehouse the engine has open -----------------------------------
//
// For a whole working day this panel served a test database in `%TEMP%` —
// 880,640 bytes, every table empty — while the 2.1 GB warehouse it was supposed
// to be reading (14 sources, 9,898 products, 99,731 price observations) sat
// unopened beside it. The card said Healthy the entire time. The finding is not
// that the wrong file was opened; it is that nothing on the screen could have
// told him: "users will not be able to understand or even notice problems like
// these when the tool ships". So the warehouse is named on the surface, always.
//
// IT IS READ FROM `GET /api/storage`, NOT `/api/health`, AND ONCE. The health
// route's own comment refuses the weight — the path "would otherwise be re-sent
// every few seconds to answer a question whose answer only changes when the
// engine restarts" — and that is exactly right.
//
// SO IT IS ASKED BY THE SCREEN THAT SHOWS IT, when `renderEngines` draws the
// Engines destination, and NOT by `setStatus`. `setStatus` was the obvious hook
// and it is the wrong one: every health answer goes through it, startup's
// included, and `/api/storage` is on the list of destination routes
// `test_panel_startup` forbids the startup path — a rule the owner narrowed once,
// for the reattach, rather than gave up. The answer is then held in
// `state.warehousePath` and dropped when the engine goes away, when it comes back
// up, when the backend address changes, and on a restart from this panel: those
// are the moments it can move under a panel that is already open.

// A WHOLE PATH SEGMENT, NEVER A SUBSTRING, and the false positive is what fixes
// the shape rather than the true positive. `Templates`, `Contemporary` and a
// shop folder called `tempur` all contain "temp", and a banner that cries wolf
// over any of them teaches him to read past the one banner in this panel that
// has to be believed. So the comparison is per directory, whole-name, lowercased.
const TEMPORARY_FOLDERS = new Set(["temp", "tmp", ".tmp"]);

// The two names that are temporary BY CONSTRUCTION rather than by convention:
// `tests/conftest.py` builds its data root with
// `tempfile.mkdtemp(prefix="scrapex-tests-")`, and pytest's `tmp_path` lives
// under `pytest-of-<user>`. With a default TMPDIR both already sit inside a
// `Temp` segment and the set above is enough; these are what still catches them
// when TMPDIR has been moved somewhere not called Temp — which is precisely how
// the same incident would go unnoticed a second time.
const TEMPORARY_PREFIXES = ["scrapex-tests-", "pytest-of-"];

const warehouseSegments = (path) => String(path).split(/[\\/]+/).filter(Boolean);

/** The folder that makes this path a temporary one, or "" when none does.
 *
 * THE OUTERMOST ONE, because it is the folder that makes everything beneath it
 * disposable. `…\Temp\scrapex-tests-7k2f9a\scrapex-engine.db` is named as `Temp`: the
 * inner folder is a detail of who created it, and the whole path is printed
 * underneath for anyone who wants the rest.
 *
 * DIRECTORIES ONLY — the last segment is the file and is skipped. A warehouse
 * somebody chose to call `tmp.db` is a name, not a place, and refusing it would
 * be exactly the false positive this rule cannot afford.
 *
 * A real warehouse deliberately kept in a folder called `Temp` DOES trip this,
 * and that is the intended answer rather than an accepted cost: the sentence
 * names the folder and prints the path, so a person who meant it can see at once
 * that it is his — while a gigabyte of collected data in a folder Windows treats
 * as disposable is worth saying out loud either way.
 */
function temporaryFolderIn(path) {
  const folders = warehouseSegments(path).slice(0, -1);
  for (const folder of folders) {
    const name = folder.toLowerCase();
    if (TEMPORARY_FOLDERS.has(name)) return folder;
    if (TEMPORARY_PREFIXES.some((prefix) => name.startsWith(prefix))) return folder;
  }
  return "";
}

/** What a running engine's status says — which depends on what it is running ON.
 *
 * `text` STAYS EXACTLY "Running" IN THE ORDINARY CASE, and that is a constraint
 * rather than a preference: the badge has said that one word since the row
 * existed. The warehouse goes into `detail`, which both screens already render
 * and which was empty in this branch, so naming the database costs no markup and
 * disturbs nothing.
 *
 * AN UNKNOWN PATH CLAIMS NOTHING. `GET /api/storage` may not have answered yet,
 * or may have failed outright; either way the detail stays empty rather than
 * guessing. Saying the wrong warehouse confidently is the defect this exists to
 * remove, and it would be worse arriving from here.
 */
function runningEngineSummary() {
  const path = state.warehousePath;
  if (!path) return { text: "Running", tone: "ok", detail: "" };
  const temporary = temporaryFolderIn(path);
  if (!temporary) {
    // WHOLE, NEVER SHORTENED, and the same rule as the refusal below. A short
    // form was written first and measured: on the layout the engine actually
    // produces -- `~/.scrapex/engine/scrapex-engine.db`, `db.py:39` -- the last
    // two segments are CONSTANTS, so seven realistic warehouses on four drives
    // rendered the same line and two different files were indistinguishable.
    // Telling him which database he is on is the whole point of this line, and
    // an abbreviation that cannot do it repeats the failure it was added for.
    return { text: "Running", tone: "ok", detail: `Database: ${path}` };
  }
  // NOBODY EVER MEANS THIS, so it is not a shade of Running and does not wear
  // Running's tone. `danger` is the one the kit already gives a refusal
  // (`.badge.danger`), and the sentence states the consequence before the cause:
  // what is on these screens is not his data. The folder is named because "a
  // temporary folder" is not somewhere he can go and look.
  return {
    text: "Temporary database",
    tone: "danger",
    detail: `Not your data. The engine has a database open inside «${temporary}», `
      + `a folder meant to be thrown away, so nothing on these screens is your `
      + `collection: ${path}`,
  };
}

// ASKED ONCE PER ENGINE, and the in-flight promise IS the guard: the Engines
// screen is drawn on entry, on Check again and after every update report, and
// those all ask once between them. It is dropped on a failure so the next draw
// may try again, and dropped on a new engine so the next one is asked rather
// than described with the last one's answer.
let warehouseAsk = null;

// AND A COUNTER BESIDE IT, the same shape as `engineGeneration` at the top of
// this file and for the same reason. Dropping the held path does not cancel a
// request already out, so the previous engine's answer can still arrive — and
// arriving late is indistinguishable from being right unless the question it
// answered is numbered.
let warehouseGeneration = 0;

function forgetWarehouse() {
  warehouseGeneration += 1;
  state.warehousePath = "";
  warehouseAsk = null;
  // A DROPPED PATH IS A DROPPED VERDICT, on the Settings row as well. `setStatus`
  // repaints that row a few lines after it calls this, but the other two callers
  // do not: a backend pointed at a different machine, and the panel's own
  // restart. Either would leave "Healthy" standing on Settings about a file this
  // panel has just admitted it no longer knows.
  repaintRuntime();
}

// A different backend is a different engine and a different warehouse. Without
// this the old path would go on being stated under the new engine's status —
// which is the same lie this whole section exists to stop, told about a machine
// instead of a folder.
whenBackendChanges(forgetWarehouse);

/** Take the path out of any `GET /api/storage` body, and repaint if it moved.
 *
 * TAKEN FROM A READ THE DATABASE PAGE ALREADY DOES, for free. `loadDatabase`
 * asks this route again after a restore and after a bundle is adopted, so the two
 * panel actions that can put a different file in place refresh the status line
 * without a request of their own.
 */
function noteWarehouse(storage) {
  const path = (storage && storage.path) ? String(storage.path) : "";
  if (path === state.warehousePath) return;
  state.warehousePath = path;
  renderEngineStatusUI();
  // AND THE SETTINGS SCREEN, which judges the same path from its own row. That
  // row is painted by the health poll and the path arrives from a different
  // request, so without this it went on showing the verdict it was last painted
  // with — a scratch folder reading Healthy for as long as nothing else asked
  // the engine anything.
  repaintRuntime();
}

async function askWhichWarehouse() {
  if (warehouseAsk) return warehouseAsk;
  const backend = backendGeneration();
  const asked = warehouseGeneration;
  const current = () => backend === backendGeneration()
    && asked === warehouseGeneration;
  warehouseAsk = (async () => {
    try {
      const storage = await api("/api/storage");
      // TWO WAYS THIS REPLY IS STALE BY THE TIME IT LANDS, and neither may be
      // painted: the backend was re-pointed at a different engine while it was
      // out, or the held path was dropped for a restart. Both mean a newer
      // question is already being asked, and this is the old engine's answer.
      if (!current()) return;
      noteWarehouse(storage);
    } catch (error) {
      // NOT SWALLOWED, AND NOT TURNED INTO A VERDICT EITHER. "the panel cannot
      // say which database is open" is a different thing from "the panel says
      // the wrong one": the detail line stays empty, and the failure goes into
      // the same trace every other startup fact goes into so it can be found
      // afterwards rather than only noticed by its silence.
      if (current()) warehouseAsk = null;
      markStartup("warehouse-unknown",
                  {message: (error && error.message) || "unknown"});
    }
  })();
  return warehouseAsk;
}

// ---- the native helper, asked when no engine answers (#1556's N4) ---------------
//
// ONE ASK PER ENGINE-PAGE RENDER OR CHECK AGAIN, NEVER ON A TIMER: each PING starts
// a helper process (`scrapex/native.py`), and the approved cost was one per look.
// Its answer tells "no engine here" (`absent`: the Download state) from "an engine
// here, stopped" (`ok`: Stopped, no Download) and from a helper that refused, died
// or did not answer. The newest ask owns the answer; an engine that came up in the
// meantime outranks it.
let helperGeneration = 0;

async function askTheHelper() {
  const asked = ++helperGeneration;
  renderEngineStatusUI();
  let answer;
  try {
    const reply = await ping();
    answer = { kind: "ok", version: (reply && reply.app_version) || "" };
  } catch (error) {
    const kind = error && error.kind;
    // A HOST THAT ANSWERED IS A HOST THAT IS THERE, even when it refused the
    // command or spoke another protocol: only these four are about its presence.
    answer = ["absent", "forbidden", "crashed", "timeout"].includes(kind)
      ? { kind } : { kind: "ok", version: "" };
    // Not swallowed: anything but "not installed" goes into the startup trace, so a
    // helper that misbehaves can be found afterwards and not only by its silence.
    if (kind !== "absent") {
      markStartup("helper-unanswered",
                  {kind: kind || "refused", message: (error && error.message) || ""});
    }
  }
  if (asked !== helperGeneration) return;
  if (!state.engineUp) state.engineHelper = answer;
  renderEngineStatusUI();
}

// THE RELEASE FEED'S ANSWER, kept where the status sentence can read it: whether it
// was reached, and whether it names an installer Chrome can be handed.
function noteRelease(latest) {
  state.releaseState = (latest && latest.state) || "";
  state.releaseInstallable = Boolean(latest && latest.state === "ok" && latest.installer
    && latest.installer.verifiable !== false);
}

function engineStatusFromState() {
  // A RESTART UNDER WAY OUTRANKS EVERY BRANCH BELOW (#1517; #1556's R04). They read
  // what the engine that is leaving said: the wait polls `/api/health` directly and
  // `setStatus` never sees it go, so this said "Running" over "Waiting for the new
  // engine to start." No detail, because which database comes back is not known yet.
  if (restartRunning) return { text: "Restarting", tone: "busy", detail: "" };
  // THE CHECK IS STILL RUNNING is a state, not a verdict. The Engine check now
  // settles independently of the rest of startup, so this card can be read
  // while the answer is still in flight — and showing the previous open's
  // verdict in that window is how a panel comes to claim "Not detected" about
  // an engine nobody has asked about yet. Said first, because every branch
  // below it is a conclusion and this one is the absence of a conclusion.
  if (state.engineState === "checking") {
    return { text: "Checking engine…", tone: "neutral", detail: "" };
  }
  if (state.protocolMismatch) {
    return {
      text: "Incompatible",
      tone: "danger",
      detail: `Engine protocol ${state.engineProtocol} · Extension protocol ${PROTOCOL_VERSION}`,
    };
  }
  if (state.engineUp) {
    // WHICH warehouse it is running on, said HERE and on no screen of its own.
    // This object is the one summary `updateEngineStatus` writes to both the
    // catalogue row and the detail banner, so a fact put into it appears
    // everywhere the owner already looks, with no new markup to keep in step.
    return runningEngineSummary();
  }
  // A DEADLINE THAT EXPIRED IS NOT AN ABSENT ENGINE. Without this the health
  // check's own timeout fell through to "Not detected" below and told the owner
  // his engine is not installed, which is a different problem with a different
  // and useless answer. The Check again action beside this row is what repairs
  // it, so the text does not have to say "retry available" — the button does.
  if (state.engineState === "timeout") {
    return {
      text: "Check timed out",
      tone: "warn",
      detail: "The engine did not answer before its deadline. Check again when it is ready.",
    };
  }
  // THE ENGINE ANSWERED BUT ITS WORKER IS NOT ALIVE, or the port answered and the
  // health check failed. "Not running" for either build: the word this used to say,
  // "Installed, not running", sat over project files, which are not installed (#1556).
  if (state.engineVersion || state.engineReachable) {
    return { text: "Not running", tone: "warn", detail: "" };
  }
  // NOTHING ANSWERED. The helper says whether an engine is on this computer
  // (#1556's N4, approved 2026-10-11 and built here): the Engine page asks it once
  // per render or Check again. Its words are the approved rows (#1556 rounds 10-11);
  // `row` is the list row's, whose badge takes one or two words (badge.mdx@86c813ec:23)
  // and whose sentence names the page that holds Check again.
  const helper = state.engineHelper;
  if (helper && helper.kind === "ok") {
    return {
      text: "Stopped",
      tone: "neutral",
      detail: `ScrapeX Engine${helper.version ? ` ${helper.version}` : ""} is on this `
        + "computer and not running. Start engine is on the Run page.",
    };
  }
  if (helper && helper.kind === "timeout") {
    return {
      text: "Local helper did not answer", tone: "warn", detail: "Press Check again.",
      row: { text: "No answer", detail: "The local helper did not answer. "
        + "Press Check again on the ScrapeX Engine page." },
    };
  }
  if (helper && helper.kind === "forbidden") {
    return {
      text: "Local helper not linked", tone: "warn",
      detail: "It does not recognise this extension, so Chrome cannot start the engine "
        + "from here. Start it by running scrapex-engine.exe.",
      row: { text: "Not linked", detail: "The local helper does not recognise this "
        + "extension. Open ScrapeX Engine for what to do." },
    };
  }
  if (helper && helper.kind === "crashed") {
    return {
      text: "Local helper stopped", tone: "warn",
      detail: "It closed before it answered. Nothing is lost, and the engine can still "
        + "be started from Windows.",
      row: { text: "Helper stopped", detail: "The local helper closed before it "
        + "answered. Open ScrapeX Engine for what to do." },
    };
  }
  // NOTHING HEARD FROM THE HELPER YET, asked or not: nothing is concluded, as A9 draws
  // the first check. "Not detected" here called an installed engine absent (#1636)
  // whenever a path found the engine gone before the helper was asked: a first visit
  // during the release fetch, a check that settled with this page open, Run
  // diagnostics (#2014's gate). Those paths ask now (`updateEngineState`,
  // `runEngineDiagnostics`).
  if (!helper) {
    return { text: "Checking engine…", tone: "neutral", detail: "" };
  }
  // NO ENGINE DETECTED: the helper says none is here. Download engine is the action
  // when a release can be installed; the sentence allows for an engine installed but
  // never linked (issue 839), which reads exactly the same.
  let detail = "No engine answered on this computer.";
  if (state.releaseInstallable) {
    detail += " Download engine to install it, or run scrapex-engine.exe if it is "
      + "already installed.";
  } else if (state.releaseState === "offline" || state.releaseState === "unreadable") {
    detail = "No engine answered on this computer, and the release page could not be "
      + "reached. Press Check again to retry.";
  }
  return { text: "Not detected", tone: "neutral", detail, noEngine: true };
}

// The glyph the banner wears, one per tone. `material-play-circle` on a running engine
// reads as "press to start" — the tone carries the colour, and the glyph has to
// carry the same claim rather than a second, contradictory one.
const ENGINE_TONE_ICON = {
  ok: "material-check", warn: "material-play-circle", danger: "material-close", neutral: "material-dns",
  busy: "material-sync",
};

// ONE summary, TWO screens. The catalogue row keeps the badge-and-dot pair and
// the detail screen states it once in the tone of the state; both are written
// here, from the same object, so the row can never say Running over a banner
// that says Not detected.
function updateEngineStatus() {
  const summary = engineStatusFromState();

  const badge = $("engine-status-badge");
  const dot = $("engine-status-dot");
  badge.className = "badge";
  dot.className = "dot";
  if (summary.tone === "ok") {
    badge.classList.add("ok");
    dot.classList.add("on");
  } else if (summary.tone === "warn") {
    badge.classList.add("off");
    dot.classList.add("warn");
  } else if (summary.tone === "danger") {
    badge.classList.add("danger");
    dot.classList.add("off");
  }
  // THE ROW'S OWN SHORT FORM where the summary has one: the badge is `nowrap`, and at
  // 320px "Local helper did not answer" ran under the chevron (#1556).
  const rowSays = summary.row || summary;
  $("engine-status").textContent = rowSays.text;
  const detail = $("engine-status-detail");
  detail.textContent = rowSays.detail;
  detail.classList.toggle("hidden", !rowSays.detail);

  // THE BANNER IS ScrapeX-ENGINE'S. Every health answer that lands while a
  // candidate's screen is open would otherwise repaint Scrapy's banner with
  // ScrapeX's state — and the reader is looking at Scrapy.
  if (!theInstalledEngineIsOnScreen()) return;
  const banner = $("engine-state-banner");
  // `neutral` is the ABSENCE of a tone, and the rule set is keyed on the
  // attribute being missing rather than on a fourth value.
  if (summary.tone === "neutral") banner.removeAttribute("data-tone");
  else banner.setAttribute("data-tone", summary.tone);
  $("engine-state-icon").setAttribute(
    "href", iconHref(ENGINE_TONE_ICON[summary.tone] || "material-dns"));
  $("engine-state-text").textContent = summary.text;
  $("engine-state-detail").textContent = summary.detail;
}

// GATED ON WHETHER AN ENGINE ANSWERED, NOT ON WHETHER IT HAS A VERSION NUMBER.
// It read `state.engineVersion` until 2026-09-02, which coupled this row to a number
// `R-77` retires: "the engine gets no marketing version at all -- a protocol number
// and a build SHA, both facts rather than judgements." Under that ruling the version
// row goes, and with the old gate the Protocol row would have gone silent with it --
// reporting `Not available` about a protocol the engine had just stated. The two are
// independent facts: whether a wire is compatible has nothing to do with a release
// cadence, which is the whole argument of `R-77`'s second clause.
//
// `engineUp` IS THE RIGHT QUESTION because `/api/health` is what carries the protocol,
// and it answers only from a running engine. Reachable-but-stopped has no protocol to
// report and correctly falls into the same branch it always did.
function engineProtocolText() {
  if (!state.engineUp) return "Not available";
  if (state.engineProtocol === null) return `Not reported · Extension expects ${PROTOCOL_VERSION}`;
  if (state.protocolMismatch) return `Engine ${state.engineProtocol} · Extension ${PROTOCOL_VERSION}`;
  return String(state.engineProtocol);
}

// THE THIRD WORD REQ-35 ASKS FOR, and the answer to the 2026-08-23 incident.
//
// "Installed version 0.3.0" is true of three different things — the published
// build, a checkout sitting on that tag, and a process still running that tree
// while the disk moved on — and the owner met the third one while his panel told
// him a 17,304-row dataset had never been crawled. So the engine now reports what
// it IS and this function turns that into the words on the card.
//
// NOTHING IS INFERRED FROM AN ABSENCE. An engine that reports no build block is an
// engine from before the field existed, not an engine in trouble: it gets "Not
// reported", the same treatment `engineProtocolText` gives a missing protocol. And
// `stale === null` — an installed build, which genuinely cannot compare itself to a
// source tree it does not have — renders as the mode alone with no verdict, because
// a verdict there would be a guess dressed as a measurement.
function engineBuildText(build) {
  if (!build) return { value: "Not reported by this engine", verdict: "", detail: "" };
  const short = build.commit ? String(build.commit).slice(0, 7) : "";
  // HIS OWN WORDS FOR THE TWO KINDS (#1556): «التثبيت» and «ملفات المشروع», the
  // distinction his question was about. An installed build gets no sentence: the
  // engine's ("this is an installed build; it carries no source tree to compare
  // against…") was six lines of jargon at 320px and said nothing he can act on.
  if (build.mode === "frozen") {
    return { value: short ? `Installed build · ${short}` : "Installed build",
             verdict: "", detail: "" };
  }
  if (build.mode !== "source") {
    return { value: "Unknown", verdict: "", detail: build.detail || "" };
  }
  const value = short ? `Project files · ${short}` : "Project files";
  // Two different reasons to restart, and the sharper one wins the badge: code
  // this engine LOADED has changed, which is the defect that cost the owner a
  // wrong belief about his data. A checkout that merely moved is a weaker signal
  // and says so in its own words.
  if (build.stale === true) return { value, verdict: "Restart needed", detail: build.detail || "" };
  if (build.moved === true) return { value, verdict: "Checkout moved", detail: build.detail || "" };
  return { value, verdict: "", detail: "" };
}

// WHICH SQLITE THE ENGINE LOADED, and whether it carries the fix for SQLite's
// WAL-reset bug (#1207). The engine decides `wal_reset_bug` (`scrapex/db.py`,
// `wal_reset_bug`); this only words it. An engine from before the field is "Not
// reported", as on the Build row, and a fixed build wears no badge, so the badge
// is read when it appears. A verdict this panel does not know — a newer engine's —
// is said to be unrecognised, never guessed at.
function engineSqliteText(sqlite) {
  if (!sqlite || !sqlite.version) {
    return { value: "Not reported by this engine", verdict: "", detail: "" };
  }
  const value = String(sqlite.version);
  if (sqlite.wal_reset_bug === "affected") {
    return { value, verdict: "Affected",
             detail: "A rare SQLite bug can corrupt the database when two connections "
                     + "write at the same moment. Fixed in SQLite 3.51.3." };
  }
  if (sqlite.wal_reset_bug === "fixed") return { value, verdict: "", detail: "" };
  return { value, verdict: "",
           detail: "This panel does not recognise the engine's answer about "
                   + "SQLite's WAL-reset bug." };
}

// WHICH PYTHON THE ENGINE RUNS, and whether it is below the Python ScrapeX is
// pinned to (#1321). His engine's launcher names its interpreter once, so a pin
// move leaves it behind. The engine reads the pin and decides the verdict
// (`scrapex/interpreter.py`); this only words it, on `engineSqliteText`'s terms:
// "Not reported" for an engine from before the field, a badge only when it is
// below, and an answer this panel does not know is said to be unrecognised. A pin
// the engine could not read is its own answer, and it wears no badge.
//
// THE VERDICT IS A FACT, NOT AN ORDER (#1556): "Upgrade needed" told him to do what no
// control does, and he decided there is no Python control. Only project files can be
// below the pin -- a release is built on the pinned Python and carries its pin
// (.github/workflows/release-engine.yml, `python-version-file`) -- so the sentence
// names them and says what fixes it.
function enginePythonText(python, buildMode = "") {
  if (!python || !python.version) {
    return { value: "Not reported by this engine", verdict: "", detail: "" };
  }
  const value = String(python.version);
  if (python.verdict === "below") {
    const detail = buildMode === "source"
      ? `This engine runs Python ${value} from the project files; ScrapeX needs `
        + `${python.floor} or newer. Parts of the engine can fail until the project `
        + `files run on ${python.floor}.`
      : `This engine runs Python ${value}; ScrapeX needs ${python.floor} or newer. `
        + "Parts of the engine can fail on an older one.";
    return { value, verdict: "Too old", detail };
  }
  if (python.verdict === "ok") return { value, verdict: "", detail: "" };
  if (python.verdict === "unknown") {
    return { value, verdict: "",
             detail: "The engine could not read which Python ScrapeX needs." };
  }
  return { value, verdict: "",
           detail: "This panel does not recognise the engine's answer about its Python." };
}

// THE COMPATIBILITY PARAGRAPH IS GONE, not moved. It said the mismatch a second
// time in a `.notice` class no loaded stylesheet defined, so it rendered as bare
// text; the banner now carries `data-tone="danger"` and the Protocol row states
// both numbers, which is the same fact told once in the tone of the state.
function renderEngineStatusUI() {
  const installed = state.engineVersion || "";
  $("engine-installed-version").textContent = installed || "Not detected";
  $("engine-protocol-row").textContent = engineProtocolText();
  const build = engineBuildText(state.engineBuild);
  $("engine-build-value").textContent = build.value;
  $("engine-build-detail").textContent = build.detail;
  const buildBadge = $("engine-build-verdict");
  buildBadge.textContent = build.verdict;
  // `off` IS THE AMBER BADGE and it is the only amber one there is: the kit
  // defines `.badge`, `.badge.ok`, `.badge.off` and `.badge.danger` and NOTHING
  // ELSE (design/components.css:618-650). `badge warn` was written here first and
  // would have rendered as the plain grey one — the identical failure to the
  // `.notice` class in the comment below, which no loaded stylesheet defined and
  // which therefore said nothing at all. A new variant is four edits and a palette
  // sweep (docs/LESSONS.md §5); amber already means "attend to this".
  buildBadge.className = build.verdict === "Restart needed" ? "badge off" : "badge";
  buildBadge.classList.toggle("hidden", !build.verdict);
  const sqlite = engineSqliteText(state.engineSqlite);
  $("engine-sqlite-value").textContent = sqlite.value;
  $("engine-sqlite-detail").textContent = sqlite.detail;
  const sqliteBadge = $("engine-sqlite-verdict");
  sqliteBadge.textContent = sqlite.verdict;
  // Amber, the one "attend to this" badge the kit has (see the Build badge above).
  sqliteBadge.className = "badge off";
  sqliteBadge.classList.toggle("hidden", !sqlite.verdict);
  const python = enginePythonText(state.enginePython,
                                  state.engineBuild && state.engineBuild.mode);
  $("engine-python-value").textContent = python.value;
  $("engine-python-detail").textContent = python.detail;
  const pythonBadge = $("engine-python-verdict");
  pythonBadge.textContent = python.verdict;
  // NEUTRAL, NOT AMBER: amber words on amber are 2.68:1 in light (#1934). The word
  // carries the state, as the mandate for warning words asks (#1556).
  pythonBadge.className = "badge";
  pythonBadge.classList.toggle("hidden", !python.verdict);
  // WHILE NO ENGINE HAS ANSWERED, ONE NOTE STANDS WHERE THE VERSION ROWS WERE
  // (#1556): five rows of "Not reported" read as five things missing, and he asked
  // for buttons to install Python and SQLite. With no engine detected the note says
  // the engine brings both; otherwise only that the versions come with an answer. A
  // re-check of a running engine keeps its rows (`setEngineChecking` keeps the last
  // answer's versions), so nothing jumps while Check again asks.
  if (theInstalledEngineIsOnScreen()) {
    const noAnswer = !state.engineUp && !state.engineVersion;
    const noEngine = noEngineDetected();
    for (const id of ["engine-spec-installed", "engine-spec-build", "engine-spec-python",
                      "engine-spec-sqlite", "engine-spec-protocol"]) {
      $(id).classList.toggle("hidden", noAnswer);
    }
    $("engine-spec-versions-note").classList.toggle("hidden", !noAnswer);
    $("engine-versions-note-title").textContent =
      noEngine ? "Python and SQLite come with the engine" : "";
    $("engine-versions-note-text").textContent =
      (noEngine ? "Nothing else has to be installed. " : "")
      + "Versions show here once the engine answers.";
    // NOTHING TO RESTART when nothing answered and no check ran out of time: Restart
    // can only reach a running engine (RestartServerButton.tsx@86c813ec:39, #1095).
    $("runtime-restart").classList.toggle("hidden", noAnswer && !state.engineReachable
      && state.engineState !== "timeout" && !restartRunning);
  }
  // The version beside the name on the catalogue row: shown only when there IS
  // one, because an empty `.tech` chip beside a name reads as a missing value
  // rather than as an engine nobody has installed.
  const rowVersion = $("engine-row-version");
  rowVersion.textContent = installed;
  rowVersion.classList.toggle("hidden", !installed);
  updateEngineStatus();
  refreshEngineBusy();
}

// NO VERDICT WITHOUT AN ENGINE THAT ANSWERED (#1556): "Available to install" was a
// third word for what Download engine already says, and it called a stopped engine
// uninstalled (#1636). And none for a running engine NEWER than the release: "Up to
// date" said the published 0.4.67 was current beside a running 0.4.89 (#1637); the
// version row says "Unreleased" instead (`paintEngineRelease`).
function engineReleaseVerdict(installed, latest) {
  if (!installed) return "";
  if (latest.state === "offline" || latest.state === "unreadable") return "Update status unavailable";
  if (latest.state !== "ok") return "";
  try {
    if (isOlder(installed, latest.version)) return "Update available";
    if (isOlder(latest.version, installed)) return "";
    return "Up to date";
  } catch {
    return "";
  }
}

// THE RUNNING ENGINE IS NEWER THAN THE PUBLISHED ONE: project files ahead of the
// release, as Studio marks a local build newer than the latest
// (LocalVersionPopover.tsx@86c813ec:45-46, 61-62).
function engineIsUnreleased(installed, latest) {
  if (!installed || latest.state !== "ok") return false;
  try {
    return isOlder(latest.version, installed);
  } catch {
    return false;
  }
}

// NO ENGINE DETECTED: nothing answered and the helper says none is here (or was not
// asked). The one state where Download engine is the action (#1556).
function noEngineDetected() {
  return engineStatusFromState().noEngine === true;
}

// THE ENGINE'S OWN ANSWER ABOUT ITS OWN UPDATE, and the reason this exists at
// all. `create_update_router` has been mounted, tested and complete since PR 246
// -- written without a leading hash because the colour-literal guard reads a
// hash and three hex digits as a colour value, and a bare pull-request number is
// exactly that shape --
// and NOTHING HAD EVER CALLED IT. So the note beside the installer checksum
// claimed the engine downloaded and verified its updates while the only thing
// that could start it was a request nobody made (`OP-124`). The record is
// issue 439.
//
// THE MEASUREMENT, STATED SO IT CAN BE REPEATED. This note used to say that
// `git log -S "api/update"` over `extension/` returned no commit in the whole
// history, AND THAT IS FALSE: it returns `c233a219`, which added the comment in
// `app.html` saying the route had zero callers. The string was in this directory
// for months; a CALL never was. `git log -S` searches text, so a note about a
// route counts as an occurrence of it -- and a claim about a command's output is
// checkable in one line, which is why writing one that is wrong is worse than
// writing none. What was true, and is the thing to check: before this work
// `grep -rn "api/update" extension/` found exactly one hit and it was inside an
// HTML comment.
//
// THE READ HALF. It asks the engine what it can do and what it is doing, and it
// merged on its own. Asking the engine to START is the half below --
// `startEngineUpdate` and the watcher after it -- and the two are separate
// because they fail differently: this one can only paint a wrong sentence, that
// one can leave a control that lies about work in flight.
//
// WRITTEN `issue 439` WITHOUT A LEADING HASH, and that is not a style choice:
// `test_ui_colour_literals_live_only_in_the_canonical_colour_system` reads a
// hash followed by three hex digits as a colour value, and every decimal digit
// is a valid hex digit -- so EVERY three-digit issue number is a colour literal
// to it, and the repository is in exactly that range. Four-digit numbers escape.
// It reddened this file twice: once for a pull-request number, and again for
// the issue number written while correcting a false citation. The guard is
// right and it fires on correct prose, which is the expensive direction.
//
// ONE ANSWER PER STATE, NOT TWO ANSWERS WITH A TIEBREAK. The panel keeps its own
// manifest fetch (`latestEngineRelease`) because `renderEngines` runs it with no
// engine at all -- the first-install case, where there is nothing to ask, and
// which is why `update_api` reports the installer URL "so the panel can still
// hand the file to chrome.downloads for a FIRST install". So: engine up, the
// engine decides and only it can say `can_self_update` or a phase; engine down,
// the panel's fetch is the only answer available. Deleting the panel's half
// would have removed the answer for the case that has no engine.
// NORMALISED ONCE, HERE, AND THE FIRST VERSION OF THIS DID NOT. The engine nests
// the phase, the progress and the failure detail under `progress_state`, and names
// the refusal reason `self_update_blocked_because`. The readers below were written
// against `report.phase`, `report.progress` and `report.detail` -- three keys that
// are not at the top level -- so every phase sentence was empty, the poll exited on
// its first iteration, and the two opposite refusal causes collapsed into one
// generic line. Five panel tests were green throughout, because their fixture was
// a COPY of the shape that had drifted from it.
//
// So the flatten happens where the response arrives and nowhere else. Reading the
// nested block at each call site is how the copies diverge in the first place, and
// `tests/test_the_panel_reads_the_keys_the_updater_sends.py` asserts this
// agreement against the real router rather than against a fixture.
//
// `blocked` KEEPS ITS OWN NAME rather than being mapped onto `detail`: a reason an
// update CANNOT START and a reason one FAILED are different facts, and a reader
// that cannot tell them apart is the defect one level down.
async function engineUpdateState() {
  try {
    const body = await api("/api/update");
    if (!body || typeof body !== "object") return null;
    return {
      ...body,
      ...(body.progress_state || {}),
      blocked: body.self_update_blocked_because || "",
    };
  } catch (_) {
    // A poll that cannot reach the engine is not an error to report: the engine
    // he has keeps working and there is nothing here for him to fix.
    return null;
  }
}

//: EVERY REFUSAL THE ENGINE CAN GIVE, AS A SENTENCE. `can_self_update` is false
//: for reasons that are opposite in what they ask of him -- a source checkout is
//: not a fault at all, a release with no digest is the publisher's, and an
//: engine already current needs nothing -- and `update_api` keeps the flag
//: separate from `update_available` with a comment saying the panel "must be
//: able to say WHICH". A bare "no update available" is the same words for all of
//: them, so the reason is rendered and the boolean never is.
function engineUpdateSentence(report) {
  if (!report) return "";
  const phase = report.phase || "idle";
  const pct = report.progress && typeof report.progress.percent === "number"
    ? report.progress.percent : null;
  if (phase === "downloading") {
    return pct === null
      ? "The engine is downloading the update."
      : `The engine is downloading the update — ${pct}%.`;
  }
  if (phase === "staged") {
    // AND IT SAYS WHERE THE FILE IS, because a sentence that names a step he
    // must take and withholds what taking it needs is the same defect as a
    // terminal instruction: it puts the work outside the panel and then does not
    // say where. `staged_path` and `staged_version` are in the report and were
    // read by NOTHING, so the only true half of this sentence was the half that
    // says he is not finished. `plan_swap` describes replacing the running
    // executable and deliberately does not do it, so this stops there -- but it
    // stops with the file named rather than with a gesture at one.
    const where = report.staged_path
      ? ` It is at ${report.staged_path}.`
      : "";
    const which = report.staged_version ? ` ${report.staged_version}` : "";
    return `Downloaded${which} and checked against its published digest.`
      + ` Replacing the running engine with it is still a step you take.${where}`;
  }
  if (phase === "failed") {
    return report.detail || "The last update attempt failed.";
  }
  if (!report.update_available) {
    const latest = report.latest || {};
    if (latest.state && latest.state !== "ok") return latest.detail || "";
    // A RUNNING ENGINE NEWER THAN THE RELEASE is not "the published version": with
    // project files at 0.4.89 and 0.4.67 published, that sentence was false (#1637).
    // The version row's "Unreleased" says it (#1556).
    if (latest.version && report.installed && engineIsUnreleased(report.installed, latest)) {
      return "";
    }
    return `${report.installed} is the published version.`;
  }
  if (!report.can_self_update) {
    // THE ENGINE'S OWN SENTENCE, NEVER ONE ASSEMBLED HERE, and this is the whole
    // reason `self_update_blocked_because` exists as a separate field:
    // `update_api` says the panel "must be able to say WHICH", because the two
    // causes ask opposite things of him. A source checkout is not a fault and its
    // remedy is git; a release with no digest is the publisher's and there is
    // nothing for him to do. The first version of this printed ONE generic line
    // for both, which is the distinction the feature was built to make, lost in
    // the reader.
    if (report.blocked) return report.blocked;
    // Only if the engine declined to say. `latest.installer === null` is the one
    // cause it does not put a sentence to.
    const latest = report.latest || {};
    if (latest.installer === null || latest.installer === undefined) {
      return "That release attaches no installer, so there is nothing for the "
        + "engine to fetch.";
    }
    return "This engine cannot replace itself, so the update has to be installed "
      + "by hand.";
  }
  return "";
}


// TWO QUESTIONS, AND NOTHING WRITES THE UPDATE LINE WITHOUT ASKING BOTH. Which
// screen is up, and whose screen it is. `theInstalledEngineIsOnScreen()` answers
// the second only: it reads `openEngineId`, which keeps its value after the
// reader navigates away, so on its own it says "yes" about a screen nobody is
// looking at. `#view-engine-detail` answers the first, and it is shared by all
// seven engines, so on its own it cannot tell ScrapeX's page from Scrapy's.
function engineUpdateScreenIsUp() {
  return !$("view-engine-detail").classList.contains("hidden")
    && theInstalledEngineIsOnScreen();
}

// ONE WRITER FOR ONE LINE, and that is the point rather than the tidiness. Four
// callers put text here -- the renderer, the button, each turn of the poll and
// the poll running out -- and every one of them can land after an await that the
// reader spent opening a different engine. When the guard was repeated at the
// call sites it was right at three of them and absent at the fourth, which is
// how ScrapeX's sentence reached a candidate's screen. The knowledge is "this
// line may be written only while ScrapeX's own detail screen is up", it changes
// for one reason, and it now lives in one place.
//
// Returns whether it wrote, so a caller can drop the rest of its work when the
// screen it was rendering for has gone.
function writeEngineUpdateLine(text) {
  if (!engineUpdateScreenIsUp()) return false;
  const line = $("engine-update-state");
  line.textContent = text;
  line.classList.toggle("hidden", !text);
  return true;
}

// PRESSING IT. The engine answers immediately with `started` and does the work
// on its own thread, so this does not wait for a download -- it asks, reports
// what the engine said about the asking, and then polls the same report the
// renderer already reads. A refusal comes back NAMED (`already running`, `no
// release`, `already the published version`, `no installer attached`), which is
// why the reason is shown rather than a status code: `OP-126` is the row about a
// guard that accepted any 4xx and so recorded a reason it never measured.
async function startEngineUpdate() {
  const button = $("engine-download");
  // Held while a check runs (`refreshEngineBusy`): the press waits for the answer.
  if (button.getAttribute("aria-disabled") === "true") return;
  button.disabled = true;
  writeEngineUpdateLine("Asking the engine to fetch it…");
  let answer;
  try {
    answer = await post("/api/update", {});
  } catch (err) {
    // A TIMEOUT IS NOT A REFUSAL, and here the difference is the whole message.
    // The engine sets `running` and starts its worker thread BEFORE this request
    // returns, so a deadline that expires says nothing about whether the download
    // began -- and it usually did. Printing "The engine refused" over a download
    // that is running is a visible WRONG record, which is worse than a silent
    // one, and it is the same shape as reporting a restart failed because a poll
    // ran out. Only an HTTP status is a refusal; anything else is not knowing.
    //
    // THE TEXT IS GUARDED AND THE BUTTON IS NOT, deliberately. `post` can take
    // its whole deadline, so this line can arrive after the reader has opened a
    // candidate -- and a sentence about ScrapeX on that page is a wrong record.
    // The button is inside `#engine-detail-actions`, which `renderEngineDetail`
    // hides for a candidate, so re-enabling it writes nothing anyone can see and
    // leaves it correct for the moment he comes back.
    writeEngineUpdateLine(isTimeoutError(err)
      ? "The engine did not answer in time. It may have started the download "
        + "anyway — press Check again to see."
      : err && err.kind === "http" && err.message
        ? `The engine refused: ${err.message}`
        : "The engine could not be reached.");
    button.disabled = false;
    return;
  }
  if (answer && answer.started === false) {
    // NOT AN ERROR AND NOT A SUCCESS. The engine declined for a reason it named,
    // and the button must come back so he can act on the reason.
    writeEngineUpdateLine(
      answer.detail || "The engine declined to start an update.");
    button.disabled = false;
    return;
  }
  await pollEngineUpdate();
}

// POLLED, NOT PUSHED, and the interval is the engine's own choosing rather than
// a guess: `GET /api/update` documents itself as safe to poll -- a few hundred
// bytes with a four-second timeout, touching no installer. It stops on every
// terminal phase, and on a report it cannot get, so a lost engine mid-download
// does not leave a timer running for the life of the panel.
//: ONE WATCHER AT A TIME, AND ONLY WHILE ITS SCREEN IS ON SHOW. Without this the
//: loop had two defects that were invisible while the report shape was wrong,
//: because it exited on its first iteration either way. It kept polling after the
//: reader left the Engine screen -- up to 930 s of requests for a page nobody is
//: looking at -- and it never restarted when he came back, so the panel's own
//: instruction, "reopen this screen to see where it got to", was false.
let enginePollRunning = false;

// A BROWSER-SIDE INSTALL IS STATE ONLY THE PANEL HOLDS, and until this existed
// nothing could consult it. `chrome.downloads` fetches the installer for a FIRST
// install (`R-36`), `startInstallerDownload` disables the button for the length
// of it, and any re-render put the button back: enabled, wired to start a
// SECOND ~70 MB download of the same file, with two intervals then fighting over
// one label and a second copy landing as `scrapex-engine (1).exe`.
//
// The engine-side download was already protected -- `report.phase` says
// "downloading" and the busy branch reads it. This is the same protection for
// the half the engine knows nothing about.
//
// SET ON ONE PATH AND RELEASED ON EVERY WAY OUT: the `download()` rejection,
// `finish` on complete or interrupted, and a record Chrome stops listing or
// stops answering about for `INSTALLER_SEARCH_MISSES` ticks. A paused download
// is deliberately NOT a way out -- it resumes from Chrome, and releasing on it
// would allow a second fetch beside it. A flag that outlives its work is a
// permanently dead button, which is worse than the duplicate it prevents.
let installerDownloadRunning = false;

async function pollEngineUpdate() {
  if (enginePollRunning) return;
  enginePollRunning = true;
  try {
    await pollEngineUpdateLoop();
  } finally {
    enginePollRunning = false;
  }
}

async function pollEngineUpdateLoop() {
  // ONE LOST TURN IS NOT AN ANSWER ABOUT THE ENGINE, and this counter is the
  // whole of the repair. The branch below used to render a single `null` as the
  // definite sentence "the engine stopped answering" and RETURN, ending the
  // watch -- about an engine that was very likely still downloading.
  //
  // IT IS NOT A RARE TURN. `engineUpdateState` flattens every failure to `null`,
  // the deadline included, and the deadline is a TIE rather than a margin:
  // `CHECK_TIMEOUT_S = 4.0` is applied by httpx PER PHASE, so the engine's own
  // worst legitimate answer is connect 4 s plus read 4 s -- exactly the 8000 ms
  // this panel allows, before a redirect hop, the loopback round trip or
  // uvicorn's dispatch. Measured, not read off the comment that claimed a
  // margin. And the turn most exposed to it is a poll turn, because those
  // phases run while the same process streams ~70 MB.
  //
  // SO THE ATTEMPT BUDGET OWNS THE GIVING UP, which is what the restart poll in
  // this same file has always done with a failed probe. This repository has a
  // test named for the distinction -- `test_a_health_check_that_times_out_is_
  // not_reported_as_no_engine`: "a health check that runs out of time is a
  // DIFFERENT answer from an engine that is not there, and the difference is
  // the whole of what to do next". This loop was making exactly that
  // conflation.
  let lostTurns = 0;
  for (let attempt = 0; attempt < ENGINE_UPDATE_POLL_ATTEMPTS; attempt += 1) {
    // LEAVING THE SCREEN STOPS THE WATCHING, NOT THE DOWNLOAD. The engine keeps
    // going on its own thread; this only stops asking. Re-entering starts a new
    // watcher, because `renderEngineDetail` renders the installed engine again.
    //
    // CHECKED HERE TO AVOID THE REQUEST, and checked again inside every write to
    // avoid the wrong paint. This one is the saving; the ones below are the
    // correctness, and it is the second that was missing. `engineUpdateState`
    // may take its whole `updateReport` deadline -- eight seconds -- and a guard
    // asked only before that await NARROWS the window rather than closing it.
    // What it fails to stop is exactly what it was written to stop: ScrapeX's
    // sentence painted onto a candidate's screen, up to eight seconds after the
    // reader opened it.
    if (!engineUpdateScreenIsUp()) return;
    const report = await engineUpdateState();
    if (report) {
      lostTurns = 0;
      // A FALSE RETURN IS A SCREEN THAT HAS GONE, so there is nothing left to do
      // for it -- including the re-render below, which would fetch a release
      // feed and repaint a page nobody is looking at.
      if (!writeEngineUpdateLine(engineUpdateSentence(report))) return;
      if (report.phase !== "downloading") {
        // Re-render so the version, the verdict and the button all come from
        // the report that has just settled rather than from the one before it.
        await renderEngines();
        return;
      }
    } else {
      lostTurns += 1;
      // THE LAST GOOD SENTENCE STANDS while a turn or two go missing, because
      // replacing "downloading -- 42%" with a doubt every time a request runs
      // long is a worse record than a slightly old percentage. After a run of
      // them the screen says what is actually known, which is that it does not
      // know -- and it keeps watching, so a link that recovers repaints itself.
      //
      // AND THE BUTTON IS NOT TOUCHED. It was disabled by the busy render, and
      // re-enabling it here produced a control that was enabled, labelled
      // "Downloading…" and carried `onclick = null`: pressable and inert. The
      // way back is `Check again`, which is a different control, enabled, and
      // named in the sentence.
      if (lostTurns >= ENGINE_UPDATE_QUIET_TURNS
          && !writeEngineUpdateLine(ENGINE_UPDATE_NOT_ANSWERING)) return;
    }
    await new Promise((done) => setTimeout(done, ENGINE_UPDATE_POLL_MS));
  }
  // AND WHAT IT SAYS DEPENDS ON WHY IT STOPPED. "Still downloading" is a claim,
  // and it is only supportable if the last turns were answered. A previous
  // version of this branch also re-enabled the button here, which produced the
  // same pressable-and-inert control described above -- so it does not, and the
  // way back is `Check again` in both cases.
  writeEngineUpdateLine(lostTurns
    ? ENGINE_UPDATE_NOT_ANSWERING
    : "The engine is still downloading. Reopen this screen to see where it "
      + "got to.");
}

// THE RELEASE ROW, FROM WHICHEVER ANSWER IS BEING TRUSTED. Extracted because it
// is painted twice now, from two sources, and painting it twice from two copies
// of this code is how those two would come to disagree in a third way.
function paintEngineRelease(latest, installed) {
  $("engine-latest-version").textContent =
    latest.state === "ok" ? latest.version
    : latest.state === "none" ? "No release yet"
    : "Unavailable";

  // WITH NO ENGINE DETECTED THE ROW SAYS WHAT DOWNLOAD BRINGS (#1556): its size and
  // date, and the one thing it cannot do -- a release cannot open a database a newer
  // engine has upgraded (scrapex/databases/domain.py, "Needs a newer ScrapeX"). With
  // no engine at all, "The engine you have keeps working." is not true, and "No engine
  // has been released yet." would say "No release yet" twice.
  const none = noEngineDetected();
  let latestDetail = "";
  if (latest.state === "ok") {
    if (!latest.installer) {
      latestDetail = "This release has no installer attached, so there is nothing to install yet.";
    } else if (none) {
      const when = latest.publishedAt
        ? `, published ${window.ScrapeXTime.format(latest.publishedAt, "date")}` : "";
      latestDetail = `${fmtMegabytes(latest.installer.bytes || 0)} installer${when}. `
        + `Version ${latest.version} cannot open a database that a newer version has upgraded.`;
    }
  } else if (latest.state === "offline" || latest.state === "unreadable") {
    latestDetail = !installed ? "Could not reach the release page." : (latest.detail || "");
  }
  $("engine-latest-detail").textContent = latestDetail;

  // "UNRELEASED" ON THE RUNNING VERSION, neutral: the amber badge is 2.68:1 (#1934).
  const unreleased = $("engine-version-verdict");
  const isUnreleased = engineIsUnreleased(installed, latest);
  unreleased.textContent = isUnreleased ? "Unreleased" : "";
  unreleased.classList.toggle("hidden", !isUnreleased);

  // A VERDICT IS A BADGE NOW, and it is on both screens: beside the Latest
  // version label on the detail, and beside the state on the catalogue row. An
  // empty verdict is no badge at all rather than an empty pill.
  const verdict = engineReleaseVerdict(installed, latest);
  const tone = verdict === "Update available" ? "badge ok" : "badge";
  for (const id of ["engine-release-verdict", "engine-row-verdict"]) {
    const node = $(id);
    node.textContent = verdict;
    node.className = tone;
    node.classList.toggle("hidden", !verdict);
  }

  // WHAT THE BUTTON WILL DO, named with the version it will do it to. "Download
  // engine" is right on a device with none; on a device with 0.9.4 installed and
  // 1.0.2 published, the action is an update and the label has to say which.
  $("engine-download-label").textContent =
    installed && latest.state === "ok" && verdict === "Update available"
      ? `Update to ${latest.version}`
      : "Download engine";
}

async function updateEngineReleaseUI(panelLatest) {
  // FIRST PAINT, FROM WHAT IS ALREADY IN HAND, and the order is a fix rather
  // than an accident. The await below was the first statement in this function
  // when the caller was written, so making one renderer asynchronous put the
  // latest version, the release detail, the button label AND
  // `#engine-row-verdict` -- which is on the CATALOGUE screen, not this one --
  // behind up to eight seconds of network. Nothing that can be drawn from what
  // is in hand waits for what is not.
  paintEngineRelease(panelLatest, state.engineVersion || "");

  // ASKED HERE AND NOWHERE ELSE. This began as a `report` parameter with a
  // `null` default, and the default was the defect: `refreshEngines` -- the
  // "Check again" button -- called the renderer without it, so pressing the one
  // control named for re-checking was the one path that never asked the engine
  // about its update. Two call sites, one of them wired. That is `R-80` inside
  // a single function: the decision lives in one place, so there is nowhere to
  // forget it.
  const report = state.engineUp ? await engineUpdateState() : null;

  // THE ENGINE WINS. HIS RULING, and it settles a contradiction the review
  // found rather than a preference. Two sources answer "what is the newest
  // engine": the panel's own manifest fetch and the engine's report. They can
  // differ -- the engine cache-busts its fetch every minute while the panel's
  // goes through a CDN that holds the file about five, and the engine computes
  // availability against the version it is ACTUALLY RUNNING while the panel
  // computes it against what it was last told. So the row could read "Up to
  // date" above a sentence saying an update was downloading.
  //
  // When the engine has answered, its answer replaces the row -- `installed`
  // included, which it knows first-hand and the panel only remembers.
  //
  // THE PANEL'S OWN FETCH STAYS, and deleting it would be the obvious wrong
  // reading of this ruling: `renderEngines` runs with no engine at all, which
  // is the first-install case, and `update_api` reports the installer URL "so
  // the panel can still hand the file to chrome.downloads for a FIRST install".
  // The engine wins when it speaks; it cannot win when it is not there.
  //
  // AND IT WINS WITH AN ANSWER, NOT WITH A FAILURE TO GET ONE. A report whose
  // own manifest fetch failed carries `latest.state` of "offline" or
  // "unreadable" and no version. Letting that overwrite a good answer the panel
  // already holds would make the ruling cost him the row it was meant to make
  // trustworthy, so the state is checked and not merely the presence.
  const engineLatest = report && report.latest && report.latest.state === "ok"
    ? report.latest : null;
  const latest = engineLatest || panelLatest;
  const installed = (report && report.installed) || state.engineVersion || "";
  if (engineLatest) paintEngineRelease(latest, installed);

  // WHAT THE ENGINE SAID, IN ITS OWN WORDS OR NOT AT ALL. An empty sentence is
  // no line rather than an empty paragraph -- the same idiom as the verdict
  // badge above. The screen guard lives in the writer, which is where all four
  // callers of this line now get it from.
  //
  // EXCEPT FOR PROJECT FILES BEHIND THE RELEASE (#1556, C10). The engine's own
  // sentence there names git (`scrapex/update.py`), a terminal he never opens, and
  // the installer is not their update: switching to it is one-way for the
  // warehouse, and he decided this page does not offer it. So it says where their
  // update comes from instead -- and only while the engine reports no work of its own:
  // a download, a staged file or a failed check is the engine's to say, whatever the
  // build (THE ENGINE WINS, above).
  const buildMode = state.engineBuild && state.engineBuild.mode;
  const engineAtWork = Boolean(report && report.phase && report.phase !== "idle");
  const projectFilesBehind = buildMode === "source" && !engineAtWork
    && engineReleaseVerdict(installed, latest) === "Update available";
  writeEngineUpdateLine(projectFilesBehind
    ? `${latest.version} is published. These project files are ${installed}; they are `
      + "updated with the code, not downloaded here."
    : engineUpdateSentence(report));

  const download = $("engine-download");
  const steps = $("engine-install-steps");
  const installer = latest.state === "ok" ? latest.installer : null;

  // AND THE PRIMARY ACTION BECOMES THE ENGINE'S WHEN THE ENGINE CAN TAKE IT.
  // `chrome.downloads` remains the first install and only the first (`R-36`):
  // the panel can never be the installer. When the engine reports it can update
  // itself, the button hands the work over instead -- which is the difference
  // between a file in his Downloads folder and a file the engine has already
  // checked against the published digest.
  const engineCanTakeIt = Boolean(report && report.can_self_update);
  const busy = Boolean(report && report.phase === "downloading");
  // STAGED IS NOT IDLE, and the engine cannot tell you that from its flags.
  // `update_available` and `can_self_update` are recomputed from the RUNNING
  // version, which staging does not change, so both stay true after a successful
  // download -- and the button would happily start a second one. Pressing it
  // passes every guard on the engine side, because `running` is cleared in a
  // `finally`. So ~70 MB would come down again, verified, on top of a file that
  // is already there and already verified. "A button that cannot work is worse
  // than no button" -- this is the other half: one that works and should not.
  //
  // AND STAGED MEANS *THIS* RELEASE IS STAGED. The comment above argues against
  // a DUPLICATE download and the guard was written for that, but `phase` alone
  // cannot tell one release from another: an engine holding 1.0.0 staged stays
  // in that phase until it restarts, so publishing 1.1.0 left the row and the
  // badge reading "1.1.0 / Update available" above the only control on the
  // screen -- disabled, and labelled "Downloaded and checked" for a DIFFERENT
  // version, with no panel path to 1.1.0 at all and nothing saying so. The
  // engine would have accepted that POST: `start()` refuses a run in progress,
  // a feed that is not ok, a release that is not newer, and one with no
  // installer -- none of which applies. `staged_version` and the version being
  // offered are both in hand right here, so the guard now says what the comment
  // above it argues.
  const staged = Boolean(report && report.phase === "staged"
    && report.staged_version === latest.version);

  // A BROWSER-SIDE INSTALL IN FLIGHT OWNS THE BUTTON, and this check has to come
  // before EVERY branch that writes it -- which is where the first version of it
  // was not. It sat below the engine branch, so a render that found the engine
  // able to take the work re-armed the button onto `startEngineUpdate`: a
  // DIFFERENT downloader, which the engine's own `running` flag cannot
  // deduplicate. Reachable with no timing luck: engine installed but stopped,
  // press Download, start the engine, come back. Measured 2 x 73,400,320 bytes
  // for one update.
  //
  // IT PROTECTS `disabled` AND `onclick`, NOT THE LABEL. `paintEngineRelease`
  // ran above and rewrote the label, and the download's interval writes it back
  // only on a tick that finds Chrome's record: within 400 ms while Chrome is
  // tracking the download, and not at all while the record is missing, when the
  // label keeps the renderer's text until the record returns or the misses run
  // out. Saying the guard keeps "the button as it is" was not true of the label,
  // and a comment that overstates its guard is how the next reader trusts one
  // that is not there.
  //
  // AND THE STEPS ARE WRITTEN HERE, because this return skips the only other
  // line that un-hides them. Opening a candidate hides `#engine-install-steps`;
  // coming back to ScrapeX mid-download used to leave them hidden for the rest
  // of it, so he watched the installer arrive with the instructions for what to
  // do with it -- and its SHA-256 -- gone from the screen.
  //
  // AND IF THE ENGINE IS DOWNLOADING TOO, ITS WATCHER STILL RESTARTS. This
  // return skips the engine branch, where `if (busy) pollEngineUpdate();` lives,
  // so with a browser download and an engine download both in flight -- a
  // second Chrome window, or a report that timed out and let the browser path be
  // armed -- the engine's progress line froze at whatever the render painted.
  // Measured: 40% on screen while the engine reported 80%, and no further GETs.
  // `pollEngineUpdate` refuses a second concurrent run, so this cannot stack.
  if (installerDownloadRunning) {
    download.classList.remove("hidden");
    steps.classList.toggle("hidden", !theInstalledEngineIsOnScreen());
    if (busy) pollEngineUpdate();
    return;
  }

  if (engineCanTakeIt || busy || staged) {
    download.classList.remove("hidden");
    $("engine-download-label").textContent =
      busy ? "Downloading…"
      : staged ? "Downloaded and checked"
      : `Download and check ${latest.state === "ok" ? latest.version : "the update"}`;
    download.disabled = busy || staged;
    download.onclick = (busy || staged) ? null : startEngineUpdate;
    steps.classList.add("hidden");
    // AND REOPENING THE SCREEN PICKS THE WATCHING BACK UP, which is what the
    // sentence at the end of the poll promises him. Without this, a download
    // started, the reader left, and coming back showed a disabled button with no
    // progress and nothing that would ever update it. `pollEngineUpdate` is a
    // no-op when one is already running, so this cannot stack.
    if (busy) pollEngineUpdate();
    return;
  }


  // THE ENGINE ALREADY JUDGED THIS FILE, and until now the panel threw the
  // verdict away. `Installer.verifiable` is false when the digest is missing or
  // short **or the host is not in `ALLOWED_INSTALLER_HOSTS`** -- and in that
  // last case the engine refuses to fetch a URL the panel would then hand to
  // `chrome.downloads` itself, under a sentence blaming a missing SHA-256 that
  // is not missing. Refusing to fetch it and offering it on the same screen is
  // what `R-36` is about, with the panel taking the risk the engine declined.
  //
  // `=== false` AND NOT `!verifiable`, which is the whole care in this line.
  // The panel's own release object (`extension/releases.js`) has no
  // `verifiable` field at all, so a falsy test would delete the Download button
  // for every FIRST install -- the one case with no engine to ask, and the one
  // case `chrome.downloads` exists for. Absent means nobody judged; only an
  // explicit `false` is a judgement.
  const engineRefusedTheHost = Boolean(installer)
    && installer.verifiable === false;
  // DOWNLOAD IS DRAWN WHERE IT CAN BE THE ANSWER (#1556, approved 2026-11-26): a
  // first install when no engine is detected, and an installed build's update. Not
  // for a stopped or silent engine (an engine is there), not for one at or past the
  // release (0.4.67 offered to a running 0.4.89 was a downgrade), not to turn project
  // files into the installed build, and not for a feed that answered with nothing to
  // install (CLAUDE.md: a control for a route that 404s is not drawn). A feed that
  // could not be reached keeps it, held, beside "Press Check again to retry."
  const offered = noEngineDetected()
    ? Boolean(installer) || latest.state === "offline" || latest.state === "unreadable"
    : Boolean(installer) && buildMode !== "source"
      && engineReleaseVerdict(installed, latest) === "Update available";
  download.classList.toggle("hidden", !offered);
  download.disabled = !installer || engineRefusedTheHost;
  // AND ONLY WHILE SCRAPEX'S OWN SCREEN IS THE ONE ON SHOW. This renderer is
  // called after two awaits (renderEngines, refreshEngines), so it can land
  // after the reader has opened a CANDIDATE's detail screen -- and since the
  // install steps now live inside #view-engine-detail, which all seven engines
  // share, an unguarded un-hide paints ScrapeX-Engine's instructions and its
  // installer checksum onto Scrapy's screen, undoing the `hidden` that
  // renderEngineDetail had just set. The other writes above are safe without
  // this because their ancestors are hidden for a candidate; this node's are
  // not. Same guard the two callers below already use.
  // The steps go with Download: instructions for a file nobody is offered are noise.
  steps.classList.toggle("hidden", !offered || !installer || !theInstalledEngineIsOnScreen());

  // The digest is still shown when the host was refused: it is what he would
  // compare against if he fetched the file himself, and hiding it would leave
  // the refusal with nothing beside it.
  if (installer) {
    $("engine-download-checksum").textContent = installer.sha256 ? installer.sha256 : "";
  }
  // WRITTEN AS A STATEMENT AND NOT A TERNARY, deliberately.
  // `test_window_open_survives_only_as_a_fallback` pins this exact line, because
  // the route from the button to `chrome.downloads` is the thing `R-36` is about
  // and a static guard is how it stays pinned. A ternary preserved the behaviour
  // and broke the guard, which is the wrong trade: the behaviour was never the
  // part at risk.
  if (installer && !engineRefusedTheHost) {
    download.onclick = () => startInstallerDownload(installer);
  } else {
    download.onclick = null;
  }
}

// TEN TICKS OF THE 400 ms INTERVAL IN `startInstallerDownload`, so four seconds
// of Chrome not listing the download or not answering. Tolerance for a gap that
// has not been observed (see the interval), and short enough that a download
// erased from Chrome's history gives the button back in the time it takes to
// notice.
const INSTALLER_SEARCH_MISSES = 10;

// THE FIRST INSTALL, AND ONLY THE FIRST. R-36: the panel can never be the
// installer, so this is the most it can honestly do -- and it is a great deal
// more than what it did, which was `window.open(url)`: hand a URL to the
// browser and let go. No progress, no completion, no idea whether 71 MB ever
// arrived. On a slow connection that is a button that appears to do nothing.
//
// WHAT `downloads` BUYS AND WHAT IT DOES NOT. It buys a real download the panel
// can watch, and `show()` to reveal the file. It does NOT buy reading the file,
// so the panel still cannot verify the SHA-256 -- that is why the engine now
// does it for every update after this one, and why the number on screen is
// labelled as yours to compare rather than as a guarantee.
//
// The fallback is not defensive padding: `chrome.downloads` is absent when the
// panel is loaded in a plain page by the DOM tests, and a first install failing
// because a permission was declined is exactly when the old behaviour is worth
// having.
async function startInstallerDownload(installer) {
  const steps = $("engine-install-steps");
  const label = $("engine-download-label");
  const button = $("engine-download");
  // Held while a check runs (`refreshEngineBusy`): the press waits for the answer.
  if (button.getAttribute("aria-disabled") === "true") return;
  steps.open = true;
  if (!chrome?.downloads?.download) {
    window.open(installer.url, "_blank");
    return;
  }
  const restore = label.textContent;
  button.disabled = true;
  installerDownloadRunning = true;
  label.textContent = "Starting download…";
  let id = null;
  try {
    id = await chrome.downloads.download({
      url: installer.url,
      filename: installer.name || "scrapex-engine.exe",
      // FALSE, so the file lands in Downloads without a dialogue. A Save-As on
      // a 71 MB file the owner already pressed a button for is one more thing
      // to get wrong, and `show()` below takes him to it anyway.
      saveAs: false,
    });
  } catch (error) {
    // CLEARED HERE TOO, and not only in `finish`. A flag set on the way in and
    // released on one exit is a button that never returns -- the failure mode of
    // the guard, worse than the defect it guards.
    installerDownloadRunning = false;
    button.disabled = false;
    label.textContent = restore;
    window.open(installer.url, "_blank");
    return;
  }

  // PROGRESS FROM THE ONLY SOURCE THAT HAS IT. `onChanged` fires on state
  // transitions, not on every byte, so the percentage is polled from
  // `search()` while it runs -- which is what gives a moving number rather
  // than a spinner that means nothing.
  const finish = (text) => {
    installerDownloadRunning = false;
    label.textContent = text;
    button.disabled = false;
  };
  // THREE PATHS USED TO RETURN WITHOUT RELEASING ANYTHING: `search` rejecting,
  // the record missing, and `in_progress` -- which is also what Chrome reports
  // for a PAUSED download. The interval ran forever (measured: 15 `search()`
  // calls in 6 s, 29 by 11 s) and the flag stayed set, so every later render
  // returned before writing the button: the only control on the first-install
  // screen was dead for the life of the panel, under a label frozen at a
  // percentage that was no longer moving.
  //
  // A MISS IS COUNTED BEFORE IT IS BELIEVED, and that is tolerance, not a
  // measured need. Measured in Chromium 149: the first `search()` after
  // `download()` resolves returns the record, five times of five, and `erase()`
  // on a download in progress aborts the transfer -- so a record Chrome no
  // longer lists is a download that has gone, and releasing is right. The count
  // spends four seconds before saying so, in case a gap nobody has seen does
  // happen. `INSTALLER_SEARCH_MISSES` IN A ROW is the rule: a tick that finds the
  // record resets it, so misses scattered across a long download never add up
  // to a verdict against a download that is still running.
  let misses = 0;
  let lastMissWasAnError = false;
  const poll = setInterval(async () => {
    let item;
    try {
      [item] = await chrome.downloads.search({ id });
      lastMissWasAnError = false;
    } catch (_) {
      // Counted rather than reported on the spot, for the reason above; it
      // becomes a visible sentence when the count runs out, and says it was
      // Chrome not answering rather than the download being gone.
      item = undefined;
      lastMissWasAnError = true;
    }
    if (!item) {
      misses += 1;
      if (misses < INSTALLER_SEARCH_MISSES) return;
      clearInterval(poll);
      finish(lastMissWasAnError
        ? "Chrome did not answer — press to retry"
        : "Chrome no longer lists this download — press to retry");
      button.onclick = () => startInstallerDownload(installer);
      return;
    }
    misses = 0;
    if (item.state === "in_progress") {
      const total = item.totalBytes || installer.bytes || 0;
      const percent = total > 0 ? Math.floor((item.bytesReceived / total) * 100) : 0;
      // PAUSED IS NOT TERMINAL, and releasing on it would be the defect again.
      // A paused download resumes from Chrome's own bar; re-arming the button
      // here would let a second press start a SECOND fetch beside one that is
      // only waiting. So the watching continues and the button stays held --
      // and the label says why, which is the part that was missing: a frozen
      // "Downloading 42%" is a false record of a download nobody is moving.
      if (item.paused) {
        label.textContent = total > 0
          ? `Paused at ${percent}% — resume in Chrome`
          : "Paused — resume in Chrome";
        return;
      }
      label.textContent = total > 0 ? `Downloading ${percent}%` : "Downloading…";
      return;
    }
    clearInterval(poll);
    if (item.state === "complete") {
      finish("Show in folder");
      button.onclick = () => chrome.downloads.show(id);
    } else {
      // `interrupted`, and the reason is worth showing: "download failed" sends
      // somebody to check their engine, and `SERVER_FORBIDDEN` sends them to
      // the release page.
      finish(item.error ? `Download failed — ${item.error}` : "Download failed");
      button.onclick = () => startInstallerDownload(installer);
    }
  }, 400);
}

// WHICH ENGINE IS OPEN. In memory only, and never persisted: the catalogue is
// where a panel opens, and restoring a detail screen nobody asked for is how a
// back button comes to lead somewhere the reader has never been.
let openEngineId = "scrapex-engine";
// The row that opened it, so Back returns focus to the thing that was pressed.
let engineRowThatOpened = null;

// The row for the installed engine is in app.html because its ids are written to
// by the status and release renderers. The candidates are rendered from
// ENGINE_CANDIDATES, so the list and what the detail screen says about each one
// come from one table.
function renderEngineCandidates() {
  const list = $("engine-candidates");
  if (list.childElementCount) return;
  list.innerHTML = ENGINE_CANDIDATES.map((engine) => `
    <button class="engine-row" type="button" data-engine-id="${esc(engine.id)}">
      <span class="icon-tile quiet" aria-hidden="true">${glyphFor("engines", engine.id)}</span>
      <span class="engine-row-copy">
        <span class="engine-row-line">
          <span class="engine-row-name">${esc(engine.name)}</span>
          <span class="badge">Not installed</span>
        </span>
        <span class="engine-row-sub">${esc(engine.role)}</span>
      </span>
      ${icon("material-chevron-right", "engine-row-chevron")}
    </button>`).join("");
}

// WHAT ScrapeX-ENGINE'S DETAIL SCREEN SAYS ABOUT ITSELF. The other six describe
// a role; this one describes what it is to the extension.
const SCRAPEX_ENGINE = {
  id: "scrapex-engine",
  name: "ScrapeX Engine",
  sub: "The engine this extension ships with",
  licence: "MIT",
};

// Whether the detail screen is currently describing the installed engine. Read
// by the status writers, which own that screen's banner and nothing else's.
function theInstalledEngineIsOnScreen() {
  return openEngineId === SCRAPEX_ENGINE.id;
}

function engineById(id) {
  if (id === SCRAPEX_ENGINE.id) return SCRAPEX_ENGINE;
  return ENGINE_CANDIDATES.find((engine) => engine.id === id) || null;
}

// Open one engine. The installed engine gets every row and both actions; a
// candidate gets what docs/MASTER-PLAN.md §8.3 records about it and nothing
// that would imply it can be installed, run or diagnosed — none of which is
// true yet, and a disabled Download beside a licence note reads as a promise.
function renderEngineDetail(id) {
  const engine = engineById(id) || SCRAPEX_ENGINE;
  openEngineId = engine.id;
  const installed = engine.id === SCRAPEX_ENGINE.id;

  $("engine-detail-title").textContent = engine.name;
  $("engine-detail-sub").textContent = installed
    ? SCRAPEX_ENGINE.sub : "Candidate backend · not installable yet";
  $("engine-licence").textContent = engine.licence;

  // The versions note is ScrapeX's too; `renderEngineStatusUI`, which `renderEngines`
  // runs in this same task, then decides between it and the version rows.
  for (const row of ["engine-spec-installed", "engine-spec-build",
                     "engine-spec-python", "engine-spec-sqlite", "engine-spec-latest",
                     "engine-spec-protocol", "engine-spec-power",
                     "engine-spec-versions-note"]) {
    $(row).classList.toggle("hidden", !installed);
  }
  for (const row of ["engine-spec-role", "engine-spec-shape"]) {
    $(row).classList.toggle("hidden", installed);
  }
  if (!installed) {
    $("engine-role").textContent = engine.role;
    $("engine-shape").textContent = engine.shape;
  }
  $("engine-action-list").classList.toggle("hidden", !installed);
  $("engine-detail-actions").classList.toggle("hidden", !installed);
  $("engine-diagnostics-output").classList.toggle("hidden", !installed);
  // The restart report goes with the button that writes it. Without this a
  // sentence about the ScrapeX engine survives onto a candidate backend's
  // screen, which is the one place the page promises nothing to press. Back on
  // ScrapeX Engine it shows again, with whatever the restart last said there.
  $("engine-restart-note").classList.toggle(
    "hidden", !installed || !$("engine-restart-note").textContent);
  if (!installed) $("engine-install-steps").classList.add("hidden");
  // AND THE UPDATE SENTENCE, for exactly the reason above and found the same way.
  // It was added as a sibling of `#engine-detail-actions` and not to this list, so
  // opening ScrapeX Engine, going back, and opening a candidate left ScrapeX's
  // update sentence on the candidate's screen. No race is needed for it; the
  // comment above was written about the restart note and applies here unchanged.
  if (!installed) $("engine-update-state").classList.add("hidden");

  const banner = $("engine-state-banner");
  if (installed) {
    // Written by the one status renderer, so this screen and the row agree.
    updateEngineStatus();
    refreshEngineBusy();
    // AND THE UPDATE STATE IS ASKED FOR AGAIN, which is what makes "reopen this
    // screen to see where it got to" a true instruction instead of a hopeful
    // one. Nothing re-ran this renderer on the way back in: the sentence written
    // on the first visit was cleared by the candidate branch above and never
    // rewritten, and the button kept whatever label it had when the reader left
    // -- "Download and check 0.9.0", enabled, over a download in flight. A
    // control that lies about work in progress is the worse half of "a button
    // that cannot work is worse than no button".
    //
    // `renderEngines` AND NOT A SMALLER CALL, because the sentence is only one
    // of the three things that go stale together: the latest version, the
    // verdict badge and the button all come from the same report, and asking
    // for a subset is how they end up disagreeing. It is also where the poll
    // restarts from, so this is the whole of the reopen path.
    //
    // NOT AWAITED, deliberately. `renderEngineDetail` stays synchronous so
    // `showView` and the title focus in `openEngineDetail` are not put behind a
    // network round trip -- the reader gets the screen now and the engine's
    // answer when it arrives, which is the same order every other row on this
    // page already uses.
    renderEngines();
  } else {
    banner.removeAttribute("data-tone");
    banner.setAttribute("aria-busy", "false");
    $("engine-state-icon").setAttribute("href", iconHref("material-dns"));
    $("engine-state-text").textContent = "Not installed";
    $("engine-state-detail").textContent =
      "A candidate in the plan. Nothing installs it yet.";
  }
}

function openEngineDetail(id, row = null) {
  engineRowThatOpened = row;
  renderEngineDetail(id);
  showView("engine-detail");
  $("engine-detail-title").focus({ preventScroll: true });
}

async function renderEngines() {
  // The local engine status is known from state immediately and must not be
  // hidden while waiting for the remote release feed.
  renderEngineCandidates();
  renderEngineStatusUI();
  // A SCREEN LOADS WHAT IT SHOWS — the same rule `showView` already follows for
  // Settings, which calls `loadStorage()` on entry. The status row and the detail
  // banner are the two surfaces that name the warehouse, and both are on this
  // destination, so this is where the question is asked. It costs one narrow
  // request on the first draw and nothing on any later one: `askWhichWarehouse`
  // hands back the answer it already has until an engine is replaced.
  askWhichWarehouse();

  if (!latestRelease) {
    latestRelease = await latestEngineRelease();
  }
  // THE RELEASE THIS DRAW READ IS THE ONE IT PAINTS. The ask below is an await, and
  // Check again empties the cache meanwhile (`refreshEngines`): painting from the
  // cache after it threw on `null` (#2014's gate).
  const release = latestRelease;
  noteRelease(release);
  // NOTHING ANSWERED: the helper says whether an engine is here (#1556's N4), and
  // Download waits for that answer.
  if (state.engineState === "unavailable") await askTheHelper();
  renderEngineStatusUI();
  // THE ENGINE FIRST WHEN IT IS THERE. Its report carries two things the panel
  // cannot compute -- whether this build could replace itself, and what phase an
  // update already in flight has reached -- so it is asked whenever it can
  // answer. `null` when it cannot leaves the panel's own fetch as the whole
  // answer, which is the engine-down case (issue 439).
  await updateEngineReleaseUI(release);
}

// RUN'S START CARD FOLLOWS A CHECK'S ANSWER (#1974's first half), so the Stopped
// state's "Start engine is on the Run page." is true when he gets there (#1556) --
// BUT NOT A TIMEOUT. A deadline is not the dark: a slow engine is still serving, and
// a Start beside it can launch a second one (#1974), the rule the restart's preflight
// keeps. Check again and Run diagnostics draw it here; `render()` keeps its own.
function drawRunsStartCard(engine) {
  if (!engine.timedOut) $("setup").classList.toggle("hidden", engine.running);
}

async function refreshEngines() {
  const recheck = $("engine-recheck");
  recheck.disabled = true;
  engineRecheckRunning = true;
  refreshEngineBusy();
  try {
    // Only refresh Engine health and version compatibility. Do not pull in
    // sources, outputs, jobs, or other destination data.
    //
    // The card is put into its checking state by updateEngineState, through the
    // same renderer every other answer takes. This used to hand-write the badge,
    // the dot and the words here — a second description of "checking" that the
    // status renderer knew nothing about and could contradict.
    const engine = await updateEngineState();
    if (!engine.cancelled) {
      // RUN'S START CARD FOLLOWS THIS ANSWER TOO (#1974's first half). Only
      // `render()` drew it, so after a Check again here found the engine gone, Run
      // had no Start.
      drawRunsStartCard(engine);
      // AN ENGINE THAT ANSWERED IS ASKED WHICH DATABASE IT HAS OPEN, as
      // `renderEngines` asks: `setStatus` forgets the path when an engine comes up,
      // and without this the banner and the DB Browser card had none to show.
      if (engine.running) askWhichWarehouse();
    }
    renderEngineStatusUI();

    latestRelease = null;
    const latest = await latestEngineRelease();
    noteRelease(latest);
    if (state.engineState === "unavailable") await askTheHelper();
    renderEngineStatusUI();
    await updateEngineReleaseUI(latest);
  } finally {
    // Both in the same synchronous step, deliberately: a reader who sees the
    // region stop being busy must find the button that ends it enabled, not
    // enabled a network round trip later.
    engineRecheckRunning = false;
    refreshEngineBusy();
    recheck.disabled = false;
  }
}

// ---- Engine overflow menu ----------------------------------------------
function openEngineSetupGuide() {
  chrome.tabs.create({ url: chrome.runtime.getURL("onboarding.html") });
}

async function copyEngineDetails() {
  const backend = await backendBase();
  const lines = [
    `Status: ${$("engine-status").textContent}`,
    `Version: ${$("engine-installed-version").textContent}`,
    // THE LINE THAT WOULD HAVE ENDED THE 2026-08-23 INVESTIGATION IN ONE PASTE.
    // This block is what he copies when something looks wrong, and on that
    // morning every line in it was true and none of them said the engine was
    // serving a tree the disk had left behind three minutes after it started.
    `Build: ${$("engine-build-value").textContent}`
      + `${$("engine-build-verdict").textContent
            ? " — " + $("engine-build-verdict").textContent : ""}`,
    `Latest version: ${$("engine-latest-version").textContent}`,
    `Protocol: ${$("engine-protocol-row").textContent}`,
    `Backend: ${backend}`,
  ];
  if (state.versionReport && state.versionReport.outdated) {
    lines.push(`Extension outdated: installed ${state.installedVersion}, requires ${state.versionReport.minimum_extension_version}`);
  }
  const text = lines.join("\n");
  try {
    await navigator.clipboard.writeText(text);
  } catch (_) {
    // Fallback for contexts where clipboard permission is not granted.
  }
}

async function runEngineDiagnostics() {
  const out = $("engine-diagnostics-output");
  out.classList.remove("hidden");
  out.textContent = "Running diagnostics…";
  // probeEngine, not checkEngine: the same deadline and the same cancellation
  // signal every other local request now carries. A diagnostics button that can
  // hang for ever is the one button in the panel that must not.
  const engine = await probeEngine();
  setStatus(engine);
  // THE WHOLE PAGE IS DRAWN AGAIN FROM THIS ANSWER, the way entering it draws it. The
  // banner alone left the release row, Download and the install steps saying what the
  // last answer said: "Download engine" beside an engine now running. And the helper
  // is asked when nothing answered (#2014's gate).
  renderEngines();
  drawRunsStartCard(engine);
  out.textContent = engine.protocolMismatch
    ? `The panel and the ScrapeX engine speak different protocol versions ` +
      `(panel ${engine.clientProtocol}, engine ${engine.engineProtocol}). ` +
      `Update whichever is older.`
    : engine.running
    ? `Engine reachable at ${await backendBase()} · version ${engine.version || "unknown"}`
    : `No engine at ${await backendBase()}. Start the engine, then check again.`;
}

// The three actions are rows on the detail screen now, and the overflow menu
// that used to hold them is gone rather than kept empty: a `material-more-vert` button
// with `aria-haspopup="menu"` and nothing to open is a control that lies.
// `#engine-detail-title` is focusable so the back-and-forth between the two
// screens lands the reader on the heading of the one they asked for.
function bindEngineScreens() {
  // Delegated, because the candidate rows are rendered and re-rendered while
  // this listener is not: one listener on the scrollport outlives all of them.
  $("view-engines").addEventListener("click", (event) => {
    const row = event.target.closest?.(".engine-row");
    if (row && row.dataset.engineId) openEngineDetail(row.dataset.engineId, row);
  });

  $("engine-detail-back").addEventListener("click", () => {
    showView("engines");
    const row = engineRowThatOpened || $("engine-row-scrapex-engine");
    row?.focus({ preventScroll: true });
  });

  $("engine-recheck").addEventListener("click", refreshEngines);
  $("engine-diagnostics").addEventListener("click", runEngineDiagnostics);
  $("engine-setup-guide").addEventListener("click", openEngineSetupGuide);
  $("engine-copy-details").addEventListener("click", copyEngineDetails);
}

// ---- the refusal --------------------------------------------------------
// M1's whole "done when": an incompatible engine is REFUSED WITH A NAMED
// ACTION, instead of a dead panel.
//
// Until now nothing checked. `startRun` posted the job and let whatever
// happened happen — and the failure that cost the owner his engine was exactly
// this shape: migration 0061 merged, never applied, the engine refused to start
// and said so correctly on a stderr nobody reads. What he saw was a dead panel.
//
// Every branch returns the SAME five facts, because a refusal that names four
// of them sends someone to check the fifth by hand. Returning null is the only
// way to run.
function engineRefusal() {
  const facts = () => ({
    "Extension": state.installedVersion || "unknown",
    "Engine": state.engineVersion || "unknown",
    "Minimum extension the engine will talk to":
      state.versionReport ? state.versionReport.minimum_extension_version : "unknown",
    "Protocol - extension": String(PROTOCOL_VERSION),
    "Protocol - engine":
      state.engineProtocol === null ? "not stated" : String(state.engineProtocol),
  });

  if (!state.engineUp) {
    return { title: "The engine is not running", facts: facts(),
             action: "Start it from Settings, then try again." };
  }

  // THE PROTOCOL FIRST, because it is the only one of these that makes every
  // other answer meaningless: two products that cannot agree how to speak
  // cannot be compared on features at all.
  if (state.protocolMismatch) {
    const engineIsOlder = state.engineProtocol < PROTOCOL_VERSION;
    return {
      title: "The extension and the engine speak different protocol versions",
      facts: facts(),
      action: engineIsOlder
        ? "Install the newer engine from its GitHub release, then reopen this panel."
        : "This extension is behind the engine. Chrome updates it from the Web " +
          "Store on its own schedule; reopen the panel once it has.",
    };
  }

  // An engine that answers /api/health and says nothing about its features is
  // ONE fact with three causes, and none of them is "everything is fine".
  if (!state.versionReport) {
    return {
      title: "The engine did not say what it supports",
      facts: facts(),
      action: "It is older than feature reporting, or the request failed. " +
        "Restart the engine from Settings; if it persists, install the " +
        "current engine from its GitHub release.",
    };
  }

  if (!state.installedVersion) {
    // Refusing here rather than guessing: claiming support that cannot be
    // proved is the silent failure this gate removes, and the comparison
    // below would throw on "unknown" and lose the click entirely.
    return {
      title: "This extension cannot read its own version",
      facts: facts(),
      action: "Close and reopen the side panel. If it persists, reload ScrapeX " +
        "and open it again.",
    };
  }

  if (isOlder(state.installedVersion, state.versionReport.minimum_extension_version)) {
    const missing = (state.versionReport.missing || [])
      .map((m) => m.summary + " (needs " + m.since + ")");
    return {
      title: "This extension is older than the engine will talk to",
      facts: facts(),
      missing,
      action: state.versionReport.update_instructions ||
        "Update the extension, then reopen this panel.",
    };
  }

  return null;
}

function renderRefusal(where, refusal) {
  const box = $(where);
  if (!box) return;
  if (!refusal) { box.innerHTML = ""; box.classList.add("hidden"); return; }
  box.innerHTML =
    '<div class="setup-title">' + esc(refusal.title) + '</div>' +
    Object.entries(refusal.facts).map(([k, v]) =>
      '<div class="kv"><span>' + esc(k) + '</span>' +
      '<span class="tech">' + esc(v) + '</span></div>'
    ).join("") +
    ((refusal.missing || []).length
      ? '<div class="muted text-sm">Not available in this extension:</div>' +
        '<ul class="muted text-sm">' +
        refusal.missing.map((m) => '<li>' + esc(m) + '</li>').join("") + '</ul>'
      : "") +
    '<div class="muted text-sm">' + esc(refusal.action) + '</div>';
  box.classList.remove("hidden");
}

function refreshRunButton() {
  syncModeChoices();
  const n = state.selected.size;
  $("sel-count").textContent = `${n} selected`;
  const refusal = engineRefusal();
  // A REFUSAL OUTLIVES THE POLL AND NOT THE QUESTION IT ANSWERED. This runs on every tick,
  // so it clears the engine's last refusal only once the selection or the mode it refused
  // has changed (#1332, #1656). Before the hint, which reads whether one stands.
  if (state.refusedFor && state.refusedFor !== runQuestion()) showRunRefused("");
  let blocked = "";
  if (!refusal) {
    // A SELECTED TENDER SOURCE THAT ALREADY HAS A JOB NOT SETTLED gets that fact and no
    // promise of a queue: the engine refuses a second tender crawl of it. Asked of every
    // job not settled, not only the adopted one, so a paused crawl or one queued behind
    // another job counts; and worded to hold at any of those statuses. A tender source's
    // only job is its crawl, so "a crawl" is true. Every other source keeps the queue
    // sentence below, which the engine honours for it: a second price crawl queues, and
    // an enrichment or an interpretation is not a crawl. Which sources a job holds is the
    // jobs payload's fact; whether a press is refused stays the engine's.
    const busy = state.sources.filter((s) => s.kind === "tender"
      && state.selected.has(s.source_key)
      && state.activeJobs.some((job) => (job.source_keys || []).includes(s.source_key)));
    if (!n) blocked = "Select at least one site above.";
    // THE ENGINE'S ANSWER TO THIS SELECTION STANDS IN FOR THE HINT: beside a refusal, a
    // hint either repeats it or promises the queue it has just refused.
    else if (state.refusedFor && state.refusalAnswered) blocked = "";
    else if (busy.length) blocked = `${busy.map((s) => sourceDomain(s.base_url)
      || s.source_name).join(", ")} ${busy.length === 1 ? "already has a crawl that has"
      : "already have crawls that have"} not finished.`;
    else if (state.job) blocked = "A job is already running. It will queue behind it.";
  }
  // The refusal disables the button as well as explaining it. A pressable
  // button that always fails is the dead panel with an extra click in it.
  // A PRESS IN FLIGHT KEEPS IT DISABLED. This runs on every tick, and it re-enabled Start
  // while the engine was still answering the last press: a second press posted a second
  // job, and one behind an open cost question took its focus.
  $("run").disabled = Boolean(refusal) || !n || state.starting;
  $("run-blocked").textContent = blocked;
  renderRefusal("run-refusal", refusal);
}

/** The selection and mode a press asks about, as one comparable string. */
function runQuestion() {
  return [...state.selected].sort().join("\u0000") + "\u0001" + $("run-mode").value;
}

/** Say what the engine refused on this page, or clear it. It stays until the selection or
 *  the mode changes after it arrives: the answer to his press is never hidden, even when he
 *  changed them while the engine answered, and it names the domains it is about. */
function showRunRefused(text, answered = true) {
  $("run-refused").textContent = text;
  state.refusedFor = text ? runQuestion() : "";
  // A press the engine never answered holds back no hint: the hint may be the truth.
  state.refusalAnswered = Boolean(text) && answered;
}

/** The question a run asks before it reads a source it does not hold whole yet.
 *
 * Every figure but Time is the engine's 409 answer (`cost`). Time is the panel's own
 * arithmetic on two of them, and says "at least": download time is not in it. */
function costQuestion(cost, mode, before = null) {
  // THE PANEL'S OWN ARITHMETIC, on the engine's two figures: N requests at a pace wait
  // (N - 1) paces between them. A floor, since download time is not in it.
  const seconds = Math.max(0, cost.requests - 1) * cost.pace_s;
  const minutes = Math.floor(seconds / 60);
  // A FLOOR AT EVERY SIZE. "Under a minute" would be a ceiling the pace cannot promise.
  const whole = Math.floor(seconds);
  const time = minutes < 1 ? `at least ${whole} second${whole === 1 ? "" : "s"}`
    : `at least ${fmtCount(minutes)} minute${minutes === 1 ? "" : "s"}`;
  return {
    // The run and the source, named the way a job is (`jobLabel`: kind · source).
    title: `${MODES[mode][0]} · ${cost.source}`,
    // TWO SENTENCES, BOTH THE ENGINE'S: what the run reads, and what the figures rest on.
    // The figures go in rows; a long value squeezes a `.kv` label to a letter a line.
    // A RE-ASK SAYS WHY IT IS BACK, and names the new figure too: the sentences are the
    // dialog's description, the only part read out when it opens.
    copy: `${before ? `The figure changed from about ${fmtCount(before.requests)} to about `
      + `${requestCount(cost.requests)}. ` : ""}${cost.reads} ${cost.basis}`,
    facts: [
      ["Requests", `about ${fmtCount(cost.requests)}`],
      // NO WAIT TO STATE under a second: "at least 0 seconds" says nothing.
      ...(seconds < 1 ? [] : [["Time", time]]),
      ["Pace", `${cost.pace_s}s between requests`],
      ["Counted on", fmtDay(cost.counted_at)],
    ],
    keep: "Cancel", go: `Start ${MODES[mode][0].toLowerCase()}`, tone: "",
  };
}

/** `537 requests`, `1 request`. */
function requestCount(n) {
  return `${fmtCount(n)} request${n === 1 ? "" : "s"}`;
}

/** `2026-10-10` as `10 Oct 2026`: a day the source was counted, so the year stays. */
function fmtDay(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : String(iso || "");
}

async function startRun() {
  // Checked again here and not only in refreshRunButton: the engine can stop,
  // or be replaced by an older one, between the render and the click.
  const refusal = engineRefusal();
  if (refusal) { renderRefusal("run-refusal", refusal); return; }
  const keys = [...state.selected];
  if (!keys.length) return;
  const mode = $("run-mode").value;
  if (mode === "full_rebuild" &&
      !confirm(`Full rebuild will archive the current catalogue for ${keys.length} site(s) ` +
               `and take a backup first. Continue?`)) return;
  // A run starts from the top, and capture clears the journal of every source
  // it touches before it fetches anything. So the pages an interrupted crawl
  // kept are gone the moment this is queued — silently, and for elburoj that
  // is 871 pages and most of a day. Say it before it happens.
  const discarding = state.sources.filter(
    (s) => state.selected.has(s.source_key) && keptPages(s) > 0);
  if (discarding.length && !confirm(
      "Starting a run throws away pages that an interrupted crawl kept:\n\n" +
      discarding.map((s) => `  ${s.source_key} — ${pageCount(keptPages(s))}`).join("\n") +
      "\n\nResume, on the site's own row, continues from them instead and " +
      "re-fetches none of them.\n\nDiscard them and start from the top?")) return;
  state.starting = true;
  // Whether the engine answered this press at all: a refusal is its answer, a request cut
  // off at its deadline is none (`kind: "http"`, backend.js).
  let answered = false;
  $("run").disabled = true;
  showRunRefused("");
  const body = { source_keys: keys, run_mode: mode };
  let refused = "";
  try {
    // A RUN THAT WOULD READ A SOURCE WHOLE STATES ITS SIZE FIRST, as Studio asks before a
    // large first copy (`PipelineCostDialog.tsx@86c813ec:105-107, 143-146`). The engine
    // answers 409 with `question: "cost"` and queues nothing; he answers; the request goes
    // again accepting the figure he was shown. If the engine's figure has moved since,
    // it asks again with the new one. Every refusal comes before the question, so he is
    // never asked about a run that cannot start.
    let r = null;
    let accepted = null;
    while (!r) {
      try {
        r = await post("/api/jobs", accepted ? { ...body, accept_cost: accepted } : body);
        answered = true;
      } catch (e) {
        answered = e.kind === "http";
        const cost = e.status === 409 && e.body && e.body.question === "cost" && e.body.cost;
        if (!cost) throw e;
        // EVERY PARSE ASSERTS ITS SHAPE: a question missing a figure would draw
        // "undefined", so it is refused with what it lacks instead.
        const lacks = ["source", "reads", "basis", "counted_at"]
          .filter((k) => typeof cost[k] !== "string" || !cost[k])
          .concat(["requests", "pace_s"].filter((k) => !Number.isFinite(cost[k])));
        if (lacks.length) {
          throw new Error(`the engine's cost question has no usable ${lacks.join(", ")}.`);
        }
        // THE SAME FIGURE ASKED AGAIN IS A REFUSAL, not a question: re-asking would trap him
        // in a dialog that returns whatever he answers.
        if (accepted && accepted.requests === cost.requests) {
          throw new Error(`the engine asked again about the ${requestCount(cost.requests)} `
            + "already accepted.");
        }
        if (!(await askToConfirm(costQuestion(cost, mode, accepted)))) return;
        accepted = { requests: cost.requests };
      }
    }
    state.jobRef = r.job_ref;
    await pollJob();
  } catch (e) {
    // ONLY THE ENGINE'S ANSWER IS A REFUSAL. A request cut off at its deadline, or one that
    // never reached the engine, says nothing of the outcome, and the engine writes the job
    // before it answers: so it is said as no answer, it holds back no hint, and the poll is
    // asked once whether a job appeared.
    // WHY THERE WAS NO ANSWER, as a clause. Fetch's own TypeError says only "Failed to
    // fetch", and it comes both before the engine heard the press and after: a connection
    // that dropped mid-answer may have started the run. A deadline says its own words.
    const why = e.name === "TypeError" ? "the connection to the engine failed."
      : `${e.message.charAt(0).toLowerCase()}${e.message.slice(1)}`;
    refused = answered ? "Couldn't start: " + e.message
      : `No answer to Start: ${/[.!?]$/.test(why) ? why : `${why}.`} `
        + "If the engine started the run, Activity shows it.";
    if (!answered) pollJob();
  } finally {
    state.starting = false;
    // BEFORE THE REFRESH, so the hint is drawn knowing the engine's answer. The refresh
    // keeps it: it answers the selection on screen (#1332, #1656).
    if (refused) showRunRefused(refused, answered);
    refreshRunButton();
    // FOCUS GOES BACK TO START. Disabling it for the request dropped focus to the body, so
    // the confirmation had nothing to return it to; and its own button, hidden with it,
    // still holds focus here until the browser blurs it after this task. NEVER FROM WHERE
    // HE PUT IT while the engine answered, the Run page included (`tabindex="0"`), and
    // never out of an open question: another one asked since owns the focus it holds.
    const at = document.activeElement;
    const asking = !$("confirm-veil").classList.contains("hidden");
    if (!asking && (!at || at === document.body || at.closest("#confirm-veil"))) {
      $("run").focus({ preventScroll: true });
    }
  }
}

// ---- activity + mini-player ------------------------------------------------
const POLL_MS = 1500;   // throttled: aggregated progress, never per-record events
let pollTimer = null;
let pollPromise = null;

// THE ONE READ OF WHAT IS RUNNING (#1542, the read model). Every page reads the same
// thing on the same tick -- `active_only` up to the Jobs page's own bound, never the
// newest five -- so the player adopts the same job and counts the same queue wherever he
// is, and the Jobs page learns from it when a job starts or ends.
//
// A FAILED TICK RE-ARMS. It used to stop polling for good (the catch returned without a
// timer), so one timeout left the player hidden until he navigated. It now backs off,
// and only while there was something active to follow: against an engine that is down
// the cadence is volume, not waiting -- a stopped local engine refuses at once.
const POLL_BACKOFF_MS = [POLL_MS, 3000, 6000, 12000, 30000];
let pollFailures = 0;
// The `job_ref`s of the last SUCCESSFUL tick. A failed tick leaves it alone, so a
// failure never reads as every job leaving.
let lastActiveRefs = null;

// WHILE NOTHING RUNS, one small read every 30 s (his choice, 2026-10-09: about two
// requests a minute), so a job the scheduler starts appears without a press.
const IDLE_PROBE_MS = 30000;
let idleTimer = null;

// A JOB IS NAMED FROM THE SOURCES PAYLOAD (`jobLabel`), which was read only when Run or
// Sources opened -- so on any other page the player and the rows fell back to the key.
// A live job reads it once when the panel holds none -- ONCE per panel, not once per
// tick: a warehouse with no sources, or an engine that refuses the read, would otherwise
// add a request to every 1.5 s tick. Run and Sources still read it on entry.
let sourcesForNames = null;
function sourcesForJobNames() {
  if (state.sources.length) return Promise.resolve();
  sourcesForNames ||= loadSources();
  return sourcesForNames;
}

// ---- ONE formatter each (the DRY the owner asked for) ----------------------
// A count with thousands separators. Every number the panel shows goes through
// here, so 1030 reads as "1,030" everywhere and never as a bare 1030 in one
// place and grouped in another.
function fmtCount(n) {
  return Number(n || 0).toLocaleString();
}

// Bytes as megabytes, for the same reason fmtCount exists: the Storage panel
// had this as a local `mb` helper and the Drive controls needed the identical
// thing, and two copies of one rounding rule is how "12.3 MB" and "12 MB" end
// up on one screen describing the same file.
function fmtMegabytes(n) {
  return `${(Number(n || 0) / 1048576).toFixed(1)} MB`;
}

// A duration in seconds as human time. Shared by elapsed AND the finish
// estimate, so the two can never format the same span two different ways.
function fmtDuration(secs) {
  secs = Math.max(0, Math.round(secs));
  if (secs < 60) return `${secs}s`;
  const m = Math.floor(secs / 60);
  if (m < 60) return `${m}m ${secs % 60}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

function fmtElapsed(startedAt) {
  if (!startedAt) return "";
  return fmtDuration((Date.now() - Date.parse(startedAt)) / 1000);
}

// The date an estimate carries, "29 Jul" from "2026-07-29" — the same rule that
// makes a converted price carry its rate's date. Bare YYYY-MM-DD if it cannot
// be parsed, which is still a stated date.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function fmtAsOf(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : String(iso || "");
}

// The bar and the sentence beneath it, from job.fetch — requests against a
// stated denominator. THREE honest shapes, never a bare percentage and never a
// bar stuck at 0%:
//   known total   -> a real fraction, the sentence says what OF and (for an
//                    estimate) its date
//   unknown total -> an indeterminate bar and "total not known yet", because a
//                    first-ever crawl genuinely cannot say
//   ended job, no request total -> the Jobs row's rule: a still bar at the job's
//                    own count where it has a total (an interpretation's page pairs),
//                    and no bar at all where it has none
function renderProgress(job) {
  const f = job.fetch || {};
  const bar = $("act-bar");
  const label = $("act-progress-label");
  const block = bar.closest(".act-progress");
  if (isSettled(job) && !f.expected) {
    // AN ENDED JOB HAS NO "SO FAR" (#1074). The unknown-total arm below is about a job
    // that is still asking, and it animated for as long as the card stayed: a crawl
    // that failed on its first 503 read "3 requests so far · total not known yet" under
    // a moving bar, measured 2026-10-25, and an 8 s interpretation read "starting…".
    // The known-total arm is left to an ended job too: its bar is already still, and
    // its basis and date ("estimate from the last crawl (18 Oct)") are said nowhere
    // else on Run. Studio moves only a running run's glyph
    // (PreviousRunsTab.tsx@86c813ec:222-246).
    const fraction = progressFraction(job);
    block.classList.toggle("hidden", fraction === null);
    bar.classList.remove("indeterminate");
    bar.style.width = fraction === null ? "0%" : `${Math.round(fraction * 100)}%`;
    label.textContent = fraction === null ? "" : progressLine(job);
    return;
  }
  block.classList.remove("hidden");
  if (f.expected) {
    const pct = Math.min(100, Math.round((f.requests / f.expected) * 100));
    bar.classList.remove("indeterminate");
    bar.style.width = pct + "%";
    // "1,030 of ~2,461 expected (est. 29 Jul)" — a declared total drops the "~"
    // and the date because it is a count, not a guess.
    const tilde = f.basis === "estimate" ? "~" : "";
    const basis = f.basis === "estimate"
      ? ` · estimate from the last crawl${f.as_of ? " (" + fmtAsOf(f.as_of) + ")" : ""}`
      // WHAT THE TOTAL WAS COUNTED FROM, WHEN THE JOB SAYS. A tender crawl derives its
      // pages from the Bank's notice totals, which no "page count" of the site states.
      : f.counted_from ? ` · counted from ${f.counted_from}`
      : f.basis === "declared" ? " · the site's own page count"
      : "";
    label.textContent =
      `${fmtCount(f.requests)} of ${tilde}${fmtCount(f.expected)} requests (${pct}%)${basis}`;
  } else {
    // No denominator anywhere: the count climbs and the bar says so, rather
    // than drawing 0% of a number nobody has.
    bar.classList.add("indeterminate");
    bar.style.width = "100%";
    const unknown = (f.unknown_sources || []).length;
    label.textContent = f.requests
      ? `${fmtCount(f.requests)} requests so far · total not known yet` +
        (unknown ? ` (${unknown} source${unknown > 1 ? "s" : ""} with no past crawl to estimate from)` : "")
      : "starting…";
  }
}

// An honest finish estimate, ONLY when the denominator that could ground it
// exists. Derived from the same numbers the bar draws, so it can never claim a
// precision the bar does not have.
function finishEstimate(job) {
  const f = job.fetch || {};
  if (!f.expected || f.requests < 2) return "";
  // PAST THE DECLARATION THERE IS NOTHING HONEST TO SAY. `Math.max(0, ...)` made the
  // remainder 0 and printed `~0s left` for as long as the crawl kept running, which on
  // a heavy cell is most of it: `declare_frontier` declares ONE read of the partition
  // and `_crawl_one_cell` is allowed ten (HEAVY_ATTEMPTS, for any cell over 31 pages —
  // the Oman register is 471). Measured on the repo's own harness: declared 47, spent
  // 137. Saying nothing is the only claim the denominator supports here.
  if (f.requests >= f.expected) return "";
  // NO FALLBACK TO THE WALL CLOCK. The engine writes the count once per heartbeat —
  // BEAT_EVERY_S is 20s — so the first reading that gains anything is up to 20s in,
  // not one 1.5s poll. That is still far better than dividing by a wall clock that
  // counted 3h 35m of sleep as work, and a missing number beats a 10x wrong one.
  const rate = recentRate();
  if (!rate || rate <= 0) return "";
  const remaining = (f.expected - f.requests) / rate;
  const about = f.basis === "estimate" ? "about " : "";
  return `~${about}${fmtDuration(remaining)} left`;
}

/** The ended job Activity is drawing, or null. Its card is drawn once, at the end, and no
 *  later poll touches it, so a change of zone rewrites its times from this (#1074). */
let activityEnded = null;

function drawActivityWhen(job) {
  $("act-when").textContent = timeLine(job, (v, m) => window.ScrapeXTime.format(v, m));
}

function renderActivity(job) {
  const box = $("activity");
  if (!job) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  const ended = isSettled(job);
  activityEnded = ended ? job : null;
  const source = $("act-source");
  const when = $("act-when");
  source.classList.toggle("hidden", !ended);
  when.classList.toggle("hidden", !ended);
  if (ended) {
    // AN ENDED JOB IS DRAWN AS IT ENDED, the way the Jobs row draws it (#1074): its
    // status with a still glyph and its kind, the sources it ran over, then when it
    // started and ended. "elapsed" counted from now, a finish estimate and the "—" of a
    // current source belong to a job still running: an interpretation that took 8 s
    // read "elapsed 429h 37m".
    $("act-elapsed").textContent = "";
    const line = document.createElement("div");
    line.className = "job-line text-xs";
    line.append(...jobStatusNodes(job));
    $("act-state").replaceChildren(line);
    // WHICH JOB ENDED: the panel's one source identity, as the Jobs row names it, on its
    // own line -- beside the status, a long domain ran into "Completed with errors" at
    // every width. WRAPPED, his choice D as on Jobs and Schedules (his word, 2026-10-25,
    // on #1074): under the shared rule `etendering.tenderboard.gov.om` lost ".om" at 320 px.
    fillJobIdentity(source, job, state.sources);
    drawActivityWhen(job);
    // SAID ONCE, IN THE JOBS PAGE'S WORDS. Its own announcer sits in a view that is hidden
    // while Run is shown, so the end of a job was drawn here and spoken nowhere (WCAG 2.2
    // SC 4.1.3). Once because this draws once: `pollJobOnce` clears the ref right after.
    announceIn($("act-announce"), statusChangeLine(job, state.sources));
  } else {
    // A NEW LIVE JOB DOES NOT CARRY THE LAST ONE'S END: the announcer is visually hidden,
    // not `display: none`, so a screen reader would still read "…: failed" in this card.
    const spoken = $("act-announce");
    if (spoken.textContent) spoken.textContent = "";
    // BEFORE THE ESTIMATE READS IT. `finishEstimate` divides by the window this fills,
    // so a draw that skipped it would offer no estimate at all.
    observeRate(job);
    const elapsed = fmtElapsed(job.started_at);
    const left = finishEstimate(job);
    $("act-elapsed").textContent = [elapsed && `elapsed ${elapsed}`, left]
      .filter(Boolean).join(" · ");
    $("act-state").innerHTML =
      `<span>${esc(statusWords(job.status))}${job.stage ? " · " + esc(job.stage) : ""}</span>` +
      `<span class="content">${esc(job.current_source_key || "—")}</span>`;
  }
  // WHY IT ENDED, which only the Jobs row said: Activity read `failed` over counters
  // of 0 and no reason. The Jobs row's rule, so a skip's reason stays muted (#1596).
  const reason = $("act-error");
  reason.textContent = job.error_summary || "";
  reason.className =
    `${summaryClass(job.status)} job-clamp text-xs${job.error_summary ? "" : " hidden"}`;
  renderProgress(job);
  renderQueue(job);
  $("act-counters").innerHTML = activityCounters(job).map(([k, v, title]) =>
    `<div class="kv"${title ? ` title="${esc(title)}"` : ""}>` +
    `<span>${esc(k)}</span><span class="tech">${esc(v)}</span></div>`).join("");
}

// Every row states what it measures. The politeness rows (304s, pace) are the
// owner's own asks: they are the clearest sign a recurring crawl is being cheap
// and welcome, and they only appear when the crawl actually reported them.
function activityCounters(job) {
  const c = job.counters || {};
  const f = job.fetch || {};
  const source = firstFetchingSource(job) || {};
  // A TENDER CRAWL COUNTS NOTICES, NOT PRODUCTS. It is one source, so "Sites done" would
  // read 0 / 1 for the whole run. What moves is the engine's own unit (the countries and
  // regions of the first crawl, the pages of an update's pass over what changed), and
  // what it keeps is one release per notice that is new or changed.
  const p = job.progress || {};
  const unit = String(p.unit || "");
  const rows = job.job_kind === "tender_crawl" ? [
    // A SHORT LABEL AND A SHORT FIGURE: `.kv` lets either side shrink below a word
    // (`app.css:34`), so a long one broke "12 / 143" or the label itself at 320 px. The
    // engine's unit is one word ("areas", "pages"); no-break spaces keep the fraction whole.
    [unit ? `${unit.charAt(0).toUpperCase()}${unit.slice(1)} read` : "Read",
     p.total ? `${fmtCount(p.done)} / ${fmtCount(p.total)}` : fmtCount(p.done)],
    ["Requests", fmtCount(f.requests)],
    ["Notices read", fmtCount(c.notices)],
    ["New or changed", fmtCount(c.releases_new)],
    ["Unchanged", fmtCount(c.releases_unchanged)],
    ["Errors", fmtCount(c.errors)],
  ] : [
    ["Sites done", `${job.progress.done} / ${job.progress.total}`],
    ["Requests", fmtCount(f.requests)],
    ["New data rows", fmtCount(c.observations)],
    ["Unchanged", fmtCount(c.duplicates)],
    ["New products", fmtCount(c.products)],
    ["Errors", fmtCount(c.errors)],
  ];
  // 304 Not-Modified against the requests made: the single best sign a recurring
  // crawl is being polite and cheap. Shown only once the source reports it.
  if (source.not_modified) {
    rows.push(["Unchanged pages (304)",
               `${fmtCount(source.not_modified)} of ${fmtCount(source.requests)}`,
               "Pages the site said had not changed since our last visit — fetched cheaply, nothing re-downloaded."]);
  }
  if (source.retries) {
    rows.push(["Retries", fmtCount(source.retries),
               "Requests we had to attempt more than once (a dropped connection, a rate-limit)."]);
  }
  // The pace ACTUALLY in force, and whether the site's Crawl-delay is honoured —
  // a fast crawl and a polite one must not look the same while they happen.
  if (source.pace_s != null && source.pace_s > 0) {
    rows.push(["Pace", `${source.pace_s}s between requests`,
               source.honouring_delay
                 ? "Honouring the site's requested crawl delay."
                 : "Crawl delay overridden for this run at your request."]);
    const perMin = source.pace_s > 0 ? Math.round(60 / source.pace_s) : 0;
    if (perMin) rows.push(["Rate", `~${perMin} requests/min at this pace`]);
  }
  return rows;
}

// The slot of whichever source is fetching right now — the source-level facts
// (304s, pace) belong to a source, not the whole job.
function firstFetchingSource(job) {
  const slots = (job.fetch && job.fetch.sources) || {};
  const current = job.current_source_key;
  if (current && slots[current]) return slots[current];
  return Object.values(slots).find((s) => s && s.state === "fetching") || null;
}

// Why a queued job is not moving — a fact, not a placeholder. Nothing invents a
// finish time for the job in front; "when a slot frees" is the honest wait.
function renderQueue(job) {
  const box = $("act-queue");
  const behind = job.queued_behind;
  if (!behind || behind.starting_now) { box.classList.add("hidden"); box.textContent = ""; return; }
  box.classList.remove("hidden");
  const running = (behind.running || [])
    .map((r) => r.source_keys.join(", ")).filter(Boolean);
  const runningText = running.length
    ? `${running.length === 1 ? "" : running.length + " jobs: "}${running.join("; ")}`
    : "another job";
  const ahead = behind.position - 1;
  box.innerHTML =
    `<strong>Queued.</strong> The engine crawls ${behind.capacity} ` +
    `site${behind.capacity > 1 ? "s" : ""} at a time and is busy with ${esc(runningText)}. ` +
    (ahead > 0 ? `${ahead} job${ahead > 1 ? "s" : ""} ahead of this one; it` : "This") +
    ` starts when a slot frees. ` +
    `<span class="muted">Raise “Sites crawled at the same time” in Settings to run more together.</span>`;
}

// The identity of a log AS DISPLAYED: level and message, in order. The
// separators are control characters no log line can contain, so two different
// logs cannot collide into one signature — which would be the one way this
// optimisation could hide a real change from the owner.
function logSignatureOf(entries) {
  return entries.map((e) => `${e.level}\u0000${e.message}`).join("\u0001");
}

function renderLogs(entries, meta, live = true) {
  const box = $("logbox");
  // Say what is shown out of what exists — the caption that used to read
  // "Last 200 log entries" is now the truth, whatever the count. Written BEFORE the
  // unchanged-log return below: a job set_control settles (a cancel it was not holding)
  // ends with no new line, and returning first left it captioned "Live log" (#1074).
  const total = meta && meta.total != null ? meta.total : entries.length;
  const name = live ? "Live log" : "Log";
  const caption = $("log-caption");
  const said = total
    ? `${name} · ${fmtCount(total)} entr${total === 1 ? "y" : "ies"}, all shown`
    : name;
  // Written only when it changed, as `jobsText` does: this runs every 1.5 s tick.
  if (caption.textContent !== said) caption.textContent = said;
  // Rewriting innerHTML destroys the selection inside it, and this runs on a
  // 1.5s poll — so an owner trying to copy an error message out of the log had
  // the highlight taken away from them every 1.5 seconds, whether or not a
  // single line had changed. A crawl is mostly quiet: the entries are usually
  // identical to the ones already on screen, and the cheapest correct fix is to
  // notice that and leave the DOM alone.
  // AN EMPTY LOG SAYS WHETHER LINES CAN STILL COME: "yet" only while the job is live.
  // A job cancelled before it started ends with no log at all, and kept "No log entries
  // yet." (#1074). Only the EMPTY box carries liveness: a non-empty one looks the same
  // live or ended, and redrawing it at the end would take away a line he had selected.
  const signature = entries.length ? logSignatureOf(entries) : (live ? "live" : "ended");
  // childElementCount guards the other direction: a view switch can empty this
  // box, and a signature that still matched would then leave it empty forever.
  if (signature === state.logSignature && box.childElementCount) return;
  // Follow the tail only when the owner is ALREADY at the bottom. Auto-scroll is
  // no longer a button he has to manage (he asked for that gone): the log simply
  // keeps up if he is watching the newest line, and stays put the moment he
  // scrolls up to read something, so a repaint never yanks him away mid-read.
  const wasAtBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
  state.logSignature = signature;
  state.logs = entries;
  box.innerHTML = entries.map((e) =>
    `<div class="logline"><span class="lvl muted">${esc(e.level)}</span>` +
    `<span class="content">${esc(e.message)}</span></div>`).join("") ||
    // "YET" ONLY WHILE IT CAN STILL COME: a job cancelled before it started ends with no
    // log at all (set_control settles it without one), and will never write a line.
    `<span class="muted">${live ? "No log entries yet." : NO_LOG_LINE}</span>`;
  if (wasAtBottom) box.scrollTop = box.scrollHeight;
}

// The mini-player's own progress figure, drawn from the SAME fetch progress the
// Activity bar uses — never the old sites-percentage that read 0% all run.
/**
 * How far along the mini-player's job is — through `jobsview`, not a second opinion.
 *
 * IT READ `fetch` ALONE AND THAT IS ONLY HALF THE JOBS. Measured on his live engine
 * 2026-09-10: every `profile_crawl` and `dataset_interpret` returns
 * `fetch.requests = 0` and `fetch.expected = null`, because neither runner is among
 * `record_source_fetch`'s callers — they write their count into `progress` instead. So
 * this helper drew "starting…" for a sweep at 620/938 and an indeterminate bar for as
 * long as it ran. That is the "0% for 18 minutes" complaint one kind over, and it was
 * invisible because both suites fed these kinds a `fetch` no producer emits.
 *
 * The two surfaces now answer from `progressLine` and `progressFraction`, so a job
 * cannot read 620/938 on one screen and "starting…" on the other. The mini-player keeps
 * its own SHAPE — a percentage and a bar that can be indeterminate — because that is
 * what a one-line player has room for; what it stops keeping is its own arithmetic.
 */
function miniProgress(job) {
  const text = progressLine(job);
  const fraction = progressFraction(job);
  if (fraction === null) {
    // NO DENOMINATOR IS NOT ZERO. An indeterminate bar says "running, total unknown",
    // which is true; a bar at 0% says nothing has happened, which may be false.
    return { pct: 100, text: text || "starting…", indeterminate: true };
  }
  const pct = Math.round(fraction * 100);
  return { pct, text: `${pct}% · ${text}`, indeterminate: false };
}

function renderMiniplayer(job, queued) {
  const box = $("miniplayer");
  if (!job) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  // THE KIND, NOT THE KEY ALONE -- and `jobLabel` has written it since jobsview.js
  // shipped: "Listing crawl · muqawil_org", "Interpretation · muqawil_org". This line
  // said `${scope} — ${status}`, which names no kind at all, and that was survivable
  // only while one job followed another by his own hand. A crawl now queues its own
  // interpretation, so `muqawil_org — running` at 56/56 becomes `muqawil_org — queued`
  // at 0 about two milliseconds later, against a 1500 ms poll -- and with no kind in
  // the line there is nothing to read but "the crawl went back to the beginning".
  // Issue 778 is the same sentence about a different pair of jobs.
  // ONE NAME FOR ONE JOB (#1542): the same `jobLabel` the Jobs row and the cancel
  // question use, from the Sources identity -- "3 sites" named none of them.
  const named = jobLabel(job, state.sources);
  $("mini-title").textContent = `${named} — ${statusWords(job.status)}`;
  const prog = miniProgress(job);
  $("mini-pct").textContent = prog.text;
  $("mini-bar").style.width = prog.pct + "%";
  $("mini-bar").classList.toggle("indeterminate", prog.indeterminate);
  const c = job.counters || {};
  const bits = [];
  if (job.current_source_key) bits.push(`now: ${sourceTitle(job.current_source_key, state.sources)}`);
  if (c.observations != null) bits.push(`${fmtCount(c.observations)} new data rows`);
  if (queued > 0) bits.push(`${queued} queued`);
  $("mini-sub").textContent = bits.join(" · ") || "starting…";
  const paused = job.status === "paused";
  $("mini-pause").textContent = paused ? "Resume" : "Pause";
  $("mini-pause").dataset.control = paused ? "resume" : "pause";
}

function armIdleProbe() {
  clearTimeout(idleTimer);
  idleTimer = setTimeout(async () => {
    idleTimer = null;
    if (document.visibilityState === "hidden") return;
    // A STOPPED ENGINE IS ASKED AGAIN LATER, not never: its coming back up starts no
    // poll of its own (`setStatus`), so a probe that gave up here stayed given up.
    if (!state.engineUp) { armIdleProbe(); return; }
    // The Schedules page reads its list on the same idle probe, only while it is shown.
    if (currentViewName() === "schedules") loadSchedulesPage({ quiet: true });
    let found = [];
    try { found = (await api("/api/jobs?active_only=true&limit=1")).jobs || []; }
    catch (_) { found = []; }
    if (found.length) pollJob(); else armIdleProbe();
  }, IDLE_PROBE_MS);
}

/** The tick's answer changed which jobs are active: the Jobs page re-reads its history,
 *  so a job that started appears and one that ended shows how it ended. Only while
 *  that page is on screen -- it reads its history on entry anyway. */
function noticeActiveSet(jobs) {
  const refs = new Set(jobs.map((job) => job.job_ref));
  const before = lastActiveRefs;
  lastActiveRefs = refs;
  if (!before) return;
  const changed = refs.size !== before.size || [...refs].some((ref) => !before.has(ref));
  if (changed && currentViewName() === "jobs") loadJobs();
  // A FIRING MAKES A JOB AND RE-ARMS ITS SLOT: a job that appeared, and only that, has the
  // Schedules page read its list again. One that ended is drawn from the panel's own
  // reload (redrawWhatTheJobChanged, then schedulesAfterJobEnd), with no read of its own.
  const appeared = [...refs].some((ref) => !before.has(ref));
  if (appeared && currentViewName() === "schedules") loadSchedulesPage({ quiet: true });
}

async function pollJobOnce() {
  clearTimeout(pollTimer);
  pollTimer = null;
  clearTimeout(idleTimer);
  idleTimer = null;
  if (document.visibilityState === "hidden") return;
  let jobs = [];
  const order = ++jobsReadOrder;
  try { jobs = (await api(`/api/jobs?active_only=true&limit=${JOBS_LIMIT}`)).jobs || []; }
  catch (error) {
    renderMiniplayer(null); renderActivity(null);
    if (jobsPage.loaded) jobsFailed("tick", error);
    pollFailures += 1;
    if (lastActiveRefs && lastActiveRefs.size && document.visibilityState === "visible") {
      // `pollFailures` counts this failure already, so the first one reads index 0.
      const wait = POLL_BACKOFF_MS[Math.min(pollFailures - 1, POLL_BACKOFF_MS.length - 1)];
      pollTimer = setTimeout(() => { pollJob(); }, wait);
    } else {
      // NOT BACKING OFF IS NOT STOPPING: with no job known to be active, the slow probe
      // is what notices one starting, and a failed tick had left no timer at all.
      armIdleProbe();
    }
    return;
  }
  pollFailures = 0;
  // `active_only` is the engine's not-terminal set; filtered here too, once, so the
  // adopted job and "N queued" are counted from the same list on every page.
  jobs = jobs.filter((job) => job && !isSettled(job));
  jobsTick(jobs, order);
  noticeActiveSet(jobs);

  // ISSUE 778. This was `jobs[0]`, and the list comes back newest first -- so a job
  // entered eighteen seconds after the one doing the work was drawn instead of it.
  // Measured 2026-09-07: the panel showed `0/938 preparing` while another job was at
  // 620/938, and he read the panel as nothing working. `liveJob` ranks by status.
  const job = liveJob(jobs);
  state.job = job;
  state.activeJobs = jobs;
  if (job) {
    await sourcesForJobNames();
    // A HANDOFF IS NOT A CONTINUATION, and until a crawl queued its own interpretation
    // this branch never had to know the difference: the adopted job was always the one
    // he had started, so repointing at it lost nothing.
    //
    // The branch below -- the one that refreshed the cards -- runs ONLY when the active
    // list is empty, and the chain guarantees it is not: `_finish`
    // commits COMPLETED and the interpretation is committed `queued` about 2.5 ms later,
    // inside one 1500 ms poll. So the row counts he crawled for never refreshed at all,
    // and the card went on showing what it showed before the crawl started.
    //
    // THE CARDS AND NOT THE FINISHED JOB'S VERDICT, and the difference is the
    // whole of what this line can honestly claim. A first version drew the outgoing
    // job here as well; the design session opened the next three lines and killed it.
    // `renderActivity` writes the single `#activity` box, so `renderActivity(job)` four
    // lines down overwrites the verdict inside the same poll -- it would be a flash and
    // two wasted requests, not a report.
    //
    // THE VERDICT AND THE LOG BELONG TO THE LIVE JOB, so the sentence he needs about
    // the OUTGOING one goes where the pane is about to point instead: the queued
    // interpretation's own log opens by naming the crawl that started it
    // (`scrapex/directoryjob.py`). That is durable, it survives every poll, and it is
    // there when he scrolls back.
    if (state.jobRef && state.jobRef !== job.job_ref) await redrawWhatTheJobChanged();
    state.jobRef = job.job_ref;
    renderMiniplayer(job, Math.max(0, jobs.length - 1));
    renderActivity(job);
    // No ?limit: the log shows EVERY entry now (the 200 cap was the client's,
    // and it dropped exactly the line that explained a long run's failure). The
    // answer carries `total` so the caption can state what is shown out of what.
    try {
      const log = await api(`/api/jobs/${job.job_ref}/logs`);
      renderLogs(log.entries, log);
    } catch (_) {}
    refreshRunButton();
    if (document.visibilityState === "visible") {
      pollTimer = setTimeout(() => { pollJob(); }, POLL_MS);
    }
    return;
  }
  // Nothing active. Report how the last one ended, then refresh the counts.
  renderMiniplayer(null);
  if (state.jobRef) {
    // The same redraw as the handoff, for the same reason -- see the function.
    // NOTHING ACTIVE, so `#activity` has no live job to belong to and the verdict can
    // stay in it. This is the one path where drawing the outgoing job is durable, which
    // is why the handoff above refreshes the cards and draws nothing.
    try {
      // THE NAME FIRST, as the live branch above reads it: this card is drawn once and
      // never again, so a slow /api/sources left it naming the job by its key for good.
      await sourcesForJobNames();
      const done = await api(`/api/jobs/${state.jobRef}`);
      renderActivity(done);
      const log = await api(`/api/jobs/${state.jobRef}/logs`);
      renderLogs(log.entries, log, !isSettled(done));
    } catch (_) {}
    state.jobRef = null;
    await redrawWhatTheJobChanged();
  }
  refreshRunButton();
  if (document.visibilityState === "visible") armIdleProbe();
}

/** Redraw what a finished job changed — BOTH surfaces, not only the one on Run.
 *
 * `loadSources()` redraws `#sites`, which lives in `<section id="view-run">`. The
 * DATASET CARD is drawn by `loadDatasets`, whose only callers were `showView("data")` and
 * the pause action — so with the Data tab open and nothing navigating, the card kept the
 * row count it had before the crawl, and kept withholding its "Interpret stored pages"
 * badge after the interpretation that withheld it had ended. That stale row count is the
 * exact complaint this whole feature exists for, reappearing on the surface the feature
 * added.
 */
async function redrawWhatTheJobChanged() {
  const read = await loadSources();
  // loadSources read schedules when it wrote a Map (or null) of its own, not the page's:
  // the page's own reads, and every write it makes (schedulesRunFollows), put that one
  // there, and nothing else writes state.schedules.
  if (currentViewName() === "schedules") {
    schedulesAfterJobEnd(read, state.schedules !== schedulesPage.saved);
  }
  if (currentViewName() === "data") await loadDatasets();
}

/** `fresh`: a NEW read issued after the caller's own change, never one already in
 *  flight -- a press that resolves during a tick would otherwise be answered by a read
 *  taken before the press, and the player would keep the job's old status. */
async function pollJob({ fresh = false } = {}) {
  clearTimeout(pollTimer);
  pollTimer = null;
  if (document.visibilityState === "hidden") return null;
  if (pollPromise) {
    if (!fresh) return pollPromise;
    await pollPromise;
  }
  pollPromise = pollJobOnce().finally(() => { pollPromise = null; });
  return pollPromise;
}

function handlePanelVisibility() {
  if (document.visibilityState === "hidden") {
    clearTimeout(pollTimer);
    pollTimer = null;
    clearTimeout(idleTimer);
    idleTimer = null;
    pollFailures = 0;
    return;
  }
  // The shared appearance/timezone modules perform their own immediate refresh
  // on this event. Only the job poll is owned here, and the in-flight guard
  // in pollJob prevents a second timer or request from being created.
  //
  // NO `state.job || state.jobRef` CONDITION. It used to require one, which
  // meant the poll only resumed for a run this DOCUMENT already knew about —
  // and a panel that was closed and reopened is a new document that knows about
  // nothing. See reattachToRunningJob for the rest of that story.
  if (state.engineUp) pollJob();
}

/**
 * Find a crawl that was already running when this panel opened.
 *
 * ISSUE 161, and the half of it that was fragile. (Written without a
 * leading hash: a hash and three hex digits is a colour literal to
 * test_ui_colour_literals_live_only_in_the_canonical_colour_system, and a
 * false positive there is still the guard doing its job.) app.js has promised since it
 * was written that "closing this panel never stops a run and reopening
 * reconnects to whatever is already in flight". The first half is the engine's
 * doing and holds. The second was nobody's.
 *
 * `pollJob` had exactly one startup caller — loadRunDestination — which returns
 * early unless the current view is "run". The panel opens on "profile" (line
 * "The panel opens on Welcome"), so a reopened panel polled NOTHING until the
 * owner happened to click Run. A crawl could be an hour into muqawil's 34 hours
 * and the panel would show an idle screen.
 *
 * The failure is worse than a blank: the natural response to a run that has
 * vanished is to start it again, and now two crawls of one source are writing
 * at once.
 *
 * `pollJobOnce` already asks the engine for `active_only=true` and adopts
 * whatever comes back, so reconnecting needs no new endpoint and no state
 * carried across the close — only for the question to be asked.
 */
async function reattachToRunningJob() {
  if (!state.engineUp) return null;
  return pollJob();
}

/**
 * Whether a control may go ahead, and in what words it is asked.
 *
 * ONE HOME BECAUSE IT IS ONE PIECE OF KNOWLEDGE. Cancel is terminal -- `set_control`
 * writes `CANCELLED` with `finished_at` on a job the worker is not holding, and the
 * route answers 409 afterwards, so there is no un-cancel. The Run screen asked before
 * doing it and the Jobs page did not, which mattered most exactly where the page puts
 * Cancel next to Resume on a paused job. The two flows differ in everything else -- which
 * ref, which line reports the refusal, what happens after -- so only the question is
 * shared, not the handler.
 */
async function confirmedControl(control, label) {
  if (control !== "cancel") return true;
  // ONE SENTENCE, TRUE FOR EVERY KIND AND STATUS (#1542). A held job settles at its next
  // safe boundary and a queued or paused one at once (`set_control`, jobs.py:166-219);
  // nothing already stored is rolled back, and only a price crawl cancelled mid-fetch
  // drops its unsaved journal (jobs.py:795-806) -- which is not in the warehouse. The
  // sentence this replaced, "Work already saved is kept.", was true; the one before the
  // design study said pages "stay", which a cancelled crawl's journal does not.
  return askToConfirm({
    title: "Cancel this job?",
    named: label,
    copy: "Cancelling stops it for good. What it already stored stays in the warehouse.",
    keep: "Keep job",
    go: "Cancel job",
  });
}

// ---- the panel's own confirmation ---------------------------------------------

let confirmReturnFocus = null;
let confirmSettle = null;

/**
 * Ask one question before a press in `#confirm-veil`, and resolve to his answer: an
 * irreversible one in the `danger` tone, or one with a cost he should see first, in the
 * primary tone, with the figures it rests on as labelled `facts` rows.
 *
 * NOT `window.confirm`, whose two buttons are the browser's: on the one control named
 * Cancel its "Cancel" meant KEEP. Focus opens on the choice that changes nothing, Tab
 * stays inside, and Escape or a click on the veil answers no -- the alertdialog pattern
 * (WAI-ARIA APG). Focus goes back to whatever he pressed.
 */
function askToConfirm({ title, named = "", copy, facts = [], keep, go, tone = "danger" }) {
  if (confirmSettle) confirmSettle(false);
  confirmReturnFocus = document.activeElement;
  $("confirm-title").textContent = title;
  const body = $("confirm-copy");
  body.textContent = "";
  if (named) {
    const who = document.createElement("strong");
    who.textContent = named;
    body.append(who, document.createElement("br"));
  }
  body.append(document.createTextNode(copy));
  // THE FIGURES AS LABELLED PAIRS, the way Studio lays out an estimate (a label and its
  // value, `PipelineCostDialog.tsx@86c813ec:213-228`), in a list of their own AFTER the
  // sentences. Not in `#confirm-copy`, the dialog's description: a screen reader reads a
  // description as one string, and the APG Dialog (Modal) pattern keeps structured
  // content out of it, as Supabase's atom does (`ConfirmationModal.tsx@86c813ec:110`).
  const list = $("confirm-facts");
  list.textContent = "";
  for (const [label, value] of facts) {
    const row = document.createElement("div");
    row.className = "kv";
    const name = document.createElement("dt");
    name.textContent = label;
    const figure = document.createElement("dd");
    figure.className = "tech";
    figure.textContent = value;
    row.append(name, figure);
    list.append(row);
  }
  list.hidden = !facts.length;
  $("confirm-keep").textContent = keep;
  $("confirm-go").textContent = go;
  // danger, warning, or "" for primary: the button variant the question needs.
  $("confirm-go").className = tone;
  $("confirm-veil").classList.remove("hidden");
  // EVERY QUESTION OPENS AT ITS TOP. The card stays in the page between questions, and
  // kept the scroll the last one was left at, with the new one's title out of view.
  const card = $("confirm-dialog");
  card.scrollTop = 0;
  // FOCUS OPENS ON THE CHOICE THAT CHANGES NOTHING, unless reaching it would scroll the
  // start of the question out of view: then the WAI-ARIA APG Dialog (Modal) pattern puts
  // focus on the start of the content instead, its title. Its condition, measured: how far
  // Cancel lies below what the card shows, against how far the title lies below the
  // card's top. A Cancel clipped by less than that is scrolled into view and takes focus.
  // CANCEL'S FOCUS RING COUNTS, by the reach `.modal-actions button` keeps in view below
  // its border (`scroll-margin-block-end`), read back so the two cannot disagree.
  const cancel = $("confirm-keep");
  const ring = parseFloat(getComputedStyle(cancel).scrollMarginBottom) || 0;
  const top = card.getBoundingClientRect().top + card.clientTop;
  const below = cancel.getBoundingClientRect().bottom + ring - (top + card.clientHeight);
  if (below > $("confirm-title").getBoundingClientRect().top - top) {
    $("confirm-title").focus({ preventScroll: true });
  } else {
    cancel.focus({ preventScroll: true });
    if (below > 0) cancel.scrollIntoView({ block: "nearest" });
  }
  return new Promise((resolve) => { confirmSettle = resolve; });
}

function answerConfirm(yes) {
  const veil = $("confirm-veil");
  if (!veil || veil.classList.contains("hidden")) return;
  veil.classList.add("hidden");
  const settle = confirmSettle;
  confirmSettle = null;
  if (confirmReturnFocus && confirmReturnFocus.isConnected) {
    confirmReturnFocus.focus({ preventScroll: true });
  }
  confirmReturnFocus = null;
  if (settle) settle(yes);
  // A Jobs redraw waits while the question is open; it happens now.
  if (jobsPage.held) renderJobs();
}

function confirmIsOpen() {
  const veil = $("confirm-veil");
  return Boolean(veil) && !veil.classList.contains("hidden");
}

/** Keep Tab inside the question while it is open. */
function trapConfirmFocus(event) {
  if (event.key !== "Tab" || !confirmIsOpen()) return;
  const choices = [$("confirm-keep"), $("confirm-go")];
  const at = choices.indexOf(document.activeElement);
  event.preventDefault();
  const next = event.shiftKey ? (at <= 0 ? choices.length - 1 : at - 1)
    : (at + 1) % choices.length;
  choices[next].focus({ preventScroll: true });
  // INTO VIEW INSIDE THE CARD, which scrolls when its copy is taller than a short panel:
  // focus on a button below the fold is focus he cannot see (WCAG 2.2 SC 2.4.11).
  choices[next].scrollIntoView({ block: "nearest" });
}

async function controlJob(control) {
  // THE JOB IS FIXED BEFORE THE QUESTION. The question is awaited and the poll keeps
  // running under it, so `state.jobRef` can move to another job (a crawl handing off to
  // its interpretation) or to null before he answers; the press goes to the job the
  // question named, whatever the player shows by then.
  const jobRef = state.jobRef;
  if (!jobRef) return;
  if (!(await confirmedControl(control, state.job ? jobLabel(state.job, state.sources) : ""))) return;
  try { await post(`/api/jobs/${jobRef}/control`, { control }); }
  catch (e) { $("run-blocked").textContent = e.message; }
  await pollJob({ fresh: true });
}

// ---- browse data -----------------------------------------------------------

// A SITE WHOSE PAGES ARE STORED AND ARE NOT ROWS YET. A directory has no dataset until its
// stored pages are interpreted, so it reports `observations: 0`, and the Data page dropped
// it together with the only control that could interpret them: the Oman register's crawl
// completed with 2,838 stored pages and this page drew nothing. The engine sets
// `work_waiting.interpret` on a `directory` row only when a finished crawl stored pages no
// interpretation has read (`app.py` `_work_waiting`). Read twice -- whether the card is
// drawn and whether it offers the press -- because it is one fact.
//
// AND WHILE AN INTERPRETATION OF THEM IS ON ITS WAY. The engine withholds `interpret` for
// as long as one is queued, running or paused (#1042), so a card drawn from it alone
// vanished the moment he pressed it, and where it was the only card this page said "Run a
// crawl" about pages already on disk. `interpretation_live` keeps it until the first rows
// list the site as a dataset instead (`_registered_directories`), or until the
// interpretation ends without reading them and `interpret` is owed again. The card says
// nothing about the job meanwhile (`waitingLine`).
const storedNotRows = (source) => {
  const waiting = source.work_waiting || {};
  return source.kind === "directory"
    && Boolean(waiting.interpret || waiting.interpretation_live);
};

async function loadDatasets() {
  const box = $("datasets");
  try {
    const { sources } = await api("/api/sources");
    // NO LINK UNTIL A PAGE CAN SHOW TENDERS. A dataset card opens `/source/<key>`, which
    // reads a dataset, and a tender source keeps OCDS tables instead: the link would open
    // a dead page. So it is drawn with the identity every card has, its count, and no link
    // and no menu.
    const cards = sources.filter((s) => s.kind !== "tender"
      && (s.observations > 0 || storedNotRows(s)));
    const held = sources.filter((s) => s.kind === "tender" && s.observations > 0)
      .map((s) => `<article class="card dataset-card">
        <div><div class="dataset-identity-line">${sourceIdentity(
          s, false, fmtCount(s.observations), "Tenders")}</div>
          <div class="n muted">No page shows tenders yet.</div></div>
      </article>`).join("");
    if (!cards.length) {
      box.innerHTML = held ||
        `<div class="card"><span class="muted">No data yet. Run a crawl from the Run tab.</span></div>`;
      return;
    }
    // A CARD IS A LINK ONLY WHEN IT HAS ROWS TO OPEN. `openDataset` goes to
    // `/source/<key>`, and for a site with no dataset that is a dead page. The card with
    // no rows keeps `data-open` because its menu reads the key from it, and says what it
    // holds in the waiting line rather than as "0" rows or "no successful crawl yet".
    box.innerHTML = cards.map((s) => {
      const opens = s.observations > 0;
      return `
      <article class="card dataset-card" data-open="${esc(s.source_key)}"
               data-site="${esc(s.site_key || "")}"
               data-resume="${esc(((s.work_waiting || {}).resumable || {}).run_ref || "")}"
               ${opens ? `role="link" tabindex="0"
               aria-label="Open ${esc(sourceDomain(s.base_url) || s.source_name || s.source_key)} dataset in workbook"` : ""}>
        ${sourceMenu(s)}
        <div><div class="dataset-identity-line">${sourceIdentity(
          s, false, opens ? fmtCount(s.observations) : null)}</div>
          ${opens ? `<div class="n">${countLine(s)}</div>
          <div class="n muted">${freshnessLine(s)}</div>` : ""}
          ${waitingLine(s)}</div>
      </article>`;
    }).join("") + held;
    box.querySelectorAll(".dataset-card .split-button").forEach((root) => {
      const card = root.closest("[data-open]");
      window.ScrapeXSplitButton.wire(
        root, (action) => runSourceAction(action, card.dataset.open, card.dataset.site,
                                          card.dataset.resume));
    });
    box.querySelectorAll('[data-open][role="link"]').forEach((card) => {
      // THE MENU IS INSIDE THE CARD, AND THE CARD IS ITSELF A LINK. Without
      // this guard, opening the menu ALSO opens the dataset in a new tab — the
      // owner clicks three dots and lands on a different page, having chosen
      // nothing. `closest` rather than a target check, because the click can
      // land on the icon, the summary or the option inside it.
      card.addEventListener("click", (event) => {
        if (event.target.closest(".split-button")) return;
        // THE COVERAGE BUTTON OPENS ITS OWN DATASET, not the card's. Without this
        // the click bubbles and the fold's second table stays unreachable by the
        // one control that names it.
        const covered = event.target.closest("[data-open-dataset]");
        if (covered) {
          event.stopPropagation();
          openDataset(covered.dataset.openDataset);
          return;
        }
        openDataset(card.dataset.open);
      });
      card.addEventListener("keydown", (event) => {
        if (!["Enter", " "].includes(event.key)) return;
        if (event.target.closest(".split-button")) return;
        // THE SAME BRANCH THE CLICK PATH GOT, and it was missing here — so a
        // keyboard user tabbing to the coverage button and pressing Enter had it
        // suppressed and opened the PARENT dataset instead. The second table was
        // still unreachable for exactly the person the change was written for.
        const covered = event.target.closest("[data-open-dataset]");
        if (covered) {
          event.preventDefault();
          openDataset(covered.dataset.openDataset);
          return;
        }
        event.preventDefault();
        openDataset(card.dataset.open);
      });
    });
  } catch (_) {
    // NOT A DEAD END ANY MORE. This is the machine with no engine on it — the
    // case the whole bundle format was designed for — and until now the panel
    // said "couldn't reach the engine" and stopped, while a complete copy of
    // the owner's data sat in their Drive.
    box.innerHTML = `<div class="card">
      <span class="err">Couldn't reach the engine.</span>
      <p class="hint">Your data is still in your Drive backup. It can be read
        here without the engine — it will be a snapshot from the last backup,
        not live.</p>
      <button id="browse-offline" class="button" type="button">
        Read my Drive backup</button>
      <p id="offline-msg" class="hint" role="status" aria-live="polite"></p>
    </div>`;
    const button = $("browse-offline");
    if (button) button.addEventListener("click", () => browseFromDrive(box));
  }
}

/**
 * The Data page, read from Drive, on a machine with no engine.
 *
 * 4 MB of gzip against a 36 MB archive only an engine can open, decompressed by
 * the browser itself. bundleview.js has been able to do this since the day it
 * was written and nothing ever called it; this is the call.
 */
async function browseFromDrive(box) {
  if (!state.token) {
    out("offline-msg", "Sign in with Google first — the Account button at the " +
                       "top of the panel.", "err");
    return;
  }
  const button = $("browse-offline");
  if (button) button.disabled = true;
  out("offline-msg", "Fetching the latest backup…", "");
  try {
    const {pack, pointer} = await fetchPanelPack(state.token, {
      onProgress: ({received, total}) => {
        if (total) {
          out("offline-msg",
              `Fetching… ${fmtMegabytes(received)} of ${fmtMegabytes(total)}`, "");
        }
      },
    });
    const datasets = await readPanelPack(pack);
    const summaries = datasetSummaries(datasets);
    if (!summaries.length) {
      out("offline-msg", "That backup carries no datasets.", "err");
      return;
    }
    // A SNAPSHOT, AND IT SAYS SO. Rows read here are as old as the last backup,
    // and a screen that looked identical to the live one would be lying by
    // omission on the day it matters.
    box.innerHTML = `<div class="card">
      <span class="muted">From your Drive backup${
        pointer.created_at ? ` of ${esc(pointer.created_at)}` : ""
      } — not live.</span></div>` +
      summaries.map((d) => `
      <article class="card dataset-card">
        <div><div class="dataset-identity-line">${esc(d.source_key)}</div>
          <div class="n">${fmtCount(d.rows)} rows</div>
          <div class="n muted">${d.has_history
            ? "with change history" : "current prices only"}</div></div>
      </article>`).join("");
  } catch (error) {
    out("offline-msg", esc((error && error.message) || "Something went wrong."), "err");
  } finally {
    if ($("browse-offline")) $("browse-offline").disabled = false;
  }
}

/**
 * The card's SECOND number, and the word that belongs over it.
 *
 * THIS LINE SAID "products" ABOUT 17,304 CONTRACTORS. A contractor is not a
 * product, and the engine already knew the word was meaningless there — the
 * comment beside `_dataset_rows` (scrapex/webui/app.py) says `products` "has no
 * meaning for a company, so it carries the same count rather than a zero that
 * would read as an empty dataset". So the engine passed a duplicate of the row
 * count through a field it documents as meaningless, and the panel printed the
 * meaningless word underneath it.
 *
 * NOT A SPECIAL CASE FOR CONTRACTORS, because `jobs` and `tenders` are named in
 * CLAUDE.md as coming and `if (contractors)` would be the third wrong noun the
 * day `tenders` lands. Three branches, each one keyed on what the engine reports
 * rather than on a key's spelling:
 *
 *   COVERAGE   a site whose crawls include a confirmed one-to-one detail sweep.
 *              "Contractor profiles: 704 of 17,304 (4.1%)" — `R-47`'s second
 *              point: the population is stated ONCE, on the identity line above,
 *              and the second crawl reports how much of it has been fetched. The
 *              label is the child dataset's own stored `display_name`, which is
 *              what the site called it (`R-45`), never a word of ours.
 *   ROWS       any other dataset. `rows` is the honest generic, and it is not a
 *              new vocabulary: `sourceIdentity`'s default metric label is already
 *              "Row" (so the line above reads `[Row 17,304]`) and the Drive
 *              offline card a few lines up already prints "<n> rows". It also
 *              claims nothing about the site, which is what rules out the
 *              alternatives — `original_name` would print "17,304 contractors"
 *              for one dataset and "704 contractor_profiles" for the next, and a
 *              raw key dressed as an English noun is exactly the invented label
 *              `R-45` refuses.
 *   PRODUCTS   a price source, unchanged, because there the word is TRUE and the
 *              number is a different one: spark-eshop reads `[Row 6,969]` above
 *              `1,812 products`, and flattening that to "rows" would lose a real
 *              fact. This is why the noun could not simply be replaced.
 *
 * WHY THE FIRST BRANCH IS NOT A THIRD COPY OF THE COUNT: for a dataset
 * `observations` and `products` are the SAME number, so "17,304 rows" under
 * `[Row 17,304]` is the same figure twice. Coverage is the fact that slot was
 * missing, which is what `R-47` ruled it should carry.
 */
function countLine(s) {
  // EACH COVERED DATASET IS A WAY IN, not a sentence about one.
  //
  // `R-47` folded muqawil's two datasets into one card, which was right — he asked
  // for one source, once. But the fold left the SECOND table with no route: the
  // card's only "Open the data table" carries the folded key, so `/source/
  // contractor_profiles` answered 200 and nothing in the panel went there. He
  // found it by looking for it and not finding it: «لا اعرف كيف اصل اليها عن طريق
  // الواجهة».
  //
  // A BUTTON AND NOT AN ANCHOR, because the card itself is a link: an `<a>` inside
  // it would be a nested link, and the card's own click handler already has to
  // guard against the menu swallowing it. The same guard covers this.
  // A COVERAGE ENTRY WITH NO KEY IS NOT A DOOR. The engine always sends one
  // today, so this only fires against an older engine or a stale bundle — and a
  // button whose click resolves to `/source/` is the "button that cannot work"
  // this whole card was cleaned of.
  const covered = (s.coverage || []).filter((c) => c && c.dataset_key).map((c) =>
    `<button type="button" class="coverage-open" data-open-dataset="${esc(c.dataset_key)}"` +
    ` title="Open ${esc(c.label)}">${esc(c.label)}: ${fmtCount(c.stored)} of ` +
    `${fmtCount(c.population)}${coverageShare(c)}</button>`).join(" · ");
  if (covered) return covered;
  if (s.kind === "dataset") return `${fmtCount(s.observations)} rows`;
  return `${fmtCount(s.products)} products`;
}

// The share, in the words `sightings.Coverage.__str__` already uses on the CLI —
// one decimal, in brackets after the pair. Omitted rather than shown as "0.0%"
// when there is no population to be a fraction of: a percentage of nothing is
// not a small number, it is not a number.
function coverageShare(c) {
  const population = Number(c.population || 0);
  if (!population) return "";
  return ` (${(100 * Number(c.stored || 0) / population).toFixed(1)}%)`;
}

// The freshness of a dataset — the first thing anyone asks, and the fact the
// card was missing where it used to read "no recorded changes yet". A read-out
// from the last SUCCESSFUL crawl; "never" is a real answer, not a blank.
/**
 * What this source has on disk that is waiting for a press.
 *
 * HIS REQUIREMENT, in his words: *«اريد الظهور على الكارت انه يحتاج لعمل interpret store
 * pages عند الحاجة لذلك حتى لا انتظر شى يحتاج اكشن منى»*. Measured the day the interpret
 * door shipped: a listing crawl had finished with 6,713 stored pages, the card went on
 * showing the 17,304 rows it showed before the crawl started, and nothing anywhere said
 * a press was owed. He waited for a number that was waiting for him.
 *
 * IT NAMES THE ACTION, NOT A STATE. "Stored pages not interpreted" is a condition;
 * "Interpret stored pages" is the row in this card's own menu, spelled exactly as it
 * appears there, so the line and the control cannot be read as two different things.
 *
 * AND IT COUNTS ONLY WHERE A COUNT IS HONEST. The profile line carries a number because
 * the engine counts contractors with no profile row -- a set, exactly known. The
 * interpret line carries a DATE and no number, because counting uninterpreted pages
 * means running the interpreter's frontier over every stored page, and issue 684 is what
 * a guessed number costs: two counts of one run shared a word and read as 5,804 lost
 * pages.
 *
 * `badge off` IS THE AMBER BADGE AND IT IS THE ONLY AMBER ONE THERE IS -- the kit
 * defines `.badge`, `.badge.ok`, `.badge.off` and `.badge.danger` and nothing else. I
 * wrote `badge warn` here first, which is the identical mistake `renderEngineDetail`
 * already records making: an undefined variant renders as the plain grey badge, so a
 * line whose whole job is to draw the eye would have drawn none. A new variant is four
 * edits and a palette sweep; amber already means "attend to this".
 *
 * Returns MARKUP, so the call site must not esc() it -- the same shape `freshnessLine`
 * above uses.
 */
function waitingLine(s) {
  const waiting = s.work_waiting || {};
  const rows = [];
  // WITHHELD WHILE AN INTERPRETATION IS LIVE, AND NOTHING IS DRAWN IN ITS PLACE.
  //
  // `interpretation_live` is a flag, not a status, on purpose. An earlier version sent
  // the job's status and had this line narrate it -- "under way", "paused", "has not
  // started", "stopping" -- and each of those sentences, rewritten pass after pass,
  // claimed a state the code was not in, one status-set further out every time.
  // A flag that only withholds adds no sentence, so it adds no claim to be wrong.
  //
  // IT GATES BOTH PRODUCERS OF THE SAME BADGE. "Interpret stored pages" is drawn from
  // `interpret` and again from `profiles.rowless` below; the engine withholds only the
  // first, so this flag is what stops the second offering a press an interpretation is
  // already doing.
  //
  // What is running is shown where running jobs are already described correctly: the
  // mini-player, on every tab, and the Jobs page. A press cannot make a duplicate
  // either way -- `POST /api/jobs` refuses one while an interpretation is waiting.
  const live = Boolean(waiting.interpretation_live);
  if (!live && waiting.interpret && waiting.interpret.crawl_finished_at) {
    const when = window.ScrapeXTime.markup(
      waiting.interpret.crawl_finished_at, "datetime", {zone: true});
    rows.push(`<span class="badge off">Interpret stored pages</span>` +
      `<span class="muted"> · a crawl finished ${when} and its pages are not rows yet` +
      `</span>`);
  }
  if (waiting.resumable && waiting.resumable.run_ref) {
    // PAGES ALREADY BOUGHT, AND THE LINE SAYS SO IN REQUESTS RATHER THAN IN ROWS. What
    // pressing Update now costs him is the fetching, and the engine's count is snapshot
    // READINGS -- the same distinction issue 684 is about -- so the word is "reading"
    // and never "page".
    const stopped = waiting.resumable;
    const when = window.ScrapeXTime.markup(stopped.stopped_at, "datetime", {zone: true});
    rows.push(`<span class="badge off">Continue the stopped crawl</span>` +
      `<span class="muted"> · a ${esc(stopped.status)} run ${when} kept ` +
      `${esc(fmtCount(stopped.readings))} stored reading(s); starting fresh buys them ` +
      `again</span>`);
  }
  // TWO NUMBERS, AND THE LINE ONLY OFFERS THE BUTTON WHEN THERE IS A REQUEST TO MAKE.
  // `rowless` is who has no profile ROW; `fetch` is who still needs a page from the
  // site. They diverged the moment he pressed Fetch: 469 rowless, 938 pages fetched,
  // and `rowless` did not move -- storing a page writes no row. The card went on saying
  // "469 contractors have no profile page stored", which had become FALSE, above a
  // button that would have bought the same 938 pages again.
  const profiles = waiting.profiles || {};
  if (profiles.fetch) {
    rows.push(`<span class="badge off">Fetch missing profiles</span>` +
      `<span class="muted"> · ${esc(fmtCount(profiles.fetch))} ` +
      `${profiles.fetch === 1 ? "contractor needs" : "contractors need"} a profile ` +
      `page fetched</span>`);
  } else if (profiles.rowless && !live) {
    // PAGES ON DISK AND NO ROWS: the next press is an INTERPRETATION, not a request.
    // Saying so is the difference between him finding the right button and pressing the
    // one that says "profiles" because the word matches.
    //
    // `&& !live` FOR THE SAME REASON THE FIRST ROW HAS IT: this is the SECOND producer
    // of that badge, and suppressing only the first left this one offering the press
    // while an interpretation was already running.
    rows.push(`<span class="badge off">Interpret stored pages</span>` +
      `<span class="muted"> · ${esc(fmtCount(profiles.rowless))} ` +
      `${profiles.rowless === 1 ? "contractor has" : "contractors have"} a profile ` +
      `page on disk and no row yet — nothing to fetch</span>`);
  }
  if (!rows.length) return "";
  return `<div class="n" role="status">` +
    rows.map((row) => `<div>${row}</div>`).join("") + `</div>`;
}

function freshnessLine(s) {
  const last = s.last_success;
  if (!last || !last.started_at) return "no successful crawl yet";
  // Returns MARKUP, so the call site must not esc() it — the same shape
  // fmtStopped uses. It named UTC in fixed text, which made this line the one
  // place in the panel the owner had to convert in his head; and the workspace
  // shows the very same fact from _source_list.html, so the two surfaces
  // disagreed about a date the owner reads to decide whether to re-crawl.
  const when = window.ScrapeXTime.markup(last.started_at, "datetime", {zone: true});
  const measure = last.rows_seen
    ? `${fmtCount(last.rows_seen)} rows seen`
    : last.requests_count ? `${fmtCount(last.requests_count)} requests` : "";
  return `Last crawled ${when}${measure ? " · " + esc(measure) : ""}`;
}

// ---- what can be done to one source, from its own card ----------------------
//
// The card used to carry a chevron and one action: open. Everything else about a
// source lived on another screen or on the engine's web page, and the owner had
// to know where. The chevron is now a menu of the things that are actually about
// THIS source, built on the split-button already shared with the Activity log
// rather than a second menu implementation.
//
// AN ACTION THAT IS NOT BUILT IS SHOWN, DISABLED, WITH THE REASON. The owner
// asked to see the work in progress rather than a tidy screen that hides it, and
// this repository already had the convention ("Not built yet." on the file
// source). A menu that quietly omits what is coming teaches the owner it will
// never exist. But a menu whose EVERY row is greyed out is the opposite mistake
// and he rejected it by name — see `sourceMenu`.
//
// ---- WHAT DECIDES WHETHER AN ACTION WORKS ON A DATASET CARD -----------------
//
// Not a list kept here. Every entry names the ENGINE ROUTE it drives and the
// PROOF of what that route does with a dataset key, and
// tests/test_a_dataset_card_offers_what_works.py calls the route against a real
// approved dataset and fails unless the proof holds. Three proofs exist, each
// one a measurement rather than an opinion:
//
//   RESOLVES_A_DATASET   the route answers 2xx for a dataset key, so the action
//                        is offered. `/api/table/{key}` asks the dataset
//                        catalogue BEFORE the manifest — its own comment calls a
//                        generic dataset "a table like any other table". The
//                        enrichment route resolves it through the same catalogue.
//   MANIFEST_ONLY        the route looks the key up in sources.yaml and answers
//                        404 for anything else. Measured, not assumed.
//   NO_SECTION           the route answers, and the thing the action promises is
//                        not on the page it opens.
//
// THIS REPLACED `if (source.kind === "dataset") return ""`, which was right
// about five of the six and wrong about the sixth — and the sixth was built
// AFTER the blanket hide, which is exactly how a hand-written rule rots. He
// found it before any test did (`REQ-36`): «ال 3 نقاط لا تظهر فى كارد مقاول».
const RESOLVES_A_DATASET = "resolves-a-dataset-key";
const MANIFEST_ONLY = "route-404-for-a-dataset-key";
const NO_SECTION = "no-such-section-on-the-page";
// A FOURTH PROOF, AND THE FACT BEHIND IT IS NEW RATHER THAN A RESHUFFLE.
// ("PR 301", never the hash form. `301` is three valid hex digits, and
// test_ui_colour_literals_live_only_in_the_canonical_colour_system reads a hash followed
// by three of those as a colour literal -- it cannot tell a pull request from a short
// hex colour, and it should not try: a lookbehind that exempted a backtick would exempt
// a real literal written after one too. THE EXPLANATION ITSELF TRIPPED IT ONCE, one line
// below the fix, which is the fifth time today that writing about a scanner has had to
// avoid the scanner.) PR 301 / `R-78`
// made `POST /api/jobs` resolve a source through `source_site` as well as through
// `sources.yaml`, so it answers for `muqawil_org` where it used to 404. That is a
// measured property of the route and this table records measured properties.
//
// IT IS NOT `RESOLVES_A_DATASET`, and the distinction is the whole of the defect below:
// a dataset card's own `source_key` IS the dataset key (`contractors`), and the route
// still 404s for that. What it resolves is the card's `site_key`. So an action carrying
// this proof must carry the SITE key with it.
const RESOLVES_A_SOURCE_KEY = "route-resolves-a-registry-source";

const SOURCE_ACTIONS = [
  {action: "update", label: "Update now",
   why: "Crawl this source once, immediately.",
   route: "POST /api/jobs", proof: MANIFEST_ONLY},
  // THE DATA PAGE, WHICH NOW SHIPS INSIDE THE EXTENSION (plan B2). It sits
  // beside the workbook link rather than replacing it: the engine's page still
  // has the details drawer, saved views and Choose-Columns, and taking those
  // away before the replacement carries them would be a downgrade wearing the
  // word "migration". The workbook entry goes when this one has them.
  {action: "table", label: "Open the data table",
   why: "This source's rows, in a page that ships with the extension.",
   route: "GET /api/table/{key}", proof: RESOLVES_A_DATASET},
  // THE WORKSPACE'S CHANGES PAGE FOR THIS SOURCE. It opened `/source/{key}#changes`,
  // and no element on that page has the id (#380). The page renders for any key, and
  // for a dataset key it lists nothing: `change_event` is the price path. Excluded on
  // that measurement rather than on the kind.
  {action: "changes", label: "Recent changes",
   why: "The changes recorded for this source, newest first, in the Workspace.",
   route: "GET /changes?source_key={key}", proof: NO_SECTION},
  // THE PANEL'S OWN EDITOR, the one Library's Edit opens; this is its manifest read. It
  // opened `/sources/{key}`, a route the engine never had (#380).
  {action: "settings", label: "Source settings",
   why: "Address, name and how this source is read.",
   route: "GET /api/sources/{key}", proof: MANIFEST_ONLY},
  {action: "pause", label: "Pause collecting",
   why: "Stop scheduled crawls without deleting anything.",
   route: "POST /api/sources/{key}/active", proof: MANIFEST_ONLY},
  // BUILT ON 2026-08-12, and it shipped disabled for exactly one day with the
  // reason written on it: sheets.js could create a spreadsheet and fill a tab,
  // and the rows had nowhere to come from. GET /api/export/{key} closed that,
  // reusing the same export_source_table the .xlsx and the Apps Script funnel
  // already use rather than inventing a third idea of what an export is.
  {action: "sheet", label: "Export to Google Sheets",
   why: "One tab per source, in a spreadsheet ScrapeX made in your Drive.",
   route: "GET /api/export/{key}", proof: MANIFEST_ONLY},
];

const EDIT_SCHEDULE = {action: "schedule", label: "Edit schedule",
  why: "When this source runs automatically, and the switch that turns those runs on or off.",
  route: "POST /api/schedules/{key}", proof: MANIFEST_ONLY};

/**
 * The actions this source's KIND can actually run, and nothing else.
 *
 * THE ONLY PLACE THE KIND IS READ, and it is read from the engine's own marker
 * rather than from the shape of the key, so the panel is never the second place
 * that decides what a dataset is.
 *
 * A dataset keeps the actions whose route was MEASURED to resolve a dataset key.
 * Those are the data table and, offered below, organization enrichment. The previous rule
 * — no menu at all — was right about the manifest-only actions and wrong about
 * these routes, and it stayed wrong because
 * nothing tested it: `tools/panel_harness.py` carried no dataset-kind source, so
 * `test_dataset_action_opens_the_workspace_directly` could assert that EVERY card
 * has a menu and pass.
 */
function sourceActions(source) {
  // A REGISTERED DIRECTORY HAS NEITHER SET. `kind: "directory"` is a source this
  // build can crawl and holds no dataset for yet (`app.py` `_registered_directories`,
  // his «المفروض المصادر تظهر بدون بيانات فهى مسجلة ومحفوظة فى الكود»): the
  // manifest-only actions would 400 on it and the dataset-resolving ones would 404,
  // because `/api/table/{key}` has no dataset to resolve. So it starts with none and
  // gains below only what needs no dataset: the crawl, continuing a stopped one, and
  // interpreting the pages one stored.
  const base = source.kind === "directory"
    ? []
    : source.kind === "dataset"
      ? SOURCE_ACTIONS.filter((item) => item.proof === RESOLVES_A_DATASET)
      : SOURCE_ACTIONS;
  // ONE ROW PER TABLE THE CARD STANDS FOR, and the fold is why this exists.
  //
  // `R-47` collapsed muqawil's two datasets into one card. The menu kept ONE
  // "Open the data table", carrying the folded key — so the second table had no
  // route from the panel at all, though `/source/contractor_profiles` answered
  // 200 the whole time. He looked for it and could not find it: «لا اعرف كيف اصل
  // اليها عن طريق الواجهة».
  //
  // BUILT FROM `coverage`, NOT FROM A LIST HERE. The engine already declares which
  // datasets the card stands for — a hand-written second entry would rot the first
  // time a source publishes a third table, which is the rot the comment above this
  // block describes happening to `if (source.kind === "dataset") return ""`.
  //
  // The proof is the same one the base entry carries: these keys reach the same
  // route, `/api/table/{key}`, which resolves a dataset before it asks the
  // manifest.
  const covered = (source.coverage || []).filter((c) => c && c.dataset_key).map((c) => ({
    action: `table:${c.dataset_key}`,
    label: `Open ${c.label}`,
    why: `The ${fmtCount(c.stored)} rows of ${c.label}, in the same page.`,
    route: "GET /api/table/{key}", proof: RESOLVES_A_DATASET,
  }));
  // AND THE CRAWL, WHICH A DATASET CARD HAD NO WAY TO START. `MANIFEST_ONLY` filtered
  // "Update now" out of `base` above, and that filter is CORRECT: this card's own
  // `source_key` is the dataset key and `POST /api/jobs` does 404 for it. What the route
  // resolves is the `site_key`.
  //
  // THE KEY DOES NOT TRAVEL WITH THE ACTION, and the first draft of this had it doing so
  // -- `update:<site_key>`, copying `table:<dataset_key>` one block down. That was a
  // second channel for a value that already arrives: the card renders
  // `data-site="${s.site_key}"` and the menu hands `card.dataset.site` to
  // `runSourceAction` as its third argument, which two enrichment branches already read.
  // `table:` is not the precedent it looked like: a folded card stands for SEVERAL
  // datasets, so which one an action means cannot be a property of the card. There is
  // exactly one site behind a card.
  //
  // GUARDED ON `site_key` RATHER THAN ON THE KIND. A dataset with no registry source
  // behind it has nothing to crawl, and offering a control that 404s is worse than
  // offering none -- `R-71`, `OP-92`. The engine sends `site_key` on every dataset row it
  // builds (`app.py`'s `_dataset_rows`), so its absence means there is no source.
  //
  // WITHOUT THIS, EVERYTHING ELSE IN THIS CHANGE IS UNREACHABLE: the route chooses the
  // right collector, a runner exists and the migration lets the row be written, and he
  // presses nothing. `R-81` -- if it has no control in the panel it does not exist for the
  // one person the tool is for.
  // ON `site_key`, WHICH IS WHAT THE COMMENT ABOVE ALREADY SAID. It read "GUARDED ON
  // `site_key` RATHER THAN ON THE KIND" while the code also demanded one exact kind --
  // so a registered directory, which carries a `site_key` and can be crawled today,
  // was refused the control by the half of the condition the comment disowned.
  const crawlable = source.site_key
      && (source.kind === "dataset" || source.kind === "directory") ? [{
    action: "update",
    label: "Update now",
    why: "Crawl this source once, immediately.",
    route: "POST /api/jobs", proof: RESOLVES_A_SOURCE_KEY,
  }] : [];
  // AND INTERPRETING WHAT A CRAWL ALREADY STORED, which is the half of the pipeline that
  // had no door at all. Measured 2026-09-06: his listing crawl finished with 56 of 56
  // cells and 6,713 stored pages, ZERO of them interpreted, and the card went on showing
  // the 17,304 rows it showed before the crawl started. `contractors.approve` could be
  // reached from `scrapex contractors --approve` and from nowhere else -- no route, no job
  // kind, no control -- so under `R-81` the harvest of a fourteen-hour crawl was
  // unreachable. Interpreting the copy afterwards took 21 minutes and moved coverage from
  // 96.8% to 99.4%: 434 contractors that were already on disk.
  //
  // ON A DATASET CARD, AND ON A DIRECTORY CARD ONLY WHEN THE ENGINE SAYS ITS PAGES ARE
  // OWED ONE. A `dataset` card exists because rows exist, which means a crawl ran, so the
  // action always has either pages to interpret or an honest count of none. A `directory`
  // card has no dataset yet, and most have never crawled: there the runner would refuse
  // with `NothingToInterpret` -- correctly, and pointlessly. But "a directory has not
  // crawled" was an assumption, and the Oman register broke it: a completed crawl, 2,838
  // stored pages, no dataset, and no door. `storedNotRows` is the engine's word that pages
  // are stored and not rows yet, and the interpretation is what turns that card into a
  // dataset.
  //
  // A PRESS WHILE ONE IS WAITING IS REFUSED BY THE ROUTE, not disabled here. `POST
  // /api/jobs` answers 409 when an interpretation of the source has not started yet
  // (issue 779), so the row stays live and the refusal says why. An earlier version
  // disabled it and wrote the reason on the row, and that reason was wrong for most of
  // the statuses it was written over.
  const interpretable = source.site_key
      && (source.kind === "dataset" || storedNotRows(source)) ? [{
    action: "interpret",
    label: "Interpret stored pages",
    why: "Turn the pages the last crawl saved into rows. Fetches nothing.",
    route: "POST /api/jobs", proof: RESOLVES_A_SOURCE_KEY,
  }] : [];
  // AND FETCHING THE PROFILE PAGES THE LISTING NAMED, the third verb over one key and the
  // last of the three to get a door. Measured 2026-09-06 on his warehouse: 17,848
  // contractors sighted, 17,379 profiles stored, and 469 sighted ids with NO profile page
  // at all -- while `contractors.details` was reachable from `--details` and nowhere
  // else. `R-81`, again: no control in the panel, no capability.
  //
  // IT ASKS FOR THE MISSING ONES, WHICH IS HIS RULING AND NOT A CONVENIENCE. The whole
  // frontier is about 35,700 pages, roughly 87 hours at the measured 9.03 s a page; the
  // missing set is 938 pages, about 2.4 hours. A control whose only question takes 87
  // hours is one he cannot safely press, so the button asks the narrow one and the route
  // carries `whole_frontier` for a caller that wants the other.
  //
  // ON A DATASET CARD ONLY. A `directory` card has no rows, so every contractor its
  // listing named is rowless and "the missing ones" are the whole frontier -- the 87-hour
  // press above -- and the engine sends that card no `profiles` (`app.py`
  // `_work_waiting`). Its next press is the interpretation.
  // AND CONTINUING A CRAWL SOMEBODY STOPPED, so its pages are not bought twice.
  // Measured twice in three days: a cancelled run held 3,138 pages and the next crawl
  // re-fetched 3,429 of the same ones over about four hours -- ~3,400 requests at
  // muqawil.org for nothing. `cancelled` is terminal, so no job is ever given that ref
  // again and the pages under it were unreachable by anything. Issue 642.
  //
  // OFFERED ONLY WHEN THE ENGINE NAMES A RUN, never inferred here. The engine excludes a
  // COMPLETED run, because inheriting its ref would make this crawl skip every page it
  // stored -- a crawl that reads nothing and reports success. So the presence of
  // `resumable` is the whole permission, and the card prints its count and its date
  // beside the control rather than asking him to trust a word.
  const resumable = (source.work_waiting || {}).resumable;
  const continuable = source.site_key && resumable && resumable.run_ref ? [{
    action: "resume",
    label: "Continue the stopped crawl",
    why: "Crawl on from where a stopped run left off, skipping the pages it kept.",
    route: "POST /api/jobs", proof: RESOLVES_A_SOURCE_KEY,
  }] : [];
  // OFFERED ONLY WHEN A REQUEST IS OWED. `profiles.fetch` is the count of contractors
  // whose pages are NOT on disk; when it is zero every rowless contractor already has
  // its pages and the honest next step is an interpretation. A button that would buy
  // 938 pages the warehouse already holds is the button-that-cannot-work in its most
  // expensive form.
  const profileGap = ((source.work_waiting || {}).profiles || {}).fetch;
  const profiles = source.site_key && source.kind === "dataset" && profileGap ? [{
    action: "profiles",
    label: "Fetch missing profiles",
    why: "Fetch the profile page of every contractor that has none yet.",
    route: "POST /api/jobs", proof: RESOLVES_A_SOURCE_KEY,
  }] : [];
  // WITH THE ONE SWITCH (#1596) the switch lives on the Schedules row, so the menu
  // opens it there instead of switching the source off from here.
  const scheduled = scheduleSwitchOn()
    ? base.map((item) => (item.action === "pause" ? EDIT_SCHEDULE : item)) : base;
  // ORGANIZATION ENRICHMENT, ON A DATASET CARD ONLY. Its route reads the dataset catalogue
  // and nothing else (`enrichment/service.py` `_dataset`), so it answers 404 for a price
  // key and the row opened a page that could only say so. His ruling, 2026-10-31: a price
  // source does not offer it. A directory holds no dataset yet, so the same 404 applies.
  const enrichable = source.kind === "dataset" ? [
    {action: "enrich", label: "Enrich organizations",
     why: "Create or update a linked organization enrichment dataset.",
     route: "GET /api/enrichment/sources/{key}", proof: RESOLVES_A_DATASET},
  ] : [];
  return [...scheduled, ...enrichable, ...crawlable, ...continuable, ...interpretable,
          ...profiles, ...covered];
}

function sourceMenu(source) {
  const actions = sourceActions(source);
  // NO LIVE ACTION, NO TRIGGER — and this is his ruling of 2026-08-22, not a
  // tidiness preference (`REQ-36`): «توجد ال3 نقاط بشكل غير احترافى». A menu that opens on
  // nothing, or on nothing but greyed-out rows, is the same "button that cannot
  // work" the comment above rejects, wearing a disclosure arrow. One live row is
  // a menu; six dead ones are a dead end.
  //
  // `some`, not `length`: an entry can be present and disabled (`ready: false`),
  // and a card whose whole menu is not built yet must draw no trigger at all.
  if (!actions.some((item) => item.ready !== false)) return "";
  const options = actions.map((item) => `
    <button class="split-button-option" role="menuitem" type="button"
            data-split-action="${esc(item.action)}"${item.ready === false ? " disabled" : ""}
            title="${esc(item.why)}">${esc(item.label)}${
      item.ready === false ? ' <span class="muted">· not built yet</span>' : ""
    }</button>`).join("");
  return `<div class="split-button" role="group"
               aria-label="Actions for ${esc(source.source_key)}">
      <details class="split-button-menu">
        <summary class="split-button-trigger" aria-haspopup="menu"
                 aria-expanded="false" title="Actions for this source">
          ${icon("material-more-vert", "sm")}</summary>
        <div class="split-button-options" role="menu">${options}</div>
      </details>
    </div>`;
}

/**
 * Take the owner to the job a card just started, and put it in front of him.
 *
 * THE FOUR CARD ACTIONS THAT START A JOB POSTED IT AND FORGOT IT: `showView("run")` and
 * nothing else. Run polls only on its first visit per backend generation (the memo in
 * `loadRunDestination`), so from the second visit on nothing asked the engine about the
 * job, Activity stayed hidden, and the natural next step -- tick the site, press Start --
 * queued the same crawl twice (issue 779). On a first visit the poll did run, and drew
 * Activity below the fold: it is Run's last card.
 *
 * A POLL ALREADY IN FLIGHT MAY HAVE LEFT BEFORE THIS JOB WAS COMMITTED. `pollJob` hands
 * back that promise rather than asking again, and a poll that saw nothing active does not
 * re-arm, so it is waited out and the question asked afresh.
 *
 * RUN IS SHOWN BEFORE THAT WAIT, NOT AFTER IT. The wait lasts until that poll is answered,
 * and for that long the card stayed on screen: a second press queued the same crawl again.
 *
 * THE REF IS KEPT, as `startRun` keeps it: a job that has already ended when Run asks is
 * not in the active list, and only the ref lets the poll show how it ended.
 *
 * NO SITE IS SELECTED. Start stays pressable for any ticked site, so ticking the busy one
 * here would put the duplicate one click away.
 *
 * ACTIVITY'S TOP GOES TO THE TOP OF RUN'S SCROLL AREA. The status line is at the card's
 * top, and a running crawl's card -- its rows and its log -- is taller than that area in
 * a short panel: `center` left the line above the area, hidden. `nearest` leaves it there
 * whenever such a card already covers the area, as it does when he left Run at the end
 * of a log, because the scroll position outlives the trip to Data.
 */
async function followStartedJob(jobRef) {
  showView("run");
  if (pollPromise) await pollPromise;
  state.jobRef = jobRef;
  await pollJob();
  $("activity").scrollIntoView({
    behavior: reduceMotion.matches ? "auto" : "smooth", block: "start"});
}

/** Everything a source menu can do, in one place so the card stays a template. */
async function runSourceAction(action, key, siteKey = "", resumeRef = "") {
  // chrome.runtime.getURL, NOT openTab: openTab prefixes the engine's address,
  // and this page ships in the extension. It still reads the engine for its
  // rows — the difference is that the PAGE is ours.
  if (action === "table") {
    const site = siteKey ? "&site=" + encodeURIComponent(siteKey) : "";
    return chrome.tabs.create({url: chrome.runtime.getURL(
      "data.html?source=" + encodeURIComponent(key) + site)});
  }
  if (action === "enrich") {
    const site = siteKey ? "&site=" + encodeURIComponent(siteKey) : "";
    return chrome.tabs.create({url: chrome.runtime.getURL(
      "enrichment.html?source=" + encodeURIComponent(key) + site)});
  }
  // `table:<dataset_key>` — the same page, a table the CARD does not carry the key
  // for. See `sourceActions`: a folded card stands for more than one dataset and
  // the key has to travel with the action rather than with the card.
  if (action.startsWith("table:")) {
    return chrome.tabs.create({url: chrome.runtime.getURL(
      "data.html?source=" + encodeURIComponent(action.slice("table:".length)))});
  }
  if (action === "changes") return openTab("/changes?source_key=" + encodeURIComponent(key));
  if (action === "settings") {
    // OPENED AT ONCE AND FILLED WHEN THE LIST LANDS, as Studio's card menu opens a
    // project's settings page and that page loads what it shows (ProjectCard.tsx:109-118,
    // WorkerDetail.tsx:71-84 at the pin). The list is read here because only Run and
    // Library load it: opened cold from a card, the editor found nothing and said nothing.
    // Studio's loader there is a skeleton; the words are for a screen reader.
    sourceEditorPending(key, `<div class="skeleton"></div><div class="skeleton"></div>
      <span class="visually-hidden">Loading ${esc(key)}'s settings…</span>`);
    const read = await loadSources({ ownsRun: false });
    // MOVED ON: he left the editor or opened another source, or the editor already holds
    // a source -- this one, opened again from Library or by a second press -- and an
    // answer landing now would redraw over what he typed.
    if (currentViewName() !== "source-edit" || state.editingSourceKey !== key
        || !$("view-source-edit").classList.contains("is-pending")) return;
    if (!read) {
      // The panel's refusal card, as `renderIssueInto` draws one: the title, then what to do.
      return sourceEditorPending(key, "<div><strong>Couldn't load the source list from the "
        + "engine</strong><p>Check that it's running, then open Source settings again.</p>"
        + "</div>", true);
    }
    const source = state.sources.find((item) => item.source_key === key);
    if (!source) {
      // Said plainly, as Studio says a worker does not exist (WorkerDetail.tsx:74-84).
      return sourceEditorPending(key, `<span class="muted">The engine no longer lists `
        + `${esc(key)}, so it has no settings to show.</span>`);
    }
    // DRAWN IN PLACE: the press already showed the editor and put focus on Back, so a
    // menu he opened or focus he moved while it loaded stays where he left it.
    return renderSourceEditor(source);
  }
  if (action === "update") {
    // THE SITE KEY WHERE THERE IS ONE, and the card's own key otherwise. A price card's
    // key IS its source key; a dataset card's key is its DATASET key, which this route
    // 404s for, and its site arrives as `siteKey` -- already, for the enrichment links
    // above. `sourceActions` only offers this action when that value exists.
    const crawlKey = siteKey || key;
    try {
      // `update`, NOT `current`. `current` is not a `RunMode` -- the four are
      // `initial_crawl`, `update`, `full_rebuild` and `history_backfill` -- so this
      // request had been answered `400 run_mode must be [...]` since it was written,
      // on every card that offered it, WITHOUT EVER REACHING THE SOURCE KEY. Measured
      // against a real engine, not inferred. Three things hid it: on a dataset card the
      // action was filtered out, so it was never pressed there; the panel harness answers
      // `/api/jobs` with a canned success, so no DOM test validated a mode; and
      // `test_an_action_withheld_for_its_route_really_is_refused` accepted any 4xx, so a
      // 400 about the MODE read as the 404 about the KEY it claimed to be measuring.
      const started = await post("/api/jobs", {source_keys: [crawlKey], run_mode: "update"});
      await followStartedJob(started.job_ref);
    } catch (error) {
      out("datasets-msg", esc((error && error.message) || "Couldn't start it."), "err");
    }
    return;
  }
  if (action === "interpret") {
    // THE SAME `site_key` THE CRAWL USES, for the same reason: this card's own
    // `source_key` is the DATASET key and `POST /api/jobs` resolves the registry source.
    // `job_kind` is named explicitly because the route infers a crawl from the key and
    // cannot infer which of the two verbs this is -- the same key supports both.
    const interpretKey = siteKey || key;
    try {
      const started = await post("/api/jobs", {source_keys: [interpretKey], run_mode: "update",
                                               job_kind: "dataset_interpret"});
      await followStartedJob(started.job_ref);
    } catch (error) {
      out("datasets-msg", esc((error && error.message) || "Couldn't start it."), "err");
    }
    return;
  }
  if (action === "resume") {
    // THE REF TRAVELS FROM THE ENGINE'S OWN ANSWER, not from anything assembled here.
    // The panel does not know how a run ref is built -- that is `directoryjob`'s
    // business, and its own docstring says so -- so it echoes back the one the card was
    // given. A ref the panel composed would be a second place for the format to be
    // wrong.
    //
    // ON THE CARD AS `data-resume`, WHICH IS `data-site`'S PRECEDENT AND NOT `table:`'S.
    // The `profiles` action above records why a value must not be folded into an action
    // NAME: a folded card stands for several datasets, so which one an action means
    // cannot be a property of the card. A run ref is different -- there is exactly one
    // resumable run behind a card, the same way there is exactly one site -- so it rides
    // the element the way the site key already does.
    if (!resumeRef) return;
    const crawlKey = siteKey || key;
    try {
      const started = await post("/api/jobs", {source_keys: [crawlKey], run_mode: "update",
                                               resume_run_ref: resumeRef});
      await followStartedJob(started.job_ref);
    } catch (error) {
      out("datasets-msg", esc((error && error.message) || "Couldn't start it."), "err");
    }
    return;
  }
  if (action === "profiles") {
    // THE SAME `site_key` THE CRAWL AND THE INTERPRETER USE, for the same reason: this
    // card's own `source_key` is the DATASET key and `POST /api/jobs` resolves the
    // registry source. `job_kind` is named because the route cannot infer which of the
    // three verbs over this key a request means.
    //
    // NO `ids` AND NO `whole_frontier`: the runner reads an absent frontier as "the
    // contractors with no profile", which is what this button says it does.
    const profileKey = siteKey || key;
    try {
      const started = await post("/api/jobs", {source_keys: [profileKey], run_mode: "update",
                                               job_kind: "profile_crawl"});
      await followStartedJob(started.job_ref);
    } catch (error) {
      out("datasets-msg", esc((error && error.message) || "Couldn't start it."), "err");
    }
    return;
  }
  if (action === "schedule") return openScheduleRow(key);
  if (action === "pause") {
    try {
      await post(`/api/sources/${encodeURIComponent(key)}/active`, {active: false});
      out("datasets-msg", `${esc(key)} paused. Nothing was deleted.`, "ok");
      loadDatasets();
    } catch (error) {
      out("datasets-msg", esc((error && error.message) || "Couldn't pause it."), "err");
    }
    return;
  }
  if (action === "sheet") return exportSourceToSheet(key);
  out("datasets-msg", `Unknown action ${esc(action)}.`, "err");
}

/**
 * One source, into a tab of the owner's own spreadsheet.
 *
 * THE DIVISION HOLDS ALL THE WAY THROUGH. The engine produces rows and knows
 * nothing about Google; the panel talks to Google and never opens a database.
 * The token is read at the moment of use, as everywhere else here, because
 * sign-out clears it from five places and a captured copy would outlive it.
 *
 * ONE TAB PER SOURCE, named for the source. The alternative — everything in one
 * sheet — is the arrangement gdrive.py had, and it means an export of one
 * source silently rewrites the rows of another.
 */
async function exportSourceToSheet(key) {
  if (!state.token) {
    out("datasets-msg", "Sign in with Google first — the Account button at the "
                        + "top of the panel.", "err");
    return;
  }
  out("datasets-msg", `Reading ${esc(key)}…`, "");
  try {
    const table = await api(`/api/export/${encodeURIComponent(key)}`);
    if (!table.rows.length) {
      out("datasets-msg",
          `${esc(key)} has no rows to export yet — crawl it first.`, "err");
      return;
    }

    out("datasets-msg", `Writing ${fmtCount(table.rows.length)} rows to Google…`, "");
    // The workbook the owner chose, if they chose one. Not ScrapeX's own by
    // default — that was the whole defect.
    const sheet = await whereExportsGo(state.token);
    await writeTab(state.token, sheet.id, {
      tab: key, header: table.header, rows: table.rows,
    });

    // TRUNCATION IS SAID, NOT LEFT TO BE NOTICED. A spreadsheet that stops at
    // forty thousand rows looks exactly like a business with forty thousand
    // products, and the difference matters on the day someone counts.
    const capped = table.truncated
      ? ` Only the first ${fmtCount(table.limit)} rows fit — the tab is not the whole source.`
      : "";
    out("datasets-msg",
        `${esc(key)}: ${fmtCount(table.rows.length)} rows written to `
        + `<a class="link" href="${esc(sheet.url)}" target="_blank" `
        + `rel="noreferrer noopener">${esc(sheet.name)}</a>.${capped}`,
        table.truncated ? "" : "ok");
  } catch (error) {
    out("datasets-msg", esc((error && error.message) || "Something went wrong."), "err");
  }
}


function openDataset(key) {
  openTab("/source/" + key);
}

// ---- schedules: the words and rules every surface that names one shares --------
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                  "Saturday", "Sunday"];   // 0=Monday, the server's convention

// ---- one switch for scheduled runs (#1596, D1 option 2) ----------------------
// Each Schedules row carries the one Active switch; the Run card, the Source manager
// and the editor show the schedule and link to its row. An engine without
// `schedule_active_switch` ignores `active` on POST /api/schedules, so it keeps the
// controls it had.
function scheduleSwitchOn() {
  return !capabilityRefusal("schedule_active_switch");
}

// An engine KNOWN not to deploy `key`: its report lacks the key, or it is too old to
// report. Nothing known -- no report yet, one that timed out, a stopped engine -- is not
// this, so what it would say is not said rather than guessed.
function engineKnownWithout(key) {
  const deployed = deployedFrom(state.versionReport);
  return Boolean(deployed && !deployed[key]) || state.versionStatus === "unsupported";
}

// The name a sentence calls a site by, as the editor's own Edit label does.
function siteName(source) {
  return sourceDomain(source.base_url) || source.source_name || source.source_key;
}

// "Daily 09:00", "Weekly Monday 09:00", or "Not scheduled" for none or manual.
function scheduleLabel(sched) {
  const freq = (sched && sched.frequency) || "manual";
  if (freq === "manual") return "Not scheduled";
  const day = freq === "weekly"
    ? " " + WEEKDAYS[sched.weekday == null ? 0 : Number(sched.weekday)] : "";
  return (freq === "weekly" ? "Weekly" : "Daily") + day + " " + (sched.run_at || "09:00");
}

// Do this source's schedules fire? Its `active`, and its schedule's `enabled`, which
// stays 0 only where migration 0024 had no registered source to fold it into.
function scheduledRunsOn(source, sched) {
  return Boolean(source.active) && !(sched && sched.schedule_id != null && !sched.enabled);
}

// What the card, the manager and the editor say: the schedule, and "Off" beside it.
function scheduleSummary(source) {
  if (!state.schedules) return "";
  const sched = state.schedules.get(source.source_key);
  const label = scheduleLabel(sched);
  return label === "Not scheduled" || scheduledRunsOn(source, sched)
    ? label : label + " · Off";
}

let toastTimer = null;

// A short confirmation in the corner, gone after Sonner's default 4 s
// (sonner.tsx@86c813ec:9). The region stays in the page so it is announced.
function showToast(text) {
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").textContent = ""; }, 4000);
}

// The toast must not sit over the row it reports on: scroll that row clear of it.
function keepClearOfToast(row) {
  const toast = $("toast").getBoundingClientRect();
  const box = row.getBoundingClientRect();
  if (box.bottom > toast.top && box.top < toast.bottom) {
    row.scrollIntoView({block: "center"});
  }
}

// ---- selected site cards (spec 12) -----------------------------------------
function renderSelected() {
  const box = $("selected");
  const chosen = state.sources.filter((s) => state.selected.has(s.source_key));
  box.classList.toggle("hidden", chosen.length === 0);
  if (!chosen.length) return;
  // Many sites selected -> compact rows, so the run button stays reachable.
  const compact = chosen.length > 3;
  box.innerHTML = `<h2 class="flush">Selected (${chosen.length})</h2>` + chosen.map((s) => {
    const detail = compact ? "" : `
      <div class="kv"><span class="muted">Engine</span><span class="tech">${esc(s.family)}</span></div>
      ${s.kind === "tender"
        // A TENDER SOURCE HAS NO DATASET; its rows are the tenders compiled from notices.
        ? `<div class="kv"><span class="muted">Tenders</span><span>${
            fmtCount(s.observations || 0)}</span></div>`
        : `<div class="kv"><span class="muted">Dataset</span><span>${
            Number(s.observations || 0).toLocaleString()} records</span></div>`}
      <div class="kv"><span class="muted">Status</span><span>${
        s.implemented ? "Ready" : "Not supported yet"}</span></div>`;
    return `<div class="card">
      <div class="row">
        <span>${sourceIdentity(s)}</span>
        <button class="ghost" data-drop="${esc(s.source_key)}"
                title="Remove from this run — the saved site is kept">Remove</button>
      </div>${detail}
    </div>`;
  }).join("");
  box.querySelectorAll("button[data-drop]").forEach((b) =>
    b.addEventListener("click", () => {
      state.selected.delete(b.dataset.drop);
      renderSites();                    // also re-renders these cards
    }));
}

// ---- output destinations (spec 16) ------------------------------------------
async function loadOutputs() {
  try {
    const { outputs } = await api("/api/outputs");
    const renderRows = (items) => items.map((o) => {
      // State is a WORD, never a colour: "Enabled" / "Needs setup".
      const state_ = o.ready ? (o.required ? "Always on" : "Enabled") : "Needs setup";
      // A destination that needs setup must offer the way to do it. The panel
      // deliberately does not host the setup form: the workspace page owns it,
      // so there is one place where a destination is configured, not two.
      const setup = o.settings_url
        ? `<button class="link" data-setup="${esc(o.settings_url)}">${
             o.ready ? "Settings" : "Set it up"}</button>`
        : "";
      return `<div class="out">
        <span>${esc(o.label)}${o.ready ? "" :
          `<span class="hint muted text-block">${esc(o.blocker || o.detail)}</span>`}
          ${setup}</span>
        <span class="chip ${o.ready ? "" : "off"}">${esc(state_)}</span>
      </div>`;
    }).join("");
    const local = outputs.filter((o) => o.key === "local_db" || o.key === "excel");
    const sync = outputs.filter((o) => o.key !== "local_db" && o.key !== "excel");
    $("outputs").innerHTML = `
      <section class="output-group" aria-labelledby="local-output-heading">
        <div class="output-group-head">
          <h3 id="local-output-heading">Local storage</h3>
          <p>Database and Excel output kept on this computer.</p>
        </div>
        <div>${renderRows(local)}</div>
      </section>
      <section class="output-group" aria-labelledby="sync-output-heading">
        <div class="output-group-head">
          <h3 id="sync-output-heading">Synchronization services</h3>
          <p>Optional destinations that send data outside the local workspace.</p>
        </div>
        <div>${renderRows(sync)}</div>
      </section>`;
    $("outputs").querySelectorAll("[data-setup]").forEach((b) =>
      b.addEventListener("click", () => openTab(b.dataset.setup)));
  } catch (_) {
    $("outputs").innerHTML = `<span class="err hint">Couldn't read output status.</span>`;
  }
}

async function loadStorage() {
  try {
    const s = await api("/api/storage");
    // Health is a WORD here too, never a colour: the panel has no room for a
    // legend, so the state has to be readable on its own.
    // THESE FOUR ROWS MOVED TO THE DATABASE PAGE, 2026-09-06. They are the same four
    // facts that page now states beside the schema version and the Upgrade control, and
    // his standing objection is to one feature offered two ways -- so what is left here
    // is the folder these controls act on, and a pointer to where the file is described.
    $("storage-info").innerHTML = `
      <div class="kv"><span>Folder</span><span class="tech">${esc(s.folder)}</span></div>
      <div class="kv"><span>Described on</span><span>the Database page</span></div>`;
    // THE SECOND ANSWER THIS READ ALREADY CARRIES, and it was thrown on the
    // floor. `showView` runs this on EVERY entry to Settings, and the Databases
    // row in the Engine connection section above now judges
    // `state.warehousePath` — which until this line was filled only by the
    // Engines screen. An owner who opened Settings first had a row asking a
    // question nothing had fetched the answer to; this is the same route,
    // already awaited, at no extra request.
    //
    // LAST, AFTER THIS FUNCTION'S OWN SCREEN IS PAINTED. The `catch` below turns
    // anything thrown here into "Couldn't read storage status.", which would be
    // the wrong sentence about the wrong thing — so the free extra runs only
    // once the rows it is free of are on screen.
    noteWarehouse(s);
  } catch (_) {
    $("storage-info").innerHTML = `<span class="err">Couldn't read storage status.</span>`;
  }
}

/**
 * The warehouse, described in one place.
 *
 * WHAT WAS SPLIT ACROSS THREE SURFACES. `GET /api/storage` carried the path, the size,
 * the health verdict and the backups, and the panel drew four rows of it on the Settings
 * screen. The schema VERSION reached the engine's own web page (`_about`) and nowhere
 * else, so the panel could say "healthy" without saying WHICH version -- the one number
 * that decides whether there is an upgrade to press. And the Upgrade control sat under
 * Engine maintenance in Settings, three screens away from anything that says why.
 *
 * BOTH SCHEMA NUMBERS, NEVER A VERDICT. `v17 of v18` says how far behind and which way;
 * "behind" says neither, and a build somehow sitting BELOW its own file would read as
 * ordinary. The pending files are NAMED, because the honest answer to "what would
 * pressing this do" is their names.
 *
 * AND THE BUTTON IS DISABLED WHEN THERE IS NOTHING TO APPLY. `R-71`: a control that
 * copies a 2 GB warehouse and then changes nothing is the button-that-cannot-work in its
 * most expensive form -- measured at 316,760,064 bytes per press on the day the status
 * was wrong.
 */
/**
 * Which of the two health claims this page is holding, and how to widen it.
 *
 * `GET /api/storage` answers the NARROW one -- readable, at the expected version, the
 * right kind of file -- because the wide one is O(file size). Measured on his warehouse
 * at 2,080,395,264 bytes: the route was 7.81 s against the 5,000 ms deadline this path
 * is given, of which `PRAGMA quick_check` and `foreign_key_check` were 5.68 s. It is
 * 0.060 s now. So the page failed on every open, and what it showed him was
 * `unreadable` over three empty cards.
 *
 * `integrity_checked` ON THE VERDICT IS WHAT MAKES THIS HONEST. "healthy" after no scan
 * is a narrower claim than "healthy" after one, and a card that did not say which would
 * report a file nobody has examined as examined. `s.integrity` is the last WIDE verdict
 * the engine stored, so the answer to "when was corruption last looked for" is a date
 * rather than an assumption.
 */
//: THE VERDICT THIS PANEL WAS HANDED, which outranks a read that does not carry it.
//
// `checkIntegrityFromPanel` refreshes the page after a successful check, because the
// stored verdict feeds `ready` and the cards above can change. That refresh RE-RENDERED
// this row from `status.integrity` and, whenever the re-read did not carry the verdict
// yet, wrote "not checked" over the answer that had just arrived -- the owner presses
// Check, reads `healthy`, and watches it flip back. A DOM guard caught it only in the
// full run: alone, the wait observed the text before the refresh landed, which is the
// signature of a race rather than a wrong string.
//
// A re-read replaces this only with a NEWER verdict, so the freshest fact the panel
// holds cannot be erased by a reading that is behind it.
let heldIntegrity = null;

function renderIntegrity(status) {
  const ask = $("db-integrity-check");
  const state = $("db-integrity-state");
  if (!ask || !state) return;
  ask.disabled = false;
  const read = status.integrity || null;
  if (read && read.at && (!heldIntegrity || !heldIntegrity.at || read.at > heldIntegrity.at)) {
    heldIntegrity = read;
  }
  const found = heldIntegrity || read;
  const scannedNow = (status.health || {}).integrity_checked === true;
  if (scannedNow) {
    // The routine verdict already carries a scan, which is what a small warehouse's
    // engine may still do. Nothing to ask for.
    state.textContent = "checked with this reading";
    ask.disabled = true;
    out("db-integrity-note", "", "muted");
    return;
  }
  if (!found || !found.at) {
    state.textContent = "not checked";
    out("db-integrity-note",
        "A full check reads every page of the file, so it is not run on opening this "
        + "screen.", "muted");
    return;
  }
  state.textContent = `${esc(found.status || "unknown")}, ${esc(found.at)}`;
  out("db-integrity-note", found.ok === false
    ? esc(found.detail || "Problems were found the last time this was checked.")
    : "", found.ok === false ? "err" : "muted");
}

/**
 * Ask for the wide verdict, and say the whole time that it is being asked.
 *
 * A 5.9 s press with no visible state reads as a dead button -- which is the same
 * failure as a button that cannot work, arrived at from the other direction. The label
 * changes, the control is disabled for the duration, and the note carries the outcome.
 */
async function checkIntegrityFromPanel() {
  const ask = $("db-integrity-check");
  if (!ask || ask.disabled) return;
  const label = ask.querySelector("span");
  const said = label ? label.textContent : "";
  ask.disabled = true;
  if (label) label.textContent = "Checking…";
  out("db-integrity-note",
      "Reading every page of the database. This takes about three seconds a gigabyte.",
      "muted");
  try {
    const verdict = await api("/api/storage/integrity", {method: "POST"});
    $("db-integrity-state").textContent =
      `${esc(verdict.status || "unknown")}, ${esc(verdict.at || "just now")}`;
    // A DAMAGED VERDICT IS NOT A FAILED REQUEST, and the two must not read alike: the
    // request succeeded and the answer is bad news, so it is reported as the finding it
    // is rather than as an error talking to the engine.
    out("db-integrity-note",
        esc(verdict.detail || ""), verdict.ok === false ? "err" : "ok");
    // HELD BEFORE THE REFRESH, not after: `loadDatabase` re-renders this row, and a
    // re-read that has not caught up must not overwrite what the engine just said.
    heldIntegrity = verdict;
    // The stored verdict now feeds `ready`, so the rest of the page can have changed.
    loadDatabase();
  } catch (error) {
    out("db-integrity-note",
        esc((error && error.message) || "The check could not be run."), "err");
  } finally {
    if (label) label.textContent = said || "Check integrity";
    ask.disabled = false;
  }
}

// ---- the copy he can put back ---------------------------------------------
//
// `POST /api/storage/restore` has existed, guarded and tested, with NO CALLER
// in this interface -- and `R-81` says a capability with no panel control has
// no control. The Backups card counted the copies and named only the newest,
// while `GET /api/storage` carried every one of them with its path. So the
// panel already held everything a restore needs and offered none of it.
//
// A SNAPSHOT IS NOT A DRIVE BACKUP, and the two live on different screens for
// that reason. A snapshot is on this disk: it is the fast way back after a
// change goes wrong, and it dies with the disk. The Drive copy is what
// survives losing the machine. Sharing one word for both was the confusion.
let restoreReturnFocus = null;
let pendingRestore = null;

/**
 * The EVENT a copy was taken for, because a restore is a choice between
 * moments and the moments are not interchangeable: the engine took
 * `pre-upgrade` before it migrated, `reset` before a source was wiped, and
 * `manual` because somebody asked for it. `storage.backup_tag` is where these
 * come from, and a tag it does not recognise is shown rather than hidden --
 * inventing a friendly name for an unknown event would be the worse answer.
 */
function snapshotLabel(snapshot) {
  const named = {
    "pre-upgrade": "Before an upgrade",
    reset: "Before a reset",
    manual: "Taken by hand",
  };
  return named[snapshot.tag]
    || (snapshot.tag ? `Tagged ${snapshot.tag}` : "Copy of the database");
}

/**
 * Every copy on the disk, not just the newest.
 *
 * Fed from the `backups` this page has already fetched rather than a second
 * request: two reads of one fact are how the count and the list come to
 * disagree, which this card has done once already.
 */
/**
 * Bundles waiting in the backup folder, and what to do with one.
 *
 * A bundle downloaded from Drive on another machine has to become a copy
 * before anything can restore it. The engine does the unpacking -- the panel
 * never holds the bytes and never sends a path, only the NAME of a file the
 * engine itself listed.
 */
function renderBundles(bundles, { detail = '' } = {}) {
  const card = $("db-bundles");
  if (!card) return;
  card.textContent = "";
  $("db-bundle-count").textContent = detail ? "—" : String(bundles.length);

  if (detail) {
    out("db-bundle-hint", esc(detail), "muted");
    return;
  }
  if (!bundles.length) {
    // The card STAYS, because this is where somebody arriving on a new machine
    // finds out what to do -- and that is precisely the moment there is nothing
    // in the folder yet.
    out("db-bundle-hint",
        "Put a backup .zip from your Drive in this folder and it will appear "
        + "here. Unpacking it makes a copy you can then restore.", "muted");
    return;
  }
  out("db-bundle-hint",
      "Unpacking writes the database inside as a copy. It does not replace "
      + "anything -- restoring is a separate press.", "muted");

  for (const found of bundles) {
    card.append(manageRow(found.name, {
      sub: financeDateTime(found.modified_at, "Time not recorded"),
      figure: fmtMegabytes(found.bytes || 0),
      lead: "material-storage",
      onClick: () => adoptBundle(found),
    }));
  }
}

/**
 * Unpack one, and say what it became.
 *
 * NO CONFIRMATION, deliberately: this destroys nothing. It writes a new copy
 * beside the others, and the destructive decision -- putting one in place --
 * keeps its own question. A dialog here would train him to dismiss the one
 * that matters.
 */
async function adoptBundle(found) {
  const rows = $("db-bundles").querySelectorAll("button");
  rows.forEach((row) => { row.disabled = true; });
  out("db-bundle-hint", esc(`Unpacking ${found.name}…`), "muted");
  try {
    // Bounded by `bundleBuild`, the same 600,000 ms the build gets: this
    // unpacks a database as big as the warehouse and verifies every file's
    // digest, which is the same order of work in the other direction.
    const made = await post("/api/storage/adopt-bundle", { name: found.name });
    // The whole page: a new copy changes the count, the folder's free space and
    // the list below it.
    await loadDatabase();
    // AND THE ENGINE'S VERDICT ON WHAT IT UNPACKED DECIDES THE COLOUR. The zip
    // verifying says its digests match, not that the database inside is one this
    // engine can open -- a bundle built by a newer engine verifies and then
    // fails the identity check, which is exactly the second machine this control
    // exists for. Announcing that in the success colour is how a file `restore`
    // will refuse arrives looking like the way back.
    out("db-msg", esc(made.detail || "The bundle is unpacked."),
        made.ok === false ? "err" : "ok");
  } catch (error) {
    // THE ENGINE'S OWN WORDS. It refuses for reasons only it can know -- a
    // bundle that did not verify, one carrying no database, too little room to
    // unpack into -- and each is a different thing to do next.
    out("db-bundle-hint", esc(
    `${found.name} was not unpacked: ${(error && error.message) || "the engine did not answer"}`), "err");
    rows.forEach((row) => { row.disabled = false; });
  }
}
function renderSnapshots(backups, { detail = '' } = {}) {
  const card = $("db-snapshots");
  if (!card) return;
  card.textContent = "";

  if (detail) {
    card.append(manageRow("The copies on this machine could not be read",
                          { sub: detail }));
    return;
  }
  if (!backups.length) {
    // The card STAYS EMPTY-BUT-PRESENT so the sentence explaining what a
    // snapshot is has somewhere to live before there is one to restore.
    card.append(manageRow("No copy of this database is on this machine yet.", {
      sub: "The engine takes one before it upgrades or resets. A copy here is the fast way back after a change goes wrong -- it does not survive losing this disk, which is what a Drive backup is for.",
    }));
    return;
  }

  for (const snapshot of backups) {
    card.append(manageRow(snapshotLabel(snapshot), {
      // `financeDateTime` and `fmtMegabytes` despite their names: they are the
      // panel's one instant and size formatters, so this screen cannot invent
      // a second format for either.
      sub: financeDateTime(snapshot.taken_at, "Time not recorded"),
      figure: fmtMegabytes(snapshot.bytes || 0),
      lead: "material-history",
      onClick: () => openRestoreDialog(snapshot),
    }));
  }
}

function restoreDialogIsOpen() {
  const veil = $("restore-veil");
  return Boolean(veil) && !veil.classList.contains("hidden");
}

/** Keep Tab inside the dialog while it is open. */
function trapRestoreFocus(event) {
  if (event.key !== "Tab" || !restoreDialogIsOpen()) return;
  const stops = $("restore-dialog").querySelectorAll("button:not(:disabled)");
  if (!stops.length) return;
  const first = stops[0];
  const last = stops[stops.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

/**
 * Ask, naming the copy.
 *
 * "Are you sure?" is a question nobody can answer about a control that
 * replaces a live warehouse. The moment, the event and the size are all in the
 * question, and so is the thing people get wrong about a restore: it is not a
 * merge. Everything collected since that copy was taken is not in it.
 */
/**
 * Ask the engine whether this copy is sound, and say so before he commits.
 *
 * THE REPLY IS CHECKED AGAINST WHAT WAS ASKED. An engine that predates the
 * `backup_path` field ignores it and answers about the LIVE warehouse -- a
 * verdict that reads as reassurance about the wrong file. `checked` is echoed
 * back so this side can tell understanding from politeness, which a version
 * gate could not: the field is not a contract change and the engine version
 * does not move for it.
 */
async function checkTheCopy(snapshot) {
  const line = $("restore-check");
  if (!line) return;
  // The confirm button waits. Pressing Restore while the verdict is still
  // coming would be deciding without the answer this line exists to give.
  const confirm = $("restore-confirm");
  confirm.disabled = true;
  out("restore-check", "Checking this copy…", "muted");
  try {
    // Bounded by `integrityScan`, which is what this route has always been
    // bounded by: the scan is O(file size) and reads every page.
    const verdict = await post("/api/storage/integrity",
                               { backup_path: snapshot.path });
    if (pendingRestore !== snapshot) return;      // he moved on
    if (verdict.checked !== snapshot.path) {
      // THE RESTORE IS STILL OFFERED, and a guard caught this being wrong: the
      // first draft returned here without re-enabling, so an owner whose engine
      // predates the field could not restore at all -- a regression against the
      // control that shipped in #819, introduced by the check meant to help it.
      // The check failing to RUN says nothing about the copy.
      confirm.disabled = false;
      out("restore-check",
          "This engine is too old to check a copy, so nothing here has been "
          + "verified. The restore still works.", "muted");
      return;
    }
    if (!verdict.ok) {
      out("restore-check", esc(
      `This copy does not pass a health check (${verdict.status}): ${verdict.detail} Restoring it would replace a working database with a broken one.`), "err");
      // AND THE BUTTON STAYS DISABLED. `storage.restore` refuses an unhealthy
      // backup anyway, so pressing it could only produce a refusal -- and a
      // button that cannot work is worse than no button.
      return;
    }
    confirm.disabled = false;
    out("restore-check", esc(rowVerdict(verdict)), "ok");
  } catch (error) {
    if (pendingRestore !== snapshot) return;
    confirm.disabled = false;
    // NOT A REFUSAL OF THE RESTORE. The check failing says nothing about the
    // copy, so the choice stays his -- with the plain fact that it is unchecked.
    // `muted` AND NOT `warn`: `.warn` exists only as `.card.warn`, so a bare
    // span carrying it is styled as ordinary text -- a caution that does not
    // look like one. The caution is in the words instead.
    out("restore-check", esc(
    `This copy could not be checked: ${(error && error.message) || "the engine did not answer"}. Restoring it is still possible, unverified.`), "muted");
  }
}

/**
 * What the counts mean, without pretending to know what he wants.
 *
 * A count on its own says nothing: 17,274 rows is a healthy copy beside 17,300
 * live and a catastrophe beside 400,000. So both are shown and the comparison
 * is left to the person making the decision. The one judgement made here is
 * that a copy with NO rows where the live warehouse has some is worth naming --
 * `quick_check` passes on a database that is intact and empty, and that is the
 * disaster this check exists for.
 */
function rowVerdict(verdict) {
  const rows = verdict.rows || {};
  const live = verdict.live_rows || {};
  const biggest = Object.keys(live)
    .sort((a, b) => (live[b] || 0) - (live[a] || 0))[0];
  if (!biggest) {
    // NOT SILENTLY "it passes". The comparison is the whole point of the
    // counts, and an empty live side means it could not be made -- the engine
    // answers with no counts rather than a 500 when SQLite cannot open a file,
    // and the Database page behind this dialog carries that file's own verdict.
    // Saying only that this copy passes, in the one place the empty-copy
    // warning would appear, is how that warning disappears without a word.
    return "This copy opens and passes its checks. The database in use now "
      + "could not be counted, so there is nothing here to compare it against.";
  }
  const inCopy = rows[biggest];
  const inLive = live[biggest];
  if (inCopy === 0 && inLive > 0) {
    return `This copy opens, but ${biggest} is EMPTY in it and holds ${inLive.toLocaleString()} rows now. Restoring it would lose them.`;
  }
  const unreadable = Object.keys(rows).filter((t) => rows[t] === -1);
  if (unreadable.length) {
    return `This copy opens, but ${unreadable.length} table(s) could not be read: ${unreadable.slice(0, 3).join(", ")}.`;
  }
  return `Checked: it opens, passes its checks, and holds ${(inCopy || 0).toLocaleString()} rows in ${biggest} against ${(inLive || 0).toLocaleString()} now.`;
}
function openRestoreDialog(snapshot) {
  const veil = $("restore-veil");
  if (!veil) return;
  pendingRestore = snapshot;
  restoreReturnFocus = document.activeElement;
  $("restore-dialog-copy").textContent =
    `${snapshotLabel(snapshot)} — ${financeDateTime(snapshot.taken_at, "time not recorded")}, ${fmtMegabytes(snapshot.bytes || 0)}. `
    + "The database in use now is moved aside under a name that says what it is, not deleted, and this copy takes its place. Anything collected since this copy was taken is not in it.";
  veil.classList.remove("hidden");
  $("restore-dialog").focus({ preventScroll: true });
  // EVERY TIME IT OPENS, not once per session: the answer is about a file on
  // a disk that another process may have touched since.
  checkTheCopy(snapshot);
}

function closeRestoreDialog({ restoreFocus = true } = {}) {
  const veil = $("restore-veil");
  if (!veil || veil.classList.contains("hidden")) return;
  veil.classList.add("hidden");
  pendingRestore = null;
  // CLEARED, or the next copy opens under the previous one's verdict -- which
  // is the failure this whole check exists to prevent, wearing a friendlier
  // face.
  out("restore-check", "", "muted");
  $("restore-confirm").disabled = false;
  if (restoreFocus && restoreReturnFocus && restoreReturnFocus.isConnected) {
    restoreReturnFocus.focus({ preventScroll: true });
  }
  restoreReturnFocus = null;
}

async function restoreSnapshot() {
  const snapshot = pendingRestore;
  if (!snapshot) return;
  const confirm = $("restore-confirm");
  const cancel = $("restore-cancel");
  confirm.disabled = true;
  cancel.disabled = true;
  confirm.textContent = "Restoring…";
  try {
    // THE PATH THE ENGINE OFFERED, never one this side composed. `restore`
    // refuses any path outside what `list_backups` returned, and this sends
    // back exactly what that same listing gave -- so the offer and the rule
    // cannot drift apart.
    //
    // Bounded by `restoreCopy` rather than the generic 5,000 ms: the engine
    // health-checks the copy, copies it, health-checks it again and compares
    // both files before switching -- measured at about 113 s on his warehouse.
    await post("/api/storage/restore", { backup_path: snapshot.path });
    closeRestoreDialog({ restoreFocus: false });
    // The page, not just the list: a restore changes the size, the schema
    // version and the health verdict as well as which copies are on disk.
    await loadDatabase();
    out("db-msg", esc(
      `${snapshotLabel(snapshot)} is live. The database that was in use has been moved aside, not deleted.`), "ok");
  } catch (error) {
    // THE DIALOG STAYS OPEN, showing what went wrong. Closing it would leave
    // somebody who pressed a destructive button with no idea whether it
    // happened -- and the engine's own refusals are the useful half here: a
    // failed health check, too little free space, a file that moved.
    //
    // ONE FULL STOP AND ONE "NOTHING CHANGED" (#2035). The engine's refusals end in
    // their own full stop, and most say themselves that nothing was changed; this added
    // a second of each: "... Nothing was changed.. Nothing has been changed."
    const said = ((error && error.message) || "the engine did not answer").trim();
    $("restore-dialog-copy").textContent = `The restore did not happen: ${said}`
      + (/[.!?]$/.test(said) ? "" : ".")
      + (/nothing (?:was|has been) changed/i.test(said) ? "" : " Nothing has been changed.");
  } finally {
    confirm.disabled = false;
    cancel.disabled = false;
    confirm.textContent = "Restore this copy";
  }
}
//: HOW MANY JOBS THE PAGE SHOWS. His warehouse held 163 the day he asked for this page,
//: so 200 shows every one of them today. One more is ASKED for, so the page can say
//: "older jobs are not listed" only when one exists -- at exactly 200 that was false.
const JOBS_LIMIT = 200;

//: WHAT AN UNFINISHED LOG READ LOOKS LIKE. Named because two places must agree on it:
//: `openJobLog` writes it, and a redraw must not mistake it for a log worth keeping.
const LOG_PLACEHOLDER = "Reading…";

/**
 * The Jobs page (#1542): every job this warehouse has run, newest first, live.
 *
 * HIS REQUEST OF 2026-09-07, redesigned through design-the-experience and confirmed by
 * him on 2026-10-09 (the design, its review rounds and his choices are on #1542).
 *
 * WHAT IT HOLDS, AND WHY IN ONE PLACE. Two reads feed it -- its own history and the
 * panel's one tick -- and a row takes, field by field, the answer ISSUED later
 * (`seq`), so a slow history answer never draws a finished job as running and a tick
 * never overwrites a newer history. Rows are updated IN PLACE, keyed by `job_ref`: an
 * open menu, the filter, focus, scroll and a text selection survive every read, and
 * while a menu, the filter or a question is open nothing is redrawn at all (`held`).
 */
const jobsPage = {
  order: [],               // job_refs, newest first, as the history answered
  jobs: new Map(),         // job_ref -> {job, seq}
  rows: new Map(),         // job_ref -> the row element
  loaded: false,
  bounded: false,
  readAt: null,            // when the last read that drew the list answered
  failure: null,           // {from: "history"|"tick", http: bool, message}
  term: "",
  statuses: new Set(),     // the filter he saved
  kept: new Set(),         // rows he acted on, shown until his next search or filter
  pressing: new Map(),     // job_ref -> control in flight
  notes: new Map(),        // job_ref -> a refusal or failure sentence for that row
  openLogs: new Set(),
  logs: new Map(),         // job_ref -> log text, so a redraw never re-reads it
  menuFor: null,           // job_ref whose ⋮ menu is open
  held: false,             // a redraw waits until the menu, filter or question closes
  starting: false,         // Start engine pressed from this page, still in flight
};

const jobsRowInputs = new WeakMap();  // row -> what it was last filled from (renderJobs)
let jobsReadOrder = 0;     // one counter for both reads: later-issued wins, per row
let jobsReadSeq = 0;       // the latest history read issued; only it may draw

function jobsAnnounce(text) {
  announceIn($("jobs-announce"), text);
}

/** Speak `text` through a polite status node. Jobs and Activity each own one, in their
 *  own view, and a hidden view speaks nowhere: on Data, Sources, Schedules, Settings or
 *  Engine a job's end is not announced at all (one announcer outside the views is
 *  #1074's question). */
function announceIn(node, text) {
  node.textContent = "";
  // A fresh text node each time, so the same sentence twice is still spoken twice. Every
  // sentence lands: jobs that change in one read each say so. A caller that holds one
  // sentence at a time cancels its own pending one with the timer this returns.
  return setTimeout(() => { node.textContent = text; }, 30);
}

function jobsHolding() {
  return Boolean(jobsPage.menuFor) || !$("jobs-filter").classList.contains("hidden")
    || confirmIsOpen();
}

/** Take one read's jobs into the page, per row, where this read is the newer one. A
 *  status a row already had and no longer has is announced once. */
function jobsTake(jobs, seq, { history = false } = {}) {
  const changed = [];
  for (const job of jobs || []) {
    if (!job || !job.job_ref) continue;
    const held = jobsPage.jobs.get(job.job_ref);
    if (held && held.seq > seq) continue;
    if (held && held.job.status !== job.status) {
      if (jobsPage.loaded) changed.push(job);
      // A NOTE ABOUT A PRESS DESCRIBES THE STATUS IT WAS PRESSED IN. A press with no
      // answer may still have reached the engine; once the job moves, the note is stale.
      jobsPage.notes.delete(job.job_ref);
    }
    jobsPage.jobs.set(job.job_ref, { job, seq });
  }
  if (history) {
    jobsPage.order = (jobs || []).filter((job) => job && job.job_ref).map((job) => job.job_ref);
    for (const ref of [...jobsPage.jobs.keys()]) {
      if (!jobsPage.order.includes(ref)) jobsPage.jobs.delete(ref);
    }
  }
  for (const job of changed) {
    jobsAnnounce(statusChangeLine(job, state.sources));
  }
}

/**
 * The page's own read: the newest JOBS_LIMIT jobs, plus one to know whether more exist.
 *
 * Numbered, and only the latest one issued may draw: two can be in flight at once
 * (entry and a change in the active set, or a press and one), and an older answer
 * landing last would draw a finished job as still running.
 */
async function loadJobs() {
  const seq = ++jobsReadSeq;
  const order = ++jobsReadOrder;
  if (!jobsPage.loaded) renderJobs();
  let payload;
  try {
    payload = await api(`/api/jobs?limit=${JOBS_LIMIT + 1}`);
  } catch (error) {
    if (seq !== jobsReadSeq) return;
    jobsFailed("history", error);
    return;
  }
  if (seq !== jobsReadSeq) return;
  await sourcesForJobNames();
  if (seq !== jobsReadSeq) return;
  const jobs = payload.jobs || [];
  jobsPage.bounded = jobs.length > JOBS_LIMIT;
  jobsTake(jobs.slice(0, JOBS_LIMIT), order, { history: true });
  jobsPage.loaded = true;
  jobsPage.readAt = new Date().toISOString();
  // AN ANSWER IS AN ANSWER: the engine replied, so whichever read last failed -- the
  // history's own or the tick's -- no longer describes it. "Try again" reads the history,
  // and it would otherwise leave a tick's "did not answer" up for up to 30 s.
  jobsPage.failure = null;
  renderJobs();
}

/** The tick answered (`pollJobOnce`), on any page: rows of the jobs it carries take its
 *  answer where it is the newer one. Drawn only while the page is on screen. */
function jobsTick(jobs, order) {
  if (!jobsPage.loaded) return;
  jobsTake(jobs, order);
  if (jobsPage.failure && jobsPage.failure.from === "tick") jobsPage.failure = null;
  if (currentViewName() === "jobs") renderJobs();
}

/** A read failed. An HTTP answer is the engine speaking (`kind: "http"`, backend.js);
 *  anything else is no answer, and "not running" is said only once the probe agrees. */
function jobsFailed(from, error) {
  const http = Boolean(error && error.kind === "http");
  // A FAILED START STAYS SAID until something answers, or a restart ends: that press has
  // cleared the card those words point at (`wireRuntimeRepair`). The reads that follow it
  // fail too, with the engine still down, and each would otherwise put "Start the engine"
  // back over "The engine did not start" within a tick (#1608's second gate pass).
  const startFailed = Boolean(error && error.startFailed)
    || Boolean(!http && jobsPage.failure && jobsPage.failure.startFailed);
  jobsPage.failure = { from, http, message: (error && error.message) || "no answer",
    startFailed };
  if (currentViewName() === "jobs") renderJobs();
}

function jobsLive() {
  return [...jobsPage.jobs.values()].some(({ job }) => !isSettled(job)
    && ["queued", "preparing", "running", "resuming", "pausing", "cancelling"].includes(job.status));
}

/** The rows to draw: in the history's order, narrowed by his search and filter, and
 *  every row he acted on since his last change of either. */
function jobsShown() {
  const all = jobsPage.order.map((ref) => jobsPage.jobs.get(ref)?.job).filter(Boolean);
  const narrowed = (job) => (!jobsPage.statuses.size || jobsPage.statuses.has(job.status))
    && jobMatches(job, jobsPage.term, state.sources);
  const shown = all.filter((job) => jobsPage.kept.has(job.job_ref) || narrowed(job));
  const kept = shown.filter((job) => !narrowed(job)).length;
  return { all, shown, kept };
}

function renderJobs() {
  if (jobsHolding()) { jobsPage.held = true; return; }
  jobsPage.held = false;
  const list = $("jobs-list");
  const stateBox = $("jobs-state");
  const fmt = (value, mode) => window.ScrapeXTime.format(value, mode);
  const failure = jobsPage.failure;
  const down = failure && !failure.http;

  if (!jobsPage.loaded) {
    if (failure) {
      jobsState(stateBox, failure, false);
      $("jobs-count").textContent = "";
      list.classList.add("hidden");
      return;
    }
    jobsState(stateBox, null);
    $("jobs-count").textContent = "Loading jobs…";
    drawListSkeleton(list);
    return;
  }

  const { all, shown, kept } = jobsShown();
  const live = !failure && jobsLive();
  $("jobs-count").textContent = jobsCountLine({ shown: shown.length, total: all.length, live,
    seconds: POLL_MS / 1000, readAt: jobsPage.readAt, bounded: jobsPage.bounded, kept }, fmt);
  jobsState(stateBox, failure, true, !all.length ? "jobs" : !shown.length ? "results" : "");
  // A row no longer shown leaves the DOM before any empty state returns, or a hidden
  // list would still hold it.
  const wanted = shown.map((job) => job.job_ref);
  for (const [ref, row] of jobsPage.rows) {
    if (!wanted.includes(ref)) { row.remove(); jobsPage.rows.delete(ref); }
  }

  if (!shown.length) {
    list.classList.add("hidden");
    return;
  }
  list.classList.remove("hidden");
  list.querySelectorAll(".job-skeleton").forEach((one) => one.remove());
  let before = null;
  // The zone a row's times were drawn in is one of its inputs: a change of zone redraws it.
  const zoneNow = window.ScrapeXTime.zone();
  for (const job of shown) {
    let row = jobsPage.rows.get(job.job_ref);
    if (!row) { row = buildJobRow(job.job_ref); jobsPage.rows.set(job.job_ref, row); }
    // FILLED ONLY WHEN SOMETHING IT DRAWS CHANGED. A tick carries the few live jobs; refilling
    // all 200 rows on each one was a 0.5-1 s long task every 1.5 s (#1608's gate). These
    // are every input fillJobRow reads, compared by identity: a read hands over new job
    // objects only for the jobs it carries.
    const ref = job.job_ref;
    const inputs = [job, down, jobsPage.pressing.get(ref), jobsPage.notes.get(ref),
      jobsPage.openLogs.has(ref), jobsPage.logs.get(ref), state.sources, zoneNow];
    const drawn = jobsRowInputs.get(row);
    if (!drawn || inputs.some((value, i) => value !== drawn[i])) {
      fillJobRow(row, job, { down });
      jobsRowInputs.set(row, inputs);
    }
    // MOVED ONLY WHEN OUT OF PLACE: moving a node blurs whatever inside it had focus.
    const expected = before ? before.nextElementSibling : list.firstElementChild;
    if (expected !== row) list.insertBefore(row, expected);
    before = row;
  }
}

/** Four skeleton rows while a list's first read is out (DataGrid.tsx@86c813ec:29-32): the
 *  Jobs page's and the Schedules page's. */
function drawListSkeleton(list) {
  list.classList.remove("hidden");
  list.replaceChildren(...Array.from({ length: 4 }, () => {
    const one = document.createElement("div");
    one.className = "job-skeleton";
    one.append(document.createElement("div"), document.createElement("div"));
    one.querySelectorAll("div").forEach((bar) => bar.classList.add("skeleton"));
    return one;
  }));
}

function jobsBanner(failure, listShown) {
  const box = document.createElement("div");
  const title = document.createElement("strong");
  title.className = "text-sm";
  const copy = document.createElement("p");
  copy.className = "text-xs muted";
  const read = jobsPage.readAt ? window.ScrapeXTime.format(jobsPage.readAt, "time") : "";
  let action = null;
  if (failure.http) {
    box.className = listShown ? "banner" : "banner danger";
    title.textContent = listShown ? "Unable to refresh data" : "Unable to read jobs";
    copy.textContent = listShown
      ? `Showing the jobs as read at ${read}. The engine answered: ${failure.message}`
      : failure.message;
    if (!listShown) action = ["Try again", () => loadJobs()];
  } else if (restartRunning) {
    // NO START WHILE A RESTART RUNS (#1517, from #1810's review): its own successor is being
    // launched, and a Start beside it is a second engine. Said in the restart's own
    // words, and sent to the Engine page, where its outcome is written.
    box.className = "banner";
    title.textContent = RESTART_UNDER_WAY;
    copy.textContent = (listShown ? `Showing the jobs as read at ${read}. ` : "")
      + RESTART_SEE_THE_ENGINE_PAGE;
    action = ["Open Engine", () => openEngineDetail(SCRAPEX_ENGINE.id)];
  } else if (!state.engineUp) {
    box.className = "banner";
    title.textContent = listShown ? "Engine stopped answering" : "Engine not running";
    const shown = listShown ? `Showing the jobs as read at ${read}. ` : "";
    if (failure.startFailed) {
      // The reason is drawn where the engine is started from, the Run page: send him
      // there rather than copying another page's sentence into this one.
      copy.textContent = `${shown}The engine did not start. Open Run to see why.`;
      action = ["Open Run", () => showView("run")];
    } else {
      copy.textContent = listShown
        ? `${shown}Their controls return when the engine answers. Start the engine to `
          + "read them again."
        : "Start the engine to read jobs.";
      action = [jobsPage.starting ? "Starting…" : "Start engine", async () => {
        if (jobsPage.starting) return;
        jobsPage.starting = true;
        renderJobs();
        try { await startEngineFromPanel(); } finally { jobsPage.starting = false; }
        if (!state.engineUp) jobsFailed(failure.from, { startFailed: true });
        else { jobsPage.failure = null; loadJobs(); pollJob({ fresh: true }); }
      }, jobsPage.starting];
    }
  } else {
    // NO ANSWER, BUT THE ENGINE IS UP: a timeout or a dropped connection, not a stopped
    // engine -- so no Start button for an engine that is running.
    box.className = "banner";
    title.textContent = "The engine did not answer";
    copy.textContent = listShown
      ? `Showing the jobs as read at ${read}. Try again in a moment.`
      : "Try again in a moment.";
    action = ["Try again", () => loadJobs()];
  }
  box.setAttribute("role", "alert");
  box.append(title, copy);
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost";
    button.textContent = action[0];
    if (action[2]) button.setAttribute("aria-disabled", "true");
    button.addEventListener("click", action[1]);
    box.append(button);
  }
  return box;
}

/**
 * What #jobs-state shows: a failure's banner, and an empty state -- "No jobs yet" for a
 * warehouse with none (`empty` "jobs"), "No results found" when his search or filter
 * emptied the list (`empty` "results"). REDRAWN ONLY WHEN THAT CHANGES: the banner is
 * role="alert", so a fresh node on every 1.5 s tick was announced again each time and
 * took the focus off its own button.
 */
function jobsState(box, failure, listShown = false, empty = "") {
  // The zone too: the banner says when the list was read, in the zone he reads it in.
  // And the narrowing, which "No results found" names.
  const narrowed = empty === "results"
    ? noResultsLine({ term: jobsPage.term, statuses: jobsPage.statuses.size }) : "";
  const drawn = JSON.stringify([failure, listShown, empty, narrowed, state.engineUp,
    restartRunning, jobsPage.readAt, jobsPage.starting, window.ScrapeXTime.zone()]);
  if (box.dataset.drawn === drawn) return;
  box.dataset.drawn = drawn;
  // A REDRAW HE CAUSED -- Start engine becoming Starting… -- replaces the button he
  // pressed; focus goes to the new banner's button rather than to <body>.
  const hadFocus = box.contains(document.activeElement);
  const parts = failure ? [jobsBanner(failure, listShown)] : [];
  if (empty) {
    const [title, line, label, act] = empty === "results"
      ? ["No results found", narrowed, "Reset filter",
        () => jobsSetNarrowing({ term: "", statuses: new Set() })]
      : ["No jobs yet", "Start one from the Run screen.", "Open Run", () => showView("run")];
    const card = document.createElement("div");
    card.className = "card empty";
    const head = document.createElement("p");
    head.className = "text-sm";
    head.textContent = title;
    const copy = document.createElement("p");
    copy.className = "text-xs";
    copy.textContent = line;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost";
    button.textContent = label;
    button.addEventListener("click", act);
    card.append(head, copy, button);
    parts.push(card);
  }
  box.replaceChildren(...parts);
  if (hadFocus) box.querySelector("button")?.focus();
}

/** His search or filter changed: the rows he acted on stop being kept, and the result
 *  is announced once. */
function jobsSetNarrowing({ term = jobsPage.term, statuses = jobsPage.statuses } = {}) {
  jobsPage.term = term;
  jobsPage.statuses = statuses;
  jobsPage.kept.clear();
  if ($("jobs-search").value !== term) $("jobs-search").value = term;
  const count = statuses.size;
  $("jobs-status-label").textContent = count ? `Status: ${count}` : "Status";
  $("jobs-status").classList.toggle("dashed", !count);
  renderJobs();
  const { all, shown } = jobsShown();
  jobsAnnounce(shown.length === all.length ? jobsNoun(all.length)
    : `${shown.length.toLocaleString()} of ${jobsNoun(all.length)}`);
}

// ---- one row ---------------------------------------------------------------------

/** Which sources a job ran over, as the panel names a job: the panel's one source
 *  identity (sourceIdentity, components.css:814-931) for the source it leads with, its own
 *  keys in the footer, and "and N others" above it. The Jobs row and Activity's ended job
 *  both draw it (#1074), wrapped by his choice D, which Jobs, Schedules and Activity take. */
function fillJobIdentity(box, job, sources) {
  const lead = jobLead(job);
  const source = sourceOf(lead, sources);
  // A key Sources does not list stands as its own name.
  box.innerHTML = sourceIdentity(source || { source_key: lead }, false, null, "Row",
    { wrap: true });
  // THE JOB'S OWN KEYS, for every job (#1624): the footer would name the matched Sources
  // entry, a dataset key where `sourceOf` matched a `site_key`.
  box.querySelector(".source-identity-key").textContent = (job.source_keys || []).join(", ");
  const more = othersLine(job);
  if (more) {
    const others = document.createElement("span");
    others.className = "job-more text-xs muted";
    others.textContent = more;
    box.querySelector(".source-identity-footer").before(others);
  }
}

/** A job's status as the Jobs row draws it: the engine's word with its glyph and tone,
 *  then its kind. Activity draws an ended job from the same nodes (#1074), so one job
 *  never reads two ways on two screens. */
function jobStatusNodes(job) {
  const look = statusLook(job.status);
  const status = document.createElement("span");
  status.className = `job-status job-tone-${look.tone}`;
  status.append(jobsSvg(look.glyph), document.createTextNode(look.word));
  const sep = document.createElement("span");
  sep.className = "muted";
  sep.textContent = " ·";
  const lead = document.createElement("span");
  lead.append(status, sep);
  const kind = document.createElement("span");
  kind.className = "muted";
  kind.textContent = jobLabel({ job_kind: job.job_kind });
  return [lead, kind];
}

function jobsSvg(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "sx-icon sm");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", iconHref(id));
  svg.append(use);
  return svg;
}

function jobsPart(row, part) {
  return row.querySelector(`[data-part="${part}"]`);
}

/** The row's fixed frame, built once per job. DOM order is the reading order
 *  (table.mdx@86c813ec:193, 201): identity, status line, the one action, ⋮ and its
 *  menu, then the detail lines. CSS alone puts ⋮ in the corner (his choice A). */
function buildJobRow(ref) {
  const row = document.createElement("div");
  row.className = "job-row";
  row.dataset.job = ref;
  row.innerHTML = `
    <span class="job-identity" data-part="identity"></span>
    <div class="job-line job-status-line text-xs" data-part="statusline"></div>
    <span class="job-primary" data-part="primary"><button type="button" class="ghost"></button></span>
    <span class="job-kebab">
      <button type="button" class="ghost icon-button" aria-haspopup="menu" aria-expanded="false"
              data-part="kebab">${icon("material-more-vert", "sm")}</button>
      <div class="account-menu job-menu hidden" role="menu" data-part="menu"></div>
    </span>
    <p class="job-line text-xs muted" data-part="time"></p>
    <div class="job-barline hidden" data-part="barline">
      <div class="job-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100"><span></span></div>
      <span class="text-xs muted" data-part="progress"></span>
    </div>
    <p class="job-full text-xs muted hidden" data-part="note"></p>
    <div class="job-full text-xs hidden" data-part="failure">
      <span class="err job-clamp" data-part="error"></span>
      <button type="button" class="link text-xs" aria-expanded="false" data-part="logtoggle">View log</button>
    </div>
    <pre class="job-log text-xs job-full hidden" data-part="log"></pre>
    <div class="job-full text-xs hidden" data-part="logclose">
      <button type="button" class="link text-xs" aria-expanded="true">Hide log</button>
    </div>
    <p class="job-full text-xs err hidden" role="alert" data-part="refusal"></p>`;
  const job = () => jobsPage.jobs.get(ref)?.job;
  jobsPart(row, "primary").firstElementChild.addEventListener("click", (event) => {
    const button = event.currentTarget;
    if (button.getAttribute("aria-disabled") === "true") return;
    pressJobControl(job(), button.dataset.control, button);
  });
  const kebab = jobsPart(row, "kebab");
  kebab.addEventListener("click", () => {
    if (kebab.getAttribute("aria-disabled") === "true") return;
    if (jobsPage.menuFor === ref) jobsCloseMenu(true); else jobsOpenMenu(ref, 0);
  });
  kebab.addEventListener("keydown", (event) => {
    if (kebab.getAttribute("aria-disabled") === "true") return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      jobsOpenMenu(ref, event.key === "ArrowUp" ? -1 : 0);
    }
  });
  jobsPart(row, "menu").addEventListener("keydown", (event) => jobsMenuKeys(event, ref));
  const toggle = jobsPart(row, "logtoggle");
  toggle.addEventListener("click", () => {
    // aria-disabled while the engine is down: it can take focus, and must not act.
    if (toggle.getAttribute("aria-disabled") === "true") return;
    jobsToggleLog(ref);
  });
  jobsPart(row, "logclose").firstElementChild.addEventListener("click", () => jobsToggleLog(ref));
  return row;
}

/** A row's text is written only when it changed: a read rewriting the same words would
 *  clear a selection he made in them, and copying a failure is what he opens it for. */
function jobsText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

function fillJobRow(row, job, { down = false } = {}) {
  const ref = job.job_ref;
  const sources = state.sources;
  // IDENTITY: the panel's one source identity (sourceIdentity, components.css:814-931).
  // Several sources name the one it leads with and count the rest.
  const identity = jobsPart(row, "identity");
  const lead = jobLead(job);
  const source = sourceOf(lead, sources);
  const drawnAs = JSON.stringify([lead, job.source_keys || [], source?.base_url,
    source?.source_name, source?.source_name_ar]);
  if (identity.dataset.drawn !== drawnAs) {
    identity.dataset.drawn = drawnAs;
    // WRAPPED (his choice D, as Schedules is): the domain and the keys tell one row from
    // another.
    fillJobIdentity(identity, job, sources);
  }

  // STATUS: the engine's word, its glyph and tone; then the kind.
  const line = jobsPart(row, "statusline");
  if (line.dataset.drawn !== `${job.status} ${job.job_kind}`) {
    line.dataset.drawn = `${job.status} ${job.job_kind}`;
    line.replaceChildren(...jobStatusNodes(job));
  }

  // THE ONE ACTION, AND ITS STATE IN FLIGHT: aria-disabled, so focus stays on it.
  const label = jobLabel(job, sources);
  const when = timeLine(job, (v, m) => window.ScrapeXTime.format(v, m));
  const named = `${label}, ${when}`;
  const control = primaryControl(job);
  const pressing = jobsPage.pressing.get(ref);
  const primary = jobsPart(row, "primary");
  const button = primary.firstElementChild;
  primary.classList.toggle("hidden", !control && !pressing);
  // A JOB THAT ENDS UNDER HIS FOCUS: the action he was on is hidden, and a hidden element
  // drops focus to <body>. It goes to the row's ⋮, as after a press that changed the verb.
  if (primary.classList.contains("hidden") && primary.contains(document.activeElement)) {
    jobsPart(row, "kebab").focus();
  }
  const verb = pressing || control;
  if (verb) {
    const word = verb[0].toUpperCase() + verb.slice(1);
    const busy = Boolean(pressing);
    button.dataset.control = verb;
    button.textContent = busy ? `${word === "Pause" ? "Pausing" : word === "Resume" ? "Resuming" : "Cancelling"}…` : word;
    button.setAttribute("aria-label", `${button.textContent} ${named}`);
    if (busy || down) button.setAttribute("aria-disabled", "true");
    else button.removeAttribute("aria-disabled");
    if (busy) button.setAttribute("aria-busy", "true"); else button.removeAttribute("aria-busy");
  }
  const kebab = jobsPart(row, "kebab");
  kebab.setAttribute("aria-label", `More actions for ${named}`);
  if (down) kebab.setAttribute("aria-disabled", "true"); else kebab.removeAttribute("aria-disabled");
  jobsPart(row, "menu").setAttribute("aria-label", `Actions for ${named}`);

  jobsText(jobsPart(row, "time"), when);

  const fraction = progressFraction(job);
  const barline = jobsPart(row, "barline");
  barline.classList.toggle("hidden", fraction === null);
  if (fraction !== null) {
    const bar = barline.querySelector(".job-bar");
    bar.setAttribute("aria-valuenow", String(Math.round(fraction * 100)));
    bar.firstElementChild.style.width = `${Math.round(fraction * 100)}%`;
    jobsText(jobsPart(row, "progress"), progressLine(job));
  }
  const note = jobsPart(row, "note");
  const waiting = jobWaitingLine(job);
  jobsText(note, waiting);
  note.classList.toggle("hidden", !waiting);

  // THE FAILURE: two lines, then View log (his choice B). Its toggle opens the log here.
  const failure = jobsPart(row, "failure");
  failure.classList.toggle("hidden", !job.error_summary);
  const error = jobsPart(row, "error");
  jobsText(error, job.error_summary || "");
  // A SKIP'S REASON IS NOT AN ERROR (#1596): drawn muted, where a failure's is red.
  error.className = `${summaryClass(job.status)} job-clamp`;
  const open = jobsPage.openLogs.has(ref);
  const toggle = jobsPart(row, "logtoggle");
  toggle.textContent = open ? "Hide log" : "View log";
  toggle.setAttribute("aria-expanded", String(open));
  if (down) toggle.setAttribute("aria-disabled", "true"); else toggle.removeAttribute("aria-disabled");
  const log = jobsPart(row, "log");
  log.classList.toggle("hidden", !open);
  if (open) jobsText(log, jobsPage.logs.get(ref) || LOG_PLACEHOLDER);
  // A LOG OPENED FROM ⋮ ON A ROW WITH NO FAILURE HAS ITS OWN WAY BACK.
  jobsPart(row, "logclose").classList.toggle("hidden", !(open && !job.error_summary));
  const said = jobsPage.notes.get(ref) || "";
  const refusal = jobsPart(row, "refusal");
  jobsText(refusal, said);
  refusal.classList.toggle("hidden", !said);
}

// ---- the row's menu, the WAI-ARIA APG menu button ---------------------------------

function jobsOpenMenu(ref, at) {
  if (jobsPage.menuFor && jobsPage.menuFor !== ref) jobsCloseMenu(false);
  const row = jobsPage.rows.get(ref);
  const job = jobsPage.jobs.get(ref)?.job;
  if (!row || !job) return;
  const menu = jobsPart(row, "menu");
  const items = menuControls(job).map((control) => {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "account-menu-item" + (control === "cancel" ? " is-destructive" : "");
    item.setAttribute("role", "menuitem");
    item.tabIndex = -1;
    const open = jobsPage.openLogs.has(ref);
    item.append(jobsSvg(control === "cancel" ? "material-block" : "material-description"),
      document.createTextNode(control === "cancel" ? "Cancel job…"
        : open ? "Hide log" : "View log"));
    item.addEventListener("click", () => {
      jobsCloseMenu(true);
      if (control === "cancel") pressJobControl(job, "cancel", jobsPart(row, "kebab"));
      else jobsToggleLog(ref);
    });
    return item;
  });
  menu.replaceChildren(...items);
  menu.classList.remove("hidden");
  jobsPart(row, "kebab").setAttribute("aria-expanded", "true");
  jobsPage.menuFor = ref;
  items[at < 0 ? items.length - 1 : 0]?.focus();
}

function jobsCloseMenu(returnFocus) {
  const ref = jobsPage.menuFor;
  if (!ref) return;
  jobsPage.menuFor = null;
  const row = jobsPage.rows.get(ref);
  if (row) {
    jobsPart(row, "menu").classList.add("hidden");
    const kebab = jobsPart(row, "kebab");
    kebab.setAttribute("aria-expanded", "false");
    if (returnFocus) kebab.focus();
  }
  if (jobsPage.held) renderJobs();
}

function jobsMenuKeys(event, ref) {
  const row = jobsPage.rows.get(ref);
  const items = [...jobsPart(row, "menu").querySelectorAll('[role="menuitem"]')];
  const at = items.indexOf(document.activeElement);
  const go = (i) => { event.preventDefault(); items[(i + items.length) % items.length].focus(); };
  if (event.key === "ArrowDown") go(at + 1);
  else if (event.key === "ArrowUp") go(at - 1);
  else if (event.key === "Home") go(0);
  else if (event.key === "End") go(items.length - 1);
  else if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); jobsCloseMenu(true); }
  else if (event.key === "Tab") jobsCloseMenu(false);
}

// ---- the status filter, FilterPopover (FilterPopover.tsx@86c813ec:180-295) ---------

function jobsOpenFilter() {
  const options = filterOptions(jobsPage.order.map((ref) => jobsPage.jobs.get(ref)?.job)
    .filter(Boolean), jobsPage.statuses);
  const box = $("jobs-filter-options");
  box.replaceChildren(...options.map((status) => {
    const label = document.createElement("label");
    label.className = "text-sm";
    const check = document.createElement("input");
    check.type = "checkbox";
    check.value = status;
    check.checked = jobsPage.statuses.has(status);
    label.append(check, document.createTextNode(statusLook(status).word));
    return label;
  }));
  $("jobs-filter").classList.remove("hidden");
  $("jobs-status").setAttribute("aria-expanded", "true");
  (box.querySelector("input") || $("jobs-filter-save")).focus();
}

/** Close the status filter. `apply` is Save (true), Clear ("clear") or neither (false).
 *  FOCUS RETURNS TO THE TRIGGER unless he moved it elsewhere himself (`refocus` false):
 *  Tab out of it, or another page, takes focus where he sent it. */
function jobsCloseFilter(apply, { refocus = true } = {}) {
  if ($("jobs-filter").classList.contains("hidden")) return;
  const picked = new Set([...$("jobs-filter-options").querySelectorAll("input:checked")]
    .map((one) => one.value));
  $("jobs-filter").classList.add("hidden");
  $("jobs-status").setAttribute("aria-expanded", "false");
  if (refocus) $("jobs-status").focus();
  if (apply) jobsSetNarrowing({ statuses: apply === "clear" ? new Set() : picked });
  else if (jobsPage.held) renderJobs();
}

function wireJobsPage() {
  $("jobs-search").addEventListener("input", (event) => {
    jobsSetNarrowing({ term: event.target.value });
  });
  $("jobs-status").addEventListener("click", () => {
    if ($("jobs-filter").classList.contains("hidden")) jobsOpenFilter(); else jobsCloseFilter(false);
  });
  $("jobs-filter-save").addEventListener("click", () => jobsCloseFilter(true));
  $("jobs-filter-clear").addEventListener("click", () => jobsCloseFilter("clear"));
  $("jobs-filter").addEventListener("keydown", (event) => {
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); jobsCloseFilter(false); }
  });
  // FOCUS LEAVING THE FILTER CLOSES IT, without applying, as Radix's non-modal Popover
  // (FilterPopover) and the row's own menu do on Tab: left open, it held every redraw
  // while his search announced a result the screen did not show (#1623's gate).
  $("jobs-filter").closest(".jobs-filter-anchor").addEventListener("focusout", (event) => {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      jobsCloseFilter(false, { refocus: false });
    }
  });
  // A press outside the open menu or filter closes it, without applying anything.
  document.addEventListener("pointerdown", (event) => {
    if (jobsPage.menuFor && !event.target.closest(".job-kebab")) jobsCloseMenu(false);
    if (!$("jobs-filter").classList.contains("hidden")
        && !event.target.closest(".jobs-filter-anchor")) jobsCloseFilter(false);
  });
}

// ---- the log ----------------------------------------------------------------------

function jobsToggleLog(ref) {
  const row = jobsPage.rows.get(ref);
  // READ EACH TIME IT OPENS, and forgotten when it closes: a log is the job's record
  // so far, and the line that explains a later failure is written after the first look.
  // A redraw while it is open never reads it again (fillJobRow keeps the text).
  jobsPage.logs.delete(ref);
  if (jobsPage.openLogs.has(ref)) jobsPage.openLogs.delete(ref);
  else {
    jobsPage.openLogs.add(ref);
    openJobLog(ref);
  }
  renderJobs();
  // Focus stays on the control he used, or comes to the row's toggle.
  if (row && !row.contains(document.activeElement)) {
    const job = jobsPage.jobs.get(ref)?.job;
    (job && job.error_summary ? jobsPart(row, "logtoggle")
      : jobsPage.openLogs.has(ref) ? jobsPart(row, "logclose").firstElementChild
        : jobsPart(row, "kebab"))?.focus();
  }
}

/**
 * One job's log, read when its row opens it and kept while it stays open.
 *
 * DRAWN AS TEXT, and that is not a shortcut: every line was written by a crawl of
 * somebody else's website. Each stamp goes through ScrapeXTime, and a line one source
 * wrote names it, because a job of several sources otherwise reads "failed" with no
 * source at all (#1542).
 */
async function openJobLog(ref) {
  try {
    const log = await api(`/api/jobs/${encodeURIComponent(ref)}/logs`);
    if (!jobsPage.openLogs.has(ref)) return;  // closed while it was being read
    const entries = log.entries || [];
    jobsPage.logs.set(ref, entries.length
      ? entries.map((entry) => [window.ScrapeXTime.format(entry.logged_at, "short"),
        entry.level || "", entry.source_key || "", entry.message || ""]
        .filter(Boolean).join("  ")).join("\n")
      : NO_LOG_LINE);
  } catch (error) {
    if (!jobsPage.openLogs.has(ref)) return;
    jobsPage.logs.set(ref, `The log could not be read: ${error.message}`);
  }
  renderJobs();
}

/**
 * Pause, resume or cancel, from the row of the job it belongs to.
 *
 * THE BUTTON STAYS FOCUSABLE IN FLIGHT (aria-disabled, "Pausing…"): `disabled` dropped
 * focus to <body>. THE ROW STAYS DRAWN until his next search or filter change, even if
 * its new status leaves the filter, so focus has somewhere to stay. A REFUSAL is said in
 * that row, from the status the reloaded row reached -- the 409 carries only a sentence
 * (webui/app.py:4779-4780); any other answer says its own detail; no answer is the
 * engine-lost path. Then the list is re-read, and the player is given a fresh read.
 */
async function pressJobControl(job, control, button) {
  if (!job) return;
  const ref = job.job_ref;
  const label = jobLabel(job, state.sources);
  if (!(await confirmedControl(control, label))) return;
  jobsPage.kept.add(ref);
  jobsPage.notes.delete(ref);
  jobsPage.pressing.set(ref, control);
  renderJobs();
  let refused = false;
  try {
    await post(`/api/jobs/${encodeURIComponent(ref)}/control`, { control });
  } catch (error) {
    const verb = control[0].toUpperCase() + control.slice(1);
    if (error && error.status === 409) refused = true;
    else if (error && error.kind === "http") {
      jobsPage.notes.set(ref, `${verb} failed: ${error.message}`);
    } else {
      // NO ANSWER IS SAID WHERE HE PRESSED. A page failure was cleared by the very next
      // read that answered, so the press failed with nothing on screen saying so.
      jobsPage.notes.set(ref, `${verb} got no answer from the engine. Try again once it answers.`);
    }
  } finally {
    jobsPage.pressing.delete(ref);
  }
  await loadJobs();
  pollJob({ fresh: true });
  if (refused) {
    const now = jobsPage.jobs.get(ref)?.job;
    jobsPage.notes.set(ref, refusalLine(control, label, now ? now.status : "finished"));
    renderJobs();
  }
  // FOCUS: on the control he pressed while it still offers the same action; on the
  // row's ⋮ once it does not (a change of verb counts as gone -- Pause on a queued job
  // settles it at once, and a second Enter must not resume it).
  const row = jobsPage.rows.get(ref);
  if (!row) return;
  const again = jobsPart(row, "primary").firstElementChild;
  const still = !jobsPart(row, "primary").classList.contains("hidden")
    && again.dataset.control === control;
  if (button === again && still) again.focus();
  else if (row.contains(button) || document.activeElement === document.body) {
    jobsPart(row, "kebab").focus();
  }
}

async function loadDatabase() {
  const upgrade = $("runtime-upgrade");
  try {
    const s = await api("/api/storage");
    $("db-path").textContent = s.path || "";
    // THE SAME PATH, ON THE STATUS LINE, AT NO COST. This page is re-read after a
    // restore and after a bundle is adopted — the two panel actions that can put
    // a different file where the engine is looking — so the engine status picks
    // both up from here rather than asking the route a second time.
    noteWarehouse(s);
    paintDbBrowserCard("known");

    const schema = s.schema || {};
    const at = schema.version;
    const want = schema.expected;
    const pending = schema.pending || [];
    $("db-schema-version").textContent = at == null
      ? "unreadable"
      : (want != null && want !== at ? `v${at} of v${want}` : `v${at}`);
    if (pending.length) {
      $("db-schema-detail").textContent =
        `${pending.length} migration${pending.length === 1 ? "" : "s"} on disk `
        + `${pending.length === 1 ? "is" : "are"} not applied to this database: `
        + `${pending.join(", ")}. A backup is taken first and named.`;
    } else if (at == null) {
      $("db-schema-detail").textContent =
        "The schema version could not be read. The health row below says why.";
    } else {
      $("db-schema-detail").textContent = "Up to date. Nothing to apply.";
    }
    // Not while one runs: re-entering this page mid-upgrade turned it back on,
    // and the press was swallowed by the one-at-a-time guard without a word.
    if (upgrade) upgrade.disabled = upgradeRunning || restartRunning || pending.length === 0;

    const health = s.health || {};
    $("db-health-status").textContent = health.status || "unknown";
    $("db-health-detail").textContent = health.detail || "";
    renderIntegrity(s);

    const sizes = s.sizes || {};
    $("db-sizes").innerHTML = [
      ["Database file", sizes.db_bytes],
      // THE WAL IS ITS OWN ROW BECAUSE IT IS ITS OWN FACT. A warehouse whose -wal has
      // grown to gigabytes is one whose writes are not being checkpointed, and that is
      // invisible inside a single total.
      ["Write-ahead log", sizes.wal_bytes],
      ["Shared memory", sizes.shm_bytes],
      ["Free on this drive", sizes.free_bytes],
    ].map(([label, bytes]) => bytes == null ? "" :
      `<div class="kv"><span>${esc(label)}</span><span>${esc(fmtMegabytes(bytes))}</span></div>`
    ).join("");

    const count = (s.sizes || {}).backup_count;
    $("db-backup-count").textContent = count == null ? "—" : String(count);
    // THE NEWEST COPY, NOT THE LAST ACTION, and the first draft of this line read
    // `s.last`. `s.last` is `storage_last` -- the last storage OPERATION he ran through
    // the panel, which may be a compaction or a repair and need not be a backup at all.
    // Measured on his warehouse: `s.last` pointed at a manual backup from 2026-08-30
    // while the newest copy on disk was the pre-upgrade one taken 2026-09-06, six days
    // later and the one that matters -- and the size printed beside it was
    // `backup_bytes`, the TOTAL across all four copies, reading as though that one file
    // were 6.9 GB. `backups` is documented newest first and ordered by `taken_at`.
    const newest = (s.backups || [])[0];
    $("db-backup-detail").textContent = newest
      ? `Newest ${newest.taken_at} (${newest.tag || "manual"}), ${fmtMegabytes(newest.bytes || 0)}. `
        + `${fmtMegabytes(sizes.backup_bytes || 0)} across ${count} in `
        + `${s.backup_folder || "the database folder"}.`
      : "No backup of this database is in the backup folder.";
    // EVERY COPY, from the list this function already has. The row above
    // names the newest; these are the ones a restore can choose between.
    renderSnapshots(s.backups || []);
    renderBundles(s.bundles || []);
    out("db-msg", "", "ok");
  } catch (error) {
    // THE CONTROL STAYS USABLE, AND THIS IS THE HALF A GUARD ARGUED FOR RATHER THAN
    // AGAINST. `test_engine_actions_are_consistent_and_the_next_card_is_separate` said
    // why the Upgrade button had earned its old place: "it is the one action with a
    // native fallback for when the engine cannot answer at all" --
    // `upgradeDatabaseFromPanel` tries `POST /api/databases/upgrade` and falls back to
    // the native host on a 404 or a dead socket. So a page that disabled it whenever it
    // could not READ the schema would take away the one repair that survives a silent
    // engine, which is the moment it is most needed.
    //
    // AND ENABLING IT BLIND IS NOT A GUESS. The guarded path decides: `dbupgrade`
    // refuses anything that is not merely behind, backs up first without exception, and
    // says what it did. Offering it here asks that path the question rather than
    // answering it from a page that just failed to read anything.
    if (upgrade) upgrade.disabled = upgradeRunning || restartRunning;
    // AND THE SCAN CANNOT BE ASKED FOR WITHOUT THE ENGINE, unlike the upgrade above:
    // `POST /api/storage/integrity` has no native fallback because the native host does
    // not read the warehouse. A button that cannot work is worse than no button.
    const ask = $("db-integrity-check");
    if (ask) ask.disabled = true;
    $("db-integrity-state").textContent = "unknown";
    out("db-integrity-note", "The engine did not answer, so it cannot be checked.",
        "muted");
    $("db-schema-version").textContent = "unreadable";
    // NOT WHILE A RESTART RUNS, which holds that button down two lines up.
    $("db-schema-detail").textContent =
      "The engine did not answer, so the version could not be read."
      + (restartRunning ? "" : " Upgrade database still works: it goes through the "
        + "native host, which does not need the engine.");
    // AND THE COPIES ARE CLEARED, not left standing. Rows from an earlier read
    // still offer a restore, and `restore` refuses a path it can no longer list --
    // so a stale row is a button that looks live and cannot work.
    renderSnapshots([], { detail: (error && error.message) || "the engine did not answer" });
    renderBundles([], { detail: "The engine did not answer, so the folder could not be read." });
    out("db-msg", esc((error && error.message) || "Couldn't read the database."), "err");
    paintDbBrowserCard("failed");
  }
}

// ---- DB Browser for SQLite (#1556: placement D, option O1, approved 2026-11-26) ------
//
// SHOWN WHILE AN ENGINE RUNS: the warning and the download page need no path, and an
// engine that is down has nothing open to look at. COPY DATABASE PATH IS DRAWN ONLY
// WITH A PATH, the one `state.warehousePath` holds (the read this page just made).
// When the read failed it says so in the card's live region, where the next result
// goes too. The region is reserved with &nbsp; so a result does not move the page.
function paintDbBrowserCard(read) {
  const card = $("db-browser");
  if (!card) return;
  card.classList.toggle("hidden", !state.engineUp);
  const failed = read === "failed";
  $("db-browser-copy").classList.toggle("hidden", failed || !state.warehousePath);
  if (failed) {
    sayDbBrowserResult("Could not ask the engine which database is open. "
      + "Open this page again to retry.");
  } else if (read === "known") {
    sayDbBrowserResult("");
  }
}

function sayDbBrowserResult(text) {
  $("db-browser-result").textContent = text || " ";
}

// THE PATH ITSELF, NEVER A SENTENCE ABOUT IT: he pastes it into DB Browser's file
// dialog. A refusal is said, with the way round it (CLAUDE.md: no silent failure).
async function copyDatabasePath() {
  const path = state.warehousePath;
  if (!path) return;
  try {
    await navigator.clipboard.writeText(path);
    sayDbBrowserResult("Database path copied.");
  } catch (error) {
    markStartup("db-browser-copy-refused", {message: (error && error.message) || ""});
    sayDbBrowserResult("Could not copy. Select the path at the top of this page and copy it.");
  }
}

// ---- the Schedules page (#1631, option C, after Supabase's Cron Jobs) --------------
// Designed through design-the-experience; the reference sheet, the states and his
// confirmation are on #1631. One row per scheduled price source: its facts stacked under
// it, the one Active switch, and a ⋮ menu. Create schedule and Edit schedule open the
// sheet below (part 2 of the four he approved).
const schedulesPage = {
  saved: null,           // source_key -> stored schedule, as the last good read held it
  note: "",              // the engine's own note, drawn under the list
  loading: null,         // the read a page show started; a link entry waits on it
  sourcesOk: false,      // state.sources was filled by a read this page made or waited on
  sourcesStale: false,   // a read that wanted sources failed: every read retries them
  failure: null,         // {message, http, what: "schedules" | "sources"}
  readAt: null,
  starting: false,       // Start engine pressed here, still in flight
  startFailed: false,
  rows: new Map(),       // row key -> element; an orphan's key is "lost:" + its source_key
  menuFor: null,         // the row whose ⋮ menu is open
  writesOff: false,      // the engine stopped answering over a good list
  wrote: 0,              // writes this page applied (Remove, Create, Edit); a read sent
                         // before one keeps none of its schedules (loadSchedulesPage,
                         // loadSources)
};

// THE ENGINE'S OWN WAIT, AND ONE SECOND. The panel stops waiting for a write at 5 s
// (`destinationData`, startup.js); the engine waits up to 10 s for the write lock
// (`write_lock(timeout_s=10.0)`, scrapex/db.py) and then commits. 11 s after the press,
// a read says what the engine holds.
const SCHEDULE_LOCK_WAIT_MS = 11000;

// No row, orphan or switch is drawn from a list this page did not read or wait on.
function schedulesSources() {
  return schedulesPage.sourcesOk ? state.sources || [] : [];
}

// Price sources that can run. A directory has no schedule that fires on today's engine
// (its key answers 404 on POST /api/schedules), and an unbuilt source runs nothing.
function schedulableSources() {
  return schedulesSources().filter((source) => source.implemented && !source.kind);
}

function scheduleStatus(source) {
  const sched = schedulesPage.saved.get(source.source_key) || {};
  if ((sched.frequency || "manual") === "manual") return "Not scheduled";
  return scheduledRunsOn(source, sched) ? "On" : "Off";
}

// A stored schedule whose source left the manifest: every write route answers 404 for
// its key (#1650), and the scheduler re-arms it without firing.
function scheduleOrphans() {
  const known = new Set(schedulesSources().map((source) => source.source_key));
  return [...schedulesPage.saved.values()].filter((sched) => !known.has(sched.source_key)
    && (sched.frequency || "manual") !== "manual");
}

// RUN FOLLOWS WHAT THIS PAGE WRITES. Run does not re-read on a later show
// (loadRunDestination), so its cards are redrawn from the Map just written -- made the
// one Run reads, since a read elsewhere may have landed another -- DOM only, and never
// while he is on Run, where a read that lands late would rebuild them under him.
function schedulesRunFollows() {
  state.schedules = schedulesPage.saved;
  if (currentViewName() !== "run") renderSites();
}

/** ONE READ: sources and schedules together on a page show, a link entry, after a switch
 *  press; schedules alone on a tick. A failed read that wanted sources leaves them stale,
 *  and every read retries them until one succeeds. */
async function loadSchedulesPage({ quiet = false, sourcesToo = false } = {}) {
  const page = schedulesPage;
  if (!page.saved && !quiet) {
    page.failure = null;
    $("sched-count").textContent = "Loading schedules…";
    $("sched-state").replaceChildren();
    page.rows.clear();
    drawListSkeleton($("sched-list"));
    $("sched-list").setAttribute("aria-busy", "true");
  }
  const wantSources = sourcesToo || !page.sourcesOk || page.sourcesStale;
  // A job end whose schedules read failed left Run with no chips (loadSources); a good
  // read here draws them again.
  const runHadNoChips = !(state.schedules instanceof Map);
  const wrote = page.wrote;
  try {
    const [listed, read] = await Promise.all([
      wantSources ? api("/api/sources").catch((error) => {
        throw Object.assign(error, { what: "sources" });
      }) : null,
      api("/api/schedules"),
    ]);
    // A REMOVE HERE SINCE THIS READ LEFT IS NEWER than what it holds: the removed row
    // would otherwise come back, live. Its sources still count.
    const fresh = wrote === page.wrote;
    if (fresh) {
      page.saved = new Map(read.schedules.map((sched) => [sched.source_key, sched]));
      page.note = read.note || "";
      state.schedules = page.saved;
    }
    if (listed) {
      page.sourcesOk = true;
      page.sourcesStale = false;
      adoptSources(listed.sources, { run: currentViewName() !== "run" });
    } else if (runHadNoChips) {
      schedulesRunFollows();
    }
    page.failure = null;
    page.startFailed = false;
    if (fresh) page.readAt = new Date().toISOString();
  } catch (error) {
    if (wantSources) page.sourcesStale = page.sourcesOk;
    page.failure = { message: (error && error.message) || "no answer",
      http: Boolean(error && error.kind === "http"), what: (error && error.what) || "schedules" };
  }
  $("sched-list").removeAttribute("aria-busy");
  drawSchedules();
}

/** A JOB END COSTS THIS PAGE NO READ OF ITS OWN: the panel's own reload
 *  (redrawWhatTheJobChanged) has read sources, and schedules on an engine with the switch,
 *  and the page draws from what it left. A job start is read by noticeActiveSet.
 *  `readSchedules`: that reload wrote state.schedules from a read of its own. */
function schedulesAfterJobEnd(read, readSchedules) {
  const page = schedulesPage;
  if (!page.saved) return;
  if (!read) {
    page.sourcesStale = true;
    page.failure = { message: "The engine did not answer", http: false, what: "sources" };
    drawSchedules();
    return;
  }
  page.sourcesOk = true;
  page.sourcesStale = false;
  if (page.failure && page.failure.what === "sources") page.failure = null;
  // ONLY A MAP THE RELOAD HAS JUST READ IS A FRESH READ. It read none on an engine without
  // the switch, and dropped one a Remove here made older; a Map another reader left in
  // state.schedules is no read of this job end. Then what the page last read, and how
  // that read went, stand.
  if (readSchedules) {
    if (state.schedules instanceof Map) {
      page.saved = state.schedules;
      page.failure = null;
      page.readAt = new Date().toISOString();
    } else {
      // Sources came back and schedules did not: not a fresh read.
      page.failure = { message: "The engine did not answer", http: false, what: "schedules" };
    }
  }
  drawSchedules();
}

// The Jobs page's words for the same failures (jobsBanner), about schedules.
function scheduleBanner() {
  const page = schedulesPage;
  const failure = page.failure;
  const listShown = Boolean(page.saved);
  const read = page.readAt ? window.ScrapeXTime.format(page.readAt, "time") : "";
  const shown = listShown ? `Showing the schedules as read at ${read}. ` : "";
  if (failure.http) {
    return { tone: listShown ? "banner" : "banner danger",
      title: listShown ? "Unable to refresh data"
        : failure.what === "sources" ? "Unable to read sources" : "Unable to read schedules",
      copy: listShown ? `${shown}The engine answered: ${failure.message}` : failure.message,
      action: listShown ? null : ["Try again", () => loadSchedulesPage()] };
  }
  if (restartRunning) {
    // No Start while a restart runs, as on Jobs (`jobsBanner`).
    return { tone: "banner", title: RESTART_UNDER_WAY, copy: `${shown}${RESTART_SEE_THE_ENGINE_PAGE}`,
      action: ["Open Engine", () => openEngineDetail(SCRAPEX_ENGINE.id)] };
  }
  if (!state.engineUp) {
    const title = listShown ? "Engine stopped answering" : "Engine not running";
    if (page.startFailed) {
      // The reason is drawn where the engine is started from: send him there, as Jobs does.
      return { tone: "banner", title, copy: `${shown}The engine did not start. Open Run to see why.`,
        action: ["Open Run", () => showView("run")] };
    }
    return { tone: "banner", title,
      copy: listShown
        ? `${shown}Their controls return when the engine answers. Start the engine to read them again.`
        : "Start the engine to read schedules.",
      action: [page.starting ? "Starting…" : "Start engine", async () => {
        if (page.starting) return;
        page.starting = true;
        drawSchedules();
        try { await startEngineFromPanel(); } finally { page.starting = false; }
        page.startFailed = !state.engineUp;
        if (page.startFailed) drawSchedules();
        else loadSchedulesPage({ sourcesToo: true });
      }, page.starting] };
  }
  return { tone: "banner", title: "The engine did not answer", copy: `${shown}Try again in a moment.`,
    action: ["Try again", () => loadSchedulesPage({ quiet: listShown })] };
}

// ONE ALERT NODE, rewritten only when its words change: a fresh role="alert" on every
// tick is announced on every tick (jobsState's rule).
function drawScheduleBanner(box) {
  const node = box.querySelector('[data-role="banner"]');
  if (!schedulesPage.failure) { node?.remove(); return; }
  const banner = scheduleBanner();
  const key = JSON.stringify([banner.tone, banner.title, banner.copy, banner.action?.[0]]);
  if (node && node.dataset.drawn === key) return;
  const fresh = document.createElement("div");
  fresh.dataset.role = "banner";
  fresh.dataset.drawn = key;
  fresh.className = banner.tone;
  fresh.setAttribute("role", "alert");
  fresh.innerHTML = `<strong class="text-sm">${esc(banner.title)}</strong>`
    + `<p class="text-xs muted">${esc(banner.copy)}</p>`;
  if (banner.action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost";
    button.textContent = banner.action[0];
    if (banner.action[2]) button.setAttribute("aria-disabled", "true");
    button.addEventListener("click", banner.action[1]);
    fresh.append(button);
  }
  // A redraw he caused (Start engine becoming Starting…) keeps his focus on its button.
  const hadFocus = Boolean(node && node.contains(document.activeElement));
  if (node) node.replaceWith(fresh); else box.prepend(fresh);
  if (hadFocus) fresh.querySelector("button")?.focus({ preventScroll: true });
}

// An engine before `schedule_active_switch`: its version in words, never the key. The
// switch was first deployed by engine 0.4.60 (#1630).
function scheduleOldEngineNote() {
  const note = document.createElement("div");
  note.className = "banner";
  note.setAttribute("role", "status");
  note.dataset.role = "old";
  note.innerHTML = `<strong class="text-sm">No on/off switch on the rows with this engine</strong>
    <p class="text-xs muted">${esc(`This engine is ${state.engineVersion}. Turning a schedule on `
      + "or off from its row needs engine 0.4.60 or newer. Until then, use Enabled in Edit "
      + "schedule, and Auto on the Run page.")}</p>`;
  return note;
}

function scheduleEmptyCard() {
  const card = document.createElement("div");
  card.className = "card empty";
  card.dataset.role = "empty";
  // "Include the action" (copywriting.mdx@86c813ec:167-172).
  card.innerHTML = `<p class="text-sm">No schedules yet</p>
    <p class="text-xs">Create one to run a source automatically.</p>
    <button type="button" class="ghost">Create schedule</button>`;
  card.querySelector("button").addEventListener("click", () => {
    if (card.querySelector("button").getAttribute("aria-disabled") !== "true") openScheduleSheet();
  });
  return card;
}

function drawSchedules() {
  const page = schedulesPage;
  const list = $("sched-list");
  const box = $("sched-state");
  if (!page.saved) {
    // NO READ, NO CONTROLS: nothing to act on, and nothing drawn from a list not read.
    $("sched-tools").classList.add("hidden");
    list.classList.add("hidden");
    $("sched-count").textContent = "";
    $("sched-dir-note").classList.add("hidden");
    $("sched-limit").hidden = true;
    $("sched-engine-note").textContent = "";
    box.querySelectorAll(':scope > :not([data-role="banner"])').forEach((node) => node.remove());
    drawScheduleBanner(box);
    return;
  }
  const scheduled = schedulableSources().filter((source) => scheduleStatus(source) !== "Not scheduled");
  const lost = scheduleOrphans();
  const total = scheduled.length + lost.length;
  // "Read at", as the Jobs count line; hidden with the list, where the card says it.
  const line = total ? `${total} schedule${total === 1 ? "" : "s"}${
    lost.length ? ` · ${lost.length} without a source` : ""} · Read at ${
    window.ScrapeXTime.format(page.readAt, "time")}` : "";
  if ($("sched-count").textContent !== line) $("sched-count").textContent = line;
  $("sched-tools").classList.toggle("hidden", total === 0);
  page.writesOff = Boolean(page.failure) && !state.engineUp;
  // AT THE LIMIT (marker 30) Create waits, and says why: Studio pages an unbounded list,
  // and this one runs out of sources to schedule.
  const atLimit = !sourcesToSchedule().length;
  if (page.writesOff || atLimit) $("sched-create").setAttribute("aria-disabled", "true");
  else $("sched-create").removeAttribute("aria-disabled");
  $("sched-limit").hidden = !atLimit;
  // EVERY KIND THE LIST LEAVES OUT IS NAMED, or a source he can run is missing here with no
  // sentence. A directory's key and a tender source's both answer 404 on POST
  // /api/schedules, and a tender run asks its cost before it starts (#1701, round six's h).
  const byHand = (kind) => schedulesSources().filter((source) => source.kind === kind)
    .map((source) => sourceDomain(source.base_url));
  const directories = byHand("directory");
  const tenders = byHand("tender");
  const named = [
    directories.length ? `Directory sources (${directories.join(", ")})` : "",
    tenders.length ? `${directories.length ? "tender" : "Tender"} sources (${
      tenders.join(", ")})` : "",
  ].filter(Boolean);
  $("sched-dir-note").classList.toggle("hidden", !named.length);
  $("sched-dir-note").textContent = named.length ? `${named.join(" and ")
  } can't be scheduled yet. Run them from the Run page.` : "";
  $("sched-engine-note").textContent = page.note;
  drawScheduleBanner(box);
  // ONLY AN ENGINE KNOWN TO LACK THE SWITCH is told so, in its version as of this draw,
  // and the node is rewritten only when its words change (drawScheduleBanner's rule).
  const old = box.querySelector('[data-role="old"]');
  const note = engineKnownWithout("schedule_active_switch") ? scheduleOldEngineNote() : null;
  if (!note) old?.remove();
  else if (!old) box.append(note);
  else if (old.textContent !== note.textContent) old.replaceWith(note);

  if (!total) {
    const hadFocus = [...page.rows.values()].some((row) => row.contains(document.activeElement));
    list.classList.add("hidden");
    for (const row of page.rows.values()) row.remove();
    page.rows.clear();
    let card = box.querySelector('[data-role="empty"]');
    if (!card) { card = scheduleEmptyCard(); box.append(card); }
    if (atLimit || page.writesOff) card.querySelector("button").setAttribute("aria-disabled", "true");
    else card.querySelector("button").removeAttribute("aria-disabled");
    // The last row left with focus in it: focus goes to the card's own action.
    if (hadFocus) card.querySelector("button").focus({ preventScroll: true });
    return;
  }
  box.querySelector('[data-role="empty"]')?.remove();
  list.classList.remove("hidden");
  list.querySelectorAll(".job-skeleton").forEach((one) => one.remove());
  // KEYED ROWS, PATCHED IN PLACE: a tick never rebuilds a row (the Jobs rule, #1542).
  const wanted = new Set([...scheduled.map((source) => source.source_key),
    ...lost.map((sched) => "lost:" + sched.source_key)]);
  // FOCUS IN A ROW THAT LEAVES goes to the row that takes its place, else the row
  // before, else Create -- never to <body> (WCAG 2.2 SC 2.4.3). Neither Jobs nor
  // Studio's Delete job has a precedent; this is the APG's "a logical place".
  const leaving = [...page.rows.entries()].find(([key, row]) =>
    !wanted.has(key) && row.contains(document.activeElement));
  const leavingAt = leaving ? [...list.children].indexOf(leaving[1]) : -1;
  for (const [key, row] of page.rows) {
    if (!wanted.has(key)) { row.remove(); page.rows.delete(key); }
  }
  let before = null;
  const place = (key, make, update) => {
    let row = page.rows.get(key);
    if (!row) { row = make(); page.rows.set(key, row); } else update(row);
    // MOVED ONLY WHEN OUT OF PLACE: moving a node blurs whatever inside it had focus.
    const expected = before ? before.nextElementSibling : list.firstElementChild;
    if (expected !== row) list.insertBefore(row, expected);
    before = row;
  };
  const build = (html) => {
    const template = document.createElement("template");
    template.innerHTML = html.trim();
    return template.content.firstElementChild;
  };
  for (const source of scheduled) {
    place(source.source_key, () => {
      const row = build(scheduleRowHtml(source));
      bindScheduleRow(row);
      return row;
    }, (row) => patchScheduleRow(row, source));
  }
  for (const sched of lost) place("lost:" + sched.source_key, () => build(scheduleOrphanHtml(sched)), () => {});
  for (const [key, row] of page.rows) if (!key.startsWith("lost:")) gateScheduleRow(row);
  if (leavingAt >= 0) {
    const live = [...list.children].filter((row) => !row.classList.contains("schedule-orphan"));
    const target = live[Math.min(leavingAt, live.length - 1)];
    const into = target && (target.querySelector('[data-role="sched-active"]')
      || target.querySelector('[data-role="runs"]'));
    (into || $("sched-create")).focus({ preventScroll: true });
  }
}

// ---- one row ----------------------------------------------------------------------

// NEXT RUN IN THE SCHEDULE'S OWN ZONE AND CLOCK, so its weekday and hour read against
// "Weekly Monday 06:30 · Asia/Riyadh"; the instant in his display zone, named, under it
// (§6.8).
function scheduleFacts(source, sched) {
  const zone = sched.timezone || "UTC";
  const paused = !scheduleSwitchOn() && sched.schedule_id != null && !sched.enabled;
  const next = paused ? "Paused"
    : scheduleStatus(source) !== "On" ? "Off"
    : sched.next_run_at
      ? `${esc(window.ScrapeXTime.wallClock(sched.next_run_at, zone))}<span class="muted schedule-facts-sub">${
        window.ScrapeXTime.markup(sched.next_run_at, "datetime", { zone: true })}</span>`
      : "—";
  // THE SOURCE'S LAST SUCCESSFUL RUN, manual or scheduled: `last_success` on
  // /api/sources -- not `schedule.last_run_at`, which only a firing writes.
  const done = source.last_success && source.last_success.finished_at;
  const last = done ? window.ScrapeXTime.markup(done, "datetime", { zone: true })
    : `<span class="muted">None yet</span>`;
  return `<dl class="schedule-facts text-xs">
    <dt>Schedule</dt><dd>${esc(scheduleLabel(sched))} · ${esc(zone)}</dd>
    <dt>Next run</dt><dd data-fact="next">${next}</dd>
    <dt>Last success</dt><dd data-fact="last">${last}</dd>
  </dl>`;
}

// The identity is the row's press, to Jobs; a trailing chevron says so
// (table.mdx@86c813ec:229-231). It trails the domain's last label and breaks with it.
function scheduleIdentity(source) {
  const identity = sourceIdentity(source, false, null, "Row", { wrap: true });
  const start = identity.indexOf(">", identity.indexOf("<strong")) + 1;
  const end = identity.indexOf("</strong>");
  const domain = identity.slice(start, end);
  const cut = domain.lastIndexOf("<wbr>");
  const split = cut < 0 ? 0 : cut + "<wbr>".length;
  return identity.slice(0, start) + domain.slice(0, split) + `<span class="schedule-nowrap">${
    domain.slice(split)}${
    icon("material-chevron-right", "inline-icon")}</span>` + identity.slice(end);
}

// THE ROW'S SWITCH, "" on an engine the panel cannot confirm has it. Asked on every
// draw (patchScheduleRow), so a report that lands late, an upgrade or a downgrade adds
// or removes it on a row already built.
function scheduleSwitchHtml(source) {
  const sched = schedulesPage.saved.get(source.source_key) || {};
  return scheduleSwitchOn() && sched.schedule_id != null
    ? `<button type="button" role="switch" class="switch" data-role="sched-active"
        aria-checked="${scheduleStatus(source) === "On"}" aria-label="Scheduled runs for ${
        esc(siteName(source))}">
        <span class="switch-thumb" aria-hidden="true"></span></button>` : "";
}

function scheduleRowHtml(source) {
  const sched = schedulesPage.saved.get(source.source_key) || {};
  const name = esc(siteName(source));
  return `<div class="job-row schedule-row" data-sched="${esc(source.source_key)}">
    <span class="schedule-id"><button type="button" class="schedule-open" data-role="runs"
      aria-label="Runs of ${name} on Jobs">${scheduleIdentity(source)}</button></span>
    ${scheduleSwitchHtml(source)}
    <span class="job-kebab">
      <button type="button" class="ghost icon-button" aria-haspopup="menu" aria-expanded="false"
              aria-label="Actions for ${name}" data-role="kebab">${icon("material-more-vert", "sm")}</button>
      <div class="account-menu job-menu hidden" role="menu" data-role="menu"
           aria-label="Actions for ${name}"></div>
    </span>
    ${scheduleFacts(source, sched)}
    <p class="job-full text-xs hidden" role="status" data-role="status"></p>
  </div>`;
}

// No switch and no menu: every write route answers 404 for a key outside the manifest.
function scheduleOrphanHtml(sched) {
  return `<div class="job-row schedule-row schedule-orphan" data-sched="${esc(sched.source_key)}">
    <span class="schedule-id"><span class="source-identity"><strong class="source-identity-domain">${
      esc(sched.source_key)}</strong></span></span>
    <dl class="schedule-facts text-xs">
      <dt>Schedule</dt><dd>${esc(scheduleLabel(sched))} · ${esc(sched.timezone || "UTC")}</dd>
      <dt>Next run</dt><dd data-fact="next">Never</dd>
    </dl>
    <p class="job-full text-xs">This source is no longer in your sources, so its schedule never runs. It can't be changed or removed yet.</p>
  </div>`;
}

function patchScheduleRow(row, source) {
  const facts = row.querySelector(".schedule-facts");
  const html = scheduleFacts(source, schedulesPage.saved.get(source.source_key) || {});
  if (facts.dataset.html !== html) {
    const template = document.createElement("template");
    template.innerHTML = html.trim();
    template.content.firstElementChild.dataset.html = html;
    facts.replaceWith(template.content.firstElementChild);
  }
  const busy = row.dataset.busy === "true";
  let toggle = row.querySelector('[data-role="sched-active"]');
  const wanted = scheduleSwitchHtml(source);
  if (wanted && !toggle) {
    const template = document.createElement("template");
    template.innerHTML = wanted.trim();
    toggle = template.content.firstElementChild;
    row.querySelector(".job-kebab").before(toggle);
  } else if (!wanted && toggle) {
    // Focus on a switch that leaves stays in its row, never on <body> (WCAG 2.2 SC 2.4.3).
    const hadFocus = toggle === document.activeElement;
    toggle.remove();
    toggle = null;
    if (hadFocus) row.querySelector('[data-role="runs"]').focus({ preventScroll: true });
  }
  if (toggle && !busy) toggle.setAttribute("aria-checked", String(scheduleStatus(source) === "On"));
  // A READ AFTER A PRESS IS THE ENGINE'S ANSWER: what an earlier press left on the row is
  // cleared by the next good read, unless a press is in flight or the line is that read's.
  const status = row.querySelector('[data-role="status"]');
  if (status.dataset.keep === "once") status.dataset.keep = "";
  else if (!busy) setScheduleRowStatus(row, "", "");
}

function setScheduleRowStatus(row, words, tone) {
  const status = row.querySelector('[data-role="status"]');
  status.textContent = words;
  status.className = `job-full text-xs${tone ? ` ${tone}` : ""}${words ? "" : " hidden"}`;
}

// A ROW'S WRITES WAIT while one of them is in flight or the engine is not answering:
// switch and ⋮ aria-disabled (focusable, never `disabled`, #1542), and every press returns.
function scheduleGated(row) {
  return schedulesPage.writesOff || row.dataset.busy === "true";
}

function gateScheduleRow(row) {
  for (const control of row.querySelectorAll('[data-role="sched-active"], [data-role="kebab"]')) {
    if (scheduleGated(row)) control.setAttribute("aria-disabled", "true");
    else control.removeAttribute("aria-disabled");
  }
}

function setScheduleRowBusy(row, busy) {
  row.dataset.busy = busy ? "true" : "";
  gateScheduleRow(row);
}

function scheduleToast(words, row) {
  showToast(words);
  if (row && row.isConnected) keepClearOfToast(row);
}

// ---- the switch: the panel's question, then "Saving…" on the row -------------------

async function toggleScheduleRow(row) {
  const key = row.dataset.sched;
  let source = schedulesSources().find((item) => item.source_key === key);
  let sched = schedulesPage.saved.get(key);
  const button = row.querySelector('[data-role="sched-active"]');
  if (!source || !sched || scheduleGated(row)) return;
  const on = button.getAttribute("aria-checked") === "true";
  const name = siteName(source);
  // AN ENGINE THAT LOST THE SWITCH WHILE HE ANSWERED (a downgrade, a report that landed)
  // would save the schedule, ignore `active` and answer 200; a row that left (its schedule
  // removed elsewhere) would be saved back. Nothing is sent: the redraw that took the
  // switch or the row away is the answer on screen.
  const verb = on ? "Disable" : "Enable";
  const label = scheduleLabel(sched);
  const yes = await askToConfirm({
    title: `${verb} scheduled runs`,
    copy: on
      ? `Disable scheduled runs for ${name}? Its schedule is kept and stops firing until `
        + "you enable it. Manual runs still work."
      : `Enable scheduled runs for ${name}? It runs ${label[0].toLowerCase()}${label.slice(1)} `
        + "from the next slot.",
    // Studio's toggle: Disable in the warning tone, Enable primary
    // (CronJobTableCell.tsx@86c813ec:210-253); his choice B, 2026-10-10 (#1596).
    keep: "Cancel", go: verb, tone: on ? "warning" : "",
  });
  if (!yes || scheduleGated(row) || !scheduleSwitchOn() || !row.isConnected) return;
  // THE SCHEDULE AS THE PAGE HOLDS IT NOW, not as it stood when he pressed: the route
  // stores every field it is sent, so a save a read brought in while he answered (the
  // engine's own page, or this page's sheet) is kept, not undone.
  source = schedulesSources().find((item) => item.source_key === key);
  sched = schedulesPage.saved.get(key);
  const pressedAt = Date.now();
  setScheduleRowBusy(row, true);
  button.setAttribute("aria-busy", "true");
  setScheduleRowStatus(row, "Saving…", "muted");
  try {
    // The schedule as saved rides along, so the switch changes nothing else about it.
    const result = await post("/api/schedules/" + encodeURIComponent(key), {
      frequency: sched.frequency, run_at: sched.run_at, timezone: sched.timezone,
      weekday: sched.weekday, run_mode: sched.run_mode,
      missed_run_policy: sched.missed_run_policy, overlap_policy: "skip", active: !on,
    });
    Object.assign(sched, result);
    source.active = result.active;
    button.removeAttribute("aria-busy");
    setScheduleRowBusy(row, false);
    patchScheduleRow(row, source);
    scheduleToast(`${result.active ? "Enabled" : "Disabled"} scheduled runs for ${name}`, row);
    loadSchedulesPage({ quiet: true, sourcesToo: true });   // `active` as the engine holds it
  } catch (error) {
    if (!isTimeoutError(error)) {
      button.removeAttribute("aria-busy");
      setScheduleRowBusy(row, false);
      setScheduleRowStatus(row, `Unable to save: ${error.message}`, "err");
      scheduleToast(`Unable to change scheduled runs for ${name}: ${error.message}`, row);
      return;
    }
    // The switch is the SOURCE's `active`, which /api/schedules does not carry: the
    // reads take /api/sources too.
    const want = !on;
    const word = want ? "on" : "off";
    await settleScheduleRow(row, pressedAt, true,
      () => Boolean(schedulesSources().find((item) => item.source_key === key)?.active) === want, {
        done: () => {
          setScheduleRowStatus(row, `Scheduled runs are ${word} for ${name}.`, "muted");
          row.querySelector('[data-role="status"]').dataset.keep = "once";
          scheduleToast(`${want ? "Enabled" : "Disabled"} scheduled runs for ${name}`, row);
        },
        waiting: `No answer from the engine in 5 s, and scheduled runs are not ${word} yet. `
          + "The engine can still save it for a few seconds; this row checks again then.",
        notSaved: "No answer from the engine, and the change is not saved yet (checked at {t}). "
          + "Press the switch to try again.",
      });
    button.removeAttribute("aria-busy");
  }
}

// A TIMEOUT IS NOT A REFUSAL, AND A LATE COMMIT IS STILL CAUGHT: read at once; if the
// change is not there, keep the row's writes held and read once more when the engine's
// own wait is over; then say what that read found. Two reads, only after a timeout.
async function settleScheduleRow(row, pressedAt, sourcesToo, holds, words) {
  const read = async () => {
    await loadSchedulesPage({ quiet: true, sourcesToo });
    return !schedulesPage.failure;
  };
  const finish = (said) => {
    setScheduleRowBusy(row, false);
    row.removeAttribute("aria-busy");
    if (said) {
      setScheduleRowStatus(row, said, "muted");
      row.querySelector('[data-role="status"]').dataset.keep = "once";
    }
    drawSchedules();   // the row takes what the read found, now that it is no longer held
  };
  const unread = () => "No answer from the engine in 5 s, and it could not be read again. "
    + `The row shows what was read at ${window.ScrapeXTime.format(schedulesPage.readAt, "time")}.`;
  if (!(await read())) return finish(unread());
  if (holds()) { finish(""); return words.done(); }
  setScheduleRowStatus(row, words.waiting, "muted");
  await new Promise((resolve) =>
    setTimeout(resolve, Math.max(0, pressedAt + SCHEDULE_LOCK_WAIT_MS - Date.now())));
  if (!(await read())) return finish(unread());
  if (holds()) { finish(""); return words.done(); }
  // "yet (checked at …)": the bound covers the lock, not a handler still queued.
  finish(words.notSaved.replace("{t}", window.ScrapeXTime.format(new Date().toISOString(), "time")));
}

// ---- the menu: the WAI-ARIA APG menu button, the Jobs page's model -----------------

function openScheduleMenu(row, at = 0) {
  if (scheduleGated(row)) return;
  if (schedulesPage.menuFor && schedulesPage.menuFor !== row) closeScheduleMenu(false);
  const key = row.dataset.sched;
  const items = [["material-tune", "Edit schedule", () => openScheduleSheet({ key, edit: true })]];
  // Only on an engine that records skips; even then a slot missed, or skipped for an off
  // source, is recorded nowhere (#1505).
  if ((deployedFrom(state.versionReport) || {}).scheduled_skips) {
    items.push(["material-history", "View skipped runs", () => {
      showView("jobs");
      jobsSetNarrowing({ term: key, statuses: new Set(["skipped"]) });
    }]);
  }
  items.push(null, ["material-close", "Remove schedule…", () => removeScheduleRow(row)]);
  const menu = row.querySelector('[data-role="menu"]');
  menu.replaceChildren(...items.map((item) => {
    if (!item) {
      const separator = document.createElement("div");
      separator.className = "account-menu-separator";
      separator.setAttribute("role", "separator");
      return separator;
    }
    const [glyph, words, act] = item;
    const button = document.createElement("button");
    button.type = "button";
    // Destructive, as Jobs' "Cancel job…" is.
    button.className = "account-menu-item" + (words.startsWith("Remove") ? " is-destructive" : "");
    button.setAttribute("role", "menuitem");
    button.tabIndex = -1;
    button.innerHTML = `${icon(glyph, "sm")}${esc(words)}`;
    // Focus back on ⋮ before it acts, so a question it opens returns there.
    button.addEventListener("click", () => { closeScheduleMenu(true); act(); });
    return button;
  }));
  menu.classList.remove("hidden");
  row.querySelector('[data-role="kebab"]').setAttribute("aria-expanded", "true");
  schedulesPage.menuFor = row;
  const buttons = [...menu.querySelectorAll('[role="menuitem"]')];
  buttons[at < 0 ? buttons.length - 1 : 0].focus();
}

function closeScheduleMenu(returnFocus) {
  const row = schedulesPage.menuFor;
  if (!row) return;
  schedulesPage.menuFor = null;
  row.querySelector('[data-role="menu"]').classList.add("hidden");
  const kebab = row.querySelector('[data-role="kebab"]');
  kebab.setAttribute("aria-expanded", "false");
  if (returnFocus) kebab.focus();
}

function scheduleMenuKeys(event, row) {
  const items = [...row.querySelectorAll('[role="menuitem"]')];
  const at = items.indexOf(document.activeElement);
  const go = (i) => { event.preventDefault(); items[(i + items.length) % items.length].focus(); };
  if (event.key === "ArrowDown") go(at + 1);
  else if (event.key === "ArrowUp") go(at - 1);
  else if (event.key === "Home") go(0);
  else if (event.key === "End") go(items.length - 1);
  else if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); closeScheduleMenu(true); }
  else if (event.key === "Tab") closeScheduleMenu(false);
}

// REMOVE IS `frequency = manual`: the route has no delete, and nothing is lost -- the time
// and zone stay stored, and his past runs stay on Jobs. So it asks once, never for a name.
async function removeScheduleRow(row) {
  const key = row.dataset.sched;
  const source = schedulesSources().find((item) => item.source_key === key);
  let sched = schedulesPage.saved.get(key);
  if (!source || !sched || scheduleGated(row)) return;
  const name = siteName(source);
  const yes = await askToConfirm({
    title: "Remove schedule",
    copy: `Remove the schedule for ${name}? It stops running automatically. `
      + "Its past runs stay on the Jobs page, and manual runs still work.",
    // "Remove schedule", never a bare "Remove" (copywriting.mdx@86c813ec:25-29).
    keep: "Cancel", go: "Remove schedule", tone: "danger",
  });
  if (!yes || scheduleGated(row)) return;
  // The time and zone it keeps are the ones stored when he answers, as the switch's are.
  sched = schedulesPage.saved.get(key);
  const pressedAt = Date.now();
  setScheduleRowBusy(row, true);
  row.setAttribute("aria-busy", "true");
  setScheduleRowStatus(row, "Removing schedule…", "muted");
  try {
    const result = await post("/api/schedules/" + encodeURIComponent(key), {
      frequency: "manual", run_at: sched.run_at, timezone: sched.timezone, weekday: sched.weekday,
      run_mode: sched.run_mode, missed_run_policy: sched.missed_run_policy,
      overlap_policy: "skip", enabled: Boolean(sched.enabled ?? true) });
    schedulesPage.saved.set(key, { ...sched, ...result });
    schedulesPage.wrote += 1;
    setScheduleRowBusy(row, false);
    showToast(`Removed the schedule for ${name}`);
    schedulesRunFollows();
    drawSchedules();
  } catch (error) {
    if (!isTimeoutError(error)) {
      setScheduleRowBusy(row, false);
      row.removeAttribute("aria-busy");
      setScheduleRowStatus(row, `Unable to remove the schedule: ${error.message}`, "err");
      scheduleToast(`Unable to remove the schedule for ${name}: ${error.message}`, row);
      return;
    }
    // The row's presence answers it: a removed schedule is `manual`, and leaves the list.
    await settleScheduleRow(row, pressedAt, false,
      () => (schedulesPage.saved.get(key)?.frequency || "manual") === "manual", {
        done: () => { showToast(`Removed the schedule for ${name}`); schedulesRunFollows(); },
        waiting: "No answer from the engine in 5 s, and the schedule is still there. The engine "
          + "can still remove it for a few seconds; this row checks again then.",
        notSaved: "No answer from the engine, and the schedule is not removed yet (checked at "
          + "{t}). Press Remove schedule to try again.",
      });
  }
}

function bindScheduleRow(row) {
  const key = row.dataset.sched;
  const source = schedulesSources().find((item) => item.source_key === key);
  row.querySelector(".schedule-facts").dataset.html =
    scheduleFacts(source, schedulesPage.saved.get(key) || {});
  // On the row, not the switch: patchScheduleRow adds and removes the switch.
  row.addEventListener("click", (event) => {
    if (event.target.closest('[data-role="sched-active"]')) toggleScheduleRow(row);
  });
  row.querySelector('[data-role="runs"]').addEventListener("click", () => {
    showView("jobs");
    jobsSetNarrowing({ term: key, statuses: new Set() });
  });
  const kebab = row.querySelector('[data-role="kebab"]');
  kebab.addEventListener("click", () => (schedulesPage.menuFor === row
    ? closeScheduleMenu(false) : openScheduleMenu(row)));
  kebab.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") { event.preventDefault(); openScheduleMenu(row, 0); }
    if (event.key === "ArrowUp") { event.preventDefault(); openScheduleMenu(row, -1); }
  });
  row.querySelector('[data-role="menu"]').addEventListener("keydown", (event) => scheduleMenuKeys(event, row));
}

// ---- the sheet: Create a schedule, and Edit one (#1631 part 2) ---------------------
// Supabase's Sheet (components.css) laid out as Studio's CreateCronJobSheet
// (CreateCronJobSheet.tsx@86c813ec:288-471), holding what `schedule` can store --
// Daily or Weekly, a time and an IANA zone, what the run does, what a missed slot does
// (db/engine/schema.sql) -- where Studio has a name and a cron expression. The reference
// sheet (markers 19-23, 29t, 30, 32-34, 36, 42, 43) and his confirmation are on #1631.
const scheduleSheet = {
  mode: null,          // "create" or "edit"; null while it is closed
  key: null,           // the source it saves: the one edited, or the one picked
  trigger: null,       // what opened it; focus goes back there when it closes
  opened: "",          // its fields as it opened, so a close can tell an entry from none
  saving: false,       // a save is out: Cancel, × and a second press wait (marker 33/46)
};

function scheduleSheetIsOpen() {
  return scheduleSheet.mode !== null;
}

// Price sources that can run and have no schedule that fires: none stored, or one a
// Remove kept as `manual` (marker 20, "Sources that have no schedule yet.").
function sourcesToSchedule() {
  return schedulableSources().filter((source) => scheduleStatus(source) === "Not scheduled");
}

function scheduleSheetFields() {
  return {
    source: $("sched-sheet-source").value, frequency: $("sched-sheet-frequency").value,
    weekday: $("sched-sheet-weekday").value, time: $("sched-sheet-time").value,
    zone: $("sched-sheet-zone").value, mode: $("sched-sheet-mode").value,
    missed: $("sched-sheet-missed").value, enabled: $("sched-sheet-enabled").checked,
  };
}

// WHAT A BUSY SLOT DOES DEPENDS ON THE ENGINE, SO THE LINE ASKS ITS REPORT (#1596). One
// that deploys `scheduled_skips` skips and lists it. One KNOWN not to still reads the
// stored policy: `skip` re-arms with no row, `queue` (every row saved before #1596) starts
// a second run. Nothing known says nothing rather than tell him to update an engine.
function scheduleSkipNote(sched) {
  const deployed = deployedFrom(state.versionReport);
  if (deployed && deployed.scheduled_skips) {
    return "If this site's previous run is still going, ScrapeX skips the slot and lists it on the Jobs page.";
  }
  if (!engineKnownWithout("scheduled_skips")) return "";
  return sched.overlap_policy === "skip"
    ? "If this site's previous run is still going, ScrapeX skips the slot. Update the engine to see skipped slots on the Jobs page."
    : "This engine still starts a second run if this site's previous run is still going. Save this schedule to skip the slot instead, and update the engine to see skipped slots on the Jobs page.";
}

// Create TURNS THE SOURCE'S RUNS ON (it sends `active: true`, marker 42) and says so. An
// engine without the switch ignores `active`, so an off source there will not fire.
function scheduleRunsNote(source) {
  if (scheduleSheet.mode !== "create") return "";
  if (!scheduleSwitchOn()) {
    return source.active ? "Scheduled runs start from the next slot."
      : "Auto is off for this site, so this will not fire.";
  }
  return source.active === false
    ? `Auto is off for ${siteName(source)}. Creating this schedule turns it on, and runs start `
      + "from the next slot."
    : "Scheduled runs start from the next slot.";
}

function setScheduleSheetReason(words, tone) {
  const reason = $("sched-sheet-reason");
  reason.textContent = words;
  reason.className = `sheet-reason ${tone}`;
  reason.hidden = !words;
}

// The fields from what is stored, or a new schedule's defaults: Daily at 09:00 in his
// browser's zone, as the editor this replaces started one.
function fillScheduleSheet(source, sched) {
  const stored = sched || {};
  // A KEPT WEEKDAY REOPENS AS WEEKLY (round-2 N-S6): a Remove stores `manual`, and the day
  // it keeps is the only sign it was weekly.
  const weekly = stored.frequency === "weekly"
    || (stored.frequency === "manual" && stored.weekday != null);
  $("sched-sheet-frequency").value = weekly ? "weekly" : "daily";
  $("sched-sheet-weekday").value = String(stored.weekday == null ? 0 : Number(stored.weekday));
  $("sched-sheet-weekday-field").hidden = !weekly;
  $("sched-sheet-time").value = stored.run_at || "09:00";
  $("sched-sheet-zone").value = stored.timezone
    || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const backfill = $("sched-sheet-mode").querySelector('option[value="history_backfill"]');
  backfill.disabled = !source.supports_history;
  backfill.textContent = "History backfill"
    + (source.supports_history ? "" : " — not published by this site");
  $("sched-sheet-mode").value = stored.run_mode || "update";
  $("sched-sheet-missed").value = stored.missed_run_policy || "run_when_available";
  // THE SWITCH ALONE DECIDES `active` (#1630 review E1); without it, this box is the on
  // and off a stored `enabled = 0` pauses.
  $("sched-sheet-enabled-field").hidden = scheduleSwitchOn();
  $("sched-sheet-enabled").checked = !(stored.schedule_id != null && !stored.enabled);
  const skip = scheduleSkipNote(stored);
  $("sched-sheet-skip-note").textContent = skip;
  $("sched-sheet-skip-note").hidden = !skip;
  $("sched-sheet-runs-note").textContent = scheduleRunsNote(source);
}

// Create's source: its identity under the select, and its stored row filled back in.
function pickScheduleSheetSource() {
  const key = $("sched-sheet-source").value;
  const source = schedulesSources().find((item) => item.source_key === key);
  const sched = schedulesPage.saved.get(key);
  scheduleSheet.key = key;
  $("sched-sheet-source-identity").innerHTML = sourceIdentity(source, false, null, "Row",
    { wrap: true });
  $("sched-sheet-filled").hidden = !(sched && sched.schedule_id != null);
  fillScheduleSheet(source, sched);
  setScheduleSheetReason("", "");   // a reason is about the source it was said for (round-3 O4)
}

function setScheduleSheetPanelInert(inert) {
  for (const node of [document.querySelector("main"), document.querySelector("nav.side-rail"),
    $("miniplayer")]) node.inert = inert;
}

/** Open the sheet: `edit` on `key`'s schedule, or Create with `key` picked when it has no
 *  schedule yet. Focus goes back to whatever he pressed. */
function openScheduleSheet({ key = null, edit = false } = {}) {
  // Writes wait while the engine is not answering (marker 27b), from every opener.
  if (scheduleSheetIsOpen() || !schedulesPage.saved || schedulesPage.writesOff) return;
  const offered = sourcesToSchedule();
  const edited = edit ? schedulesSources().find((item) => item.source_key === key) : null;
  if (edit ? !edited || !schedulesPage.saved.get(key) : !offered.length) return;
  scheduleSheet.mode = edit ? "edit" : "create";
  scheduleSheet.trigger = document.activeElement;
  $("sched-sheet-title").textContent = edit ? "Edit schedule" : "Create a schedule";
  $("sched-sheet-save").textContent = edit ? "Save schedule" : "Create schedule";
  $("sched-sheet-source-field").hidden = edit;
  const select = $("sched-sheet-source");
  if (edit) {
    scheduleSheet.key = key;
    // The FULL names wrap, English and Arabic (marker 34): the shared identity would
    // ellipsize them, as a row does.
    $("sched-sheet-identity").innerHTML = sourceIdentity(edited, false, null, "Row",
      { wrap: true });
    select.replaceChildren();
    fillScheduleSheet(edited, schedulesPage.saved.get(key));
  } else {
    $("sched-sheet-identity").replaceChildren();
    select.replaceChildren(...offered.map((source) => {
      const option = document.createElement("option");
      option.value = source.source_key;
      option.textContent = siteName(source);   // the domain alone (marker 20)
      return option;
    }));
    select.value = offered.some((source) => source.source_key === key) ? key
      : offered[0].source_key;
    pickScheduleSheetSource();
  }
  setScheduleSheetReason("", "");
  holdScheduleSheet(false);
  scheduleSheet.opened = JSON.stringify(scheduleSheetFields());
  setScheduleSheetPanelInert(true);
  $("sched-sheet-veil").classList.remove("hidden");
  (edit ? $("sched-sheet-frequency") : select).focus({ preventScroll: true });
}

function closeScheduleSheet() {
  if (!scheduleSheetIsOpen()) return;
  scheduleSheet.mode = null;
  $("sched-sheet-veil").classList.add("hidden");
  setScheduleSheetPanelInert(false);
  // Back to what he pressed; one that left the page (an empty card's Create once a schedule
  // exists, or Run's chip, which leaves with Run and makes <body> the trigger) hands focus
  // to the page's own Create, which is the empty card's while the list has none.
  const back = scheduleSheet.trigger;
  scheduleSheet.trigger = null;
  const create = [$("sched-create"), document.querySelector('#sched-state [data-role="empty"] button')]
    .find((node) => node?.checkVisibility());
  const to = back && back !== document.body && back.isConnected && back.checkVisibility()
    ? back : create;
  to?.focus({ preventScroll: true });
}

// Escape, the veil, × and Cancel all come here: the APG dialog closes on each, and a sheet
// he typed into asks first (Studio's useConfirmOnClose, CreateCronJobSheet.tsx@86c813ec:169).
// The words are the documentation's: the consequence, never "Are you sure"
// (copywriting.mdx@86c813ec:193-209); the buttons are Studio's
// (DiscardChangesConfirmationDialog.tsx@86c813ec:31-32, the action `danger`, :73).
async function requestCloseScheduleSheet() {
  if (!scheduleSheetIsOpen() || scheduleSheet.saving) return;
  if (JSON.stringify(scheduleSheetFields()) === scheduleSheet.opened) {
    closeScheduleSheet();
    return;
  }
  const discard = await askToConfirm({
    title: "Discard changes?", copy: "Discarding loses what you entered in this sheet.",
    keep: "Keep editing", go: "Discard changes", tone: "danger",
  });
  if (discard) closeScheduleSheet();
}

/** Keep Tab inside the sheet while it is open, and its question is not. */
function trapScheduleSheetFocus(event) {
  if (event.key !== "Tab" || !scheduleSheetIsOpen() || confirmIsOpen()) return;
  const stops = [...$("sched-sheet").querySelectorAll("button, select, input")]
    .filter((node) => !node.disabled && node.checkVisibility());
  const at = stops.indexOf(document.activeElement);
  event.preventDefault();
  const next = event.shiftKey ? (at <= 0 ? stops.length - 1 : at - 1) : (at + 1) % stops.length;
  stops[next].focus({ preventScroll: true });
}

// A SAVE IN FLIGHT HOLDS THE SHEET (marker 33/46): its press reads "Creating schedule…",
// and Cancel, × and the press itself are aria-disabled -- focusable, never `disabled`
// (#1542) -- so nothing closes it or sends it twice.
function holdScheduleSheet(saving) {
  const create = scheduleSheet.mode === "create";
  scheduleSheet.saving = saving;
  $("sched-sheet-save").textContent = saving
    ? (create ? "Creating schedule…" : "Saving schedule…")
    : (create ? "Create schedule" : "Save schedule");
  for (const id of ["sched-sheet-save", "sched-sheet-cancel", "sched-sheet-close"]) {
    if (saving) $(id).setAttribute("aria-disabled", "true");
    else $(id).removeAttribute("aria-disabled");
  }
  if (saving) $("sched-sheet-save").setAttribute("aria-busy", "true");
  else $("sched-sheet-save").removeAttribute("aria-busy");
}

// The engine holds what was sent: every field of the schedule, and `enabled` where it is
// the only on and off (R3-S5); Create's `active` is the source's, in /api/sources.
function scheduleHolds(sched, body) {
  if (!sched) return false;
  const same = ["frequency", "run_at", "timezone", "run_mode", "missed_run_policy"]
    .every((field) => sched[field] === body[field])
    && (body.frequency !== "weekly" || Number(sched.weekday) === body.weekday);
  return same && (scheduleSwitchOn() || Boolean(sched.enabled) === body.enabled);
}

// The save landed: the Map takes the saved row, Run follows, and the sheet closes.
function scheduleSheetSaved(key, row, create) {
  const name = siteName(schedulesSources().find((item) => item.source_key === key));
  schedulesPage.saved.set(key, { ...(schedulesPage.saved.get(key) || {}), ...row });
  schedulesPage.wrote += 1;   // a read sent before this save holds none of it
  holdScheduleSheet(false);
  // DRAWN BEFORE IT CLOSES, so focus goes back to what is still on the page: the empty
  // card's Create leaves with the card, and the page's own Create takes it.
  schedulesRunFollows();
  drawSchedules();
  closeScheduleSheet();
  scheduleToast(`${create ? "Created" : "Saved"} the schedule for ${name}`,
    schedulesPage.rows.get(key));
}

async function saveScheduleSheet(event) {
  event.preventDefault();
  if (!scheduleSheetIsOpen() || scheduleSheet.saving) return;
  const create = scheduleSheet.mode === "create";
  const key = scheduleSheet.key;
  const fields = scheduleSheetFields();
  const stored = schedulesPage.saved.get(key) || {};
  // AN EMPTY TIME OR ZONE IS REFUSED HERE, never saved as 09:00 or UTC: the engine refuses
  // an empty zone itself, and would store an empty time and fire it at 09:00. What went
  // wrong, then how to fix it (copywriting.mdx@86c813ec, "Error messages").
  const empty = !fields.time ? ["time", "the time is empty. Enter a time."]
    : !fields.zone.trim() ? ["zone", "the timezone is empty. Enter an IANA name like Africa/Cairo."]
      : null;
  if (empty) {
    setScheduleSheetReason(`Unable to save: ${empty[1]}`, "err");
    $(`sched-sheet-${empty[0]}`).focus({ preventScroll: true });
    return;
  }
  const body = {
    frequency: fields.frequency, run_at: fields.time,
    timezone: fields.zone.trim(), run_mode: fields.mode,
    missed_run_policy: fields.missed,
    // NOT A CHOICE ANY MORE (#1596): an engine with `scheduled_skips` skips a busy slot
    // whatever this says, and an older one skips it because of it.
    overlap_policy: "skip",
    // The stored `enabled` rides along (M3), so a save records no choice; without the
    // switch, the box says.
    enabled: scheduleSwitchOn() ? Boolean(stored.enabled ?? true) : fields.enabled,
  };
  if (fields.frequency === "weekly") body.weekday = Number(fields.weekday);
  if (create && scheduleSwitchOn()) body.active = true;
  const label = create ? "Create schedule" : "Save schedule";
  setScheduleSheetReason("", "");
  holdScheduleSheet(true);
  try {
    const result = await post("/api/schedules/" + encodeURIComponent(key), body);
    if (create) {
      const source = schedulesSources().find((item) => item.source_key === key);
      if (source && result.active !== undefined) source.active = result.active;
    }
    scheduleSheetSaved(key, result, create);
    // Create also changed the source's `active`, which /api/sources holds (marker 11b).
    if (create) loadSchedulesPage({ quiet: true, sourcesToo: true });
  } catch (error) {
    if (!isTimeoutError(error)) {
      holdScheduleSheet(false);
      // IN THE FOOTER, ABOVE THE BUTTONS, so a 320 px-high panel shows it (round-2 N-S8).
      setScheduleSheetReason(`Unable to save: ${error.message}`, "err");
      return;
    }
    // ONE READ AFTER A TIMEOUT (marker 29t): a second press of Create saves the same row,
    // and Edit's says what the engine holds now.
    await loadSchedulesPage({ quiet: true, sourcesToo: create });
    if (schedulesPage.failure) {
      holdScheduleSheet(false);
      setScheduleSheetReason("No answer from the engine in 5 s, and it could not be read "
        + `again. Press ${label} to try again.`, "muted");
      return;
    }
    const held = schedulesPage.saved.get(key);
    if (scheduleHolds(held, body)) {
      scheduleSheetSaved(key, held, create);
      return;
    }
    holdScheduleSheet(false);
    setScheduleSheetReason("No answer from the engine, and the schedule is not saved yet "
      + `(checked at ${window.ScrapeXTime.format(new Date().toISOString(), "time")}). `
      + `Press ${label} to try again.`, "muted");
  }
}

function wireScheduleSheet() {
  const weekday = $("sched-sheet-weekday");
  weekday.replaceChildren(...WEEKDAYS.map((day, i) => {
    const option = document.createElement("option");
    option.value = String(i);
    option.textContent = day;
    return option;
  }));
  $("sched-sheet-source").addEventListener("change", pickScheduleSheetSource);
  $("sched-sheet-frequency").addEventListener("change", () => {
    $("sched-sheet-weekday-field").hidden = $("sched-sheet-frequency").value !== "weekly";
  });
  $("sched-sheet-form").addEventListener("submit", saveScheduleSheet);
  $("sched-sheet-cancel").addEventListener("click", requestCloseScheduleSheet);
  $("sched-sheet-close").addEventListener("click", requestCloseScheduleSheet);
  // The veil, not the sheet: a press on the sheet's own labels must not close it. Its
  // mousedown keeps focus where he was in the sheet, so Keep editing returns him there,
  // never to <body>.
  $("sched-sheet-veil").addEventListener("mousedown", (event) => {
    if (event.target === $("sched-sheet-veil")) event.preventDefault();
  });
  $("sched-sheet-veil").addEventListener("click", (event) => {
    if (event.target === $("sched-sheet-veil")) requestCloseScheduleSheet();
  });
  document.addEventListener("keydown", trapScheduleSheetFocus, true);
}

// ---- "open its schedule", from anywhere in the panel ------------------------------

/** The Run card's chip, the Source manager's Edit schedule and Edit source's link land
 *  here. A link entry is a page show: it reads sources, so a site added since has its
 *  row. An unscheduled source opens Create with it picked. */
async function openScheduleRow(key) {
  showView("schedules");
  await schedulesPage.loading;
  // He may have moved on while the read was out: a row or a sheet opens on this page only.
  if (currentViewName() !== "schedules") return;
  const row = schedulesPage.rows.get(key);
  if (row) {
    row.scrollIntoView({ block: "nearest" });
    row.querySelector('[data-role="runs"]').focus({ preventScroll: true });
    return;
  }
  if (!schedulesPage.saved) return;   // the banner says why
  // An unscheduled source opens Create with it picked (marker 44/45).
  if (sourcesToSchedule().some((source) => source.source_key === key)) {
    openScheduleSheet({ key });
    return;
  }
  showToast("This source can't be scheduled here.");   // never a press that does nothing
}

function wireSchedulesPage() {
  $("add-schedule-link").addEventListener("click", () => showView("schedules"));
  $("sched-create").addEventListener("click", () => {
    if ($("sched-create").getAttribute("aria-disabled") !== "true") openScheduleSheet();
  });
  // A press outside the open menu closes it, applying nothing.
  document.addEventListener("pointerdown", (event) => {
    if (schedulesPage.menuFor && !event.target.closest("#view-schedules .job-kebab")) {
      closeScheduleMenu(false);
    }
  });
}

// ---- source / add site (first tab, spec 11) ---------------------------------
let lastProbe = null;

// ---- the three source choices -----------------------------------------------
// Each one ends at the same confirm-and-adjust form. The panel never registers
// a site from a guess: it detects, shows what it detected, and waits.

async function loadCurrentPage() {
  const title = $("cur-title"), url = $("cur-url"), use = $("cur-use");
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const address = tab?.url || "";
    // chrome:// and extension pages are not sites anyone can crawl, and saying
    // so beats offering a button that would fail at probe time.
    if (!/^https?:\/\//.test(address)) {
      title.textContent = "This tab is not a website";
      url.textContent = address || "";
      use.disabled = true;
      // Reset the label too: it may still read "Open its dataset" from the last
      // tab, promising something this page cannot do.
      use.textContent = "Use this page";
      delete use.dataset.registered;
      out("cur-out", "Open a site in this tab, then come back.", "muted");
      return;
    }
    // The tab HAS been read by this point. Everything below talks to the
    // engine, and an engine failure must not be reported as a browser failure —
    // that sends the owner to fix the wrong thing.
    title.textContent = tab.title || "Untitled page";
    url.textContent = address;
    use.disabled = false;
    use.textContent = "Use this page";
    try {
      const known = await api(`/api/resolve?url=${encodeURIComponent(address)}`);
      if (known.matched) {
        // Do NOT offer to add it again: the only action behind that button is
        // guaranteed to fail with a duplicate-source error.
        out("cur-out", `Already registered as ${esc(known.source_name)}.`, "muted");
        use.textContent = "Open its dataset";
        use.dataset.registered = known.source_key;
      } else {
        out("cur-out", "");
        delete use.dataset.registered;
      }
    } catch (err) {
      out("cur-out", `The engine did not answer, so ScrapeX cannot tell whether `
        + `this site is already registered: ${esc(err.message)}`, "err");
    }
  } catch (_) {
    title.textContent = "Could not read the active tab";
    use.disabled = true;
    out("cur-out", "The browser did not report an active tab.", "err");
  }
}

async function checkPastedUrls() {
  const box = $("urls-box"), results = $("urls-results"), button = $("urls-check");
  const addresses = box.value.split(/\s+/).map((a) => a.trim()).filter(Boolean);
  out("urls-out", "");
  if (!addresses.length) {
    out("urls-out", "Paste at least one address first.", "err");
    return;
  }
  const bad = addresses.filter((a) => !/^https?:\/\/.+\..+/.test(a));
  if (bad.length) {
    out("urls-out", `Not a full address: ${esc(bad[0])}`, "err");
    return;
  }

  button.disabled = true; button.textContent = "Testing…";
  results.classList.remove("hidden");
  results.innerHTML = "";
  let reviewable = 0;
  try {
    // One at a time, deliberately: these are real requests to sites the owner
    // does not control, and the shared fetcher's politeness applies per call.
    for (const [position, address] of addresses.entries()) {
      // entries(), not indexOf: two identical pasted addresses both resolved to
      // the first position, so the counter stalled and then jumped.
      out("urls-out", `Testing ${position + 1} of ${addresses.length}…`, "muted");
      let row;
      try {
        const found = await post("/api/probe", { url: address });
        if (!found.reachable) {
          // A family guessed from an address nobody answered is not a detection.
          row = `<div class="srow"><span class="name">${esc(address)}</span>
            <span class="err hint">Did not respond. Check the address, or the site
            may block automated requests.</span></div>`;
        } else {
          reviewable += 1;
          row = `<div class="srow"><span class="name">${esc(address)}</span>
            <span class="chip ${found.implemented ? "" : "off"}">${
              esc(found.implemented ? found.family : `${found.family} — no connector`)}</span>
            <button class="link" data-pick="${esc(address)}">Review</button></div>`;
        }
      } catch (err) {
        row = `<div class="srow"><span class="name">${esc(address)}</span>
          <span class="err hint">${esc(err.message)}</span></div>`;
      }
      results.insertAdjacentHTML("beforeend", row);
      // Bind as each row lands. Binding after the whole batch meant an early
      // click on a visible button silently did nothing.
      results.querySelectorAll("[data-pick]:not([data-bound])").forEach((link) => {
        link.dataset.bound = "1";
        link.addEventListener("click", () => { showSourceDetail(link.dataset.pick); probe(); });
      });
    }
    out("urls-out", reviewable
      ? "Pick one to review and add."
      : "None of these addresses could be checked.", reviewable ? "muted" : "err");
  } finally {
    button.disabled = false; button.textContent = "Check these sites";
  }
}

const FAMILY_LABELS = {
  "shopify-json": "Shopify (products.json)", "magento-graphql": "Magento (GraphQL)",
  "woocommerce-storeapi": "WooCommerce (Store API)", "salla-html": "Salla (HTML)",
  "zid-html": "Zid (HTML)", "hybris-occ": "SAP Hybris (OCC)",
  "custom-json-api": "Custom JSON API", "static-html-table": "Static HTML table",
  "heidelberg-price-matrix": "Heidelberg (price matrix)",
  "datasheet-enrichment": "Datasheet enrichment", "TBD-probe": "Unknown — needs probing",
};

function fillFamilySelects(selected) {
  const options = Object.entries(FAMILY_LABELS)
    .map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`).join("");
  $("f-family").innerHTML = options;
  $("f-fallback").innerHTML = options;
  if (selected) $("f-family").value = selected;
}

function fieldError(id, message) {
  $(id).textContent = message || "";
  $(id).className = message ? "err hint" : "hint";
}

// The settings form lives inside the Add Site choice, whose panel only opens
// when that radio is checked. Every entry point goes through here, so no future
// one can fill a form the owner cannot see. Add Site is the PRICE TRACKING
// path: the other choices check an address and hand over to it.
function showSourceDetail(url) {
  const choice = $("source-addsite");
  if (choice && !choice.checked) {
    choice.checked = true;
    choice.dispatchEvent(new Event("change", { bubbles: true }));
  }
  $("source-detail").classList.remove("hidden");
  if (url !== undefined) $("url").value = url;
  $("source-detail").scrollIntoView({ block: "nearest" });
}

async function probe() {
  showSourceDetail();
  const url = $("url").value.trim();
  fieldError("err-url", "");
  out("add-out", "");
  if (!/^https?:\/\/.+\..+/.test(url)) {
    fieldError("err-url", "Enter a full URL, for example https://shop.example.com");
    return;
  }
  const btn = $("check"); btn.disabled = true; btn.textContent = "Testing…";
  $("probe-out").className = "hint muted";
  $("probe-out").textContent = "Contacting the site and inspecting what it exposes…";
  try {
    lastProbe = await post("/api/probe", { url });
    const s = lastProbe.suggested;
    const tag = lastProbe.implemented
      ? `<span class="chip">Ready: ${esc(lastProbe.family)}</span>`
      : `<span class="chip off">${esc(lastProbe.family)} — no connector yet</span>`;
    $("probe-out").className = "hint";
    $("probe-out").innerHTML =
      `<div>${tag}</div><div class="muted">${
        esc((lastProbe.evidence || []).join(" · ") || lastProbe.notes || "")}</div>` +
      (lastProbe.reachable ? "" :
        `<div class="err">The site did not respond. Check the URL, or the site may block automated requests.</div>`);

    // Prefill from what was DETECTED, so the user confirms rather than guesses.
    fillFamilySelects(s.family);
    $("f-name").value = s.source_name || "";
    $("f-name-ar").value = s.source_name_ar || "";
    $("f-key").value = s.source_key || "";
    $("f-currency").value = s.currency || "";
    $("f-region").value = s.default_region || "*";
    $("f-vat").value = s.vat_mode || "incl";
    $("f-kind").value = s.kind || "product_prices";
    $("f-scope").value = s.scope || "census";
    // The probe suggests a price-capture key. Re-spell it for the chosen kind:
    // a lower_snake catalogue would otherwise be handed an UPPER_SNAKE key and
    // reject it at save time, after the form looked filled in correctly.
    applyAddSystem();
    $("f-fetcher").value = s.fetcher || "http";
    $("add-form").classList.remove("hidden");

    const sample = (lastProbe.evidence || [])[0];
    $("sample").classList.toggle("hidden", !sample);
    $("sample-body").textContent = sample || "";
  } catch (e) {
    $("probe-out").className = "err hint";
    $("probe-out").textContent = "Test failed: " + e.message;
  } finally { btn.disabled = false; btn.textContent = "Test site"; }
}

// ---- which kind of capture a new site belongs to ----------------------------
// TWO CAPTURE MODELS, ONE DATABASE. They used to be two databases as well, and
// this comment said so; M5 collapsed the storage and left the models untouched,
// so the sentence had to change and the choice did not.
//
// Price capture understands products, offers, prices and the history of every
// change. Generic extraction has its own catalogue of sites, datasets and
// fields. A site is registered under one of them, and nothing here converts one
// into the other afterwards — so the choice is asked before the form is filled,
// and the form follows the answer. That is unchanged: sharing a file is not
// sharing a shape.
//
// They do not even spell a key the same way: price keys are UPPER_SNAKE
// (manifest.SourceEntry), generic keys are lower_snake (catalog_models
// .KEY_PATTERN). Validating one against the other would reject a correct key
// with a message about the wrong kind.
const SYSTEMS = {
  store: {
    label: "Add site",
    keyPattern: /^[A-Z][A-Z0-9_]{2,63}$/,
    keyHint: "UPPER_SNAKE_CASE, 3–64 characters.",
    keyError: "Use UPPER_SNAKE_CASE, 3–64 characters, starting with a letter.",
    normalizeKey: (v) => v.trim().toUpperCase(),
    note: "Prices, offers and the full history of every change.",
  },
  general: {
    label: "Add to General",
    keyPattern: /^[a-z][a-z0-9_]{1,63}$/,
    keyHint: "lower_snake_case, 2–64 characters.",
    keyError: "Use lower_snake_case, 2–64 characters, starting with a letter.",
    normalizeKey: (v) => v.trim().toLowerCase(),
    note: "Registered in the General catalogue as a draft. Its datasets and " +
          "fields are described after registering, and none of the price " +
          "settings below apply — General does not read prices.",
  },
};

function addSystem() {
  const picked = document.querySelector("input[name='add-system']:checked");
  return SYSTEMS[picked ? picked.value : "store"] ? picked.value : "store";
}

function applyAddSystem() {
  const which = addSystem();
  const spec = SYSTEMS[which];
  const price = which === "store";
  $("add-system-note").textContent = spec.note;
  const intro = $("add-price-intro");
  if (intro) intro.classList.toggle("hidden", !price);
  ["add-price-only", "add-name-ar-row"].forEach((id) => {
    const el = $(id); if (el) el.classList.toggle("hidden", !price);
  });
  $("add-btn").textContent = spec.label;
  $("err-key").textContent = spec.keyHint;
  $("err-key").className = "hint muted";
  // Re-spell a key that was prefilled for the other system rather than leave a
  // value the form is about to reject.
  const key = $("f-key");
  if (key.value.trim()) key.value = spec.normalizeKey(key.value);
}

async function addGeneralSite(key) {
  const payload = {
    site_key: key,
    display_name: $("f-name").value.trim(),
    base_url: $("url").value.trim(),
    lifecycle: "draft",
  };
  const btn = $("add-btn"); btn.disabled = true; btn.textContent = "Adding…";
  try {
    const r = await post("/api/general/catalog/sites", payload);
    out("add-out", `${icon("material-check", "sm")} Added ${esc(r.site_key)} to General. ` +
      `Describe its datasets in the General workspace — the price list here ` +
      `does not track it.`, "ok icon-label");
    $("url").value = ""; $("add-form").classList.add("hidden");
  } catch (e) {
    out("add-out", `${icon("material-close", "sm")} ${esc(e.message)}`, "err icon-label");
  } finally { btn.disabled = false; btn.textContent = SYSTEMS[addSystem()].label; }
}

async function addSite() {
  const spec = SYSTEMS[addSystem()];
  const key = spec.normalizeKey($("f-key").value);
  fieldError("err-key", ""); fieldError("err-name", "");
  if (!spec.keyPattern.test(key)) { fieldError("err-key", spec.keyError); return; }
  if (!$("f-name").value.trim()) {
    fieldError("err-name", "An English display name is required."); return;
  }
  if (addSystem() === "general") return addGeneralSite(key);
  const payload = {
    source_key: key, source_name: $("f-name").value.trim(),
    source_name_ar: $("f-name-ar").value.trim(),
    base_url: $("url").value.trim(), family: $("f-family").value,
    fetcher: $("f-fetcher").value, currency: $("f-currency").value.trim(),
    default_region: $("f-region").value.trim() || "*", vat_mode: $("f-vat").value,
    // "manual", never the route's default `daily` (app.py, `form.get("cadence", ...)`):
    // when it runs is decided on the Schedules page (#1631, his option (c)).
    cadence: "manual", kind: $("f-kind").value, scope: $("f-scope").value,
    auth_required: $("f-auth").checked, active: false,
    fallback_families: [...$("f-fallback").selectedOptions].map((o) => o.value),
    identity: {
      primary: $("f-id-primary").value, fallback: $("f-id-fallback").value,
      composite_fields: $("f-id-composite").value.split(",").map((s) => s.trim()).filter(Boolean),
      canonical_url_strip_query: $("f-id-strip").checked,
      on_ambiguous: $("f-id-ambiguous").value,
    },
  };
  const btn = $("add-btn"); btn.disabled = true; btn.textContent = "Adding…";
  try {
    const r = await post("/api/sources", payload);
    await loadSources();
    showView("run");
    out("add-out", `${icon("material-check", "sm")} Added ${esc(r.source_key)}`, "ok icon-label");
    $("url").value = ""; $("add-form").classList.add("hidden");
  } catch (e) {
    out("add-out", `${icon("material-close", "sm")} ${esc(e.message)}`, "err icon-label");
  } finally { btn.disabled = false; btn.textContent = SYSTEMS[addSystem()].label; }
}

// ---- current tab ------------------------------------------------------------
async function loadCurrentSite() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const box = $("current");
  const url = tab && tab.url;
  if (!url || !/^https?:/.test(url)) { box.classList.add("hidden"); return; }
  try {
    const r = await api("/api/resolve?url=" + encodeURIComponent(url));
    box.classList.remove("hidden");
    if (r.matched && r.implemented) {
      box.innerHTML = `<div class="row"><span>You're on <b class="name content">${
        esc(r.source_name)}</b></span><button id="sel-cur" class="ghost">Select it</button></div>`;
      $("sel-cur").addEventListener("click", () => {
        state.selected.add(r.source_key); renderSites();
      });
    } else if (r.matched) {
      box.innerHTML = `<span>You're on <b class="name content">${esc(r.source_name)}</b> — <span class="chip off">not supported yet</span></span>`;
    } else {
      box.innerHTML = `<div class="row"><span class="muted">This tab isn't one of your sites.</span>
        <button id="add-cur" class="ghost">Add it</button></div>`;
      $("add-cur").addEventListener("click", () => {
        showView("source"); $("url").value = url; probe();
      });
    }
  } catch (_) { box.classList.add("hidden"); }
}

// ---- starting the engine from the panel -------------------------------------
// The reply can be "started but not yet answering" (a cold interpreter), so the
// button's promise is not the source of truth — the poll below is. The button
// only ever claims what a probe confirmed.
async function startEngineFromPanel() {
  // NOT WHILE AN UPGRADE RUNS, from any of the three Start buttons (Run, Jobs,
  // Schedules). While the file still reads behind the host refuses at once; once
  // the last migration commits it does not refuse -- it scans the file and starts
  // an engine that scans it twice more, beside the upgrade's own last scans. Run's
  // line says why; the banners send him there.
  if (upgradeRunning) {
    $("engine-note").textContent = "Upgrading the database…";
    return;
  }
  // NOR WHILE A RESTART RUNS, its whole wait included (#1517, from #1810's review). Its own
  // successor is being launched, and a second launch beside it is a second engine on
  // the same file (#1810's review). The restart takes Run's Start and the banners
  // offer none while it runs; this is the one place every Start passes through, so a
  // control it did not take -- a banner drawn the moment before -- is refused too.
  if (restartRunning) {
    $("engine-note").textContent = RESTART_UNDER_WAY;
    return;
  }
  const button = $("engine-start");
  const note = $("engine-note");
  button.disabled = true;
  button.textContent = "Starting…";
  clearRuntimeIssue();
  const started = Date.now();
  try {
    await startEngine();
    // Sixty seconds, not fourteen. A cold interpreter opening two databases is
    // slower than the old budget allowed, so the panel used to give up while
    // the engine was still coming up and then blame the installation.
    for (let attempt = 0; attempt < 60; attempt += 1) {
      const engine = await probeEngine();
      if (engine.running) { await render(); return; }
      if (attempt === 8) note.textContent = "Still starting — first run of the day is slower.";
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
    note.textContent = "The engine was started and is still not answering. " +
      "Check again in a moment; if it stays quiet, open Logs.";
  } catch (err) {
    // ONE branch used to print "the launcher is not installed" for every
    // failure — including a cold start that simply took longer than five
    // seconds, on a machine where everything was installed and working. Each
    // failure now says what it actually is, and none of them says "terminal":
    // the owner does not use one, so an instruction to open one is not a next
    // step, it is a dead end.
    const kind = err && err.kind;
    setRuntimeIssue(err);
    if (kind === "startup_blocked") {
      note.textContent = "The engine found a setup problem. Fix the issue shown below, then try again.";
    } else if (kind === "database_upgrade_failed") {
      note.textContent = "The database could not be upgraded. The reason is shown below.";
    } else if (kind === "absent") {
      note.textContent = "Chrome cannot find the ScrapeX helper on this machine — " +
        "open Setup below for the one-time install.";
    } else if (kind === "forbidden") {
      // The panel knows its OWN id, and the engine can write it into the
      // helper — so the repair is a request, not a reinstall. It needs the
      // engine reachable over HTTP, which is a different road from the helper
      // and is usually open when this fault happens.
      note.textContent = "The helper does not recognise this extension yet — re-linking…";
      try {
        const r = await raw("/api/native-host/register", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({extension_id: chrome.runtime.id}),
        });
        const body = await r.json();
        note.textContent = r.ok
          ? body.message
          : "Could not re-link automatically — open Setup below for the one-time install.";
      } catch (relinkError) {
        note.textContent = "The helper does not recognise this extension, and the " +
          "engine is not reachable to fix it — open Setup below.";
      }
    } else if (kind === "crashed") {
      note.textContent = "The helper started and stopped. Open Logs to see why — " +
        "nothing is lost, and the engine can still be started from Windows.";
    } else if (kind === "refused") {
      note.textContent = "The helper could not start the engine: " + (err.message || "") +
        " — Check again, or open Logs.";
    } else if (kind === "timeout") {
      // NOT "CHECK SETUP". A helper that is not installed is `absent`, above; this
      // one gave no answer -- most often because it scans the whole database before
      // it starts anything (`transport.js`) and that outran its budget.
      note.textContent = `No answer from the helper${waitedSince(started)}. The engine ` +
        "may still be starting — press Check again in a few seconds.";
    } else if (!kind) {
      note.textContent = "The engine is taking longer than usual to answer. " +
        "It may still be starting — press Check again in a few seconds.";
    } else {
      note.textContent = "The engine did not start: " + (err.message || kind) +
        " — press Check again, or open Logs.";
    }
  } finally {
    button.disabled = false;
    button.textContent = "Start engine";
  }
}

// The five ways a call to the native host can fail, each said as itself.
// transport.js tags four of them on `err.kind` (absent / forbidden / crashed /
// timeout); the fifth is a host that ANSWERED and refused, which arrives as a
// plain Error carrying the host's own detail and no kind. Collapsing them into
// one sentence is precisely how "the launcher is not installed" got printed on
// a machine where the launcher was installed and answering — see transport.js.
// Callers add their own remedy; this names only the cause, so the two controls
// cannot drift into two different diagnoses of the same failure.
function hostFailureReason(err) {
  const kind = err && err.kind;
  if (kind === "absent") return "Chrome cannot find the ScrapeX helper on this machine";
  if (kind === "forbidden") return "the helper does not recognise this extension yet";
  if (kind === "crashed") return "the helper started and stopped";
  if (kind === "timeout") return "the helper did not answer in time — it may still be starting";
  return (err && err.message) || "the helper refused without saying why";
}

// ---- start with Windows ------------------------------------------------------
// One launcher file on the machine decides it; the native host is the only
// hand that reaches it, so without the host the control honestly says why it
// cannot help instead of pretending a toggle exists.
async function renderAutostart() {
  const state = $("autostart-state");
  const toggle = $("autostart-toggle");
  const offer = $("setup-autostart");
  try {
    const s = await autostartStatus();
    state.textContent = s.installed
      ? "Start with Windows: on — the engine comes up at logon."
      : "Start with Windows: off — after a reboot the engine waits for you.";
    toggle.textContent = s.installed ? "Turn off" : "Turn on";
    toggle.classList.remove("hidden");
    // try/finally with no catch made this the quietest control in the panel:
    // SET_AUTOSTART answering ok:false (Defender blocking the Startup folder,
    // a redirected profile) rejected, the throw unwound past renderAutostart(),
    // and the label went on reading "off". The owner clicked, the button
    // flickered, and nothing happened and nothing was said.
    toggle.onclick = async () => {
      toggle.disabled = true;
      try {
        await setAutostart(!s.installed);
        renderAutostart();
      } catch (err) {
        state.textContent = "Start with Windows: could not be changed — " +
          hostFailureReason(err) + ".";
      } finally {
        toggle.disabled = false;
      }
    };
    if (offer) {
      offer.classList.toggle("hidden", s.installed);
      offer.onclick = async () => {
        offer.disabled = true;
        try {
          await setAutostart(true);
          renderAutostart();
        } catch (err) {
          state.textContent = "Start with Windows: could not be turned on — " +
            hostFailureReason(err) + ".";
        } finally {
          offer.disabled = false;
        }
      };
    }
  } catch (err) {
    // Only `absent` means "not installed". A `forbidden` (the extension was
    // reloaded from another folder, so the helper's allowlist no longer names
    // it) and a `timeout` (a cold start) were both reported here as a missing
    // install, and Setup repairs neither — it sends the owner to fix a
    // component that is working.
    state.textContent = (err && err.kind) === "absent"
      ? "Start with Windows: needs the one-time launcher install (Setup)."
      : "Start with Windows: unavailable — " + hostFailureReason(err) + ".";
    toggle.classList.add("hidden");
    if (offer) offer.classList.add("hidden");
  }
}

let autostartLoaded = false;
let autostartLoadPromise = null;

function maybeRenderAutostart() {
  const setupVisible = currentViewName() === "run" && !$("setup").classList.contains("hidden");
  const settingsVisible = currentViewName() === "settings"
    && !$("s-engine").classList.contains("hidden");
  if ((!setupVisible && !settingsVisible) || autostartLoaded) return autostartLoadPromise;
  if (!autostartLoadPromise) {
    autostartLoadPromise = renderAutostart()
      .catch(() => {})
      .finally(() => {
        autostartLoaded = true;
        autostartLoadPromise = null;
      });
  }
  return autostartLoadPromise;
}

// ---- shell ------------------------------------------------------------------
let runDestinationPromise = null;
let runDestinationLoadedFor = -1;

async function loadRunDestination() {
  if (currentViewName() !== "run" || !state.engineUp) return null;
  if (runDestinationLoadedFor === backendGeneration()) return runDestinationPromise;
  if (runDestinationPromise) return runDestinationPromise;
  const generation = backendGeneration();
  runDestinationPromise = Promise.all([
    loadCurrentSite(), loadSources(), loadOutputs(), pollJob(),
  ]).then((result) => {
    if (generation === backendGeneration()) runDestinationLoadedFor = generation;
    return result;
  }).catch((error) => {
    if (!pageController.signal.aborted && generation === backendGeneration()) {
      const message = $("run-blocked");
      if (message) message.textContent = error && error.message
        || "Run data could not be loaded.";
    }
    return null;
  }).finally(() => {
    runDestinationPromise = null;
  });
  return runDestinationPromise;
}

async function render() {
  // Before anything is loaded or offered: a panel that cannot work half of what
  // it is showing should say so at the top of the screen, not after the click.
  // updateEngineState owns the health check, the version report, and the
  // generation guard around both, so the Engine page's Check again and this
  // whole-panel render cannot disagree about what was asked or answered.
  const engine = await updateEngineState();
  if (engine.cancelled) return engine;
  $("setup").classList.toggle("hidden", engine.running);
  runDestinationLoadedFor = -1;
  if (!engine.running) {
    clearTimeout(pollTimer);
    renderMiniplayer(null);
    $("sites").innerHTML = `<div class="srow"><span class="muted">Start the engine to see your sites.</span></div>`;
  }
  refreshRunButton();
  if (currentViewName() === "run" && engine.running) loadRunDestination();
  maybeRenderAutostart();
  return engine;
}

// ---- runtime repair, in the panel ------------------------------------------
//
// Restart and Upgrade lived only on the web Settings page. The panel is the
// application, so it was sending the owner to another surface to perform the
// most important thing they can do to a stuck engine — and the version notice
// had to name that surface in words, which is how the gap surfaced.
//
// Deliberately plain fetch and no `api()`: these two must work on the day the
// engine is otherwise unhappy, which is the only day they are wanted. api()
// throws on a non-2xx, and a 404 here is not a failure to report but a fact to
// explain — an engine that started before these endpoints existed.

// HOW LONG A RESTART IS ALLOWED TO TAKE, DERIVED FROM THE ENGINE AND NOT CHOSEN.
// This was 30 attempts at one second, and the engine gives ITSELF far longer:
// the helper waits PORT_FREE_TIMEOUT_S = 30 s for the old process to release the
// port and ENGINE_UP_TIMEOUT_S = 90 s for the successor to answer
// (scrapex/relaunch.py), after a 1.5 s bow-out so the reply is delivered before
// the exit (scrapex/webui/app.py). That is 121.5 s of restart that the engine
// considers entirely normal, against a panel that declared failure at 30.
//
// So the panel said "The engine has not answered in 30 seconds" over a restart
// that was still legitimately running, and re-enabled the button under it --
// inviting a second restart into the middle of the first. It is the same shape
// as the backup the panel called failed 94 seconds before it finished: only the
// side doing the work may bound the work (R-48 rule 2).
//
// 125 rather than 122 leaves the ceiling above the engine's own, so the engine
// is always the one that gives up first and can say why.
const RESTART_CONFIRM_ATTEMPTS = 125;

// WHAT A RESTART SAYS WHILE IT WAITS, in one place: the Engine page's note, and the
// Jobs and Schedules banners that offer Open Engine instead of Start while it runs
// (#1517; the words are on the Engine page's study, #1556). EACH STATE OF THE WAIT SAYS
// ITS OWN SENTENCE, his word at that study's stage 6: one sentence for all of them was
// false in one or another. The banners are not redrawn as it moves, so theirs is true
// of every state.
const RESTART_UNDER_WAY = "Restarting the engine…";
const RESTART_OLD_ENGINE_ANSWERS = "The current engine is still answering.";
const RESTART_NO_ENGINE_ANSWERS = "Waiting for the new engine to start.";
const RESTART_AN_ENGINE_ANSWERS = "An engine is answering, but it is not confirmed as the new one.";
const RESTART_SEE_THE_ENGINE_PAGE = "See the Engine page for the restart's progress.";

// HOW RECENT AN ANSWER MUST BE FOR THE RESTART'S NOTE AND ITS TWO-MINUTE ENDING TO SAY
// AN ENGINE "IS STILL ANSWERING" (#1517). One probe running out of its deadline is a
// busy engine -- his `/api/health` measured 1.92-2.21 s against `engineHealth`'s
// 2.5 s before #1770 cut it to about 0.2 s (#1764), and an engine busy with other
// work can be slow again -- and must not turn two minutes of answers into "has
// not answered". Four deadlines without an answer is an engine that has stopped
// answering, and the ending asks the database check instead.
const RESTART_ANSWER_STILL_FRESH_MS = 4 * STARTUP_DEADLINES.engineHealth;

// WHEN THE PROCESS ANSWERING `/api/health` STARTED SERVING, which is what tells
// one engine from the next across a restart (#1517): a successor seals later.
// `null` for an engine too old to report it, and for the one whose provenance
// check failed (scrapex/provenance.py `report`).
function sealedAtOf(health) {
  const stamp = health && health.build && health.build.sealed_at;
  return typeof stamp === "string" && stamp ? stamp : null;
}

// THE UPDATE POLL, BOUNDED BY THE ENGINE'S OWN NUMBER AND NOT BY A GUESS.
// `scrapex/release.py` sets `DOWNLOAD_TIMEOUT_S = 900.0` and says why in its own
// words -- "~70 MB over somebody's home connection, and failing a real download
// at four minutes would be worse than waiting". At three seconds an attempt,
// 310 attempts is AT LEAST 930 s: above the engine's 900, so the engine is
// always the side that gives up first and can say why. That is `R-48` rule 2,
// and it is the same arithmetic as `RESTART_CONFIRM_ATTEMPTS` above -- 125 over
// the engine's 122.
//
// AT LEAST, AND NOT 930 EXACTLY, which the first version of this note claimed.
// Each turn is the 3 s sleep PLUS the request, and the request has its own 8 s
// bound (`STARTUP_DEADLINES.updateReport`), so the real ceiling is anywhere
// from 930 s to about 3410 s. A derivation stated as an equality when it is a
// floor is a number nothing verifies, which is the shape `R-36` is about.
//
// AND THE COMPARISON ITSELF DOES NOT HOLD, which is the sharper correction.
// `DOWNLOAD_TIMEOUT_S` is handed to `httpx.Client(timeout=...)` and httpx
// applies it PER PHASE; for a stream the governing phase is `read` -- the
// longest gap between chunks, not the elapsed time. 70 MB arriving steadily at
// 20 KB/s takes about 3500 s and never trips it, which is above this poll's own
// ceiling. So the engine is NOT guaranteed to give up first, and two sentences
// of `R-48` arithmetic that said it was were comparing an elapsed bound against
// an idle one.
//
// WHAT ACTUALLY MAKES THIS SAFE is the sentence rather than the arithmetic:
// running out says the panel stopped watching and never announces a failure.
// That is the guarantee to keep, and the reason a later reader must not
// "improve" the exhaustion message into a verdict.
//
// AND RUNNING OUT IS NOT A FAILURE HERE. The panel stops WATCHING; the engine
// keeps downloading on its own thread. So the sentence at the end says where to
// look rather than announcing a failure that has not happened -- which is the
// defect `OP-116` was: sixty attempts exhausted and "the engine has not come
// back" about an engine that had.
const ENGINE_UPDATE_POLL_MS = 3000;
const ENGINE_UPDATE_POLL_ATTEMPTS = 310;

// THREE, so a run of ~9 s of silence is what it takes to say so. One lost turn
// is a request that ran long; three in a row is a pattern. Below this the last
// good sentence stands, which is a truer record than a doubt printed over a
// percentage that was right nine seconds ago.
const ENGINE_UPDATE_QUIET_TURNS = 3;

// NOT "THE ENGINE STOPPED", which is a fact this panel cannot establish from a
// request that did not come back, and not a pointer at "its own log" -- the
// panel has no surface showing the engine's process log, so the sentence that
// said so was directing him at nothing. `Check again` is a real control, on
// this screen, enabled, and it asks the engine directly.
const ENGINE_UPDATE_NOT_ANSWERING =
  "The engine has not answered the last few checks. It may still be "
  + "downloading — press Check again to ask it directly.";

const ENGINE_TOO_OLD =
  "This engine started before these actions existed, so it does not have them " +
  "yet, so it cannot be asked to replace itself from here. ScrapeX does this " +
  "on its own once the updater is installed; that work is under way.";

// How long he has been waiting, in his units, measured by the panel's own clock
// so it cannot disagree with what he sat through. Nothing under a minute: a
// sentence saying "after 0 minutes" is noise.
function waitedSince(started) {
  const minutes = Math.round((Date.now() - started) / 60000);
  return minutes < 1 ? "" : ` after ${minutes} minute${minutes === 1 ? "" : "s"}`;
}

// THE HOST DID NOT SAY NO; IT DID NOT ANSWER. `timeout` is no answer in the
// budget (or a Chrome error `transport.js` cannot name), and `crashed` is a host
// that stopped before replying, which can be halfway through. Neither is a verdict on the database, and
// reading them as one is how a backed-up, migrated warehouse was reported "not
// changed" (#1706). So these two re-read it rather than report it.
const UPGRADE_NO_ANSWER = ["timeout", "crashed"];
// ONE UPGRADE AT A TIME. The issue card draws its own Upgrade button, on Run and in
// Settings, and every press copies the whole warehouse before it waits for the
// write lock -- for up to five minutes of waiting now, not five seconds.
let upgradeRunning = false;
// AND NONE WHILE A RESTART RUNS (#1517) -- no upgrade and no Start, a protection #1810's
// review demonstrated with real processes (issuecomment-6413387526), which he kept as
// one on #1556: one flag for the restart's whole wait, the database check after its two
// minutes included. The wait now lasts until a different engine answers, about 50 s on his
// machine (#1793), and the successor's launch upgrades a database that is only behind
// on its way up (`cli._cmd_ui`). Re-entering the Database page in that wait turned
// Upgrade database back on, and Check again in its dark draws the Start buttons:
// either pressed then is a second writer, or a second engine, on the same file.
let restartRunning = false;

async function upgradeDatabaseFromPanel() {
  if (upgradeRunning) return;
  upgradeRunning = true;
  const note = $("runtime-note");
  const upgrade = $("runtime-upgrade");
  const actionButtons = [upgrade, $("runtime-restart"), $("runtime-check-action"),
    $("engine-start"), $("setup-recheck"), $("engine-recheck"),
    ...document.querySelectorAll("[data-runtime-upgrade]")]
    // ONLY WHAT IS LIVE NOW, so `finally` gives back only what this took: a Start
    // still scanning holds its own button, and its own `finally` releases it.
    .filter((button) => button && !button.disabled);
  // `#runtime-note` is on the Database page and `#engine-note` on Run; each
  // sentence below is whole on its own, because neither page shows the other.
  const tell = (text) => {
    note.textContent = text;
    const engineNote = $("engine-note");
    if (engineNote) engineNote.textContent = text;
  };
  const started = Date.now();
  actionButtons.forEach((button) => { button.disabled = true; });
  tell("Upgrading the database…");
  try {
    let result;
    let httpAnswered = false;
    try {
      // `raw`, so the 404 below is still readable AND the request is bounded.
      const response = await raw("/api/databases/upgrade", {method: "POST"});
      if (response.status !== 404) httpAnswered = true;
      if (response.status === 404) throw Object.assign(new Error("old engine"), {kind: "old_engine"});
      if (!response.ok) {
        let detail = `The upgrade failed (HTTP ${response.status}).`;
        try { detail = (await response.json()).detail || detail; } catch (_) {}
        throw Object.assign(new Error(detail), {kind: "database_upgrade_failed"});
      }
      result = await response.json();
    } catch (httpError) {
      // If the engine is down, the native host is still alive and can perform
      // the same forward-only migration. This is the missing repair path that
      // left the owner staring at a dead Restart button.
      if (httpAnswered) throw httpError;
      // AN ENGINE THAT TOOK THE REQUEST AND HAS NOT ANSWERED IS UPGRADING. Asking
      // the native host now would start a second upgrade beside the first, under
      // the one write lock (CLAUDE.md), so its silence is read like the host's.
      if (isTimeoutError(httpError)) {
        throw Object.assign(new Error(httpError.message), {kind: "timeout"});
      }
      result = await upgradeDatabase();
    }
    clearRuntimeIssue();
    note.textContent = result.message || "The database is up to date.";
    const engineNote = $("engine-note");
    if (engineNote) {
      engineNote.textContent = `${note.textContent} Start the engine again.`;
    }
    await render();
  } catch (err) {
    if (UPGRADE_NO_ANSWER.includes(err && err.kind)) {
      await rereadAfterSilentUpgrade(tell, waitedSince(started), err);
      return;
    }
    setRuntimeIssue(err);
    // THE REASON IN THE SENTENCE, NOT "SHOWN ABOVE". Neither page this is written
    // to has the issue card above it: `#runtime-error` is in Settings and
    // `#engine-error` sits BELOW `#engine-note` on Run. And "not changed" only
    // where the host never ran: an answered failure can arrive after the
    // migration (`native.upgrade_database`), so it is said in the host's words.
    const reason = ["absent", "forbidden"].includes(err && err.kind)
      ? `The database was not changed: ${hostFailureReason(err)}.`
      : issueCopy(err).body;
    tell(reason.charAt(0).toUpperCase() + reason.slice(1));
  } finally {
    upgradeRunning = false;
    actionButtons.forEach((button) => { button.disabled = false; });
    // AND ANY CARD DRAWN MID-WAIT, which `renderIssueInto` drew with its button down.
    document.querySelectorAll("[data-runtime-upgrade]")
      .forEach((button) => { button.disabled = false; });
  }
}

// What the panel can still say when the upgrade went silent: ask the host what
// the database IS now, with the same CHECK_STARTUP the engine's start asks, and
// say that. Upgraded, still behind, something else wrong, or nothing known.
async function rereadAfterSilentUpgrade(tell, waited, silenceError) {
  const silence = silenceError && silenceError.kind;
  // SETTINGS HAS NO LINE OF ITS OWN for an upgrade's outcome -- the sentence goes to
  // the Database page and Run -- so where the database is NOT upgraded, its card
  // keeps saying the upgrade went unanswered, as it did before this change. Only the
  // card under Run's sentence goes: it asks for the press that sentence says to hold.
  const settle = () => {
    renderIssueInto($("engine-error"), null);
    renderIssueInto($("runtime-error"), silenceError);
  };
  tell(`No answer from the upgrade${waited}. Checking the database…`);
  try {
    const found = await checkStartup();
    const engine = (found.databases || {}).engine || {};
    // `ok` on the ANSWER is "nothing blocks a start", which a Missing database
    // also passes; only the database's own `ok` is "healthy".
    if (!engine.ok) {
      settle();
      tell(`No answer from the upgrade${waited}, and the database check reports: `
        + `${engine.status || "unknown"}. ${engine.action || ""}`.trim());
      return;
    }
    clearRuntimeIssue();
    tell(`No answer from the upgrade${waited}, but the database is now at `
      + `v${engine.schema_version} and healthy.`);
    await render();
  } catch (checkError) {
    const kind = checkError && checkError.kind;
    const behind = kind === "startup_blocked" && checkError.action === "upgrade_database";
    // A HOST THAT TIMED OUT MAY NOT HAVE EXITED. It may still be copying, and a
    // read beside it sees the file as it was, so pressing again is not the next
    // step until it has had time. Only a host that stopped (`crashed`) is done.
    const wait = "The upgrade may still be running: wait a few minutes before "
      + "pressing Upgrade database again.";
    if (behind && silence === "timeout") {
      settle();
      const engine = (checkError.databases || {}).engine || {};
      tell(`No answer from the upgrade${waited}, and the database is still at `
        + `v${engine.schema_version}. ${wait}`);
    } else if (behind) {
      // The engine's own sentence: it names both versions and the button.
      const engine = (checkError.databases || {}).engine || {};
      tell(`No answer from the upgrade${waited}, and the database is still behind. `
        + (engine.action || checkError.message));
    } else if (kind === "timeout") {
      settle();
      tell(`No answer from the upgrade${waited}, and the database check did not `
        + `answer either. ${wait}`);
    } else if (["absent", "forbidden", "crashed"].includes(kind)) {
      tell(`No answer from the upgrade${waited}, and the database could not be `
        + `checked: ${hostFailureReason(checkError)}.`);
    } else {
      setRuntimeIssue(checkError);
      tell(`No answer from the upgrade${waited}, and the database check found a `
        + `problem: ${issueCopy(checkError).body}`);
    }
  }
}

function wireRuntimeRepair() {
  const note = $("runtime-note");
  const restart = $("runtime-restart");
  const upgrade = $("runtime-upgrade");
  if (!note || !restart || !upgrade) return;

  // THE BUTTON AND ITS SENTENCE ARE NOW ON DIFFERENT SCREENS, which is the one
  // thing this move could quietly break. `#runtime-restart` is on the Engine
  // screen; `#runtime-note` followed `#runtime-upgrade` to the Database page,
  // which is where it is still shared from. Writing only one node would put a
  // restart message on a screen the reader is not looking at -- the defect this
  // whole change exists to end, rebuilt one layer down.
  //
  // `reason` IS NOT DECORATION, and pressing the button is how that was found.
  // Four of these sentences end in "the reason is shown above": true in
  // Settings, where `setRuntimeIssue` paints `#runtime-error` immediately above
  // this line, and FALSE on the Engine screen, which has no such card. So each
  // screen gets the form that is true where it is read -- Settings keeps the
  // pointer beside the card, the Engine screen carries the reason itself.
  //
  // Unhidden as it is filled: an empty status line under the actions reads as a
  // control that did nothing.
  //
  // AND RUN'S LINE, beside the Start a restart now holds for its whole wait, as an
  // upgrade does (`tell`); without it a refusal or an ending was nowhere on Run, and
  // what it last said outlived the restart. Run's line sits above Run's own issue
  // card, so it takes the form that carries its reason -- except where a sentence
  // names Restart, which is on the Engine page and not on Run (`run`).
  const say = (text, reason = "", run = reason || text) => {
    note.textContent = text;
    const line = $("engine-note");
    if (line) line.textContent = run;
    const here = $("engine-restart-note");
    if (!here) return;
    here.textContent = reason || text;
    // AND ONLY ON SCRAPEX ENGINE'S OWN SCREEN. Every engine shares this view, and
    // the outcome now waits for the successor -- up to two minutes and more -- so
    // a reader can have opened a candidate by then, whose screen has no Restart
    // to press. Reopening ScrapeX Engine shows it (`renderEngineDetail`).
    here.classList.toggle("hidden", !(reason || text) || !theInstalledEngineIsOnScreen());
  };

  upgrade.addEventListener("click", upgradeDatabaseFromPanel);

  restart.addEventListener("click", async () => {
    restartRunning = true;
    updateEngineStatus();
    [restart, upgrade, $("runtime-check-action")].filter(Boolean)
      .forEach((button) => { button.disabled = true; });
    // AND START AND CHECK AGAIN, as an upgrade holds them (`upgradeDatabaseFromPanel`):
    // a Start in the wait is a second engine beside the successor, and Check again in
    // the dark draws one (#1810's review). And the Engine page's Run
    // diagnostics, the twin of the Settings button held above: in the dark it says
    // "Start the engine", and its output stays standing above the outcome. Only what
    // is live now, so the ending gives back only what this took.
    const held = [$("engine-start"), $("setup-recheck"), $("engine-recheck"),
      $("engine-diagnostics")].filter((button) => button && !button.disabled);
    held.forEach((button) => { button.disabled = true; });
    // EVERY ENDING GOES THROUGH HERE, so the flag that keeps Start and Upgrade
    // database down while the restart runs cannot outlive it.
    const release = () => {
      restartRunning = false;
      updateEngineStatus();
      [restart, upgrade, $("runtime-check-action"), ...held].filter(Boolean)
        .forEach((button) => { button.disabled = false; });
      // WHAT FAILED IN THE DARK GOES FIRST, on screen or off: with the flag down, these
      // pages would draw it as "The engine did not answer", a false alert at a good
      // ending, until their next read says otherwise.
      jobsPage.failure = null;
      schedulesPage.failure = null;
      // AND THE PAGES WHOSE WORDS READ THE FLAG read again, now that it has ended -- the
      // way entering them reads (`showView`). Jobs and Schedules offered Open Engine
      // instead of Start. The Database page held Upgrade database down and stopped
      // promising it, and the button given back above may have nothing to apply: the
      // successor may just have upgraded the schema.
      const open = currentViewName();
      if (open === "jobs") loadJobs();
      if (open === "schedules") schedulesPage.loading = loadSchedulesPage({ sourcesToo: true });
      if (open === "database") loadDatabase();
    };
    say("Checking the database before restarting…");
    clearRuntimeIssue();
    // IS THERE AN ENGINE TO RESTART AT ALL. The POST below cannot tell: a
    // refused connection and an engine leaving mid-answer both arrive as one
    // thrown fetch, and that throw was read as success -- so with nothing
    // running, the panel announced a restart and waited two minutes for an
    // engine nobody was starting (#1094). Asked first, because it is cheap and
    // the check below is not.
    try {
      await raw("/api/health", {cache: "no-store"});
    } catch (probeError) {
      // THE SCREEN SAYS SO TOO. Nothing has read the engine since it went, so the ending
      // would draw a green "Running" from `state` over this note. A refused engine is
      // gone: the screen is drawn as the failed ending draws it, which draws the Start
      // this note points at (#1861). A DEADLINE IS NOT THE DARK: a slow engine is still
      // serving, so only the status is read again. `render()` would take it for gone, and
      // offer a Start beside its job runner and stop polling its jobs -- unless that read
      // finds it gone, as it can 2.5 s later. GONE IS A REFUSED CONNECTION, as it is the
      // dark for the poll below; an engine that answers at all, even refusing, is
      // `reachable` (engine.js), and a cancelled read is read again like a slow one. A
      // redraw that fails must not keep back the buttons.
      let gone = probeError instanceof TypeError;
      try {
        if (!gone) {
          const engine = await updateEngineState();
          gone = !engine.cancelled && !engine.timedOut && !engine.reachable;
        }
        if (gone) {
          await render();
          await renderEngines();
        }
      } catch (error) {
        markStartup("restart-redraw-failed",
                    {message: (error && error.message) || "unknown"});
      }
      say(!gone
        ? "The engine did not answer, so Restart was not sent. Press Check again to ask it."
        : "No engine is running, so there is nothing to restart. Start it on the Run page.");
      release();
      return;
    }
    // Check the CURRENT build's database expectations before asking the old
    // process to leave. Without this gate, a newer process could die during
    // startup and the panel would only be able to say "two minutes".
    const checking = Date.now();
    // NO DURATION. "A few seconds" was about 50 on his machine (#1793). This opens the
    // note, and the poll adds what it finds to it, one sentence for each state.
    let before = RESTART_UNDER_WAY;
    try {
      await checkStartup();
    } catch (startupError) {
      const nativeFailureKinds = ["absent", "forbidden", "crashed", "timeout"];
      if (!nativeFailureKinds.includes(startupError && startupError.kind)) {
        setRuntimeIssue(startupError);
        say("Restart was not attempted. Fix the issue shown above first.",
            "Restart was not attempted: " + issueCopy(startupError).body);
        release();
        return;
      }
      // The engine is already reachable in this path, so HTTP restart remains
      // useful even when the native helper is unavailable or slow. SLOW IS NOT
      // UNAVAILABLE: the check scans the whole file, and its budget running out
      // says that and no more.
      before = startupError.kind === "timeout"
        ? `The database check did not answer${waitedSince(checking)} — restarting through the engine.`
        : "Native helper unavailable — restarting through the engine.";
    }
    say(before);
    // WHICH ENGINE IS ASKED TO LEAVE, read just before it is asked (#1517). It
    // answers the POST below and goes on answering for 1.5 s after it (`bow_out`,
    // scrapex/webui/app.py), and the poll asks after one -- so the first answer
    // the poll gets is the leaving engine's. Taking it for its successor's said
    // "The engine is back." about the engine that was leaving, and painted what
    // that engine said. `build.sealed_at` is the moment a process started serving
    // (scrapex/provenance.py), so the successor is the answer whose value differs.
    // Read HERE and not from the probe above, because the database check between
    // them can take minutes. `null` -- an engine too old to report it, or no
    // answer -- leaves the poll to wait until it has seen the engine go dark.
    let leaving = null;
    try {
      const asked = await raw("/api/health", {cache: "no-store"});
      if (!asked.ok) throw new Error(`HTTP ${asked.status}`);
      leaving = sealedAtOf(await asked.json());
    } catch (error) {
      // NOT SWALLOWED: the poll falls back to the weaker test, the dark, and the
      // trace says why -- the same record `askWhichWarehouse` leaves.
      markStartup("restart-identity-unknown",
                  {message: (error && error.message) || "unknown"});
    }
    // A thrown fetch is the SUCCESS path — the engine exits mid-answer and the
    // socket dies. An answered fetch that is not ok is the opposite, and the
    // first version of this treated both the same: it looked only for 404 and
    // let every other status fall through to the health poll, which of course
    // succeeded, because the engine had never gone anywhere. The owner pressed
    // the button, read "The engine is back.", and nothing had happened. The
    // engine had in fact answered 500 with a precise reason, and the panel
    // threw it away.
    let refused = null;
    try {
      // `raw`: a 404 here means an engine too old to know the route, which is a
      // different answer from a failure and must stay distinguishable.
      const asked = await raw("/api/engine/restart", {method: "POST"});
      if (asked.status === 404) refused = ENGINE_TOO_OLD;
      else if (!asked.ok) {
        let detail = `The engine refused (HTTP ${asked.status}).`;
        try { detail = (await asked.json()).detail || detail; } catch (_) {}
        refused = detail;
      }
    } catch (_) { /* the socket died: it is going down, which is the point */ }
    if (refused) {
      const error = Object.assign(new Error(refused), {kind: "refused"});
      setRuntimeIssue(error);
      say("Restart was refused. The reason is shown above.",
          "Restart was refused. " + refused);
      release();
      return;
    }
    // Poll until it answers again, then re-render so every version and status
    // on this screen comes from the engine that is now running.
    let attempts = 0;
    // A probe can outlast the 1 s interval (a refused connection measured up to
    // 2 s here), so ticks overlap, and each one that finished after the last
    // ran the whole ending: up to three two-minute scans at once. One ends it.
    let settled = false;
    // WHAT THE POLL HAS SEEN, for the two questions `leaving` cannot answer alone.
    // `wentDark`: a probe was refused, so the port closed and the engine asked to
    // leave has left -- the only proof there is when either side reports no
    // `sealed_at`. A probe that ran out of time is NOT that: a busy engine is
    // slow, not gone. `lastAnswer`: the latest answer read, for the two-minute
    // ending -- `same` only when its `sealed_at` was the leaving engine's own, the
    // one proof that the restart did not happen -- and when it came. A refused
    // probe or a refusing answer ends it; a probe that ran out of time does not,
    // and age does (`RESTART_ANSWER_STILL_FRESH_MS`).
    let wentDark = false;
    let lastAnswer = null;
    // WHAT THE NOTE ADDS FOR WHAT THE POLL LAST FOUND. A sentence that says an engine is
    // answering stands only while `stillAnswering()` says so, below every tick.
    // Written only when it changes, so a screen reader hears a change and not a tick.
    let found = "";
    let said = "";
    // WHETHER AN ENGINE IS STILL ANSWERING, decided once for the note and the ending.
    const stillAnswering = () => lastAnswer !== null
      && Date.now() - lastAnswer.at <= RESTART_ANSWER_STILL_FRESH_MS;
    const timer = setInterval(async () => {
      attempts += 1;
      let successor = false;
      try {
        // `/api/health`, NOT the engine-scoped one. That route is mounted only
        // when the engine was started with a registry; started against an
        // explicit database path it does not exist, and this poll would 404 its
        // whole budget and report a restart failure that did not happen
        // (`OP-119`). `/api/health` is a plain route on the app, every start.
        // `raw`: a refusal is ORDINARY here -- the engine is restarting and this
        // asks until it answers -- so the status must not throw. What it gains is
        // a deadline it never had, on the one screen where a person is waiting.
        const probe = await raw("/api/health", {cache: "no-store"});
        if (probe.ok) {
          const answered = sealedAtOf(await probe.json());
          successor = leaving && answered ? answered !== leaving : wentDark;
          lastAnswer = {same: leaving !== null && answered === leaving, at: Date.now()};
          found = lastAnswer.same ? RESTART_OLD_ENGINE_ANSWERS : RESTART_AN_ENGINE_ANSWERS;
        } else {
          lastAnswer = null;
        }
      } catch (error) {
        // A refused connection is the one failure fetch reports as a TypeError
        // (the Fetch standard's "network error"); a deadline is a TimeoutError
        // and a body that is not JSON is a SyntaxError, and neither is the dark.
        if (error instanceof TypeError) {
          wentDark = true;
          lastAnswer = null;
          found = RESTART_NO_ENGINE_ANSWERS;
        } else if (!isTimeoutError(error)) {
          // NOT SWALLOWED: a body that is not JSON, or a request cancelled under
          // the poll, is neither the dark nor a slow engine. The trace keeps it,
          // as it keeps `restart-identity-unknown`.
          markStartup("restart-probe-unread",
                      {message: (error && error.message) || "unknown"});
        }
      }
      // NOTHING IS STILL ANSWERING -- a refusing answer, a slow probe past four deadlines
      // -- so the sentence that says one is goes, by the rule the ending reads, and the
      // note says only that the restart is under way. "Waiting for the new engine" names
      // no answer, so it stands.
      if (found !== RESTART_NO_ENGINE_ANSWERS && !stillAnswering()) found = "";
      if (settled) return;
      if (found !== said) {
        said = found;
        say(found ? `${before} ${found}` : before);
      }
      if (successor) {
        settled = true;
        clearInterval(timer);
        release();
        say("The engine is back.");
        // A RESTART IS THE ONE THING THAT CAN CHANGE WHICH WAREHOUSE IS OPEN
        // while this panel stays up, and `setStatus` never sees the engine go
        // down here — the wait above polls `/api/health` directly. So the held
        // path is dropped by hand, and the `render()` below asks the successor
        // rather than repeating what its predecessor said.
        try {
          forgetWarehouse();
          await render();
          // AND THE ENGINE SCREEN IS DRAWN THE WAY ENTERING IT DRAWS IT. `render()`
          // repaints the status and the versions and nothing else, so the Database
          // line dropped just above stayed blank -- only `renderEngines` asks for
          // it again -- and the release row went on judging the engine that left.
          await renderEngines();
        } catch (error) {
          markStartup("restart-redraw-failed",
                      {message: (error && error.message) || "unknown"});
        }
        return;
      }
      if (attempts >= RESTART_CONFIRM_ATTEMPTS) {
        settled = true;
        clearInterval(timer);
        // AN ENGINE IS STILL ANSWERING, so no successor stopped during startup:
        // the database check below explains that case, and here it would explain
        // nothing -- by scanning the whole file, on a host older than #1793's
        // identity-only check (extension/transport.js). "The same engine" is said only where
        // `sealed_at` proves it. Without that -- either side reports none, and no
        // refused probe was seen -- the answer may be a successor whose start the
        // poll missed, so only what is known is said.
        if (stillAnswering() && lastAnswer.same) {
          const elsewhere = "Unable to restart the engine: the same engine is still "
            + "answering after two minutes. Press Restart engine on the Engine page to "
            + "try again.";
          say(elsewhere,
              "Unable to restart the engine: the same engine is still answering after "
              + "two minutes. Press Restart engine to try again.",
              elsewhere);
          release();
          return;
        }
        if (stillAnswering()) {
          const elsewhere = "Unable to confirm the restart: no new engine was detected "
            + "in two minutes. Press Restart engine on the Engine page to try again.";
          say(elsewhere,
              "Unable to confirm the restart: no new engine was detected in two "
              + "minutes. Press Restart engine to try again.",
              elsewhere);
          release();
          return;
        }
        // The process may have failed before it could expose /api/health. Ask
        // the native host for the same current-build preflight so a schema
        // error, missing registry, or other startup blocker is not lost. It
        // scans the whole file, so it is said, and the buttons stay down, until
        // it answers.
        //
        // THE SCREEN SAYS SO TOO. Nothing redrew it since the press, so the release
        // row went on offering an update to the engine that left. It is drawn from
        // what answers now, the way entering the screen draws it, as the successful
        // ending does above. The banner goes on saying "Restarting" over this, and
        // `release` draws it from what these reads found.
        // A redraw that fails is recorded, and must not keep back the buttons this
        // ending gives back.
        try {
          await render();
          await renderEngines();
          if (currentViewName() === "database") await loadDatabase();
        } catch (error) {
          markStartup("restart-redraw-failed",
                      {message: (error && error.message) || "unknown"});
        }
        // SAID AFTER THE REDRAW, which writes Run's line from the engine check --
        // "Start it or check again", about a Start this restart still holds.
        say("The engine has not answered in two minutes. Checking the database…");
        try {
          await checkStartup();
          const timeout = Object.assign(
            new Error("The engine did not answer in two minutes. It may still be starting."),
            {kind: "timeout"});
          setRuntimeIssue(timeout);
          say("The engine has not answered in two minutes. Check the reason above.",
              "The engine has not answered in two minutes. It may still be starting.");
        } catch (startupError) {
          if (startupError && startupError.kind === "timeout") {
            // SLOW IS NOT UNAVAILABLE, here as before the restart.
            say("The engine has not answered in two minutes, and the database check "
              + "did not answer either.");
          } else {
            setRuntimeIssue(startupError);
            const helperGone = startupError
              && ["absent", "forbidden", "crashed"].includes(startupError.kind);
            say(helperGone
              ? "The engine did not confirm its restart because the local helper is unavailable."
              : "The engine stopped during startup. The reason is shown above.",
              helperGone
                ? "The engine did not confirm its restart because the local helper is unavailable."
                : "The engine stopped during startup. " + issueCopy(startupError).body);
          }
        }
        release();
      }
    }, 1000);
  });
}

let startupControlsWired = false;
let deferredControlsWired = false;

function wireStartupShell() {
  if (startupControlsWired) return;
  startupControlsWired = true;
  // One press, from the card or from under the loader: one button, moved (#1544).
  const pressSignIn = async () => {
    const btn = $("signin");
    // A press in flight is aria-disabled, not disabled (#1542), so the guard is here.
    if (btn.getAttribute("aria-busy") === "true") return;
    const fromLoader = hideCheckingHelp();
    setChecking(false);
    if (fromLoader) btn.focus({preventScroll: true});
    btn.setAttribute("aria-disabled", "true");
    btn.setAttribute("aria-busy", "true");
    // Stale feedback goes when he retries (connect-interstitials.mdx).
    $("signin-problem-box").classList.add("hidden");
    $("signin-blocked").classList.add("hidden");
    const status = $("signin-status");
    sayStatus(status, SIGNIN_WORDS.signingIn);
    try {
      await loadAccount({ interactive: true });
      if (state.token) focusAccountSummary();
    } finally {
      btn.removeAttribute("aria-disabled");
      btn.setAttribute("aria-busy", "false");
      sayStatus(status, "");
    }
  };
  $("signin").addEventListener("click", pressSignIn);
  $("signout").addEventListener("click", async () => {
    const btn = $("signout");
    btn.disabled = true;
    try {
      // BUMPED BEFORE THE AWAIT, not after. An account check started at open
      // may still be out; without this it comes back after the sign-out and
      // repaints the name and the picture of the account just signed out of.
      accountGeneration += 1;
      // REVOKE, not forget. `forgetToken` alone dropped Chrome's copy and left
      // the grant standing in the owner's Google account, so the next sign-in
      // was instant, silent, and locked to the same account and the same
      // scopes. Signing out has to mean he can come back as someone else.
      const fromChrome = Boolean(state.tokenFromChrome);
      const ended = await revokeToken(state.token);
      state.token = "";
      state.account = null;
      state.accountStatus = null;
      // The row STAYS. Signing out ends a session; it does not remove an
      // account, and the person has to be able to come back through the same
      // row rather than typing the address again.
      await endCurrentAccountSession();
      renderAccount(ended.state === "local-only"
        // Said out loud rather than swallowed: this browser has forgotten the
        // account, and Google has not. The difference matters on a shared
        // machine, and the owner can finish the job himself.
        ? { tokenProblem: { state: "signed-out-locally", title: ended.title,
              detail: [ended.detail, SIGNIN_WORDS.endAccessYours,
                       fromChrome ? SIGNIN_WORDS.reopenSignsIn : ""].join(" ").trim() } }
        : {});
      focusSignin();
    } finally {
      btn.disabled = false;
    }
  });

  // A menu closes the two ways every menu closes. Both are registered once,
  // here, rather than per render: the card is rebuilt on every state change and
  // listeners attached to it would be added again each time.
  //
  // Capture phase, and only while a menu is actually open: Escape already means
  // something to the workspace menu and the rail, and the innermost open thing
  // is the one that should answer it.
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    // Innermost first. The dialog is modal, so nothing behind it may answer.
    if (confirmIsOpen()) {
      event.stopPropagation();
      answerConfirm(false);
      return;
    }
    if (scheduleSheetIsOpen()) {
      event.stopPropagation();
      event.preventDefault();
      requestCloseScheduleSheet();
      return;
    }
    if (restoreDialogIsOpen()) {
      event.stopPropagation();
      closeRestoreDialog();
      return;
    }
    if (disconnectDialogIsOpen()) {
      event.stopPropagation();
      closeDisconnectDialog();
      return;
    }
    if (!state.openAccountMenu) return;
    event.stopPropagation();
    closeAccountMenu({ restoreFocus: true });
  }, true);
  // No focus restored on an outside click: the person is already pointing at
  // wherever they want to be, and moving focus back would fight them for it.
  document.addEventListener("click", (event) => {
    if (!state.openAccountMenu) return;
    const target = event.target;
    if (target && typeof target.closest === "function"
        && target.closest(".account-menu, .account-menu-button")) return;
    closeAccountMenu();
  });

  // ---- Manage account -----------------------------------------------------
  $("manage-account").addEventListener("click", () => showView("manage-account"));
  $("manage-account-back").addEventListener("click", () => {
    showView("profile");
    focusAccountSummary();
  });
  $("drive-review-permissions").addEventListener("click", () => {
    window.open(GOOGLE_PERMISSIONS_URL, "_blank", "noopener,noreferrer");
  });
  // The shared primitive owns open/close/aria/Escape/outside-click for the menu.
  // Wired once, here, because wire() is once-per-node and a second call on a
  // re-rendered node would leak a document listener.
  window.ScrapeXSplitButton?.wire($("drive-disconnect"), (action) => {
    if (action === "disconnect-drive") openDisconnectDialog();
  });
  $("restore-cancel").addEventListener("click",
                                      () => closeRestoreDialog());
  $("restore-confirm").addEventListener("click", () => { restoreSnapshot(); });
  // The veil, not the card: a click that lands on the question must not
  // dismiss the question.
  $("restore-veil").addEventListener("click", (event) => {
    if (event.target === $("restore-veil")) closeRestoreDialog();
  });
  document.addEventListener("keydown", trapRestoreFocus);

  $("disconnect-cancel").addEventListener("click", () => closeDisconnectDialog());
  $("disconnect-confirm").addEventListener("click", () => { disconnectDrive(); });
  // The veil itself, not the card: a click that lands on the card must not
  // dismiss the question the card is asking.
  $("disconnect-veil").addEventListener("click", (event) => {
    if (event.target === $("disconnect-veil")) closeDisconnectDialog();
  });
  document.addEventListener("keydown", trapDisconnectFocus, true);

  $("confirm-keep").addEventListener("click", () => answerConfirm(false));
  $("confirm-go").addEventListener("click", () => answerConfirm(true));
  // The veil, not the card: a click on the question must not answer it.
  $("confirm-veil").addEventListener("click", (event) => {
    if (event.target === $("confirm-veil")) answerConfirm(false);
  });
  document.addEventListener("keydown", trapConfirmFocus, true);

  setGoogleButtonScheme();
  window.addEventListener("scrapexappearancechange", () => {
    setGoogleButtonScheme();
  });

  const tabs = [...document.querySelectorAll("nav.side-rail button[data-view]")];
  tabs.forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
  $("workspace-toggle").addEventListener("click", () => {
    const open = $("workspace-toggle").getAttribute("aria-expanded") === "true";
    if (open) closeWorkspaceMenu(true);
    else openWorkspaceMenu();
  });
  $("workspace-close").addEventListener("click", () => closeWorkspaceMenu(true));
  $("workspace-backdrop").addEventListener("click", () => closeWorkspaceMenu(true));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeWorkspaceMenu(true);
    }
  });
  document.querySelector("nav.side-rail").addEventListener("keydown", (event) => {
    if (!event.target.matches("button[data-view]")) return;
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const current = tabs.indexOf(document.activeElement);
    let next = current < 0 ? 0 : current;
    if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    else next = (current + (event.key === "ArrowDown" ? 1 : -1) + tabs.length) % tabs.length;
    tabs[next].focus();
    showView(tabs[next].dataset.view);
  });
  window.addEventListener("resize", () => {
    const active = document.querySelector('nav.side-rail button[aria-current="page"]');
    positionRailIndicator(active, true);
  });
  document.addEventListener("visibilitychange", handlePanelVisibility);

  // The fallback is local and complete, so navigation is usable without an
  // Engine or a network request. The remote contract may refine it after paint.
  renderWorkspaceNavigation(WORKSPACE_NAVIGATION_FALLBACK);
  // The opening view must be ENTERED through showView like every other one.
  // Relying on the markup's initial visibility skipped its loader entirely, so
  // the default screen sat at "Reading the active tab…" until the owner
  // navigated away and back — and the screenshot harness hid it by clicking a
  // nav button before capturing.
  // The panel opens on Welcome. Before we know who is asking there is nothing
  // true to put on a page — no account, no backup, no lease — so the first
  // screen asks that one question and shows nothing else.
  showView("profile", false);
  document.documentElement.dataset.shellInteractive = "true";
  markStartup("shell-interactive");
}

// ---- Google, driven from here -----------------------------------------------
//
// The owner's ruling of 2026-08-11: the engine fetches and saves locally, and
// the extension owns every Google operation. drive.js and sheets.js do the
// talking; this is the part that knows about buttons.
//
// THE TOKEN IS READ PER CLICK, NEVER CAPTURED. state.token is cleared from five
// places — a refused profile read, a 401, sign-out — so a handler that closed
// over it once would keep using a token the owner has already revoked. Reading
// state.token at the moment of use is the same discipline drive.js applies by
// taking it as an argument rather than holding it.

/**
 * Draw an upload's progress into ONE of the two bars this panel now has.
 *
 * The Settings bar is inside `#view-settings`; the Manage account one is inside
 * `#view-manage-account`. A single hard-coded id would have meant the button on
 * one screen animating a bar on the other, which is indistinguishable from a
 * button that does nothing.
 */
function driveProgress(fraction, barId = "drive-progress",
                       fillId = "drive-progress-fill") {
  const bar = $(barId);
  const fill = $(fillId);
  if (!bar || !fill) return;
  if (fraction === null) {
    bar.classList.add("hidden");
    return;
  }
  const percent = Math.max(0, Math.min(100, Math.round(fraction * 100)));
  bar.classList.remove("hidden");
  bar.setAttribute("aria-valuenow", String(percent));
  fill.style.width = percent + "%";
}

/**
 * One shape for every Google button: disable, run, report, re-enable.
 *
 * `report` names where the answer goes, because the same actions are now
 * reachable from two screens and the answer has to appear on the one the owner
 * is looking at.
 *
 * `then` runs only after a success. The backup button on Manage account uses it
 * to refresh the list beneath itself: without that the owner presses "Back up
 * now", it succeeds, and the card above still describes the previous backup.
 *
 * EVERY BUTTON IS DISABLED, ACROSS BOTH SCREENS. Two backups at once is not a
 * cosmetic problem: `/api/bundle/archive` resolves the newest archive on disk
 * per request, so a second build finishing mid-upload is how two builds get
 * spliced into one Drive object. `If-Range` catches that between panel windows,
 * which this cannot; inside one document, not starting it is better.
 */
//: True while a Google action runs in this document: what stops a screen opening from
//: starting a second follow of the build this panel already follows.
let googleActionRunning = false;

async function runGoogleAction(button, working, action, {
  report = "drive-msg",
  bar = ["drive-progress", "drive-progress-fill"],
  steps = "drive-backup-steps",
  then = null,
} = {}) {
  if (!state.token) {
    out(report, "Sign in with Google first — the Account button at the " +
                "top of the panel.", "err");
    return;
  }
  const buttons = ["drive-backup", "drive-restore", "drive-fetch",
                   "sheet-create", "manage-backup"];
  buttons.forEach((id) => { if ($(id)) $(id).disabled = true; });
  googleActionRunning = true;
  Object.values(BACKUP_DOORS).forEach((door) => $(door.send)?.classList.add("hidden"));
  if (working) out(report, esc(working), "");
  try {
    // The action reports its own progress too -- a bundle takes about 104
    // seconds to build before an upload starts, and `backUpToDrive` says so
    // while it waits. That sentence has to land on the same screen as the
    // verdict, or the owner watches an empty status line and presses again.
    const said = await action(state.token, report, steps);
    out(report, esc(said), "ok");
    if (then) await then();
  } catch (error) {
    // The message is the module's own sentence — "Sign in again from the
    // panel", "ScrapeX can only open spreadsheets it created itself" — because
    // those name the next action. Replacing them with a generic failure here
    // would throw away the only part the owner can act on.
    out(report, esc((error && error.message) || "Something went wrong."), "err");
  } finally {
    driveProgress(null, bar[0], bar[1]);
    // The steps describe a job that is running; once it is over the verdict
    // above says how it ended, as Studio's upgrade list gives way to its result.
    if ($(steps)) $(steps).classList.add("hidden");
    googleActionRunning = false;
    if (unsentBuild) {
      Object.values(BACKUP_DOORS).forEach((door) => $(door.send)?.classList.remove("hidden"));
    }
    buttons.forEach((id) => { if ($(id)) $(id).disabled = false; });
  }
}

async function fetchBackupFromDrive(token, report = "drive-msg") {
  // THE STEP THAT WAS HIS TO DO BY HAND. "Check the latest backup" asks Drive
  // and downloads nothing, so the only way from a Drive object to this machine
  // was: open Drive in a tab, read `latest.json` to learn which zip is current,
  // download it, and drop it in the backup folder. Three manual steps between
  // his backup and his data, on the day he most needs them.
  //
  // THE PANEL NEVER HOLDS THE ARCHIVE and the engine never holds the token:
  // `readLatestInPieces` reads a window from Drive, `sendBundleChunk` hands
  // that window to the engine, and the file is assembled on the side that owns
  // the disk. Neither half learns the other's secret, which is his ruling of
  // 2026-08-11 read backwards.
  out(report, "Asking Drive for the latest backup…", "");
  const landed = await readLatestInPieces(token, {
    deliver: (piece, about) => sendBundleChunk(piece, about),
    onProgress: ({received, total}) => {
      const fraction = total ? received / total : 0;
      driveProgress(fraction);
      driveProgress(fraction, "manage-backup-progress",
                    "manage-backup-progress-fill");
    },
  });
  // THE CARD BELOW IS WHERE HE GOES NEXT, so it must not still be empty when he
  // gets there. Wrapped because a refresh that fails is not a fetch that
  // failed: the bytes are on the disk either way, and reporting otherwise
  // would send him to fetch them again.
  try {
    await loadDatabase();
  } catch (_) { /* the file landed; the list catches up when the page opens */ }

  if (landed.already_here) {
    return `That backup is already on this computer as ${landed.name}. `
         + "Open Database and press it to unpack it.";
  }
  return `Fetched ${fmtMegabytes(landed.total)} as ${landed.name}. `
       + "Open Database and press it to unpack it.";
}

//: A backup's steps, each in the three tenses Studio's upgrade list writes
//: (UpgradingState.constants.ts@86c813ec:3-52): before it starts, while it runs,
//: and once it is done. The first four are the engine's, read from
//: `/api/bundle/progress`; the last is this panel's own upload.
const BACKUP_STEPS = [
  {key: "copy", initial: "Copy the database", progress: "Copying the database",
   completed: "Copied the database"},
  {key: "export", initial: "Export every dataset", progress: "Exporting datasets",
   completed: "Exported every dataset"},
  {key: "pack", initial: "Check and compress", progress: "Checking and compressing",
   completed: "Checked and compressed"},
  {key: "light", initial: "Write the offline copy of the Data page",
   progress: "Writing the offline copy of the Data page",
   completed: "Wrote the offline copy of the Data page"},
  {key: "upload", initial: "Upload to Drive", progress: "Uploading to Drive",
   completed: "Uploaded to Drive"},
];

//: An engine older than `/api/bundle/progress` builds in one step the panel cannot
//: see into, so it is drawn as one.
const BACKUP_STEPS_UNREPORTED = [
  {key: "build", initial: "Build the backup on this computer",
   progress: "Building the backup on this computer",
   completed: "Built the backup on this computer"},
  BACKUP_STEPS[BACKUP_STEPS.length - 1],
];

/**
 * Draw a long job as its steps: done, running, not reached.
 *
 * The running step carries SonnerProgress's parts (sonner-progress.tsx@86c813ec:29-44):
 * its count at the end of the line, a bar when the count has a total, and a note.
 * Every step says its state in words, so the marks are decoration.
 */
function renderJobSteps(listId, steps, {
  current, count = "", fraction = null, note = "", warning = "",
} = {}) {
  const list = $(listId);
  if (!list) return;
  const at = steps.findIndex((step) => step.key === current);
  const percent = fraction === null ? null
    : Math.max(0, Math.min(100, Math.round(fraction * 100)));
  // ONE TICK REPLACES WORDS, NOT THE LIST. Rebuilding it each second dropped what he had
  // selected, restarted the ring and left the bar's own transition nothing to move.
  const parts = [steps.length, current, Boolean(count), percent !== null, Boolean(note),
                 Boolean(warning)].join("|");
  if (list.dataset.parts === parts && !list.classList.contains("hidden")) {
    const put = (selector, text) => {
      const node = list.querySelector(selector);
      if (node && node.textContent !== text) node.textContent = text;
    };
    put(".job-step-count", count);
    put(".job-step-note", note);
    put(".job-step-warning > span", warning);
    if (percent !== null) {
      list.querySelector(".job-step-bar").setAttribute("aria-valuenow", String(percent));
      list.querySelector(".job-step-bar-fill").style.inlineSize = `${percent}%`;
    }
    return;
  }
  list.dataset.parts = parts;
  list.innerHTML = steps.map((step, index) => {
    const tense = index < at ? "done" : index === at ? "current" : "pending";
    const words = tense === "done" ? step.completed
      : tense === "current" ? step.progress : step.initial;
    const mark = `<span class="job-step-mark" aria-hidden="true">${
      tense === "done" ? icon("material-check") : ""}</span>`;
    if (tense !== "current") {
      return `<li class="job-step" data-state="${tense}">${mark}`
        + `<div class="job-step-body"><span>${esc(words)}</span></div></li>`;
    }
    const bar = percent === null ? ""
      : `<div class="job-step-bar" role="progressbar" aria-label="${esc(words)}" `
        + `aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}">`
        + `<div class="job-step-bar-fill" style="inline-size: ${percent}%"></div></div>`;
    return `<li class="job-step" data-state="current" aria-current="step">${mark}`
      + `<div class="job-step-body"><div class="job-step-line"><span>${esc(words)}</span>`
      + (count ? `<span class="job-step-count">${esc(count)}</span>` : "")
      + `</div>${bar}`
      + (note ? `<span class="job-step-note">${esc(note)}</span>` : "")
      + (warning ? `<span class="job-step-warning">${
        icon("material-warning")}<span>${esc(warning)}</span></span>` : "")
      + `</div></li>`;
  }).join("");
  list.classList.remove("hidden");
}

/**
 * What `/api/bundle/progress` says, in the terms `renderJobSteps` draws.
 *
 * SonnerProgress's slots: the percent at the end of the line, and what it is a
 * percent OF in the note, "3 of 18 datasets" as Studio counts (MembersView.tsx
 * @86c813ec:149). The dataset is named as the panel names a source everywhere else.
 */
function buildStepView(progress) {
  const {step, done, total, current} = progress;
  if (!(Number.isFinite(done) && Number.isFinite(total) && total > 0)) {
    return {current: step};
  }
  const percent = `${Math.round((done / total) * 100)}%`;
  const named = current ? ` · ${sourceTitle(current, state.sources)}` : "";
  const counted = step === "pack"
    ? `${fmtMegabytes(done).replace(/ MB$/, "")} of ${fmtMegabytes(total)}`
    : `${done} of ${total} ${step === "light" ? "tables" : "datasets"}${named}`;
  return {current: step, count: percent, fraction: done / total, note: counted};
}

//: How often a build is asked how it is doing. Measured on a copy of his warehouse, a
//: build does not hold the engine: `/api/health` kept its 0.05 s median (#1834).
const BUILD_TICK_MS = 1000;
//: No answer for this long is an engine that stopped, not a slow one: a crawl at a full
//: core held `/api/health` at a 5.5 s median (#1819).
const BUILD_SILENCE_MS = 30000;
//: No change for this long is said, and stops nothing. The longest stretch with nothing
//: to report measured 25 s on his 2.5 GB warehouse: one dataset, MADAR (#1834).
const BUILD_STALL_MS = 600000;
//: Held by the one panel window uploading a backup. A panel window is a document of its
//: own, and two following one build would both upload it, which spends one of the three
//: backups Drive keeps. A Web Lock is released by the browser when its window closes, so
//: a panel closed mid-upload leaves nothing behind to clear (W3C Web Locks API).
const BACKUP_UPLOAD_LOCK = "scrapex-backup-upload";

//: Said of every backup that did not arrive. NOT "the backup already in Drive": a first
//: backup that fails has none there.
const DRIVE_UNCHANGED = "Nothing was uploaded, and nothing in Drive changed.";

/** The step a build was on, as the middle of a sentence. */
function doingOf(shape, key) {
  const step = shape.find((one) => one.key === key) || shape[0];
  return step.progress.charAt(0).toLowerCase() + step.progress.slice(1);
}

/** The panel lost sight of a build. NOT "it stopped": an engine too busy to answer may
 *  still be building, and the panel cannot tell the two apart. */
function buildLost(shape, key, what, after = "") {
  return new Error(`${what} while ${doingOf(shape, key)}, so this panel stopped following `
    + `the backup. It may still be running.${after} ${DRIVE_UNCHANGED}`);
}

/** A build that stopped: where, why, and that Drive is as it was (Studio's failed
 *  upgrade says the same of the data, UpgradingState/index.tsx@86c813ec:103-106). */
function buildStopped(shape, key, why, startedAt = "") {
  const which = startedAt ? ` started ${window.ScrapeXTime.format(startedAt, "datetime")}` : "";
  return new Error(`The backup${which} stopped while ${doingOf(shape, key)}: ${
    String(why).replace(/\.$/, "")}. ${DRIVE_UNCHANGED}`);
}

/** The card's status line, a live region: rewritten when the step changes and never on a
 *  tick, so a screen reader hears each step once (WCAG 2.2 SC 4.1.3). */
function sayBackingUp(report, shape, key, startedAt, more = "") {
  out(report, `Backing up, step ${shape.findIndex((one) => one.key === key) + 1} of ${
    shape.length}. Started at ${
    esc(window.ScrapeXTime.format(startedAt, "time"))}.${more}`, "");
}

/** Follow a build the engine is running, to its end. Returns what it built. */
async function followBuild(begun, report, steps) {
  const say = (key) => sayBackingUp(report, BACKUP_STEPS, key, begun.started_at,
    " You can close this panel while it builds. The upload to Drive needs it open.");
  let view = buildStepView(begun);
  say(view.current);
  let moved = "";
  let movedAt = Date.now();
  let answeredAt = Date.now();
  renderJobSteps(steps, BACKUP_STEPS, view);
  for (;;) {
    await new Promise((resolve) => setTimeout(resolve, BUILD_TICK_MS));
    let record = null;
    try {
      const reply = await raw("/api/bundle/progress");
      if (reply.ok) record = await reply.json();
    } catch (_) {
      // Counted below: one tick with no answer is a slow engine, not a stopped one.
    }
    if (!record) {
      if (Date.now() - answeredAt > BUILD_SILENCE_MS) {
        throw buildLost(BACKUP_STEPS, view.current, "The engine stopped answering",
                        " Open this page again to see.");
      }
      continue;
    }
    answeredAt = Date.now();
    // The record lives in the engine's memory, so a restart takes the build with it.
    if (record.build_id !== begun.build_id) {
      throw buildStopped(BACKUP_STEPS, view.current, "the engine restarted, and the build went with it");
    }
    if (record.state === "built") return record.result;
    if (record.state === "failed") {
      throw buildStopped(BACKUP_STEPS, record.step, record.detail);
    }
    if (record.step !== view.current) say(record.step);
    view = buildStepView(record);
    const position = `${record.step}/${record.done}`;
    if (position !== moved) {
      moved = position;
      movedAt = Date.now();
    }
    // Studio's words for a job past its usual time (RestoringState.tsx@86c813ec:159-163).
    renderJobSteps(steps, BACKUP_STEPS, {...view, warning: Date.now() - movedAt > BUILD_STALL_MS
      ? "This is taking longer than usual. The engine is answering, and this step has "
        + "not moved for 10 minutes."
      : ""});
  }
}

/** Follow the build to its end, then send it to Drive. */
async function followThenUpload(token, begun, report, steps) {
  // The names the steps call datasets by. A panel that never opened Run holds none, and
  // without them a step names a dataset by its key.
  sourcesForJobNames();
  const built = await followBuild(begun, report, steps);
  sayBackingUp(report, BACKUP_STEPS, "upload", begun.started_at);
  return uploadOnce(token, built, steps, BACKUP_STEPS);
}

/** An engine older than `/api/bundle/start` builds inside one request and says nothing
 *  until it ends, so the build is drawn as one step. */
async function buildOnOlderEngine(report, steps) {
  sayBackingUp(report, BACKUP_STEPS_UNREPORTED, "build", new Date().toISOString());
  renderJobSteps(steps, BACKUP_STEPS_UNREPORTED, {current: "build"});
  try {
    return await api("/api/bundle", { method: "POST" });
  } catch (error) {
    // A 409 is another build, not this one stopping, so its own sentence stands.
    if (error?.status === 409) throw error;
    if (error?.kind === "http" && error.message) {
      throw buildStopped(BACKUP_STEPS_UNREPORTED, "build", error.message);
    }
    throw buildLost(BACKUP_STEPS_UNREPORTED, "build", isTimeoutError(error)
      ? "The engine did not finish in time" : "The engine stopped answering");
  }
}

async function backUpToDrive(token, report = "drive-msg", steps = "drive-backup-steps") {
  // The engine builds the bundle; the panel uploads it. Neither half sees the
  // other's secret: the engine never gets the token, the panel never opens the
  // database.
  let reply;
  try {
    // STARTS THE BUILD, OR JOINS THE ONE RUNNING: either way this answers at once with
    // the build to follow, so a press can never make two (R-76 option (a), his choice
    // of 2026-10-31 on #1834).
    reply = await raw("/api/bundle/start", {method: "POST"});
  } catch (_) {
    throw new Error(`The backup did not start: the engine could not be reached. ${
      DRIVE_UNCHANGED}`);
  }
  if (reply.status === 404) {
    return uploadOnce(token, await buildOnOlderEngine(report, steps), steps,
                      BACKUP_STEPS_UNREPORTED);
  }
  if (!reply.ok) {
    const refused = await reply.json().catch(() => ({}));
    throw new Error(`The backup did not start: ${
      String(refused.detail || reply.statusText).replace(/\.$/, "")}. ${DRIVE_UNCHANGED}`);
  }
  return followThenUpload(token, await reply.json(), report, steps);
}

/**
 * Upload a built backup, from one panel window, once.
 *
 * ASKED OF DRIVE, NOT REMEMBERED: the pointer names the last backup that arrived whole
 * (`backUp` writes it last), so a window that waited out another's upload, or a panel
 * reopened after one, finds this build already there.
 */
async function uploadOnce(token, built, steps, shape) {
  const upload = async () => {
    // Offered by `runGoogleAction` when this ends badly, and only then.
    unsentBuild = built;
    try {
      const said = (await drivePointer(token))?.name === built.name
        ? `${built.name} is already in Drive, in the folder ${FOLDER_NAME}.`
        : await uploadBuilt(token, built, steps, shape);
      unsentBuild = null;
      return said;
    } catch (error) {
      error.message += " The backup is still on this computer. Upload to Drive sends it again.";
      throw error;
    }
  };
  const said = await navigator.locks.request(BACKUP_UPLOAD_LOCK, {ifAvailable: true},
    (held) => (held ? upload() : null));
  if (said !== null) return said;
  // WAITS, WITH ITS BUTTONS STILL DISABLED: a new build finishing now is what makes the
  // other window's upload fail its `If-Range`. When that window ends this one takes the
  // lock: Drive's pointer then says it arrived, and if that window failed or was closed,
  // this one uploads it.
  renderJobSteps(steps, shape, {current: "upload", note:
    "Another ScrapeX window is uploading this backup. Its progress is shown there."});
  return navigator.locks.request(BACKUP_UPLOAD_LOCK, upload);
}

/** The pointer Drive holds now. One it cannot read names nothing, and the next backup
 *  replaces it, so it must not stop that backup. */
async function drivePointer(token) {
  try {
    return await readLatest(token, await folderId(token));
  } catch (error) {
    if (error?.kind === "malformed-pointer") return null;
    throw error;
  }
}

async function uploadBuilt(token, built, steps, shape) {
  const uploading = (sent, total) => renderJobSteps(steps, shape, {
    current: "upload",
    count: `${total ? Math.round((sent / total) * 100) : 0}%`,
    fraction: total ? sent / total : 0,
    note: `${fmtMegabytes(sent).replace(/ MB$/, "")} of ${fmtMegabytes(total)}. `
      + "Keep this panel open until the upload finishes.",
  });
  uploading(0, built.bytes || 0);
  // A SOURCE, NOT THE BYTES. The archive is uploaded one 4 MB chunk at a time,
  // fetched as it is sent, so the panel never holds it: 541,531,989 bytes in one
  // Blob is what came back empty on 2026-09-03. Its size is read from the
  // engine's own Content-Range rather than from the manifest, so the guard that
  // compares the two still has two different facts to compare.
  // AND AN ENGINE THAT CANNOT SERVE RANGES STILL GETS A BACKUP. `ui` asks only
  // for `fastapi>=0.110` (pyproject.toml:39) with no ceiling and no Starlette
  // floor, so a resolver-constrained install can produce an engine whose
  // FileResponse ignores Range and answers 200 with the whole body. Without this
  // branch such a machine could not back up AT ALL -- not even a small warehouse
  // the whole-blob read handled fine before -- and it would find out only after
  // waiting out the build. Holding it whole is the old failure at 541 MB, which
  // is why it is the fallback and not the default; refusing every size is worse.
  let archive;
  try {
    archive = await sourceFor("/api/bundle/archive");
  } catch (error) {
    if (error?.kind !== "no-range") throw error;
    archive = blobSource(await bytes("/api/bundle/archive"));
  }
  // The 4 MB a browser can read on its own, carried beside the 36 MB archive
  // only an engine can open. Fetched here rather than inside drive.js: that
  // module talks to Google and nothing else, and giving it a second opinion
  // about the engine's address is how one boundary becomes two.
  const panelPack = built.panel_pack
    ? await bytes("/api/bundle/panel-pack")
    : null;
  // THE LIGHT FILE (#1199) NEVER FAILS A BACKUP, on this side as in the engine
  // (`_build_one_bundle`): the zip IS the backup. One this panel cannot read is
  // left behind and said, and `backUp` is handed a manifest without it, or its
  // size check would refuse the archive over it. A 404 is not hypothetical: the
  // index shipped a release before this route (#1488), so an engine from between
  // the two sends it and has no route for the file, and it keeps running after
  // the extension reloads, until he restarts it. Not asked for at
  // all when it holds no bytes -- every table failed, and the faults sentence
  // below names them. Bytes that differ from the index are still refused by
  // `backUp`, archive and all: that is an engine describing one file and
  // serving another, not a copy that is missing.
  let light = null;
  let lightLeft = "";
  if (built.light?.parts_file?.bytes) {
    try {
      light = await bytes("/api/bundle/light");
    } catch (error) {
      lightLeft = error?.kind === "http" && error?.status === 404
        ? "the engine running is older than this panel. Restart it from the " +
          "Engine page, then back up again"
        : String(error?.message || error).replace(/\.$/, "");
    }
  }

  // `manifest: built` is not decoration. WHAT THE ENGINE DESCRIBED AND WHAT
  // ARRIVED ARE TWO DIFFERENT FACTS -- the manifest comes from the POST above,
  // the bytes from a second request that reads the newest file on disk -- and
  // on 2026-08-30 those resolved to different builds and a 0-byte archive went
  // to Drive under a pointer carrying the real one's digest. `backUp` compares
  // them now, because it is handed both.
  const stored = await backUp(token, {
    archive, name: built.name, panelPack, light,
    manifest: light ? built : {...built, light: null},
    bundleFormat: built.bundle_format,
    // The words and the bar come from one call, so they cannot describe two
    // different steps (#804).
    onProgress: ({sent, total}) => uploading(sent, total),
  });
  const pruned = stored.pruned.length
    ? ` ${stored.pruned.length} older backup${stored.pruned.length === 1 ? "" : "s"} removed.`
    : "";
  // THE LIGHT FILE (#1199) never fails a backup, so what the engine could not
  // write, or this panel could not carry, is said here, where he reads the
  // result, rather than left in the reply.
  const faults = built.light?.faults || [];
  const lightNote = built.light_error
    ? ` The offline copy of the Data page was not written: ${built.light_error}.`
    : lightLeft
      ? ` The offline copy of the Data page was not carried to Drive: ${lightLeft}.`
      : faults.length
        ? ` The offline copy of the Data page left out ${faults.length} ` +
          `table${faults.length === 1 ? "" : "s"}: ${faults.map((f) => f.key).join(", ")}.`
        : "";
  // WHERE IT LANDED, not only that it did: the name Drive holds it under, in the
  // one folder ScrapeX writes to.
  return `Backed up ${fmtMegabytes(archive.size)} to Drive as ${stored.name || built.name}, `
    + `in the folder ${FOLDER_NAME}.${pruned}${lightNote}`;
}

//: Each screen a backup can be pressed from, and where it answers.
const BACKUP_DOORS = {
  "manage-account": {
    press: "manage-backup", send: "manage-backup-send", report: "manage-backup-msg",
    bar: ["manage-backup-progress", "manage-backup-progress-fill"],
    steps: "manage-backup-steps", then: loadManageAccount,
  },
  settings: {
    press: "drive-backup", send: "drive-backup-send", report: "drive-msg",
    bar: ["drive-progress", "drive-progress-fill"], steps: "drive-backup-steps",
  },
};

//: What this screen's Upload to Drive sends: the build the engine finished, and Drive
//: does not hold.
let unsentBuild = null;

/**
 * What a build did while no panel was watching, said when a screen opens (#1834).
 *
 * THE BUILD OUTLIVES THE PANEL, so a press is not the only way in. A build still running
 * is followed and uploaded, because he pressed for that and is here to see it. One that
 * finished waits for a press: an upload of 860 MB does not start because a page opened.
 */
async function showBuildOnOpen(name) {
  const door = BACKUP_DOORS[name];
  if (!door || !state.token || googleActionRunning) return;
  let record;
  try {
    const reply = await raw("/api/bundle/progress");
    // An older engine has no such route. One that cannot answer is the page's own reads'
    // to report, and they do.
    if (!reply.ok) return;
    record = await reply.json();
  } catch (_) {
    return;
  }
  if (record.state === "building") {
    runGoogleAction($(door.press), "", (token, report, steps) =>
      followThenUpload(token, record, report, steps), door);
    return;
  }
  if (record.state === "failed") {
    // Read later, perhaps days later, so it says which backup it means.
    out(door.report, esc(buildStopped(BACKUP_STEPS, record.step, record.detail,
                                      record.started_at).message), "err");
    return;
  }
  if (record.state !== "built") return;
  let pointer;
  try {
    pointer = await drivePointer(state.token);
  } catch (error) {
    // Drive's own read failing is the page's to report; nothing is offered on a guess.
    return;
  }
  if (googleActionRunning) return;
  if (pointer?.name === record.result.name) {
    unsentBuild = null;
    return;
  }
  unsentBuild = record.result;
  out(door.report, `The backup built ${
    esc(window.ScrapeXTime.format(record.finished_at, "datetime"))} has not reached Drive. `
    + `Upload to Drive sends it. ${esc($(door.press).textContent.trim())} builds a new one.`, "");
  $(door.send).classList.remove("hidden");
}

function wireBackupDoors() {
  for (const door of Object.values(BACKUP_DOORS)) {
    const send = $(door.send);
    if (!send) continue;
    send.addEventListener("click", () => {
      const built = unsentBuild;
      if (!built) return;
      runGoogleAction(send, `Uploading the backup built ${
        window.ScrapeXTime.format(built.created_at, "datetime")}.`, (token, report, steps) =>
        uploadOnce(token, built, steps, BACKUP_STEPS), door);
    });
  }
}

async function fetchFromDrive(token) {
  // ASKS DRIVE, DOES NOT DOWNLOAD. This button never restored anything -- the
  // comment it replaces said so -- it downloaded the archive only to look at its
  // size. On a 541,531,989-byte bundle that asks a Chrome side panel to hold half
  // a gigabyte, which is exactly what failed on the upload side on 2026-09-03, so
  // the one control that can tell him his backup is sound would fail on the
  // backup it was checking.
  //
  // Drive's own `size` answers the same question for a file of any size, and
  // answers it BETTER: a downloaded size catches a truncated download, and the
  // failure that actually happened was a truncated UPLOAD -- a 0-byte archive
  // reached Drive on 2026-08-30 with a pointer describing it as whole.
  const {pointer, held} = await verifyLatest(token);
  return `Drive is holding ${fmtMegabytes(held.size)}, written `
       + `${pointer.created_at || "at an unrecorded time"} by engine `
       + `${pointer.engine_version || "unknown"}. It is complete and it is not `
       + "installed — this only checks that it is there.";
}

//: Where the chooser lives. It cannot be a page in this extension: Google
//: Picker loads a remote script and MV3 forbids that, so it is served from the
//: owner's own site and answers through background.js's onMessageExternal.
const PICKER_PAGE = "https://muhammadbayoumi.github.io/mbiXsite/scrapex-picker.html";

//: How long the panel waits for a choice, and how long the handoff that carries
//: the token stays tradeable. The same number deliberately: a handoff outliving
//: the wait would be a key left under a mat nobody is watching any more.
const PICK_WINDOW_MS = 120000;

//: One chooser at a time. Module-level rather than on `state` because it is not
//: a fact about the panel worth restoring — it is true only while a wait runs.
let pickInFlight = false;

/**
 * Let the owner point ScrapeX at a spreadsheet it did not create.
 *
 * `drive.file` reaches two kinds of file: ones this app made, and ones the
 * owner hands it through the Picker. This is the second kind, and it is the
 * only way to widen that scope without asking Google for a sensitive one.
 *
 * THE TOKEN GOES IN THE FRAGMENT. Browsers do not send a fragment to the
 * server and do not log it, and the page erases it from the address bar on
 * load. It is used to draw the Picker and for nothing else — what comes back
 * is an id, and the panel opens the file with its own token.
 */
async function pickExistingSpreadsheet() {
  // ONE CHOOSER AT A TIME. Two overlapping waits share one message line and one
  // session key: the loser wakes a second later, finds the key already spent,
  // and paints "No spreadsheet was chosen" over the success the winner just
  // wrote. The button stays enabled because it opens a tab rather than running
  // a request — so the guard belongs here.
  if (pickInFlight) {
    out("drive-msg", "A chooser is already open — pick a spreadsheet in that "
                     + "tab, or close it and press this again.", "");
    return;
  }

  // FETCHED NOW, NOT REMEMBERED. state.token is read once when the panel opens,
  // and a side panel document lives for as long as the window does. An access
  // token lives about an hour. A stale one draws a Picker that shows nothing
  // and leaves the owner believing they chose badly.
  let token = "";
  try {
    const fresh = await getToken({interactive: false});
    token = signsIn(fresh) ? fresh.token : "";
    // Chrome's token now, wherever the last one came from, so a failed sign-out says
    // the next open signs him in again (#2015's merge gate; the swap itself is #2052).
    if (token) {
      state.token = token;
      state.tokenFromChrome = true;
    }
  } catch {
    token = "";
  }
  if (!token) {
    out("drive-msg", "Sign in with Google first — the Account button at the "
                     + "top of the panel.", "err");
    return;
  }

  // THE TOKEN DOES NOT TRAVEL IN THE URL. It did, in the fragment, defended by
  // the true and irrelevant fact that browsers do not send fragments to
  // servers. The reader that matters is local: chrome.tabs.create COMMITS this
  // URL, and the committed URL is delivered whole — fragment included — to
  // every installed extension holding the `tabs` permission. Erasing it in the
  // page afterwards cannot help; the delivery already happened.
  //
  // So what goes in the URL is a nonce. background.js trades it, once, for the
  // token. A watching extension copies a number that is spent within a second,
  // refused thereafter, and useless without also being able to send from the
  // chooser's own origin.
  const nonce = crypto.randomUUID();
  await chrome.storage.session.set({
    scrapexPickerHandoff: {nonce, token, expires: Date.now() + PICK_WINDOW_MS},
  });
  await chrome.storage.session.remove("scrapexPickedSpreadsheet");

  const url = `${PICKER_PAGE}#n=${encodeURIComponent(nonce)}`
    + `&ext=${encodeURIComponent(chrome.runtime.id)}`;
  chrome.tabs.create({url});
  out("drive-msg", "Choose a spreadsheet in the tab that just opened, then come "
                   + "back here.", "");

  // POLLED, NOT PUSHED. A side panel can be closed and reopened while the owner
  // is choosing, and a message sent to a panel that is not there is lost —
  // which is why background.js writes the choice to session storage instead of
  // forwarding it. This reads that, and stops after two minutes rather than
  // polling for the life of the browser.
  pickInFlight = true;
  const deadline = Date.now() + PICK_WINDOW_MS;
  try {
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const held = await chrome.storage.session.get("scrapexPickedSpreadsheet");
      const picked = held.scrapexPickedSpreadsheet;
      if (picked) {
        await chrome.storage.session.remove("scrapexPickedSpreadsheet");
        if (!picked.fileId) {
          out("drive-msg", "Nothing was chosen.", "");
          return;
        }
        await adoptChosenSpreadsheet(token, picked.fileId);
        return;
      }
      if (Date.now() > deadline) {
        // The handoff dies with the wait. One left behind is a token that can
        // still be traded by whoever kept the nonce.
        await chrome.storage.session.remove("scrapexPickerHandoff");
        out("drive-msg", "No spreadsheet was chosen. Press the button again when "
                         + "you are ready.", "");
        return;
      }
    }
  } finally {
    pickInFlight = false;
  }
}

/**
 * Take the owner at their word: this file, from now on, is where exports go.
 *
 * SAYING IT IS NOT ENOUGH — that was the defect. The first version confirmed
 * the file, painted its name into the panel's one spreadsheet line, and
 * announced that ScrapeX could write to it, while every export went on landing
 * in ScrapeX's own workbook. Both halves were individually defensible: the
 * Picker's grant IS permanent, and the export line DID name where it wrote. Put
 * together they told the owner their rows were in a file that never received a
 * row.
 */
async function adoptChosenSpreadsheet(token, fileId) {
  try {
    const sheet = await openChosen(token, fileId);
    await chrome.storage.local.set({[TARGET_SHEET_KEY]: {
      id: sheet.id, name: sheet.name, url: sheet.url,
    }});
    renderSheetTarget(sheet, {chosen: true});
    out("drive-msg", `Exports will be written into "${esc(sheet.name)}" from now on.`,
        "ok");
  } catch (error) {
    out("drive-msg",
        esc((error && error.message) || "That file could not be opened."), "err");
  }
}

//: The workbook exports are written into, when the owner has chosen one rather
//: than letting ScrapeX make its own. In storage.local, not in memory: where a
//: business's data lands is a decision, and one nobody should have to make
//: again every time the panel closes.
const TARGET_SHEET_KEY = "scrapexTargetSheet";

async function chosenTarget() {
  const held = await chrome.storage.local.get(TARGET_SHEET_KEY);
  const sheet = held[TARGET_SHEET_KEY];
  return sheet && sheet.id ? sheet : null;
}

/**
 * WHERE THE ROWS ACTUALLY GO — the only answer to that question.
 *
 * Choosing a spreadsheet through the Picker used to paint a link, say "ScrapeX
 * can now write to it", and change nothing: every export went on
 * finding-or-creating "ScrapeX Data" by name. The panel told the truth about
 * the permission and a lie about the destination, which is the worse half to be
 * wrong about — the owner would have found their rows in the wrong file, or not
 * found them at all.
 */
async function whereExportsGo(token) {
  const chosen = await chosenTarget();
  if (chosen) return chosen;
  const folder = await ensureFolder(token, SHEET_FOLDER);
  return ensureSpreadsheet(token, DEFAULT_WORKBOOK, {folder});
}

/** Say, in the panel, which workbook the next export will be written into. */
function renderSheetTarget(sheet, {chosen = false} = {}) {
  const link = $("sheet-link");
  if (!link) return;
  if (!sheet) {
    link.textContent = "";
    return;
  }
  const anchor = `<a class="link" href="${esc(sheet.url)}" target="_blank" `
    + `rel="noreferrer noopener">${esc(sheet.name)}</a>`;
  link.innerHTML = chosen
    ? `Exports go to ${anchor} — the one you chose. Press `
      + `<b>Create a spreadsheet</b> to go back to ScrapeX's own workbook.`
    : `Exports go to ${anchor}.`;
}

async function createSpreadsheet(token) {
  const folder = await ensureFolder(token, SHEET_FOLDER);
  const sheet = await ensureSpreadsheet(token, DEFAULT_WORKBOOK, {folder});

  // THE WAY BACK. This button is the only route from a chosen workbook to
  // ScrapeX's own, so it clears the choice rather than leaving two answers to
  // "where do exports go" and picking one silently.
  const returning = Boolean(await chosenTarget());
  await chrome.storage.local.remove(TARGET_SHEET_KEY);
  renderSheetTarget(sheet);

  if (returning) {
    return `Exports go back to "${sheet.name}" in ${SHEET_FOLDER}.`;
  }
  return sheet.created
    ? `Created "${sheet.name}" in ${SHEET_FOLDER}.`
    : `"${sheet.name}" already exists — the link is below.`;
}

function wireGoogleControls() {
  wireBackupDoors();
  const actions = [
    ["drive-backup", "Backing up…", backUpToDrive],
    ["drive-restore", "Asking Drive about the latest backup…", fetchFromDrive],
    ["drive-fetch", "Fetching the backup from Drive…",
     fetchBackupFromDrive],
    ["sheet-create", "Creating the spreadsheet…", createSpreadsheet],
  ];
  // Wired apart from the three above because it does NOT follow their shape:
  // it opens a tab and waits on the owner rather than running a request, so it
  // must not disable the row or claim to be working while nothing is.
  // THE SAME ACTION, ON THE SCREEN THAT SHOWS ITS RESULT. Not a second way of
  // taking a backup -- `backUpToDrive` is still the only one -- but a second
  // door to it, reporting into Manage account's own status line and refreshing
  // the list below when it lands.
  // WHERE TO PUT THE FILE, which is the first thing somebody arriving with a
  // download needs and had no control at all: `POST /api/storage/open-folder`
  // has existed, taking `which` from a fixed set so no path can come from the
  // page, and nothing in this panel called it (#868).
  const showFolder = $("db-open-backups");
  if (showFolder) {
    showFolder.addEventListener("click", async () => {
      showFolder.disabled = true;
      try {
        await post("/api/storage/open-folder", { which: "backups" });
      } catch (error) {
        out("db-bundle-hint", esc(
        `The folder could not be opened: ${(error && error.message) || "the engine did not answer"}`), "err");
      } finally {
        showFolder.disabled = false;
      }
    });
  }

  const manage = $("manage-backup");
  if (manage) {
    manage.addEventListener("click", () => runGoogleAction(
      manage, "Backing up…", backUpToDrive, {
        report: "manage-backup-msg",
        bar: ["manage-backup-progress", "manage-backup-progress-fill"],
        steps: "manage-backup-steps",
        then: loadManageAccount,
      }));
  }

  const choose = $("sheet-choose");
  if (choose) choose.addEventListener("click", () => pickExistingSpreadsheet());

  // WHERE EXPORTS GO, SAID BEFORE ANYTHING IS EXPORTED. A choice made last week
  // is still in force this morning, and a panel that shows nothing until the
  // owner presses something leaves them to remember it themselves.
  chosenTarget().then((sheet) => {
    if (sheet) renderSheetTarget(sheet, {chosen: true});
  }, () => {});

  for (const [id, working, action] of actions) {
    const button = $(id);
    if (button) {
      button.addEventListener("click", () =>
        runGoogleAction(button, working, action));
    }
  }
}

function wireDeferredControls() {
  if (deferredControlsWired) return;
  deferredControlsWired = true;
  wireGoogleControls();
  // `[data-sect]` is load-bearing: other buttons borrow the `.sect` LOOK (the
  // Advanced-settings toggle does), and without the attribute filter they get
  // this handler too and blow up on a null target.
  document.querySelectorAll("button.sect[data-sect]").forEach((b) =>
    b.addEventListener("click", () => {
      const body = $(b.dataset.sect);
      const open = body.classList.toggle("hidden");
      b.setAttribute("aria-expanded", String(!open));
      if (!open && b.dataset.sect === "s-engine") maybeRenderAutostart();
    }));

  wireRuntimeRepair();
  $("db-integrity-check").addEventListener("click", checkIntegrityFromPanel);
  $("db-browser-copy").addEventListener("click", copyDatabasePath);
  wireSourceColumns();
  $("setup-recheck").addEventListener("click", render);
  $("engine-start").addEventListener("click", startEngineFromPanel);
  $("runtime-check-action").addEventListener("click", async () => {
    const button = $("runtime-check-action");
    if (button.dataset.action === "recheck") {
      $("diag-out").textContent = "";
      await render();
      return;
    }
    button.disabled = true;
    $("diag-out").textContent = "Running diagnostics…";
    const engine = await probeEngine();
    setStatus(engine);
    // A protocol mismatch OUTRANKS "reachable": an engine that answers while
    // speaking an older command surface produces 404s and missing fields, and
    // those read as broken features rather than as a stale engine. Say which
    // side is behind — the same sentence the native path has always given.
    $("diag-out").textContent = engine.protocolMismatch
      ? `The panel and the ScrapeX engine speak different protocol versions ` +
        `(panel ${engine.clientProtocol}, engine ${engine.engineProtocol}). ` +
        `Update whichever is older.`
      : engine.running
      ? `Engine reachable at ${await backendBase()} · version ${engine.version || "unknown"}`
      // Not "start it with a command": the owner does not use a terminal, so
      // naming one is a dead end dressed as help. The button above this one
      // starts it, and Windows starts it at logon.
      : `No engine at ${await backendBase()}. Press Start engine above — it also ` +
        `starts by itself when you sign in to Windows.`;
    button.disabled = false;
  });

  $("site-search").addEventListener("input", (e) => {
    state.filter = e.target.value; renderSites();
  });
  $("source-manager-filter").addEventListener("input", (e) => {
    state.sourceFilter = e.target.value;
    renderSourceManager();
  });
  $("source-manager-add").addEventListener("click", () => {
    showView("source");
    const choice = $("source-addsite");
    choice.checked = true;
    choice.dispatchEvent(new Event("change", {bubbles: true}));
    requestAnimationFrame(() => {
      $("source-detail").scrollIntoView({
        behavior: reduceMotion.matches ? "auto" : "smooth", block: "start",
      });
      $("url").focus({preventScroll: true});
    });
  });
  $("source-edit-back").addEventListener("click", () => {
    const sourceKey = state.editingSourceKey;
    showView("sources");
    requestAnimationFrame(() =>
      document.querySelector(`[data-edit-source="${CSS.escape(sourceKey || "")}"]`)
        ?.focus({preventScroll: true}));
  });
  $("source-edit-schedule-link").addEventListener("click", () =>
    openScheduleRow(state.editingSourceKey));
  $("source-edit-robots-look").addEventListener("click", lookAtRobots);
  document.querySelectorAll("[data-clear-rule]").forEach((button) =>
    button.addEventListener("click", () => clearSourceRule(button.dataset.clearRule)));
  $("source-edit-robots").addEventListener("change", () => {
    const choice = $("source-edit-robots").value;
    $("source-edit-robots-custom").classList.toggle("hidden", choice !== "custom");
    const delay = $("source-edit-robots-delay").value.trim();
    renderRobotsChoice({robots: choice, robots_custom: {
      enforce_disallow: $("source-edit-robots-enforce").checked,
      crawl_delay_s: delay === "" ? null : ruleNumber(delay),
    }});
  });
  $("source-edit-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    await saveSourceEditor();
  });
  $("source-edit-rename").addEventListener("click", renameSourceKey);
  $("source-edit-remove").addEventListener("click", stopTrackingSource);
  $("source-edit-wipe").addEventListener("click", wipeSourceData);
  $("select-all").addEventListener("click", () => {
    // What is VISIBLE, not what exists: with a search term typed, taking the
    // whole catalogue left the count contradicting the list on screen.
    visibleSources().filter((s) => s.implemented)
      .forEach((s) => state.selected.add(s.source_key));
    renderSites();
  });
  $("clear-sel").addEventListener("click", () => { state.selected.clear(); renderSites(); });

  $("adv-toggle").addEventListener("click", (e) => {
    const open = $("adv").classList.toggle("hidden");
    e.target.setAttribute("aria-expanded", String(!open));
  });
  $("add-btn").addEventListener("click", addSite);
  document.querySelectorAll("input[name='add-system']").forEach((radio) => {
    radio.addEventListener("change", applyAddSystem);
  });
  applyAddSystem();
  $("check").addEventListener("click", probe);
  $("cur-use").addEventListener("click", () => {
    showSourceDetail($("cur-url").textContent.trim());
    probe();
  });
  $("urls-check").addEventListener("click", checkPastedUrls);
  // Re-read the active tab whenever the owner touches Current Page. `change`
  // alone is unreachable: the radio ships already checked, and a radio only
  // fires change when it BECOMES checked. `click` on the label fires either way.
  document.getElementById("source-current").addEventListener("change", loadCurrentPage);
  document.querySelector('label[for="source-current"]')
    .addEventListener("click", loadCurrentPage);
  $("url").addEventListener("keydown", (e) => { if (e.key === "Enter") probe(); });

  // THE JOBS PAGE IS LIVE, so it has no Refresh: the panel's one tick feeds it (#1542).
  wireJobsPage();
  wireSchedulesPage();
  wireScheduleSheet();

  runModeSelectUi = setupRunModeSelect();
  $("run-mode").addEventListener("change", refreshMode);
  $("run").addEventListener("click", startRun);
  // A PRESS ON THE DISABLED START MOVES NO FOCUS. Chrome sends it `pointerdown` and then
  // gives focus to what contains it, the Run page (`tabindex="0"`), and a question the
  // press finds open would return focus there instead of to Start.
  $("run").addEventListener("pointerdown", (event) => {
    if ($("run").disabled) event.preventDefault();
  });

  // ONE split button (the shared component the dataset Export uses), no more
  // "Pause auto-scroll" — the primary copies what is on screen, the menu
  // downloads the engine's complete record. Same actions from either place.
  window.ScrapeXSplitButton.wire($("activity").querySelector(".split-button"),
    (action) => {
      if (action === "copy") {
        navigator.clipboard.writeText(
          state.logs.map((l) => `${l.logged_at || ""} ${l.level} ${l.message}`).join("\n"));
      } else if (action === "download") {
        // No ?limit: the download is the FULL log, every entry, which is the
        // whole reason it is a separate action from Copy visible.
        if (state.jobRef) openTab(`/api/jobs/${state.jobRef}/logs`);
      }
    });

  $("mini-view").addEventListener("click", () => {
    showView("run"); $("activity").scrollIntoView({ behavior: "smooth", block: "center" });
  });
  $("mini-pause").addEventListener("click", (e) => controlJob(e.target.dataset.control || "pause"));
  $("mini-cancel").addEventListener("click", () => controlJob("cancel"));

  $("open-workbook").addEventListener("click", () => openTab("/data"));

  $("save").addEventListener("click", async () => {
    await setBackend($("backend").value);
    const moved = activateBackend(await getBackend());
    await Promise.allSettled([
      window.ScrapeXAppearance?.connect(moved),
      window.ScrapeXTime?.connect(moved),
      adoptUiContract(),
    ]);
    await render();
  });
  $("how").addEventListener("click", () =>
    chrome.tabs.create({ url: chrome.runtime.getURL("onboarding.html") }));
  // chrome.runtime.getURL, not openTab: openTab prefixes the ENGINE's address,
  // and the Console has nothing to do with the engine. This one opens a page
  // that ships inside the extension, so it works with the engine stopped.
  $("console-open").addEventListener("click", () =>
    chrome.tabs.create({ url: chrome.runtime.getURL("console.html") }));
  $("open-browse").addEventListener("click", () => openTab("/"));
  // The workspace opens with the Storage section already expanded, so the link
  // lands on what it promised rather than on a wall of closed rows.
  $("open-storage").addEventListener("click", () => openTab("/settings#s-storage"));

  // Crawl pace and engine control. Loaded when the section is OPENED rather
  // than at boot: the panel must not spend a request on a page the owner may
  // never expand, and a stale value is worse than a late one.
  $("crawl-save").addEventListener("click", saveCrawlSettings);
  $("crawl_honour_delay").addEventListener("change", crawlPaceEffect);
  $("crawl_min_interval_s").addEventListener("input", crawlPaceEffect);
  $("crawl_parallel_sources").addEventListener("input", crawlParallelEffect);
  document.querySelector('[data-sect="s-crawl"]')
    .addEventListener("click", () => {
      if (!$("s-crawl").classList.contains("hidden")) loadCrawlSettings();
    });

  financeCurrencySelectUi = setupFinanceConverterSelect({
    selectId: "finance-converter-currency",
    triggerId: "finance-converter-currency-trigger",
    listId: "finance-converter-currency-list",
    labelPrefix: "Source currency",
  });
  financeTargetSelectUi = setupFinanceConverterSelect({
    selectId: "finance-converter-target",
    triggerId: "finance-converter-target-trigger",
    listId: "finance-converter-target-list",
    labelPrefix: "Target currency",
  });
  $("finance-save").addEventListener("click", saveGoogleFinance);
  $("google_finance_auto_refresh").addEventListener("change", renderFinanceSaveState);
  $("google_finance_refresh_hours").addEventListener("input", renderFinanceSaveState);
  $("finance-refresh").addEventListener("click", refreshGoogleFinance);
  $("fx-sheet-create").addEventListener("click", () =>
    runExchangeRateSheet({recreate: Boolean(fxSheet.stored.id)}));
  $("fx-sheet-update").addEventListener("click", () => runExchangeRateSheet());
  $("fx-sheet-restore").addEventListener("click", restoreExchangeRateSheet);
  $("fx-sheet-copy").addEventListener("click", pressExchangeRateSheetLink);
  $("fx-sheet-tsv").addEventListener("input", editExchangeRateSheetLink);
  $("fx-sheet-tsv").addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if ($("fx-sheet-copy").dataset.mode === "save" && !$("fx-sheet-copy").disabled) {
      saveExchangeRateSheetLink();
    }
  });
  $("fx-sheet-auto").addEventListener("change", switchExchangeRateSheet);
  $("ds-sheet-create").addEventListener("click", () => askDieselWorker("create"));
  $("ds-sheet-update").addEventListener("click", () => askDieselWorker("update"));
  $("ds-sheet-restore").addEventListener("click", () => askDieselWorker("restore"));
  $("ds-sheet-save").addEventListener("click", saveDieselSheetLink);
  $("ds-sheet-tsv").addEventListener("input", editDieselSheetLink);
  $("ds-sheet-tsv").addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (!$("ds-sheet-save").disabled) saveDieselSheetLink();
  });
  $("ds-sheet-auto").addEventListener("change", switchDieselSheet);
  // The worker writes while the card is open, and the card follows it (#2204).
  if (chrome.storage.onChanged) {
    const dieselKeys = [DS_STORE_KEY, DS_ENGINE_KEY, DS_AUTO_KEY, DS_LINK_KEY, DS_CHECK_KEY];
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local" || !dieselKeys.some((key) => key in changes)) return;
      loadDieselSheet({peek: false});
    });
  }
  // The hourly check writes from the service worker; an open card follows it.
  if (chrome.storage.onChanged) {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local" || fxSheet.busy) return;
      if (!(STORE_KEY in changes || LINK_KEY in changes || CHECK_KEY in changes)) return;
      const sheet = changes[STORE_KEY];
      if (sheet && (sheet.oldValue || {}).running && !(sheet.newValue || {}).running) {
        loadExchangeRateSheet({askGoogle: false});
        return;
      }
      // The record, the saved link and its check are three keys (#2196): read them as one.
      readStored().then((stored) => {
        fxSheet.stored = stored;
        renderExchangeRateSheet();
      }, (err) => {
        fxSheet.readError = String((err && err.message) || err);
        renderExchangeRateSheet();
      });
    });
  }
  $("finance-converter-amount").addEventListener("input", updateFinanceConverter);
  $("finance-converter-currency").addEventListener("change", updateFinanceConverter);
  $("finance-dataset").addEventListener("click", () => openTab("/data/google-finance"));
  // The formatter has already read the small local preference. The expensive
  // option list is built only when Settings is entered.
  window.ScrapeXTime.subscribe(() => {
    if (timeZoneControlReady) timeZoneEffect();
    if (state.financeStatus) renderGoogleFinanceStatus(state.financeStatus);
    // An ended job's start and end, in the new zone. Only those: a redraw of the whole card
    // would take away whatever he had selected on it, for one line's sake.
    if (activityEnded) drawActivityWhen(activityEnded);
  });

  refreshMode();
  // The Engine page's overflow menu. Deferred with the rest: it is a menu on a
  // destination nobody is looking at when the panel opens, and none of the
  // three things it offers exists before the shell is on screen.
  bindEngineScreens();
}

// WHAT THE CRAWL CALLS ITSELF, taken from the browser this panel runs in.
//
// The engine used to name the tool in every request — `ScrapeX/0.1 (+contact:
// owner)` — which told every site who was crawling it and bought nothing back:
// "owner" is no contact, and no site keys a rule to that name. The engine's own
// fallback is a fixed Chrome string; this makes it the REAL one, so it follows
// Chrome's updates instead of ageing into a signature of its own, and so a site
// seeing this machine browse and crawl from one IP sees one agent, not two.
//
// Reported, never asked: no field writes this key, and `crawl_user_agent` —
// what the owner typed — still wins over it in `resolve_user_agent`.
//
// WRITES ONLY ON CHANGE. A POST costs the engine's write lock, which a running
// crawl holds; Chrome's agent changes every few weeks, so comparing first turns
// one write per panel open into a handful per year, and a crawling engine is
// not disturbed by a panel that merely opened.
// `Sec-CH-UA`, formatted exactly as Chrome sends it.
//
// COPIED, NOT COMPUTED. Chrome's GREASE entry — "Not?A_Brand" and its rotating
// siblings — exists so that nobody can derive this list, and its version is not
// the browser's. Building it from a version number in the engine would announce
// a browser that does not exist, which is a sharper tell than sending nothing.
// `navigator.userAgentData` is unavailable outside secure contexts and on
// non-Chromium engines, and "" there is correct: the engine then falls back to
// a derived value it knows is approximate.
function reportedClientHints() {
  const brands = navigator.userAgentData && navigator.userAgentData.brands;
  if (!Array.isArray(brands) || !brands.length) return "";
  return brands.map((b) => `"${b.brand}";v="${b.version}"`).join(", ");
}

async function reportBrowserUserAgent(engineReady) {
  const agent = navigator.userAgent;
  if (!agent) return;
  const hints = reportedClientHints();
  try {
    // WAIT FOR THE ENGINE'S ANSWER BEFORE ASKING THE VERSION QUESTION. The
    // gate below reads `state.engineVersion`, which `render()` settles, and
    // idle time is independent of it — so without this the gate could read an
    // unknown version, refuse for a reason that is not true, and leave the
    // agent unreported on an engine that supports it perfectly well.
    await engineReady;
    // §1.6: an engine older than this key answers 400 "unknown setting" for
    // the WHOLE request. Ask first, like every other capability.
    const refusal = capabilityRefusal("crawl_browser_user_agent");
    if (refusal) {
      markStartup("browser-agent-not-reported", {reason: refusal});
      return;
    }
    const stored = (await api("/api/settings")).settings || {};
    const held = (key) => {
      const raw = stored[key];
      return raw && typeof raw === "object" ? raw.value : raw;
    };
    // BOTH, or neither. The hints describe the agent; sending one without the
    // other leaves the engine building headers for a browser it is not using.
    if (held("crawl_browser_user_agent") === agent
        && held("crawl_browser_client_hints") === hints) return;
    await post("/api/settings", {
      crawl_browser_user_agent: agent,
      crawl_browser_client_hints: hints,
    });
    markStartup("browser-agent-reported", {changed: true});
  } catch (err) {
    // NOT swallowed, and not fatal either: the crawl falls back to the engine's
    // own Chrome string, which still names no tool. The panel records why so a
    // stale agent is diagnosable rather than mysterious.
    markStartup("browser-agent-not-reported", {reason: err && err.message || "unknown"});
  }
}

function scheduleNonCriticalStartup(backendPromise, enginePromise) {
  afterIdle(async () => {
    let failure = null;
    try {
      const backend = await backendPromise;
      await Promise.allSettled([
        window.ScrapeXAppearance?.connect(backend),
        // The zone travels the same road as appearance, after the locally saved
        // preference has already painted the document.
        window.ScrapeXTime?.connect(backend),
        adoptUiContract(),
        // Idle, like its neighbours: the agent matters at the next crawl, not
        // at paint, and it must never hold up the shell. It waits on the engine
        // answer for its version gate — see the function.
        reportBrowserUserAgent(enginePromise),
      ]);
      // AFTER the shell is settled, never during it. A crawl that was already
      // running has to be found (issue 161), and /api/jobs is destination data
      // that the startup path is forbidden to touch — three tests hold that
      // rule and they are right to. Idle time is where the two fit together.
      await reattachToRunningJob();
    } catch (error) {
      failure = error && error.message || "unknown";
    }
    // THE PHASE SAYS WHEN IT IS DONE. `fully-settled` fires from the account and
    // engine promises and is NOT the end of startup: ScrapeXAppearance, ScrapeXTime
    // and the reattach all land here, afterwards. A test that read one of them was
    // relying on a 500ms sleep outlasting this, which it did not always do --
    // `afterIdle`'s own fallback is 750ms. Marked so a barrier can wait for it
    // instead of guessing, and marked in every path so a waiter cannot hang.
    markStartup("idle-work-done", {failure});
  });
}

async function init() {
  wireStartupShell();
  const paintOpportunity = await afterNextPaint({signal: pageController.signal});
  if (paintOpportunity.source === "cancelled" || pageController.signal.aborted) return;
  // FCP remains the authoritative browser paint measurement. This mark records
  // that startup yielded a bounded renderer opportunity before remote work.
  markStartup("shell-post-opportunity", {
    source: paintOpportunity.source,
    visibilityState: document.visibilityState,
  });

  // These start in the same turn and settle independently. The Engine only
  // waits for its backend address; it never waits for Chrome/Google account work.
  const backendPromise = backendBase().then((backend) => {
    $("backend").value = backend;
    return backend;
  });
  const accountPromise = loadAccount();
  // `render()` is what settles state.engineUp, so the reattach hangs off it
  // rather than racing it. A crawl that was already running is adopted here,
  // on whatever view the panel opened — see reattachToRunningJob (issue 161).
  const enginePromise = backendPromise.then(() => render());
  Promise.allSettled([accountPromise, enginePromise]).then(() => {
    markStartup("fully-settled", {
      account: state.token ? "signed-in" : "signed-out",
      engine: state.engineState,
    });
  });

  wireDeferredControls();
  scheduleNonCriticalStartup(backendPromise, enginePromise);
}

function closePanelWork() {
  accountGeneration += 1;
  engineGeneration += 1;
  clearTimeout(pollTimer);
  pollTimer = null;
  pageController.abort();
  abortBackend();
}

window.addEventListener("pagehide", closePanelWork, {once: true});
window.addEventListener("beforeunload", closePanelWork, {once: true});
// START NOW IF THE DOCUMENT IS ALREADY PARSED, and only wait if it is not.
//
// This waited unconditionally on DOMContentLoaded, which was right while the
// module was loaded from a <script> tag in the markup. It is not any more:
// boot-app.js appends this module when `load` fires, so DOMContentLoaded is long
// past by the time this line runs and the listener would never be called. The
// panel painted immediately and then did nothing at all -- every button dead,
// no engine check, no account -- which is how the owner found it.
//
// `readyState` is the question that has an answer in both worlds: "loading"
// means the event is still coming, anything else means it has been and gone.
function startPanel() {
  init().catch((error) => {
    markStartup("startup-failed", {message: error && error.message || "unknown"});
    console.error("ScrapeX panel startup failed", error);
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", startPanel, {once: true});
} else {
  startPanel();
}

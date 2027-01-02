// The exchange-rate sheet the RateX add-in reads (#2185, design #2186).
//
// One Google spreadsheet in the owner's Drive, made and kept by this extension: the
// central-bank rates the engine stored, as T_EXCHANGE_RATES (every RATE_KEY ever stored,
// at its newest reading) and T_EXCHANGE_RATES_LATEST (each bank's newest day). The engine
// says what goes in it (`GET /api/exchange-rates/sheet`, scrapex/exchangerates.py) and
// this module writes it. The panel's Update now and the worker's hourly alarm both call
// `updateSheet`, so there is one way the sheet is written.
//
// What is kept between writes lives in chrome.storage.local under STORE_KEY: the
// spreadsheet's id and link, the account that made it, the tabs' gids, the last stored
// row written (`lastId`), when it was written and checked, what the last write left in
// the history (its header, its row count, its newest key and when that key was written),
// the switch, the last outcome, and a lock while a write runs. The link the owner pasted
// for the add-in and its last check live apart, under LINK_KEY (#2196): a write run
// writes STORE_KEY back after every piece from the copy it read when it started, so a
// link kept in that record and saved meanwhile was undone by the run's next save.

import { accountFor, getToken } from "./identity.js";
import {
  appendRows, createSpreadsheet, fileState, putRows, readColumn, sheetHash, SheetsError,
  updateRows, writeTab,
} from "./sheets.js";

export const STORE_KEY = "exchangeRateSheet";
//: The add-in's link, written only by Save and by the link check, never by a write run.
export const LINK_KEY = "exchangeRateSheetLink";
//: A later check of that link, written only by the checks: Save and a check never write
//: the same key, so neither can undo the other, whichever finishes last.
export const CHECK_KEY = "exchangeRateSheetLinkCheck";
export const ALARM = "exchange-rate-sheet";
//: The switch's promise, "Checks for new rates every hour while Chrome is open."
export const PERIOD_MINUTES = 60;
//: A lock older than this was left by a write that died with its worker or its panel;
//: the longest write measured is the first, a piece of 20,000 rows at a time.
export const LOCK_MINUTES = 15;

const RATE_LIMITED = new Set(["rateLimitExceeded", "userRateLimitExceeded",
                              "RESOURCE_EXHAUSTED"]);
const SIGN_IN_AGAIN = new Set(["insufficientPermissions", "forbidden", "PERMISSION_DENIED",
                               "authError", "UNAUTHENTICATED"]);

export const SHEET_ROUTE = "/api/exchange-rates/sheet";

/** One page of the engine's sheet route. Its fields are asserted: a changed answer fails here. */
export async function readEnginePage(afterId, {base, peek = false, fetchImpl = fetch}) {
  const query = {after_id: String(afterId)};
  if (peek) query.peek = "true";
  let response;
  try {
    response = await fetchImpl(`${base}${SHEET_ROUTE}?${new URLSearchParams(query)}`);
  } catch (_) {
    throw new SheetsError("The engine was not running.", null, "engine-down");
  }
  if (!response.ok) {
    let detail = "";
    try { detail = (await response.json()).detail || ""; } catch (_) { /* no body */ }
    throw new SheetsError(
      `The engine answered ${response.status}${detail ? `: ${detail}` : ""}.`,
      null, "engine");
  }
  const page = await response.json();
  for (const field of ["title", "header", "history_tab", "latest_tab", "history", "latest",
                       "last_id", "more", "pending", "summary"]) {
    if (!(field in page)) {
      throw new SheetsError(`The engine's sheet answer has no ${field}.`, null, "engine");
    }
  }
  return page;
}

/**
 * The sheet's record, with the add-in's link as `link` when one was saved for this very
 * sheet: a link carries the id of the sheet it was saved for, so a recreated sheet,
 * which has a new id and a new published link, starts with none.
 */
export async function readStored(storage = chrome.storage.local) {
  return withLink((await storage.get(STORE_KEY))[STORE_KEY] || {},
                  (await storage.get(LINK_KEY))[LINK_KEY],
                  (await storage.get(CHECK_KEY))[CHECK_KEY]);
}

/**
 * The record with `link` set to the saved link when it was saved for this sheet, else
 * none; and with its latest check when that check was of this very save (`savedAt`), so a
 * check that began before a newer Save is never shown.
 */
export function withLink(record, link, check = null) {
  const {link: _ignored, ...rest} = record;
  if (!link || !rest.id || link.sheetId !== rest.id) return rest;
  const current = check && check.url === link.url && check.sheetId === link.sheetId
    && check.savedAt === link.savedAt && check.checkedAt >= link.checkedAt;
  return {...rest, link: current ? check : link};
}

/** The sheet's record, without the link, which only `writeLink` writes. */
export async function writeStored(record, storage = chrome.storage.local) {
  const {link: _ignored, ...rest} = record;
  await storage.set({[STORE_KEY]: rest});
}

/** Keep the link the owner saved, with Save's own check: the paste always wins. */
export async function writeLink(link, storage = chrome.storage.local) {
  await storage.set({[LINK_KEY]: link});
}

/** Keep a later check of the saved link, under its own key; `withLink` decides if it shows. */
export async function writeCheck(link, storage = chrome.storage.local) {
  await storage.set({[CHECK_KEY]: link});
}

/**
 * Chrome's silent token for a sheet's own account, for a write with no window (both sheets'
 * workers). No token, or a token for another account than the one that made the sheet, is a
 * SheetsError the card can say; nothing here opens a sign-in.
 */
export async function silentSheetToken(stored, {identity, runtime, fetchImpl}) {
  const held = await getToken({interactive: false, identity, runtime});
  if (held.state !== "ok") {
    throw new SheetsError("Chrome is not signed in to Google.", 401, "no-token");
  }
  const who = await accountFor(held.token, fetchImpl);
  const email = who.state === "ok" ? who.account.email : "";
  if (stored.account && email !== stored.account) {
    throw new SheetsError(`Chrome is signed in as ${email || "another account"}, and the ` +
                          `sheet belongs to ${stored.account}.`, null, "other-account");
  }
  return {token: held.token, email};
}

/** Whether another write holds the lock, at `now`. */
export function isLocked(stored, now = Date.now()) {
  const at = Date.parse((stored.running && stored.running.at) || "");
  return Number.isFinite(at) && now - at < LOCK_MINUTES * 60_000;
}

/** The link the owner saved for the add-in, or "" for none (#2196). */
export function addInLink(stored) {
  return (stored.id && stored.link && stored.link.url) || "";
}

// ---- the add-in's link (#2196) -------------------------------------------------------
//
// Google gives a sheet's Publish-to-web link (/d/e/2PACX-…/pub) only in its own dialog,
// never to an API, and the file-id form answers 401 to a reader with no sign-in. So the
// owner pastes the link once, and the card keeps it only after reading it the way the
// add-in does: no cookies, 200, the rates header first, and the rows the last write left.
// Google's answers carry Access-Control-Allow-Origin, so this needs no host permission.

//: A miss of the newest rows turns red only in a later run and this long after the write:
//: Google republishes within minutes, so a sooner miss is Google still working.
export const LINK_GRACE_MINUTES = 15;

const PUBLISH_PATH = /^\/spreadsheets\/d\/e\/2PACX-[\w-]+\/pub$/;

/** The pasted text as a Publish-to-web TSV link, or a `shape` SheetsError. */
export function parsePublishLink(text) {
  const raw = String(text || "").trim();
  let url = null;
  try {
    url = new URL(raw);
  } catch (_) {
    // Not a URL at all: refused below with the same words as any other wrong link.
  }
  if (!url || url.protocol !== "https:" || url.hostname !== "docs.google.com"
      || !PUBLISH_PATH.test(url.pathname) || url.searchParams.get("output") !== "tsv") {
    throw new SheetsError("This is not a Publish to web link.", null, "shape");
  }
  return url.href;
}

/** Read the published cells with no cookies, as the add-in does. */
export async function readPublishedCells(url, {fetchImpl = fetch} = {}) {
  let response;
  try {
    response = await fetchImpl(url, {credentials: "omit", cache: "no-store"});
  } catch (_) {
    return {status: null, unreachable: true};
  }
  if (response.status !== 200) return {status: response.status};
  let body;
  try {
    body = await response.text();
  } catch (_) {
    return {status: null, unreachable: true};
  }
  const lines = body.split(/\r?\n/);
  if (lines.length && lines[lines.length - 1] === "") lines.pop();
  return {status: 200, cells: lines.map((line) => line.split("\t"))};
}

/** The link check counts every data row, even one whose first cell is empty. */
export async function readPublished(url, {fetchImpl = fetch} = {}) {
  const read = await readPublishedCells(url, {fetchImpl});
  if (read.status !== 200) return read;
  const {cells} = read;
  const header = cells[0] || [""];
  const keys = cells.slice(1).map((row) => row[0]);
  return {status: 200, header, keys, rows: keys.length, hash: await sheetHash(cells)};
}

export const sameHeader = (a, b) => Array.isArray(b) && a.length === b.length
  && a.every((cell, index) => cell === b[index]);

/**
 * What one read of the link says, against what the last write left (`stored`).
 *
 * `atSave` is the owner's Save; `runStartedAt` is the start of the write run that checks.
 * The order is #2196's: a refusal, then the newest key, then the row count. A miss of the
 * newest key never reads as the wrong tab, because rows are appended in order: a copy that
 * holds the newest key holds the whole write.
 */
export function judgeLink(read, stored, {at, atSave = false, runStartedAt = ""} = {}) {
  if (read.unreachable) return {result: "unreachable"};
  if (read.status !== 200) return {result: "status", status: read.status};
  // A sheet no write of this build has reached keeps no header yet; the owner's rule for
  // it is a 200 that starts with the RATE_KEY header (#2196), checked on its first cell.
  if (stored.header ? !sameHeader(read.header, stored.header) : read.header[0] !== "RATE_KEY") {
    return {result: "header"};
  }
  if (!stored.header || !stored.newestKey) return {result: "basic"};
  if (!read.keys.includes(stored.newestKey)) {
    const written = Date.parse(stored.newestWrittenAt || "");
    const later = Boolean(runStartedAt) && Number.isFinite(written)
      && Date.parse(runStartedAt) > written;
    const long = Number.isFinite(written)
      && Date.parse(at) - written >= LINK_GRACE_MINUTES * 60_000;
    return {result: !atSave && later && long ? "late" : "behind",
            writtenAt: stored.newestWrittenAt};
  }
  if (read.rows < (stored.historyRowsAfter || 0)) {
    return {result: "rows", rows: read.rows, expected: stored.historyRowsAfter};
  }
  return {result: "pass"};
}

//: Results that refuse a link at Save; at a later check the link is kept and they show.
const REFUSED = new Set(["unreachable", "status", "header", "rows"]);
//: Results that put the card's status on "The add-in's link needs attention".
const NEEDS_ATTENTION = new Set(["late", "status", "header", "rows"]);

/**
 * The owner's Save: the link checked, and the record to keep, or the refusal. Answers
 * `{record}` when kept, `{refused}` (a judgement, or `{result: "shape"}`) when not. The
 * caller keeps `record.link` with `writeLink`, never the record: a
 * write run may be saving the record meanwhile. A recreated sheet's note needs no
 * clearing, as it shows only while this sheet has no link.
 */
export async function saveLink(text, stored, {fetchImpl = fetch,
                                              now = () => new Date().toISOString()} = {}) {
  let url;
  try {
    url = parsePublishLink(text);
  } catch (_) {
    return {refused: {result: "shape"}};
  }
  const at = now();
  const judged = judgeLink(await readPublished(url, {fetchImpl}), stored, {at, atSave: true});
  if (REFUSED.has(judged.result)) return {refused: judged};
  return {record: {...stored,
                   link: {url, sheetId: stored.id, savedAt: at, checkedAt: at, ...judged}}};
}

/**
 * Check the saved link again, after a write run, whatever the write's outcome. Answers the
 * record with the new check as `link`; the caller keeps it with `writeCheck`, and it shows
 * only while it is the check of the save it read; `withLink` drops it
 * if a newer Save replaced the link meanwhile.
 */
export async function checkSavedLink(stored, {fetchImpl = fetch, runStartedAt = "",
                                              now = () => new Date().toISOString()} = {}) {
  const url = addInLink(stored);
  if (!url) return stored;
  const at = now();
  const judged = judgeLink(await readPublished(url, {fetchImpl}), stored,
                           {at, runStartedAt});
  return {...stored, link: {url, sheetId: stored.id, savedAt: stored.link.savedAt,
                            checkedAt: at, ...judged}};
}

/**
 * Whether the saved link's last check is a problem: the status names the link, and the
 * result line under the field reads red.
 */
export function linkNeedsAttention(stored) {
  return Boolean(addInLink(stored) && NEEDS_ATTENTION.has(stored.link.result));
}

//: The Publish-to-web steps: one owner of them, the hint under the field.
export const PUBLISH_STEPS =
  "In the sheet, choose File › Share › Publish to web, pick T_EXCHANGE_RATES and " +
  "Tab-separated values (.tsv), keep “Automatically republish when changes are made” " +
  "ticked, press Publish, and paste the link it gives you here.";
export const SAVED_HINT = "Paste it in the add-in's config sheet.";
export const NO_LINK = "No link saved for the add-in.";
export const RECREATED_LINK =
  "This is a new sheet, so it has a new link. Publish it, paste the link here, then " +
  "replace the old link in the add-in's config sheet.";
export const NOT_CHECKED = "Not checked yet. Press Save to check it.";

const rowCount = (n) => `${Number(n).toLocaleString("en-US")} row${n === 1 ? "" : "s"}`;

/** Why a pasted link was not kept: the result line under the field, at Save. */
export function refusalText(refused) {
  switch (refused.result) {
    case "shape":
      return "This is not a Publish to web link. A Publish to web link starts with " +
        "https://docs.google.com/spreadsheets/d/e/ and has output=tsv.";
    case "unreachable":
      return "Could not reach Google. Check the connection, then save again.";
    case "status":
      return `Google answered ${refused.status}. Check that the sheet is published to the ` +
        "web, then save again.";
    case "header":
      return "Its first row is not the rates header (RATE_KEY…). Publish T_EXCHANGE_RATES " +
        "as .tsv.";
    case "rows":
      return `This link shows ${rowCount(refused.rows)}; T_EXCHANGE_RATES holds ` +
        `${rowCount(refused.expected)}. Publish T_EXCHANGE_RATES.`;
    case "failed":
      return `Could not save the link: ${refused.message}. Save again.`;
    default:
      throw new Error(`No refusal text for ${refused.result}.`);
  }
}

/**
 * The saved link's last check, as the result line says it. `when(iso)` says a time with
 * its day; the switch decides who checks next.
 */
export function linkText(stored, {when}) {
  const link = stored.link;
  const again = stored.auto ? "The card checks again in an hour." : "Update now checks it again.";
  const head = `Link checked ${when(link.checkedAt)}: `;
  switch (link.result) {
    case "pass":
      return `${head}it shows the newest rows.`;
    case "basic":
      return `${head}it answers with the rates header. The card checks the rows after the ` +
        "next write.";
    case "behind":
      return `${head}Google has not republished the rows written ${when(link.writtenAt)} ` +
        `yet. ${again}`;
    case "late":
      return `${head}the rows written ${when(link.writtenAt)} are still missing. In the ` +
        "sheet's Publish to web dialog, check that “Automatically republish when changes " +
        "are made” is ticked.";
    case "unreachable":
      return `${head}could not reach Google. ${again}`;
    case "status":
      return `${head}Google answered ${link.status}. Check that the sheet is still ` +
        "published to the web.";
    case "header":
      return `${head}its first row is not the rates header (RATE_KEY…). Publish ` +
        "T_EXCHANGE_RATES as .tsv.";
    case "rows":
      return `${head}this link shows ${rowCount(link.rows)}; T_EXCHANGE_RATES holds ` +
        `${rowCount(link.expected)}. Publish T_EXCHANGE_RATES.`;
    default:
      throw new Error(`No link text for ${link.result}.`);
  }
}

/**
 * Write what the engine stored since the last write.
 *
 * `readPage(afterId)` answers the engine's route. `save(record)` is called after each
 * step Google accepted, so a write that dies part-way resumes from the last piece Google
 * took instead of from the start, and the card shows the progress. A sheet that is gone
 * stops the write: a trashed one is restored by the owner, never recreated behind them.
 * `recreate` is the owner's Create the sheet after Google lost the old one.
 */
export async function updateSheet(token, {
  stored, account, readPage, save, recreate = false, fetchImpl = fetch,
  now = () => new Date().toISOString(), startedAt = now(),
}) {
  let record = {...stored};
  delete record.running;
  const progress = async (running) => {
    record = {...record, running: {...running, at: now()}};
    await save(record);
  };

  if (record.id && !recreate) {
    const file = await fileState(token, record.id, {fetchImpl});
    if (file.trashed) {
      throw new SheetsError("The sheet is in the Drive trash.", null, "trashed");
    }
  }

  const creating = !record.id || recreate;
  let page = await readPage(creating ? 0 : record.lastId || 0);
  if (creating) {
    await progress({phase: "creating"});
    const made = await createSpreadsheet(token, {
      title: page.title, tabs: [page.history_tab, page.latest_tab], fetchImpl,
    });
    record = {
      ...record, id: made.id, url: made.url, account,
      historyGid: made.gids[page.history_tab], latestGid: made.gids[page.latest_tab],
      lastId: 0, recreated: Boolean(stored.id), writtenAt: "",
      // A new sheet has a new published link: the old one reads a sheet nobody writes.
      link: null, historyRowsAfter: 0, newestKey: "", newestWrittenAt: "",
    };
    await putRows(token, made.id, {tab: page.history_tab, row: 1, rows: [page.header],
                                   fetchImpl});
    await save(record);
  }

  const first = page.pending;
  const rowOf = new Map();
  // What the history holds after each piece, for the link check (#2196): its data rows
  // (the header excluded) and its newest key. Rows are only ever appended, in order.
  let dataRows = 0;
  let newestKey = "";
  if (!creating) {
    const keys = await readColumn(token, record.id, {tab: page.history_tab, fetchImpl});
    if (keys.length && keys[0] !== page.header[0]) {
      throw new SheetsError(
        `The tab ${page.history_tab} no longer starts with ${page.header[0]}, so ScrapeX ` +
        "cannot tell which row holds which rate. Put the column back and update again.",
        null, "shape");
    }
    if (!keys.length) {
      await putRows(token, record.id, {tab: page.history_tab, row: 1, rows: [page.header],
                                       fetchImpl});
    }
    keys.forEach((key, index) => { if (index > 0 && key) rowOf.set(key, index + 1); });
    dataRows = Math.max(keys.length - 1, 0);
    newestKey = keys.slice(1).filter(Boolean).pop() || "";
  }
  record = {...record, header: page.header, historyRowsAfter: dataRows, newestKey,
            newestWrittenAt: record.newestWrittenAt || record.writtenAt || ""};
  const phase = creating || !record.lastId ? "history" : "updating";
  let wrote = 0;
  for (;;) {
    if (page.history.length) {
      await progress({phase, done: first - page.pending, total: first});
      const updates = [];
      const appends = [];
      for (const row of page.history) {
        const at = rowOf.get(row[0]);
        if (at) updates.push({row: at, values: row});
        else appends.push(row);
      }
      if (updates.length) {
        await updateRows(token, record.id, {tab: page.history_tab, rows: updates, fetchImpl});
      }
      if (appends.length) {
        const start = await appendRows(token, record.id, {
          tab: page.history_tab, rows: appends, fetchImpl,
        });
        appends.forEach((row, index) => rowOf.set(row[0], start + index));
        dataRows += appends.length;
        newestKey = appends[appends.length - 1][0];
        record = {...record, historyRowsAfter: dataRows, newestKey, newestWrittenAt: startedAt};
      }
      wrote += page.history.length;
    }
    record = {...record, lastId: page.last_id};
    await save(record);
    if (!page.more) break;
    page = await readPage(record.lastId);
  }

  await writeTab(token, record.id, {
    tab: page.latest_tab, header: page.header, rows: page.latest, fetchImpl,
  });

  const at = now();
  record = {
    ...record,
    checkedAt: at,
    writtenAt: wrote || creating ? at : record.writtenAt,
    summary: page.summary,
    latestRows: page.latest.length,
    pending: 0,
  };
  delete record.running;
  return {record, wrote};
}

/** What a failed write leaves on record: Google's status and its word, when it gave one. */
export function outcomeOf(error, {automatic = false, at = new Date().toISOString()} = {}) {
  return {
    at, ok: false, automatic,
    status: (error && error.status) || null,
    reason: (error && error.reason) || "",
    kind: (error && error.kind) || "",
    message: String((error && error.message) || error || "Unknown error"),
  };
}

function googleTitle(outcome) {
  return `Google returned ${outcome.status}: ${outcome.reason || outcome.message}`;
}

function nextStep(outcome, auto, check) {
  if (outcome.status === 401 || SIGN_IN_AGAIN.has(outcome.reason)) {
    return "Sign in again from the Account button";
  }
  if (outcome.status === 429) {
    return auto ? `The next ${check} check tries again` : "Press Update now in a few minutes";
  }
  if (RATE_LIMITED.has(outcome.reason)) return "Press Update now in a few minutes";
  return "Press Update now";
}

function cause(outcome) {
  if (outcome.kind === "engine-down") return "The engine was not running";
  if (outcome.status) return googleTitle(outcome);
  return outcome.message.replace(/[.\s]+$/, "");
}

/**
 * A failed write's status line, for both sheets' cards (#2186, #2204): the automatic
 * check's names its time and cause; a press's names Google's refusal and the next step.
 */
export function failedStatus(outcome, {auto, clock, check = "hourly"}) {
  if (outcome.automatic) {
    return {tone: "error", title: `The ${clock(outcome.at)} automatic update failed`,
            detail: `${cause(outcome)}. Press Update now`};
  }
  return {tone: "error", title: outcome.status ? googleTitle(outcome) : outcome.message,
          detail: nextStep(outcome, auto, check)};
}

const count = (n, word) => `${Number(n).toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;

/**
 * The card's status line, first match wins (#2186, the precedence on its record).
 *
 * `view`: engineUp, account (the signed-in address, "" when none), stored, file
 * (`{trashed}`, `{missing: true}` or null when not asked), summary and pending from the
 * engine, `clock(iso)` to say a time and `when(iso)` to say it with its day.
 */
export function sheetStatus(view) {
  const {engineUp, account, stored = {}, file = null, summary = null,
         pending = 0, clock, when, now = Date.now()} = view;
  if (!engineUp) {
    return {tone: "error", title: "The engine is not running", detail: "Start it from Engines"};
  }
  if (!account) {
    return {tone: "neutral", title: "Not signed in to Google",
            detail: stored.id ? "Sign in to update the sheet" : "Sign in from the Account button"};
  }
  if (stored.id && stored.account && stored.account !== account) {
    return {tone: "error", title: `Signed in as ${account}`,
            detail: `The sheet belongs to ${stored.account}`};
  }
  if (isLocked(stored, now)) {
    const running = stored.running;
    if (running.phase === "creating") {
      return {tone: "loading", title: "Creating the sheet", detail: "In your Google Drive"};
    }
    if (running.phase === "history") {
      return {tone: "loading", title: "Writing the history",
              detail: `${Number(running.done || 0).toLocaleString("en-US")} of ` +
                      `${count(running.total || 0, "row")}`};
    }
    return {tone: "loading", title: "Updating the sheet",
            detail: `${count(running.total || 0, "new row")}`};
  }
  if (stored.id && file && file.trashed) {
    return {tone: "error", title: "The sheet is in your Drive's trash",
            detail: "Restore it to keep its link"};
  }
  if (stored.id && file && file.missing) {
    return {tone: "error", title: "Google cannot find the sheet",
            detail: "It was deleted, or ScrapeX's access to it was removed"};
  }
  const outcome = stored.outcome;
  if (outcome && !outcome.ok) return failedStatus(outcome, {auto: Boolean(stored.auto), clock});
  if (!summary || !summary.keys) {
    return {tone: "neutral", title: "No central-bank rates collected yet",
            detail: "Run the central-bank sources from Run"};
  }
  if (!stored.id) {
    return {tone: "neutral",
            title: `${count(summary.keys, "row")} from ${count(summary.banks, "bank")} ` +
                   `${summary.keys === 1 ? "is" : "are"} ready`,
            detail: summary.first_date === summary.last_date
              ? summary.first_date : `${summary.first_date}–${summary.last_date}`};
  }
  if (pending > 0) {
    return {tone: "neutral", title: `${count(pending, "new row")} to write`,
            detail: stored.auto ? "The next hourly check writes them" : "Press Update now"};
  }
  if (linkNeedsAttention(stored)) {
    return {tone: "error", title: "The add-in's link needs attention",
            detail: `Sheet written ${when(stored.writtenAt)}`};
  }
  return {tone: "positive", title: "Sheet up to date",
          detail: `Rates checked ${when(stored.checkedAt)}`};
}

/**
 * The warning under the link, or "" for none. Publishing and a new sheet's link are the
 * link field's own lines (#2196), so only another account's sheet is left here.
 */
export function sheetNote({account, stored = {}}) {
  if (stored.id && stored.account && account && stored.account !== account) {
    return `Switch to ${stored.account} from the Account button to update it. ` +
      "Creating a sheet here would put a second one in this account.";
  }
  return "";
}

/** Arm or disarm a sheet's check: this sheet's hourly one by default, the diesel sheet's
 *  by its name and its own period. */
export async function armAlarm(on, alarms = chrome.alarms, name = ALARM,
                               minutes = PERIOD_MINUTES) {
  if (on) {
    await alarms.create(name, {delayInMinutes: minutes, periodInMinutes: minutes});
  } else {
    await alarms.clear(name);
  }
}

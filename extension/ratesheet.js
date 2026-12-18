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
// row written (`lastId`), when it was written and checked, whether Google published it,
// the switch, the last outcome, and a lock while a write runs.

import {
  appendRows, createSpreadsheet, fileState, publishToWeb, publishedTsvLink, putRows,
  readColumn, SheetsError, updateRows, writeTab,
} from "./sheets.js";

export const STORE_KEY = "exchangeRateSheet";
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

export async function readStored(storage = chrome.storage.local) {
  const found = await storage.get(STORE_KEY);
  return found[STORE_KEY] || {};
}

export async function writeStored(record, storage = chrome.storage.local) {
  await storage.set({[STORE_KEY]: record});
}

/** Whether another write holds the lock, at `now`. */
export function isLocked(stored, now = Date.now()) {
  const at = Date.parse((stored.running && stored.running.at) || "");
  return Number.isFinite(at) && now - at < LOCK_MINUTES * 60_000;
}

/** The link the add-in reads, or "" while Google has not published the sheet. */
export function addInLink(stored) {
  if (!stored.id || !stored.published || !Number.isInteger(stored.historyGid)) return "";
  return publishedTsvLink(stored.id, stored.historyGid);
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
  now = () => new Date().toISOString(),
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
      lastId: 0, published: false, publishProblem: "", recreated: Boolean(stored.id),
      writtenAt: "",
    };
    await putRows(token, made.id, {tab: page.history_tab, row: 1, rows: [page.header],
                                   fetchImpl});
    await save(record);
  }

  const first = page.pending;
  const rowOf = new Map();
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
  }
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

  if (!record.published) {
    try {
      await publishToWeb(token, record.id, {fetchImpl});
      record = {...record, published: true, publishProblem: ""};
    } catch (error) {
      // Not a failed write: the rates are in the sheet. The card shows the steps to
      // publish it by hand, and the next write tries again.
      record = {...record, published: false, publishProblem: String(error.message || error)};
    }
  }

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

function nextStep(outcome, auto) {
  if (outcome.status === 401 || SIGN_IN_AGAIN.has(outcome.reason)) {
    return "Sign in again from the Account button";
  }
  if (outcome.status === 429) {
    return auto ? "The next hourly check tries again" : "Press Update now in a few minutes";
  }
  if (RATE_LIMITED.has(outcome.reason)) return "Press Update now in a few minutes";
  return "Press Update now";
}

function cause(outcome) {
  if (outcome.kind === "engine-down") return "The engine was not running";
  if (outcome.status) return googleTitle(outcome);
  return outcome.message.replace(/[.\s]+$/, "");
}

const count = (n, word) => `${Number(n).toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;

/**
 * The card's status line, first match wins (#2186, the precedence on its record).
 *
 * `view`: engineUp, account (the signed-in address, "" when none), stored, file
 * (`{trashed}`, `{missing: true}` or null when not asked), summary and pending from the
 * engine, and `clock(iso)` and `ago(iso)` to say a time the owner's way.
 */
export function sheetStatus(view) {
  const {engineUp, account, stored = {}, file = null, summary = null,
         pending = 0, clock, ago, now = Date.now()} = view;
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
  if (outcome && !outcome.ok) {
    if (outcome.automatic) {
      return {tone: "error", title: `The ${clock(outcome.at)} automatic update failed`,
              detail: `${cause(outcome)}. Press Update now`};
    }
    return {tone: "error", title: outcome.status ? googleTitle(outcome) : outcome.message,
            detail: nextStep(outcome, Boolean(stored.auto))};
  }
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
  return {tone: "positive", title: "Up to date", detail: ago(stored.checkedAt)};
}

/** The warning under the link, or "" for none: one at a time, the most pressing first. */
export function sheetNote({account, stored = {}}) {
  if (stored.id && stored.account && account && stored.account !== account) {
    return `Switch to ${stored.account} from the Account button to update it. ` +
      "Creating a sheet here would put a second one in this account.";
  }
  if (stored.id && !stored.published && stored.checkedAt) {
    return "Google did not publish the sheet, so the add-in cannot read it yet. Open the " +
      "sheet, choose File › Share › Publish to web, pick T_EXCHANGE_RATES and " +
      "Tab-separated values (.tsv), and paste the link it gives you in the add-in's " +
      "config sheet. Update now checks again.";
  }
  if (stored.recreated) {
    return "This is a new sheet, so its link is new. Copy it and replace the old link in " +
      "the add-in's config sheet.";
  }
  return "";
}

/** Arm or disarm the hourly check. */
export async function armAlarm(on, alarms = chrome.alarms) {
  if (on) {
    await alarms.create(ALARM, {delayInMinutes: PERIOD_MINUTES,
                                periodInMinutes: PERIOD_MINUTES});
  } else {
    await alarms.clear(ALARM);
  }
}

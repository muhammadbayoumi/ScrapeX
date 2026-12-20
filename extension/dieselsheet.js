// The diesel sheet the add-in's Diesel button reads (#2198, design #2204).
//
// One Google spreadsheet, "mbi-lab Diesel Prices", tab T_DIESEL: one row per country per
// price change, as the engine states it (`GET /api/diesel/sheet`, scrapex/dieselsheet.py).
// The tab is rewritten whole, and only when the engine's digest differs from the one last
// written: a back-filled date can change the next row's previous_price, so appending is
// not safe here as it is for the exchange rates.
//
// The service worker writes it (dieselalarm.js); the Console's card reads chrome.storage
// only and never calls the engine (console.js:4, the owner's ruling, kept on 2026-12-19).
// What is kept lives under five keys, each with one writer, so no writer undoes another:
//   DS_STORE_KEY  the worker: the sheet's id, link, account, what was written, the lock,
//                 the last outcome, and the file's state when Google said it is gone;
//   DS_ENGINE_KEY the worker: the engine's last answer (up or not, digest, summary);
//   DS_AUTO_KEY   the card: the switch;
//   DS_LINK_KEY   the card's Save: the add-in's link (ratesheet.js withLink, #2196);
//   DS_CHECK_KEY  the checks: the link's later check.
//
// Every top-level name here starts with ds or diesel: the panel harness flattens the
// modules into one script, where a second `count` is a SyntaxError.

import { isLocked, failedStatus, parsePublishLink, readPublished, sameHeader, withLink }
  from "./ratesheet.js";
import { createSpreadsheet, putRows, setTabRowCount, SheetsError, tabRowCount }
  from "./sheets.js";

export const DS_STORE_KEY = "dieselSheet";
export const DS_ENGINE_KEY = "dieselSheetEngine";
export const DS_AUTO_KEY = "dieselSheetAuto";
export const DS_LINK_KEY = "dieselSheetLink";
export const DS_CHECK_KEY = "dieselSheetLinkCheck";
export const DS_ALARM = "diesel-sheet";
//: The background check runs once a day, not hourly: the owner's word on #2198,
//: 2026-12-20 («بدل كل ساعة يبقى كل يوم»). The interval he sets on the card is #2216.
export const DS_PERIOD_MINUTES = 24 * 60;
//: The message the card sends the worker: {type: DS_MESSAGE, action}.
export const DS_MESSAGE = "diesel-sheet";
export const DS_ROUTE = "/api/diesel/sheet";
//: Rows per request: 26,318 rows of 12 cells is six pieces (#2204 stage 5, S8).
export const DS_PIECE = 5_000;

/** The engine's diesel sheet, or with `peek` all of it but the rows. Its fields are asserted. */
export async function readDieselEngine({base, peek = false, fetchImpl = fetch}) {
  let response;
  try {
    response = await fetchImpl(`${base}${DS_ROUTE}${peek ? "?peek=true" : ""}`);
  } catch (_) {
    throw new SheetsError("The engine was not running.", null, "engine-down");
  }
  if (!response.ok) {
    let detail = "";
    try { detail = String((await response.json()).detail || ""); } catch (_) { /* no body */ }
    // The route's detail is a sentence already; the line ends with one period, not two.
    throw new SheetsError(
      `The engine answered ${response.status}${detail ? `: ${detail.replace(/\.$/, "")}` : ""}.`,
      null, "engine");
  }
  const sheet = await response.json();
  for (const field of ["title", "tab", "header", "rows", "digest", "summary"]) {
    if (!(field in sheet)) {
      throw new SheetsError(`The engine's diesel answer has no ${field}.`, null, "engine");
    }
  }
  for (const field of ["countries", "rows", "newest_date"]) {
    if (!(field in sheet.summary)) {
      throw new SheetsError(`The engine's diesel summary has no ${field}.`, null, "engine");
    }
  }
  if (sheet.header[0] !== "CountryKey") {
    throw new SheetsError("The engine's diesel header does not start with CountryKey.",
                          null, "engine");
  }
  if (!peek && sheet.rows.length !== sheet.summary.rows) {
    throw new SheetsError(`The engine sent ${sheet.rows.length} diesel rows and counted ` +
                          `${sheet.summary.rows}.`, null, "engine");
  }
  return sheet;
}

/** The sheet's record with the switch as `auto`, the engine's answer as `engine`, and `link`. */
export async function readDieselStored(storage = chrome.storage.local) {
  const got = await storage.get([DS_STORE_KEY, DS_ENGINE_KEY, DS_AUTO_KEY, DS_LINK_KEY,
                                 DS_CHECK_KEY]);
  const record = withLink(got[DS_STORE_KEY] || {}, got[DS_LINK_KEY], got[DS_CHECK_KEY]);
  return {...record, auto: got[DS_AUTO_KEY] === true, engine: got[DS_ENGINE_KEY] || null};
}

/** The worker's record, without what other keys own. */
export async function writeDieselRecord(record, storage = chrome.storage.local) {
  const {link: _link, auto: _auto, engine: _engine, ...rest} = record;
  await storage.set({[DS_STORE_KEY]: rest});
}

export async function writeDieselEngine(engine, storage = chrome.storage.local) {
  await storage.set({[DS_ENGINE_KEY]: engine});
}

export async function writeDieselAuto(on, storage = chrome.storage.local) {
  await storage.set({[DS_AUTO_KEY]: Boolean(on)});
}

export async function writeDieselLink(link, storage = chrome.storage.local) {
  await storage.set({[DS_LINK_KEY]: link});
}

export async function writeDieselCheck(link, storage = chrome.storage.local) {
  await storage.set({[DS_CHECK_KEY]: link});
}

/**
 * Write the engine's whole tab: the header and the rows in DS_PIECE pieces from row 1 down,
 * then the rows past the new end taken away, last, so the published tab is never empty.
 * While it runs the tab can hold new rows above old ones (#2204 S8). `save(record)` is
 * called before each piece, so the card shows the progress. `recreate` is Create the sheet
 * after Google lost the old one; a sheet in the trash is never recreated behind the owner.
 */
export async function writeDieselSheet(token, {
  stored, sheet, account, save, recreate = false, fetchImpl = fetch,
  now = () => new Date().toISOString(),
}) {
  const {running: _running, file: _file, ...kept} = stored;
  let record = kept;
  const total = sheet.rows.length;
  if (!record.id || recreate) {
    await save({...record, running: {phase: "creating", at: now()}});
    const made = await createSpreadsheet(token, {title: sheet.title, tabs: [sheet.tab],
                                                 fetchImpl});
    record = {...record, id: made.id, url: made.url, account, gid: made.gids[sheet.tab],
              recreated: Boolean(stored.id), digest: "", rows: 0, countries: 0,
              writtenAt: ""};
    // Kept before any further call: a failure next must not orphan the made file in Drive,
    // and the empty digest makes the next run write the whole tab into it.
    await save({...record, running: {phase: "creating", at: now()}});
  }
  const grid = await tabRowCount(token, record.id, {gid: record.gid, fetchImpl});
  if (grid < total + 1) {
    await setTabRowCount(token, record.id, {gid: record.gid, rows: total + 1, fetchImpl});
  }
  await putRows(token, record.id, {tab: sheet.tab, row: 1, rows: [sheet.header], fetchImpl});
  for (let done = 0; done < total; done += DS_PIECE) {
    await save({...record, running: {phase: "writing", done, total, at: now()}});
    await putRows(token, record.id, {tab: sheet.tab, row: done + 2,
                                     rows: sheet.rows.slice(done, done + DS_PIECE), fetchImpl});
  }
  if (grid > total + 1) {
    await setTabRowCount(token, record.id, {gid: record.gid, rows: total + 1, fetchImpl});
  }
  const at = now();
  return {...record, header: sheet.header, digest: sheet.digest, rows: total,
          countries: sheet.summary.countries, writtenAt: at, checkedAt: at};
}

// ---- the add-in's link -----------------------------------------------------------------
//
// As the exchange-rate card's (#2196): kept only after a read with no cookies answers 200
// with the diesel header. The tab is rewritten whole, so a check compares the row count
// with the last write's instead of looking for the newest key.

//: A row count still short this long after the write is Google not republishing.
export const DS_LINK_GRACE_MINUTES = 15;

/** What one read of the link says against the last write: as ratesheet.js judgeLink. */
export function judgeDieselLink(read, stored, {at, atSave = false, runStartedAt = ""} = {}) {
  if (read.unreachable) return {result: "unreachable"};
  if (read.status !== 200) return {result: "status", status: read.status};
  if (stored.header ? !sameHeader(read.header, stored.header) : read.header[0] !== "CountryKey") {
    return {result: "header"};
  }
  if (!stored.writtenAt) return {result: "basic"};
  if (read.rows !== stored.rows) {
    const written = Date.parse(stored.writtenAt);
    const later = Boolean(runStartedAt) && Date.parse(runStartedAt) > written;
    const long = Date.parse(at) - written >= DS_LINK_GRACE_MINUTES * 60_000;
    return {result: !atSave && later && long ? "late" : "behind", writtenAt: stored.writtenAt};
  }
  return {result: "pass"};
}

//: A Save keeps the link unless the read refused it; a row count still behind is Google's.
const DS_REFUSED = new Set(["unreachable", "status", "header"]);
const DS_ATTENTION = new Set(["late", "status", "header"]);

/** The owner's Save: `{link}` to keep with writeDieselLink, or `{refused}`. */
export async function saveDieselLink(text, stored, {fetchImpl = fetch,
                                                     now = () => new Date().toISOString()} = {}) {
  let url;
  try {
    url = parsePublishLink(text);
  } catch (_) {
    return {refused: {result: "shape"}};
  }
  const at = now();
  const judged = judgeDieselLink(await readPublished(url, {fetchImpl}), stored,
                                 {at, atSave: true});
  if (DS_REFUSED.has(judged.result)) return {refused: judged};
  return {link: {url, sheetId: stored.id, savedAt: at, checkedAt: at, ...judged}};
}

/** The saved link checked again after a write run: a check to keep with writeDieselCheck. */
export async function checkDieselLink(stored, {fetchImpl = fetch, runStartedAt = "",
                                               now = () => new Date().toISOString()} = {}) {
  if (!stored.id || !stored.link || !stored.link.url) return null;
  const at = now();
  const judged = judgeDieselLink(await readPublished(stored.link.url, {fetchImpl}), stored,
                                 {at, runStartedAt});
  return {url: stored.link.url, sheetId: stored.id, savedAt: stored.link.savedAt,
          checkedAt: at, ...judged};
}

export function dieselLinkNeedsAttention(stored) {
  return Boolean(stored.id && stored.link && DS_ATTENTION.has(stored.link.result));
}

export const DS_PUBLISH_STEPS =
  "In the sheet, choose File › Share › Publish to web, pick T_DIESEL and " +
  "Tab-separated values (.tsv), keep “Automatically republish when changes are made” " +
  "ticked, press Publish, and paste the link it gives you here.";
export const DS_SAVED_HINT = "Paste it in the add-in's config sheet, in the SRC_Diesel row.";
export const DS_RECREATED =
  "This is a new sheet, so it has a new link. Publish it, paste the link here, then " +
  "replace the old link in the SRC_Diesel row of the add-in's config sheet.";

const dieselCount = (n, one, many = `${one}s`) =>
  `${Number(n || 0).toLocaleString("en-US")} ${n === 1 ? one : many}`;

/** Why a pasted link was not kept. */
export function dieselRefusalText(refused) {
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
      return "Its first row is not the diesel header (CountryKey…). Publish T_DIESEL as .tsv.";
    case "failed":
      return `Could not save the link: ${refused.message}. Save again.`;
    default:
      throw new Error(`No refusal text for ${refused.result}.`);
  }
}

/** The saved link's last check, as the line under the field says it. */
export function dieselLinkText(stored, {when}) {
  const link = stored.link;
  const again = stored.auto ? "The card checks again in a day." : "Update now checks it again.";
  const head = `Link checked ${when(link.checkedAt)}: `;
  switch (link.result) {
    case "pass":
      return `${head}it shows every row.`;
    case "basic":
      return `${head}it answers with the diesel header. The card checks the rows after the ` +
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
      return `${head}its first row is not the diesel header (CountryKey…). Publish T_DIESEL ` +
        "as .tsv.";
    default:
      throw new Error(`No link text for ${link.result}.`);
  }
}

const DAY_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-10-05" as the card says a date, "5 Oct 2026": a calendar day, never an instant, so
 *  no zone moves it (ScrapeXTime formats instants only). The same rule as app.js's fmtDay,
 *  which this module, loaded by the worker too, cannot import. */
export function dieselDay(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ""));
  const month = m ? DAY_MONTHS[Number(m[2]) - 1] : undefined;
  return month ? `${Number(m[3])} ${month} ${m[1]}` : String(iso || "");
}

/**
 * The card's status line, first match wins (#2204's states). `view`: account (the
 * signed-in address, "" for none), stored (readDieselStored), waiting (the card asked the
 * worker and has no answer yet), clock(iso) and when(iso).
 */
export function dieselStatus({account, stored = {}, waiting = false, clock, when,
                              now = Date.now()}) {
  const engine = stored.engine;
  if (!engine) {
    return {tone: "loading", title: "Reading the diesel prices", detail: "The first time only"};
  }
  if (!engine.up) {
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
    return {tone: "loading", title: "Writing the sheet",
            detail: `${Number(running.done || 0).toLocaleString("en-US")} of ` +
                    dieselCount(running.total, "row")};
  }
  if (waiting) {
    return {tone: "loading", title: "No answer yet",
            detail: "The card shows the result when it arrives"};
  }
  if (stored.id && stored.file && stored.file.trashed) {
    return {tone: "error", title: "The sheet is in your Drive's trash",
            detail: "Restore it to keep its link"};
  }
  if (stored.id && stored.file && stored.file.missing) {
    return {tone: "error", title: "Google cannot find the sheet",
            detail: "It was deleted, or ScrapeX's access to it was removed"};
  }
  const outcome = stored.outcome;
  if (outcome && !outcome.ok) {
    if (outcome.kind === "engine" && !outcome.automatic) {
      return {tone: "error", title: outcome.message,
              detail: "Nothing was written; the sheet keeps its last rows"};
    }
    return failedStatus(outcome, {auto: stored.auto, clock, check: "daily"});
  }
  if (engine.refused) {
    return {tone: "error", title: engine.refused,
            detail: "Nothing was written; the sheet keeps its last rows"};
  }
  const summary = engine.summary;
  if (!summary || !summary.rows) {
    return {tone: "neutral", title: "No diesel prices collected yet",
            detail: "Run Global Petrol Prices from Run"};
  }
  if (!stored.id) {
    return {tone: "neutral",
            title: `${dieselCount(summary.rows, "row")} from ` +
                   `${dieselCount(summary.countries, "country", "countries")} ` +
                   `${summary.rows === 1 ? "is" : "are"} ready`,
            detail: `Newest change ${dieselDay(summary.newest_date)}`};
  }
  if (engine.digest !== stored.digest) {
    const next = stored.auto ? "The next daily check writes them" : "Press Update now";
    const counts = summary.rows === stored.rows
      ? `${dieselCount(summary.rows, "row")}, some of them changed`
      : `${Number(stored.rows || 0).toLocaleString("en-US")} written, ` +
        `${Number(summary.rows).toLocaleString("en-US")} now`;
    return {tone: "neutral", title: "The sheet's rows changed", detail: `${counts}. ${next}`};
  }
  if (dieselLinkNeedsAttention(stored)) {
    return {tone: "error", title: "The add-in's link needs attention",
            detail: `Sheet written ${when(stored.writtenAt)}`};
  }
  return {tone: "positive", title: "Sheet up to date",
          detail: `Diesel prices checked ${when(engine.at)}`};
}

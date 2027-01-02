// The exchange-rate sheet (#2185, design #2186): its writer against a Google that keeps the
// sheet in memory, the card's status precedence, the worker's hourly check, and the link
// the owner pastes for the add-in, read the way the add-in reads it (#2196).

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  addInLink, ALARM, isLocked, judgeLink, linkNeedsAttention,
  linkText, LOCK_MINUTES, NO_LINK, outcomeOf, parsePublishLink, readEnginePage, readPublished,
  LINK_KEY, readStored, refusalText, saveLink, sheetNote, sheetStatus, STORE_KEY, updateSheet,
  CHECK_KEY, readPublishedCells, withLink, writeLink, writeStored,
} from "../ratesheet.js";
import { EXCEL_KEYS } from "../excelline.js";
import { excelLook } from "../exceltell.js";
import { appendRows, sheetHash, SheetsError } from "../sheets.js";
import { listen, runAutomatic } from "../ratealarm.js";

const HEADER = ["RATE_KEY", "RATE_DATE", "FROM_CCY", "TO_CCY", "RATE", "RATE_TYPE",
                "SOURCE", "NOTE"];
const H = "T_EXCHANGE_RATES";
const L = "T_EXCHANGE_RATES_LATEST";

const row = (day, rate, frm = "USD", to = "KWD", kind = "OFFICIAL") =>
  [`${day}|${frm}|${to}|${kind}`, day, frm, to, rate, kind, "Central Bank of Kuwait", ""];

function reply(status, body) {
  return {ok: status >= 200 && status < 300, status,
          json: async () => body, text: async () => JSON.stringify(body)};
}

function textReply(status, text) {
  return {ok: status >= 200 && status < 300, status, text: async () => text};
}

const LINK = "https://docs.google.com/spreadsheets/d/e/2PACX-1vQ3kR8sT0uW2xY4zA6b-C_8dE/pub?output=tsv";
const LATEST_LINK = "https://docs.google.com/spreadsheets/d/e/2PACX-1vQ3kR8sT0uW2xY4zA6b-C_8dE/pub?gid=7&single=true&output=tsv";

/**
 * Google, as far as these calls reach it: one spreadsheet per create, its tabs as arrays.
 * A Publish-to-web link reads the copy `publishTab` last took, as Google republishes some
 * minutes after a write: `published` maps a link to that copy's TSV, and a link with none
 * answers 404, as an unknown 2PACX link did when measured (#2196).
 */
class FakeGoogle {
  constructor() {
    this.files = new Map();
    this.calls = [];
    this.published = new Map();
    this.fail = null;     // (method, url) => a reply, to refuse one call
    this.fetch = this.fetch.bind(this);
  }

  tab(id, name) { return this.files.get(id).tabs[name]; }

  /** Google republishing: the link now shows the tab as it stands. */
  publishTab(link, id, name) {
    this.published.set(link, this.tab(id, name).map((r) => r.join("\t")).join("\n"));
  }

  async fetch(url, init = {}) {
    const method = init.method || "GET";
    const body = init.body ? JSON.parse(init.body) : null;
    const u = new URL(url);
    const path = decodeURIComponent(u.pathname);
    this.calls.push(`${method} ${path}`);
    if (u.host === "docs.google.com") {
      assert.equal(init.credentials, "omit", "the add-in's link is read with no cookies");
      const copy = this.published.get(url);
      return copy === undefined ? textReply(404, "<html>") : textReply(200, copy);
    }
    if (this.fail) {
      const refused = this.fail(method, path);
      if (refused) return refused;
    }
    if (u.host === "sheets.googleapis.com" && method === "POST" && path === "/v4/spreadsheets") {
      this.made = (this.made || 0) + 1;
      const id = `sheet${this.made}`;
      const tabs = {};
      body.sheets.forEach((s) => { tabs[s.properties.title] = []; });
      this.files.set(id, {title: body.properties.title, tabs, trashed: false});
      return reply(200, {spreadsheetId: id, spreadsheetUrl: `https://docs.google.com/${id}`,
                         sheets: body.sheets.map((s, i) => ({properties: {
                           sheetId: i * 7, title: s.properties.title}}))});
    }
    let m = /^\/drive\/v3\/files\/([^/]+)$/.exec(path);
    if (m) {
      const file = this.files.get(m[1]);
      if (!file) return reply(404, {error: {message: "File not found", errors: [{reason: "notFound"}]}});
      if (method === "PATCH") { file.trashed = body.trashed; return reply(200, {id: m[1]}); }
      return reply(200, {id: m[1], trashed: file.trashed, webViewLink: `https://docs.google.com/${m[1]}`});
    }
    m = /^\/v4\/spreadsheets\/([^/:]+)(?:\/values\/'([^']+)'(.*)|\/values:batchUpdate|:batchUpdate)?$/.exec(path);
    assert.ok(m, `an unexpected call: ${method} ${path}`);
    const file = this.files.get(m[1]);
    if (path.endsWith("values:batchUpdate")) {
      for (const one of body.data) {
        const [, tab, at] = /^'([^']+)'!A(\d+)$/.exec(one.range);
        file.tabs[tab][Number(at) - 1] = one.values[0];
      }
      return reply(200, {});
    }
    if (!m[2]) {
      if (method === "GET") {
        return reply(200, {sheets: Object.keys(file.tabs).map((title) => ({properties: {title}}))});
      }
      return reply(200, {});
    }
    const tab = file.tabs[m[2]];
    const where = m[3];
    if (method === "GET" && !where) {
      return reply(200, {values: tab.map((row) => {
        const cells = [...row];
        while (cells.at(-1) === "") cells.pop();
        return cells;
      })});
    }
    if (where === "!A:A") return reply(200, tab.length ? {values: [tab.map((r) => r[0])]} : {});
    if (where === ":clear") { tab.length = 0; return reply(200, {}); }
    if (where === "!A1:append") {
      const start = tab.length + 1;
      tab.push(...body.values);
      return reply(200, {updates: {updatedRange: `'${m[2]}'!A${start}:H${tab.length}`}});
    }
    const at = Number(/^!A(\d+)$/.exec(where)[1]);
    body.values.forEach((values, i) => { tab[at - 1 + i] = values; });
    return reply(200, {});
  }
}

/** The engine's route over a list of stored readings, `[id, sheetRow]`, as Python pages it. */
function engine(stored, {pageRows = 20_000} = {}) {
  const asked = [];
  const readPage = async (afterId) => {
    asked.push(afterId);
    const after = stored.filter(([id]) => id > afterId);
    const piece = after.slice(0, pageRows);
    const byKey = new Map();
    for (const [, r] of piece) byKey.set(r[0], r);
    const latestByKey = new Map();
    for (const [, r] of stored) latestByKey.set(r[0], r);
    const lastDay = [...latestByKey.values()].map((r) => r[1]).sort().at(-1);
    return {
      title: "mbi-lab Exchange Rates", header: HEADER, history_tab: H, latest_tab: L,
      history: [...byKey.values()],
      latest: [...latestByKey.values()].filter((r) => r[1] === lastDay),
      last_id: piece.length ? piece.at(-1)[0] : afterId,
      more: after.length > pageRows, pending: after.length,
      summary: {keys: latestByKey.size, rows: stored.length, banks: 1,
                first_date: "2026-12-16", last_date: lastDay},
    };
  };
  return {readPage, asked};
}

const clock = () => {
  let n = 0;
  return () => `2026-12-18T06:${String(n++).padStart(2, "0")}:00.000Z`;
};

async function write(google, rows, stored = {}, options = {}) {
  const saves = [];
  const {readPage, asked} = engine(rows, options);
  const result = await updateSheet("tok", {
    stored, account: "owner@example.com", readPage,
    save: async (r) => { saves.push(structuredClone(r)); },
    fetchImpl: google.fetch, now: clock(), ...options,
  });
  return {...result, saves, asked};
}

// ---- the writer --------------------------------------------------------------

test("a first write makes the sheet in the root, its header, history and latest", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")], [2, row("2026-12-17", "0.3102")]];
  const {record, wrote, saves} = await write(google, rows);
  const file = google.files.get(record.id);
  assert.equal(file.title, "mbi-lab Exchange Rates");
  assert.ok(!/scrapex/i.test(file.title));
  assert.deepEqual(google.tab(record.id, H), [HEADER, rows[0][1], rows[1][1]]);
  assert.deepEqual(google.tab(record.id, L), [HEADER, rows[1][1]]);
  assert.equal(record.lastId, 2);
  assert.equal(record.account, "owner@example.com");
  assert.equal(record.historyGid, 0);
  assert.equal(record.latestGid, 7);
  assert.equal(record.recreated, false);
  assert.equal(wrote, 2);
  assert.equal(record.running, undefined);
  assert.ok(record.writtenAt && record.writtenAt === record.checkedAt);
  assert.equal(saves[0].running.phase, "creating");
  assert.ok(saves.every((s) => s.shown === null));
  assert.deepEqual(record.shown, {at: record.writtenAt, hash: await sheetHash(google.tab(record.id, H))});
  assert.equal(google.calls.at(-1), `GET /v4/spreadsheets/${record.id}/values/'${H}'`);
  assert.ok(saves.some((s) => s.running && s.running.phase === "history"));
  // Nothing goes through a folder: the add-in looks for the sheet by its name in the root.
  assert.ok(!google.calls.some((c) => c.includes("/drive/v3/files?")));
  // Nor through Drive's revisions: publishing is the owner's step in Google's dialog, the
  // only place the link the add-in can read is given (#2196).
  assert.ok(!google.calls.some((c) => c.includes("/revisions")));
  // What the link check needs from this write, and no link until he pastes one.
  assert.deepEqual(record.header, HEADER);
  assert.equal(record.historyRowsAfter, 2);
  assert.equal(record.newestKey, rows[1][1][0]);
  assert.equal(record.newestWrittenAt, "2026-12-18T06:00:00.000Z");
  assert.equal(record.link, null);
  assert.equal(addInLink(record), "");
});

test("a later write appends new keys and rewrites a revised key where it stands", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")], [2, row("2026-12-17", "0.3102")]];
  const first = await write(google, rows);
  rows.push([3, row("2026-12-17", "0.3105")], [4, row("2026-12-18", "0.3110")]);
  const second = await write(google, rows, first.record);
  assert.deepEqual(second.asked, [2]);
  assert.deepEqual(google.tab(first.record.id, H),
                   [HEADER, rows[0][1], rows[2][1], rows[3][1]]);
  assert.deepEqual(google.tab(first.record.id, L), [HEADER, rows[3][1]]);
  assert.equal(second.record.lastId, 4);
  assert.equal(second.record.id, first.record.id);
  assert.equal(google.files.size, 1);
  assert.ok(second.saves.some((s) => s.running && s.running.phase === "updating"));
});

test("a write with nothing new keeps the written time and still checks", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.calls.length = 0;
  const again = await write(google, rows, first.record);
  assert.equal(again.wrote, 0);
  assert.deepEqual(again.record.shown, first.record.shown);
  assert.ok(again.saves.every((s) => s.shown?.hash === first.record.shown.hash));
  assert.ok(!google.calls.some((c) => c.endsWith(`/values/'${H}'`)));
  assert.equal(again.record.writtenAt, first.record.writtenAt);
  assert.notEqual(again.record.checkedAt, first.record.checkedAt);
  assert.ok(!google.calls.slice(-6).some((c) => c.includes(":append")));
});

test("an old history gains its write time and a press notices only a changed cell", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const {record} = await write(google, rows);
  delete record.shown;
  const tab = google.tab(record.id, H);
  const first = await write(google, rows, record);
  assert.deepEqual(first.record.shown, {at: record.writtenAt, hash: await sheetHash(tab)});
  const press = {readBack: true, now: () => "2026-12-18T11:00:00.000Z"};
  const same = await write(google, rows, first.record, press);
  assert.deepEqual(same.record.shown, first.record.shown);
  tab[1][4] = "0.3107";
  const changed = await write(google, rows, same.record, press);
  assert.deepEqual(changed.record.shown, {at: press.now(), hash: await sheetHash(tab)});
  assert.equal(changed.record.writtenAt, record.writtenAt);
  assert.equal(google.calls.filter((c) => c.endsWith(`/values/'${H}'`)).length, 4);
});

test("a long history goes in pieces, and lastId is saved after each piece Google took", async () => {
  const google = new FakeGoogle();
  const rows = [1, 2, 3, 4, 5].map((n) => [n, row(`2026-12-0${n}`, "0.31")]);
  const {record, saves, asked} = await write(google, rows, {}, {pageRows: 2});
  assert.deepEqual(asked, [0, 2, 4]);
  assert.equal(google.tab(record.id, H).length, 6);
  // The lock stays on every save of the write; the caller takes it off at the end.
  assert.ok(saves.every((s) => s.running));
  const ids = [...new Set(saves.map((s) => s.lastId).filter((id) => id !== undefined))];
  assert.deepEqual(ids, [0, 2, 4, 5]);
  const history = [...new Set(saves.filter((s) => s.running.phase === "history")
    .map((s) => `${s.running.done} of ${s.running.total}`))];
  assert.deepEqual(history, ["0 of 5", "2 of 5", "4 of 5"]);
});

test("a piece Google refuses leaves lastId at the last piece it took", async () => {
  const google = new FakeGoogle();
  const rows = [1, 2, 3, 4].map((n) => [n, row(`2026-12-0${n}`, "0.31")]);
  let appends = 0;
  google.fail = (method, path) => (path.endsWith(":append") && ++appends === 2
    ? reply(429, {error: {message: "Quota exceeded", status: "RESOURCE_EXHAUSTED",
                          errors: [{reason: "rateLimitExceeded"}]}})
    : null);
  const saves = [];
  const {readPage} = engine(rows, {pageRows: 2});
  await assert.rejects(
    updateSheet("tok", {stored: {}, account: "a@x", readPage, fetchImpl: google.fetch,
                        save: async (r) => { saves.push(structuredClone(r)); }}),
    (err) => err.status === 429 && err.reason === "rateLimitExceeded");
  assert.equal(saves.at(-1).lastId, 2);
  assert.equal(saves.at(-1).shown, null);
});

test("a trashed sheet stops the write: it is restored by the owner, never replaced", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.files.get(first.record.id).trashed = true;
  await assert.rejects(write(google, rows, first.record), (err) => err.kind === "trashed");
  assert.equal(google.files.size, 1);
});

test("a sheet Google cannot find is a 404 of kind missing, and Create makes a new one", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.files.delete(first.record.id);
  await assert.rejects(write(google, rows, first.record),
                       (err) => err.kind === "missing" && err.status === 404);
  const again = await write(google, rows, {...first.record, auto: true}, {recreate: true});
  assert.notEqual(again.record.id, first.record.id);
  assert.equal(again.record.recreated, true);
  assert.equal(again.record.auto, true);
  assert.deepEqual(again.asked, [0]);
  assert.deepEqual(google.tab(again.record.id, H), [HEADER, rows[0][1]]);
});

test("a history tab whose first column is no longer RATE_KEY is refused, not guessed at", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.tab(first.record.id, H)[0] = ["DATE"];
  await assert.rejects(write(google, rows, first.record), /no longer starts with RATE_KEY/);
});

test("an emptied history tab gets its header back before the rows", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.tab(first.record.id, H).length = 0;
  rows.push([2, row("2026-12-17", "0.3102")]);
  await write(google, rows, first.record);
  assert.deepEqual(google.tab(first.record.id, H), [HEADER, rows[1][1]]);
});

test("restoring only the history header invalidates the old hash before the PUT", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const {record} = await write(google, rows);
  google.tab(record.id, H).length = 0;
  let saved;
  let before;
  google.fail = (method, path) => {
    if (method === "PUT" && path.endsWith(`'${H}'!A1`)) before = saved;
    return null;
  };
  const again = await write(google, rows, record, {save: async (r) => { saved = r; }});
  assert.equal(before.shown, null);
  assert.equal(before.running.phase, "updating");
  assert.equal(again.wrote, 0);
  assert.deepEqual(again.record.shown, {at: again.record.writtenAt, hash: await sheetHash([HEADER])});
});

test("an appended range is read for its first row, and an unexplained one is refused", async () => {
  const answer = (range) => async () => reply(200, {updates: {updatedRange: range}});
  const args = {tab: H, rows: [["a"], ["b"]]};
  assert.equal(await appendRows("t", "s", {...args, fetchImpl: answer("'T'!A12:H13")}), 12);
  assert.equal(await appendRows("t", "s", {...args, rows: [["a"]], fetchImpl: answer("T!A5:H5")}), 5);
  await assert.rejects(appendRows("t", "s", {...args, fetchImpl: answer("")}),
                       (err) => err.kind === "shape");
  await assert.rejects(appendRows("t", "s", {...args, fetchImpl: answer("'T'!A12:H20")}),
                       /9 rows .* where 2 were sent/);
});

// ---- the engine's answer -------------------------------------------------------

test("the engine's page is asked with its id, peeks on request, and is asserted", async () => {
  const seen = [];
  const page = {title: "t", header: [], history_tab: H, latest_tab: L, history: [], latest: [],
                last_id: 0, more: false, pending: 0, summary: {}};
  const fetchImpl = async (url) => { seen.push(url); return reply(200, page); };
  await readEnginePage(7, {base: "http://127.0.0.1:8000", fetchImpl});
  await readEnginePage(7, {base: "http://127.0.0.1:8000", peek: true, fetchImpl});
  assert.deepEqual(seen, [
    "http://127.0.0.1:8000/api/exchange-rates/sheet?after_id=7",
    "http://127.0.0.1:8000/api/exchange-rates/sheet?after_id=7&peek=true"]);
  const {pending, ...short} = page;
  assert.equal(pending, 0);
  await assert.rejects(readEnginePage(0, {base: "", fetchImpl: async () => reply(200, short)}),
                       /has no pending/);
  await assert.rejects(readEnginePage(0, {base: "", fetchImpl: async () => { throw new TypeError(); }}),
                       (err) => err.kind === "engine-down");
  await assert.rejects(
    readEnginePage(0, {base: "", fetchImpl: async () => reply(409, {detail: "2026-12-17|USD|SAR|OFFICIAL"})}),
    /answered 409: 2026-12-17\|USD\|SAR/);
});

// ---- the card's words, first match wins ------------------------------------

const SUMMARY = {keys: 538, rows: 600, banks: 10, first_date: "2026-12-16",
                 last_date: "2026-12-17"};
const SHEET = {id: "s1", account: "owner@example.com", checkedAt: "2026-12-18T06:00:00Z",
               writtenAt: "2026-12-18T05:00:00Z", auto: true};
const NOW = Date.parse("2026-12-18T06:10:00Z");
const view = (over) => ({engineUp: true, account: "owner@example.com", stored: SHEET,
                         file: {trashed: false}, summary: SUMMARY, pending: 0,
                         clock: () => "03:00", when: (iso) => `[${iso}]`,
                         now: NOW, ...over});
const said = (over) => {
  const s = sheetStatus(view(over));
  return [s.tone, s.title, s.detail];
};

test("the engine down comes before every other word", () => {
  assert.deepEqual(said({engineUp: false, account: ""}),
                   ["error", "The engine is not running", "Start it from Engines"]);
});

test("not signed in says where to sign in, and what for once a sheet exists", () => {
  assert.deepEqual(said({account: "", stored: {}}),
                   ["neutral", "Not signed in to Google", "Sign in from the Account button"]);
  assert.deepEqual(said({account: ""}),
                   ["neutral", "Not signed in to Google", "Sign in to update the sheet"]);
});

test("another account names both, before a running write or a failure", () => {
  assert.deepEqual(
    said({account: "other@example.com",
          stored: {...SHEET, outcome: {ok: false, status: 500, message: "x"}}}),
    ["error", "Signed in as other@example.com", "The sheet belongs to owner@example.com"]);
});

test("a running write says which step, with its counts", () => {
  const running = (r) => ({stored: {...SHEET, running: {at: "2026-12-18T06:09:00Z", ...r}}});
  assert.deepEqual(said(running({phase: "creating"})),
                   ["loading", "Creating the sheet", "In your Google Drive"]);
  assert.deepEqual(said(running({phase: "history", done: 20000, total: 24210})),
                   ["loading", "Writing the history", "20,000 of 24,210 rows"]);
  assert.deepEqual(said(running({phase: "updating", done: 0, total: 269})),
                   ["loading", "Updating the sheet", "269 new rows"]);
  assert.deepEqual(said(running({phase: "updating", done: 0, total: 1})),
                   ["loading", "Updating the sheet", "1 new row"]);
});

test("a lock left by a dead write expires and the card says what is true", () => {
  const at = new Date(NOW - (LOCK_MINUTES * 60_000 + 1)).toISOString();
  const stored = {...SHEET, running: {at, phase: "updating", total: 3}};
  assert.equal(isLocked(stored, NOW), false);
  assert.equal(isLocked({...stored, running: {...stored.running, at: new Date(NOW).toISOString()}}, NOW), true);
  assert.deepEqual(said({stored}),
                   ["positive", "Sheet up to date", "Rates checked [2026-12-18T06:00:00Z]"]);
});

test("a sheet in the trash, or gone, is said before an old failure", () => {
  const failed = {...SHEET, outcome: {ok: false, status: 500, message: "x"}};
  assert.deepEqual(said({stored: failed, file: {trashed: true}}),
                   ["error", "The sheet is in your Drive's trash", "Restore it to keep its link"]);
  assert.deepEqual(said({stored: failed, file: {missing: true}}),
                   ["error", "Google cannot find the sheet",
                    "It was deleted, or ScrapeX's access to it was removed"]);
});

test("Google's refusals name the status and its reason, and the step depends on it", () => {
  const failed = (o, auto = true) => ({stored: {...SHEET, auto, outcome: {ok: false, ...o}}});
  const quota = {status: 429, reason: "quota exceeded", message: "Quota exceeded"};
  assert.deepEqual(said(failed(quota)), ["error", "Google returned 429: quota exceeded",
                                         "The next hourly check tries again"]);
  assert.deepEqual(said(failed(quota, false)), ["error", "Google returned 429: quota exceeded",
                                                "Press Update now in a few minutes"]);
  assert.deepEqual(said(failed({status: 403, reason: "userRateLimitExceeded", message: "m"})),
                   ["error", "Google returned 403: userRateLimitExceeded",
                    "Press Update now in a few minutes"]);
  assert.deepEqual(said(failed({status: 403, reason: "insufficientPermissions", message: "m"})),
                   ["error", "Google returned 403: insufficientPermissions",
                    "Sign in again from the Account button"]);
  assert.deepEqual(said(failed({status: 500, reason: "", message: "Backend Error"})),
                   ["error", "Google returned 500: Backend Error", "Press Update now"]);
  assert.deepEqual(said(failed({status: null, reason: "", message: "Could not reach Google."})),
                   ["error", "Could not reach Google.", "Press Update now"]);
});

test("an automatic failure says when, and its cause", () => {
  const failed = (o) => ({stored: {...SHEET, outcome: {ok: false, automatic: true,
                                                        at: "2026-12-18T00:00:00Z", ...o}}});
  assert.deepEqual(said(failed({kind: "engine-down", message: "The engine was not running."})),
                   ["error", "The 03:00 automatic update failed",
                    "The engine was not running. Press Update now"]);
  assert.deepEqual(said(failed({status: 429, reason: "rateLimitExceeded", message: "q"})),
                   ["error", "The 03:00 automatic update failed",
                    "Google returned 429: rateLimitExceeded. Press Update now"]);
});

test("a write that went well clears the failure", () => {
  assert.deepEqual(said({stored: {...SHEET, outcome: {ok: true}}}),
                   ["positive", "Sheet up to date", "Rates checked [2026-12-18T06:00:00Z]"]);
});

test("no rates, then rates ready before the sheet, counted at 1 and many", () => {
  assert.deepEqual(said({stored: {}, summary: {keys: 0, banks: 0}}),
                   ["neutral", "No central-bank rates collected yet",
                    "Run the central-bank sources from Run"]);
  assert.deepEqual(said({stored: {}, summary: null}),
                   ["neutral", "No central-bank rates collected yet",
                    "Run the central-bank sources from Run"]);
  assert.deepEqual(said({stored: {}}),
                   ["neutral", "538 rows from 10 banks are ready", "2026-12-16–2026-12-17"]);
  assert.deepEqual(said({stored: {}, summary: {keys: 1, banks: 1, first_date: "2026-12-17",
                                               last_date: "2026-12-17"}}),
                   ["neutral", "1 row from 1 bank is ready", "2026-12-17"]);
});

test("rows stored since the last write are not called up to date", () => {
  assert.deepEqual(said({pending: 269}),
                   ["neutral", "269 new rows to write", "The next hourly check writes them"]);
  assert.deepEqual(said({pending: 1, stored: {...SHEET, auto: false}}),
                   ["neutral", "1 new row to write", "Press Update now"]);
});

test("the note under the link names another account only; publishing is the field's", () => {
  assert.match(sheetNote({account: "other@example.com", stored: SHEET}),
               /^Switch to owner@example.com from the Account button/);
  // An unpublished sheet and a new sheet's link are the link field's own lines (#2196).
  assert.equal(sheetNote({account: "owner@example.com", stored: {...SHEET, recreated: true}}),
               "");
  assert.equal(sheetNote({account: "owner@example.com", stored: SHEET}), "");
  assert.equal(sheetNote({account: "owner@example.com", stored: {}}), "");
});

test("a failure's record keeps Google's status, its word and the kind", () => {
  const o = outcomeOf(new SheetsError("m", 403, "not-ours", "insufficientPermissions"),
                      {automatic: true, at: "t"});
  assert.deepEqual(o, {at: "t", ok: false, automatic: true, status: 403,
                       reason: "insufficientPermissions", kind: "not-ours", message: "m"});
});

// ---- the hourly check ----------------------------------------------------------

function memoryStorage(initial = {}) {
  const held = structuredClone(initial);
  return {held, get: async (key) => {
            if (Array.isArray(key)) return Object.fromEntries(key.map(k => [k, held[k]]));
            return key in held ? {[key]: held[key]} : {};
          },
          set: async (patch) => { Object.assign(held, structuredClone(patch)); }};
}

function chromeIdentity(token) {
  return {
    alarms: {get() {}, create() {}, clear() {}},
    identity: {getAuthToken(options, done) {
      assert.equal(options.interactive, false, "the hourly check never opens a sign-in");
      done(token, token ? ["https://www.googleapis.com/auth/userinfo.email",
                           "https://www.googleapis.com/auth/userinfo.profile",
                           "https://www.googleapis.com/auth/drive.file"] : undefined);
    }},
    runtime: {lastError: token ? undefined : {message: "The user is not signed in."}},
  };
}

function automaticFetch(google, rows, email = "owner@example.com") {
  const {readPage} = engine(rows);
  return async (url, init) => {
    if (url.startsWith("https://www.googleapis.com/oauth2/v3/userinfo")) {
      return reply(200, {sub: "1", email});
    }
    if (url.startsWith("http://engine/")) {
      return reply(200, await readPage(Number(new URL(url).searchParams.get("after_id"))));
    }
    return google.fetch(url, init);
  };
}

test("the hourly check does nothing while the switch is off or no sheet exists", async () => {
  for (const stored of [{}, {id: "s1"}, {auto: true}]) {
    const storage = memoryStorage({[STORE_KEY]: stored});
    assert.equal(await runAutomatic({storage, fetchImpl: () => assert.fail("asked")}), "off");
  }
});

test("the hourly check leaves a write that is running alone", async () => {
  const storage = memoryStorage({[STORE_KEY]: {id: "s1", auto: true,
                                               running: {at: new Date().toISOString()}}});
  assert.equal(await runAutomatic({storage, fetchImpl: () => assert.fail("asked")}), "busy");
});

test("the hourly check writes like Update now and records that it went well", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  rows.push([2, row("2026-12-17", "0.3102")]);
  const storage = memoryStorage({[STORE_KEY]: {...first.record, auto: true}});
  google.publishTab(LINK, first.record.id, H);
  storage.held[LINK_KEY] = {url: LINK, sheetId: first.record.id, savedAt: "s"};
  const run = () => runAutomatic({
    storage, ...chromeIdentity("tok"), fetchImpl: automaticFetch(google, rows),
    backend: async () => "http://engine", now: () => "2026-12-18T07:00:00.000Z",
  });
  assert.equal(await run(), "written");
  assert.equal(storage.held[CHECK_KEY].result, "behind");
  assert.equal(storage.held[EXCEL_KEYS.rates].looks, 1);
  google.publishTab(LINK, first.record.id, H);
  assert.equal(await run(), "written", "the hourly run with no new rows");
  assert.equal(storage.held[CHECK_KEY].result, "pass");
  assert.equal(storage.held[EXCEL_KEYS.rates].wake, false);
  // An hourly run looks again even where the alarm has nothing left to do.
  Object.assign(storage.held[EXCEL_KEYS.rates], {stage: "done", fault: null});
  google.published.set(LINK, google.published.get(LINK).split("\n").slice(0, 2).join("\n"));
  await run();
  assert.equal(storage.held[EXCEL_KEYS.rates].stage, "sheet");
  const kept = storage.held[STORE_KEY];
  assert.deepEqual(kept.outcome, {at: "2026-12-18T07:00:00.000Z", ok: true, automatic: true});
  assert.equal(kept.lastId, 2);
  assert.equal(kept.auto, true);
  assert.equal(kept.running, undefined);
  assert.equal(google.tab(first.record.id, H).length, 3);
});

test("a refused history read-back leaves the write unfinished until a run with no rows", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const {record} = await write(google, rows);
  const storage = memoryStorage({[STORE_KEY]: {...record, auto: true}});
  rows.push([2, row("2026-12-17", "0.3102")]);
  const run = () => runAutomatic({
    storage, ...chromeIdentity("tok"), fetchImpl: automaticFetch(google, rows),
    backend: async () => "http://engine", now: () => "2026-12-18T07:00:00.000Z",
  });
  const reads = [];
  google.fail = (method, path) => {
    if (method !== "GET" || !path.endsWith(`/values/'${H}'`)) return null;
    reads.push(storage.held[STORE_KEY]);
    return reads.length === 1 ? reply(503, {error: {message: "Unavailable"}}) : null;
  };
  assert.equal(await run(), "failed");
  const failed = storage.held[STORE_KEY];
  assert.equal(failed.lastId, 2);
  assert.equal(failed.shown, null);
  assert.equal(failed.outcome.ok, false);
  assert.equal(failed.outcome.status, 503);
  assert.equal(failed.running, undefined);
  google.calls.length = 0;
  assert.equal(await run(), "written");
  assert.equal(reads.length, 2);
  assert.ok(reads.every((r) => r.running && r.shown === null));
  assert.ok(!google.calls.some((c) => c.endsWith(":append")));
  const kept = storage.held[STORE_KEY];
  assert.equal(kept.writtenAt, kept.checkedAt);
  assert.deepEqual(kept.shown, {at: kept.writtenAt, hash: await sheetHash(google.tab(record.id, H))});
});

test("the hourly check records a refusal for the card instead of failing silently", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  const run = (over) => runAutomatic({
    storage: over.storage, ...chromeIdentity(over.token ?? "tok"),
    fetchImpl: over.fetchImpl || automaticFetch(google, rows, over.email),
    backend: async () => "http://engine", now: () => "2026-12-18T07:00:00.000Z",
  });
  const cases = [
    [{token: ""}, {kind: "no-token", status: 401}],
    [{email: "other@example.com"}, {kind: "other-account"}],
    [{fetchImpl: async (url, init) => (url.startsWith("http://engine")
      ? Promise.reject(new TypeError("refused"))
      : automaticFetch(google, rows)(url, init))}, {kind: "engine-down"}],
  ];
  for (const [over, expected] of cases) {
    const storage = memoryStorage({[STORE_KEY]: {...first.record, auto: true}});
    assert.equal(await run({...over, storage}), "failed");
    const kept = storage.held[STORE_KEY];
    assert.equal(kept.outcome.ok, false);
    assert.equal(kept.outcome.automatic, true);
    assert.equal(kept.running, undefined);
    for (const [key, value] of Object.entries(expected)) assert.equal(kept.outcome[key], value);
  }
});

test("the worker listens for its own alarm only", async () => {
  const listeners = [];
  listen({onAlarm: {addListener: (fn) => listeners.push(fn)}});
  assert.equal(listeners.length, 1);
  assert.equal(listeners[0]({name: "something-else"}), undefined);
  assert.equal(ALARM, "exchange-rate-sheet");
});

// ---- the add-in's link (#2196) ------------------------------------------------------

test("only a Publish-to-web TSV link on docs.google.com is taken, trimmed", () => {
  assert.equal(parsePublishLink(`  ${LINK}\n`), LINK);
  // A no-break space from a copied page: URL would refuse it, so the paste is trimmed first.
  assert.equal(parsePublishLink(`\u00a0${LINK}\u00a0`), LINK);
  assert.equal(parsePublishLink(LATEST_LINK), LATEST_LINK);
  for (const wrong of [
    "", "   ", "not a link", "javascript:alert(1)",
    // The file-id form #2196 measured at 401, and the editor's address.
    "https://docs.google.com/spreadsheets/d/1kQ3vR8sT0uW2xY4zA6bC8dE/pub?gid=0&single=true&output=tsv",
    "https://docs.google.com/spreadsheets/d/1kQ3vR8sT0uW2xY4zA6bC8dE/edit",
    LINK.replace("https:", "http:"),
    LINK.replace("output=tsv", "output=csv"),
    LINK.replace("?output=tsv", ""),
    LINK.replace("/pub?", "/pubhtml?"),
    // Another host, however the address dresses it up: only docs.google.com is ever read.
    LINK.replace("docs.google.com", "docs.google.com.example.com"),
    LINK.replace("docs.google.com", "sheets.google.com"),
    LINK.replace("docs.google.com", "example.com/docs.google.com"),
    LINK.replace("https://", "https://docs.google.com@example.com/"),
  ]) {
    assert.throws(() => parsePublishLink(wrong), (err) => err.kind === "shape", wrong);
  }
});

test("readPublishedCells preserves every cell and drops only one final empty line", async () => {
  const fetchImpl = async () => textReply(200, "a\tb\r\n\tc\t\r\n\r\n");
  assert.deepEqual(await readPublishedCells(LINK, {fetchImpl}),
                   {status: 200, cells: [["a", "b"], ["", "c", ""], [""]]});
});

test("a published link is read with no cookies, its rows counted with an empty key", async () => {
  const seen = [];
  const answer = (status, text) => async (url, init) => {
    seen.push(init);
    return textReply(status, text);
  };
  const tsv = `${HEADER.join("\t")}\r\na|1\t2026-12-16\r\n\t\r\nb|2\t2026-12-17\r\n`;
  const hash = await sheetHash([HEADER, ["a|1", "2026-12-16"], ["", ""],
                                ["b|2", "2026-12-17"]]);
  assert.deepEqual(await readPublished(LINK, {fetchImpl: answer(200, tsv)}),
                   {status: 200, header: HEADER, keys: ["a|1", "", "b|2"], rows: 3, hash});
  assert.deepEqual(seen[0], {credentials: "omit", cache: "no-store"});
  assert.deepEqual(await readPublished(LINK, {fetchImpl: answer(401, "<html>")}), {status: 401});
  assert.deepEqual(await readPublished(LINK, {fetchImpl: async () => { throw new TypeError(); }}),
                   {status: null, unreachable: true});
  assert.deepEqual(
    await readPublished(LINK, {fetchImpl: async () => ({status: 200, text: async () => {
      throw new TypeError("reset"); }})}),
    {status: null, unreachable: true});
  assert.deepEqual(await readPublished(LINK, {fetchImpl: answer(200, "")}),
                   {status: 200, header: [""], keys: [], rows: 0, hash: await sheetHash([])});
});

const SAVED_AT = "2026-12-18T08:00:00.000Z";

test("the rates header comes before the fingerprint, even on an older sheet", () => {
  const stored = {header: HEADER, newestKey: "k3", historyRowsAfter: 3};
  const read = {status: 200, header: HEADER, keys: ["k3"], rows: 1, hash: "same"};
  assert.deepEqual(judgeLink({unreachable: true}, stored), {result: "unreachable"});
  for (const status of [401, 404]) {
    assert.deepEqual(judgeLink({status}, stored), {result: "status", status});
  }
  assert.deepEqual(judgeLink({...read, header: ["RATE_KEY", "OTHER"]}, {}), {result: "basic"});
  assert.deepEqual(judgeLink({...read, header: ["DATE"]}, {}), {result: "header"});
  assert.deepEqual(judgeLink({...read, header: [...HEADER, "EXTRA"]}, stored), {result: "header"});
  assert.deepEqual(judgeLink(read, stored), {result: "basic"});
  assert.deepEqual(judgeLink(read, {...stored, shown: {hash: "same"}}), {result: "pass"});
});

test("old, mixed and short histories are behind until the caller says late", async () => {
  const rows = [row("2026-12-16", "0.3101"), row("2026-12-17", "0.3102")];
  const old = [row("2026-12-16", "0.3105"), row("2026-12-17", "0.3106")];
  const shown = {at: SAVED_AT, hash: await sheetHash([HEADER, ...rows])};
  const stored = {header: HEADER, newestKey: rows[1][0], historyRowsAfter: 2, shown};
  for (const copy of [old, [rows[0], old[1]], rows.slice(0, 1)]) {
    const read = {status: 200, header: HEADER, rows: copy.length, keys: copy.map((r) => r[0]),
                  hash: await sheetHash([HEADER, ...copy])};
    assert.deepEqual(judgeLink(read, stored), {result: "behind", writtenAt: shown.at});
    assert.deepEqual(judgeLink(read, stored, {late: true}), {result: "late", writtenAt: shown.at});
  }
});

test("Save keeps a link only once it answered, and a link Google refuses is not kept", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")], [2, row("2026-12-17", "0.3102")]];
  const {record} = await write(google, rows);
  const save = (text, stored = record) => saveLink(text, stored, {
    fetchImpl: google.fetch, now: () => "2026-12-18T07:00:00.000Z"});
  // The sheet created, never published by hand: Google answers the link 404 (#2196).
  assert.deepEqual(await save(LINK), {refused: {result: "status", status: 404}});
  assert.deepEqual(await save("https://docs.google.com/spreadsheets/d/x/edit"),
                   {refused: {result: "shape"}});
  assert.ok(!google.calls.some((c) => c.includes("/spreadsheets/d/x")), "a wrong link is never read");
  google.publishTab(LINK, record.id, H);
  const kept = await save(`  ${LINK} `, {...record, recreated: true});
  assert.deepEqual(kept.record.link, {url: LINK, sheetId: record.id,
                                      savedAt: "2026-12-18T07:00:00.000Z",
                                      checkedAt: "2026-12-18T07:00:00.000Z", result: "pass"});
  assert.equal(addInLink(kept.record), LINK);
  // A first row that is not the rates header is refused: with the header on record, and
  // on a record no write of this build reached, where the first cell decides.
  const notRates = async (stored) => saveLink(LINK, stored, {fetchImpl: async () => ({
    status: 200, text: async () => "DATE\tRATE\n2026-12-17\t1\n"})});
  assert.deepEqual(await notRates(record), {refused: {result: "header"}});
  assert.deepEqual(await notRates({...record, header: undefined}), {refused: {result: "header"}});
  // Unreachable is refused too: a link nobody read is never kept.
  assert.deepEqual(await saveLink(LINK, record, {fetchImpl: async () => { throw new TypeError(); }}),
                   {refused: {result: "unreachable"}});
});

test("a link to the latest tab is refused once the history outgrows it", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101", "USD", "KWD")],
                [2, row("2026-12-16", "0.0028", "JPY", "KWD")]];
  const first = await write(google, rows);
  google.publishTab(LATEST_LINK, first.record.id, L);
  // Day one: both tabs hold the same rows, so this link passes (#2196's known gap).
  const saved = await saveLink(LATEST_LINK, first.record, {fetchImpl: google.fetch});
  assert.equal(saved.record.link.result, "pass");
  rows.push([3, row("2026-12-17", "0.3102", "USD", "KWD")],
            [4, row("2026-12-17", "0.0029", "JPY", "KWD")]);
  const second = await write(google, rows, first.record);
  assert.equal(second.record.historyRowsAfter, 4);
  google.publishTab(LATEST_LINK, first.record.id, L);
  const refused = await saveLink(LATEST_LINK, second.record, {fetchImpl: google.fetch});
  assert.deepEqual(refused, {refused: {result: "rows", rows: 2, expected: 4}});
  const storage = memoryStorage({[STORE_KEY]: second.record, [LINK_KEY]: saved.record.link});
  await excelLook("rates", {storage, ...chromeIdentity("tok"), fetchImpl: google.fetch});
  const checked = await readStored(storage);
  assert.equal(checked.link.result, "rows");
  assert.equal(checked.link.rows, 2);
  assert.equal(checked.link.expected, 4);
  assert.equal(refusalText(refused.refused),
               "This link shows 2 rows; T_EXCHANGE_RATES holds 4 rows. Publish T_EXCHANGE_RATES.");
});

test("each write keeps what the link check needs, piece by piece, with lastId", async () => {
  const google = new FakeGoogle();
  const rows = [1, 2, 3, 4, 5].map((n) => [n, row(`2026-12-0${n}`, "0.31")]);
  const {record, saves} = await write(google, rows, {}, {pageRows: 2,
                                                         startedAt: "2026-12-18T05:00:00.000Z"});
  // Every save that moved lastId names the rows Google holds at that moment.
  const byId = new Map(saves.filter((s) => s.lastId).map((s) => [s.lastId, s]));
  assert.deepEqual([...byId.keys()], [2, 4, 5]);
  for (const [lastId, saved] of byId) {
    assert.equal(saved.historyRowsAfter, lastId);
    assert.equal(saved.newestKey, rows[lastId - 1][1][0]);
    assert.equal(saved.newestWrittenAt, "2026-12-18T05:00:00.000Z");
  }
  assert.equal(record.historyRowsAfter, 5);
});

test("a corrected rate changes the hash and keeps the newest key and its time", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")], [2, row("2026-12-17", "0.3102")]];
  const first = await write(google, rows, {}, {startedAt: "2026-12-18T05:00:00.000Z"});
  rows.push([3, row("2026-12-16", "0.3109")]);
  const second = await write(google, rows, first.record, {startedAt: "2026-12-18T06:00:00.000Z"});
  assert.equal(second.wrote, 1);
  assert.equal(second.saves[0].shown, null);
  assert.notEqual(second.record.shown.hash, first.record.shown.hash);
  assert.equal(second.record.shown.hash, await sheetHash(google.tab(first.record.id, H)));
  assert.equal(second.record.newestKey, rows[1][1][0]);
  assert.equal(second.record.newestWrittenAt, "2026-12-18T05:00:00.000Z");
  assert.equal(second.record.historyRowsAfter, 2);
});

test("a sheet written before #2196 gains the fields at its first write, nothing appended", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")], [2, row("2026-12-17", "0.3102")]];
  const first = await write(google, rows);
  const {header, historyRowsAfter, newestKey, newestWrittenAt, ...old} = first.record;
  assert.ok(header && historyRowsAfter && newestKey && newestWrittenAt);
  const again = await write(google, rows, old);
  assert.equal(again.wrote, 0);
  assert.deepEqual(again.record.header, HEADER);
  assert.equal(again.record.historyRowsAfter, 2);
  assert.equal(again.record.newestKey, rows[1][1][0]);
  assert.equal(again.record.newestWrittenAt, old.writtenAt);
  // An empty key cell in the history is a row, never the newest key.
  google.tab(first.record.id, H).push(["", "x"]);
  const third = await write(google, rows, again.record);
  assert.equal(third.record.historyRowsAfter, 3);
  assert.equal(third.record.newestKey, rows[1][1][0]);
});

test("an emptied history counts only the rows written back, and a new sheet drops the link", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.tab(first.record.id, H).length = 0;
  rows.push([2, row("2026-12-17", "0.3102")]);
  const second = await write(google, rows, {...first.record, link: {url: LINK, result: "pass"}});
  assert.equal(second.record.historyRowsAfter, 1);
  assert.equal(second.record.link.url, LINK);
  const made = await write(google, rows, second.record, {recreate: true});
  assert.equal(made.record.link, null);
  assert.equal(made.record.recreated, true);
  assert.equal(made.record.historyRowsAfter, 2);
});

test("the link stays neutral until Google republishes, then passes", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.publishTab(LINK, first.record.id, H);
  const saved = (await saveLink(LINK, first.record, {fetchImpl: google.fetch})).record;
  rows.push([2, row("2026-12-17", "0.3102")]);
  const second = await write(google, rows, saved);
  const storage = memoryStorage({[STORE_KEY]: second.record, [LINK_KEY]: saved.link});
  const check = () => excelLook("rates", {storage, ...chromeIdentity("tok"), fetchImpl: google.fetch});
  await check();
  const same = await readStored(storage);
  assert.equal(same.link.result, "behind");
  assert.equal(linkNeedsAttention(same), false);
  google.publishTab(LINK, first.record.id, H);
  await check();
  const caught = await readStored(storage);
  assert.equal(caught.link.result, "pass");
  const before = google.calls.length;
  delete storage.held[LINK_KEY];
  assert.equal(await check(), "no-link");
  assert.equal(google.calls.length, before);
});

test("an unfinished write hides a bad check only once the lock is released", () => {
  const when = (iso) => iso;
  const stored = {id: "s1", shown: null, link: {url: LINK, checkedAt: "c", result: "late"}};
  assert.equal(linkNeedsAttention(stored), false);
  assert.equal(linkText(stored, {when}),
               "The last write did not finish, so the link was not checked.");
  const running = {at: new Date().toISOString()};
  assert.equal(linkText({...stored, running}, {when}),
               "Link checked c: Google still shows the previous rows.");
});

test("the link's trouble is said after a failure and pending rows, before up to date", () => {
  const bad = {...SHEET, link: {url: LINK, result: "late", checkedAt: "c", writtenAt: "w"}};
  assert.deepEqual(said({stored: bad}),
                   ["error", "The add-in's link needs attention",
                    "Sheet written [2026-12-18T05:00:00Z]"]);
  for (const result of ["status", "header", "rows"]) {
    assert.equal(said({stored: {...bad, link: {...bad.link, result}}})[1],
                 "The add-in's link needs attention");
  }
  assert.equal(said({stored: bad, pending: 3})[1], "3 new rows to write");
  assert.equal(said({stored: {...bad, outcome: {ok: false, status: 500, message: "x"}}})[1],
               "Google returned 500: x");
  for (const result of ["pass", "basic", "behind", "unreachable"]) {
    assert.equal(said({stored: {...bad, link: {...bad.link, result}}})[1], "Sheet up to date");
  }
  // A link field with no sheet behind it is no link.
  assert.equal(addInLink({link: {url: LINK}}), "");
});

test("every result has its words, and who checks next follows the switch", () => {
  const when = (iso) => `<${iso}>`;
  const text = (link, auto = true) => linkText({auto, link: {url: LINK, checkedAt: "c", ...link}},
                                               {when});
  assert.equal(text({result: "pass"}), "Link checked <c>: it shows the newest rows.");
  assert.equal(text({result: "basic"}), "Link checked <c>: it answers with the rates header. " +
               "The card checks the rows after the next write.");
  for (const result of ["behind", "late"]) {
    assert.equal(text({result}), "Link checked <c>: Google still shows the previous rows.");
  }
  assert.equal(text({result: "unreachable"}, false),
               "Link checked <c>: could not reach Google. Update now checks it again.");
  assert.equal(text({result: "status", status: 404}), "Link checked <c>: Google answered 404. " +
               "Check that the sheet is still published to the web.");
  assert.match(text({result: "header"}), /not the rates header \(RATE_KEY…\)/);
  assert.match(text({result: "rows", rows: 1, expected: 538}),
               /shows 1 row; T_EXCHANGE_RATES holds 538 rows\./);
  assert.throws(() => text({result: "no-header"}), /No link text for no-header/);
  assert.throws(() => text({result: "new"}), /No link text for new/);
  assert.match(refusalText({result: "shape"}), /^This is not a Publish to web link\. .*has output=tsv\.$/);
  assert.equal(refusalText({result: "status", status: 401}),
               "Google answered 401. Check that the sheet is published to the web, then save again.");
  assert.match(refusalText({result: "unreachable"}), /^Could not reach Google\./);
  assert.match(refusalText({result: "header"}), /^Its first row is not the rates header/);
  assert.equal(refusalText({result: "failed", message: "QUOTA_BYTES quota exceeded"}),
               "Could not save the link: QUOTA_BYTES quota exceeded. Save again.");
  assert.throws(() => refusalText({result: "pass"}), /No refusal text for pass/);
  assert.equal(NO_LINK, "No link saved for the add-in.");
});

test("the hourly check reads the saved link when a failure precedes the write", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.publishTab(LINK, first.record.id, H);
  const saved = (await saveLink(LINK, first.record, {fetchImpl: google.fetch,
                                                     now: () => SAVED_AT})).record;
  const engineDown = async (url, init) => (url.startsWith("http://engine")
    ? Promise.reject(new TypeError("refused")) : automaticFetch(google, rows)(url, init));
  const storage = memoryStorage({[STORE_KEY]: {...saved, auto: true}, [LINK_KEY]: saved.link});
  google.published.delete(LINK);
  assert.equal(await runAutomatic({storage, ...chromeIdentity("tok"), fetchImpl: engineDown,
                                   backend: async () => "http://engine",
                                   now: () => "2026-12-18T09:00:00.000Z"}), "failed");
  const kept = storage.held[STORE_KEY];
  assert.equal(kept.outcome.kind, "engine-down");
  assert.equal(storage.held[EXCEL_KEYS.rates].looks, 1);
  assert.deepEqual((await readStored(storage)).link, {url: LINK, sheetId: first.record.id,
                                                      savedAt: SAVED_AT,
                                            checkedAt: "2026-12-18T09:00:00.000Z",
                                            result: "status", status: 404});
  assert.equal(kept.link, undefined, "the record never holds the link");
  // Signed out of Chrome: the write is refused, the link is still read.
  const signedOut = memoryStorage({[STORE_KEY]: {...saved, auto: true}, [LINK_KEY]: saved.link});
  google.publishTab(LINK, first.record.id, H);
  assert.equal(await runAutomatic({storage: signedOut, ...chromeIdentity(""),
                                   fetchImpl: automaticFetch(google, rows),
                                   backend: async () => "http://engine",
                                   now: () => "2026-12-18T09:00:00.000Z"}), "failed");
  assert.equal((await readStored(signedOut)).link.result, "pass");
  assert.equal(signedOut.held[LINK_KEY].checkedAt, SAVED_AT, "a check never writes Save's key");
});

test("a link saved while a write runs survives the write's saves of the record", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  rows.push([2, row("2026-12-17", "0.3102")]);
  const storage = memoryStorage({[STORE_KEY]: {...first.record, auto: true}});
  const NEW = LINK.replace("2PACX-", "2PACX-new");
  let saved = false;
  const inner = automaticFetch(google, rows);
  // The owner presses Save while the hourly write appends its rows.
  const fetchImpl = async (url, init) => {
    if (!saved && String(url).includes(":append")) {
      saved = true;
      await writeLink({url: NEW, sheetId: first.record.id, savedAt: "s", checkedAt: "s",
                       result: "pass"}, storage);
    }
    return inner(url, init);
  };
  assert.equal(await runAutomatic({storage, ...chromeIdentity("tok"), fetchImpl,
                                   backend: async () => "http://engine",
                                   now: () => "2026-12-18T09:00:00.000Z"}), "written");
  assert.ok(saved, "the Save landed inside the write");
  assert.equal(storage.held[LINK_KEY].url, NEW, "the write never undoes a Save");
  assert.equal(storage.held[STORE_KEY].link, undefined);
  assert.equal(storage.held[STORE_KEY].lastId, 2, "and the Save never undoes the write");
  assert.equal(storage.held[STORE_KEY].running, undefined);
});

test("a check that ends after a newer Save never shows, whatever it read", async () => {
  const storage = memoryStorage({[STORE_KEY]: {id: "s1"}});
  const first = {url: "same", sheetId: "s1", savedAt: "t1", checkedAt: "t1", result: "pass"};
  await writeLink(first, storage);
  // A check of that save begins; he saves again (the same link) and Google now answers.
  const stale = {...first, checkedAt: "t3", result: "status", status: 404};
  await writeLink({...first, savedAt: "t2", checkedAt: "t2"}, storage);
  await storage.set({[CHECK_KEY]: stale});
  assert.equal((await readStored(storage)).link.result, "pass", "the stale 404 is not shown");
  assert.equal(storage.held[LINK_KEY].savedAt, "t2", "and Save's key is untouched");
  // A check of the current save shows, and an older one than Save's own does not.
  await storage.set({[CHECK_KEY]: {...first, savedAt: "t2", checkedAt: "t4", result: "late"}});
  assert.equal((await readStored(storage)).link.result, "late");
  await storage.set({[CHECK_KEY]: {...first, savedAt: "t2", checkedAt: "t1", result: "status"}});
  assert.equal((await readStored(storage)).link.result, "pass");
  // A check of another link or another sheet never shows.
  await storage.set({[CHECK_KEY]: {...first, url: "old", savedAt: "t2", checkedAt: "t5", result: "late"}});
  assert.equal((await readStored(storage)).link.url, "same");
  await storage.set({[CHECK_KEY]: {...first, sheetId: "s0", savedAt: "t2", checkedAt: "t5", result: "late"}});
  assert.equal((await readStored(storage)).link.result, "pass");
  assert.ok(CHECK_KEY !== LINK_KEY);
});

test("the record and the link are stored apart, and a link reads only with its sheet", async () => {
  const storage = memoryStorage({});
  await writeStored({id: "s1", lastId: 3, link: {url: "x", sheetId: "s1"}}, storage);
  assert.deepEqual(storage.held[STORE_KEY], {id: "s1", lastId: 3});
  assert.deepEqual(await readStored(storage), {id: "s1", lastId: 3});
  await writeLink({url: "x", sheetId: "s1"}, storage);
  assert.deepEqual((await readStored(storage)).link, {url: "x", sheetId: "s1"});
  // A recreated sheet has a new id: the old sheet's link is not its link.
  await writeStored({id: "s2", lastId: 0, recreated: true}, storage);
  assert.equal((await readStored(storage)).link, undefined);
  assert.equal(addInLink(await readStored(storage)), "");
  assert.deepEqual(withLink({id: "s2", link: {url: "y", sheetId: "s2"}}, null), {id: "s2"});
});

// The exchange-rate sheet (#2185, design #2186): its writer against a Google that keeps the
// sheet in memory, the card's status precedence, and the worker's hourly check.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  addInLink, ALARM, isLocked, LOCK_MINUTES, outcomeOf, readEnginePage, sheetNote,
  sheetStatus, STORE_KEY, updateSheet,
} from "../ratesheet.js";
import { appendRows, SheetsError } from "../sheets.js";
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

/** Google, as far as these calls reach it: one spreadsheet per create, its tabs as arrays. */
class FakeGoogle {
  constructor({publish = true} = {}) {
    this.files = new Map();
    this.calls = [];
    this.publish = publish;
    this.fail = null;     // (method, url) => a reply, to refuse one call
    this.fetch = this.fetch.bind(this);
  }

  tab(id, name) { return this.files.get(id).tabs[name]; }

  async fetch(url, init = {}) {
    const method = init.method || "GET";
    const body = init.body ? JSON.parse(init.body) : null;
    const u = new URL(url);
    const path = decodeURIComponent(u.pathname);
    this.calls.push(`${method} ${path}`);
    if (this.fail) {
      const refused = this.fail(method, path);
      if (refused) return refused;
    }
    if (u.host === "sheets.googleapis.com" && method === "POST" && path === "/v4/spreadsheets") {
      this.made = (this.made || 0) + 1;
      const id = `sheet${this.made}`;
      const tabs = {};
      body.sheets.forEach((s) => { tabs[s.properties.title] = []; });
      this.files.set(id, {title: body.properties.title, tabs, trashed: false, published: false});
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
    m = /^\/drive\/v3\/files\/([^/]+)\/revisions(?:\/(.+))?$/.exec(path);
    if (m) {
      const file = this.files.get(m[1]);
      if (method === "GET") return reply(200, {revisions: [{id: "1"}, {id: "2"}]});
      assert.equal(m[2], "2", "the newest revision is the one published");
      file.published = this.publish && body.published;
      return reply(200, {published: file.published, publishAuto: true});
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

test("a first write makes the sheet in the root, its header, history, latest and publishes", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")], [2, row("2026-12-17", "0.3102")]];
  const {record, wrote, saves} = await write(google, rows);
  const file = google.files.get(record.id);
  assert.equal(file.title, "mbi-lab Exchange Rates");
  assert.ok(!/scrapex/i.test(file.title));
  assert.deepEqual(google.tab(record.id, H), [HEADER, rows[0][1], rows[1][1]]);
  assert.deepEqual(google.tab(record.id, L), [HEADER, rows[1][1]]);
  assert.equal(file.published, true);
  assert.equal(record.published, true);
  assert.equal(record.lastId, 2);
  assert.equal(record.account, "owner@example.com");
  assert.equal(record.historyGid, 0);
  assert.equal(record.latestGid, 7);
  assert.equal(record.recreated, false);
  assert.equal(wrote, 2);
  assert.equal(record.running, undefined);
  assert.ok(record.writtenAt && record.writtenAt === record.checkedAt);
  assert.equal(saves[0].running.phase, "creating");
  assert.ok(saves.some((s) => s.running && s.running.phase === "history"));
  // Nothing goes through a folder: the add-in looks for the sheet by its name in the root.
  assert.ok(!google.calls.some((c) => c.includes("/drive/v3/files?")));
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
  const again = await write(google, rows, first.record);
  assert.equal(again.wrote, 0);
  assert.equal(again.record.writtenAt, first.record.writtenAt);
  assert.notEqual(again.record.checkedAt, first.record.checkedAt);
  assert.ok(!google.calls.slice(-6).some((c) => c.includes(":append")));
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

test("Google not publishing is recorded for the card, and the rates are still written", async () => {
  const google = new FakeGoogle({publish: false});
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const {record} = await write(google, rows);
  assert.equal(record.published, false);
  assert.match(record.publishProblem, /did not publish/);
  assert.equal(google.tab(record.id, H).length, 2);
  assert.equal(addInLink(record), "");
  google.publish = true;
  const again = await write(google, rows, record);
  assert.equal(again.record.published, true);
  assert.equal(addInLink(again.record),
               `https://docs.google.com/spreadsheets/d/${record.id}/pub?gid=0&single=true&output=tsv`);
});

test("a published sheet is not published again on every write", async () => {
  const google = new FakeGoogle();
  const rows = [[1, row("2026-12-16", "0.3101")]];
  const first = await write(google, rows);
  google.calls.length = 0;
  await write(google, rows, first.record);
  assert.ok(!google.calls.some((c) => c.includes("/revisions")));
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
               published: true, historyGid: 0, auto: true};
const NOW = Date.parse("2026-12-18T06:10:00Z");
const view = (over) => ({engineUp: true, account: "owner@example.com", stored: SHEET,
                         file: {trashed: false}, summary: SUMMARY, pending: 0,
                         clock: () => "03:00", ago: () => "Checked 10 minutes ago",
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
  assert.deepEqual(said({stored}), ["positive", "Up to date", "Checked 10 minutes ago"]);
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
                   ["positive", "Up to date", "Checked 10 minutes ago"]);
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

test("the note under the link: another account, then unpublished, then a new link", () => {
  assert.match(sheetNote({account: "other@example.com", stored: {...SHEET, published: false}}),
               /^Switch to owner@example.com from the Account button/);
  assert.match(sheetNote({account: "owner@example.com", stored: {...SHEET, published: false,
                                                                 recreated: true}}),
               /^Google did not publish the sheet/);
  assert.match(sheetNote({account: "owner@example.com", stored: {...SHEET, recreated: true}}),
               /^This is a new sheet, so its link is new/);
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
  return {held, get: async (key) => (key in held ? {[key]: held[key]} : {}),
          set: async (patch) => { Object.assign(held, structuredClone(patch)); }};
}

function chromeIdentity(token) {
  return {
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
  const answer = await runAutomatic({
    storage, ...chromeIdentity("tok"), fetchImpl: automaticFetch(google, rows),
    backend: async () => "http://engine", now: () => "2026-12-18T07:00:00.000Z",
  });
  assert.equal(answer, "written");
  const kept = storage.held[STORE_KEY];
  assert.deepEqual(kept.outcome, {at: "2026-12-18T07:00:00.000Z", ok: true, automatic: true});
  assert.equal(kept.lastId, 2);
  assert.equal(kept.auto, true);
  assert.equal(kept.running, undefined);
  assert.equal(google.tab(first.record.id, H).length, 3);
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

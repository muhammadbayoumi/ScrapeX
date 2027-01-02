// The diesel sheet (#2198, design #2204): the whole-tab writer against a Google that keeps
// the sheet in memory, the link the owner pastes for the add-in, the card's status
// precedence with the study's own words, and the service worker that writes it.

import { test } from "node:test";
import assert from "node:assert/strict";

import { CONFIG_KEY } from "../addinconfig.js";
import { EXCEL_KEYS } from "../excelline.js";
import { excelLook } from "../exceltell.js";
import { sheetHash } from "../sheets.js";
import {
  DS_ALARM, DS_AUTO_KEY, DS_CHECK_KEY, DS_ENGINE_KEY, DS_LINK_KEY, DS_MESSAGE,
  DS_PERIOD_MINUTES, DS_PIECE, DS_STORE_KEY, dieselDay, dieselLinkNeedsAttention, dieselLinkText,
  dieselRefusalText, dieselStatus, judgeDieselLink, readDieselEngine, readDieselStored,
  saveDieselLink, writeDieselRecord, writeDieselSheet,
} from "../dieselsheet.js";
import { ALARM, LOCK_MINUTES, PERIOD_MINUTES, armAlarm } from "../ratesheet.js";
import {
  dieselAutomatic, dieselMessage, dieselPeek, dieselUpdate, listenDiesel,
} from "../dieselalarm.js";

const HEADER = ["CountryKey", "Country", "CurrencyCode", "unit_of_measure", "current_price",
                "effective_date", "previous_price", "percentage_change", "IsActive",
                "updated_at", "data_source", "notes"];
const TAB = "T_DIESEL";
const LINK = "https://docs.google.com/spreadsheets/d/e/2PACX-1vQ3kR8sT0uW2xY4zA6b-C_8dE/pub?output=tsv";

const dieselRow = (key, day, price) =>
  [key, key, "EGP", "Litre", price, day, "", "", "TRUE", `${day}T00:00:00Z`, "Global Petrol Prices", ""];

/** n rows over the given countries, a day apiece, as the engine states them. */
function rows(n, countries = 3) {
  return Array.from({length: n}, (_, i) =>
    dieselRow(`C${String(i % countries).padStart(2, "0")}`,
              `2020-01-${String(1 + Math.floor(i / countries) % 28).padStart(2, "0")}`,
              String(10 + i)));
}

function sheetOf(list, digest = `d${list.length}`) {
  return {title: "mbi-lab Diesel Prices", tab: TAB, header: HEADER, rows: list, digest,
          summary: {countries: new Set(list.map((r) => r[0])).size, rows: list.length,
                    newest_date: list.length ? list.map((r) => r[5]).sort().at(-1) : null}};
}

function reply(status, body) {
  return {ok: status >= 200 && status < 300, status,
          json: async () => body, text: async () => JSON.stringify(body)};
}

/**
 * Google, as far as these calls reach it: a spreadsheet per create, each tab an array and
 * a grid size, and Sheets' rule that a range past the grid is refused. A Publish-to-web link
 * reads the copy `publish` last took. `log` keeps every call, and `emptied` whether the
 * tab was ever empty after it first had rows.
 */
class FakeGoogle {
  constructor() {
    this.files = new Map();
    this.log = [];
    this.published = new Map();
    this.fail = null;
    this.everEmpty = false;
    this.fetch = this.fetch.bind(this);
  }

  file(id) { return this.files.get(id); }

  publish(link, id) {
    this.published.set(link, this.file(id).tab.map((r) => r.join("\t")).join("\n"));
  }

  async fetch(url, init = {}) {
    const method = init.method || "GET";
    const body = init.body ? JSON.parse(init.body) : null;
    const u = new URL(url);
    const path = decodeURIComponent(u.pathname);
    if (u.host === "docs.google.com") {
      assert.equal(init.credentials, "omit", "the add-in's link is read with no cookies");
      const copy = this.published.get(url);
      return copy === undefined
        ? {ok: false, status: 404, text: async () => "<html>"}
        : {ok: true, status: 200, text: async () => copy};
    }
    if (u.host === "www.googleapis.com" && path === "/oauth2/v3/userinfo") {
      return reply(200, {sub: "1", email: this.email || "owner@example.com"});
    }
    this.log.push(`${method} ${path}`);
    if (this.fail) {
      const refused = this.fail(method, path);
      if (refused) return refused;
    }
    if (method === "POST" && path === "/v4/spreadsheets") {
      this.made = (this.made || 0) + 1;
      const id = `sheet${this.made}`;
      this.files.set(id, {title: body.properties.title, tab: [], grid: 1000, trashed: false,
                          tabName: body.sheets[0].properties.title});
      return reply(200, {spreadsheetId: id, spreadsheetUrl: `https://docs.google.com/${id}`,
                         sheets: [{properties: {sheetId: 7, title: body.sheets[0].properties.title}}]});
    }
    let m = /^\/drive\/v3\/files\/([^/]+)$/.exec(path);
    if (m) {
      const file = this.file(m[1]);
      if (!file) return reply(404, {error: {message: "File not found", errors: [{reason: "notFound"}]}});
      if (method === "PATCH") { file.trashed = body.trashed; return reply(200, {id: m[1]}); }
      return reply(200, {id: m[1], trashed: file.trashed, webViewLink: `https://docs.google.com/${m[1]}`});
    }
    m = /^\/v4\/spreadsheets\/([^/:]+)(:batchUpdate|\/values\/'([^']+)'(?:!A(\d+))?)?$/.exec(path);
    assert.ok(m, `an unexpected call: ${method} ${path}`);
    const file = this.file(m[1]);
    if (!m[2]) {
      assert.equal(method, "GET");
      return reply(200, {sheets: [{properties: {sheetId: 7, gridProperties: {rowCount: file.grid}}}]});
    }
    if (m[2] === ":batchUpdate") {
      const props = body.requests[0].updateSheetProperties.properties;
      assert.equal(props.sheetId, 7);
      file.grid = props.gridProperties.rowCount;
      file.tab.length = Math.min(file.tab.length, file.grid);
      if (file.tab.length === 0) this.everEmpty = true;
      return reply(200, {});
    }
    assert.equal(m[3], file.tabName);
    if (method === "GET" && !m[4]) {
      return reply(200, {values: file.tab.map((row) => {
        const cells = [...row];
        while (cells.at(-1) === "") cells.pop();
        return cells;
      })});
    }
    const at = Number(m[4]);
    const last = at - 1 + body.values.length;
    if (last > file.grid) {
      return reply(400, {error: {message: `Range ('${m[3]}'!A${at}) exceeds grid limits.`}});
    }
    body.values.forEach((values, i) => { file.tab[at - 1 + i] = values; });
    return reply(200, {});
  }
}

function memoryStorage(initial = {}) {
  const held = structuredClone(initial);
  return {
    held,
    get: async (keys) => {
      const out = {};
      for (const key of Array.isArray(keys) ? keys : [keys]) if (key in held) out[key] = held[key];
      return out;
    },
    set: async (patch) => { Object.assign(held, structuredClone(patch)); },
  };
}

const clock = (start = "2026-12-19T09:00:00.000Z") => {
  let n = 0;
  return () => new Date(Date.parse(start) + 60_000 * n++).toISOString();
};

async function write(google, list, stored = {}, options = {}) {
  const saves = [];
  const record = await writeDieselSheet("tok", {
    stored, sheet: sheetOf(list), account: "owner@example.com",
    save: async (r) => { saves.push(structuredClone(r)); },
    fetchImpl: google.fetch, now: clock(), ...options,
  });
  return {record, saves};
}

// ---- the writer --------------------------------------------------------------

test("a first write makes the sheet, grows its grid, and writes the header and every row", async () => {
  const google = new FakeGoogle();
  const list = rows(2 * DS_PIECE + 1);
  const {record, saves} = await write(google, list);
  const file = google.file(record.id);
  assert.deepEqual(record.shown, {at: record.writtenAt, hash: await sheetHash(file.tab)});
  assert.ok(saves.every((s) => s.shown === null));
  assert.equal(file.title, "mbi-lab Diesel Prices");
  assert.deepEqual(file.tab, [HEADER, ...list]);
  assert.equal(file.grid, list.length + 1, "the grid holds exactly the header and the rows");
  assert.equal(record.digest, `d${list.length}`);
  assert.equal(record.rows, list.length);
  assert.equal(record.countries, 3);
  assert.equal(record.account, "owner@example.com");
  assert.equal(record.gid, 7);
  assert.ok(record.writtenAt && record.writtenAt === record.checkedAt);
  assert.equal(record.running, undefined);
  // The card's progress: creating, the made sheet kept before any further call, then each
  // piece before it is sent.
  assert.deepEqual(saves.map((s) => [s.running.phase, s.running.done, s.running.total, s.id]),
                   [["creating", undefined, undefined, undefined],
                    ["creating", undefined, undefined, record.id],
                    ["writing", 0, list.length, record.id],
                    ["writing", DS_PIECE, list.length, record.id],
                    ["writing", 2 * DS_PIECE, list.length, record.id]]);
  // Each piece is one request of at most DS_PIECE rows.
  assert.equal(google.log.filter((c) => c.startsWith("PUT")).length, 1 + 3);
});

test("a rewrite with fewer rows drops the rest last, and the tab is never empty", async () => {
  const google = new FakeGoogle();
  const first = await write(google, rows(30));
  google.log.length = 0;
  const fewer = rows(12);
  const {record} = await write(google, fewer, first.record);
  assert.equal(record.id, first.record.id, "the same sheet, so its link is kept");
  assert.deepEqual(google.file(record.id).tab, [HEADER, ...fewer]);
  assert.equal(google.file(record.id).grid, 13);
  assert.equal(google.log.at(-1), `GET /v4/spreadsheets/${record.id}/values/'${TAB}'`);
  assert.equal(google.log.at(-2), `POST /v4/spreadsheets/${record.id}:batchUpdate`,
               "the rows past the new end are taken away after the last piece");
  assert.equal(google.everEmpty, false);
});

test("a rewrite with more rows grows the grid before the first piece", async () => {
  const google = new FakeGoogle();
  const first = await write(google, rows(10));
  google.log.length = 0;
  const more = rows(2000);
  const {record} = await write(google, more, first.record);
  assert.deepEqual(google.file(record.id).tab, [HEADER, ...more]);
  const resize = google.log.indexOf(`POST /v4/spreadsheets/${record.id}:batchUpdate`);
  const put = google.log.findIndex((c) => c.startsWith("PUT"));
  assert.ok(resize >= 0 && resize < put, google.log.join("\n"));
});

test("an equal row count asks for no resize at all", async () => {
  const google = new FakeGoogle();
  const first = await write(google, rows(999));
  google.log.length = 0;
  await write(google, rows(999), first.record);
  assert.ok(!google.log.some((c) => c.endsWith(":batchUpdate")), google.log.join("\n"));
});

test("Create the sheet after Google lost it makes a new one and marks it recreated", async () => {
  const google = new FakeGoogle();
  const first = await write(google, rows(4));
  const {record} = await write(google, rows(4), {...first.record, file: {missing: true}},
                               {recreate: true});
  assert.notEqual(record.id, first.record.id);
  assert.equal(record.recreated, true);
  assert.equal(record.file, undefined);
});

test("a Google refusal mid-write stops the write and says Google's word", async () => {
  const google = new FakeGoogle();
  google.fail = (method, path) => (method === "PUT" && path.includes("!A2")
    ? reply(429, {error: {message: "Quota", errors: [{reason: "rateLimitExceeded"}]}}) : null);
  await assert.rejects(write(google, rows(3)), (e) => e.status === 429
    && e.reason === "rateLimitExceeded");
});

// ---- the engine's answer ---------------------------------------------------------

test("the engine's answer is asserted, and a refusal is said in its own words", async () => {
  const answer = (status, body) => async () => reply(status, body);
  await assert.rejects(readDieselEngine({base: "http://e", fetchImpl: async () => {
    throw new TypeError("refused");
  }}), (e) => e.kind === "engine-down");
  await assert.rejects(
    readDieselEngine({base: "http://e", fetchImpl: answer(409, {detail: "the country code 'XK' has no ISO 3166 alpha-3 key."})}),
    (e) => e.kind === "engine"
      && e.message === "The engine answered 409: the country code 'XK' has no ISO 3166 alpha-3 key.");
  for (const field of ["title", "tab", "header", "rows", "digest", "summary"]) {
    const body = sheetOf(rows(2));
    delete body[field];
    await assert.rejects(readDieselEngine({base: "http://e", fetchImpl: answer(200, body)}),
                         new RegExp(`no ${field}`));
  }
  const short = {...sheetOf(rows(2)), summary: {...sheetOf(rows(2)).summary, rows: 3}};
  await assert.rejects(readDieselEngine({base: "http://e", fetchImpl: answer(200, short)}),
                       /sent 2 diesel rows and counted 3/);
  const wrongHead = {...sheetOf(rows(2)), header: ["RATE_KEY"]};
  await assert.rejects(readDieselEngine({base: "http://e", fetchImpl: answer(200, wrongHead)}),
                       /CountryKey/);
  let asked = "";
  await readDieselEngine({base: "http://e", peek: true, fetchImpl: async (url) => {
    asked = url;
    return reply(200, {...sheetOf(rows(2)), rows: []});
  }});
  assert.equal(asked, "http://e/api/diesel/sheet?peek=true");
});

// ---- what is kept --------------------------------------------------------------

test("each key has one writer, and a link saved for another sheet is not this one's", async () => {
  const storage = memoryStorage({
    [DS_STORE_KEY]: {id: "s2"}, [DS_AUTO_KEY]: true, [DS_ENGINE_KEY]: {up: true},
    [DS_LINK_KEY]: {url: LINK, sheetId: "s1", savedAt: "a", checkedAt: "a", result: "pass"},
  });
  const stored = await readDieselStored(storage);
  assert.equal(stored.link, undefined);
  assert.equal(stored.auto, true);
  assert.deepEqual(stored.engine, {up: true});
  await writeDieselRecord({...stored, id: "s3"}, storage);
  assert.deepEqual(storage.held[DS_STORE_KEY], {id: "s3"},
                   "the worker's record never carries the switch, the engine or the link");
});

// ---- the add-in's link ------------------------------------------------------------

const WRITTEN = {id: "s1", header: HEADER, rows: 3, writtenAt: "2026-12-19T09:00:00.000Z"};
WRITTEN.shown = {at: WRITTEN.writtenAt, hash: await sheetHash([HEADER, ...rows(3)])};

test("the diesel header comes before the fingerprint, even on an older sheet", () => {
  assert.deepEqual(judgeDieselLink({unreachable: true}, WRITTEN), {result: "unreachable"});
  assert.deepEqual(judgeDieselLink({status: 401}, WRITTEN), {result: "status", status: 401});
  const read = {status: 200, header: HEADER, rows: 3, hash: WRITTEN.shown.hash};
  assert.deepEqual(judgeDieselLink({...read, header: ["RATE_KEY"]}, {}), {result: "header"});
  assert.deepEqual(judgeDieselLink({...read, header: [...HEADER, "extra"]}, WRITTEN),
                   {result: "header"});
  assert.deepEqual(judgeDieselLink(read, {id: "s1"}), {result: "basic"});
  assert.deepEqual(judgeDieselLink(read, {...WRITTEN, shown: undefined}), {result: "basic"});
  assert.deepEqual(judgeDieselLink(read, WRITTEN), {result: "pass"});
});

test("old, mixed and short diesel copies are behind until the caller says late", async () => {
  const old = rows(3);
  old[0][4] = old[1][4] = "1";
  const mixed = [rows(1)[0], ...old.slice(1)];
  const stored = {...WRITTEN, writtenAt: "earlier"};
  for (const copy of [old, mixed, rows(2), rows(4)]) {
    const read = {status: 200, header: HEADER, rows: copy.length,
                  hash: await sheetHash([HEADER, ...copy])};
    assert.deepEqual(judgeDieselLink(read, stored), {result: "behind", writtenAt: stored.shown.at});
    assert.deepEqual(judgeDieselLink(read, stored, {late: true}),
                     {result: "late", writtenAt: stored.shown.at});
  }
});

test("Save keeps a link Google publishes, and refuses one that is not the diesel tab", async () => {
  const google = new FakeGoogle();
  const now = () => "2026-12-19T09:10:00.000Z";
  assert.deepEqual(await saveDieselLink("https://example.com/x", WRITTEN, {fetchImpl: google.fetch}),
                   {refused: {result: "shape"}});
  assert.deepEqual(await saveDieselLink(LINK, WRITTEN, {fetchImpl: google.fetch}),
                   {refused: {result: "status", status: 404}});
  google.published.set(LINK, "RATE_KEY\tX\nk\t1");
  assert.deepEqual(await saveDieselLink(LINK, WRITTEN, {fetchImpl: google.fetch}),
                   {refused: {result: "header"}});
  google.published.set(LINK, [HEADER.join("\t"), "EGY"].join("\n"));
  const kept = await saveDieselLink(LINK, WRITTEN, {fetchImpl: google.fetch, now});
  assert.deepEqual(kept, {link: {url: LINK, sheetId: "s1", savedAt: now(), checkedAt: now(),
                                 result: "behind", writtenAt: WRITTEN.writtenAt}},
                   "a copy Google has not republished yet is kept, and said");
});

test("the saved link is checked again; no link, no check", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({[DS_STORE_KEY]: WRITTEN});
  const deps = worker(google, sheetOf(rows(3)), {storage});
  await excelLook("diesel", deps);
  assert.equal(storage.held[DS_CHECK_KEY], undefined);
  google.published.set(LINK, [HEADER, ...rows(3)].map((r) => r.join("\t")).join("\n"));
  const link = {url: LINK, sheetId: "s1", savedAt: "x", checkedAt: "x", result: "basic"};
  storage.held[DS_LINK_KEY] = link;
  await excelLook("diesel", {...deps, now: () => "2026-12-19T10:02:00.000Z"});
  const check = storage.held[DS_CHECK_KEY];
  assert.deepEqual(check, {url: LINK, sheetId: "s1", savedAt: "x",
                           checkedAt: "2026-12-19T10:02:00.000Z", result: "pass"});
});

test("an unfinished write hides a bad check only once the lock is released", () => {
  const when = (iso) => iso;
  const stored = {id: "s1", shown: null, link: {url: LINK, checkedAt: "c", result: "late"}};
  assert.equal(dieselLinkNeedsAttention(stored), false);
  assert.equal(dieselLinkText(stored, {when}),
               "The last write did not finish, so the link was not checked.");
  const running = {at: new Date().toISOString()};
  assert.equal(dieselLinkText({...stored, running}, {when}),
               "Link checked c: Google still shows the previous rows.");
});

test("every link result and refusal has its words, and an unknown one throws", () => {
  const when = (iso) => `@${iso}`;
  const link = (result, extra = {}) => ({id: "s1", auto: true,
                                         link: {checkedAt: "c", result, writtenAt: "w", ...extra}});
  assert.equal(dieselLinkText(link("pass"), {when}), "Link checked @c: it shows every row.");
  assert.match(dieselLinkText(link("basic"), {when}), /answers with the diesel header/);
  for (const result of ["behind", "late"]) {
    assert.equal(dieselLinkText(link(result), {when}),
                 "Link checked @c: Google still shows the previous rows.");
  }
  assert.match(dieselLinkText(link("status", {status: 403}), {when}), /Google answered 403/);
  assert.match(dieselLinkText(link("header"), {when}), /Publish T_DIESEL as \.tsv\.$/);
  assert.match(dieselLinkText(link("unreachable"), {when}), /could not reach Google/);
  assert.throws(() => dieselLinkText(link("odd"), {when}), /No link text for odd/);
  assert.equal(dieselRefusalText({result: "header"}),
               "Its first row is not the diesel header (CountryKey…). Publish T_DIESEL as .tsv.");
  for (const result of ["shape", "unreachable"]) assert.ok(dieselRefusalText({result}));
  assert.match(dieselRefusalText({result: "status", status: 404}), /Google answered 404/);
  assert.match(dieselRefusalText({result: "failed", message: "quota"}), /quota\. Save again\.$/);
  assert.throws(() => dieselRefusalText({result: "odd"}), /No refusal text for odd/);
  assert.equal(dieselLinkNeedsAttention(link("late")), true);
  assert.equal(dieselLinkNeedsAttention(link("behind")), false);
  assert.equal(dieselLinkNeedsAttention({link: {result: "late"}}), false, "no sheet, no link");
});

// ---- the card's status, in the study's words (#2204 states 01–26) -------------------

const SUMMARY = {countries: 159, rows: 26_318, newest_date: "2026-10-05"};
const ENGINE = {at: "2026-12-19T07:02:00.000Z", up: true, digest: "abc", summary: SUMMARY};
const SHEET = {id: "s1", account: "owner@example.com", digest: "abc", rows: 26_318,
               countries: 159, writtenAt: "2026-12-19T06:02:00.000Z", engine: ENGINE};
const status = (stored, over = {}) => {
  const s = dieselStatus({account: "owner@example.com", stored, clock: (iso) => `[${iso.slice(11, 16)}]`,
                          when: (iso) => `<${iso.slice(11, 16)}>`, now: Date.parse("2026-12-19T09:00:00Z"),
                          ...over});
  return `${s.tone} | ${s.title} | ${s.detail}`;
};

test("the status follows the study's precedence and words", () => {
  const running = (r) => ({...SHEET, running: {at: "2026-12-19T08:59:00Z", ...r}});
  const cases = [
    [{}, {}, "loading | Reading the diesel prices | The first time only"],
    [{engine: {up: false}}, {}, "error | The engine is not running | Start it from Engines"],
    [{...SHEET, engine: {up: false}}, {}, "error | The engine is not running | Start it from Engines"],
    [{engine: ENGINE}, {account: ""}, "neutral | Not signed in to Google | Sign in from the Account button"],
    [SHEET, {account: ""}, "neutral | Not signed in to Google | Sign in to update the sheet"],
    [SHEET, {account: "other@example.com"}, "error | Signed in as other@example.com | The sheet belongs to owner@example.com"],
    [running({phase: "creating"}), {}, "loading | Creating the sheet | In your Google Drive"],
    [running({phase: "writing", done: 10_000, total: 26_318}), {}, "loading | Writing the sheet | 10,000 of 26,318 rows"],
    [SHEET, {waiting: true}, "loading | No answer yet | The card shows the result when it arrives"],
    [{...SHEET, file: {trashed: true}}, {}, "error | The sheet is in your Drive's trash | Restore it to keep its link"],
    [{...SHEET, file: {missing: true}}, {}, "error | Google cannot find the sheet | It was deleted, or ScrapeX's access to it was removed"],
    [{...SHEET, auto: true, outcome: {ok: false, status: 429, reason: "rateLimitExceeded", message: "x"}}, {},
     "error | Google returned 429: rateLimitExceeded | The next daily check tries again"],
    [{...SHEET, outcome: {ok: false, status: 403, reason: "insufficientPermissions", message: "x"}}, {},
     "error | Google returned 403: insufficientPermissions | Sign in again from the Account button"],
    [{...SHEET, outcome: {ok: false, automatic: true, kind: "engine-down", at: "2026-12-19T03:00:00Z", message: "x"}}, {},
     "error | The [03:00] automatic update failed | The engine was not running. Press Update now"],
    [{...SHEET, outcome: {ok: false, kind: "engine", message: "The engine answered 409: the country code 'XK' has no ISO 3166 alpha-3 key."}}, {},
     "error | The engine answered 409: the country code 'XK' has no ISO 3166 alpha-3 key. | Nothing was written; the sheet keeps its last rows"],
    [{...SHEET, engine: {...ENGINE, refused: "The engine answered 409: no."}}, {},
     "error | The engine answered 409: no. | Nothing was written; the sheet keeps its last rows"],
    [{engine: {...ENGINE, summary: {countries: 0, rows: 0, newest_date: null}}}, {},
     "neutral | No diesel prices collected yet | Run Global Petrol Prices from Run"],
    [{engine: ENGINE}, {}, "neutral | 26,318 rows from 159 countries are ready | Newest change 5 Oct 2026"],
    [{engine: {...ENGINE, summary: {countries: 1, rows: 1, newest_date: "2026-01-31"}}}, {},
     "neutral | 1 row from 1 country is ready | Newest change 31 Jan 2026"],
    [{...SHEET, auto: true, engine: {...ENGINE, digest: "new", summary: {...SUMMARY, rows: 26_325}}}, {},
     "neutral | The sheet's rows changed | 26,318 written, 26,325 now. The next daily check writes them"],
    [{...SHEET, engine: {...ENGINE, digest: "new", summary: {...SUMMARY, rows: 26_325}}}, {},
     "neutral | The sheet's rows changed | 26,318 written, 26,325 now. Press Update now"],
    [{...SHEET, engine: {...ENGINE, digest: "new"}}, {},
     "neutral | The sheet's rows changed | 26,318 rows, some of them changed. Press Update now"],
    [{...SHEET, link: {result: "late", checkedAt: "c"}}, {}, "error | The add-in's link needs attention | Sheet written <06:02>"],
    [SHEET, {}, "positive | Sheet up to date | Diesel prices checked <07:02>"],
  ];
  for (const [stored, over, expected] of cases) assert.equal(status(stored, over), expected);
});

test("a lock older than LOCK_MINUTES was left by a write that died, and is not shown", () => {
  const old = new Date(Date.parse("2026-12-19T09:00:00Z") - LOCK_MINUTES * 60_000).toISOString();
  assert.match(status({...SHEET, running: {at: old, phase: "writing", total: 1}}), /^positive/);
});

test("a date is said as the card says it, and a date it cannot read as it came", () => {
  assert.equal(dieselDay("2026-10-05"), "5 Oct 2026");
  assert.equal(dieselDay(null), "");
  assert.equal(dieselDay("soon"), "soon");
  assert.equal(dieselDay("2026-01-31"), "31 Jan 2026");
  assert.equal(dieselDay("2026-12-01"), "1 Dec 2026");
  assert.equal(dieselDay("2026-13-01"), "2026-13-01");  // no month 13: said as it came
  assert.equal(dieselDay("2026-10-05T23:30:00Z"), "2026-10-05T23:30:00Z");  // an instant is not a day
});

test("the diesel sheet's check runs once a day, and the rate sheet's stays hourly", async () => {
  const made = [];
  const alarms = {create: async (name, info) => { made.push([name, info]); },
                  clear: async (name) => { made.push([name, "cleared"]); }};
  assert.equal(DS_PERIOD_MINUTES, 24 * 60);
  await armAlarm(true, alarms, DS_ALARM, DS_PERIOD_MINUTES);
  await armAlarm(true, alarms);
  await armAlarm(false, alarms, DS_ALARM);
  assert.deepEqual(made, [
    [DS_ALARM, {delayInMinutes: 1440, periodInMinutes: 1440}],
    [ALARM, {delayInMinutes: PERIOD_MINUTES, periodInMinutes: PERIOD_MINUTES}],
    [DS_ALARM, "cleared"]]);
  assert.equal(PERIOD_MINUTES, 60);
});

// ---- the service worker ---------------------------------------------------------------

function worker(google, sheet, {storage, token = "tok", engineDown = false, refuse = null} = {}) {
  const asked = [];
  return {
    asked, storage, alarms: {get() {}, create() {}, clear() {}},
    identity: {getAuthToken(options, done) {
      assert.equal(options.interactive, false, "the worker never opens a sign-in");
      done(token, token ? ["https://www.googleapis.com/auth/userinfo.email",
                           "https://www.googleapis.com/auth/userinfo.profile",
                           "https://www.googleapis.com/auth/drive.file"] : undefined);
    }},
    runtime: {lastError: token ? undefined : {message: "The user is not signed in."}},
    backend: async () => "http://engine",
    now: clock("2026-12-19T09:00:00.000Z"),
    fetchImpl: async (url, init) => {
      if (url.startsWith("http://engine/")) {
        asked.push(url.slice("http://engine".length));
        if (engineDown) throw new TypeError("refused");
        if (refuse) return reply(409, {detail: refuse});
        const peek = url.endsWith("?peek=true");
        return reply(200, peek ? {...sheet, rows: []} : sheet);
      }
      return google.fetch(url, init);
    },
  };
}

test("a peek keeps the engine's answer without its rows, down or refused", async () => {
  const google = new FakeGoogle();
  const sheet = sheetOf(rows(4));
  let w = worker(google, sheet, {storage: memoryStorage()});
  assert.deepEqual(await dieselPeek(w), {at: "2026-12-19T09:00:00.000Z", up: true,
                                        digest: "d4", summary: sheet.summary});
  assert.deepEqual(w.asked, ["/api/diesel/sheet?peek=true"]);
  w = worker(google, sheet, {storage: memoryStorage(), engineDown: true});
  assert.deepEqual(await dieselPeek(w), {at: "2026-12-19T09:00:00.000Z", up: false});
  w = worker(google, sheet, {storage: memoryStorage(), refuse: "no key"});
  await dieselPeek(w);
  assert.equal(w.storage.held[DS_ENGINE_KEY].refused, "The engine answered 409: no key.");
});

test("Update now writes the sheet once, then writes nothing while the rows are the same", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  const sheet = sheetOf(rows(7));
  assert.deepEqual(await dieselMessage("update", worker(google, sheet, {storage})),
                   {ok: true, done: "written"});
  const kept = storage.held[DS_STORE_KEY];
  assert.equal(kept.digest, "d7");
  assert.equal(kept.running, undefined);
  assert.equal(kept.outcome.ok, true);
  assert.equal(kept.outcome.automatic, false);
  assert.deepEqual(google.file(kept.id).tab, [HEADER, ...sheet.rows]);
  assert.equal(storage.held[DS_ENGINE_KEY].digest, "d7");
  const before = google.log.length;
  assert.deepEqual(await dieselMessage("update", {...worker(google, sheet, {storage}),
                                                 now: clock("2026-12-19T10:00:00.000Z")}),
                   {ok: true, done: "unchanged"});
  assert.ok(!google.log.slice(before).some((c) => c.startsWith("PUT") || c.endsWith(":batchUpdate")),
            "an unchanged digest writes nothing");
  assert.ok(storage.held[DS_STORE_KEY].checkedAt > kept.checkedAt);
  assert.deepEqual(storage.held[DS_STORE_KEY].shown, kept.shown);
  assert.equal(google.log.slice(before).filter((c) => c.endsWith(`/values/'${TAB}'`)).length, 1);
  const tab = google.file(kept.id).tab;
  tab[1][4] = "11.5";
  const at = "2026-12-19T11:00:00.000Z";
  assert.equal(await dieselUpdate({...worker(google, sheet, {storage}), now: () => at}), "unchanged");
  assert.deepEqual(storage.held[DS_STORE_KEY].shown, {at, hash: await sheetHash(tab)});
  assert.equal(storage.held[DS_STORE_KEY].writtenAt, kept.writtenAt);
});

test("the daily check reads an older sheet once and rewrites an unfinished one", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({[DS_AUTO_KEY]: true});
  const sheet = sheetOf(rows(3));
  const w = worker(google, sheet, {storage});
  await dieselUpdate(w);
  const {id, writtenAt} = storage.held[DS_STORE_KEY];
  delete storage.held[DS_STORE_KEY].shown;
  google.log.length = 0;
  assert.equal(await dieselAutomatic(w), "unchanged");
  assert.deepEqual(google.log.filter((c) => c.includes("/v4/")),
                   [`GET /v4/spreadsheets/${id}/values/'${TAB}'`]);
  const tab = google.file(id).tab;
  assert.deepEqual(storage.held[DS_STORE_KEY].shown, {at: writtenAt, hash: await sheetHash(tab)});
  google.log.length = 0;
  assert.equal(await dieselAutomatic(w), "unchanged");
  assert.deepEqual(google.log, []);
  storage.held[DS_STORE_KEY].shown = null;
  tab[1][4] = "wrong";
  assert.equal(await dieselAutomatic(w), "written");
  assert.deepEqual(tab, [HEADER, ...sheet.rows]);
  assert.equal(google.log.filter((c) => c.startsWith("PUT")).length, 2);
  assert.equal(storage.held[DS_STORE_KEY].shown.hash, await sheetHash(tab));
});

test("the diesel lock and null are saved before the grid grows", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  await dieselUpdate(worker(google, sheetOf(rows(2)), {storage}));
  let before;
  google.fail = (method, path) => {
    if (!path.endsWith(":batchUpdate")) return null;
    before = storage.held[DS_STORE_KEY];
    return reply(429, {error: {message: "Quota"}});
  };
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(4)), {storage})), "failed");
  assert.equal(before.running.phase, "writing");
  assert.equal(before.shown, null);
  assert.equal(storage.held[DS_STORE_KEY].shown, null);
});

test("a refused diesel read-back fails the write after the last piece", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  const sheet = sheetOf(rows(2));
  let before;
  google.fail = (method, path) => {
    if (method !== "GET" || !path.endsWith(`/values/'${TAB}'`)) return null;
    before = storage.held[DS_STORE_KEY];
    return reply(503, {error: {message: "Unavailable"}});
  };
  assert.equal(await dieselUpdate(worker(google, sheet, {storage})), "failed");
  assert.equal(before.running.phase, "writing");
  assert.equal(before.shown, null);
  const kept = storage.held[DS_STORE_KEY];
  assert.deepEqual(google.file(kept.id).tab, [HEADER, ...sheet.rows]);
  assert.equal(kept.shown, null);
  assert.equal(kept.outcome.ok, false);
  assert.equal(kept.outcome.status, 503);
  assert.equal(kept.running, undefined);
});

test("a write records what failed, for the card, and never leaves the lock", async () => {
  const google = new FakeGoogle();
  const sheet = sheetOf(rows(3));
  const seeded = async () => {
    const storage = memoryStorage();
    await dieselUpdate(worker(google, sheet, {storage}));
    return storage;
  };
  const cases = [
    [{token: ""}, {kind: "no-token", status: 401}],
    [{engineDown: true}, {kind: "engine-down"}],
    [{refuse: "the country code 'XK' has no ISO 3166 alpha-3 key."},
     {kind: "engine", message: "The engine answered 409: the country code 'XK' has no ISO 3166 alpha-3 key."}],
  ];
  for (const [over, expected] of cases) {
    const storage = await seeded();
    const changed = sheetOf(rows(4));
    assert.equal(await dieselUpdate(worker(google, changed, {storage, ...over})), "failed");
    const kept = storage.held[DS_STORE_KEY];
    assert.equal(kept.running, undefined);
    assert.equal(kept.outcome.ok, false);
    for (const [key, value] of Object.entries(expected)) assert.equal(kept.outcome[key], value);
    assert.equal(kept.digest, "d3", "a failed write keeps the last rows' digest");
  }
  const other = await seeded();
  google.email = "other@example.com";
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(4)), {storage: other})), "failed");
  assert.equal(other.held[DS_STORE_KEY].outcome.kind, "other-account");
  google.email = "";
});

test("a sheet in the trash or gone is the file's state, and Restore and Create answer it", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  const sheet = sheetOf(rows(3));
  await dieselUpdate(worker(google, sheet, {storage}));
  const id = storage.held[DS_STORE_KEY].id;
  google.file(id).trashed = true;
  assert.equal(await dieselUpdate(worker(google, sheet, {storage})), "failed");
  assert.deepEqual(storage.held[DS_STORE_KEY].file, {trashed: true});
  assert.equal(storage.held[DS_STORE_KEY].outcome.ok, true, "the last write's outcome stands");
  assert.deepEqual(await dieselMessage("restore", worker(google, sheet, {storage})),
                   {ok: true, done: "unchanged"});
  assert.equal(google.file(id).trashed, false);
  assert.equal(storage.held[DS_STORE_KEY].file, undefined);
  google.files.delete(id);
  assert.equal(await dieselUpdate(worker(google, sheet, {storage})), "failed");
  assert.deepEqual(storage.held[DS_STORE_KEY].file, {missing: true});
  assert.deepEqual(await dieselMessage("create", worker(google, sheet, {storage})),
                   {ok: true, done: "written"});
  const made = storage.held[DS_STORE_KEY];
  assert.notEqual(made.id, id);
  assert.equal(made.recreated, true);
  assert.equal(made.file, undefined);
});

test("a write already running is left alone, in the worker and in storage", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({[DS_STORE_KEY]: {id: "s1", running: {at: "2026-12-19T08:59:00.000Z"}}});
  const w = worker(google, sheetOf(rows(2)), {storage});
  assert.equal(await dieselUpdate(w), "busy");
  assert.deepEqual(w.asked, []);
  const free = memoryStorage();
  const both = await Promise.all([dieselUpdate(worker(google, sheetOf(rows(2)), {storage: free})),
                                  dieselUpdate(worker(google, sheetOf(rows(2)), {storage: free}))]);
  assert.deepEqual(both.sort(), ["busy", "written"]);
});

test("after every write the saved link is checked again", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  const sheet = sheetOf(rows(3));
  await dieselUpdate(worker(google, sheet, {storage}));
  const id = storage.held[DS_STORE_KEY].id;
  google.publish(LINK, id);
  storage.held[DS_LINK_KEY] = {url: LINK, sheetId: id, savedAt: "x", checkedAt: "x", result: "basic"};
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(5)), {storage})), "written");
  assert.equal(storage.held[EXCEL_KEYS.diesel].looks, 1);
  const check = storage.held[DS_CHECK_KEY];
  assert.equal(check.result, "behind", "Google has not republished the 5 rows yet");
  google.publish(LINK, id);
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(5)), {storage})), "unchanged");
  assert.equal(storage.held[DS_CHECK_KEY].result, "pass");
  assert.equal(storage.held[EXCEL_KEYS.diesel].wake, false);
  google.published.delete(LINK);
  const failed = worker(google, sheet, {storage, engineDown: true});
  assert.equal(await dieselUpdate(failed), "failed");
  assert.equal(storage.held[DS_CHECK_KEY].status, 404);
  assert.equal(storage.held[EXCEL_KEYS.diesel].wake, true);
  // A press starts the looks over, and the daily run goes on counting them.
  storage.held[EXCEL_KEYS.diesel].looks = 7;
  await dieselUpdate({...failed, automatic: true});
  assert.equal(storage.held[EXCEL_KEYS.diesel].looks, 8);
  await dieselUpdate(failed);
  assert.equal(storage.held[EXCEL_KEYS.diesel].looks, 1);
});

test("a refused version cell leaves a written tab intact through two more presses", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({[CONFIG_KEY]: {fileId: "config"}});
  await dieselUpdate(worker(google, sheetOf(rows(2)), {storage}));
  const {id} = storage.held[DS_STORE_KEY];
  storage.held[DS_LINK_KEY] = {url: LINK, sheetId: id, savedAt: "s"};
  const sheet = sheetOf(rows(3));
  const deps = worker(google, sheet, {storage});
  const fetchImpl = deps.fetchImpl;
  const config = [["SOURCE_URI", "VERSION_TAG"], [LINK, "old"]];
  const puts = [];
  deps.fetchImpl = async (url, init) => {
    if (url === LINK) google.publish(LINK, id);
    if (!url.includes("/spreadsheets/config/")) return fetchImpl(url, init);
    if (init.method === "PUT") {
      puts.push(decodeURIComponent(new URL(url).pathname));
      if (puts.length === 1) return reply(429, {error: {message: "Quota"}});
      config[1][1] = JSON.parse(init.body).values[0][0];
    }
    return reply(200, {values: config});
  };
  assert.equal(await dieselUpdate(deps), "written");
  assert.equal(storage.held[EXCEL_KEYS.diesel].fault.status, 429);
  assert.deepEqual(google.file(id).tab, [HEADER, ...sheet.rows]);
  google.log.length = 0;
  assert.equal(await dieselUpdate(deps), "unchanged");
  assert.equal(storage.held[EXCEL_KEYS.diesel].tag, config[1][1]);
  assert.equal(await dieselUpdate(deps), "unchanged");
  assert.deepEqual(puts, Array(2).fill("/v4/spreadsheets/config/values/'3.DataSource'!B2"));
  assert.ok(!google.log.some(call => call.startsWith("PUT")));
  assert.deepEqual(google.file(id).tab, [HEADER, ...sheet.rows]);
});

test("a failure right after Create keeps the made sheet, and the next press writes into it", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  // The tab's size is read right after the create: a 500 there is the first call that fails.
  google.fail = (method, path) => (method === "GET" && /^\/v4\/spreadsheets\/[^/:]+$/.test(path)
    ? reply(500, {error: {message: "Backend Error"}}) : null);
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(3)), {storage})), "failed");
  const kept = storage.held[DS_STORE_KEY];
  assert.ok(kept.id && google.files.has(kept.id), "the made sheet's id is kept");
  assert.equal(kept.running, undefined);
  assert.equal(kept.outcome.ok, false);
  google.fail = null;
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(3)), {storage})), "written");
  assert.deepEqual([...google.files.keys()], [kept.id], "no second sheet in Drive");
  assert.equal(google.file(kept.id).tab.length, 4);
});

test("Create after Google lost the sheet keeps the new one, even when its first piece fails", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  await dieselUpdate(worker(google, sheetOf(rows(3)), {storage}));
  const old = storage.held[DS_STORE_KEY].id;
  google.files.delete(old);
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(3)), {storage})), "failed");
  google.fail = (method) => (method === "PUT" ? reply(503, {error: {message: "unavailable"}}) : null);
  assert.equal((await dieselMessage("create", worker(google, sheetOf(rows(3)), {storage}))).done,
               "failed");
  const made = [...google.files.keys()];
  assert.equal(made.length, 1);
  assert.equal(storage.held[DS_STORE_KEY].id, made[0], "the stored id is the sheet Drive holds");
  assert.equal(storage.held[DS_STORE_KEY].digest, "", "so the next run writes the whole tab");
});

test("a daily check that finds the rows unchanged clears an earlier automatic failure", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({[DS_AUTO_KEY]: true});
  await dieselUpdate(worker(google, sheetOf(rows(3)), {storage}));
  assert.equal(await dieselAutomatic(worker(google, sheetOf(rows(3)), {storage, engineDown: true})),
               "failed");
  assert.equal(storage.held[DS_STORE_KEY].outcome.ok, false);
  assert.equal(await dieselAutomatic(worker(google, sheetOf(rows(3)), {storage})), "unchanged");
  const stored = await readDieselStored(storage);
  assert.deepEqual(stored.outcome, {at: stored.checkedAt, ok: true, automatic: true});
  const status = dieselStatus({account: "owner@example.com", stored, clock: (x) => x,
                               when: (x) => x});
  assert.equal(status.tone, "positive", `${status.title} / ${status.detail}`);
});

test("a press that fails while the daily check peeks keeps its failure", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({[DS_AUTO_KEY]: true});
  await dieselUpdate(worker(google, sheetOf(rows(3)), {storage}));
  // The daily check's peek is held, as a slow engine holds it.
  let release;
  const held = new Promise((resolve) => { release = resolve; });
  const daily = worker(google, sheetOf(rows(3)), {storage});
  const inner = daily.fetchImpl;
  daily.fetchImpl = async (url, init) => {
    if (url.endsWith("?peek=true")) await held;
    return inner(url, init);
  };
  const auto = dieselAutomatic(daily);
  await new Promise((resolve) => setTimeout(resolve, 10));
  // Meanwhile he presses Update, and Google refuses the file read.
  google.fail = (method, path) => (path.startsWith("/drive/")
    ? reply(429, {error: {message: "Quota", errors: [{reason: "rateLimitExceeded"}]}}) : null);
  const pressed = await dieselMessage("update", worker(google, sheetOf(rows(3)), {storage}));
  assert.equal(pressed.done, "failed");
  const failed = storage.held[DS_STORE_KEY].outcome;
  assert.equal(failed.ok, false);
  google.fail = null;
  release();
  assert.equal(await auto, "unchanged");
  assert.deepEqual(storage.held[DS_STORE_KEY].outcome, failed, "his press's failure stands");
});

test("the daily check: off, unchanged after a peek, written when the rows changed", async () => {
  const google = new FakeGoogle();
  for (const held of [{}, {[DS_AUTO_KEY]: true}, {[DS_STORE_KEY]: {id: "s1"}}]) {
    const w = worker(google, sheetOf(rows(2)), {storage: memoryStorage(held)});
    assert.equal(await dieselAutomatic(w), "off");
    assert.deepEqual(w.asked, []);
  }
  const storage = memoryStorage({[DS_AUTO_KEY]: true});
  await dieselUpdate(worker(google, sheetOf(rows(3)), {storage}));
  let w = worker(google, sheetOf(rows(3)), {storage});
  assert.equal(await dieselAutomatic(w), "unchanged");
  assert.deepEqual(w.asked, ["/api/diesel/sheet?peek=true"], "no rows asked for an unchanged sheet");
  w = worker(google, sheetOf(rows(6)), {storage});
  assert.equal(await dieselAutomatic(w), "written");
  assert.equal(storage.held[DS_STORE_KEY].outcome.automatic, true);
  assert.equal(google.file(storage.held[DS_STORE_KEY].id).tab.length, 7);
  w = worker(google, sheetOf(rows(6)), {storage, engineDown: true});
  assert.equal(await dieselAutomatic(w), "failed");
  const outcome = storage.held[DS_STORE_KEY].outcome;
  assert.equal(outcome.automatic, true);
  assert.equal(outcome.kind, "engine-down");
});

test("the daily check leaves a write another worker holds alone: no peek, no link check", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({
    [DS_AUTO_KEY]: true,
    [DS_STORE_KEY]: {id: "s1", digest: "d2", running: {phase: "writing", at: "2026-12-19T08:59:00.000Z"}},
    [DS_LINK_KEY]: {url: LINK, sheetId: "s1", savedAt: "x", checkedAt: "x", result: "pass"},
  });
  const w = worker(google, sheetOf(rows(2)), {storage});
  assert.equal(await dieselAutomatic(w), "busy");
  assert.deepEqual(w.asked, [], "the engine is not asked while another write holds the lock");
  assert.equal(storage.held[DS_CHECK_KEY], undefined, "the link is not checked mid-write");
  assert.equal(storage.held[DS_ENGINE_KEY], undefined);
});

test("the worker answers only its own messages, and says an unknown action", async () => {
  const listeners = {alarm: null, message: null};
  listenDiesel({onAlarm: {addListener: (f) => { listeners.alarm = f; }}},
               {onMessage: {addListener: (f) => { listeners.message = f; }}});
  assert.equal(listeners.message({type: "other"}, {}, () => assert.fail("answered")), false);
  assert.equal(listeners.alarm({name: "exchange-rate-sheet"}), undefined);
  assert.deepEqual(await dieselMessage("dance", {}), {ok: false, error: "No diesel sheet action dance."});
  assert.equal(DS_MESSAGE, "diesel-sheet");
});

// ---- guards from #2207's tests review ---------------------------------------------------

test("an answer whose summary lacks a field is refused at the parse", async () => {
  for (const field of ["countries", "rows", "newest_date"]) {
    const body = sheetOf(rows(2));
    delete body.summary[field];
    await assert.rejects(readDieselEngine({base: "http://e", fetchImpl: async () => reply(200, body)}),
                         new RegExp(`summary has no ${field}`));
  }
});

test("rows that fill the grid exactly grow it by one, for the header", async () => {
  const google = new FakeGoogle();
  // A new sheet's grid is 1000 rows: 1000 rows and the header need 1001.
  const {record} = await write(google, rows(1000));
  assert.equal(google.file(record.id).grid, 1001);
  assert.equal(google.file(record.id).tab.length, 1001);
  // And a daily write of one row more after a shrink to fit.
  const fitted = await write(google, rows(5));
  assert.equal(google.file(fitted.record.id).grid, 6);
  const {record: grown} = await write(google, rows(6), fitted.record);
  assert.deepEqual(google.file(grown.id).tab, [HEADER, ...rows(6)]);
});

test("the writer records the header a later link check is judged by", async () => {
  const google = new FakeGoogle();
  const {record} = await write(google, rows(3));
  assert.deepEqual(record.header, HEADER);
  const stale = {status: 200, header: HEADER.slice(0, 5)};
  assert.deepEqual(judgeDieselLink(stale, record), {result: "header"},
                   "a published tab with an older column set is the wrong header");
});

test("a first sheet is not marked recreated, so the card asks for no old link to be replaced", async () => {
  const google = new FakeGoogle();
  const {record} = await write(google, rows(2));
  assert.equal(record.recreated, false);
});

test("Save refuses a link it could not reach", async () => {
  const offline = async () => { throw new TypeError("network down"); };
  assert.deepEqual(await saveDieselLink(LINK, WRITTEN, {fetchImpl: offline}),
                   {refused: {result: "unreachable"}});
});

test("a link that answers another status or the wrong header needs attention", () => {
  for (const result of ["status", "header", "late"]) {
    assert.equal(dieselLinkNeedsAttention({id: "s1", link: {result}}), true, result);
  }
  for (const result of ["pass", "basic", "behind", "unreachable"]) {
    assert.equal(dieselLinkNeedsAttention({id: "s1", link: {result}}), false, result);
  }
});

test("a write that fails partway through leaves no lock, and the next press writes", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  await dieselUpdate(worker(google, sheetOf(rows(3)), {storage}));
  const saved = [];
  const spied = {...storage, set: async (patch) => {
    if (patch[DS_STORE_KEY]) saved.push(structuredClone(patch[DS_STORE_KEY]));
    await storage.set(patch);
  }};
  // The first piece's PUT is refused, after the writer stored its progress.
  google.fail = (method, path) => (method === "PUT" && path.includes("!A2")
    ? reply(429, {error: {message: "Quota", errors: [{reason: "rateLimitExceeded"}]}}) : null);
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(5)), {storage: spied})), "failed");
  assert.ok(saved.some((r) => r.running && r.running.phase === "writing"),
            "the failure came after the lock was stored");
  assert.equal(storage.held[DS_STORE_KEY].running, undefined);
  assert.equal(storage.held[DS_STORE_KEY].outcome.status, 429);
  assert.equal(storage.held[DS_STORE_KEY].shown, null);
  google.fail = null;
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(5)), {storage})), "written");
});

test("an update that finds the engine down records the engine as down, for the card", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage();
  await dieselUpdate(worker(google, sheetOf(rows(3)), {storage}));
  assert.equal(storage.held[DS_ENGINE_KEY].up, true);
  assert.equal(await dieselUpdate(worker(google, sheetOf(rows(3)), {storage, engineDown: true})),
               "failed");
  assert.equal(storage.held[DS_ENGINE_KEY].up, false);
  const status = dieselStatus({account: "owner@example.com", stored: await readDieselStored(storage),
                               clock: (x) => x, when: (x) => x});
  assert.equal(status.title, "The engine is not running");
});

test("a daily check that finds the rows unchanged checks the link and finds it behind", async () => {
  const google = new FakeGoogle();
  const storage = memoryStorage({[DS_AUTO_KEY]: true});
  await dieselUpdate(worker(google, sheetOf(rows(3)), {storage}));
  const {id, writtenAt} = storage.held[DS_STORE_KEY];
  // Google still serves two of the three rows written.
  google.published.set(LINK, [HEADER, ...rows(2)].map((r) => r.join("\t")).join("\n"));
  storage.held[DS_LINK_KEY] = {url: LINK, sheetId: id, savedAt: "x", checkedAt: "x", result: "basic"};
  const later = new Date(Date.parse(writtenAt) + 60 * 60_000).toISOString();
  const w = {...worker(google, sheetOf(rows(3)), {storage}), now: clock(later)};
  assert.equal(await dieselAutomatic(w), "unchanged");
  assert.deepEqual(w.asked, ["/api/diesel/sheet?peek=true"]);
  const check = storage.held[DS_CHECK_KEY];
  assert.equal(storage.held[EXCEL_KEYS.diesel].looks, 1);
  assert.ok(check, "the unchanged daily check checked the link");
  assert.equal(check.result, "behind");
  assert.equal(check.writtenAt, writtenAt);
});

test("the worker's daily alarm runs the daily check, and a card's message gets its answer", async () => {
  const listeners = {alarm: null, message: null};
  listenDiesel({onAlarm: {addListener: (f) => { listeners.alarm = f; }}},
               {onMessage: {addListener: (f) => { listeners.message = f; }}});
  // The listener runs the check with the worker's own chrome: a stored lock answers "busy"
  // before any request, so the answer proves the check read this storage.
  const before = globalThis.chrome;
  globalThis.chrome = {storage: {local: memoryStorage({
    [DS_AUTO_KEY]: true,
    [DS_STORE_KEY]: {id: "s1", running: {phase: "writing", at: new Date().toISOString()}},
  })}};
  try {
    assert.equal(await listeners.alarm({name: DS_ALARM}), "busy");
  } finally {
    globalThis.chrome = before;
  }
  let timer;
  const answered = new Promise((resolve, reject) => {
    timer = setTimeout(() => reject(new Error("the card was never answered")), 2000);
    assert.equal(listeners.message({type: DS_MESSAGE, action: "dance"}, {}, resolve), true,
                 "true keeps MV3's response channel open for the later answer");
  });
  try {
    assert.deepEqual(await answered, {ok: false, error: "No diesel sheet action dance."});
  } finally {
    clearTimeout(timer);
  }
});

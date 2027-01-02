// Google's two sheets and their independently published copies (#2264).
import { test } from "node:test";
import assert from "node:assert/strict";

import { CONFIG_KEY, configLink } from "../addinconfig.js";
import { DS_STORE_KEY } from "../dieselsheet.js";
import { EXCEL_ALARM, EXCEL_KEYS, EXCEL_MESSAGE } from "../excelline.js";
import { EXCEL_SHEETS, excelLook, excelWake, listenExcel } from "../exceltell.js";
import { STORE_KEY } from "../ratesheet.js";
import { sheetHash } from "../sheets.js";

const names = ["diesel", "rates"];
const urls = names.map((name) =>
  `https://docs.google.com/spreadsheets/d/e/2PACX-${name}/pub?output=tsv`);
const keys = {diesel: DS_STORE_KEY, rates: STORE_KEY};
const start = "2027-01-02T09:00:00.000Z";
const old = [["Key", "Value"], ["a", "1"], ["b", "2"]];
const rows = [["Key", "Value"], ["a", "3"], ["b", "4"]];

async function google(t, name = "diesel") {
  const held = {[CONFIG_KEY]: {fileId: "book", name: "Config", chosenAt: start}};
  const config = [["IS_ACTIVE", "SOURCE_URI", "VERSION_TAG"], ...urls.map(url => ["", url, "old"])];
  const g = {held, config, copy: structuredClone(config), minute: 0, reads: [], puts: [],
             tabs: {}, published: {}, created: [], cleared: [], writes: []};
  const {key, checkKey, linkKey} = EXCEL_SHEETS[name];
  const storage = {
    async get(keys) {
      const result = {};
      for (const k of Array.isArray(keys) ? keys : [keys]) {
        if (k in held) result[k] = structuredClone(held[k]);
      }
      return result;
    },
    async set(change) {
      g.writes.push(structuredClone(change));
      Object.assign(held, structuredClone(change));
      g.saved?.(change);
    },
  };
  const alarms = {
    async get(id) { assert.equal(id, EXCEL_ALARM); return g.alarm; },
    async create(id, info) { g.created.push([id, info]); g.alarm = info; },
    async clear(id) { g.cleared.push(id); g.alarm = undefined; },
  };
  const identity = {getAuthToken(options, done) {
    assert.equal(options.interactive, false);
    done("tok", ["userinfo.email", "userinfo.profile", "drive.file"]
      .map(scope => "https://www.googleapis.com/auth/" + scope));
  }};
  const now = () => new Date(Date.parse(start) + g.minute * 60_000).toISOString();
  const badWrites = [];
  // Sheets turns a rejected fetch into a network fault. Check forbidden writes outside it too.
  t.after(() => assert.deepEqual(badWrites, []));
  const fetchImpl = async (url, init) => {
    const tab = "https://sheets.googleapis.com/v4/spreadsheets/book/values/'3.DataSource'";
    const writing = init.method && init.method !== "GET";
    if (writing) {
      const row = config.findIndex(r => r[1] === g.lastLink);
      const body = JSON.parse(init.body);
      const tag = body.values?.[0]?.[0];
      if (init.method !== "PUT" || row < 1 || url !== tab + "!C" + (row + 1) + "?valueInputOption=RAW"
          || !tag || JSON.stringify(body) !== JSON.stringify({values: [[tag]]})) {
        badWrites.push({url, body});
        throw new Error("Wrong cell");
      }
      if (!g.putStatus && !g.notKept) {
        config[row][2] = tag;
        g.puts.push([row, tag]);
      }
    }
    if (url.startsWith(tab)) {
      const status = writing ? g.putStatus : g.status;
      if (status === "offline") throw new TypeError("offline");
      if (status) return Response.json({error: {status: g.reason}}, {status});
      return Response.json({values: config});
    }
    if (url.includes("/userinfo")) return Response.json({sub: "1", email: "a@example.com"});
    g.reads.push(url);
    if (url !== configLink()) g.lastLink = url;
    await g.reading?.();
    const cells = url === configLink() ? g.copy : g.published[url];
    if (cells === "offline") throw new TypeError("offline");
    if (typeof cells === "number") return new Response("", {status: cells});
    return new Response(cells.map(r => r.join("\t")).join("\n"));
  };
  for (const [i, sheet] of names.entries()) {
    g.tabs[sheet] = structuredClone(rows);
    held[keys[sheet]] = {id: sheet, header: rows[0], shown: {at: start, hash: await sheetHash(rows)}};
    held[EXCEL_SHEETS[sheet].linkKey] = {url: urls[i], sheetId: sheet, savedAt: start};
    g.published[urls[i]] = structuredClone(rows);
  }
  const deps = {storage, alarms, identity, runtime: {}, fetchImpl, now};
  return Object.assign(g, {deps, now, url: urls[names.indexOf(name)], sheet: held[keys[name]],
    linkKey, record: () => held[key], check: () => held[checkKey],
    look: options => excelLook(name, {...deps, ...options}), wake: () => excelWake(deps)});
}

for (const [index, name] of names.entries()) {
  test(name + " waits for the rows, then the tag, then checks once at ten minutes", async t => {
    const g = await google(t, name);
    const before = structuredClone(g.config);
    g.published[g.url] = old;
    await g.look({run: true});
    assert.deepEqual(g.record(), {sheetId: name, url: g.url, ...g.sheet.shown,
      stage: "sheet", looks: 1, fault: null, foundAt: start, tag: "", toldAt: "", wake: true});
    assert.deepEqual(g.check(), {url: g.url, sheetId: name, savedAt: start, checkedAt: start,
                                 result: "behind", writtenAt: start});
    assert.ok(g.writes.some(w => w[EXCEL_SHEETS[name].checkKey] && w[EXCEL_KEYS[name]]));
    assert.deepEqual(g.puts, []);
    g.minute = 5;
    g.published[g.url] = g.tabs[name];
    await g.wake();
    assert.equal(g.check().result, "pass");
    assert.equal(g.record().stage, "config");
    assert.equal(g.record().toldAt, g.now());
    assert.equal(g.record().tag, "2027-01-02 09:05");
    before[index + 1][2] = g.record().tag;
    assert.deepEqual(g.config, before);
    await g.wake();
    assert.equal(g.record().looks, 1);
    g.copy = structuredClone(g.config);
    await g.wake();
    assert.equal(g.record().stage, "after");
    const reads = g.reads.length;
    g.minute = 14;
    await g.wake();
    assert.equal(g.reads.length, reads);
    await g.look({pressed: true});
    assert.equal(g.record().stage, "after");
    g.minute = 15;
    await g.wake();
    assert.equal(g.record().stage, "done");
    assert.equal(g.record().wake, false);
    assert.equal(g.check().checkedAt, g.now());
    assert.deepEqual(g.created, [[EXCEL_ALARM, {delayInMinutes: 5, periodInMinutes: 5}]]);
    assert.deepEqual(g.cleared, [EXCEL_ALARM]);
    assert.equal(g.puts.length, 1);
  });
}

for (const fault of ["no-link", "no-config", "no-row", "two-rows", "row-off", "not-kept"]) {
  test(fault + " stops with the tell still owed", async t => {
    const g = await google(t);
    if (fault === "no-link") delete g.held[g.linkKey];
    if (fault === "no-config") delete g.held[CONFIG_KEY];
    if (fault === "no-row") g.config.splice(1, 1);
    if (fault === "two-rows") g.config.push(g.config[1]);
    if (fault === "row-off") g.config[1][0] = "FALSE";
    if (fault === "not-kept") g.notKept = true;
    const done = await g.look();
    if (fault === "no-link") assert.equal(done, fault);
    else assert.equal(g.check().result, "pass");
    assert.deepEqual(g.record().fault, {result: fault});
    assert.equal(g.record().foundAt, ["two-rows", "row-off", "not-kept"].includes(fault) ? start : "");
    assert.equal(g.record().stage, "sheet");
    assert.equal(g.record().looks, 0);
    assert.equal(g.record().wake, false);
    assert.deepEqual(g.puts, []);
  });
}

for (const [status, reason, found] of [[401, "authError", start], [404, "missing", ""],
  [403, "forbidden", ""], [403, "rateLimitExceeded", start], [429, "quota", start],
  ["offline", "", start]]) {
  test("row refusal " + status + " " + reason + " remembers the last sighting where possible", async t => {
    const g = await google(t);
    g.published[g.url] = old;
    await g.look();
    g.minute++;
    Object.assign(g, {status, reason});
    g.published[g.url] = rows;
    await g.wake();
    const {fault, foundAt, wake} = g.record();
    assert.equal(foundAt, found);
    assert.equal(fault.result, "refused");
    assert.ok(fault.message);
    if (status === "offline") assert.equal(fault.kind, "network");
    else assert.deepEqual([fault.status, fault.reason], [status, reason]);
    assert.equal(wake, false);
    assert.deepEqual(g.puts, []);
  });
}

test("a row fault is visible while the published sheet is still answering", async t => {
  const g = await google(t);
  delete g.held[CONFIG_KEY];
  g.published[g.url] = old;
  let during;
  g.reading = () => { during = g.record(); };
  await g.look();
  assert.deepEqual(during.fault, {result: "no-config"});
  assert.ok(during.wake && g.alarm);
  g.published[g.url] = rows;
  await g.wake();
  assert.equal(g.check().result, "pass");
  assert.equal(g.record().wake, false);
});

test("short, mixed and old copies cannot pay a tell", async t => {
  const g = await google(t);
  for (const copy of [rows.slice(0, 2), [rows[0], rows[1], old[2]], old]) {
    g.published[g.url] = copy;
    await g.look();
    assert.equal(g.check().result, "behind");
  }
  assert.deepEqual(g.puts, []);
});

test("a writer keeps its wake, a missing sheet or fingerprint gives it up", async t => {
  const g = await google(t);
  g.held[EXCEL_KEYS.diesel] = {wake: true};
  g.sheet.running = {at: start};
  assert.equal(await g.look(), "writing");
  assert.deepEqual(g.writes, []);
  delete g.sheet.running;
  for (const patch of [{id: ""}, {id: "diesel", shown: null}, {shown: undefined}]) {
    Object.assign(g.sheet, patch);
    g.held[EXCEL_KEYS.diesel] = {wake: true};
    assert.equal(await g.look(), "none");
    assert.deepEqual(g.record(), {wake: false});
  }
  assert.deepEqual(g.reads, []);
});

test("new writes keep counting old copies, a press starts over and a later run pays", async t => {
  const g = await google(t);
  g.published[g.url] = old;
  await g.look();
  for (let i = 1; i <= 12; i++) {
    g.minute += 60;
    g.sheet.shown.at = g.now();
    await g.look({run: true, pressed: i === 1});
    assert.equal(g.record().looks, i);
    assert.equal(g.record().wake, i < 12);
  }
  assert.equal(g.check().result, "late");
  assert.equal(g.record().fault.result, "sheet-late");
  assert.equal(g.alarm, undefined);
  g.published[g.url] = rows;
  await g.look({run: true});
  assert.equal(g.puts.length, 1);
});

for (const stage of ["sheet", "config"]) {
  for (const [copy, fault] of [["offline", {result: "refused", kind: "network"}],
    [404, {result: stage === "sheet" ? "link" : "config-late"}]]) {
    test(stage + " stops at twelve on " + copy, async t => {
      const g = await google(t);
      if (stage === "config") {
        await g.look();
        g.copy = copy;
      } else g.published[g.url] = copy;
      for (let i = 1; i <= 12; i++) {
        await g.look();
        assert.equal(g.record().wake, i < 12);
      }
      assert.deepEqual(g.record().fault, fault);
      assert.equal(g.record().stage, stage);
      assert.equal(g.alarm, undefined);
    });
  }
}

test("a press after config-late writes a new tag", async t => {
  const g = await google(t);
  await g.look();
  const first = g.record().tag;
  for (let i = 0; i < 12; i++) await g.wake();
  assert.equal(g.record().fault.result, "config-late");
  await g.look({pressed: true});
  assert.notEqual(g.record().tag, first);
  assert.equal(g.record().looks, 0);
  assert.equal(g.puts.length, 2);
});

for (const stage of ["after", "done"]) {
  test(stage + " notices a copy that went back, then tells again", async t => {
    const g = await google(t);
    await g.look();
    g.copy = structuredClone(g.config);
    await g.wake();
    g.minute = 10;
    if (stage === "done") {
      await g.wake();
      const reads = g.reads.length;
      await g.wake();
      await g.look();
      assert.equal(g.reads.length, reads);
      // A successful run in done cannot consume the next publication's twelve looks.
      for (let i = 0; i < 12; i++) await g.look({run: true});
    }
    g.published[g.url] = old;
    await g.look({run: stage === "done"});
    assert.equal(g.record().stage, "sheet");
    assert.equal(g.record().looks, 1);
    assert.equal(g.record().wake, true);
    g.published[g.url] = rows;
    await g.wake();
    assert.equal(g.puts.length, 2);
  });
}

test("an interrupted recheck in done leaves no alarm running forever", async t => {
  const g = await google(t);
  await g.look();
  g.copy = structuredClone(g.config);
  await g.wake();
  g.minute = 10;
  await g.wake();
  g.saved = () => { throw new Error("stopped"); };
  await assert.rejects(g.look({run: true}), /stopped/);
  assert.equal(g.record().wake, true);
  g.saved = null;
  const reads = g.reads.length;
  await g.wake();
  assert.equal(g.reads.length, reads);
  assert.equal(g.record().wake, false);
  assert.equal(g.alarm, undefined);
});

test("after gives up on an unreadable link at twelve", async t => {
  const g = await google(t);
  await g.look();
  g.copy = structuredClone(g.config);
  await g.wake();
  g.minute = 10;
  g.published[g.url] = 503;
  for (let i = 1; i <= 12; i++) {
    await g.wake();
    assert.equal(g.record().stage, i < 12 ? "after" : "done");
    assert.equal(g.record().wake, i < 12);
  }
});

test("another link and a price put back each need a new tell", async t => {
  const g = await google(t);
  await g.look();
  const next = g.url.replace("diesel", "next");
  g.held[g.linkKey].url = g.config[1][1] = next;
  g.published[next] = rows;
  await g.look({pressed: true});
  assert.equal(g.puts.length, 2);
  g.sheet.shown.hash = await sheetHash(old);
  await g.look({run: true});
  assert.equal(g.record().stage, "sheet");
  g.minute++;
  g.sheet.shown = {at: g.now(), hash: await sheetHash(rows)};
  await g.look({run: true});
  assert.equal(g.puts.length, 3);
  g.minute++;
  g.sheet.shown.at = g.now();
  await g.look({run: true});
  assert.equal(g.puts.length, 4);
});

for (const stop of ["wake", "found", "telling", "put"]) {
  test("a worker stopped at " + stop + " can finish from storage", async t => {
    const g = await google(t);
    g.saved = change => {
      const r = change[EXCEL_KEYS.diesel];
      if ((stop === "wake" && r.wake) || (stop === "found" && r.foundAt)
          || (stop === "telling" && r.stage === "telling")) throw new Error("stopped");
    };
    const set = g.deps.storage.set;
    g.deps.storage.set = change => {
      if (stop === "put" && g.puts.length) throw new Error("stopped");
      return set(change);
    };
    await assert.rejects(g.look(), /stopped/);
    assert.equal(g.record().wake, true);
    assert.equal(g.puts.length, Number(stop === "put"));
    if (stop === "put") assert.equal(g.record().stage, "telling");
    g.saved = null;
    g.deps.storage.set = set;
    await g.wake();
    g.copy = structuredClone(g.config);
    await g.wake();
    g.minute = 10;
    await g.wake();
    assert.equal(g.record().stage, "done");
    // A cell written and not recorded is written once more; an unwritten one is never "done".
    assert.equal(g.puts.length, stop === "put" ? 2 : 1);
    assert.equal(g.record().tag, g.config[1][2]);
  });
}

test("a sheet made again behind the same link is told from the start", async t => {
  const g = await google(t);
  await g.look();
  assert.equal(g.record().stage, "config");
  g.sheet.id = g.held[g.linkKey].sheetId = "again";
  await g.look();
  assert.equal(g.record().sheetId, "again");
  assert.equal(g.puts.length, 2);
});

test("a new write after a tell starts its own twelve looks", async t => {
  const g = await google(t);
  await g.look();
  for (let i = 0; i < 5; i++) await g.wake();
  assert.equal(g.record().looks, 5);
  g.minute++;
  g.sheet.shown.at = g.now();
  g.published[g.url] = old;
  await g.wake();
  assert.equal(g.record().stage, "sheet");
  assert.equal(g.record().looks, 1);
});

test("a published config sheet with no version column stops the looks with its cause", async t => {
  const g = await google(t);
  await g.look();
  g.copy = g.config.map(row => row.slice(0, 2));
  await g.wake();
  assert.equal(g.record().stage, "config");
  assert.equal(g.record().fault.kind, "shape");
  assert.match(g.record().fault.message, /VERSION_TAG/);
  assert.equal(g.record().wake, false);
  assert.equal(g.alarm, undefined);
});

test("a row taken out while the sheet was read is not remembered as found", async t => {
  const g = await google(t);
  g.reading = () => { g.config[1][1] = "elsewhere"; };
  await g.look();
  assert.equal(g.record().fault.result, "no-row");
  assert.equal(g.record().foundAt, "");
  assert.equal(g.record().wake, false);
  assert.deepEqual(g.puts, []);
});

test("an error of our own rejects, keeps the wake, and leaves the other sheet its look", async t => {
  const g = await google(t);
  for (const name of names) g.held[EXCEL_KEYS[name]] = {wake: true};
  const {get} = g.deps.storage;
  let bug = true;
  g.deps.storage.get = async asked => {
    if (bug && asked === CONFIG_KEY) { bug = false; throw new TypeError("our own bug"); }
    return get(asked);
  };
  await assert.rejects(g.wake(), /our own bug/);
  assert.equal(g.record().fault, null);
  assert.equal(g.record().wake, true);
  // The next look waits its turn, so the rates' row was written before this one's.
  await g.look();
  assert.deepEqual(g.puts.map(([row]) => row), [2, 1]);
});

test("an answer we cannot read is thrown, never called a refusal", async t => {
  const g = await google(t);
  const ask = g.deps.fetchImpl;
  g.deps.fetchImpl = (url, init) =>
    url.includes("/spreadsheets/book/")
      ? {ok: true, status: 200, json: async () => { throw new TypeError("our own bug"); }}
      : ask(url, init);
  await assert.rejects(g.look(), /our own bug/);
  assert.equal(g.record().fault, null);
  assert.equal(g.record().wake, true);
});

for (const change of ["lock", "hash", "at", "save", "url"]) {
  test("a change during the slow read drops the check and count for " + change, async t => {
    const g = await google(t);
    g.reading = () => {
      if (change === "lock") g.sheet.running = {at: start};
      if (change === "hash" || change === "at") g.sheet.shown[change] = "new";
      if (change === "save") g.held[g.linkKey].savedAt = "new";
      if (change === "url") g.held[g.linkKey].url = urls[1];
    };
    await g.look();
    assert.equal(g.check(), undefined);
    assert.equal(g.record().looks, 0);
    assert.equal(g.record().wake, true);
    assert.deepEqual(g.puts, []);
  });
}

test("two calls queue across sheets and a rejection releases the queue", async t => {
  const g = await google(t);
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  let begin;
  const started = new Promise(resolve => { begin = resolve; });
  g.reading = () => { begin(); return gate; };
  const first = g.look();
  await started;
  const second = excelLook("rates", g.deps);
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(g.held[EXCEL_KEYS.rates], undefined);
  g.saved = change => {
    if (change[EXCEL_SHEETS.diesel.checkKey]) throw new Error("lost worker");
  };
  release();
  await assert.rejects(first, /lost worker/);
  await second;
  assert.equal(g.record().wake, true);
  assert.equal(g.held[EXCEL_KEYS.rates].stage, "config");
});

for (const off of [false, true]) {
  test("one wake serves both rows even with the first switched off " + off, async t => {
    const g = await google(t);
    if (off) g.config[1][0] = "FALSE";
    for (const name of names) g.held[EXCEL_KEYS[name]] = {wake: true};
    await g.wake();
    assert.deepEqual(g.puts.map(([row]) => row), off ? [2] : [1, 2]);
    assert.equal(g.held[EXCEL_KEYS.rates].stage, "config");
    assert.equal(g.created.length, 1);
  });
}

test("a refused PUT leaves the rows and a repeated press pays only once", async t => {
  const g = await google(t);
  g.putStatus = 429;
  await g.look({run: true});
  assert.equal(g.record().fault.result, "refused");
  assert.equal(g.record().fault.status, 429);
  assert.equal(g.record().wake, false);
  assert.equal(g.record().stage, "sheet");
  assert.equal(g.record().foundAt, start);
  assert.deepEqual(g.puts, []);
  g.putStatus = null;
  await g.look({pressed: true});
  await g.look({pressed: true});
  assert.equal(g.puts.length, 1);
  assert.deepEqual(g.tabs.diesel, rows);
});

test("registration restores the alarm, filters storage changes and answers presses", async t => {
  const g = await google(t);
  const {alarms, identity, storage, runtime, fetchImpl} = g.deps;
  const events = {};
  alarms.onAlarm = {addListener(fn) { events.alarm = fn; }};
  runtime.onMessage = {addListener(fn) { events.message = fn; }};
  const area = {local: storage, onChanged: {addListener(fn) { events.change = fn; }}};
  globalThis.chrome = {identity, runtime, alarms, storage: area};
  t.after(() => { delete globalThis.chrome; });
  t.mock.method(globalThis, "fetch", fetchImpl);
  g.held[EXCEL_KEYS.diesel] = {wake: true};
  await listenExcel(alarms, runtime, area);
  assert.equal(g.created.length, 1);
  const book = g.held[CONFIG_KEY];
  await events.change({[g.linkKey]: {}}, "session");
  await events.change({[CONFIG_KEY]: {oldValue: book, newValue: {...book, name: "New"}}}, "local");
  await events.alarm({name: "other"});
  assert.deepEqual(g.reads, []);
  const send = (sheet, action = "pressed") => new Promise(resolve => {
    events.message({type: EXCEL_MESSAGE, action, sheet}, {}, resolve);
  });
  assert.equal(events.message({type: "other"}), false);
  assert.deepEqual(await send("diesel", "other"), {ok: false});
  assert.deepEqual(await send("toString"), {ok: false});
  g.status = 401;
  await events.alarm({name: EXCEL_ALARM});
  assert.equal(g.record().fault.status, 401);
  g.status = null;
  await events.change({[g.linkKey]: {newValue: g.held[g.linkKey]}}, "local");
  assert.equal(g.puts.length, 1);
  for (const oldValue of [{...book, fileId: "previous"}, {...book, chosenAt: "earlier"}]) {
    g.status = 429;
    g.minute++;
    for (const name of names) {
      g.held[keys[name]].shown.at = g.now();
      await excelLook(name, g.deps);
    }
    g.status = null;
    const count = g.puts.length;
    await events.change({[CONFIG_KEY]: {oldValue, newValue: book}}, "local");
    assert.equal(g.puts.length, count + 2);
  }
  const answer = await send("rates");
  assert.equal(answer.ok, true);
  assert.ok("done" in answer);
  // A press counts from the start, as no alarm does.
  g.held[EXCEL_KEYS.rates].looks = 7;
  await send("rates");
  assert.equal(g.held[EXCEL_KEYS.rates].looks, 1);
  g.saved = () => { throw new Error("stopped"); };
  assert.deepEqual(await send("diesel"), {ok: false, error: "stopped"});
});

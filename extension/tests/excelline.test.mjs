import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { CONFIG_TAB } from "../addinconfig.js";
import * as diesel from "../dieselsheet.js";
import * as rates from "../ratesheet.js";
import {
  EXCEL_AFTER_MINUTES, EXCEL_ALARM, EXCEL_KEYS, EXCEL_LOOK_LIMIT, EXCEL_LOOK_MINUTES,
  EXCEL_MESSAGE, excelLine,
} from "../excelline.js";

test("the two Excel records have their own keys beside the sheets and their checks", () => {
  assert.deepEqual(EXCEL_KEYS, {diesel: "dieselSheetExcel", rates: "exchangeRateSheetExcel"});
  const keys = Object.values(EXCEL_KEYS);
  assert.notEqual(keys[0], keys[1]);
  for (const value of [...Object.values(diesel), ...Object.values(rates)]) {
    assert.ok(!keys.includes(value));
  }
  assert.equal(EXCEL_ALARM, "excel-tell");
  assert.equal(EXCEL_MESSAGE, "excel-tell");
  assert.deepEqual([EXCEL_LOOK_MINUTES, EXCEL_LOOK_LIMIT, EXCEL_AFTER_MINUTES], [5, 12, 10]);
});

test("both Excel lines ship hidden, with no title or detail until storage answers", () => {
  const html = readFileSync(new URL("../app.html", import.meta.url), "utf8");
  for (const id of ["fx-sheet-excel", "ds-sheet-excel"]) {
    assert.equal(html.split('id="' + id + '"').length, 2, id);
    assert.ok(html.includes('<div id="' + id + '" class="finance-rate-state ' +
                            'finance-rate-state-stacked hidden"'));
    assert.ok(html.includes('<strong id="' + id + '-title"></strong>'));
    assert.ok(html.includes('<span id="' + id + '-detail"></span>'));
  }
});

const at = "2026-12-19T09:02:00Z";
const stored = {id: "ds1", account: "owner@example.com", shown: {at}, link: {url: "saved"}};
const done = {sheetId: stored.id, url: stored.link.url, at, stage: "done"};
const options = {when: iso => "time " + iso, now: Date.parse(at), rowKey: "SRC_Diesel",
                 linkSays: "Link checked today: its first row is wrong."};
const waiting = {tone: "loading", title: "Excel waits for Google",
                 detail: "Google has not republished this sheet yet. " +
                         "Checked every 5 minutes while Chrome is open"};

test("the sheet and its write come before any previous Excel result", () => {
  const running = {at};
  assert.equal(excelLine({running}, done, options), null);
  assert.deepEqual(excelLine({...stored, running, shown: null}, done, options), {
    tone: "neutral", title: "Excel waits for the sheet",
    detail: "It is told after the new rows are written",
  });
  assert.deepEqual(excelLine({...stored, shown: null, link: null}, done, options), {
    tone: "neutral", title: "Excel is not told about this update",
    detail: "The sheet may hold part of it until the next write finishes",
  });
  assert.equal(excelLine({id: "ds1"}, done, options), null);
  assert.deepEqual(excelLine({...stored, link: null}, undefined, options), {
    tone: "neutral", title: "Excel is not told yet", detail: "Save the link for the add-in below",
  });
});

test("missing progress or progress for another sheet, link or write waits for Google", () => {
  for (const record of [undefined, {...done, sheetId: "other"}, {...done, url: "old"},
                        {...done, at: "2026-12-18T09:02:00Z"}]) {
    assert.deepEqual(excelLine(stored, record, options), waiting);
  }
});

test("each stage says which copy is pending or when the rows were written", () => {
  assert.deepEqual(excelLine(stored, {...done, stage: "telling"}, options), {
    tone: "loading", title: "Telling Excel", detail: "Writing the add-in's config sheet",
  });
  assert.deepEqual(excelLine(stored, {...done, stage: "sheet"}, options), waiting);
  assert.deepEqual(excelLine(stored, {...done, stage: "config"}, options), {
    ...waiting, detail: "Google has not republished the add-in's config sheet yet. " +
                        "Checked every 5 minutes while Chrome is open",
  });
  for (const stage of ["after", "done"]) {
    assert.deepEqual(excelLine(stored, {...done, stage, fault: null}, options), {
      tone: "positive", title: "Excel can load this sheet",
      detail: "Rows written time " + at + ". Start Excel, or press Data in the add-in",
    });
  }
});

const republish = "Publish to web dialog, check that “Automatically republish when changes " +
                  "are made” is ticked, then press Update now";
const faults = [
  ["no-config", "neutral", "Excel is not told yet",
   "In Console, press Open the Console and choose the add-in's config sheet"],
  ["no-row", "error", "Excel is not told",
   "The add-in's config sheet does not have this link. In its " + CONFIG_TAB +
   " tab, paste it in the SRC_Diesel row, under SOURCE_URI, then press Update now"],
  ["two-rows", "error", "Excel is not told",
   "Two rows of the config sheet's " + CONFIG_TAB +
   " tab have this link. Keep one, then press Update now"],
  ["row-off", "error", "Excel does not load this sheet",
   "Its row in the config sheet is switched off. Set IS_ACTIVE to TRUE, then press Update now"],
  ["not-kept", "error", "Excel is not told",
   "The config sheet did not keep the change. Press Update now"],
  ["sheet-late", "error", "Excel is not told",
   "Google still shows the previous rows after 12 checks. In this sheet's " + republish],
  ["config-late", "error", "Excel is not told",
   "Google still shows the old config sheet after 12 checks. In the config sheet's " + republish],
  ["link", "error", "Excel is not told", options.linkSays],
];
for (const [result, tone, title, detail] of faults) {
  test("the fault takes precedence over the stage: " + result, () => {
    assert.deepEqual(excelLine(stored, {...done, fault: {result}}, options), {tone, title, detail});
  });
}

const again = ". Press Update now in a few minutes";
const signIn = ". Sign in again from the Account button, then press Update now";
const refusals = [
  [{kind: "network", status: 429}, "Could not reach Google. Press Update now"],
  [{status: 429, message: "Busy."}, "Google returned 429: Busy" + again],
  [{status: 403, reason: "rateLimitExceeded"}, "Google returned 403: rateLimitExceeded" + again],
  [{status: 401, reason: "RESOURCE_EXHAUSTED"}, "Google returned 401: RESOURCE_EXHAUSTED" + again],
  [{status: 401, message: "Expired."}, "Google returned 401: Expired" + signIn],
  [{status: 403, reason: "insufficientPermissions"},
   "Google returned 403: insufficientPermissions" + signIn],
  ...[403, 404].map(status => [{status},
    "Google returned " + status + " for the add-in's config sheet as owner@example.com. " +
    "Check the account, or choose the sheet again from Open the Console"]),
  [{status: 500, message: "<b>Error</b>."}, "<b>Error</b>. Press Update now"],
  [{message: "Try later"}, "Try later. Press Update now"],
];
for (const [answer, detail] of refusals) {
  test("refused: " + JSON.stringify(answer), () => {
    const fault = {result: "refused", ...answer};
    assert.deepEqual(excelLine(stored, {...done, fault}, options),
                     {tone: "error", title: "Excel is not told", detail});
  });
}

test("an unknown stage or fault cannot pass for success", () => {
  assert.throws(() => excelLine(stored, {...done, stage: "lost"}, options), /lost/);
  assert.throws(() => excelLine(stored, {...done, fault: {result: "bad"}}, options), /bad/);
});

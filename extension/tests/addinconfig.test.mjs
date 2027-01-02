// The add-in's config sheet, as the owner writes it and as Google publishes it (#2262).

import { test } from "node:test";
import assert from "node:assert/strict";

import { SHEET_GIDS } from "../addin-contract.js";
import * as config from "../addinconfig.js";
import { SheetsError } from "../sheets.js";

const BASE = "https://docs.google.com/spreadsheets/d/e/2PACX-source/pub";
const link = BASE + "?gid=0&single=true&output=tsv";
const other = BASE + "?gid=1&output=tsv";
const header = ["IS_ACTIVE", "SOURCE_URI", "VERSION_TAG"];
const now = () => "2027-01-02T14:05:59.000Z";
const tag = "2027-01-02 14:05";
const options = {fileId: "config", link, now};

test("configLink publishes the Console's source tab by its contract gid", () => {
  assert.equal(config.CONFIG_KEY, "scrapexConfigWorkbook");
  assert.equal(config.CONFIG_TAB, "3.DataSource");
  assert.equal(config.configLink(), config.CONFIG_PUBLISHED + "?gid=" +
               SHEET_GIDS[config.CONFIG_TAB] + "&single=true&output=tsv");
});

test("sameLink compares the published path and gid, including a missing gid", () => {
  assert.ok(config.sameLink(link, "  " + BASE + "?output=tsv&gid=0\n"));
  assert.ok(config.sameLink(link, BASE + "?output=tsv&single=false&gid=0"));
  assert.ok(!config.sameLink(link, other));
  assert.ok(!config.sameLink(link, link.replace("source", "another")));
  const noGid = BASE + "?output=tsv";
  assert.ok(config.sameLink(noGid, noGid + "&single=true"));
  assert.ok(!config.sameLink(link, noGid));
  assert.ok(!config.sameLink(noGid, noGid + "&gid="));
  for (const bad of ["", link.replace("/pub?", "/edit?")]) {
    assert.ok(!config.sameLink(bad, bad));
    assert.ok(!config.sameLink(link, bad));
  }
});

test("findLinkRow follows column names and counts blank sheet rows above the match", () => {
  const rows = [["VERSION_TAG", "IS_ACTIVE", "SOURCE_URI"], ["old", "", other], [],
                ["<tag>", "TRUE", BASE + "?output=tsv&gid=0"]];
  assert.deepEqual(config.findLinkRow(rows, link),
                   {result: "found", row: 4, tag: "<tag>", column: "A"});
});

test("findLinkRow keeps a blank switch on and pads an empty tag", () => {
  assert.deepEqual(config.findLinkRow([header, ["", link]], link),
                   {result: "found", row: 2, tag: "", column: "C"});
});

test("findLinkRow counts switched-off matches before deciding whether to write", () => {
  assert.deepEqual(config.findLinkRow([header, ["", other]], link), {result: "no-row"});
  assert.deepEqual(config.findLinkRow([header, ["FALSE", link]], link), {result: "row-off"});
  assert.deepEqual(config.findLinkRow([header, ["FALSE", link], ["", link]], link),
                   {result: "two-rows"});
});

test("findLinkRow needs SOURCE_URI, then a VERSION_TAG column through Z", () => {
  assert.deepEqual(config.findLinkRow([["KEY"], [link]], link), {result: "no-row"});
  const throughY = ["SOURCE_URI", ...Array(24).fill("")];
  assert.deepEqual(config.findLinkRow([[...throughY, "VERSION_TAG"], [link]], link),
                   {result: "found", row: 2, tag: "", column: "Z"});
  for (const names of [["SOURCE_URI"], [...throughY, "", "VERSION_TAG"]]) {
    assert.throws(() => config.findLinkRow([names], link), {
      name: "SheetsError", kind: "shape",
      message: "The add-in's config sheet has no VERSION_TAG column.",
    });
  }
});

function google(...answers) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({url, method: init.method || "GET", body: init.body && JSON.parse(init.body)});
    const answer = answers.shift();
    return Array.isArray(answer) ? Response.json({values: [header, ...answer]}) : answer;
  };
  fetchImpl.calls = calls;
  return fetchImpl;
}

test("lookUpRow reads the source tab of the chosen file", async () => {
  const fetchImpl = google([["", link, "old"]]);
  assert.deepEqual(await config.lookUpRow("tok", {...options, fetchImpl}),
                   {result: "found", row: 2, tag: "old", column: "C"});
  assert.equal(fetchImpl.calls[0].url.split("?")[0],
               "https://sheets.googleapis.com/v4/spreadsheets/config/values/'3.DataSource'");
});

test("tellAddIn writes just the version cell and verifies it by link", async () => {
  const fetchImpl = google([[], ["", link, "old"]], Response.json({}), [[], ["", link, tag]]);
  assert.deepEqual(await config.tellAddIn("tok", {...options, fetchImpl}),
                   {result: "told", tag, row: 3});
  assert.deepEqual(fetchImpl.calls.map((call) => call.method), ["GET", "PUT", "GET"]);
  assert.deepEqual(fetchImpl.calls[1], {
    method: "PUT", body: {values: [[tag]]},
    url: "https://sheets.googleapis.com/v4/spreadsheets/config/values/'3.DataSource'!C3" +
         "?valueInputOption=RAW",
  });
});

test("tellAddIn advances a repeated UTC minute, including across New Year", async () => {
  for (const [instant, old, next] of [
    [now(), tag, "2027-01-02 14:06"],
    ["2026-12-31T23:59:30.000Z", "2026-12-31 23:59", "2027-01-01 00:00"],
  ]) {
    const fetchImpl = google([["", link, old]], Response.json({}), [["", link, next]]);
    assert.deepEqual(await config.tellAddIn("tok", {...options, now: () => instant, fetchImpl}),
                     {result: "told", tag: next, row: 2});
    assert.deepEqual(fetchImpl.calls[1].body, {values: [[next]]});
  }
});

test("no tell writes a tag at or before the one the cell holds", async () => {
  for (const [held, next] of [
    ["2027-01-02 14:04", tag], ["2027-01-02 14:06", "2027-01-02 14:07"],
    ["2027-01-02 17:05", "2027-01-02 17:06"],
    // Not ours, or no real instant: replaced by now.
    ["", tag], ["v9", tag], ["2027-01-02", tag], ["2027-01-02 17:05:00", tag],
    ["on 2027-01-02 17:05", tag], ["2099-13-40 25:61", tag],
  ]) {
    const fetchImpl = google([["", link, held]], Response.json({}), [["", link, next]]);
    assert.deepEqual(await config.tellAddIn("tok", {...options, fetchImpl}),
                     {result: "told", tag: next, row: 2}, held);
  }
});

test("three tells in one minute write three tags, each later than the last", async () => {
  let held = "old";
  for (const next of [tag, "2027-01-02 14:06", "2027-01-02 14:07"]) {
    const fetchImpl = google([["", link, held]], Response.json({}), [["", link, next]]);
    await config.tellAddIn("tok", {...options, fetchImpl});
    held = fetchImpl.calls[1].body.values[0][0];
    assert.equal(held, next);
  }
});

test("tellAddIn sends no PUT for a missing, ambiguous or switched-off row", async () => {
  for (const [result, rows] of [
    ["no-row", [["", other]]], ["two-rows", [["", link], ["FALSE", link]]],
    ["row-off", [["FALSE", link]]],
  ]) {
    const fetchImpl = google(rows);
    assert.deepEqual(await config.tellAddIn("tok", {...options, fetchImpl}), {result});
    assert.deepEqual(fetchImpl.calls.map((call) => call.method), ["GET"]);
  }
});

test("tellAddIn reports not-kept if the value changed back or belongs to another link", async () => {
  for (const after of [[["", link, "old"]], [["", other, tag], ["", link, "old"]], []]) {
    const fetchImpl = google([["", link]], Response.json({}), after);
    assert.deepEqual(await config.tellAddIn("tok", {...options, fetchImpl}), {result: "not-kept"});
  }
});

test("tellAddIn passes on Google's status and reason from either read or the PUT", async () => {
  const rows = [["", link]];
  for (const [before, status, reason] of [
    [[], 404, "notFound"], [[rows], 429, "rateLimitExceeded"],
    [[rows, Response.json({})], 403, "insufficientPermissions"],
  ]) {
    const error = Response.json({error: {errors: [{reason}]}}, {status});
    const fetchImpl = google(...before, error);
    await assert.rejects(config.tellAddIn("tok", {...options, fetchImpl}),
                         (e) => e instanceof SheetsError && e.status === status && e.reason === reason);
  }
});

test("publishedTag reads the public config without cookies, even for a switched-off row", async () => {
  for (const active of ["TRUE", "FALSE"]) {
    const seen = [];
    const fetchImpl = async (url, init) => {
      seen.push([url, init.credentials]);
      return new Response(header.join("\t") + "\n" + [active, link, tag].join("\t"));
    };
    assert.deepEqual(await config.publishedTag(link, {fetchImpl}), {result: "read", tag});
    assert.deepEqual(seen, [[config.configLink(), "omit"]]);
  }
});

test("publishedTag requires exactly one match", async () => {
  for (const rows of ["\t" + other, "\t" + link + "\nFALSE\t" + link]) {
    const fetchImpl = async () => new Response(header.join("\t") + "\n" + rows);
    assert.deepEqual(await config.publishedTag(link, {fetchImpl}), {result: "no-row"});
  }
});

test("publishedTag distinguishes a refusal from an unreachable publication", async () => {
  const refused = async () => new Response("", {status: 401});
  const offline = async () => { throw new TypeError("offline"); };
  assert.deepEqual(await config.publishedTag(link, {fetchImpl: refused}),
                   {result: "status", status: 401});
  assert.deepEqual(await config.publishedTag(link, {fetchImpl: offline}), {result: "unreachable"});
});

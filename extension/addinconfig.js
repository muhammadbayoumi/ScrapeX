// The add-in's config sheet, as the panel reaches it (#2200): the one writer of a source's
// VERSION_TAG, and the reader of what Google publishes of it.

import { BOOLEAN_DEFAULTS, readBoolean, SHEET_GIDS } from "./addin-contract.js";
import { parsePublishLink, readPublishedCells } from "./ratesheet.js";
import { putCell, readTab, SheetsError } from "./sheets.js";
import { parseWorkbook } from "./workbook.js";

//: Where the chosen workbook is remembered. storage.local, not session: this is
//: a decision about which file the add-in reads, not a passing choice, and
//: making the owner find it again every morning would be its own defect.
export const CONFIG_KEY = "scrapexConfigWorkbook";
export const CONFIG_TAB = "3.DataSource";

/** The published copy of the config sheet, the one the add-in reads: `bases.googleSheetPub` in
 * the add-in's own `Core/endpoints.json`. Public there, and a published link opens no edit. */
export const CONFIG_PUBLISHED =
  "https://docs.google.com/spreadsheets/d/e/2PACX-1vTg9_7sw453ZaaHA-56WxQKIXwmpOkryauPiz9dUK688dXhXIXskHzsadUoCy86kkikrFPdwybHYNf0/pub";

export function configLink() {
  return `${CONFIG_PUBLISHED}?gid=${SHEET_GIDS[CONFIG_TAB]}&single=true&output=tsv`;
}

/** A missing gid matches only another missing gid, even when the first tab's gid is 0. */
export function sameLink(a, b) {
  try {
    const left = new URL(parsePublishLink(a));
    const right = new URL(parsePublishLink(b));
    return left.pathname === right.pathname
      && left.searchParams.get("gid") === right.searchParams.get("gid");
  } catch (error) {
    if (error instanceof SheetsError && error.kind === "shape") return false;
    throw error;
  }
}

/** A switched-off row still makes the link ambiguous, and its published tag is readable. */
export function findLinkRow(rows, link, {includeOff = false} = {}) {
  const workbook = parseWorkbook([{range: CONFIG_TAB, values: rows}]);
  const sheet = workbook.sheets[CONFIG_TAB];
  if (!sheet.header.includes("SOURCE_URI")) return {result: "no-row"};
  const index = sheet.header.indexOf("VERSION_TAG");
  if (index < 0 || index > 25) {
    throw new SheetsError("The add-in's config sheet has no VERSION_TAG column.", null, "shape");
  }
  const matches = sheet.rows.filter((row) => sameLink(row.SOURCE_URI, link));
  if (!matches.length) return {result: "no-row"};
  if (matches.length > 1) return {result: "two-rows"};
  const [source] = matches;
  if (!includeOff && !readBoolean(source.IS_ACTIVE, BOOLEAN_DEFAULTS[CONFIG_TAB].IS_ACTIVE)) {
    return {result: "row-off"};
  }
  return {result: "found", row: source._row, tag: source.VERSION_TAG,
          column: String.fromCharCode("A".charCodeAt(0) + index)};
}

export async function lookUpRow(token, {fileId, link, fetchImpl = fetch}) {
  const rows = await readTab(token, fileId, {tab: CONFIG_TAB, fetchImpl});
  return findLinkRow(rows, link);
}

const utcMinute = (date) => date.toISOString().slice(0, 16).replace("T", " ");

/** Now, or a minute past a tag of ours that now has not passed. Excel compares tags for
 * equality only, so one that went back could be the one it has already loaded. */
function nextTag(held, now) {
  const last = /^\d{4}-\d\d-\d\d \d\d:\d\d$/.test(held)
    ? Date.parse(held.replace(" ", "T") + "Z") : NaN;
  return utcMinute(new Date(last + 60_000 > now ? last + 60_000 : now));
}

export async function tellAddIn(token, {
  fileId, link, now = () => new Date().toISOString(), fetchImpl = fetch,
}) {
  const before = await lookUpRow(token, {fileId, link, fetchImpl});
  if (before.result !== "found") return before;

  const tag = nextTag(before.tag, Date.parse(now()));
  await putCell(token, fileId, {
    tab: CONFIG_TAB, cell: `${before.column}${before.row}`, value: tag, fetchImpl,
  });

  // The owner can move rows between reads. The tag must belong to this link.
  const after = await lookUpRow(token, {fileId, link, fetchImpl});
  if (after.result !== "found" || after.tag !== tag) return {result: "not-kept"};
  return {result: "told", tag, row: after.row};
}

export async function publishedTag(link, {fetchImpl = fetch} = {}) {
  const read = await readPublishedCells(configLink(), {fetchImpl});
  if (read.unreachable) return {result: "unreachable"};
  if (read.status !== 200) return {result: "status", status: read.status};
  const match = findLinkRow(read.cells, link, {includeOff: true});
  if (match.result !== "found") return {result: "no-row"};
  return {result: "read", tag: match.tag};
}

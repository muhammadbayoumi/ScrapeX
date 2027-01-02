// Spreadsheets in the owner's Drive — made, found, filled, and linked.
//
// THE OWNER'S RULING, 2026-08-11: the engine fetches and saves locally, and the
// extension owns every Google operation. This is the second half of that (the
// first is drive.js), and it is what replaces scrapex/gdrive.py.
//
// THE SCOPE DID NOT HAVE TO GROW, AND THAT IS THE POINT. gdrive.py asked for
//
//     https://www.googleapis.com/auth/drive.file        non-sensitive
//     https://www.googleapis.com/auth/spreadsheets      SENSITIVE
//
// while its own docstring, two lines above the list, claimed the choice "keeps
// the app out of Google's sensitive-scope verification". Google's Sheets API
// documentation lists drive.file among the scopes it accepts, and names it the
// recommended one; `spreadsheets` is the sensitive alternative and `drive` /
// `drive.readonly` are restricted. Everything gdrive.py touched was a file it
// had created itself — `files().create`, and a workbook identified by NAME
// rather than by a pasted id — so drive.file covered all of it and the
// sensitive scope bought nothing.
//
// It is gone with that module, and the panel's three scopes are unchanged.
//
// WHAT drive.file REACHES, exactly: files this app created, and files the owner
// hands it through the Google Picker. Not the rest of their Drive. That is a
// limit Google enforces rather than a promise this code keeps, which is why the
// privacy policy states it in those words.

const DRIVE_FILES = "https://www.googleapis.com/drive/v3/files";
const SHEETS = "https://sheets.googleapis.com/v4/spreadsheets";

const SHEET_FOLDER_MIME = "application/vnd.google-apps.folder";
export const SHEET_MIME = "application/vnd.google-apps.spreadsheet";

// The cap gdrive.py carried, kept for the reason it carried it: a runaway export
// must never try to push millions of cells at a service that charges the owner
// in quota for the attempt.
export const MAX_EXPORT_ROWS = 40_000;

//: Where spreadsheets go, and what the default one is called. These are the
//: names gdrive.py used (`google_folder`, `google_workbook`), kept so an owner
//: who already has that folder keeps using it rather than acquiring a second.
//:
//: DELIBERATELY NOT drive.js's FOLDER_NAME. That one holds backup archives —
//: opaque .zip files under a retention rule that deletes all but the newest
//: three. A spreadsheet the owner opens and edits must not live somewhere a
//: prune runs.
export const SHEET_FOLDER = "ScrapeX";
export const DEFAULT_WORKBOOK = "ScrapeX Data";

export class SheetsError extends Error {
  constructor(message, status = null, kind = "sheets", reason = "") {
    super(message);
    this.name = "SheetsError";
    this.status = status;
    this.kind = kind;
    // Google's own word for the refusal (`rateLimitExceeded`, `insufficientPermissions`,
    // `PERMISSION_DENIED`), "" when it gave none. The exchange-rate sheet card names it
    // and picks its next step from it (#2186).
    this.reason = reason;
  }
}

function sheetsHeaders(token, extra = {}) {
  if (!token) {
    throw new SheetsError(
      "No Google account is connected. Sign in from the panel first.",
      null, "no-token");
  }
  return {Authorization: `Bearer ${token}`, ...extra};
}

async function refuse(response, doing) {
  let detail = "";
  let reason = "";
  try {
    const body = await response.json();
    const error = (body && body.error) || {};
    detail = error.message || "";
    reason = (Array.isArray(error.errors) && error.errors[0] && error.errors[0].reason)
      || error.status || "";
  } catch (_) {
    try { detail = (await response.text()).slice(0, 200); } catch (_) { /* nothing */ }
  }
  const tail = detail ? ` — ${detail}` : "";

  // A DISABLED API IS A 403, AND IT IS NOT A PERMISSION PROBLEM.
  //
  // Found by the owner on 2026-08-12, creating his first spreadsheet: Google
  // answered 403 with "Google Drive API has not been used in project ... before
  // or it is disabled", and this function told him ScrapeX could only open
  // files it created — the drive.file explanation, which is true in general and
  // had nothing to do with what had just happened. He was sent to think about
  // permissions while the fix was one click in a console.
  //
  // Blaming a component that is working sends the owner to fix the wrong thing;
  // transport.js learned that and wrote it down, and this is the same lesson
  // arriving through a different door. The console URL is Google's own and
  // carries the project number, so it is repeated rather than summarised.
  if (/has not been used in project|SERVICE_DISABLED|accessNotConfigured/i.test(detail)) {
    return new SheetsError(
      "This Google project has not switched on the API ScrapeX needs. Open the " +
      "link Google gives below, press Enable, wait a minute, and try again — " +
      "nothing is wrong with your account or your files." + tail,
      403, "api-disabled", reason);
  }

  if (response.status === 401) {
    return new SheetsError(
      `Google refused the token while ${doing}. Sign in again from the panel.${tail}`,
      401, "unauthorized", reason);
  }
  if (response.status === 403) {
    // The one worth naming apart. drive.file cannot open a spreadsheet this app
    // did not create and the owner did not hand over, and 403 is how Google
    // says so. "Permission denied" would send the owner to check their account,
    // which is not where the problem is.
    return new SheetsError(
      `Google refused access while ${doing}. ScrapeX can only open ` +
      "spreadsheets it created itself, or ones you choose for it — not the " +
      `rest of your Drive.${tail}`, 403, "not-ours", reason);
  }
  return new SheetsError(`Google returned ${response.status} while ${doing}.${tail}`,
                         response.status, response.status === 404 ? "missing" : "sheets",
                         reason);
}

async function ask(fetchImpl, url, init, doing) {
  let response;
  try {
    response = await fetchImpl(url, init);
  } catch (_) {
    throw new SheetsError(`Could not reach Google while ${doing}.`, null, "network");
  }
  if (!response.ok) throw await refuse(response, doing);
  return response;
}

/**
 * Escape a name for a Drive query string.
 *
 * Backslash first, then the quote — the other order double-escapes every
 * backslash it just wrote. Carried across from gdrive.py's `_q_escape`, which
 * had it right; a workbook called `O'Brien's` is not a rare name and an
 * unescaped one turns a search into a syntax error the owner cannot read.
 */
function escapeQuery(value) {
  return String(value).replace(/\\/g, "\\\\").replace(/'/g, "\\'");
}

async function findByName(token, {name, mime, parent = null, fetchImpl}) {
  let query = `name = '${escapeQuery(name)}' and mimeType = '${mime}' ` +
              "and trashed = false";
  if (parent) query += ` and '${parent}' in parents`;

  const found = await (await ask(
    fetchImpl, `${DRIVE_FILES}?${new URLSearchParams({
      q: query, spaces: "drive", fields: "files(id,name)",
    })}`,
    {headers: sheetsHeaders(token)}, `looking for ${name}`)).json();

  const files = found.files || [];
  return files.length ? files[0].id : null;
}

/** The folder, made once and found thereafter. */
export async function ensureFolder(token, name, {
  parent = null, fetchImpl = fetch,
} = {}) {
  const found = await findByName(token, {name, mime: SHEET_FOLDER_MIME, parent, fetchImpl});
  if (found) return found;

  const body = {name, mimeType: SHEET_FOLDER_MIME};
  if (parent) body.parents = [parent];
  const made = await (await ask(
    fetchImpl, `${DRIVE_FILES}?${new URLSearchParams({fields: "id"})}`,
    {
      method: "POST",
      headers: sheetsHeaders(token, {"Content-Type": "application/json"}),
      body: JSON.stringify(body),
    },
    `creating the folder ${name}`)).json();
  return made.id;
}

/**
 * The spreadsheet, made once and found thereafter — and its link.
 *
 * `webViewLink` is asked for from Drive rather than assembled from the id. The
 * Python module built the URL by hand from a template, which is correct today
 * and is a guess about a URL shape ScrapeX does not own. Asking costs nothing:
 * it is a field on a response already being read.
 */
export async function ensureSpreadsheet(token, name, {
  folder = null, fetchImpl = fetch,
} = {}) {
  const existing = await findByName(
    token, {name, mime: SHEET_MIME, parent: folder, fetchImpl});

  if (existing) {
    const known = await (await ask(
      fetchImpl,
      `${DRIVE_FILES}/${encodeURIComponent(existing)}?${new URLSearchParams({
        fields: "id,name,webViewLink",
      })}`,
      {headers: sheetsHeaders(token)}, `reading the link for ${name}`)).json();
    return {id: known.id, name: known.name, url: known.webViewLink, created: false};
  }

  const body = {name, mimeType: SHEET_MIME};
  if (folder) body.parents = [folder];
  const made = await (await ask(
    fetchImpl,
    `${DRIVE_FILES}?${new URLSearchParams({fields: "id,name,webViewLink"})}`,
    {
      method: "POST",
      headers: sheetsHeaders(token, {"Content-Type": "application/json"}),
      body: JSON.stringify(body),
    },
    `creating the spreadsheet ${name}`)).json();
  return {id: made.id, name: made.name, url: made.webViewLink, created: true};
}

/** The tabs a spreadsheet already has. */
export async function tabsOf(token, spreadsheetId, {fetchImpl = fetch} = {}) {
  const meta = await (await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}?${new URLSearchParams({
      fields: "sheets(properties(title))",
    })}`,
    {headers: sheetsHeaders(token)}, "reading the spreadsheet's tabs")).json();
  return (meta.sheets || []).map((s) => s.properties.title);
}

async function ensureTab(token, spreadsheetId, tab, {fetchImpl}) {
  if ((await tabsOf(token, spreadsheetId, {fetchImpl})).includes(tab)) return;
  await ask(
    fetchImpl, `${SHEETS}/${encodeURIComponent(spreadsheetId)}:batchUpdate`,
    {
      method: "POST",
      headers: sheetsHeaders(token, {"Content-Type": "application/json"}),
      body: JSON.stringify({
        requests: [{addSheet: {properties: {title: tab}}}],
      }),
    },
    `adding the tab ${tab}`);
}

/**
 * Replace one tab's contents with a header and rows.
 *
 * CLEARED FIRST, THEN WRITTEN, and the order is not cosmetic: an update alone
 * overwrites only the cells it covers, so a run that produces fewer rows than
 * the last one leaves the tail of the previous export in place. The owner would
 * be reading a table whose bottom half is last week's prices with nothing
 * saying so.
 *
 * RAW, not USER_ENTERED. A price of "1-2" or a code beginning with "=" must
 * arrive as the text it is; letting Sheets interpret it turns a product code
 * into a formula error and a date-shaped string into a date.
 */
export async function writeTab(token, spreadsheetId, {
  tab, header, rows, fetchImpl = fetch,
} = {}) {
  if (rows.length > MAX_EXPORT_ROWS) {
    throw new SheetsError(
      `${rows.length} rows is more than the ${MAX_EXPORT_ROWS} this export ` +
      "allows. Narrow the selection and try again; nothing was written.",
      null, "too-many-rows");
  }

  await ensureTab(token, spreadsheetId, tab, {fetchImpl});

  await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values/` +
    `${encodeURIComponent(`'${tab}'`)}:clear`,
    {
      method: "POST",
      headers: sheetsHeaders(token, {"Content-Type": "application/json"}),
      body: "{}",
    },
    `clearing the tab ${tab}`);

  await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values/` +
    `${encodeURIComponent(`'${tab}'!A1`)}?${new URLSearchParams({
      valueInputOption: "RAW",
    })}`,
    {
      method: "PUT",
      headers: sheetsHeaders(token, {"Content-Type": "application/json"}),
      body: JSON.stringify({values: [header, ...rows]}),
    },
    `writing the tab ${tab}`);

  return {tab, rows: rows.length};
}

/**
 * A spreadsheet the owner chose rather than one ScrapeX made.
 *
 * WHY THIS TAKES AN ID AND DOES NOT PICK. Google Picker is the only thing that
 * can widen drive.file to a file the owner already had, and it cannot run in
 * this panel: it needs `https://apis.google.com/js/api.js`, and Manifest V3
 * forbids an extension executing code fetched from a server. The Picker
 * therefore has to run on an ordinary web origin and hand the chosen id back.
 *
 * So this function is the half that CAN live here: given an id the owner's
 * choice has already unlocked, it confirms the file is reachable and is
 * actually a spreadsheet, and returns its name and link. If the id was never
 * picked, Google answers 403 and `refuse` above says why in the owner's terms
 * rather than as a permission error they cannot act on.
 */
export async function openChosen(token, spreadsheetId, {fetchImpl = fetch} = {}) {
  const known = await (await ask(
    fetchImpl,
    `${DRIVE_FILES}/${encodeURIComponent(spreadsheetId)}?${new URLSearchParams({
      fields: "id,name,mimeType,webViewLink",
    })}`,
    {headers: sheetsHeaders(token)}, "opening the spreadsheet you chose")).json();

  if (known.mimeType !== SHEET_MIME) {
    throw new SheetsError(
      `"${known.name}" is not a spreadsheet, so ScrapeX cannot write rows into ` +
      "it. Choose a Google Sheets file.", null, "not-a-spreadsheet");
  }
  return {id: known.id, name: known.name, url: known.webViewLink, created: false};
}

// ---- the exchange-rate sheet's calls (#2185, design #2186) -------------------
//
// One spreadsheet the RateX add-in reads, written a piece at a time: rows whose key the
// sheet lacks are appended, rows whose key it holds are rewritten where they stand. Each
// call is one Google request; ratesheet.js decides the order.

const jsonHeaders = (token) => sheetsHeaders(token, {"Content-Type": "application/json"});

/**
 * A spreadsheet with these tabs, made in Drive's root, and each tab's gid.
 *
 * The Sheets API's own create, not Drive's: it names the tabs in the same request and
 * answers their sheetIds, which the card keeps for each tab. A file made here is one this
 * app created, so drive.file reaches it from then on.
 */
export async function createSpreadsheet(token, {title, tabs, fetchImpl = fetch}) {
  const made = await (await ask(
    fetchImpl,
    `${SHEETS}?${new URLSearchParams({
      fields: "spreadsheetId,spreadsheetUrl,sheets(properties(sheetId,title))",
    })}`,
    {
      method: "POST",
      headers: jsonHeaders(token),
      body: JSON.stringify({
        properties: {title},
        sheets: tabs.map((tab) => ({properties: {title: tab}})),
      }),
    },
    `creating the spreadsheet ${title}`)).json();
  if (!made.spreadsheetId) {
    throw new SheetsError(`Google made ${title} and did not say its id.`, null, "shape");
  }
  const gids = {};
  for (const sheet of made.sheets || []) gids[sheet.properties.title] = sheet.properties.sheetId;
  for (const tab of tabs) {
    if (!Number.isInteger(gids[tab])) {
      throw new SheetsError(`Google made ${title} without its tab ${tab}.`, null, "shape");
    }
  }
  return {id: made.spreadsheetId, url: made.spreadsheetUrl || "", gids};
}

/** Whether a file is still there: `{trashed, url}`. A 404 is SheetsError kind "missing". */
export async function fileState(token, fileId, {fetchImpl = fetch} = {}) {
  const known = await (await ask(
    fetchImpl,
    `${DRIVE_FILES}/${encodeURIComponent(fileId)}?${new URLSearchParams({
      fields: "id,trashed,webViewLink",
    })}`,
    {headers: sheetsHeaders(token)}, "looking for the sheet")).json();
  return {trashed: known.trashed === true, url: known.webViewLink || ""};
}

/** Take a file out of the trash. Its id, and so every link to it, is kept. */
export async function restoreFile(token, fileId, {fetchImpl = fetch} = {}) {
  await ask(
    fetchImpl,
    `${DRIVE_FILES}/${encodeURIComponent(fileId)}?${new URLSearchParams({fields: "id"})}`,
    {method: "PATCH", headers: jsonHeaders(token), body: JSON.stringify({trashed: false})},
    "restoring the sheet");
}

/** One column's values, top to bottom, as strings: [] for an empty tab. */
export async function readColumn(token, spreadsheetId, {tab, column = "A", fetchImpl = fetch}) {
  const found = await (await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values/` +
    `${encodeURIComponent(`'${tab}'!${column}:${column}`)}?${new URLSearchParams({
      majorDimension: "COLUMNS",
    })}`,
    {headers: sheetsHeaders(token)}, `reading the tab ${tab}`)).json();
  const values = (found.values && found.values[0]) || [];
  return values.map((value) => String(value));
}

/** The displayed text is what Google publishes, including dates and leading zeroes. */
export async function readTab(token, spreadsheetId, {tab, fetchImpl = fetch}) {
  const found = await (await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values/` +
    `${encodeURIComponent(`'${tab}'`)}?${new URLSearchParams({
      majorDimension: "ROWS", valueRenderOption: "FORMATTED_VALUE",
    })}`,
    {headers: sheetsHeaders(token)}, `reading the tab ${tab}`)).json();
  const rows = found.values ?? [];
  if (!Array.isArray(rows) || !rows.every(Array.isArray)) {
    throw new SheetsError(`Google did not return rows for the tab ${tab}.`, null, "shape");
  }
  return rows.map((row) => row.map((value) => String(value)));
}

/** The API and the published TSV differ in whitespace and how far empty cells extend. */
export async function sheetHash(rows) {
  const lines = rows.map((row) => {
    const cells = row.map((cell) => cell.replace(/[\t\n\r ]+/g, " "));
    while (cells.at(-1) === "") cells.pop();
    return cells.join("\t");
  });
  while (lines.at(-1) === "") lines.pop();
  const bytes = new TextEncoder().encode(lines.join("\n"));
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** A version change must leave every other cell in the owner's row alone. */
export async function putCell(token, spreadsheetId, {tab, cell, value, fetchImpl = fetch}) {
  await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values/` +
    `${encodeURIComponent(`'${tab}'!${cell}`)}?${new URLSearchParams({
      valueInputOption: "RAW",
    })}`,
    {method: "PUT", headers: jsonHeaders(token), body: JSON.stringify({values: [[value]]})},
    `writing the cell ${cell} in the tab ${tab}`);
}

/** Write rows from a given sheet row down, RAW. */
export async function putRows(token, spreadsheetId, {tab, row, rows, fetchImpl = fetch}) {
  await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values/` +
    `${encodeURIComponent(`'${tab}'!A${row}`)}?${new URLSearchParams({
      valueInputOption: "RAW",
    })}`,
    {method: "PUT", headers: jsonHeaders(token), body: JSON.stringify({values: rows})},
    `writing the tab ${tab}`);
}

/**
 * Add rows under the tab's table, RAW, and answer the sheet row the first one landed on.
 *
 * Google answers the range it wrote, `'TAB'!A12:H40`. Its row numbers are read from that
 * and asserted against what was sent, so a changed answer fails here, not as a later
 * revision rewritten into the wrong row.
 */
export async function appendRows(token, spreadsheetId, {tab, rows, fetchImpl = fetch}) {
  const answer = await (await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values/` +
    `${encodeURIComponent(`'${tab}'!A1`)}:append?${new URLSearchParams({
      valueInputOption: "RAW", insertDataOption: "INSERT_ROWS",
    })}`,
    {method: "POST", headers: jsonHeaders(token), body: JSON.stringify({values: rows})},
    `adding rows to the tab ${tab}`)).json();
  const range = String((answer.updates && answer.updates.updatedRange) || "");
  const found = /![A-Z]+(\d+)(?::[A-Z]+(\d+))?$/.exec(range);
  if (!found) {
    throw new SheetsError(
      `Google added rows to ${tab} and answered a range it did not explain: "${range}".`,
      null, "shape");
  }
  const start = Number(found[1]);
  const end = found[2] === undefined ? start : Number(found[2]);
  if (end - start + 1 !== rows.length) {
    throw new SheetsError(
      `Google added ${end - start + 1} rows to ${tab} where ${rows.length} were sent.`,
      null, "shape");
  }
  return start;
}

/** Rewrite rows where they stand: `[{row, values}]`, RAW, in one request. */
export async function updateRows(token, spreadsheetId, {tab, rows, fetchImpl = fetch}) {
  await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}/values:batchUpdate`,
    {
      method: "POST",
      headers: jsonHeaders(token),
      body: JSON.stringify({
        valueInputOption: "RAW",
        data: rows.map(({row, values}) => ({range: `'${tab}'!A${row}`, values: [values]})),
      }),
    },
    `rewriting rows in the tab ${tab}`);
}

// ---- the diesel sheet's calls (#2198, design #2204) --------------------------
//
// The diesel tab is rewritten whole, a piece at a time from row 1 down, so its grid must
// hold every row before the first piece (Sheets refuses a range past the grid), and the
// rows past the new end are taken away last, so the published copy is never empty.

/** How many rows a tab's grid has. */
export async function tabRowCount(token, spreadsheetId, {gid, fetchImpl = fetch}) {
  const found = await (await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}?${new URLSearchParams({
      fields: "sheets(properties(sheetId,gridProperties(rowCount)))",
    })}`,
    {headers: sheetsHeaders(token)}, "reading the sheet's size")).json();
  const sheet = (found.sheets || []).find((s) => s.properties && s.properties.sheetId === gid);
  const rows = sheet && sheet.properties.gridProperties && sheet.properties.gridProperties.rowCount;
  if (!Number.isInteger(rows)) {
    throw new SheetsError(`Google did not say how many rows the tab ${gid} has.`, null,
                          "shape");
  }
  return rows;
}

/** Give a tab's grid exactly `rows` rows: more to make room, fewer to drop the rest. */
export async function setTabRowCount(token, spreadsheetId, {gid, rows, fetchImpl = fetch}) {
  await ask(
    fetchImpl,
    `${SHEETS}/${encodeURIComponent(spreadsheetId)}:batchUpdate`,
    {
      method: "POST",
      headers: jsonHeaders(token),
      body: JSON.stringify({requests: [{updateSheetProperties: {
        properties: {sheetId: gid, gridProperties: {rowCount: rows}},
        fields: "gridProperties.rowCount",
      }}]}),
    },
    "resizing the sheet");
}

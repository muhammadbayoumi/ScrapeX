// The spreadsheet half of the owner's ruling, guarded.
//
// Most of these are properties gdrive.py had and its tests checked with mocked
// service clients. Two are not: the clear-before-write ordering, and RAW rather
// than USER_ENTERED. Both were in the Python and neither was asserted anywhere.

import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

import {
  ensureFolder, ensureSpreadsheet, openChosen, tabsOf, writeTab,
  MAX_EXPORT_ROWS, putCell, readTab, sheetHash,
} from "../sheets.js";

function reply(status, {body = null} = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: {get: () => null},
    json: async () => body,
    text: async () => JSON.stringify(body),
  };
}

function scripted(handlers) {
  const calls = [];
  const fetchImpl = async (url, init = {}) => {
    calls.push({url: String(url), method: init.method || "GET", init});
    for (const [match, respond] of handlers) {
      if (match(String(url), init)) return respond(String(url), init, calls);
    }
    throw new Error(`no scripted reply for ${init.method || "GET"} ${url}`);
  };
  fetchImpl.calls = calls;
  return fetchImpl;
}

const isSearch = (url, init) =>
  url.startsWith("https://www.googleapis.com/drive/v3/files?") &&
  (init.method || "GET") === "GET";
const isCreate = (url, init) =>
  url.startsWith("https://www.googleapis.com/drive/v3/files?") &&
  init.method === "POST";

test("readTab asks for formatted rows and keeps short rows as strings", async () => {
  const fetchImpl = scripted([
    [() => true, () => reply(200, {body: {values: [["key", "value"], [], [1, false]]}})],
  ]);
  assert.deepEqual(await readTab("tok", "a/b", {tab: "My Tab", fetchImpl}),
                   [["key", "value"], [], ["1", "false"]]);
  assert.equal(fetchImpl.calls.length, 1);
  const {method, url, init} = fetchImpl.calls[0];
  assert.equal(method, "GET");
  assert.equal(url, "https://sheets.googleapis.com/v4/spreadsheets/a%2Fb/values/'My%20Tab'" +
                    "?majorDimension=ROWS&valueRenderOption=FORMATTED_VALUE");
  assert.deepEqual(init.headers, {Authorization: "Bearer tok"});
});

test("readTab returns no rows for an empty tab and passes on a refusal", async () => {
  const read = (status) => readTab("tok", "id", {
    tab: "Data", fetchImpl: async () => reply(status, {body: {}}),
  });
  assert.deepEqual(await read(200), []);
  await assert.rejects(read(403), {name: "SheetsError", status: 403, kind: "not-ours"});
});

test("readTab refuses a malformed row instead of treating it as an empty tab", async () => {
  for (const values of [{}, ["not a row"]]) {
    const fetchImpl = async () => reply(200, {body: {values}});
    await assert.rejects(readTab("tok", "id", {tab: "Data", fetchImpl}),
                         {name: "SheetsError", kind: "shape"});
  }
});

test("putCell sends one RAW value to just the named cell", async () => {
  const fetchImpl = scripted([[() => true, () => reply(200)]]);
  await putCell("tok", "id", {tab: "My Tab", cell: "F12", value: "=1+2", fetchImpl});
  assert.equal(fetchImpl.calls.length, 1);
  const {url, method, init} = fetchImpl.calls[0];
  assert.equal(method, "PUT");
  assert.equal(url, "https://sheets.googleapis.com/v4/spreadsheets/id/values/'My%20Tab'!F12" +
                    "?valueInputOption=RAW");
  assert.deepEqual(init.headers, {Authorization: "Bearer tok", "Content-Type": "application/json"});
  assert.deepEqual(JSON.parse(init.body), {values: [["=1+2"]]});
});

test("sheetHash agrees across runs of ordinary whitespace and empty tails", async () => {
  assert.equal(await sheetHash([["a", "b  c", "", ""]]), await sheetHash([["a", "b c"]]));
  for (const cell of ["x\ny", "x\t \r\ny", "x\ry"]) {
    assert.equal(await sheetHash([[cell]]), await sheetHash([["x y"]]));
  }
  assert.equal(await sheetHash([["x"], [], ["", ""]]), await sheetHash([["x"]]));
});

test("sheetHash keeps digits, row order, interior rows, edge spaces and no-break spaces", async () => {
  const hash = await sheetHash([["1"], ["2"]]);
  assert.notEqual(hash, await sheetHash([["1"], ["3"]]));
  assert.notEqual(hash, await sheetHash([["2"], ["1"]]));
  assert.notEqual(hash, await sheetHash([["1"], [""], ["2"]]));
  for (const cell of ["x ", " x"]) {
    assert.notEqual(await sheetHash([[cell]]), await sheetHash([["x"]]));
  }
  assert.notEqual(await sheetHash([["x\u00a0y"]]), await sheetHash([["x y"]]));
});

test("sheetHash is the lower-case SHA-256 of the UTF-8 text key\\tvalue\\nس\\t12", async () => {
  assert.equal(await sheetHash([["key", "value"], ["س", "12"]]),
               "5f5b1e75535b9e2a3d94ab53b1434981970d8d3e28d19d720ab6801a61bc28b1");
});


test("a spreadsheet is made once and found afterwards", async () => {
  const created = [];
  const fetchImpl = scripted([
    [isSearch, (url) => (created.length
      ? reply(200, {body: {files: [{id: "sheet-1", name: "ScrapeX Data"}]}})
      : reply(200, {body: {files: []}}))],
    [isCreate, (_url, init) => {
      created.push(JSON.parse(init.body).name);
      return reply(200, {body: {
        id: "sheet-1", name: "ScrapeX Data",
        webViewLink: "https://docs.google.com/spreadsheets/d/sheet-1/edit",
      }});
    }],
    [(url) => url.includes("/files/sheet-1"), () => reply(200, {body: {
      id: "sheet-1", name: "ScrapeX Data",
      webViewLink: "https://docs.google.com/spreadsheets/d/sheet-1/edit",
    }})],
  ]);

  const first = await ensureSpreadsheet("tok", "ScrapeX Data", {fetchImpl});
  const again = await ensureSpreadsheet("tok", "ScrapeX Data", {fetchImpl});

  assert.equal(first.created, true);
  assert.equal(again.created, false, "a second spreadsheet was made");
  assert.equal(created.length, 1);
  assert.equal(first.id, again.id);
});


test("the link comes from Drive rather than being assembled by hand", async () => {
  // gdrive.py built the URL from a template. That is correct today and is a
  // guess about a URL shape ScrapeX does not own; webViewLink is a field on a
  // response already being read.
  const fetchImpl = scripted([
    [isSearch, () => reply(200, {body: {files: []}})],
    [isCreate, () => reply(200, {body: {
      id: "s", name: "Book", webViewLink: "https://example.invalid/from-drive",
    }})],
  ]);

  const made = await ensureSpreadsheet("tok", "Book", {fetchImpl});

  assert.equal(made.url, "https://example.invalid/from-drive");
  const asked = fetchImpl.calls.find((c) => c.method === "POST");
  assert.match(asked.url, /webViewLink/,
               "the create request never asked for the link");
});


test("a tab is cleared before it is written", async () => {
  // THE ORDERING. An update alone overwrites only the cells it covers, so an
  // export with fewer rows than last time leaves the tail of the previous one
  // in place — and the owner reads a table whose bottom half is last week's
  // prices with nothing saying so.
  const order = [];
  const fetchImpl = scripted([
    [(url) => url.includes("fields=sheets"),
      () => reply(200, {body: {sheets: [{properties: {title: "prices"}}]}})],
    [(url) => url.endsWith(":clear"), () => { order.push("clear"); return reply(200, {body: {}}); }],
    [(_url, init) => init.method === "PUT", () => { order.push("write"); return reply(200, {body: {}}); }],
  ]);

  await writeTab("tok", "sheet-1", {
    tab: "prices", header: ["a"], rows: [["1"]], fetchImpl,
  });

  assert.deepEqual(order, ["clear", "write"],
    "the tab was written without being cleared first, or cleared after writing");
});


test("values are sent RAW, so a code beginning with = stays text", async () => {
  let sent = null;
  const fetchImpl = scripted([
    [(url) => url.includes("fields=sheets"),
      () => reply(200, {body: {sheets: [{properties: {title: "t"}}]}})],
    [(url) => url.endsWith(":clear"), () => reply(200, {body: {}})],
    [(_url, init) => init.method === "PUT", (url, init) => {
      sent = {url, body: JSON.parse(init.body)}; return reply(200, {body: {}});
    }],
  ]);

  await writeTab("tok", "s", {
    tab: "t", header: ["code"], rows: [["=SUM(A1)"], ["1-2"]], fetchImpl,
  });

  assert.match(sent.url, /valueInputOption=RAW/,
    "USER_ENTERED would turn a product code into a formula error and a " +
    "date-shaped string into a date");
  assert.deepEqual(sent.body.values, [["code"], ["=SUM(A1)"], ["1-2"]]);
});


test("a missing tab is added before anything is written to it", async () => {
  const added = [];
  const fetchImpl = scripted([
    [(url) => url.includes("fields=sheets"),
      () => reply(200, {body: {sheets: [{properties: {title: "other"}}]}})],
    [(url) => url.endsWith(":batchUpdate"), (_url, init) => {
      added.push(JSON.parse(init.body).requests[0].addSheet.properties.title);
      return reply(200, {body: {}});
    }],
    [(url) => url.endsWith(":clear"), () => reply(200, {body: {}})],
    [(_url, init) => init.method === "PUT", () => reply(200, {body: {}})],
  ]);

  await writeTab("tok", "s", {tab: "prices", header: ["a"], rows: [], fetchImpl});

  assert.deepEqual(added, ["prices"]);
});


test("too many rows is refused before a single cell is touched", async () => {
  const fetchImpl = scripted([]);   // any request at all throws

  await assert.rejects(() => writeTab("tok", "s", {
    tab: "t", header: ["a"],
    rows: Array.from({length: MAX_EXPORT_ROWS + 1}, () => ["x"]),
    fetchImpl,
  }), (error) => {
    assert.equal(error.kind, "too-many-rows");
    assert.match(error.message, /nothing was written/);
    return true;
  });
  assert.equal(fetchImpl.calls.length, 0, "a request went out anyway");
});


test("a name with an apostrophe does not break the search", async () => {
  // A workbook called O'Brien's is not a rare name, and an unescaped one turns
  // the query into a syntax error the owner cannot read.
  const fetchImpl = scripted([
    [isSearch, () => reply(200, {body: {files: []}})],
    [isCreate, () => reply(200, {body: {id: "s", name: "n", webViewLink: "u"}})],
  ]);

  await ensureFolder("tok", "O'Brien's \\ files", {fetchImpl});

  const query = new URL(fetchImpl.calls[0].url).searchParams.get("q");
  assert.ok(query.includes("O\\'Brien\\'s"), `not escaped: ${query}`);
  assert.ok(query.includes("\\\\"), `backslash not escaped: ${query}`);
});


test("a file the owner never chose is refused in their own terms", async () => {
  // drive.file cannot open a spreadsheet this app did not create and the owner
  // did not hand over. Google says 403; "permission denied" would send them to
  // check their account, which is not where the problem is.
  const fetchImpl = scripted([
    [() => true, () => reply(403, {body: {error: {message: "Insufficient permission"}}})],
  ]);

  await assert.rejects(() => openChosen("tok", "someone-elses", {fetchImpl}),
    (error) => {
      assert.equal(error.kind, "not-ours");
      assert.match(error.message, /only open spreadsheets it created/);
      return true;
    });
});


test("a chosen file that is not a spreadsheet is named, not written to", async () => {
  const fetchImpl = scripted([
    [() => true, () => reply(200, {body: {
      id: "d", name: "Budget.pdf", mimeType: "application/pdf", webViewLink: "u",
    }})],
  ]);

  await assert.rejects(() => openChosen("tok", "d", {fetchImpl}), (error) => {
    assert.equal(error.kind, "not-a-spreadsheet");
    assert.match(error.message, /Budget\.pdf/);
    return true;
  });
});


test("no token means no request", async () => {
  const fetchImpl = scripted([]);

  await assert.rejects(() => tabsOf("", "s", {fetchImpl}), (error) => {
    assert.equal(error.kind, "no-token");
    return true;
  });
  assert.equal(fetchImpl.calls.length, 0);
});


test("the sensitive spreadsheets scope is nowhere in the extension", async () => {
  // THE POINT OF THE WHOLE FILE. gdrive.py asked for it while claiming, two
  // lines above the list, that its choice avoided sensitive-scope review.
  // Google's own Sheets documentation lists drive.file as accepted, and
  // everything here touches only files this app made or the owner handed over.
  //
  // Asserted against the manifest and identity.js rather than left as a comment,
  // because the scope's whole cost is invisible until a store review.
  //
  // The first version read identity.js as TEXT and asked whether the scope
  // string appeared in it. CodeQL failed the build over that, correctly:
  // js/incomplete-url-substring-sanitization, "arbitrary hosts may come before
  // or after it". The rule is aimed at origin checks rather than at a test, but
  // the weakness it names is real here too — a substring search matches the
  // scope inside a comment, a URL that merely ends with it, or a longer scope
  // that contains it, and passes or fails for reasons that have nothing to do
  // with what the extension asks Google for.
  //
  // Importing the array and comparing elements is exact, and it reads the same
  // constant chrome.identity is handed rather than the file it lives in.
  //
  // AND THE COMPARISON IS `===`, NOT `.includes`. The first fix kept .includes
  // and CodeQL flagged it twice more, which was fair: .includes is Array
  // membership on an array and SUBSTRING containment on a string, the two are
  // written identically, and nothing at the call site says which one this is.
  // On a value that came out of JSON.parse, a reader — human or analyser —
  // cannot tell. Comparing elements with === has one meaning only.
  const {SCOPES} = await import("../identity.js");
  const manifest = JSON.parse(readFileSync(
    new URL("../manifest.json", import.meta.url), "utf8"));
  const asked = (list, scope) => list.filter((held) => held === scope).length;

  const sensitive = "https://www.googleapis.com/auth/spreadsheets";
  assert.equal(asked(manifest.oauth2.scopes, sensitive), 0,
    "the sensitive spreadsheets scope is back in the manifest");
  assert.equal(asked(SCOPES, sensitive), 0,
    "the sensitive spreadsheets scope is back in identity.js");
  assert.equal(asked(manifest.oauth2.scopes,
                     "https://www.googleapis.com/auth/drive.file"), 1,
    "drive.file is gone, and nothing here can work without it");

  // The two lists are the same promise written twice — Chrome reads the
  // manifest, identity.js asks getAuthToken for its own array — so they must
  // agree, and neither being sensitive is only half the property.
  assert.deepEqual([...SCOPES].sort(), [...manifest.oauth2.scopes].sort(),
    "identity.js and the manifest ask Google for different things");
});


test("the Sheets host is declared in the manifest", async () => {
  // An extension cannot call a host it has not asked for, and the failure is a
  // network error with no explanation rather than a permission message.
  const manifest = JSON.parse(readFileSync(
    new URL("../manifest.json", import.meta.url), "utf8"));

  assert.ok(
    manifest.host_permissions.some((h) => h.startsWith("https://sheets.googleapis.com/")),
    "sheets.googleapis.com is not in host_permissions, so every call in " +
    "sheets.js fails before it leaves the panel");
});


test("a tab is named for its source, not shared with every other one", async () => {
  // gdrive.py put everything in one workbook and one tab per source; the tab
  // NAME is what keeps an export of MADAR from overwriting ELSEWEDY's rows.
  // writeTab clears before it writes, so a shared name would not merge the two
  // — it would replace one with the other and report success.
  const written = [];
  const fetchImpl = scripted([
    [(url) => url.includes("fields=sheets"),
      () => reply(200, {body: {sheets: [{properties: {title: "MADAR"}},
                                        {properties: {title: "ELSEWEDY"}}]}})],
    [(url) => url.endsWith(":clear"), (url) => { written.push(`clear:${url}`); return reply(200, {body: {}}); }],
    [(_url, init) => init.method === "PUT", (url) => { written.push(`put:${url}`); return reply(200, {body: {}}); }],
  ]);

  await writeTab("tok", "sheet-1", {tab: "MADAR", header: ["a"], rows: [["1"]], fetchImpl});
  await writeTab("tok", "sheet-1", {tab: "ELSEWEDY", header: ["a"], rows: [["2"]], fetchImpl});

  const named = written.map((entry) => decodeURIComponent(entry));
  assert.ok(named.some((entry) => entry.includes("'MADAR'")), named.join("\n"));
  assert.ok(named.some((entry) => entry.includes("'ELSEWEDY'")), named.join("\n"));
});


test("a disabled API is named as that, not as a permission refusal", async () => {
  // REPORTED BY THE OWNER, 2026-08-12, on his first spreadsheet. Google answers
  // 403 for a project whose Drive API was never switched on, and this module
  // told him ScrapeX could only open files it created — true in general, and
  // nothing to do with what had just happened. He was sent to think about
  // permissions while the fix was one click in a console.
  //
  // The truth reached him from Google's own detail after the em-dash, not from
  // us. Blaming a component that is working sends the owner to fix the wrong
  // thing; this is the same lesson transport.js wrote down, arriving through a
  // different door.
  const fetchImpl = scripted([[() => true, () => reply(403, {body: {error: {message:
    "Google Drive API has not been used in project 668111083414 before or it is "
    + "disabled. Enable it by visiting https://console.developers.google.com/apis/"
    + "api/drive.googleapis.com/overview?project=668111083414 then retry."}}})]]);

  await assert.rejects(() => ensureFolder("tok", "ScrapeX", {fetchImpl}), (error) => {
    assert.equal(error.kind, "api-disabled",
      "a disabled API was reported as a permission problem");
    assert.match(error.message, /nothing is wrong with your account/);
    assert.match(error.message, /console\.developers\.google\.com/,
      "the link Google gave is not passed through, so the fix is unreachable");
    return true;
  });
});


test("a real permission refusal still says what it is", async () => {
  // The branch above must not swallow the case it was carved out of.
  const fetchImpl = scripted([[() => true,
    () => reply(403, {body: {error: {message: "Insufficient permission"}}})]]);

  await assert.rejects(() => openChosen("tok", "not-ours", {fetchImpl}), (error) => {
    assert.equal(error.kind, "not-ours");
    assert.match(error.message, /only open spreadsheets it created/);
    return true;
  });
});

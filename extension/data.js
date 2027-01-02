// The Data page — one source's whole table, read from the engine and drawn by the
// engine's own grid.
//
// PLAN B2, AND IT IS THE PATTERN-SETTER. Five more pages follow this one out of
// the engine, so what this page proves or breaks decides how they are written.
// Three things it is meant to prove:
//
//   1. A tab page can reach the engine at all, through backend.js rather than a
//      second copy of the address and the deadline policy.
//   2. A vendored library is allowed and worth its bytes — writing a second grid
//      to avoid 446 KB would mean re-solving Arabic collation, money formatting
//      and tax verdicts, which is grid.js's real value.
//   3. The payload the engine already serves is enough. `/api/table` was built
//      for the web page it is replacing, and nothing about it had to change.
//
// THE GRID IS THE ENGINE'S OWN (#1198). This page used to draw its own Tabulator
// from the payload, and so showed a different table from /source/<key>: no tax,
// no country names, no currency beside a price, no AR|EN. Now grid.js, the file
// that page runs, runs here too. This file is its HOST: it tells grid.js where
// the engine is, loads the table for it through backend.js, and asks it to
// refresh when the activity filter changes. It draws no table of its own.
//
// WHICH ENDPOINT. The Data page has always run on `/api/table/{source_key}`, not
// on the panel's card endpoint `/api/records`, which is compact, paginated at 100,
// and whose own docstring says "the panel shows cards, never a table".

import { api, backendBase, backendGeneration } from "./backend.js";
// What a wrong sentence could come from lives apart from this page BECAUSE this
// page cannot be imported under `node --test` — it reads window.location and
// starts loading the moment it is imported.
import { sourceKeyFrom, tableRequest, whyNoTable } from "./datatable.js";
import { CHECK_TIMEOUT_MS } from "./releases.js";
import {
  SOURCE_TABLE_KEY, STUDIES_LIST, sourceTable, sourceTableSummary, stageSentences, stageTone,
  studiesFrom,
} from "./sourcetable.js";
import {
  filterSummary, modeLabel, selectionFrom, selectionUrl, treeFrom, undeclaredLine,
} from "./taxonomyfilter.js";

const $ = (id) => document.getElementById(id);

/** Which source this tab is showing. Named in the URL so the tab is shareable
 *  and survives a reload — the panel opens it with ?source=KEY. */
const SOURCES_TABLE = new URLSearchParams(window.location.search).get("table") === "sources";
const SOURCE_KEY = SOURCES_TABLE ? SOURCE_TABLE_KEY : sourceKeyFrom(window.location.search);
const SITE_KEY = new URLSearchParams(window.location.search).get("site")?.trim() || "";

/** The activity nodes he has ticked. Issue 543. Seeded from the address, because
 *  the grid reloads the page after a column change, a Reset columns and a fold
 *  change, and a reload keeps only what the address carries. */
const restored = selectionFrom(window.location.search);
const chosen = new Set(restored.nodes);

/** What grid.js hands its host once it has asked for the first table: {refresh}. */
let grid = null;
/** Every table request is numbered, so an answer that a newer one overtook never
 *  writes the status line. grid.js drops that answer's rows on its own. */
let tableAsks = 0;
/** The pause after the last tick before the table is asked again. */
let settling = null;
const SETTLE_MS = 250;
/** ONE TABLE ASK AT A TIME (#1305, his ruling of 2026-09-29). Ticks more than
 *  SETTLE_MS apart each started a whole table while the engine still computed the
 *  last, and on contractors the newest missed its 5 s deadline behind requests the
 *  page had thrown away. Now a refresh asked for while one is in flight waits, and
 *  is asked once it lands, only if the selection moved meanwhile. */
let inFlight = null;
let waiting = null;

function show(id, text) {
  const node = $(id);
  node.textContent = text || "";
  node.classList.toggle("hidden", !text);
}

function mode() {
  return $("data-activities-mode").value;
}

/**
 * The table, for the path grid.js hands over.
 *
 * IT NEVER ANSWERS WITH SOMETHING THAT IS NOT A TABLE. A failure rejects, with
 * the sentence the owner should read, and grid.js puts it on the page: under the
 * frame when there is no table yet, or in this page's status line when a refresh
 * failed and the last rows stay. Resolving with nothing would reach the grid as
 * "the answer is not a table", which names no cause.
 *
 * THE SELECTION IS READ WHEN THE GRID ASKS, not when it was ticked, so a refresh
 * always carries the newest ticks.
 */
async function loadTable(path) {
  const ask = ++tableAsks;
  const first = grid === null;
  const generation = backendGeneration();
  let answer;
  try {
    answer = await api(SOURCES_TABLE ? "/api/sources"
      : tableRequest(path, SITE_KEY, [...chosen], mode()));
    if (SOURCES_TABLE) {
      // NEITHER CAN STOP THE TABLE, and the line above it says which was not read.
      const [schedules, studies] = await Promise.all([
        api("/api/schedules").then((read) => read.schedules, () => null), readStudies()]);
      answer = {sources: answer.sources, schedules, ...studies};
    }
  } catch (error) {
    if (generation !== backendGeneration()) throw new Error(MOVED);
    const why = whyNoTable(error, SOURCE_KEY);
    // WHERE HE LOOKS: this table's frame fills the window, and the grid's own note sits
    // under it, off the screen. So the fault goes above the frame, and Reload stays.
    if (SOURCES_TABLE && first) {
      show("data-blocked", why);
      $("data-summary").textContent = "";
    }
    throw new Error(why);
  }
  // A DIFFERENT BACKEND IS NOW AUTHORITATIVE. Painting this answer would put one
  // engine's rows under another engine's name.
  if (generation !== backendGeneration()) throw new Error(MOVED);
  if (SOURCES_TABLE) {
    try {
      answer = sourceTable(answer?.sources, answer);
    } catch (error) {
      if (first) {
        show("data-blocked", error.message);
        $("data-summary").textContent = "";
      }
      throw error;
    }
    show("data-blocked", "");
    // 290 px is wider than a 320 px window shows: a name was cut with the next column out of
    // sight. Its text wraps (`wrap-name`).
    if (window.innerWidth < 640) {
      answer.columns.find((column) => column.key === "source").width = 170;
    }
    sayStages(answer);
  }
  // The first table says what an address's selection left. A refresh says it
  // through its own outcome, below.
  if (first && ask === tableAsks) $("data-summary").textContent = summaryOf(answer);
  return answer;
}

const summaryOf = (answer) => (SOURCES_TABLE
  ? sourceTableSummary(answer, {day: (value) => window.ScrapeXTime.format(value, "date")})
  : filterSummary(answer));

const MOVED = "The engine's address changed while the table was loading. Reload the page.";

/** grid.js calls this once, after it has asked for the first table. The first
 *  table already carries the selection read from the address, so this asks for
 *  nothing: a refresh here would ask twice. */
function connect(handle) {
  grid = handle;
}

/** Ask the grid for the table again and say, in the status line, what came of it. */
function refreshNow(doing, failed = "Could not filter") {
  clearTimeout(settling);
  settling = null;
  if (!grid) {
    show("data-blocked", "The grid is not running, so the table cannot be asked "
      + "again. Reload the page.");
    return;
  }
  $("data-summary").textContent = doing;
  if (inFlight) {
    waiting = {failed};
    return;
  }
  // The address holds the selection, written before every ask, so an answer is out
  // of date exactly when the address moved after its ask began.
  const askedFor = window.location.search;
  const outOfDate = () => window.location.search !== askedFor;
  inFlight = grid.refresh().then((outcome) => {
    // A superseded ask says nothing, and neither does an out-of-date one: the
    // newer ask will.
    if (!outOfDate() && outcome.state === "drawn") {
      $("data-summary").textContent = summaryOf(outcome.payload);
    }
  }, (error) => {
    if (outOfDate()) return;
    // ROWS ARE CLAIMED ONLY WHEN THERE ARE ROWS. With no table on screen (the first
    // load failed, or the source had none) grid.js has already put the fault in its
    // own note, and a second line here would say it twice, one of them wrongly.
    // The renderer marks the element it builds into with its own class.
    $("data-summary").textContent = $("grid").classList.contains("dg")
      ? `${failed}: ${error.message} The rows below are the last answer drawn.`
      : "";
  }).finally(() => {
    inFlight = null;
    const next = waiting;
    waiting = null;
    if (next && outOfDate()) refreshNow(filteringText(), next.failed);
  });
}

/** What the status line says while the table is asked for the current selection. */
function filteringText() {
  return chosen.size
    ? `Filtering ${SOURCE_KEY} by ${chosen.size} ${chosen.size === 1 ? "activity" : "activities"}…`
    : "Showing every row again…";
}

/** The selection, written into this page's address in place: no Back entry. */
function writeAddress() {
  window.history.replaceState(window.history.state, "",
    selectionUrl(window.location.href, [...chosen], mode()));
}

/**
 * A tick, an untick, Clear, or a change of Any/All that changes the answer.
 *
 * THE ADDRESS FIRST, then the table. `replaceState` adds no Back entry per tick,
 * and it has to come before the ask: a reload the grid starts in between keeps
 * only what the address says. Ticks then settle for SETTLE_MS, so four quick
 * ticks cost one request; Clear and Any/All are one decision each and ask at once.
 */
function selectionChanged({now = false} = {}) {
  writeAddress();
  $("data-activities-clear").hidden = chosen.size === 0;
  const doing = filteringText();
  if (now) {
    refreshNow(doing);
    return;
  }
  $("data-summary").textContent = doing;
  clearTimeout(settling);
  settling = setTimeout(() => refreshNow(doing), SETTLE_MS);
}

/**
 * The activity tree, drawn once per source.
 *
 * BUILT WITH `textContent`, NEVER MARKUP. Every one of these names came off
 * muqawil.org, and this repository treats scraped content as untrusted input.
 */
function drawNode(node) {
  const li = document.createElement("li");
  const label = document.createElement("label");
  const box = document.createElement("input");
  box.type = "checkbox";
  box.value = String(node.node_id);
  box.checked = chosen.has(node.node_id);
  box.addEventListener("change", () => {
    if (box.checked) chosen.add(node.node_id);
    else chosen.delete(node.node_id);
    selectionChanged();
  });
  const name = document.createElement("span");
  name.textContent = node.name_ar || node.name || String(node.node_id);
  const held = document.createElement("span");
  held.className = "held";
  held.textContent = Number(node.held || 0).toLocaleString();
  label.append(box, name, held);
  li.append(label);
  if (node.children?.length) {
    const list = document.createElement("ul");
    node.children.forEach((child) => list.append(drawNode(child)));
    li.append(list);
  }
  return li;
}

async function loadActivities() {
  // NOTHING IS ASKED WITHOUT A SOURCE, and the guard is here rather than at the one
  // call below because `test_a_page_opened_with_no_source_asks_for_one` counts the
  // requests a sourceless page makes.
  if (!SOURCE_KEY || SOURCES_TABLE) return;
  // NOT CALLED `payload`, AND THAT IS NOT A STYLE CHOICE:
  // `test_the_table_payload_answers_every_key_its_readers_read` derives the table
  // contract from dotted reads off a variable of that name, comments included.
  let answer;
  try {
    answer = await api(`/api/taxonomy/${encodeURIComponent(SOURCE_KEY)}`);
  } catch (_) {
    // NOT A SECOND RED LINE. The table already says when the engine is not
    // answering, and reporting one fault twice is how a screen stops being read.
    // But a selection from the address narrows the table whether or not this
    // answers, and it must stay possible to take it off.
    strandedSelection();
    return;
  }
  const group = (answer?.groups || [])[0];
  const roots = group ? treeFrom(group) : [];
  if (!roots.length) {
    strandedSelection();
    return;
  }
  const list = document.createElement("ul");
  roots.forEach((node) => list.append(drawNode(node)));
  $("data-activities-tree").replaceChildren(list);
  $("data-undeclared").textContent = undeclaredLine(group);
  $("data-activities-toggle").textContent =
    group.scheme?.name_ar || group.scheme?.name || "Activities";
  $("data-activities").classList.remove("hidden");
  // An address that carried a selection opens on it, first ticked box in view.
  if (chosen.size) {
    $("data-activities-tree").classList.remove("hidden");
    $("data-activities-toggle").setAttribute("aria-expanded", "true");
    $("data-activities-tree").querySelector("input:checked")?.scrollIntoView({block: "nearest"});
  }
}

/**
 * The address carried a selection and the list it came from could not be drawn: the
 * taxonomy was refused, timed out, or has no groups. The table is still narrowed by
 * it, so the control to take it off is shown with a line saying why the list is not.
 */
function strandedSelection() {
  if (!chosen.size) return;
  $("data-activities-toggle").hidden = true;
  $("data-undeclared").textContent = `The list of activities could not be read, so the `
    + `${chosen.size} chosen in this page's address cannot be shown. The table is narrowed `
    + "by them; Clear shows every row.";
  $("data-activities").classList.remove("hidden");
}

function sayMode() {
  $("data-activities-mode-label").textContent = modeLabel(mode());
}

/** The published list of studies. It never rejects: a table with no study state is still a
 *  true table of what the engine knows, and the line above it says why.
 *  BUILD: the minute in the address is `manifestUrl`'s, from releases.js, shared. */
async function readStudies() {
  let status = 0, body = null;
  try {
    const response = await fetch(`${STUDIES_LIST}?t=${Math.floor(Date.now() / 60000)}`,
      {cache: "no-store", signal: AbortSignal.timeout(CHECK_TIMEOUT_MS)});
    status = response.status;
    body = await response.json();
  } catch (_) {
    // No answer leaves no status, and a body that is not the list leaves none to read: each
    // has its own sentence in `studiesFrom`.
  }
  return studiesFrom(status, body);
}

/** The frame says what this table is, and draws no control it has no route for (#1956):
 *  Excel is `/export/<key>.xlsx` and Columns is `/api/fields/<key>`, a dataset's both. */
function dressForSources() {
  document.title = "Sources — ScrapeX";
  $("data-source").textContent = "Sources";
  document.querySelector(".data-grid-eyebrow").textContent = "Source table";
  document.querySelector(".data-grid-heading > p:not(.hint)").textContent =
    "The sources this engine lists and how far each has come";
  // WHAT THE STAGES MEAN, once, where a keyboard reaches it and a screen reader reads it. A
  // badge's `title` reaches neither.
  const legend = document.createElement("details");
  legend.className = "source-stages";
  const opener = document.createElement("summary");
  opener.textContent = "What the stages mean";
  legend.append(opener, document.createElement("dl"));
  $("data-summary").after(legend);
  document.body.classList.add("sources-table");
  // A narrow window cut both World Bank tables to "World Bank ...", and a touch screen shows
  // no title. Read once, as the column's width is, because the grid measures rows from it.
  $("grid").classList.toggle("wrap-name", window.innerWidth < 640);
  sayStages({studies_read: true});
  document.querySelector("input[data-feature='rows']").closest("label").hidden = true;
  $("data-summary").textContent = "Loading sources…";
  $("grid-note").classList.add("hidden");
  $("data-frame").setAttribute("aria-label", "Source grid");
  $("data-features-scope").textContent = "Saved for this table";
  $("grid-columns-button").hidden = true;
  const primary = document.querySelector(".split-button-primary");
  primary.dataset.splitAction = "csv";
  primary.setAttribute("aria-label", "Export this view as a CSV table");
  primary.title = "Export this view as a CSV table";
  primary.querySelector("span").textContent = "CSV table";
  document.querySelector(".split-button-option[data-split-action='csv']").remove();
  document.querySelector(".data-grid-export-copy span").textContent =
    "CSV and JSON follow the current table view.";
}

let sentences = stageSentences(true);

/** The legend, as far as this load read: an unread study is not called a study. */
function sayStages({studies_read: read, schedules_read: scheduled,
  studies_published: published}) {
  sentences = stageSentences(read, scheduled);
  const box = document.querySelector(".source-stages");
  box.querySelector("dl").replaceChildren(
    ...Object.entries(sentences).flatMap(([word, sentence]) => {
      const term = document.createElement("dt");
      term.textContent = word;
      const meaning = document.createElement("dd");
      meaning.textContent = sentence;
      return [term, meaning];
    }));
  box.querySelector("p")?.remove();
  if (!published) return;
  // TO THE MINUTE. The line above the legend speaks only once the list has gone old.
  const when = document.createElement("p");
  when.append("Study and build state is each study's labels, published ",
    window.ScrapeXTime.node(published, "datetime"), ".");
  box.append(when);
}

/** What a cell of this table draws. Built with nodes and `textContent`: a name came from a
 *  site, and `url` is a registry's, so it is checked before it becomes a link. */
function sourceCell(key) {
  const span = (value, dir) => {
    const node = document.createElement("span");
    if (dir) node.dir = dir;
    node.textContent = value;
    return node;
  };
  const when = (value) => window.ScrapeXTime.node(value, "datetime");
  if (key === "source") {
    return (cell) => {
      const row = cell.getRow().getData();
      if (!/^https?:\/\//i.test(String(row.url || ""))) {
        const name = span(cell.getValue(), "auto");
        name.title = String(cell.getValue() || "");
        return name;
      }
      const link = document.createElement("a");
      link.href = row.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.dir = "auto";
      link.title = String(cell.getValue() || "");
      link.textContent = cell.getValue();
      return link;
    };
  }
  if (key === "name" || key === "name_ar") return (cell) => span(cell.getValue() || "", "auto");
  if (key === "stage") {
    return (cell) => {
      const word = String(cell.getValue() || "");
      if (!word) return "";
      const chip = span(word);
      chip.className = `chip ${stageTone(word)}`.trim();
      chip.title = sentences[word] || "";
      // ONE STAGE ASKS HIM TO ACT, so one wears the warning: its glyph amber and its word in
      // the text's colour, on --surface, where tokens.css says --warning-600 reaches 3:1.
      if (word === "Needs you") {
        chip.classList.add("needs-him");
        chip.prepend(window.ScrapeXUI.iconNode("material-warning", "sm"));
      }
      return chip;
    };
  }
  if (key === "study") {
    return (cell) => {
      const issues = cell.getRow().getData().study_issues || [];
      const box = span("");
      box.className = "source-studies";
      issues.forEach((issue) => {
        if (!/^https:\/\/github\.com\//.test(issue.url)) {
          box.append(span(`#${issue.number}`));
          return;
        }
        const link = document.createElement("a");
        link.href = issue.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = `#${issue.number}`;
        box.append(link);
      });
      return box;
    };
  }
  if (key === "observations") {
    return (cell) => {
      const value = cell.getValue();
      if (value === null || value === undefined) return "";
      if (!Number(value)) return "No rows yet";
      const row = cell.getRow().getData();
      // A PRICE SOURCE STORES PRICES, MORE THAN ITS TABLE SHOWS: the table is each offer's
      // latest, so this count is what is stored and the link does not claim it for the table.
      const words = `${Number(value).toLocaleString()} ${row.stored_unit}`;
      if (!row.table_url) return words;
      const link = document.createElement("a");
      link.href = row.table_url;
      link.target = "_blank";
      link.rel = "noopener";
      link.title = `Open the table of ${row.source}`;
      link.textContent = words;
      return link;
    };
  }
  if (key === "products") {
    return (cell) => (cell.getValue() === null ? "" : Number(cell.getValue()).toLocaleString());
  }
  if (key === "last_crawl") {
    return (cell) => {
      const row = cell.getRow().getData();
      if (cell.getValue()) {
        const box = span(row.last_crawl_word ? `${row.last_crawl_word} ` : "");
        box.append(when(cell.getValue()));
        return box;
      }
      // A folded table's own crawl is not in this answer, so nothing is said about it.
      return row.crawl_unknown || row.observations === null || row.observations === undefined
        ? "" : "No crawl yet";
    };
  }
  if (key === "last_success") {
    return (cell) => (cell.getValue() ? when(cell.getValue()) : "");
  }
  if (key === "last_error" || key === "study_says" || key === "address") {
    return (cell) => span(cell.getValue() || "", key === "address" ? "ltr" : "auto");
  }
  return null;
}

/** What grid.js reads as it starts, none of which it can do without. */
const GRID_NEEDS = ["ScrapeXUI", "ScrapeXSplitButton", "ScrapeXTime"];

async function start() {
  if (!SOURCE_KEY) {
    show("data-blocked", "This page needs a source: open it from the panel, or "
      + "add ?source=SOURCE_KEY to the address.");
    $("data-frame").classList.add("hidden");
    $("grid-note").hidden = true;
    return;
  }
  document.title = `${SOURCE_KEY} — ScrapeX`;
  $("data-source").textContent = SOURCE_KEY;
  $("data-features-scope").textContent = `Saved for ${SOURCE_KEY}`;
  if (SOURCES_TABLE) dressForSources();
  $("data-activities-mode").value = restored.mode;
  sayMode();
  $("data-activities-clear").hidden = chosen.size === 0;

  // SAID, NOT SILENT. grid.js throws on its first line when ui.js is missing,
  // and that is no table and no reason. (A renderer that does not load is said
  // by grid.js itself, in the table's own note.)
  const missing = GRID_NEEDS.filter((name) => !window[name]);
  if (missing.length) {
    show("data-blocked", `The table cannot start: ${missing.join(", ")} did not load. `
      + "Reload the page; if it stays, reinstall the extension.");
    $("grid-note").hidden = true;
    return;
  }

  // RESOLVE THE ADDRESS BEFORE ANYTHING READS ITS GENERATION, and the order is
  // the whole of it. `backendBase()` ACTIVATES the backend the first time it is
  // called, and activating bumps the generation. Reading the number first meant
  // reading 0, asking, and then finding 1 — so the guard decided a different
  // engine was authoritative and returned WITHOUT PAINTING. Every first load did
  // that, in production, for everyone, and no static test saw it (#194).
  const base = await backendBase();
  $("grid").dataset.source = SOURCE_KEY;
  // grid.js reads the host once, as it starts, so the host is set first.
  window.ScrapeXGridHost = Object.freeze({base, loadTable, connect, ...(SOURCES_TABLE
    ? {formatterFor: sourceCell, columnsFixed: true, features: {select: false, rows: false},
       totalLabel: "Total sources",
       partsIn: "source", pinned: {source: "left"}} : {})});
  const script = document.createElement("script");
  script.addEventListener("error", () => {
    show("data-blocked", "The table's script did not load. Reload the page; if it "
      + "stays, reinstall the extension.");
    $("grid-note").hidden = true;
  });
  // connect() runs inside grid.js, before this event. No handle by now means the
  // grid returned before it started.
  script.addEventListener("load", () => {
    if (!grid) show("data-blocked", "The table's script ran but the grid did not start.");
  });
  script.src = "grid.js";
  document.body.append(script);
  loadActivities();
}

$("data-reload").addEventListener("click",
  () => refreshNow("Asking the engine again…", "Could not reload"));
$("data-activities-toggle").addEventListener("click", () => {
  const open = $("data-activities-tree").classList.toggle("hidden") === false;
  $("data-activities-toggle").setAttribute("aria-expanded", String(open));
});
$("data-activities-mode").addEventListener("change", () => {
  sayMode();
  // ONLY WHEN IT CHANGES SOMETHING. Any and All are the same question for one node,
  // so flipping the toggle with nothing or one thing ticked writes the address and
  // asks nothing.
  if (chosen.size > 1) selectionChanged({now: true});
  else writeAddress();
});
$("data-activities-clear").addEventListener("click", () => {
  chosen.clear();
  $("data-activities-tree").querySelectorAll("input[type=checkbox]")
    .forEach((box) => { box.checked = false; });
  selectionChanged({now: true});
});

start();

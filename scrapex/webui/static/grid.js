/* AUTHORED IN design/grid.js, and copied byte-for-byte into
 * scrapex/webui/static/grid.js and extension/grid.js by tools/sync_design_assets.py:
 * the engine's page and the extension's Data page run this same grid.js (#1198).
 *
 * IF THE PATH ABOVE YOUR EDITOR IS NOT design/, THIS IS A GENERATED COPY, and
 * an edit made here is reverted by the next sync without a word. Edit the
 * design/ file and run the tool.
 */
// The Data page grid.
//
// It draws through datagrid.js: Supabase's Data Grid pattern on TanStack Table
// and TanStack Virtual (#1342), which give a three-dot menu on every column
// head, drag to resize, drag to reorder, row grouping and a tree. The owner
// asked for the AG Grid look; the features in those screenshots — set filter,
// row grouping with aggregation, the columns tool panel, Excel export — live in
// ag-grid-enterprise, whose npm licence field reads "Commercial", and he will
// not pay for one. This builds the same shapes on MIT libraries we vendor.
//
// What the renderer does NOT own: meaning. The unit still rides on the price,
// the tax verdict still carries where to read it, and the offer id still opens
// the real history page. Those came from earlier work and survive any renderer
// because these formatters keep them.
(function () {
  "use strict";

  const mount = document.getElementById("grid");
  const note = document.getElementById("grid-note");
  const toolbar = document.getElementById("grid-toolbar");
  const viewport = mount && mount.closest("[data-grid-viewport]");
  if (!mount) return;

  // THE RENDERER IS A MODULE BESIDE THIS FILE, reached from this classic script
  // by import(). Resolved against this script's own address, so the engine's
  // /static/ and the extension's root both find their own copy, and carrying
  // this script's query string keeps the engine's cache-buster on it too. A
  // renderer that does not load is said on the page, by the load below.
  const here = document.currentScript && document.currentScript.src
    ? new URL(document.currentScript.src) : null;
  const rendererUrl = here
    ? new URL("datagrid.js" + here.search, here) : new URL("datagrid.js", document.baseURI);
  let DataGrid = null;
  const rendererReady = import(rendererUrl.href).then((module) => {
    // The page's own handle on the renderer, as the vendored library used to be:
    // the devtools and the tests find the grid on screen through its find().
    // Every grid is built through this same handle, so whatever the page holds
    // there (the tests count constructions through it) sees every one.
    window.ScrapeXDataGrid = module.DataGrid;
    DataGrid = window.ScrapeXDataGrid;
  }, (error) => {
    throw new Error("the grid's library did not load (" + (error && error.message || error) + ")");
  });
  // Handled where it is waited for, in load(); this only stops a rejection the
  // table's own failure got to first from being reported a second time.
  rendererReady.catch(() => {});

  const SOURCE = mount.dataset.source;
  // THE HOST MAY NAME THE ENGINE AND LOAD THE TABLE ITSELF (#1198). The
  // extension's Data page runs this same file from its own origin, where a
  // root-relative path would ask the extension instead of the engine, and it
  // fetches the table through its own guarded request path. The engine's own
  // page names neither, so every path below stays root-relative there and the
  // table is fetched exactly as it always was. Each field is checked on its
  // own, so a partial host, or an element whose id clobbers the name, still
  // gets today's behaviour.
  //
  // THE CONTRACT. `loadTable(path)` is handed a root-relative path, the table
  // route for this source, that may already carry ?fold=1 or ?fold=0 and never
  // carries the base; it answers a promise of the table (a plain answer is
  // accepted too). It is called for the first load, and again, synchronously,
  // inside every refresh. `connect(grid)` is called once, after the first load
  // has been asked for, with a frozen {refresh}: the one thing a host may ask
  // of the grid, which the extension's activity filter uses. The engine's page
  // names no connect, so no refresh exists there.
  const HOST = window.ScrapeXGridHost || {};
  const BASE = typeof HOST.base === "string" ? HOST.base : "";
  const loadTable = typeof HOST.loadTable === "function" ? HOST.loadTable
    : (path) => fetch(BASE + path)
      .then((r) => r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status)));
  const connect = typeof HOST.connect === "function" ? HOST.connect : null;
  const text = (v) => (v === null || v === undefined) ? "" : String(v);
  // One numeric convention across the workspace: comma for thousands and dot
  // for decimals. Stored precision is preserved, never padded or rounded.
  function formatMoney(raw) {
    const s = text(raw);
    if (!s || isNaN(Number(s))) return s;
    const negative = s.startsWith("-");
    const parts = (negative ? s.slice(1) : s).split(".");
    const grouped = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return (negative ? "-" : "") + grouped + (parts[1] ? "." + parts[1] : "");
  }
  // ---- ONE ordering for the whole page ---------------------------------------
  //
  // A library's string sort compares by code unit or with the BROWSER's locale;
  // the previous renderer's called localeCompare with the browser's locale.
  // Here that is en-US, where Arabic has no collation of its own and falls back
  // to the order Unicode happens to store the letters in: ء آ أ إ ا instead of
  // ء أ إ ا آ. Measured on this data, that diverges from Arabic order at the
  // fourth of 616 Madar names. It also has no numeric option, which is why Unit
  // read 10 kg, 12.5 kg, 14.3 kg, 16 kg, 2 kg — while the filter popup listed
  // the SAME column's values 2 kg, 2.5 kg, 2.9 kg, because it did its own
  // sorting with its own rules. One column, two orders, depending where you
  // looked at it.
  //
  // Declaring ar first gives Arabic its collation; Latin ordering comes out
  // byte-for-byte identical to the en collator (checked against the real
  // names), so English readers lose nothing.
  // The renderer's default compare collates the same way (datagrid.js
  // DEFAULT_COLLATOR), for a caller that passes no sorter of its own.
  const COLLATOR = new Intl.Collator(["ar", "en"], {numeric: true});

  /** The value with its whitespace normalised — for COMPARING, never for showing.
   *
   * Scraped text arrives padded: MADAR publishes names carrying up to 17
   * leading spaces, trailing spaces and doubled inner ones, and 23 brand values
   * that are a single space. Sorted raw, those names filed ahead of every other
   * row on the page, ordered by how many spaces they happened to carry — a fact
   * about their padding, not about the products.
   *
   * The record still says what the site said. This page shows and exports the
   * captured value untouched; only the ORDER, and the list of values the filter
   * offers, are computed from this normalised form. (HTML collapses runs when
   * it renders anyway, so a padded cell already looked the same as a clean one —
   * which is exactly why the wrong order had no visible explanation.)
   */
  const collapse = (v) => text(v).replace(/\s+/g, " ").trim();

  /** An anchor that opens someone else's page.
   *
   * target=_blank without rel=noopener hands the opened page a live handle on
   * this one. Every link the grid builds points at a scraped URL, so the pair
   * must never come apart — and it was written out six times, which is six
   * chances for the seventh to be written with the target and without the rel.
   */
  function externalLink(href, className) {
    const link = document.createElement("a");
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    if (className) link.className = className;
    return link;
  }

  // ---- how a column sorts: {value, compare} ----------------------------------
  //
  // `value` reads what a row sorts by and answers undefined for an EMPTY cell;
  // the renderer sorts empties last in both directions, on every column.
  // Without that an ascending sort on a sparse column floods its first screens
  // with blanks — the owner read that, reasonably, as "sorting does not work".
  // `compare` orders two values that are both present, ascending; the renderer
  // reverses it for descending.
  const presentOrEmpty = (value) => value || undefined;

  /** Compare as text, the way this page lists text everywhere else. */
  function textSorter(key) {
    return {value: (row) => presentOrEmpty(collapse(row[key])), compare: COLLATOR.compare};
  }

  // ---- what a column actually READS ------------------------------------------
  //
  // Two columns show something other than their own field, and sorting and
  // filtering were both reading the field.
  //
  // Country prints "United Arab Emirates" and its field holds "AE", so sorting
  // put the UAE second of 169 countries and the filter popup offered a list of
  // ISO codes for rows whose names are the only thing on screen — you had to
  // know the code to filter by a country you could see.
  //
  // Tax prints "Incl. 15%" out of payload.tax_states[tax_ref]; its own field is
  // null on every row. Clicking that header cycled the arrow and moved nothing,
  // and its filter offered exactly one entry: "(Blanks)".
  //
  // One reader, used by the sorter, the filter list and the filter itself, so
  // all three agree with the cell.
  const DISPLAY_VALUE = {
    country_code_alpha2: (row) => text(row.country) || text(row.country_code_alpha2),
    tax: (row) => text(((payload.tax_states || [])[row.tax_ref] || {}).tax_short),
  };

  // Normalised, because this is the value the popup LISTS and the filter then
  // MATCHES — both are comparisons. Two names that differ only by padding are
  // one entry in the list and one tick selects both, while each row still holds
  // and exports the text its own page published.
  function readValue(field, row) {
    const reader = DISPLAY_VALUE[field];
    return collapse(reader ? reader(row) : asText(row[field]));
  }

  // The English unit is a stable key across language switches. Index one
  // row per key so listing or sorting units never scans the table per label.
  const unitRows = new Map();
  function shownValue(field, key, language = nameLang) {
    const row = field === "unit" && unitRows.get(key);
    return row ? unitText(row, language) : key;
  }

  function displaySorter(field) {
    return {value: (row) => presentOrEmpty(readValue(field, row)), compare: COLLATOR.compare};
  }

  /** The number a value STARTS with, for values that are not only a number. */
  function leadingNumber(raw) {
    const match = /^\s*([+-]?\d+(?:\.\d+)?)/.exec(text(raw));
    return match ? Number(match[1]) : NaN;
  }

  /** Order by the number in front, then by the words after it.
   *
   * "+5.00 (+32.3%)" is a sentence about a number. Compared as text the minus
   * is just a character and the digits behind it compare as unsigned
   * magnitudes, so ascending Price change listed the SMALLEST drop first and
   * buried the biggest one at the bottom of the negatives. The same rule fixes
   * measurements: 3.25 kg lands before 3.5 kg, which numeric collation alone
   * gets wrong because it compares the digit runs 25 and 5.
   */
  function compareMeasures(left, right) {
    const leftNumber = leadingNumber(left);
    const rightNumber = leadingNumber(right);
    if (!isNaN(leftNumber) && !isNaN(rightNumber) && leftNumber !== rightNumber) {
      return leftNumber - rightNumber;
    }
    return COLLATOR.compare(left, right);
  }

  function measureSorter(key) {
    return {value: (row) => presentOrEmpty(collapse(row[key])), compare: compareMeasures};
  }

  /** A number, or EMPTY for anything that does not read as one. */
  function numberSorter(key) {
    return {
      value: (row) => {
        const number = parseFloat(String(row[key]));
        return isNaN(number) ? undefined : number;
      },
      compare: (left, right) => left - right,
    };
  }

  /** A number sorter if every value in the column is one, otherwise text.
   *
   * A column is numeric only when NOTHING in it is a word. One real word
   * settles it, because a numeric sorter would send every word to the same
   * place (NaN) and lose their order entirely.
   */
  function sorterFor(key) {
    if (DISPLAY_VALUE[key]) return displaySorter(key);
    let sawNumber = false;
    let sawText = false;
    let everyTextLeadsWithNumber = true;
    for (const row of payload.rows) {
      const value = row[key];
      if (value === "" || value === null || value === undefined) continue;
      if (typeof value === "number") { sawNumber = true; continue; }
      if (typeof value === "string" && !isNaN(Number(value))) { sawNumber = true; continue; }
      sawText = true;
      if (isNaN(leadingNumber(value))) { everyTextLeadsWithNumber = false; break; }
    }
    if (key === "unit") {
      // TanStack caches the keys. Read their words at comparison time, and
      // keep 1,000 pieces after 10 pieces when the column contains measures.
      const compare = everyTextLeadsWithNumber
        ? (a, b) => compareMeasures(a.replaceAll(",", ""), b.replaceAll(",", ""))
        : COLLATOR.compare;
      return {value: textSorter(key).value,
              compare: (a, b) => compare(shownValue(key, a), shownValue(key, b))};
    }
    if (sawText) return everyTextLeadsWithNumber ? measureSorter(key) : textSorter(key);
    return sawNumber ? numberSorter(key) : textSorter(key);
  }

  const GRID_MIN_COLUMN_WIDTH = 128;
  // The widths the owner chose (by dragging an edge or by auto-fit), kept per
  // source so they survive a reload. WIDTH only, never VISIBLE: which columns
  // exist and which are shown is the SERVER's answer, and a browser-side copy
  // of that would be a second source of truth that could hide a column for good.
  const WIDTHS_KEY = "scrapex-grid-widths-v1-" + SOURCE;
  const materialIcon = window.ScrapeXUI.icon;
  const materialIconElement = window.ScrapeXUI.iconNode;

  // Functions, not markup: the renderer asks for a fresh node per header.
  const FILTER_ICON = () => materialIconElement("material-filter-list", "material-filter-icon");
  const MENU_ICON = () => materialIconElement("material-more-vert", "material-menu-icon");
  const SORT_ICON = () => materialIconElement("material-arrow-upward", "material-sort-icon");

  // ---- active filters, and the line that reports them ----------------------
  // Kept here rather than inside the renderer so the page can SAY what is being
  // filtered. A grid that quietly shows fewer rows than it has is the same
  // failure as a filter that vanishes: the reader cannot tell.
  const active = new Map();
  let table = null;
  let payload = null;
  // Settles when the table on screen has been BUILT, which the renderer
  // announces on the turn after it is constructed.
  let tableReady = Promise.resolve();

  // Which features are on, per SOURCE. A commodity table and a shop table do
  // not want the same shape, so one global preference would be wrong for one of
  // them. localStorage rather than the database: this is how a table is DRAWN,
  // not what it means, and it should not survive into an export or a backup.
  // v2: the key is versioned because the defaults changed. A preference saved
  // under the old defaults would keep showing stripes the owner never asked
  // for, and "clear your browser storage" is not an answer.
  const FEATURE_KEY = "scrapex-features-v2-" + (mount.dataset.source || "");
  // Defaults chosen to leave the table looking EXACTLY as it did: no stripes,
  // no extra columns, standard spacing. Grouping is the one thing on by
  // default, and only where the server found something to group.
  const DEFAULT_FEATURES = {tree: true, rows: true, select: true, statusbar: true,
                            totals: false, rownum: false, compact: false,
                            wrap: false, stripe: false};
  let features = Object.assign({}, DEFAULT_FEATURES);
  // WHICH columns group the table, from outermost to innermost. Per source,
  // because the useful hierarchy for a fuel table (material, then country) is
  // not the useful hierarchy for a shop. The older preference was one plain
  // string; read it as a one-level group so the upgrade does not discard it.
  // v2: the vocabulary sweep renamed the columns these hold.
  const GROUP_KEY = "scrapex-groupby-v2-" + (mount.dataset.source || "");
  const TREE_KEY = "scrapex-treeby-v2-" + (mount.dataset.source || "");
  let groupedBy = [];
  let treeBy = "";
  function readGroups(raw) {
    if (!raw) return [];
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        return [...new Set(parsed.filter((field) => typeof field === "string" && field))];
      }
    } catch (err) { /* the old value was deliberately not JSON */ }
    return [raw];
  }
  try {
    groupedBy = readGroups(localStorage.getItem(GROUP_KEY) || "");
    treeBy = localStorage.getItem(TREE_KEY) || "";
  } catch (err) { groupedBy = []; treeBy = ""; }
  try {
    const saved = JSON.parse(localStorage.getItem(FEATURE_KEY) || "null");
    if (saved) features = Object.assign(features, saved);
  } catch (err) { /* a corrupt preference must not stop the table loading */ }

  function rememberChoice(key, value) {
    try {
      if (value) localStorage.setItem(key, value);
      else localStorage.removeItem(key);
    } catch (err) { /* private mode: it still works, it just forgets */ }
  }

  function rememberGroups() {
    rememberChoice(GROUP_KEY, groupedBy.length ? JSON.stringify(groupedBy) : "");
  }

  function setGroup(field) {
    if (!field) groupedBy = [];
    else if (groupedBy.includes(field)) {
      groupedBy = groupedBy.filter((groupField) => groupField !== field);
    } else {
      groupedBy = groupedBy.concat(field);
    }
    // A grouped tree would show synthetic bands over rows that are already
    // nested — two hierarchies stacked, neither readable. Choosing one turns
    // the other off, visibly, rather than rendering the collision.
    if (groupedBy.length) { treeBy = ""; rememberChoice(TREE_KEY, ""); }
    rememberGroups();
    build();
  }

  function setTree(field) {
    treeBy = field || "";
    if (treeBy) { groupedBy = []; rememberGroups(); }
    rememberChoice(TREE_KEY, treeBy);
    build();
  }

  /** Fold flat rows into parent -> children on one column's value.
   *
   * The parent is a HEADING, not a promoted row: it carries the shared value
   * and a count, and every other cell is empty. Promoting the set's first row
   * instead — which is what this did first — made Andorra the face of DIESEL:
   * one arbitrary country's price sat on the branch as if it stood for all 169,
   * and that country then vanished from the list of children. An empty cell says
   * "no value here"; a real value in a heading row says something false.
   *
   * A value with a single row is left flat. A branch with one child is one more
   * click to see exactly what was already visible.
   */
  function nest(rows, field) {
    const buckets = new Map();
    rows.forEach((row) => {
      // The same reader the sorter and the filter use, for both of its jobs.
      // It normalises, so "Putty" and "   Putty" are one branch rather than the
      // padding making a claim about the catalogue; and it reads what the CELL
      // shows, so nesting by Tax — whose own field is null on every row and
      // whose text comes from tax_states[tax_ref] — no longer buckets the whole
      // table under one blank heading.
      const key = readValue(field, row);
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(row);
    });
    const out = [];
    let nested = false;
    buckets.forEach((set, key) => {
      if (set.length === 1) { out.push(set[0]); return; }
      nested = true;
      const parent = {_children: set, _branch: set.length};
      parent[field] = key;
      // The same parent survives a switch in either direction.
      if (field === "unit") parent.unit_ar = shownValue(field, key, "ar");
      out.push(parent);
    });
    return nested ? out : [];      // nothing to nest is not a tree
  }

  // FOUND BY THE LINTER, LEFT IN ON PURPOSE. Nothing calls hide(), and once it
  // is removed nothing calls remember() either -- the whole "hide a column on
  // the server" chain is unreachable, while line 2922 still describes
  // "Choose Columns -> hide" as a thing the owner can do. Deleting two working
  // functions that implement a documented behaviour is a decision about the
  // PRODUCT, not a lint fix, so the gate is told to allow it and the question
  // is written down here where whoever answers it will be standing.
  // eslint-disable-next-line no-unused-vars
  function hide(field) {
    // Server only. A local column.hide() would persist in the browser and then
    // outvote the server for ever.
    remember(field, true).then(() => location.reload());
  }

  function saveFeatures() {
    try { localStorage.setItem(FEATURE_KEY, JSON.stringify(features)); }
    catch (err) { /* private mode: the table still works, it just forgets */ }
  }

  // A value the source left empty is still a value. 3,325 of Madar's 3,417 rows
  // have no Unit, and a popup that quietly omitted them turned "keep everything
  // except 2 kg" into a table of 88 rows — the blanks were not deselected, they
  // were never selectABLE. Blanks travel as "" and are shown under a name.
  const BLANK_VALUE = "";
  const BLANK_LABEL = "(Blanks)";
  const asText = (v) => (v === null || v === undefined) ? BLANK_VALUE : String(v);

  function applyFilters() {
    if (!table) return;
    // A FUNCTION filter, not a library's strict "in". An "in" compares with
    // indexOf — strict equality — against the popup's list, and everything the
    // popup holds is a string. So a numeric cell never matched its own value:
    // ticking 2 in Observations (115 rows carry it) filtered the table down to
    // nothing, and the same was true of Price, Min price and Max price.
    // Comparing as text on both sides is what the popup already promises.
    //
    // A BRANCH is kept when any of its children match, and its children are
    // narrowed to those that do: the renderer filters from the leaves up.
    // Nesting builds parent rows that carry only the nested column, so every
    // other column reads blank on them, and testing the parent alone once took
    // 3,417 rows down to "0 of 19" with every matching row off screen.
    table.setFilter([...active].map(([field, f]) => {
      if (!f.values) return {field, type: "like", value: f.text};
      const wanted = new Set(f.values.map(asText));
      return {field, test: (row) => wanted.has(readValue(field, row))};
    }));
    describe();
    paintChips();
  }

  function describe() {
    if (!table || !note) return;
    const shown = table.getDataCount("active");
    const all = table.getDataCount();
    const details = [];
    // The total already lives in the table footer. Repeat it below only when a
    // filter changes its meaning and the reader needs the before/after count.
    if (active.size) {
      details.push(shown.toLocaleString() + " of " + all.toLocaleString() + " rows");
    }
    if (payload && payload.truncated) {
      // Never let a prefix look like the whole. The filters below can only see
      // what was loaded, and the reader is told so plainly.
      details.push("Loaded " + payload.returned.toLocaleString() + " of " +
                   payload.total.toLocaleString() + "; filters search only what is loaded");
    }
    note.textContent = details.join(" — ");
    note.hidden = details.length === 0;
  }

  function paintChips() {
    const bar = document.getElementById("grid-chips");
    if (!bar) return;
    bar.replaceChildren();
    if (!active.size) return;
    active.forEach((f, field) => {
      const column = (payload.columns.find((c) => c.key === field) || {}).label || field;
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip pill";
      const label = document.createElement("span");
      // One chosen value is worth NAMING. "Unit: 1 selected" tells the reader
      // that something is filtered but not what, which is half a chip.
      const what = !f.values ? "contains " + f.text
        : f.values.length === 1
          ? "is " + (f.values[0] === BLANK_VALUE ? BLANK_LABEL : shownValue(field, f.values[0]))
          : f.values.length.toLocaleString() + " selected";
      label.textContent = column + ": " + what;
      chip.append(label);
      chip.insertAdjacentHTML("beforeend", materialIcon("material-close", "inline-icon"));
      chip.title = "Remove this filter";
      chip.addEventListener("click", () => { active.delete(field); applyFilters(); });
      bar.append(chip);
    });
    const clear = document.createElement("button");
    clear.type = "button";
    clear.className = "chip";
    clear.textContent = "Clear all";
    clear.addEventListener("click", () => { active.clear(); applyFilters(); });
    bar.append(clear);
  }

  // ---- the filter popup: search, select all, checkboxes ---------------------
  // The shape the owner asked for by picture. Neither renderer this grid has
  // had offers a set filter, so it is built here — which also means its wording
  // and its behaviour are ours, instead of inherited from a library's defaults.
  // The renderer calls this with (event, column) and shows what it returns; it
  // also closes it on Escape and on a click outside it.
  function filterPopup(event, column) {
    const field = column.getField();
    const box = document.createElement("div");
    box.className = "setfilter";

    // Every value as TEXT, blanks included and listed first under their own
    // name, so the list accounts for every row in the column rather than for
    // the rows that happen to be filled in.
    const seen = new Set(payload.rows.map((r) => readValue(field, r)));
    const hasBlank = seen.delete(BLANK_VALUE);
    const labelOf = (v) => v === BLANK_VALUE ? BLANK_LABEL : shownValue(field, v);
    const values = [...seen].sort((a, b) => COLLATOR.compare(labelOf(a), labelOf(b)));
    if (hasBlank) values.unshift(BLANK_VALUE);

    const search = document.createElement("input");
    search.type = "search";
    search.placeholder = "Search…";
    search.setAttribute("aria-label", "Search values");
    box.append(search);

    const list = document.createElement("div");
    list.className = "setfilter-list";
    box.append(list);

    const chosen = new Set(active.get(field) && active.get(field).values
      ? active.get(field).values.map(asText) : values);

    const actions = document.createElement("div");
    actions.className = "setfilter-actions";
    const count = document.createElement("p");
    count.className = "hint setfilter-count";
    count.setAttribute("role", "status");
    const apply = document.createElement("button");
    apply.type = "button";
    apply.textContent = "Apply";
    const reset = document.createElement("button");
    reset.type = "button";
    reset.className = "ghost";
    reset.textContent = "Clear";
    actions.append(apply, reset);

    function row(label, checked, onChange, strong) {
      const line = document.createElement("label");
      line.className = "setfilter-row" + (strong ? " strong" : "");
      const tick = document.createElement("input");
      tick.type = "checkbox";
      tick.checked = checked;
      tick.addEventListener("change", () => onChange(tick.checked));
      const span = document.createElement("span");
      span.dir = "auto";                       // scraped values are DATA
      span.textContent = label;
      line.append(tick, span);
      return line;
    }

    // The head checkbox has to ANSWER for the boxes under it. It did not: every
    // value row wrote to `chosen` and re-drew nothing, so "(Select all)" still
    // read as ticked with half the list unticked beneath it. Now it is synced
    // in place — not by re-rendering, which would throw away the scroll
    // position and the search focus mid-choice.
    let master = null;
    let shown = values;

    function syncHead() {
      const ticked = shown.reduce((n, v) => n + (chosen.has(v) ? 1 : 0), 0);
      if (master) {
        master.checked = shown.length > 0 && ticked === shown.length;
        master.indeterminate = ticked > 0 && ticked < shown.length;
      }
      // A filter that selects nothing would empty the table and say only "0 of
      // 3,417" — refusing it is kinder than performing it.
      apply.disabled = chosen.size === 0;
      apply.title = chosen.size === 0
        ? "Tick at least one value" : "";
      count.textContent = chosen.size === values.length
        ? "All " + values.length.toLocaleString() + " values"
        : chosen.size.toLocaleString() + " of " +
          values.length.toLocaleString() + " selected";
    }

    function render() {
      const needle = search.value.trim().toLowerCase();
      shown = needle
        ? values.filter((v) => labelOf(v).toLowerCase().includes(needle))
        : values;
      list.replaceChildren();
      const head = row(needle ? "(Select all search results)" : "(Select all)",
                       false, (on) => {
        shown.forEach((v) => on ? chosen.add(v) : chosen.delete(v));
        render();
      }, true);
      master = head.querySelector("input");
      list.append(head);
      // Bounded on purpose: a menu of 3,000 product names is a list nobody
      // scrolls. Search narrows it; the count says what is hidden.
      shown.slice(0, 500).forEach((v) => list.append(
        row(labelOf(v), chosen.has(v), (on) => {
          on ? chosen.add(v) : chosen.delete(v);
          syncHead();
        })));
      if (shown.length > 500) {
        const more = document.createElement("p");
        more.className = "hint";
        more.textContent = (shown.length - 500).toLocaleString() +
          " more — type to narrow the list";
        list.append(more);
      }
      if (!shown.length) {
        const none = document.createElement("p");
        none.className = "hint";
        none.textContent = "No value matches this search.";
        list.append(none);
      }
      syncHead();
    }

    // TYPING EMPTIES THE SELECTION (the owner's ask, 2026-07-28). Searching used
    // to narrow only what was DRAWN: the two matching values sat in front of you
    // with every unseen value still ticked behind them, so Apply filtered
    // nothing at all and the box looked broken. Entering a search now means
    // "start from nothing and pick out of these". Emptying the box again puts
    // back what was ticked before it, so a mistyped search costs nothing —
    // unless something was picked while searching, which is an answer, not an
    // accident, and is kept.
    let searching = false;
    let beforeSearch = null;
    search.addEventListener("input", () => {
      const now = search.value.trim() !== "";
      if (now && !searching) {
        beforeSearch = new Set(chosen);
        chosen.clear();
      } else if (!now && searching) {
        if (!chosen.size && beforeSearch) beforeSearch.forEach((v) => chosen.add(v));
        beforeSearch = null;
      }
      searching = now;
      render();
    });
    render();

    apply.addEventListener("click", () => {
      if (!chosen.size) return;
      if (chosen.size === values.length) active.delete(field);
      else active.set(field, {values: [...chosen]});
      applyFilters();
      document.body.click();          // dismiss the popup
    });
    reset.addEventListener("click", () => {
      active.delete(field);
      applyFilters();
      document.body.click();
    });
    box.append(count, actions);
    return box;
  }

  // ---- the three-dot menu ---------------------------------------------------
  function menuLabel(iconName, labelText) {
    const label = document.createElement("span");
    label.className = "grid-menu-label";
    const words = document.createElement("span");
    words.textContent = labelText;
    // "" means "no icon here" — pinMenu marks the ACTIVE pin state with a
    // check and leaves the others blank. The strict icon validator rightly
    // rejects an empty NAME, but rejecting it here threw inside columnMenu
    // and took the whole three-dot menu down with it, on every column. A
    // spacer keeps the blank rows aligned with their iconed siblings.
    const glyph = iconName
      ? materialIconElement(iconName, "grid-menu-icon")
      : Object.assign(document.createElement("span"),
                      {className: "sx-icon material-icon grid-menu-icon"});
    label.append(glyph, words);
    return label;
  }

  function pinMenu(field) {
    const side = pinned.get(field) || "";
    return [
      {label: menuLabel(side ? "" : "material-check", "No Pin"), action: () => setPinned(field, "")},
      {label: menuLabel(side === "left" ? "material-check" : "", "Pin Left"),
       action: () => setPinned(field, "left")},
      {label: menuLabel(side === "right" ? "material-check" : "", "Pin Right"),
       action: () => setPinned(field, "right")},
    ];
  }

  function columnMenu(event, column) {
    const field = column.getField();
    const title = text(column.getDefinition().title || field);
    const groupLevel = groupedBy.indexOf(field);
    const groupLabel = groupLevel >= 0
      ? "Remove " + title + " from Row Groups"
      : groupedBy.length
        ? "Add " + title + " as Group Level " + (groupedBy.length + 1)
        : "Group by " + title;
    const menu = [
      {label: menuLabel("material-arrow-upward", "Sort Ascending"),
       action: () => table.setSort(field, "asc")},
      {label: menuLabel("material-arrow-downward", "Sort Descending"),
       action: () => table.setSort(field, "desc")},
      {separator: true},
      {label: menuLabel("material-push-pin", "Pin Column"), menu: pinMenu(field)},
      {separator: true},
      // The owner's wording.
      {label: menuLabel("material-fit-screen", "Auto-fit column width"), action: () => autosize(field)},
      {label: menuLabel("material-unfold-more", "Auto-fit all column widths"), action: autosizeAll},
      {separator: true},
      {label: menuLabel(groupLevel >= 0 ? "material-check" : "material-view-stream", groupLabel),
       action: () => setGroup(field), disabled: !features.tree},
    ];
    if (groupedBy.length) {
      menu.push({label: menuLabel("material-view-stream", "Un-Group All"),
                 action: () => setGroup("")});
    }
    menu.push(
      {label: menuLabel(treeBy === field ? "material-check" : "material-account-tree", "Nest rows by this column"),
       action: () => setTree(treeBy === field ? "" : field), disabled: !features.rows},
      {separator: true},
      {label: menuLabel("material-view-column", "Choose Columns"), action: openColumnChooser},
      {label: menuLabel("material-restart-alt", "Reset Columns"), action: resetColumns}
    );
    if (groupedBy.length) {
      menu.push(
        {label: menuLabel("material-unfold-more", "Expand All Row Groups"),
         action: () => setAllGroupsOpen(true)},
        {label: menuLabel("material-unfold-less", "Collapse All Row Groups"),
         action: () => setAllGroupsOpen(false)}
      );
    }
    return menu;
  }

  function setAllGroupsOpen(open) {
    if (!table) return;
    table.setAllGroupsOpen(open);
  }

  // Pinning is per session. A map keeps left and right distinct, and build()
  // hands each pinned column its side.
  const pinned = new Map();
  // The record of DECISIONS: a column the owner auto-fitted or dragged. A column
  // in it is built at that width with widthGrow 0, so no layout pass may spend
  // it; every other column shares whatever width is left.
  const widths = new Map();
  try {
    const saved = JSON.parse(localStorage.getItem(WIDTHS_KEY) || "null");
    if (saved && typeof saved === "object") {
      Object.entries(saved).forEach(([field, width]) => {
        if (Number.isFinite(width) && width > 0) widths.set(field, width);
      });
    }
  } catch (err) { /* a corrupt preference must not stop the table loading */ }
  // Carried across build()'s destroy/recreate, in initialSort's own shape.
  let sorters = [];

  function saveWidths() {
    rememberChoice(WIDTHS_KEY, widths.size ? JSON.stringify(Object.fromEntries(widths)) : "");
  }

  function setPinned(field, side) {
    side ? pinned.set(field, side) : pinned.delete(field);
    build();
  }

  // Fit a column to whichever is wider: its data on screen or its complete
  // header — the title and every control beside it, with their gaps and the
  // header's padding — so an auto-fitted column never ellipsises its own title.
  // The measured number is recorded as the owner's width, so a later layout
  // pass treats it as a decision rather than as flex.
  function autosizeColumns(fields) {
    if (!table) return;
    // A HIDDEN column cannot be measured: nothing of it is drawn, so its width
    // would come back as the floor and then be RECORDED as a width the owner
    // had chosen. So "Auto-fit all column widths" once pinned the hidden AR name
    // column at 128 while every column beside it went to 182 and beyond, and
    // switching the language later revealed "Pr…" sitting among them: the
    // owner's report, on GPP_ENERGY, reproduced exactly. A column nobody can
    // see is left alone, keeping its flexible width until it is on screen and
    // can answer for itself.
    const measurable = fields.filter((field) => {
      const column = table.getColumn(field);
      return column && column.isVisible() &&
             column.getDefinition().resizable !== false;
    });
    if (!measurable.length) return;
    measurable.forEach((field) => {
      widths.set(field, Math.max(GRID_MIN_COLUMN_WIDTH,
                                 table.getColumn(field).measureContentWidth()));
    });
    saveWidths();
    // A rebuild, not a redraw: the measured widths enter the column
    // DEFINITIONS (width + widthGrow 0), where no layout pass can undo them.
    build();
  }
  function autosize(field) { autosizeColumns([field]); }
  function autosizeAll() {
    if (!table) return;
    autosizeColumns(table.getColumns().map((column) => column.getField()).filter(Boolean));
  }

  let chooserSaveQueue = Promise.resolve();
  let chooserSaveError = null;

  function updateFields(body) {
    chooserSaveQueue = chooserSaveQueue.catch(() => {}).then(async () => {
      const response = await fetch(BASE + "/api/fields/" + encodeURIComponent(SOURCE), {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      chooserSaveError = null;
      return response.json();
    }).catch((error) => {
      chooserSaveError = error;
      throw error;
    });
    return chooserSaveQueue;
  }

  function openColumnChooser() {
    const existing = document.querySelector(".column-chooser-backdrop");
    if (existing) {
      const search = existing.querySelector("input[type=search]");
      if (search) search.focus();
      return;
    }

    let fields = [];
    let draggedKey = "";
    let dirty = false;
    let closing = false;
    chooserSaveQueue = Promise.resolve();
    chooserSaveError = null;

    const backdrop = document.createElement("div");
    backdrop.className = "column-chooser-backdrop";
    const panel = document.createElement("aside");
    panel.className = "column-chooser";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    panel.setAttribute("aria-labelledby", "column-chooser-title");

    const header = document.createElement("header");
    header.className = "column-chooser-header";
    const heading = document.createElement("h2");
    heading.id = "column-chooser-title";
    heading.textContent = "Choose Columns";
    const closeButton = document.createElement("button");
    closeButton.type = "button";
    closeButton.className = "column-chooser-close";
    closeButton.setAttribute("aria-label", "Close column chooser");
    closeButton.append(materialIconElement("material-close", "column-chooser-icon"));
    header.append(heading, closeButton);

    const controls = document.createElement("div");
    controls.className = "column-chooser-controls";
    const selectAll = document.createElement("input");
    selectAll.type = "checkbox";
    selectAll.setAttribute("aria-label", "Show all columns");
    const searchBox = document.createElement("label");
    searchBox.className = "column-chooser-search";
    searchBox.append(materialIconElement("material-search", "column-chooser-icon"));
    const search = document.createElement("input");
    search.type = "search";
    search.placeholder = "Search columns";
    search.setAttribute("aria-label", "Search columns");
    searchBox.append(search);
    controls.append(selectAll, searchBox);

    // TWO zones, because the owner's question about a field is not "is it
    // ticked" but "where does it live": in the table, or in the record's
    // details. Dragging between them IS the move (and the checkbox stays as
    // its keyboard-and-screen-reader equivalent, never a second mechanism —
    // both write the same is_hidden through the same endpoint).
    const list = document.createElement("div");
    list.className = "column-chooser-list";
    list.setAttribute("role", "list");
    const zones = {};
    for (const [zone, title, hint] of [
      ["table", "In the table", "Columns of the grid, in this order."],
      ["details", "In the details", "Shown under the table when a row is selected."],
    ]) {
      const section = document.createElement("section");
      section.className = "column-chooser-zone";
      section.dataset.zone = zone;
      const label = document.createElement("h3");
      label.textContent = title;
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent = hint;
      const body = document.createElement("div");
      body.className = "column-chooser-zone-body";
      body.dataset.zoneBody = zone;
      section.append(label, note, body);
      list.append(section);
      zones[zone] = body;
    }
    // MORE zones, for facts he can make columns. Sika's shop publishes no facets,
    // so none of its 18 attribute codes could ever rise until he could tick one —
    // the machine was never the obstacle, the owner just had no say in it.
    //
    // ONE ZONE PER KIND OF FACT, each with the one sentence true of its rows, because a
    // tick does a different thing to each (#1828). A detail becomes a column of the table
    // and the export. A site filter is a column of the export already
    // (reports._with_axis_columns prints every one) and becomes a column of the table
    // too. An axis becomes a column of the export only: the table's site-named columns
    // are read from the details alone (reports._filter_values). The engine offers an
    // axis only where a tick prints it (fields.promotable_axes asks the export), so the
    // axis sentence holds for every row it heads.
    const PROMOTE_KINDS = [
      {kind: "detail", title: "Details you can promote",
       hint: "Facts this source publishes. Tick one to make it a column of the table and " +
             "the export; untick it to send it back."},
      {kind: "filter", title: "Site filters you can promote",
       hint: "Filters the shop offers on its listing pages. The export has each as a " +
             "column already. Tick one to make it a column of the table too; untick it " +
             "to take it out of the table, and the export keeps it."},
      {kind: "axis", title: "Variation axes you can promote",
       hint: "What the shop varies a product by. Tick one to make it a column of the " +
             "export; untick it to send it back. The table draws no axis as a column."},
    ];
    const kindOf = (attribute) => (attribute.kind === "axis" ? "axis"
      : attribute.by_the_site ? "filter" : "detail");
    const promoteZones = PROMOTE_KINDS.map(({kind, title, hint}) => {
      const section = document.createElement("section");
      section.className = "column-chooser-zone";
      section.dataset.zone = "promote";
      section.dataset.kind = kind;
      section.hidden = true;
      const heading = document.createElement("h3");
      heading.textContent = title;
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent = hint;
      const body = document.createElement("div");
      body.className = "column-chooser-zone-body";
      section.append(heading, note, body);
      list.append(section);
      return {kind, section, body};
    });

    function renderPromotable(attributes) {
      const offer = attributes || [];
      for (const zone of promoteZones) {
        zone.body.replaceChildren();
        zone.section.hidden = !offer.some((attribute) => kindOf(attribute) === zone.kind);
      }
      for (const attribute of offer) {
        const row = document.createElement("label");
        // Its OWN grid. .column-chooser-row lays out three tracks for a row
        // that drags — checkbox, a 2rem handle, then the name — and these rows
        // have no handle, so the label was being squeezed into the 2rem track
        // and printed straight over the count beside it ("Image577 of 763").
        row.className = "column-chooser-row column-chooser-promote-row";
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = !!attribute.promoted;
        const name = document.createElement("span");
        name.className = "column-chooser-name";
        name.dir = "auto";
        name.textContent = attribute.label;
        // The count BEFORE the choice: an attribute two products carry is a
        // column of blanks, and that is worth seeing in advance, not after.
        const count = document.createElement("span");
        count.className = "muted column-chooser-count";
        count.textContent = `${attribute.products} of ${attribute.of_products}`;
        box.addEventListener("change", () => {
          box.disabled = true;
          status.textContent = "Saving…";
          fetch(BASE + "/api/promotable/" + encodeURIComponent(SOURCE), {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({attribute_code: attribute.attribute_code,
                                  promote: box.checked}),
          }).then((response) => {
            if (!response.ok) throw new Error("promote failed");
            return response.json();
          }).then((body) => {
            dirty = true;
            attribute.promoted = box.checked;
            renderPromotable(body.attributes);
            status.textContent = "Saved. Close to refresh the grid.";
          }).catch(() => {
            box.checked = !box.checked;
            status.textContent = "Could not change that column. Try again.";
          }).finally(() => { box.disabled = false; });
        });
        row.append(box, name, count);
        promoteZones.find((zone) => zone.kind === kindOf(attribute)).body.append(row);
      }
    }

    const status = document.createElement("p");
    status.className = "column-chooser-status muted";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    status.textContent = "Loading columns…";

    // A FAILED READ SAYS SO. These lists are the only control for each site facet the
    // table no longer draws (#1828), and a 500 read as an empty list hid them with no
    // word, as a rejection did (#2140's merge gate). The columns' own read can answer
    // second, so it keeps this sentence rather than writing over it.
    const PROMOTE_FAILED = "Could not load the details, site filters and variation " +
      "axes you can promote. To try again, close Choose Columns and open it again.";
    let promoteFailed = false;
    fetch(BASE + "/api/promotable/" + encodeURIComponent(SOURCE))
      .then((response) => response.ok ? response.json()
        : Promise.reject(new Error("HTTP " + response.status)))
      .then((body) => renderPromotable(body.attributes))
      .catch(() => {
        promoteZones.forEach((zone) => { zone.section.hidden = true; });
        promoteFailed = true;
        status.textContent = PROMOTE_FAILED;
      });

    panel.append(header, controls, list, status);
    backdrop.append(panel);
    document.body.append(backdrop);

    // The table's own columns: those it draws, those he moved out of it to the record, and
    // a detail he promoted and then hid, which the record still shows in its own group.
    const tableOwn = [...payload.columns, ...(payload.moved_to_details || []),
                      ...(payload.hidden_promoted || [])];

    function fieldLabel(field) {
      const tableColumn = tableOwn.find((column) => column.key === field.field_key);
      const raw = text(field.display_name || (tableColumn && tableColumn.label) ||
                       field.label || field.original_name || field.field_key);
      // Hidden columns are absent from payload.columns, and many connectors use
      // machine keys as their original names. Humanise only that fallback; an
      // explicit display name remains exactly what the owner wrote.
      if (field.display_name || tableColumn) return raw;
      return raw.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
    }

    // The chooser lists the table's own columns. A key kept only for the export (a publish
    // registers every column it wrote) is the panel's Columns list's to offer: here it sat
    // under «In the table», which does not draw it (#1828).
    const onScreen = new Set(tableOwn.map((column) => column.key));
    const listed = () => fields.filter((field) => onScreen.has(field.field_key));

    function syncMasterCheckbox() {
      const shown = listed();
      const visible = shown.filter((field) => !field.is_hidden).length;
      selectAll.checked = shown.length > 0 && visible === shown.length;
      selectAll.indeterminate = visible > 0 && visible < shown.length;
    }

    function saySaving(promise) {
      status.textContent = "Saving…";
      promise.then(() => {
        if (!chooserSaveError) status.textContent = "Saved. Close to refresh the grid.";
      }).catch(() => {
        status.textContent = "Could not save the column changes. Try again.";
      });
    }

    function saveOrder() {
      dirty = true;
      saySaving(updateFields({order: fields.map((field) => field.field_key)}));
    }

    function moveField(key, targetKey, after) {
      if (!key || key === targetKey) return;
      const from = fields.findIndex((field) => field.field_key === key);
      if (from < 0) return;
      const moved = fields.splice(from, 1)[0];
      let to = fields.findIndex((field) => field.field_key === targetKey);
      if (to < 0) { fields.splice(from, 0, moved); return; }
      if (after) to += 1;
      fields.splice(to, 0, moved);
      saveOrder();
      render();
    }

    function moveToZone(key, zone) {
      const field = fields.find((item) => item.field_key === key);
      if (!field) return;
      const hidden = zone === "details";
      if (field.is_hidden === hidden) return;
      field.is_hidden = hidden;
      dirty = true;
      syncMasterCheckbox();
      saySaving(updateFields({field_key: key, hidden}));
      render();
    }

    function render() {
      const query = search.value.trim().toLocaleLowerCase();
      Object.values(zones).forEach((body) => body.replaceChildren());
      const matching = listed().filter((field) =>
        !query || fieldLabel(field).toLocaleLowerCase().includes(query));
      matching.forEach((field) => {
        const row = document.createElement("div");
        row.className = "column-chooser-row";
        row.dataset.field = field.field_key;
        row.draggable = true;
        row.setAttribute("role", "listitem");

        const visible = document.createElement("input");
        visible.type = "checkbox";
        visible.checked = !field.is_hidden;
        visible.setAttribute("aria-label", "Keep " + fieldLabel(field) + " in the table");
        visible.addEventListener("change", () =>
          moveToZone(field.field_key, visible.checked ? "table" : "details"));

        const handle = document.createElement("button");
        handle.type = "button";
        handle.className = "column-chooser-handle";
        handle.setAttribute("aria-label", "Move " + fieldLabel(field));
        handle.title = "Drag to reorder, or between the two lists to move this "
          + "field. Keyboard: Arrow Up/Down to reorder, Arrow Left/Right to move.";
        handle.append(materialIconElement("material-drag-indicator", "column-chooser-icon"));
        handle.addEventListener("keydown", (event) => {
          // Across the zones with Left/Right — the same move the drag makes,
          // for a keyboard. A control only a mouse can reach is not a control.
          if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
            event.preventDefault();
            moveToZone(field.field_key, event.key === "ArrowLeft" ? "table" : "details");
            return;
          }
          if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
          event.preventDefault();
          // One press is one move he can see: the row passes the row drawn beside it in
          // its own list. A key this dialog does not draw (one kept for the export, a
          // row the search hides, a row of the other list) keeps its place in the saved
          // order, and a press at either end of the list saves nothing (#1828).
          const drawn = [...zones[field.is_hidden ? "details" : "table"]
            .querySelectorAll(".column-chooser-row")];
          const at = drawn.findIndex((item) => item.dataset.field === field.field_key);
          const target = at < 0 ? null : drawn[at + (event.key === "ArrowUp" ? -1 : 1)];
          if (!target) return;
          moveField(field.field_key, target.dataset.field, event.key === "ArrowDown");
          const movedHandle = [...list.querySelectorAll(".column-chooser-row")]
            .find((item) => item.dataset.field === field.field_key)?.querySelector("button");
          if (movedHandle) movedHandle.focus();
        });

        const name = document.createElement("span");
        name.className = "column-chooser-name";
        name.textContent = fieldLabel(field);
        row.append(visible, handle, name);
        row.addEventListener("dragstart", (event) => {
          draggedKey = field.field_key;
          row.classList.add("is-dragging");
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/plain", draggedKey);
        });
        row.addEventListener("dragover", (event) => {
          if (!draggedKey || draggedKey === field.field_key) return;
          event.preventDefault();
          row.classList.toggle("drop-after", event.clientY > row.getBoundingClientRect().top + row.offsetHeight / 2);
          row.classList.toggle("drop-before", !row.classList.contains("drop-after"));
        });
        row.addEventListener("dragleave", () => row.classList.remove("drop-before", "drop-after"));
        row.addEventListener("drop", (event) => {
          event.preventDefault();
          const after = event.clientY > row.getBoundingClientRect().top + row.offsetHeight / 2;
          const dragged = fields.find((item) => item.field_key === draggedKey);
          const key = draggedKey;
          draggedKey = "";
          if (dragged && dragged.is_hidden !== field.is_hidden) {
            // Dropped among the OTHER zone's rows: that is the move, and the
            // position within the zone follows from the order save below.
            moveToZone(key, field.is_hidden ? "details" : "table");
          }
          moveField(key, field.field_key, after);
        });
        row.addEventListener("dragend", () => {
          draggedKey = "";
          list.querySelectorAll(".column-chooser-row").forEach((item) =>
            item.classList.remove("is-dragging", "drop-before", "drop-after"));
        });
        zones[field.is_hidden ? "details" : "table"].append(row);
      });
      for (const [zone, body] of Object.entries(zones)) {
        if (body.children.length) continue;
        const empty = document.createElement("p");
        empty.className = "column-chooser-empty muted";
        empty.textContent = query ? "No columns match this search."
          : zone === "details" ? "Drag a column here to move it out of the table."
          : "Every column is in the details.";
        body.append(empty);
      }
      syncMasterCheckbox();
    }

    // Dropping on the ZONE (not on a row) is how an empty list — and the space
    // below the last row — accepts a field.
    for (const [zone, body] of Object.entries(zones)) {
      body.addEventListener("dragover", (event) => {
        if (!draggedKey) return;
        event.preventDefault();
        body.classList.add("is-drop-target");
      });
      body.addEventListener("dragleave", () => body.classList.remove("is-drop-target"));
      body.addEventListener("drop", (event) => {
        event.preventDefault();
        body.classList.remove("is-drop-target");
        const key = draggedKey;
        draggedKey = "";
        moveToZone(key, zone);
      });
    }

    // A save that keeps failing must not hold the dialog shut. The first close
    // waits for the queue and reports a failure instead of closing, which is
    // right — the reader should learn the change did not land. But it refused
    // the SECOND press too, and every press after it, so a server that was
    // simply down left the chooser on screen with no way out but a reload:
    // the same shape of trap as the column menu that removed its own columns.
    // Asking again means "close it anyway", and says what was lost.
    let closeRefused = false;
    async function closeChooser() {
      if (closing) return;
      if (closeRefused) { dismissChooser(); return; }
      closing = true;
      closeButton.disabled = true;
      if (dirty) status.textContent = "Finishing changes…";
      try { await chooserSaveQueue; } catch (error) {
        closing = false;
        closeRefused = true;
        closeButton.disabled = false;
        status.textContent = "Could not save the column changes. " +
          "Press close again to discard them and carry on.";
        return;
      }
      document.removeEventListener("keydown", escapeChooser);
      if (dirty) location.reload();
      else backdrop.remove();
    }

    function dismissChooser() {
      document.removeEventListener("keydown", escapeChooser);
      backdrop.remove();
    }

    function escapeChooser(event) {
      if (event.key === "Escape") closeChooser();
    }
    closeButton.addEventListener("click", closeChooser);
    backdrop.addEventListener("click", (event) => {
      if (event.target === backdrop) closeChooser();
    });
    document.addEventListener("keydown", escapeChooser);
    search.addEventListener("input", render);
    selectAll.addEventListener("change", () => {
      const hidden = !selectAll.checked;
      listed().filter((field) => field.is_hidden !== hidden).forEach((field) => {
        field.is_hidden = hidden;
        dirty = true;
        saySaving(updateFields({field_key: field.field_key, hidden: hidden}));
      });
      render();
    });

    fetch(BASE + "/api/fields/" + encodeURIComponent(SOURCE))
      .then((response) => response.ok ? response.json() : Promise.reject(new Error("HTTP " + response.status)))
      .then((data) => {
        if (!document.body.contains(panel)) return;
        fields = (data.fields || []).map((field) => Object.assign({}, field));
        status.textContent = promoteFailed ? PROMOTE_FAILED
          : listed().length ? "Drag columns to reorder them." : "No columns are available.";
        render();
        search.focus();
      })
      .catch(() => { status.textContent = "Could not load the columns. Try again."; });
  }

  function resetColumns() {
    pinned.clear();
    widths.clear();
    groupedBy = [];
    treeBy = "";
    // Clear the BROWSER's memory too. A reset that only wrote to the server is
    // how a hidden column became unrecoverable in the first place.
    try {
      localStorage.removeItem(GROUP_KEY);
      localStorage.removeItem(TREE_KEY);
      localStorage.removeItem(WIDTHS_KEY);
      // The keys this page used before: the vocabulary sweep bumped some, and
      // the previous renderer (Tabulator) kept its own column layout under the
      // rest. Left behind they are harmless but permanent — a reset that leaves
      // orphans is not a reset.
      localStorage.removeItem("scrapex-groupby-" + SOURCE);
      localStorage.removeItem("scrapex-treeby-" + SOURCE);
      localStorage.removeItem("tabulator-scrapex-" + SOURCE + "-columns");
      localStorage.removeItem("tabulator-scrapex-" + SOURCE + "-sort");
      localStorage.removeItem("tabulator-scrapex-grid-v2-" + SOURCE + "-columns");
      localStorage.removeItem("tabulator-scrapex-grid-v3-" + SOURCE + "-columns");
    } catch (err) { /* nothing to clear */ }
    fetch(BASE + "/api/fields/" + encodeURIComponent(SOURCE), {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({reset: true}),
    }).then(() => location.reload()).catch(() => location.reload());
  }

  function remember(field, hidden) {
    // Hiding persists through the SAME endpoint the side panel uses, so the
    // choice survives a reload instead of living only in this tab.
    return fetch(BASE + "/api/fields/" + encodeURIComponent(SOURCE), {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({field_key: field, hidden: hidden}),
    }).catch(() => {});
  }

  // ---- cell rendering: the meaning earlier slices established ---------------
  /** Add "(n)" to a tree HEADING's cell, leaving every real row untouched.
   *
   * The count is the one thing a heading can state truthfully — its other cells
   * are empty precisely because no single value stands for the set. Without it
   * a closed branch gives no reason to open it.
   */
  function branchCount(inner) {
    return (cell, params, done) => {
      const branch = cell.getRow().getData()._branch;
      const body = inner ? inner(cell, params, done) : text(cell.getValue());
      if (!branch) return body;
      const wrap = document.createElement("span");
      wrap.dir = "auto";
      if (body instanceof Node) wrap.append(body);
      else wrap.append(document.createTextNode(String(body == null ? "" : body)));
      const count = document.createElement("span");
      count.className = "muted";
      count.textContent = " (" + branch.toLocaleString() + ")";
      wrap.append(count);
      return wrap;
    };
  }

  function formatterFor(key) {
    if (key === "product_name_ar" || key === "variant_ar" ||
        key === "product_name" || key === "variant") {
      return (cell) => {
        const span = document.createElement("span");
        span.dir = "auto";
        span.textContent = text(cell.getValue());
        return span;
      };
    }
    if (key === "country_code_alpha2") {
      return (cell) => {
        const row = cell.getRow().getData();
        const span = document.createElement("span");
        span.textContent = row.country || row.country_code_alpha2 || "—";
        if (row.country && row.country_code_alpha2) {
          const code = document.createElement("span");
          code.className = "code";
          code.textContent = row.country_code_alpha2;
          span.append(code);
        }
        return span;
      };
    }
    if (key === "unit") {
      // Each press of AR|EN redraws our word for the unit (#1830).
      return (cell) => {
        const span = document.createElement("span");
        span.dir = "auto";
        span.textContent = text(unitText(cell.getRow().getData()));
        return span;
      };
    }
    if (key === "price") {
      return (cell) => {
        const row = cell.getRow().getData();
        const box = document.createElement("span");
        const price = document.createElement("span");
        price.className = "price";
        price.textContent = formatMoney(cell.getValue()) + " " + text(row.currency);
        box.append(price);
        // A price may lose its column but never its unit.
        //
        // ...and where the source states no unit but prices by a WEIGHT it
        // publishes and sells fractions of, the weight stands in its place. A
        // bar at 4,830 and a thicker one at 4,045 are impossible per bar, and per
        // the 1,000 kg the shop states for both they are two grades of steel at about
        // four riyals a kilo. This cell names no unit for a shop that names none.
        // What is shown is the shop's own weight and its own word for it.
        const basis = unitText(row) || row.price_basis;
        if (basis) {
          const per = document.createElement("span");
          per.className = "per";
          per.textContent = " / " + basis;
          if (!row.unit) {
            // A derived figure never appears without saying what it derives
            // from — the same rule that makes the USD cell carry its rate and
            // that rate's date. Without this the reader has no way to tell
            // "the shop said per 1,000 kg" from "ScrapeX decided per 1,000 kg",
            // and the whole point is that it is the former.
            per.title = "The source states no selling unit. It publishes a " +
              "weight of " + basis + " for this item and sells fractions of " +
              "it, so the price is shown against that weight. The weight and " +
              "its unit are both the source's.";
          }
          box.append(per);
        }
        // The price before the discount, struck through beside the current one
        // — the owner's asked-for shape. <s> is structural, so a screen reader
        // announces it as deleted text rather than relying on the strike line.
        if (row.was_price) {
          const was = document.createElement("s");
          was.className = "muted";
          was.dir = "ltr";
          was.textContent = " " + formatMoney(row.was_price) + " " + text(row.currency);
          was.title = "Price before the discount";
          box.append(was);
        }
        return box;
      };
    }
    if (key === "tax") {
      // The verdict travels once per distinct (region, material) pair and each
      // row carries only an index. Keyed by region alone, gasoline and
      // natural-gas rows wore the diesel page's link — the owner's report.
      return (cell) => {
        const state = (payload.tax_states || [])[cell.getRow().getData().tax_ref] || {};
        // A verdict WITH a statement is clickable — it opens the page the
        // sentence lives on, wearing the amber-underline signature. A verdict
        // with nothing to open is plain words: same colour family for the
        // unverified state, but no underline, because underline means "press
        // me" on this page and nothing may wear it idly (owner rule).
        // WHERE the link goes (owner's report 2026-07-25: "the link showing
        // excl. 14% is fixed, and each product surely has its own"). The rule
        // is per region, but the PROOF is per product: sika's 14% appears when
        // you open THIS item's page and put it in the cart, so a single
        // shop-wide cart URL on 87 rows sends the owner to a page that says
        // nothing about the row they clicked. The row's own product page wins;
        // the rule's published statement is the fallback for a source whose
        // evidence really is one page (a fuel authority's tax notice), and the
        // tooltip always names which of the two you are about to open.
        const rowData = cell.getRow().getData();
        const candidates = [[rowData.product_link, "this product's own page"],
                            [state.tax_statement, "the source's own statement"]];
        let safe = "";
        let what = "";
        for (const [candidate, describes] of candidates) {
          try {
            const parsed = new URL(candidate || "");
            if (parsed.protocol === "http:" || parsed.protocol === "https:") {
              safe = parsed.href;
              what = describes;
              break;
            }
          } catch (err) { /* try the next one */ }
        }
        if (safe) {
          const link = externalLink(safe, "grid-action");
          link.textContent = state.tax_short || "—";
          link.title = (state.tax || "") + " — open " + what;
          return link;
        }
        const span = document.createElement("span");
        span.textContent = state.tax_short || "—";
        span.title = state.tax || "";
        if (state.tax_verified === false) span.className = "unverified";
        return span;
      };
    }
    if (key === "availability") {
      return (cell) => {
        const value = text(cell.getValue());
        const badge = document.createElement("span");
        // Status is spelled out, never carried by colour alone.
        badge.className = "badge" + (value === "in_stock" ? " ok"
                                   : value === "out_of_stock" || value === "no_longer_listed"
                                     ? " off" : "");
        badge.textContent = value === "in_stock" ? "In stock"
                          : value === "out_of_stock" ? "Out of stock"
                          : value === "no_longer_listed" ? "No longer listed" : "Unknown";
        return badge;
      };
    }
    if (key === "price_usd") {
      // The owner's standing rule (2026-07-26): a converted number is NEVER
      // shown without the rate used AND the date of that rate. The cell used to
      // print a bare figure, which is the number pretending to be a fact.
      return (cell) => {
        const span = document.createElement("span");
        span.dir = "ltr";
        span.textContent = formatMoney(cell.getValue());
        const row = cell.getRow().getData();
        if (row.usd_rate) {
          // Reads like an instant and is not one: reports.py truncates it
          // to a calendar date server-side before it ever reaches here, and
          // it is the day the RATE is published for. Converting it would
          // claim a different day's rate was used than the one that was.
          const at = row.usd_rate_as_of ? " on " + row.usd_rate_as_of : "";
          const via = row.usd_rate_source === "google_finance"
            ? " (google.com/finance)" : "";
          span.title = "converted at " + row.usd_rate + " " +
            (row.currency || "") + " per USD" + at + via;
          span.classList.add("has-rate-note");
        } else if (cell.getValue()) {
          // A figure with no rate behind it cannot be explained, so it is not
          // shown as one.
          span.title = "no exchange rate recorded for this currency";
        }
        return span;
      };
    }
    if (key === "price_trade") {
      // The trade tier is a price and has to read like one. It reached
      // BROWSE_COLUMNS without ever reaching this file, so on the sources that
      // quote one it would render as a bare left-aligned "1433.39" beside a
      // Price cell reading "1,433.39 EGP / liter" — the same quantity twice,
      // looking like two different kinds of thing. No source in the workspace
      // publishes it today, so this is written from the column's definition
      // rather than from a row on screen.
      return (cell) => {
        const value = cell.getValue();
        if (value === "" || value === null || value === undefined) return "";
        const row = cell.getRow().getData();
        const span = document.createElement("span");
        span.dir = "ltr";
        span.textContent = formatMoney(value) + (row.currency ? " " + text(row.currency) : "") +
          (unitText(row) ? " / " + unitText(row) : "");
        return span;
      };
    }
    if (key === "price_previous" || key === "price_min" || key === "price_max") {
      return (cell) => {
        const span = document.createElement("span");
        span.dir = "ltr";
        span.textContent = formatMoney(cell.getValue());
        return span;
      };
    }
    if (key === "price_change") {
      return (cell) => {
        const span = document.createElement("span");
        span.dir = "ltr";
        // Server-computed "+5.00 (+32.3%)" uses the workspace convention too.
        span.textContent = String(cell.getValue() || "").replace(
          /-?\d+\.\d+/g, (m) => formatMoney(m));
        return span;
      };
    }
    if (key === "discount" || key === "discount_pct") {
      // TWO columns, as the export has always had: the amount saved and the
      // percentage. One cell reading "-84.67 (-7.0%)" could be sorted by
      // neither, which is the only reason a column exists (owner's ask). The
      // server sends both numbers; this only renders them.
      return (cell) => {
        const value = cell.getValue();
        if (value === "" || value === null || value === undefined) return "";
        const span = document.createElement("span");
        span.dir = "ltr";
        span.textContent = key === "discount_pct"
          ? String(value).replace(",", ".") + "%"
          : formatMoney(value);
        return span;
      };
    }
    if (key === "product_link") {
      // The arrow the owner missed: straight to the record on the site.
      return (cell) => {
        // product_link is already the most specific address the server has for
        // this row — the variation's own page where the source publishes one.
        // The grid does not choose; it opens what the row was given — when that
        // is an http(s) address. The value is scraped, and an href obeys any
        // scheme it is handed, so anything else draws no arrow at all.
        const href = safeUrl(cell.getRow().getData().product_link || "");
        if (!href) return "";
        const link = externalLink(href, "grid-action");
        link.title = "Open this record on the site";
        link.insertAdjacentHTML("beforeend", materialIcon("material-open-in-new", "inline-icon"));
        return link;
      };
    }
    if (key === "official_source") {
      // The official body the SOURCE names for its figure — scraped content,
      // so it is set as textContent (never HTML) and the URL becomes a link
      // only when it parses as http(s); anything else renders as plain text.
      return (cell) => {
        const name = text(cell.getValue());
        if (!name) return "";
        const data = cell.getRow().getData();
        const url = text(data.official_source_link);
        let safe = "";
        try {
          const parsed = new URL(url);
          if (parsed.protocol === "http:" || parsed.protocol === "https:") safe = parsed.href;
        } catch (err) { /* not a URL — show the name without a link */ }
        if (!safe) {
          const span = document.createElement("span");
          span.dir = "auto";
          span.textContent = name;
          return span;
        }
        const link = externalLink(safe, "grid-action");
        link.dir = "auto";
        link.textContent = name;
        link.title = safe;
        return link;
      };
    }
    return undefined;
  }

  // A real element around the title lets CSS place the four header parts as
  // four intentional flex items: label, sort arrow, filter, menu.
  function headerLabel(cell) {
    const label = document.createElement("span");
    label.className = "grid-header-label";
    // The arrow column has no title on purpose, so an empty title stays empty.
    label.textContent = text(cell.getValue());
    return label;
  }

  function build() {
    if (!DataGrid) return;
    if (table) { widthsFromTable(); sortFromTable(); table.destroy(); table = null; }

    // A column can be hidden from Choose Columns while it is part of a saved
    // hierarchy. Drop only unavailable levels; the remaining levels keep their
    // order and still form a valid group rather than grouping by a field that
    // is no longer in the table.
    const availableFields = new Set(payload.columns.map((column) => column.key));
    const validGroups = groupedBy.filter((field) => availableFields.has(field));
    // treeBy went through no such filter. A renamed or absent field made
    // nest() bucket every row under "" — one branch, blank heading.
    if (treeBy && !availableFields.has(treeBy)) { treeBy = ""; rememberChoice(TREE_KEY, ""); }
    // Whichever name column this source fills; the other is legitimately
    // absent when the site publishes one language.
    const nameField = availableFields.has("product_name") ? "product_name"
                                                          : "product_name_ar";
    if (validGroups.length !== groupedBy.length) {
      groupedBy = validGroups;
      rememberGroups();
    }

    const columns = payload.columns.map((col) => {
      const def = {
        title: col.label,
        field: col.key,
        headerMenu: columnMenu,
        headerMenuIcon: MENU_ICON,
        headerPopup: filterPopup,
        headerPopupIcon: FILTER_ICON,
        resizable: true,
        // Click to sort ascending, again for descending, and a third time to
        // take the sort away: the rows return to the payload's own order.
        headerSort: true,
        // A ceiling as well as a floor: without one, fitColumns hands a short
        // column like Unit the same share as a long one like Record.
        //
        // And an OWNER'S width opts out of the sharing entirely. This was
        // the whole "Autosize sometimes works" mystery: fitColumns
        // re-stretches every column with widthGrow >= 1 on every layout
        // pass, so an autosized width held only while the columns
        // overflowed the viewport — the moment there was spare room, the
        // very next pass quietly re-inflated it, and the command looked
        // random. A width the owner set (by autosize or by dragging) is a
        // decision, not a suggestion for the layout to spend.
        widthGrow: widths.has(col.key) ? 0
                   : col.key === "product_name" || col.key === "product_name_ar"
                   || col.key === "country_code_alpha2" ? 2 : 1,
      };
      // Numbers and dates read right-aligned; text reads from its own side.
      if (col.key === "price") def.hozAlign = "right";
      if (col.key === "price_changed_on" || col.key === "last_confirmed_on" ||
          col.key === "price_trade" || col.key === "discount" ||
          col.key === "discount_pct" ||
          col.key === "price_usd" || col.key === "price_previous" ||
          col.key === "price_change" || col.key === "price_min" ||
          col.key === "price_max" || col.key === "observations") {
        def.hozAlign = "right";
      }
      // Which sorter, decided from the WHOLE column. This was a hand-written
      // list of key names, and a list of key names rots: the vocabulary sweep
      // renamed columns and any entry that stopped matching silently became a
      // text sort, putting 9 above 11 in exactly the column the entry existed
      // to protect. A library left to itself is no safer — the previous one
      // guessed by sampling the first row and nothing else, so a single empty
      // cell at the top of a column of numbers handed the whole column to the
      // text sorter. Reading the column decides it whatever anything is called.
      def.sorter = sorterFor(col.key);
      if (col.key === "product_link") {
        def.headerSort = false;
        def.download = false;
        def.headerMenu = undefined;
        def.headerPopup = undefined;
        def.width = 56;
        def.resizable = false;
      }
      let formatter = formatterFor(col.key);
      // On the column a tree nests by, a heading row must say how many rows it
      // hides — whichever column that is. Wrapping here rather than teaching
      // every formatter about trees keeps the count in exactly one place.
      if (col.key === treeBy) formatter = branchCount(formatter);
      if (formatter) def.formatter = formatter;
      if (pinned.has(col.key)) def.frozen = pinned.get(col.key);
      if (widths.has(col.key)) def.width = widths.get(col.key);
      return def;
    });

    // There is NO History column. Selecting a row opens the record underneath,
    // price story included, so a column whose only job was to open the same
    // container was a second door into a room the row already opens (the
    // owner's ruling, and the same reason the Details column went). The full
    // page at /source/<key>/offer/<id> still exists and is still linked from
    // the record's own header, for bookmarking and middle-click.

    if (features.rownum) {
      columns.unshift({title: "#", field: "__n", width: 56, headerSort: false,
                       resizable: false, download: false,
                       formatter: "rownum"});
    }
    if (features.totals) {
      // A total only where a total MEANS something. Summing prices across
      // different currencies and units would be a number with no referent, so
      // the count is what is shown for anything that is not plainly additive.
      columns.forEach((c) => {
        if (c.field === "price") { c.topCalc = "avg"; c.topCalcParams = {precision: 2}; }
        else if (c.field === nameField) c.topCalc = "count";
      });
    }

    // Selecting several rows was already possible and had NO affordance saying
    // so: no checkbox, no select-all, and clicking a second row looked like it
    // had replaced the first. A visible box per row (and one in the header for
    // all of them) is what makes multi-select a feature instead of a secret.
    if (features.select) {
      columns.unshift({
        formatter: "rowSelection", titleFormatter: "rowSelection",
        hozAlign: "center", headerSort: false,
        width: 44, minWidth: 44, resizable: false, download: false, frozen: "left",
        cssClass: "grid-select-column",
      });
    }

    // A compact summary belongs inside the table frame, not as another toolbar
    // below it. Build it with DOM nodes so the counts remain text-only.
    const footer = document.createElement("div");
    footer.className = "grid-footer-summary";
    footer.setAttribute("role", "status");
    footer.setAttribute("aria-live", "polite");
    function footerStat(labelText) {
      const stat = document.createElement("span");
      stat.className = "grid-footer-stat";
      const label = document.createElement("span");
      label.className = "grid-footer-label";
      label.textContent = labelText + ":";
      const value = document.createElement("strong");
      value.className = "grid-footer-value";
      value.textContent = "0";
      stat.append(label, value);
      footer.append(stat);
      return {stat, value};
    }
    const footerTotal = footerStat("Total Rows");
    const footerSelected = footerStat("Selected");
    function updateFooter() {
      if (!table) return;
      const selected = table.getSelectedRows().length;
      footerTotal.value.textContent = table.getDataCount("active").toLocaleString();
      footerSelected.value.textContent = selected.toLocaleString();
      footerSelected.stat.hidden = selected === 0;
    }

    const options = {
      data: payload.rows,
      columns,
      // The table fills the width it has and no more, and no column goes under
      // this floor: a table with many columns becomes wider than its frame and
      // scrolls sideways, honestly, instead of a row of unreadable slivers.
      columnDefaults: {minWidth: GRID_MIN_COLUMN_WIDTH, titleFormatter: headerLabel},
      headerSortElement: SORT_ICON,
      movableColumns: true,        // drag a header to build the table you want
      height: "100%",              // the stable frame owns the visible row area
      placeholder: "No rows match these filters.",
      // Selection is not complete without visible feedback. Keep the summary
      // inside the table whenever either the status bar or row selection is on.
      footerElement: (features.statusbar || features.select) ? footer : undefined,
      selectableRows: !!features.select,
    };

    // The sort the reader chose has to survive the rebuild. build() destroys
    // and re-creates the table for grouping, nesting, pinning, autosize and
    // every switch in the features panel, and the new instance came up
    // unsorted every time — so grouping by Brand quietly threw away "sort by
    // SKU ascending", with nothing on screen to say it had. A column that is
    // no longer in the table is dropped rather than sorted by.
    const survivingSort = sorters.filter((s) => availableFields.has(s.column));
    if (survivingSort.length) options.initialSort = survivingSort;

    // GROUPING: a synthetic parent BAND above the rows, carrying the value and
    // a count. The feature switch decides only whether grouping is AVAILABLE;
    // the column decides what it groups by. The server used to supply a guess
    // here, which meant switching the feature on silently grouped the table by
    // a column nobody chose — the switch appeared to do two things at once.
    // Every band starts closed.
    if (features.tree && groupedBy.length) {
      // A FUNCTION where the column reads something other than its own field,
      // for the same reason nest() does: grouping by Tax read a field that is
      // null on every row and produced one band holding the entire table.
      options.groupBy = groupedBy.map((field) =>
        DISPLAY_VALUE[field] ? (data) => readValue(field, data) : field);
      // A NODE, never markup. The previous renderer wrote a string group header
      // through innerHTML, so a scraped value inside one ran whatever markup it
      // held: group by Product name on a source whose name field holds
      // `<img src=x onerror=...>` and it executed. Every cell on this page
      // renders scraped text as text, and the band is built the same way.
      options.groupHeader = groupedBy.map((field) => (value, count) => {
        const band = document.createElement("span");
        const label = document.createElement("span");
        label.dir = "auto";                    // scraped values are DATA
        label.textContent = text(shownValue(field, value));
        const tally = document.createElement("span");
        tally.className = "muted";
        tally.textContent = " (" + count + ")";
        band.append(label, tally);
        return band;
      });
    }

    // TREE: not grouping. There is no extra band — the parent IS a row of the
    // table, and its children are indented inside the SAME column behind a
    // toggle. Grouping answers "how many rows share this value"; a tree answers
    // "which rows sit under this one". They are different questions, so they
    // are different controls, and only one may be on at a time. Every branch
    // starts closed.
    if (features.rows && treeBy) {
      const nested = nest(payload.rows, treeBy);
      if (nested.length) {
        options.data = nested;
        options.dataTree = true;
        options.dataTreeChildField = "_children";
        options.dataTreeChildIndent = 14;
        // The toggle belongs on the column being nested by, not on whichever
        // column happens to be first after the owner drags the headers around.
        options.dataTreeElementColumn = treeBy;
      }
    }

    mount.classList.toggle("compact", !!features.compact);
    mount.classList.toggle("wrap", !!features.wrap);
    mount.classList.toggle("striped", !!features.stripe);

    const built = new DataGrid(mount, options);
    table = built;
    table.on("tableBuilt", () => {
      // A table replaced before its build was announced still announces it. It
      // must not act on the table that replaced it.
      if (built !== table) return;
      wireLanguageToggle();
      applyFilters();
      describe();
      updateFooter();
    });
    table.on("dataFiltered", () => { describe(); updateFooter(); });
    // Dragging a column edge is the other way an owner sets a width, and it
    // has to be recorded as one. widthsFromTable() does not sweep up every
    // column, so without this a dragged width would be forgotten at the next
    // rebuild and the column would spring back to whatever fitColumns wanted.
    table.on("columnResized", (column) => {
      const field = column.getField();
      if (field) { widths.set(field, Math.round(column.getWidth())); saveWidths(); }
    });
    table.on("rowSelectionChanged", (data, rows) => {
      updateFooter();
      // ONE container under the table, opened by SELECTING a row (the owner's
      // ruling): Details first — they are what the record IS and barely move —
      // then the history, which only grows. Deselecting closes it, so the
      // panel always describes the row that is actually chosen. Select more
      // than one and the same container answers the question that selecting
      // several rows asks: how do they compare.
      const chosen = rows.map((row) => row.getData()).filter((row) => row.offer_id);
      if (!chosen.length) { closeOfferPanel(); return; }
      if (chosen.length > 1) {
        nextSelectionPanelMode = null;
        renderSelectedCardsPanel(chosen);
        return;
      }
      const requestedMode = nextSelectionPanelMode || "record";
      nextSelectionPanelMode = null;
      openOfferPanel(chosen[0].offer_id, requestedMode, chosen[0]);
    });
    // After the tableBuilt handler above, so whoever waits on this sees the
    // filters, the note, the footer and the language already applied.
    tableReady = new Promise((resolve) => built.on("tableBuilt", resolve));
  }

  // ---- AR | EN: which language the whole page is in -------------------------
  // A bilingual source stores BOTH names (the owner's rule: extracted once,
  // flipped without re-extracting). The toggle swaps VISIBILITY between the
  // two name columns rather than rewriting one column's contents, so sort,
  // filter and export each keep working on exactly the column they name.
  //
  // It governs the RECORD PANEL as well (owner's ruling): printing Arabic and
  // English side by side in the tables under the table is the same fact twice,
  // not more detail. So the choice lives here, at module scope, and the open
  // panel is redrawn when it changes.
  //
  // English is the default. The interface is English, and the owner's rule is
  // that English is the primary display language; a stored preference from
  // before that ruling is honoured, because it was made deliberately.
  const LANG_KEY = "scrapex-name-lang-" + (mount.dataset.source || "");
  let nameLang = "en";
  try { nameLang = localStorage.getItem(LANG_KEY) || "en"; } catch (err) { nameLang = "en"; }
  let applyNameLang = null;

  function wireLanguageToggle() {
    // The server declares which columns pair (reports.BILINGUAL_COLUMNS), so
    // this flips names, category and every level at once and never carries a
    // field list of its own.
    const pairs = Object.entries(payload.bilingual || {});
    if (!pairs.length) return;
    // build() writes the name columns with no `visible`, so every rebuild
    // (grouping, a pin, a feature switch, auto-fit, a refresh) showed BOTH
    // until the choice was applied again. save=false skips the write and the
    // panel redraw. The pairs cannot change under a selection: both producers
    // derive them from the source's columns, never from the rows it returns.
    if (applyNameLang) { applyNameLang(nameLang, false); return; }
    if (document.getElementById("grid-lang-toggle")) return;
    const host = document.querySelector(".data-grid-commandbar");
    if (!host) return;
    const wrap = document.createElement("div");
    wrap.id = "grid-lang-toggle";
    wrap.className = "grid-lang-toggle";
    wrap.setAttribute("role", "group");
    wrap.setAttribute("aria-label", "Display language");
    wrap.appendChild(materialIconElement("material-language", "grid-lang-icon"));
    const note = document.createElement("span");
    note.className = "visually-hidden";
    note.textContent = "Display language";
    wrap.appendChild(note);
    const segments = document.createElement("span");
    segments.className = "grid-lang-segments";
    const buttons = {};
    for (const [code, label, title] of [
      ["en", "EN", "Show English fields"],
      ["ar", "AR", "Show Arabic fields"],
    ]) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "grid-lang-option";
      b.textContent = label;
      b.title = title;
      b.setAttribute("aria-label", title);
      b.addEventListener("click", () => apply(code, true));
      buttons[code] = b;
      segments.appendChild(b);
    }
    wrap.appendChild(segments);
    host.append(wrap);
    function apply(code, save) {
      nameLang = code === "ar" ? "ar" : "en";
      segments.dataset.activeLang = nameLang;
      if (save) { try { localStorage.setItem(LANG_KEY, code); } catch (err) {} }
      for (const [arabic, english] of pairs) {
        // Belt and braces. The server already gates `bilingual` to pairs
        // where BOTH sides are present; without this the toggle could hide
        // the only column with content and show one that does not exist,
        // then write that choice to localStorage and keep the table
        // nameless across reloads.
        if (!table.getColumn(arabic) || !table.getColumn(english)) continue;
        for (const [key, on] of [[arabic, code === "ar"], [english, code === "en"]]) {
          const column = table.getColumn(key);
          if (!column) continue;
          try { on ? column.show() : column.hide(); } catch (err) {}
        }
      }
      // A sort on the column that just went out of view keeps ordering the
      // table from behind it: the rows arrive in an order the reader cannot
      // account for, and no visible column carries an arrow to explain it.
      // The counterpart column is the same fact in the other language, so the
      // sort moves there and the table keeps the order it was asked for.
      //
      // ONLY BETWEEN TWO COLUMNS THE TABLE HAS, as the visibility loop above
      // asks. A pair whose other half he hid in Choose Columns has nothing to
      // move to, and a sort on a missing column clears the sort — which, once
      // this ran on every rebuild (#1198), cleared his sort at every grouping,
      // pin, feature switch and refresh.
      const [current] = table.getSorters();
      const moved = current && pairs.find(([arabic, english]) =>
        table.getColumn(arabic) && table.getColumn(english)
        && current.field === (code === "ar" ? english : arabic));
      // A hidden half of every pair can leave the loop with no visibility
      // change to redraw the rows. A sort already redraws them.
      if (moved) table.setSort(code === "ar" ? moved[0] : moved[1], current.dir);
      else if (save && current?.field === "unit") {
        // The words changed and the sort did not, and the table skips a sort
        // equal to the one it holds: clear it, or the old order stays.
        table.setSort();
        table.setSort("unit", current.dir);
      }
      else if (save) table.redraw();
      for (const [c, b] of Object.entries(buttons)) {
        b.setAttribute("aria-pressed", String(c === nameLang));
      }
      if (save) {
        paintChips();
        redrawOpenPanel();
      }
    }
    applyNameLang = apply;
    apply(nameLang, false);
  }

  // ---- one row per product, or one per variation ----------------------------
  //
  // samehgabriel sells 18 products in 6 colours each, so the table showed 108
  // rows that differed only by colour. This folds a product's SAME-PRICED
  // variations into one row and lists them together. It is a DISPLAY rule: the
  // warehouse keeps every row the site published, and a product priced
  // differently per colour correctly stays several rows.
  //
  // It reloads rather than redrawing, and that is deliberate. The fold changes
  // the row COUNT and adds a column, and the fold itself is computed on the
  // server so the page, the API and the export cannot disagree about what a row
  // means. Rebuilding a live grid around a different shape is where the
  // half-updated states come from; a reload has one shape and no doubt.
  const FOLD_KEY = "scrapex-fold-variants-" + (mount.dataset.source || "");

  function wireFoldToggle() {
    // Offered only where it would do something. A source with nothing to fold
    // gets no control, rather than a control that changes nothing.
    if (!payload.foldable && !payload.fold_variants) return;
    if (document.getElementById("grid-fold-toggle")) return;
    const host = document.querySelector(".data-grid-commandbar");
    if (!host) return;
    const wrap = document.createElement("div");
    wrap.id = "grid-fold-toggle";
    wrap.className = "grid-lang-toggle grid-fold-toggle";
    wrap.setAttribute("role", "group");
    wrap.setAttribute("aria-label", "Rows per product");
    wrap.appendChild(materialIconElement("material-unfold-less", "grid-lang-icon"));
    const note = document.createElement("span");
    note.className = "visually-hidden";
    note.textContent = "Rows per product";
    wrap.appendChild(note);
    const segments = document.createElement("span");
    segments.className = "grid-lang-segments grid-fold-segments";
    segments.dataset.activeFold = payload.fold_variants ? "on" : "off";
    for (const [state, label, title] of [
      ["off", "ALL", "One row per variation, as the site publishes them"],
      ["on", "ONE", "Group a product's same-priced variations into one row"],
    ]) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "grid-lang-option";
      b.textContent = label;
      b.title = title;
      b.setAttribute("aria-label", title);
      b.setAttribute("aria-pressed",
                     String((state === "on") === Boolean(payload.fold_variants)));
      b.addEventListener("click", () => {
        if ((state === "on") === Boolean(payload.fold_variants)) return;
        try { localStorage.setItem(FOLD_KEY, state); } catch (err) {}
        location.reload();
      });
      segments.appendChild(b);
    }
    wrap.appendChild(segments);
    host.append(wrap);
  }

  // Refresh only the widths the owner ALREADY owns.
  //
  // This captured EVERY column on every rebuild, and that one line is what
  // made "fit" stop working. `widths` is the record of decisions — a column
  // the owner autofitted or dragged — and a column in it is built with
  // widthGrow 0 so no layout pass may spend it. Capturing all fifty columns
  // turned the whole table into decisions nobody made: grouping by Brand, a
  // command with nothing to say about widths, left all 50 at widthGrow 0
  // (measured), and from that moment fitColumns had nothing left to
  // distribute. Resizing the window, hiding a column, switching AR|EN — none
  // of it could re-fit anything ever again, in a table that overflows its
  // viewport by design.
  function widthsFromTable() {
    try {
      table.getColumns().forEach((c) => {
        const f = c.getField();
        if (f && widths.has(f)) widths.set(f, c.getWidth());
      });
    } catch (err) { /* a rebuild mid-render is not worth failing over */ }
  }

  // getSorters() reports `field`; initialSort expects `column`. Translating
  // here rather than at the call site keeps the shape mismatch in one place.
  function sortFromTable() {
    try {
      sorters = table.getSorters()
        .filter((s) => s && s.field)
        .map((s) => ({column: s.field, dir: s.dir}));
    } catch (err) { /* nothing sorted, or a table mid-teardown */ }
  }

  // ---- the History panel: one offer's story, under the table ----------------
  //
  // Everything scraped is set through textContent — a product name containing
  // markup must render as text, never run. Numbers and dates get dir=ltr so an
  // RTL page cannot mirror "20.5 -> 21.0" into "21.0 <- 20.5".
  let openOfferId = null;
  let openOfferMode = "history";

  function el(tag, className, textValue) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (textValue !== undefined) node.textContent = textValue;
    return node;
  }

  function miniTable(headers, rows) {
    const wrap = el("div", "tablewrap record-table-wrap");
    const table = document.createElement("table");
    table.className = "record-mini-table";
    const head = table.createTHead().insertRow();
    headers.forEach((h) => head.appendChild(el("th", "", h)));
    const body = table.createTBody();
    rows.forEach((cells) => {
      const row = body.insertRow();
      cells.forEach((value) => {
        const cell = row.insertCell();
        if (value instanceof Node) { cell.appendChild(value); return; }
        cell.textContent = text(value);
        cell.dir = "auto";
      });
    });
    wrap.appendChild(table);
    return wrap;
  }

  function money(amount, currency, unit) {
    const span = el("span", "", amount == null || amount === "" ? "—"
      : formatMoney(amount) + (currency ? " " + currency : "") + (unit ? " / " + unit : ""));
    span.dir = "ltr";
    return span;
  }

  // OUR word for the unit, in the page's language (#1830): the row's Arabic
  // word when the AR|EN switch sits on AR and the row carries one, else its
  // English word. Every cell that PRINTS the unit draws it through here; a
  // place that only TESTS the unit's presence keeps testing row.unit, so a
  // row with no unit still falls through to the derived weight.
  function unitText(row, language = nameLang) {
    if (language === "ar" && row.unit_ar) return row.unit_ar;
    return row.unit;
  }

  // What one price BUYS, for any cell that prints a price: the unit the source
  // STATED, or — where it stated none but publishes a weight it prices by — that
  // weight (reports.price_basis decides, this only picks the first answer any of
  // the given objects has). The inspector prints the same price the table cell
  // does, so it has to reach the same answer or the panel and the row it opened
  // from disagree about what 4,830 means.
  function basisOf(...carriers) {
    for (const carrier of carriers) {
      if (!carrier) continue;
      const unit = unitText(carrier);
      if (unit) return unit;
      if (carrier.price_basis) return carrier.price_basis;
    }
    return "";
  }

  let openOfferRow = null;
  let nextSelectionPanelMode = null;
  // What the panel on screen was drawn FROM, so a language switch can redraw it
  // without another round trip. Exactly one of the two is ever set.
  let openOfferData = null;
  let openSelectedRows = null;

  function redrawOpenPanel() {
    const panel = document.getElementById("offer-panel");
    if (!panel || panel.hidden) return;
    if (openSelectedRows) { renderSelectedCardsPanel(openSelectedRows); return; }
    if (openOfferData && openOfferId) {
      renderOfferPanel(panel, openOfferData, openOfferId, openOfferMode);
    }
  }

  function openOfferPanel(offerId, mode, rowData) {
    const panel = document.getElementById("offer-panel");
    if (!panel) return;
    mode = mode || "history";
    openOfferRow = rowData || null;
    if (openOfferId === offerId && openOfferMode === mode && !panel.hidden) {
      if (mode === "record") return;           // re-selecting the same row
      closeOfferPanel();                       // same row, same ask = close
      return;
    }
    openOfferId = offerId;
    openOfferMode = mode;
    panel.hidden = false;
    panel.textContent = "";
    panel.className = "record-panel is-loading";
    panel.appendChild(el("p", "muted", "Loading this record…"));
    fetch(BASE + "/api/offer/" + encodeURIComponent(SOURCE) + "/" + offerId)
      .then((r) => r.ok ? r.json() : Promise.reject(new Error("HTTP " + r.status)))
      .then((data) => {
        if (openOfferId === offerId && openOfferMode === mode) {
          renderOfferPanel(panel, data, offerId, mode);
        }
      })
      .catch((err) => {
        if (openOfferId !== offerId || openOfferMode !== mode) return;
        panel.textContent = "";
        panel.className = "record-panel";
        panel.appendChild(el("p", "err",
          "Couldn't load this record's history (" + err.message + ")."));
      });
    panel.scrollIntoView({behavior: "smooth", block: "nearest"});
  }

  function closeOfferPanel() {
    const panel = document.getElementById("offer-panel");
    if (!panel) return;
    panel.hidden = true;
    panel.textContent = "";
    openOfferId = null;
    openOfferData = null;
    openSelectedRows = null;
  }

  // ---- the record panel: one product, shaped the way its own page is shaped -
  //
  // The first version printed EVERY fact through the same two-column
  // "Attribute | Value" table under a bare heading, so a product arrived as
  // four identical grey grids: the picture, the datasheet, the specifications
  // and the price story all looked like the same kind of thing. They are not.
  // A record is sections of UNLIKE content — images, a specification list,
  // prose, downloadable files, a timeline — and each is now a card that shows
  // its content the way the source's own page shows it. Same output for every
  // source (the owner's ruling); a card appears only where that source
  // actually stated something, so nothing renders an empty frame.

  // The value in the language on show, or the only one there is. Never blank
  // because one side of a pair is missing — a source that publishes a single
  // language must still fill the cell.
  function pickLang(english, arabic) {
    const first = nameLang === "ar" ? arabic : english;
    const second = nameLang === "ar" ? english : arabic;
    return text(first) || text(second);
  }

  function safeUrl(raw) {
    try {
      const parsed = new URL(raw);
      if (parsed.protocol === "http:" || parsed.protocol === "https:") return parsed.href;
    } catch (err) { /* not a URL — callers fall back to plain text */ }
    return "";
  }

  function card(titleText, className) {
    const box = el("article", "record-card" + (className ? " " + className : ""));
    if (titleText) {
      const heading = el("header", "record-card-head");
      heading.appendChild(el("span", "record-card-marker"));
      heading.appendChild(el("h3", "record-card-title", titleText));
      box.appendChild(heading);
    }
    box.appendChild(el("div", "record-card-body"));
    return box;
  }

  // Every inspector section uses the same fixed-heading, scrolling-body shell.
  // Description prose, definition lists, attachments and history tables differ
  // only in what they place inside this shared body.
  function cardBody(box) {
    return box.lastElementChild;
  }

  // AR + EN are ONE fact in two languages, not two facts. Connectors keep them
  // in separate rows under paired codes (description / description_en), and the
  // server sends the code, so the pairing is the connector's declaration rather
  // than a guess made from the text.
  //
  // The panel then shows ONE of them — whichever the table's AR|EN toggle is
  // set to (the owner's ruling: the switch governs both surfaces, and printing
  // both languages in the tables under the table is repetition, not detail).
  // A pair whose chosen side the source never published falls back to the side
  // it did publish: a missing translation must show the fact, not a blank.
  function pairByLanguage(items) {
    const byCode = new Map();
    items.forEach((d) => { if (d.code) byCode.set(d.code, d); });
    const used = new Set();
    const entries = [];
    const strip = (label) => (label || "").replace(/\s*\((EN|AR)\)\s*$/i, "");
    items.forEach((d) => {
      if (used.has(d)) return;
      const code = d.code || "";
      // The unmarked code is English, `_ar` is Arabic (0039). slice(0, -3)
      // works on either suffix -- they are the same length -- but the
      // INTENT is what moved, so read it as written.
      const arabic = code.endsWith("_ar") ? d : byCode.get(code + "_ar");
      const english = code.endsWith("_ar") ? byCode.get(code.slice(0, -3)) : d;
      if (english && arabic && english !== arabic && !used.has(english) && !used.has(arabic)) {
        used.add(english);
        used.add(arabic);
        const chosen = nameLang === "en" ? english : arabic;
        const other = chosen === english ? arabic : english;
        const side = chosen.value ? chosen : other;
        entries.push({label: strip(side.label) || strip(chosen.label) || strip(other.label),
                      value: side.value, url: side.url || other.url,
                      unit: side.unit || other.unit,
                      numeric: side.numeric || other.numeric});
        return;
      }
      used.add(d);
      entries.push({label: strip(d.label), value: d.value,
                    url: d.url, unit: d.unit, numeric: d.numeric});
    });
    return entries;
  }

  // A definition list, not a table: one fact per line, label left, value right,
  // exactly like the "Specifications" card the shops themselves print.
  function specList(entries) {
    const list = el("dl", "spec-list");
    entries.forEach((entry) => {
      const row = el("div", "spec-row");
      const label = el("dt", "", text(entry.label || ""));
      label.dir = "auto";
      const value = el("dd", "");
      row.append(label, value);
      list.appendChild(row);
      // A line a table cell's own formatter drew keeps what the cell drew: the badge,
      // the code beside the country, the link and its direction (#1828). It comes as
      // `node`, never as `value`, which is always text: text read from the page then
      // has no path to appendChild (CodeQL js/xss-through-dom, alert 86).
      if (entry.node) {
        value.appendChild(entry.node);
        return;
      }
      const href = safeUrl(entry.url || "");
      // The unit the source stated travels with the number, so "50" is not
      // left for the reader to guess at — but only when the printed value does
      // not already carry it ("5 kg" must not become "5 kg kg").
      let shown = text(entry.value);
      if (entry.unit && shown && !shown.toLowerCase().includes(String(entry.unit).toLowerCase())) {
        shown = shown + " " + entry.unit;
      }
      let primary;
      if (href) {
        primary = externalLink(href);
        primary.textContent = shown;
      } else {
        primary = el("span", "", shown);
      }
      primary.dir = "auto";
      value.appendChild(primary);
    });
    return list;
  }

  // Descriptions arrive as one string with newlines. Preserve real paragraphs,
  // turn source bullet glyphs into a semantic list, and remove headings that
  // merely repeat the section title already visible above the card.
  function prose(value, skippedHeadings) {
    const box = el("div", "record-prose");
    const skipped = new Set((skippedHeadings || []).map((item) =>
      String(item).trim().toLowerCase()));
    let list = null;
    String(value == null ? "" : value).split(/\r?\n/).forEach((line) => {
      const trimmed = line.trim();
      if (!trimmed) return;
      if (skipped.has(trimmed.toLowerCase())) return;
      const bullet = trimmed.match(/^[•▪■□●◦‣∙·\uf0a7\-–—]\s*(.+)$/);
      if (bullet) {
        if (!list) {
          list = el("ul", "record-prose-list");
          box.appendChild(list);
        }
        const item = el("li", "", bullet[1]);
        item.dir = "auto";
        list.appendChild(item);
        return;
      }
      list = null;
      const isSectionHeading = /[A-Z]/.test(trimmed) &&
        !/[a-z]/.test(trimmed) && trimmed.length <= 72 &&
        !/[.!?]$/.test(trimmed);
      if (isSectionHeading) {
        const heading = el("h5", "record-prose-section-title", trimmed);
        heading.dir = "auto";
        box.appendChild(heading);
        return;
      }
      const paragraph = el("p", "", trimmed);
      paragraph.dir = "auto";
      box.appendChild(paragraph);
    });
    return box;
  }

  function keywordSection(entries) {
    const section = el("section", "record-detail-subsection");
    const first = entries.find((entry) => text(entry.value)) || entries[0] || {};
    const title = text(first.label) || "Keywords";
    const heading = el("h4", "record-detail-subsection-title", title);
    heading.dir = "auto";
    section.appendChild(heading);
    const keywords = el("div", "record-keywords");
    const terms = text(first.value).split(/[,;\r\n]+/).map((term) => term.trim())
      .filter(Boolean);
    terms.forEach((term) => {
      const chip = el("span", "record-keyword", term);
      chip.dir = "auto";
      keywords.appendChild(chip);
    });
    if (!terms.length) keywords.appendChild(el("span", "muted", "No keywords recorded."));
    section.appendChild(keywords);
    return section;
  }

  function fileSize(bytes) {
    const size = Number(bytes);
    if (!isFinite(size) || size <= 0) return "";
    if (size < 1024) return size + " B";
    if (size < 1024 * 1024) return (size / 1024).toFixed(0) + " KB";
    return (size / (1024 * 1024)).toFixed(1) + " MB";
  }

  // Datasheets and other non-image files: a card each, with the size the API
  // states and one obvious control. (The shop's own page shows "0 Bytes" for
  // every attachment — its bug; the API carries the true size and we print it.)
  function fileCards(items) {
    const wrap = el("div", "file-cards");
    items.forEach((d) => {
      const href = safeUrl(d.url || "");
      const box = el("div", "file-card");
      const name = el("span", "file-name", text(d.value || d.label || "file"));
      name.dir = "auto";
      box.appendChild(name);
      const meta = [d.label && d.label !== d.value ? d.label : "", fileSize(d.numeric)]
        .filter(Boolean).join(" · ");
      if (meta) box.appendChild(el("span", "file-meta", meta));
      if (href) {
        const open = externalLink(href, "file-open");
        open.textContent = "Open";
        box.appendChild(open);
      }
      wrap.appendChild(box);
    });
    return wrap;
  }

  function shortDescription(details) {
    const descriptions = (details || []).filter((item) =>
      (item.group || "").toLowerCase() === "description");
    let shortRows = descriptions.filter((item) =>
      (item.code || "").toLowerCase().startsWith("short_description"));
    const hasSeparateFullDescription = descriptions.some((item) =>
      (item.code || "").toLowerCase().startsWith("full_description"));
    if (!shortRows.length && hasSeparateFullDescription) {
      shortRows = descriptions.filter((item) =>
        ["description", "description_ar"].includes((item.code || "").toLowerCase()));
    }
    const paired = pairByLanguage(shortRows);
    const first = paired.find((item) => text(item.value));
    return first ? text(first.value) : "";
  }

  function deepestCategoryLevel(row) {
    const levels = Object.keys(row || {}).map((key) => {
      const match = /^category_l(\d+)(?:_ar)?$/.exec(key);
      return match ? Number(match[1]) : 0;
    }).filter(Boolean).sort((a, b) => b - a);
    for (const level of [...new Set(levels)]) {
      const value = pickLang(row["category_l" + level], row["category_l" + level + "_ar"]);
      if (value) return value;
    }
    return "";
  }

  function displayProductName(value) {
    return text(value).replace(/\s+/g, " ").trim().replace(
      /-\s*(\d+(?:[.,]\d+)?)\s*(ml|l|kg|g)\s*$/i,
      (match, amount, unit) => " · " + amount + " " + unit);
  }

  function productSummaryCard(row, data, onDetails, onHistory) {
    const offer = (data && data.offer) || {};
    const details = (data && data.details) || [];
    const box = el("article", "selected-product-card");
    const media = el("div", "selected-product-media");
    const imageStage = el("div", "selected-product-image-stage");
    media.appendChild(imageStage);
    // ORDER IS THE SHOP'S, and this filter must never add a sort of its own.
    // The rank each connector recorded is decoded by the query that produced
    // these rows (reports.py stated_order), so images[0] below is the picture
    // the SOURCE leads with. Sorting here — by filename, by size, by anything
    // that looks like a main image — would overrule the shop about its own
    // product, and would fix only this card while the export still disagreed.
    const images = details
      .filter((item) => (item.group || "") === "Media" && safeUrl(item.url))
      .map((item) => ({url: safeUrl(item.url), alt: text(item.value || "")}));
    if (images.length) {
      const main = document.createElement("img");
      main.src = images[0].url;
      main.alt = images[0].alt;
      main.loading = "lazy";
      imageStage.appendChild(main);
      const count = el("span", "selected-product-image-count", "1 / " + images.length);
      imageStage.appendChild(count);
      const thumbs = el("div", "selected-product-thumbs");
      let current = 0;
      const showImage = (index) => {
        current = (index + images.length) % images.length;
        main.src = images[current].url;
        main.alt = images[current].alt;
        count.textContent = (current + 1) + " / " + images.length;
        thumbs.querySelectorAll("button").forEach((item, itemIndex) =>
          item.classList.toggle("is-active", itemIndex === current));
      };
      if (images.length > 1) {
        const previous = el("button", "selected-product-image-nav is-previous", "‹");
        previous.type = "button";
        previous.setAttribute("aria-label", "Previous product image");
        previous.addEventListener("click", () => showImage(current - 1));
        const next = el("button", "selected-product-image-nav is-next", "›");
        next.type = "button";
        next.setAttribute("aria-label", "Next product image");
        next.addEventListener("click", () => showImage(current + 1));
        imageStage.append(previous, next);
      }
      // Keep the media block the same height for every card. A product with one
      // picture still gets its one thumbnail; otherwise its title jumps a full
      // rail above a neighbouring product that happens to have two pictures.
      images.forEach((image, index) => {
        const thumb = el("button", index === 0 ? "is-active" : "");
        thumb.type = "button";
        thumb.setAttribute("aria-label", "Show image " + (index + 1));
        const picture = document.createElement("img");
        picture.src = image.url;
        picture.alt = "";
        picture.loading = "lazy";
        thumb.appendChild(picture);
        thumb.addEventListener("click", () => showImage(index));
        thumbs.appendChild(thumb);
      });
      media.appendChild(thumbs);
    } else {
      const empty = el("div", "selected-product-image-empty",
        data ? "No product image" : "Loading product image…");
      imageStage.appendChild(empty);
    }
    if (images.length) box.appendChild(media);

    const body = el("div", "selected-product-body");
    const titleRow = el("div", "selected-product-title-row");
    const name = el("h3", "selected-product-name", displayProductName(
      pickLang(row.product_name, row.product_name_ar) ||
      pickLang(offer.product_name, offer.product_name_ar) ||
      offer.name || "Unnamed record"));
    name.dir = "auto";
    titleRow.appendChild(name);
    const live = safeUrl(row.product_link || offer.product_link || "");
    if (live) {
      const visit = el("a", "selected-product-site-link");
      visit.href = live;
      visit.target = "_blank";
      visit.rel = "noopener noreferrer";
      visit.title = "Open on site";
      visit.setAttribute("aria-label", "Open product on site");
      visit.appendChild(materialIconElement("material-open-in-new", "selected-product-site-icon"));
      titleRow.appendChild(visit);
    }
    body.appendChild(titleRow);
    const description = shortDescription(details);
    if (description) {
      const short = el("p", "selected-product-description", description);
      short.dir = "auto";
      body.appendChild(short);
    }

    const categoryLevel = deepestCategoryLevel(row);
    if (categoryLevel) {
      const category = el("div", "selected-product-category");
      category.appendChild(el("span", "selected-product-category-label", "Category"));
      const value = el("strong", "selected-product-category-value", categoryLevel);
      // The card truncates this to one line so every card's rows line up. A
      // truncation is only allowed to decide WHERE a value is shown, never
      // what it says, so the whole value stays readable here and in the
      // inspector — «أنظمة الإطفاء > طفايات الحريق اليدوية» is a real one that
      // does not fit.
      value.title = categoryLevel;
      value.dir = "auto";
      category.appendChild(value);
      body.appendChild(category);
    }

    const currentPrice = row.price !== undefined && row.price !== null && row.price !== ""
      ? row.price
      : row.effective_price;
    const price = el("div", "selected-product-price");
    price.appendChild(el("span", "selected-product-price-label", "Current price"));
    const value = el("strong", "");
    value.appendChild(money(currentPrice, row.currency || offer.currency,
                            basisOf(offer, row)));
    price.appendChild(value);
    body.appendChild(price);

    const actions = el("div", "selected-product-actions");
    const detailsButton = el("button", "record-action", "Details");
    detailsButton.type = "button";
    detailsButton.dataset.inspectorView = "details";
    detailsButton.disabled = !data;
    detailsButton.addEventListener("click", () => onDetails(data, row, detailsButton));
    actions.appendChild(detailsButton);
    const historyButton = el("button", "record-action", "History");
    historyButton.type = "button";
    historyButton.dataset.inspectorView = "history";
    historyButton.disabled = !data;
    historyButton.addEventListener("click", () =>
      (onHistory || onDetails)(data, row, historyButton));
    actions.appendChild(historyButton);
    body.appendChild(actions);
    box.appendChild(body);
    return box;
  }

  function renderOfferPanel(panel, data, offerId, mode, options) {
    panel.textContent = "";
    panel.className = "record-panel";
    const preservedSelection = options && options.selectedRows;
    openOfferData = preservedSelection ? null : data;
    openSelectedRows = preservedSelection || null;
    const offer = data.offer || {};
    const row = openOfferRow || {};
    const details = data.details || [];
    // ONE table drives three things that used to be three lists: which buttons
    // the inspector rail carries, in what order, and which button a group's
    // card lands under. They drifted the moment the vocabulary grew to seven --
    // Store and Site metadata had no button and were being stacked under
    // Specifications, three headings deep in one column.
    //
    // Order is a display judgement: what the product IS, then the properties
    // measured of it, then what is known about it, then how THIS store handles
    // it, then facts about the page rather than the product, then the files.
    //
    // "Details" is not a group -- it is the fallback below for a row that
    // arrived without one. ("Specs" was a real group until 0043 merged it into
    // Specifications; kept here so an un-recrawled source still lands somewhere
    // rather than growing a card of its own.) Media is absent on purpose: the
    // product card already owns the gallery.
    const PRICE_FACTS = new Set(["price_min", "price_max", "price_trade"]);
    const DETAIL_SECTIONS = [
      {key: "description", label: "Description", icon: "material-description",
       groups: ["Description"]},
      {key: "specifications", label: "Specifications", icon: "material-tune",
       groups: ["Specifications", "Specs", "Details"]},
      {key: "more-information", label: "More information", icon: "material-info",
       groups: ["More information"]},
      // material-shopping-cart, not material-storage: the shop's handling of the product.
      {key: "store", label: "Store", icon: "material-shopping-cart",
       groups: ["Store"]},
      // material-dns is the sprite's site/domain glyph. NOT material-language -- that is the
      // AR/EN toggle a few centimetres away in this same panel.
      {key: "site-metadata", label: "Site metadata", icon: "material-dns",
       groups: ["Site metadata"]},
      {key: "attachments", label: "Attachments", icon: "material-insert-drive-file",
       groups: ["Attachments"]},
    ];
    const HISTORY_SECTIONS = [
      {key: "price", label: "Price history", icon: "material-trending-up"},
      // The moved price facts (#1835) have a section of their own, so no card History
      // already draws gives up height to them. The sprite's symbol, until #1057 moves the
      // product to Lucide (docs/DESIGN-SYSTEM.md, Principles, item 6). The column menu's
      // auto-fit and expand-all items draw it too; #1057 gives a range its own glyph.
      {key: "range", label: "Price range", icon: "material-unfold-more"},
      {key: "changes", label: "Changes", icon: "material-history"},
      {key: "observations", label: "Observations", icon: "material-schedule"},
    ];
    const sectionForGroup = (name) =>
      (DETAIL_SECTIONS.find((s) => s.groups.includes(name)) || {}).key
        || "specifications";
    const detailSections = new Map(DETAIL_SECTIONS.map((s) => [s.key, []]));
    const historySections = new Map(HISTORY_SECTIONS.map((s) => [s.key, []]));
    // One schema drives ordering, icons, availability and click behaviour for
    // both primary views. Only populated groups reach the rail, without
    // duplicating Details and History branches.
    const INSPECTOR_VIEWS = [
      {key: "details", label: "Details", icon: "material-view-stream",
       definitions: DETAIL_SECTIONS, sections: detailSections},
      {key: "history", label: "History", icon: "material-history",
       definitions: HISTORY_SECTIONS, sections: historySections},
    ];

    const workspace = el("div", "record-product-workspace");
    const productGrid = el("div", "selected-product-grid is-single");
    const inspector = el("section", "record-inspector");
    inspector.setAttribute("aria-label", "Selected product information");
    inspector.setAttribute("aria-hidden", "true");
    inspector.inert = true;

    const inspectorMain = el("div", "record-inspector-main");
    const inspectorNav = el("nav", "record-inspector-nav");
    inspectorNav.setAttribute("aria-label", "Product information sections");
    const inspectorContent = el("div", "record-inspector-content");
    inspectorMain.append(inspectorNav, inspectorContent);
    inspector.appendChild(inspectorMain);

    const summary = productSummaryCard(
      row,
      data,
      () => toggleInspector("details"),
      () => toggleInspector("history"));
    productGrid.appendChild(summary);
    workspace.append(productGrid, inspector);
    panel.appendChild(workspace);

    function setSummaryMode(view) {
      summary.querySelectorAll("[data-inspector-view]").forEach((button) => {
        const active = workspace.classList.contains("has-inspector") &&
          button.dataset.inspectorView === view;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", String(active));
        button.setAttribute("aria-expanded", String(active));
      });
    }

    function inspectorNavButton(item, active, onClick, className) {
      const button = el("button", (className || "") + (active ? " is-active" : ""));
      button.type = "button";
      button.title = item.label;
      button.setAttribute("aria-label", item.label);
      button.setAttribute("aria-pressed", String(active));
      button.appendChild(materialIconElement(item.icon, "record-inspector-nav-icon"));
      button.addEventListener("click", onClick);
      return button;
    }

    function renderInspector(view, requestedKey) {
      const selectedView = INSPECTOR_VIEWS.find((item) => item.key === view)
        || INSPECTOR_VIEWS[0];
      const definitions = selectedView.definitions;
      const sections = selectedView.sections;
      const populated = definitions.filter((item) => sections.get(item.key).length);
      const validRequested = populated.some((item) => item.key === requestedKey);
      const activeKey = validRequested
        ? requestedKey
        : (populated[0] ? populated[0].key : "");
      inspector.dataset.view = selectedView.key;
      setSummaryMode(selectedView.key);
      inspectorNav.textContent = "";
      inspectorContent.textContent = "";

      const modeGroup = el("div",
        "record-inspector-nav-group record-inspector-nav-primary");
      INSPECTOR_VIEWS.forEach((item) => {
        modeGroup.appendChild(inspectorNavButton(
          item,
          item.key === selectedView.key,
          () => renderInspector(item.key),
          "record-inspector-nav-mode"));
      });
      inspectorNav.appendChild(modeGroup);
      if (populated.length) {
        const divider = el("span", "record-inspector-nav-divider");
        divider.setAttribute("role", "separator");
        inspectorNav.appendChild(divider);
        const sectionGroup = el("div",
          "record-inspector-nav-group record-inspector-nav-sections");
        populated.forEach((item) => {
          sectionGroup.appendChild(inspectorNavButton(
            item,
            item.key === activeKey,
            () => renderInspector(selectedView.key, item.key),
            "record-inspector-nav-section"));
        });
        inspectorNav.appendChild(sectionGroup);
      }

      if (!activeKey) {
        inspectorContent.appendChild(el("div", "record-inspector-empty",
          "No " + selectedView.label.toLowerCase() + " are available for this product."));
        if (selectedView.key === "history") inspectorContent.appendChild(fullRecordAction());
        return;
      }
      const sectionCards = sections.get(activeKey);
      const cards = el("div", "record-cards");
      sectionCards.forEach((section) => cards.appendChild(section));
      inspectorContent.appendChild(cards);
      if (selectedView.key === "history") inspectorContent.appendChild(fullRecordAction());
    }

    function fullRecordAction() {
      const footer = el("footer", "record-inspector-footer");
      const full = el("a", "record-action record-action-subtle", "Full record");
      full.href = BASE + "/source/" + encodeURIComponent(SOURCE) + "/offer/" + row.offer_id;
      footer.appendChild(full);
      return footer;
    }

    function toggleInspector(view) {
      const open = workspace.classList.contains("has-inspector");
      if (open && inspector.dataset.view === view) {
        hideInspector();
        return;
      }
      openOfferMode = view;
      inspector.inert = false;
      inspector.setAttribute("aria-hidden", "false");
      workspace.classList.add("has-inspector");
      panel.classList.add("has-expanded-details");
      renderInspector(view);
    }

    function hideInspector() {
      openOfferMode = "record";
      inspector.inert = true;
      inspector.setAttribute("aria-hidden", "true");
      workspace.classList.remove("has-inspector");
      panel.classList.remove("has-expanded-details");
      setSummaryMode("");
    }

    // Name and classification in the language the toggle is set to, falling
    // back to the one the source published when it published only one.
    // The details the source printed for this product — colours, lengths,
    // categories, warranties — grouped as the page grouped them. Scraped
    // content throughout: names as text, URLs linked only when they parse.
    //
    // Fields that left the table are shown on the card instead, so nothing is ever lost
    // by tidying the grid: hide moves a field into the details, show moves it back. Each
    // one is listed, and an offer without it reads "—" where its table cell would be
    // blank: Studio's read-only record lists every property and marks an empty one
    // (UserOverview.tsx@86c813ec:485-519). The engine sends only the columns this source
    // fills on some row (column_presence), so no line lists a fact the shop never states.
    // Each line is drawn by its column's own cell formatter, so it reads what the cell
    // reads: «In stock», the country beside its code, the price with its unit, and the tax
    // state Tax prints in place of its empty field (#1828). The three price facts he sent
    // to the card are the one exception, in movedCard below.
    const cellContent = (column) => {
      const draw = formatterFor(column.key);
      if (!draw) return text(openOfferRow[column.key]);
      return draw({getValue: () => openOfferRow[column.key], getField: () => column.key,
                   getRow: () => ({getData: () => openOfferRow}), getElement: () => null});
    };
    const moved = openOfferRow ? (payload.moved_to_details || []) : [];
    // A moved column whose key the record also holds as a detail is one fact in two
    // places (SIKA's stock count). The column is the one shown, "—" and all: it is the
    // latest observation, and the stored detail can be older, reading 7 where the shop
    // now states 0 (#100).
    const movedKeys = new Set(moved.map((column) => column.key));
    if (details.length) {
      const groups = new Map();
      details.forEach((d) => {
        if (movedKeys.has(d.code)) return;
        const key = d.group || "Details";
        // The product card already owns the complete gallery. Repeating media
        // inside the inspector wastes the space reserved for product facts.
        if (key === "Media") return;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(d);
      });
      // Order comes from DETAIL_SECTIONS, so the card order and the rail order
      // cannot disagree. A group a connector invents that the table does not
      // know sorts last and lands under Specifications rather than vanishing.
      const order = DETAIL_SECTIONS.flatMap((s) => s.groups);
      const names = [...groups.keys()].sort((a, b) => {
        const rankA = order.indexOf(a), rankB = order.indexOf(b);
        return (rankA < 0 ? order.length : rankA) - (rankB < 0 ? order.length : rankB);
      });
      // One definition, used by two branches: keywords sit under Site metadata
      // since 0046, but a source that has not been re-crawled still has them
      // filed under Description, and both must render them as chips.
      const isKeywordRow = (item) => {
        const code = (item.code || "").toLowerCase();
        const label = (item.label || "").trim().toLowerCase();
        return code.startsWith("keywords") || label === "keywords";
      };
      names.forEach((name) => {
        const items = groups.get(name);
        if (name === "Description") {
          const fullRows = items.filter((item) =>
            (item.code || "").toLowerCase().startsWith("full_description"));
          const keywordRows = items.filter(isKeywordRow);
          const withoutShortOrKeywords = items.filter((item) =>
            !(item.code || "").toLowerCase().startsWith("short_description") &&
            !isKeywordRow(item));
          const paired = pairByLanguage(fullRows.length
            ? fullRows
            : (withoutShortOrKeywords.length ? withoutShortOrKeywords : items));
          const databaseTitle = text((paired.find((entry) =>
            text(entry.label)) || {}).label);
          const box = card(databaseTitle, "record-card-wide record-card-prose");
          const body = cardBody(box);
          paired.forEach((entry, index) => {
            const label = (entry.label || "").trim();
            if (index > 0 && label &&
                label.toLowerCase() !== databaseTitle.toLowerCase()) {
              body.appendChild(el("h4", "record-prose-title", label));
            }
            body.appendChild(prose(entry.value, databaseTitle ? [databaseTitle] : []));
          });
          const keywords = pairByLanguage(keywordRows);
          if (keywords.length) body.appendChild(keywordSection(keywords));
          detailSections.get("description").push(box);
          return;
        }
        if (name === "Attachments") {
          const paired = pairByLanguage(items);
          const box = card(name, "record-card-wide");
          cardBody(box).appendChild(fileCards(paired));
          detailSections.get("attachments").push(box);
          return;
        }
        const box = card(name);
        const body = cardBody(box);
        // Keywords are search terms, not a measurement, and read far better as
        // chips than as a value in a two-column list. They were rendered that
        // way inside Description until 0046 refiled them under Site metadata —
        // the rendering follows the fact, not the heading it used to sit under,
        // or the move would have quietly cost the owner the better view.
        // Split BEFORE pairing: pairByLanguage returns display entries and does
        // not carry `code` through, so after it the ar/en pair is unidentifiable.
        const keywordRows = items.filter(isKeywordRow);
        const rest = items.filter((item) => !isKeywordRow(item));
        if (rest.length) body.appendChild(specList(pairByLanguage(rest)));
        if (keywordRows.length) {
          body.appendChild(keywordSection(pairByLanguage(keywordRows)));
        }
        detailSections.get(sectionForGroup(name)).push(box);
      });
    }

    // The moved fields he sent to the card have a section of their own (#1835).
    const movedCard = (title, columns, sections, key) => {
      if (!columns.length) return;
      // A card that joins others in a section takes the height its rows need, up to the
      // equal share every card there has, so the card already there keeps the rest and
      // never loses its own rows (#1828). Alone, it fills its section like any other.
      const box = card(title, sections.get(key).length ? "record-card-fit" : "");
      cardBody(box).appendChild(specList(columns.map((column) => {
        const label = column.label || column.key;
        // The same money() Price changes prints, unit and all. The table's own cells for
        // these columns format them apart: #2002.
        if (PRICE_FACTS.has(column.key)) {
          return {label, value: money(openOfferRow[column.key], openOfferRow.currency,
                                      basisOf(openOfferRow, offer)).textContent};
        }
        const shown = cellContent(column);
        const blank = !(shown instanceof Node ? shown.textContent : text(shown)).trim();
        if (blank) return {label, value: "—"};
        return shown instanceof Node ? {label, node: shown} : {label, value: shown};
      })));
      sections.get(key).push(box);
    };
    // A column that names no card section (an older engine, the dataset producer) lands
    // in the general card, never nowhere: movedKeys has already hidden its detail.
    const CARD_SECTIONS = new Set(["Store", "History"]);
    const movedTo = (section) => moved.filter((column) =>
      (CARD_SECTIONS.has(column.section) ? column.section : "") === section);
    movedCard("This offer", movedTo("Store"), detailSections, "store");
    movedCard("Price range", movedTo("History"), historySections, "range");
    movedCard("Moved out of the table", movedTo(""), detailSections, "specifications");

    // The change-only timeline: the first price and each REAL move.
    const periods = data.periods || [];
    if (periods.length) {
      const timeline = card("Price changes", "record-card-wide");
      const timelineBody = cardBody(timeline);
      timelineBody.appendChild(miniTable(
        ["From", "Until", "Price", "Why it opened"],
        periods.map((p) => [
          // Instants, so they follow the display zone like every other time in
          // the product — and a period that opened at 23:30 UTC belongs to the
          // NEXT day in Riyadh, which is the whole reason this converts before
          // it truncates rather than after (spec 33 §6.7).
          ScrapeXTime.node(p.first_detected_at, "date"),
          p.closed_at ? ScrapeXTime.node(p.closed_at, "date") : "current",
          money(p.price, p.currency, basisOf(offer)),
          (p.opened_because || "").replace(/_/g, " "),
        ])));
      historySections.get("price").push(timeline);
    }

    const changes = data.changes || [];
    if (changes.length) {
      const feed = card("Changes", "record-card-wide");
      const feedBody = cardBody(feed);
      feedBody.appendChild(miniTable(
        ["Detected", "What", "Previous", "New", "Change"],
        changes.map((c) => {
          const when = ScrapeXTime.node(c.detected_at);
          when.classList.add("muted");
          return [
            when,
            c.field_label || "",
            c.display_previous || "—",
            (c.display_new || "—") + (c.unit && c.field_label === "price" ? " / " + c.unit : ""),
            c.display_change || "—",
          ];
        })));
      historySections.get("changes").push(feed);
    }

    const observations = data.observations || [];
    if (observations.length) {
      const recorded = card("What was recorded", "record-card-wide");
      const recordedBody = cardBody(recorded);
      recordedBody.appendChild(miniTable(
        ["Date", "Price", "Where it came from"],
        observations.map((o) => [
          // NOT ScrapeXTime. A calendar date, unlike first_detected_at and
          // closed_at forty lines above — whose comment argues FOR
          // converting and does not cover this one. Same table, opposite
          // rule, so it is written down here rather than inferred.
          o.business_date || "",
          money(o.price, o.currency, basisOf(offer)),
          o.provenance === "reported" ? "reported by the source" : "observed by a crawl",
        ])));
      // The list is bounded and the count is not, so the card says so in its footer,
      // outside the scrolling body, naming what it counts: Supabase's CardFooter
      // (card.tsx@86c813ec:56-65) as Studio's table uses it
      // (PlatformWebhooksEndpointDetails.tsx@86c813ec:359-363).
      if ((data.observations_total || 0) > observations.length) {
        recorded.appendChild(el("footer", "record-card-foot",
          `Showing the latest ${observations.length} of ${data.observations_total} observations`));
      }
      historySections.get("observations").push(recorded);
    }

    if (mode === "details" || mode === "history") toggleInspector(mode);

    panel.focus({preventScroll: true});
    panel.scrollIntoView({behavior: "smooth", block: "nearest"});
  }

  // ---- more than one row selected: one product card per selected row --------
  function renderSelectedCardsPanel(rowsData) {
    const panel = document.getElementById("offer-panel");
    if (!panel) return;
    openOfferId = null;
    panel.hidden = false;
    panel.textContent = "";
    panel.className = "record-panel is-multi";

    openSelectedRows = rowsData;
    openOfferData = null;
    const productGrid = el("div", rowsData.length === 2
      ? "selected-product-grid is-pair"
      : "selected-product-grid");
    // THE INSPECTOR SITS BESIDE THE CARD IT BELONGS TO, and that is the whole
    // point of opening it from a card rather than from the table. The first
    // version hid the card and put a full-width panel above the grid, so the
    // record you clicked vanished at the moment you asked to look at it, and
    // nothing on screen still said WHICH record you were reading.
    //
    // It is therefore a grid ITEM, inserted straight after its own card, not a
    // block outside the grid: the card keeps its place, the inspector takes
    // the next cell, and the remaining cards flow below on their own row.
    const detailHost = el("div", "selected-product-detail-host");
    detailHost.hidden = true;
    panel.append(productGrid);
    const selection = rowsData;
    let focusedOfferId = null;
    let focusedView = null;
    let focusedCard = null;
    const setFocusedButton = (button) => {
      productGrid.querySelectorAll("[data-inspector-view]").forEach((item) => {
        const active = item === button;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-pressed", String(active));
        item.setAttribute("aria-expanded", String(active));
      });
    };
    const focusRecord = (row, data, view, button) => {
      const sameView = !detailHost.hidden &&
        focusedOfferId === row.offer_id && focusedView === view;
      if (sameView) {
        detailHost.hidden = true;
        detailHost.textContent = "";
        detailHost.remove();
        if (focusedCard) focusedCard.classList.remove("is-focused");
        productGrid.classList.remove("has-focused-record");
        focusedOfferId = null;
        focusedView = null;
        focusedCard = null;
        setFocusedButton(null);
        return;
      }
      if (focusedCard) focusedCard.classList.remove("is-focused");
      focusedOfferId = row.offer_id;
      focusedView = view;
      focusedCard = button && button.closest(".selected-product-card");
      setFocusedButton(button);
      if (focusedCard) {
        focusedCard.classList.add("is-focused");
        // after(), never appendChild(): the inspector must follow ITS card in
        // document order, or the grid places it wherever it happens to land
        // and "beside" becomes a coincidence of how many cards are selected.
        focusedCard.after(detailHost);
      } else {
        productGrid.appendChild(detailHost);
      }
      productGrid.classList.add("has-focused-record");
      detailHost.hidden = false;
      detailHost.textContent = "";
      const detailPanel = el("section", "record-panel");
      detailPanel.tabIndex = -1;
      detailHost.appendChild(detailPanel);
      openOfferRow = row;
      openOfferMode = view;
      renderOfferPanel(detailPanel, data, row.offer_id, view,
        {selectedRows: selection});
      detailHost.scrollIntoView({behavior: "smooth", block: "nearest"});
    };
    rowsData.forEach((row) => {
      const placeholder = productSummaryCard(row, null, () => {}, () => {});
      productGrid.appendChild(placeholder);
      fetch(BASE + "/api/offer/" + encodeURIComponent(SOURCE) + "/" + row.offer_id)
        .then((response) => response.ok
          ? response.json()
          : Promise.reject(new Error("HTTP " + response.status)))
        .then((data) => {
          if (openSelectedRows !== selection || !placeholder.isConnected) return;
          placeholder.replaceWith(productSummaryCard(
            row,
            data,
            (offerData, selectedRow, button) =>
              focusRecord(selectedRow, offerData, "details", button),
            (offerData, selectedRow, button) =>
              focusRecord(selectedRow, offerData, "history", button)));
        })
        .catch(() => {
          if (openSelectedRows !== selection || !placeholder.isConnected) return;
          placeholder.classList.add("has-error");
          const empty = placeholder.querySelector(".selected-product-image-empty");
          const description = placeholder.querySelector(".selected-product-description");
          if (empty) empty.textContent = "No product image";
          if (description) description.textContent = "Product details are unavailable right now.";
        });
    });
    panel.focus({preventScroll: true});
    panel.scrollIntoView({behavior: "smooth", block: "nearest"});
  }

  // ---- export ---------------------------------------------------------------
  function wireExport() {
    if (!toolbar) return;
    const root = toolbar.querySelector(".split-button");
    if (!root) return;
    // The SHARED split button — the same open/close/aria/escape/outside-click
    // behaviour the Activity panel's log control uses. What each action DOES
    // stays here, because that is the part that genuinely differs.
    window.ScrapeXSplitButton.wire(root, (kind) => {
      const name = SOURCE + "-" + new Date().toISOString().slice(0, 10);
      // CSV and JSON are THIS VIEW: your filters, your column order, your
      // hidden columns. Exporting something other than what is on screen is
      // how a spreadsheet and a screen start disagreeing.
      if (kind === "csv") table.download("csv", name + ".csv");
      else if (kind === "json") table.download("json", name + ".json");
      // Excel is the WHOLE RECORD, and it comes from the server. Two reasons.
      // The browser cannot build it: the details, the price history and the
      // provenance are not in the grid. And it never could — this once called
      // the previous renderer's xlsx writer, which needs a SheetJS library that
      // has never been vendored here, so the button logged a console error and
      // produced no file at all, silently, for as long as it existed.
      else if (kind === "xlsx") window.location = BASE + "/export/" + encodeURIComponent(SOURCE) + ".xlsx";
    });
  }

  // The command bar's way into Choose Columns. It exists because the column
  // header menu — the only other way in — is carried by the columns, and the
  // chooser can remove all of them.
  function wireColumnsButton() {
    const button = document.getElementById("grid-columns-button");
    if (!button || button.dataset.wired) return;
    button.dataset.wired = "1";
    button.addEventListener("click", openColumnChooser);
  }

  function wireFeatures() {
    const panel = document.getElementById("grid-features");
    // Once, as wireColumnsButton is: every answer the grid draws calls each
    // wirer, and a second set of listeners would build the table twice per
    // toggle.
    if (!panel || panel.dataset.wired) return;
    panel.dataset.wired = "1";
    panel.querySelectorAll("[data-feature]").forEach((box) => {
      const name = box.dataset.feature;
      box.checked = !!features[name];
      box.addEventListener("change", () => {
        features[name] = box.checked;
        // These two switches say whether the capability is OFFERED, and nothing
        // more. Turning one off must therefore also drop a choice made while it
        // was on, or the table would stay grouped by a control that is now off.
        if (name === "tree" && !box.checked && groupedBy.length) {
          groupedBy = [];
          rememberGroups();
        }
        if (name === "rows" && !box.checked && treeBy) { treeBy = ""; rememberChoice(TREE_KEY, ""); }
        saveFeatures();
        build();
      });
    });
    // Behave like a compact tool popup: Escape and an outside click close it,
    // while the native summary remains the only open/close control.
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        panel.removeAttribute("open");
        panel.querySelector("summary").focus();
      }
    });
    document.addEventListener("pointerdown", (event) => {
      if (panel.open && !panel.contains(event.target)) panel.removeAttribute("open");
    });
  }

  // No stored answer means "whatever this source is set to", so the parameter
  // is left off entirely rather than sent as a false that would override it.
  let foldChoice = null;
  try { foldChoice = localStorage.getItem("scrapex-fold-variants-" + SOURCE); }
  catch (err) { foldChoice = null; }

  // ---- loading, and loading again when the host asks -----------------------
  //
  // A REFRESH IS THE FIRST LOAD RUN AGAIN WITH A TABLE ON SCREEN (#1198). The
  // answer replaces the module's payload WHOLE, because the tax column, the
  // filter popups, the truncation note and nesting all read it; build() draws
  // it, keeping the reader's sort, filters, pins, widths and grouping; and only
  // the NEWEST ask paints. An ask that a newer one overtakes settles at once as
  // superseded, so a slow answer can never put an older selection on screen.
  const SUPERSEDED = Object.freeze({state: "superseded"});
  const busyHost = viewport || mount;
  let loadTicket = 0;
  let supersede = null;

  // The table on screen, once it is built. A build the reader starts while
  // this waits (grouping, a pin) replaces the promise, so wait for that too.
  function whenTableBuilt() {
    const waiting = tableReady;
    return waiting.then(() => (waiting === tableReady ? undefined : whenTableBuilt()));
  }

  function draw(data, current) {
    return whenTableBuilt().then(() => {
      if (!current()) return undefined;
      // The rows an open record came from are going, and destroying a table
      // dispatches no deselection that would close it. An open header popup
      // needs nothing: the renderer closes it when build() destroys the table.
      if (table) closeOfferPanel();
      payload = data;
      unitRows.clear();
      for (const row of payload.rows) {
        if (row.unit) unitRows.set(readValue("unit", row), row);
      }
      // Before the empty-source return below. A source with no rows still has
      // columns to arrange, and a door that only appears once there is data is
      // not a door.
      wireColumnsButton();
      // "No records yet." is true only of the source itself: no table on
      // screen, and an answer no selection narrowed. A selection that matches
      // nothing is a built grid showing its own empty row, with every control
      // still in reach.
      const nodes = payload.filtered_by && payload.filtered_by.nodes;
      const filtered = Array.isArray(nodes) && nodes.length > 0;
      if (!payload.rows.length && !filtered && !table) {
        if (note) { note.hidden = false; note.textContent = "No records yet."; }
        return undefined;
      }
      build();
      wireExport();
      wireFeatures();
      wireFoldToggle();
      return whenTableBuilt();
    });
  }

  function load(refreshing) {
    const ticket = ++loadTicket;
    const current = () => ticket === loadTicket;
    if (supersede) supersede();
    return new Promise((settle) => {
      supersede = () => settle(SUPERSEDED);
      const finish = (outcome) => {
        if (!current()) return;
        supersede = null;
        busyHost.removeAttribute("aria-busy");
        settle(outcome);
      };
      // Inside a promise, so a loader that throws, or answers a plain value,
      // reaches the same failure path as one that rejects (#1233).
      new Promise((resolve) => resolve(loadTable("/api/table/" + encodeURIComponent(SOURCE)
        + (foldChoice === "on" ? "?fold=1" : foldChoice === "off" ? "?fold=0" : ""))))
        .then((data) => {
          if (!current()) return undefined;
          if (!data || !Array.isArray(data.rows) || !Array.isArray(data.columns)
              || !data.rows.every((row) => row !== null && typeof row === "object")
              || !data.columns.every((column) => column && typeof column.key === "string")) {
            throw new Error("the answer is not a table");
          }
          // The renderer was asked for when this script started, beside the
          // table; a renderer that never loaded fails this load, by name.
          return rendererReady.then(() => draw(data, current));
        })
        .then(() => finish(Object.freeze({state: "drawn", payload})), (reason) => {
          if (!current()) return;
          const error = reason instanceof Error ? reason
            : new Error(reason === undefined ? "the loader gave no reason" : String(reason));
          // A failed refresh keeps the rows on screen and tells only the host;
          // the page says it only when there is no table to keep.
          if (note && (!refreshing || !table)) {
            note.hidden = false;
            note.textContent = "Could not load the table: " + error.message;
          }
          finish(Object.freeze({state: "failed", error}));
        });
    });
  }

  // The one thing a host may ask of the grid (#1198). The previous rows stay on
  // screen, marked busy and dimmed, until the newest answer is drawn.
  function refresh() {
    busyHost.setAttribute("aria-busy", "true");
    return load(true).then((outcome) => {
      if (outcome.state === "failed") throw outcome.error;
      return outcome;
    });
  }

  load(false);
  if (connect) connect(Object.freeze({refresh}));
})();

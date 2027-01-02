// The table of every source and how far each has come (#1956): what its cells say.
//
// PURE, for datatable.js's reason: data.js cannot be imported under `node --test`, and a
// wrong word here tells him a source is further along than it is.
//
// WHAT COMES FROM WHERE. The engine knows whether a collector exists, what is stored and how
// the last crawl ended. The stored schedule says whether anything runs it. Only a study's own
// issue knows that it was studied, stopped, is being built or waits on him, so those come
// from that issue's labels, as the published list gives them when the page opens.

import { domainOf, statusWords } from "./jobsview.js";
import { PUBLIC_REPO } from "./releases.js";

export const SOURCE_TABLE_KEY = "source-table";
//: ONE SMALL FILE ON THE PUBLIC HUB, NEVER GITHUB'S API, as the engine's version is read
//: (`PLATFORM-PLAN` decisions 31 and 32): no limit of reads an hour, no address the privacy
//: policy does not list, and it outlives the source repository going private. A workflow
//: writes it when a study's labels change.
export const STUDIES_LIST =
  `https://raw.githubusercontent.com/${PUBLIC_REPO}/main/ScrapeX/json/studies.json`;

/** The published studies, or the reason the page says in their place. The list is whole or
 *  refused: part of one would call every study it missed "Under study". */
export function studiesFrom(status, body) {
  const not = (why) => ({studies: null, published: "", why});
  if (!status) return not("GitHub did not answer");
  if (status === 404) return not("no list of studies is published yet");
  if (status !== 200) return not(`GitHub refused the read (HTTP ${status})`);
  // AN EMPTY LIST IS REFUSED TOO: it would call every source "Under study". So is one that
  // does not say when it was written, because the page could not say how old it is.
  const studies = body?.studies;
  if (!Array.isArray(studies) || !studies.length || Number.isNaN(Date.parse(body.published_at))
      || !studies.every((one) => Number.isInteger(one?.number)
        && typeof one.title === "string" && Array.isArray(one.labels))) {
    return not("the published list could not be read");
  }
  return {studies, published: String(body.published_at), why: ""};
}

export const SOURCE_TABLE_COLUMNS = Object.freeze([
  {key: "source", label: "Source", width: 290},
  {key: "category", label: "Category", width: 222},
  {key: "stage", label: "Stage", width: 140, sort_by: "stage_rank"},
  {key: "tables", label: "Tables", width: 140},
  {key: "study", label: "Study", width: 140},
  {key: "observations", label: "Stored", width: 150, sort_by: "stored_rank"},
  {key: "last_crawl", label: "Last crawl", width: 280},
  {key: "last_error", label: "Last error", width: 320},
  {key: "scheduled", label: "Scheduled runs", width: 210},
  {key: "study_says", label: "Study says", width: 460},
  {key: "last_success", label: "Last success", width: 240},
  {key: "name", label: "Name", width: 280},
  {key: "name_ar", label: "Arabic name", width: 220},
  {key: "address", label: "Address", width: 320},
  {key: "country", label: "Country", width: 160},
  {key: "connector", label: "Connector", width: 220},
  {key: "products", label: "Products", width: 170},
  {key: "currency", label: "Currency", width: 170},
  //: NOT "tax": grid.js draws that key from a price row's own verdict.
  {key: "tax_proved", label: "Tax", width: 270},
  {key: "robots", label: "Robots (ScrapeX)", width: 270},
  {key: "pace", label: "Pace (ScrapeX)", width: 200},
  {key: "key", label: "Key", width: 280},
]);

const CATEGORY_WORDS = {products: "Products", organizations: "Organizations", tenders: "Tenders",
  exchange_rates: "Exchange rates"};
//: A bank's rates: stored in their own table, sold by nobody, opened by no page yet.
const RATES_FAMILY = "central-bank-rates";
//: Edit source's own select, `app.html`, one spelling.
const ROBOTS_WORDS = {default: "Use the tool default", obey: "Obey this site's robots.txt",
  custom: "A custom rule for this site"};
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

//: What "Not built" can say when no study was read: that the source was studied is not known.
const NOT_BUILT_UNREAD = "No collector exists yet. Whether it was studied was not read.";

/** What each stage means, for the legend and the badge. Read studies change one of them. */
export function stageSentences(studiesRead) {
  return studiesRead ? STAGE_SENTENCES : {...STAGE_SENTENCES, "Not built": NOT_BUILT_UNREAD};
}

//: IN THE ORDER THE LIST OPENS IN. THE TWO THAT MOVE COME FIRST, here and on a row: nothing
//: else on a row says either, while Tables, Stored and Scheduled runs still say what is built.
//: The rest are furthest along first. Each is one or two words, as `badge.mdx` asks of a Badge.
export const STAGE_SENTENCES = Object.freeze({
  "Needs you": "Its study or its build has a question only you can answer, built or not.",
  "In build": "A session is building it, or more of it, as marked on its study.",
  Active: "A collector exists and a stored schedule runs it.",
  Built: "A collector exists and no schedule runs it.",
  "Partly built": "Some of its tables are built and some are not.",
  "Not built": "Studied. No collector exists yet and nobody is marked as building it.",
  "Study stopped": "A study was filed and could not read the site.",
  "Under study": "On the list. No study of it is filed yet.",
});
const STAGE_ORDER = Object.keys(STAGE_SENTENCES);

//: THE LIST IS WRITTEN EVERY DAY, changed or not. One older than this has stopped being
//: written, and its stages would otherwise read as today's.
const LIST_IS_OLD_MS = 2 * 86_400_000;

/** BUILD: these two move out of app.js into a shared module, so one rule answers both. */
export function scheduleLabel(sched) {
  const freq = (sched && sched.frequency) || "manual";
  if (freq === "manual") return "Not scheduled";
  const day = freq === "weekly"
    ? " " + WEEKDAYS[sched.weekday == null ? 0 : Number(sched.weekday)] : "";
  return (freq === "weekly" ? "Weekly" : "Daily") + day + " " + (sched.run_at || "09:00");
}

export function scheduledRunsOn(source, sched) {
  return Boolean(source.active) && !(sched && sched.schedule_id != null && !sched.enabled);
}

const STUDY_TITLE = /^STUDY(?: \([a-z]+\))?: (?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)[ :—]/;

/** Each published study, as the table reads it. A title that names no host is reported. */
function parsedStudies(studies) {
  return studies.map((study) => {
    const title = study.title;
    const match = STUDY_TITLE.exec(title);
    const labels = new Set(study.labels);
    const planned = study.labels.map((name) => /^tables-(\d+)$/.exec(name)).find(Boolean);
    return {
      issue: {number: study.number, url: String(study.url || "")}, host: match ? match[1] : "",
      says: title.replace(/^STUDY(?: \([a-z]+\))?: /, ""),
      stopped: labels.has("study-stopped"), building: labels.has("building"),
      needs: labels.has("needs-him"), tables: planned ? Number(planned[1]) : 0,
    };
  });
}

function studyOf(domain, studies) {
  // THE STUDY THAT SAYS WHAT THE STAGE SAYS COMES FIRST: the first link is the one to open.
  const mine = studies.filter((one) => one.host
    && (one.host === domain || one.host.endsWith("." + domain)))
    .sort((a, b) => b.needs - a.needs || b.building - a.building);
  if (!mine.length) return null;
  return {
    issues: mine.map((one) => one.issue), says: mine.map((one) => one.says).join(" · "),
    stopped: mine.every((one) => one.stopped), building: mine.some((one) => one.building),
    needs: mine.some((one) => one.needs),
    tables: mine.reduce((sum, one) => sum + one.tables, 0),
  };
}

/** What one TABLE has come to. A label on the study speaks for the parts nobody has built. */
export function stageOf(row, sched, study, studiesRead) {
  if (row.implemented) {
    const scheduled = !row.kind && scheduleLabel(sched) !== "Not scheduled"
      && scheduledRunsOn(row, sched);
    return scheduled ? "Active" : "Built";
  }
  if (!studiesRead) return "Not built";
  if (!study) return "Under study";
  if (study.needs) return "Needs you";
  if (study.building) return "In build";
  return study.stopped ? "Study stopped" : "Not built";
}

/** What a SOURCE has come to: what moves first, then what its tables say together. */
function sourceStage(tables, partly, study) {
  if (study?.needs) return "Needs you";
  if (study?.building) return "In build";
  if (partly) return "Partly built";
  const stages = new Set(tables.map((one) => one.stage));
  return stages.size > 1 && stages.has("Active") ? "Built" : tables[0].stage;
}

export function stageTone(stage) {
  return stage === "Active" ? "accent" : "";
}

function rankOf(stage) {
  const at = STAGE_ORDER.indexOf(stage);
  return at < 0 ? STAGE_ORDER.length : at;
}

/** STAND-IN for #1872's `sourceGroups`: the build imports that one. */
export function sourceGroups(rows) {
  const byDomain = new Map();
  rows.forEach((row) => {
    const key = row.domain || row.source_key;
    if (!byDomain.has(key)) byDomain.set(key, []);
    byDomain.get(key).push(row);
  });
  return [...byDomain].map(([domain, parts]) => ({
    domain, parts,
    name: parts[0].domain_name || (parts.length === 1 ? parts[0].source_name : ""),
    name_ar: parts.length === 1 ? parts[0].source_name_ar || "" : "",
  }));
}

function connector(row) {
  if (!row.implemented) return "";
  return row.family === "generic" ? String(row.kind || "") : String(row.family || "");
}

function capitalised(text) {
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

function tableLink(key, site = "") {
  return `data.html?source=${encodeURIComponent(key)}`
    + (site ? `&site=${encodeURIComponent(site)}` : "");
}

function emptyFacts() {
  return {url: "", address: "", name: "", name_ar: "", tables: "", study: "", study_issues: [],
    study_says: "", observations: null, stored_unit: "", stored_rank: null, table_url: "",
    last_crawl: "", last_crawl_word: "", last_error: "", last_success: "", crawl_unknown: false,
    scheduled: "", country: "", connector: "", products: null, currency: "",
    tax_proved: "", robots: "", pace: "", key: ""};
}

function cells(row, source, stage, sched) {
  // A directory or a tender source has a job of its own; a price source shares its jobs.
  const job = row.last_job || row.last_run || null;
  const unsettled = job && job.status !== "completed";
  const built = Boolean(row.implemented);
  const rates = row.family === RATES_FAMILY;
  const stored = built ? Number((rates ? row.rates : row.observations) || 0) : null;
  const label = !built || row.kind ? "" : scheduleLabel(sched);
  return {
    ...emptyFacts(), source, url: row.base_url, address: row.base_url,
    name: row.source_name === domainOf(row.base_url) || row.source_name === row.domain
      ? "" : String(row.source_name || ""),
    name_ar: row.source_name_ar || "",
    category: CATEGORY_WORDS[row.category] || String(row.category || ""),
    stage, stage_rank: rankOf(stage),
    observations: stored, stored_rank: stored,
    stored_unit: row.kind === "tender" ? "tenders" : row.kind ? "rows" : rates ? "rates" : "prices",
    // NO LINK UNTIL A PAGE CAN SHOW IT: the Data page opens no tender and no rate (app.js).
    table_url: stored && row.kind !== "tender" && !rates ? tableLink(row.source_key, row.site_key) : "",
    last_crawl: job?.finished_at || row.last_success?.started_at || "",
    last_crawl_word: unsettled ? capitalised(statusWords(job.status)) : "",
    last_error: unsettled ? String(job.error_summary || "") : "",
    last_success: row.last_success?.started_at || "",
    scheduled: !label || label === "Not scheduled" || scheduledRunsOn(row, sched)
      ? label : `${label} · Off`,
    country: countries(row.countries),
    connector: connector(row),
    products: built && !row.kind && !rates ? Number(row.products || 0) : null,
    // A LIST ENTRY MUST NAME A CURRENCY AND A TAX, so an unbuilt source holds placeholders.
    currency: !built ? "" : row.currency_per_row ? "By country" : row.currency || "",
    // THE DATA PAGE'S OWN SENTENCE (scrapex/tax.py): what the source's evidence proves.
    tax_proved: built && !rates ? row.tax || "" : "",
    robots: ROBOTS_WORDS[row.robots] || String(row.robots || ""),
    pace: built ? (row.crawl_pace_s ? `${row.crawl_pace_s} s` : "Use the tool default") : "",
    key: row.source_key,
  };
}

/** One country, all of them, or how many a source names. Nothing declared says nothing. */
function countries(named) {
  if (!named?.length) return "";
  if (named.includes("*")) return "Worldwide";
  return named.length === 1 ? named[0] : `${named.length} countries`;
}

/** What a card folds (`coverage`, R-47) is a table of its source too, with its own count. */
function coverageRows(row, part) {
  return (row.coverage || []).filter((one) => one && one.dataset_key).map((one) => ({
    ...emptyFacts(), source: String(one.label || one.dataset_key),
    category: part.category, stage: part.stage, stage_rank: part.stage_rank,
    observations: Number(one.stored || 0), stored_rank: Number(one.stored || 0),
    stored_unit: "rows", crawl_unknown: true,
    table_url: Number(one.stored || 0) ? tableLink(one.dataset_key) : "",
    key: one.dataset_key,
  }));
}

/** worldbank.org publishes prices and tenders: each is said, because "Mixed" answers nothing.
 *  "And", because a column's filter lists two chosen values with a comma between them. */
function everyCategory(parts) {
  const order = Object.values(CATEGORY_WORDS);
  return [...new Set(parts.map((part) => part.category))]
    .sort((a, b) => order.indexOf(a) - order.indexOf(b)).join(" and ");
}

function withStudy(row, study) {
  if (!study) return row;
  return {...row, study: study.issues.map((issue) => `#${issue.number}`).join(" "),
    study_issues: study.issues, study_says: study.says};
}

/** ONE ROW PER DOMAIN AND EVERY TABLE IT MAKES INSIDE IT, his «فى مصادر بتعمل اكتر من جدول».
 *  Each table keeps its own number and opens by it; the source's row sums none. A denominator
 *  appears only where a study's label records what he took, or the registry names a part
 *  no collector reads yet. */
function tableRow(group, schedules, studies, studiesRead) {
  const first = group.parts[0];
  const alone = group.parts.length === 1;
  const title = alone ? domainOf(first.base_url) || group.domain : group.domain;
  const study = studyOf(group.domain, studies);
  const stageFor = (part) => stageOf(part, schedules.get(part.source_key), study, studiesRead);
  const tables = group.parts.flatMap((part) => {
    const own = cells(part, part.part_name || part.source_name, stageFor(part),
      schedules.get(part.source_key));
    return [own, ...coverageRows(part, own)];
  });
  const built = tables.filter((one) => one.observations !== null).length;
  const planned = study?.tables || (tables.length > 1 && built < tables.length ? tables.length : 0);
  const count = planned ? `${built} of ${planned}` : built ? String(built) : "";
  const partly = planned ? built > 0 && built < planned : false;
  const stage = sourceStage(tables, partly, study);
  if (tables.length === 1) {
    return withStudy({...cells(first, title, stage, schedules.get(first.source_key)),
      tables: count}, study);
  }
  const facts = alone ? cells(first, title, stage, schedules.get(first.source_key)) : {};
  return withStudy({
    ...emptyFacts(), ...facts,
    source: title, url: alone ? first.base_url : `https://${group.domain}`,
    address: alone ? first.base_url : "",
    name: group.name || "", name_ar: group.name_ar || "",
    category: everyCategory(tables), stage, stage_rank: rankOf(stage), tables: count,
    observations: null, stored_unit: "", table_url: "", last_crawl: "", last_crawl_word: "",
    last_error: "", last_success: "", products: null,
    stored_rank: Math.max(0, ...tables.map((one) => one.stored_rank || 0)),
    key: alone ? first.source_key : "",
    _children: tables.map((one) => ({...one, url: ""})),
  }, study);
}

/** The table, in the shape grid.js reads. A list that is not one fails here, by name. */
export function sourceTable(sources,
  {schedules = null, studies = null, published = "", why = ""} = {}) {
  if (!Array.isArray(sources) || !sources.every((row) => row && typeof row === "object"
      && typeof row.source_key === "string")) {
    throw new Error("The engine's answer is not a list of sources.");
  }
  // AN ENGINE STARTED BEFORE THIS TABLE lists its sources and says nothing of what it reads.
  if (!sources.every((row) => "category" in row)) {
    throw new Error("This engine is older than the table and does not say what it reads. "
      + "Restart it from the panel.");
  }
  const bySource = new Map((schedules || []).map((one) => [one.source_key, one]));
  const studied = parsedStudies(studies || []);
  const groups = sourceGroups(sources);
  const rows = groups.map((group) => tableRow(group, bySource, studied, studies !== null));
  rows.sort((a, b) => a.stage_rank - b.stage_rank || a.source.localeCompare(b.source));
  const domains = groups.map((group) => group.domain);
  const unmatched = studied.filter((one) => !one.host || !domains.some((domain) =>
    one.host === domain || one.host.endsWith("." + domain))).map((one) => one.issue.number);
  return {columns: SOURCE_TABLE_COLUMNS.map((column) => ({...column})), rows,
    tree: "source", total: rows.length, returned: rows.length, unmatched,
    schedules_read: schedules !== null, studies_read: studies !== null,
    studies_published: published, why_no_studies: why};
}

/** "96 sources, 19 tables: 1 needs you, ..." One count per domain, in the list's own order.
 *  `day` writes a moment as the page does, in his own time zone. */
export function sourceTableSummary(table, {now = Date.now(), day = String} = {}) {
  const rows = table?.rows || [];
  if (!rows.length) return "No sources yet. Add one from Library.";
  const counts = new Map();
  rows.forEach((row) => counts.set(row.stage, (counts.get(row.stage) || 0) + 1));
  const known = STAGE_ORDER.filter((stage) => counts.has(stage));
  const other = [...counts.keys()].filter((stage) => !STAGE_ORDER.includes(stage));
  const word = (stage) => (stage === "Needs you" && counts.get(stage) !== 1
    ? "need you" : stage.toLowerCase());
  const parts = [...known, ...other].map((stage) => `${counts.get(stage)} ${word(stage)}`);
  const tables = rows.reduce((sum, row) => sum + (row._children
    ? row._children.filter((one) => one.observations !== null).length
    : row.observations !== null ? 1 : 0), 0);
  const line = `${rows.length.toLocaleString()} ${rows.length === 1 ? "source" : "sources"}, `
    + `${tables.toLocaleString()} ${tables === 1 ? "table" : "tables"}: ${parts.join(", ")}.`;
  const notes = [];
  if (table.studies_read === false) {
    notes.push(`Study and build state not read: ${table.why_no_studies || "GitHub did not answer"}.`);
  } else if (now - Date.parse(table.studies_published) > LIST_IS_OLD_MS) {
    notes.push(`Study and build state is from ${day(table.studies_published)} `
      + "and may have changed since.");
  }
  if (table.schedules_read === false) notes.push("Schedules not read, so nothing reads as active.");
  const lost = table.unmatched || [];
  if (lost.length) {
    notes.push(`${lost.length} ${lost.length === 1 ? "study names" : "studies name"} no source `
      + `on this list: ${lost.slice(0, 3).map((issue) => `#${issue}`).join(", ")}`
      + `${lost.length > 3 ? ` and ${lost.length - 3} more` : ""}.`);
  }
  return [line, ...notes].join(" ");
}

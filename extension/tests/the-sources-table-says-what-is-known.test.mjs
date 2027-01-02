// What the sources table says of each source (#1956), a case for every finding of its reviews.
import assert from "node:assert/strict";
import test from "node:test";
import * as T from "../sourcetable.js";

const src = (domain, extra = {}) => ({source_key: domain.toUpperCase(), base_url: `https://${domain}`, domain,
  category: "products", implemented: false, active: false, ...extra});
const study = (n, domain, ...labels) => ({number: n, title: `STUDY: ${domain} — words`, url: "", labels: ["source-study", ...labels]});
const daily = [{source_key: "A.COM", schedule_id: 1, frequency: "daily", enabled: 1}];
const built = src("a.com", {implemented: true, active: true});
const two = [src("a.com", {implemented: true, part_name: "One"}), {...src("a.com", {part_name: "Two"}), source_key: "A2"}];
const T0 = Date.parse("2027-01-02T09:00:00Z");
const body = (over = {}) => ({published_at: "2027-01-02T06:41:00Z", studies: [study(1, "a.com")], ...over});
const whole = (sources, more = {}) => T.sourceTable(sources, {schedules: [], studies: [], published: "2027-01-02T06:41:00Z", ...more});
const is = (read, want, name) => test(name, () => assert.equal(read(), want));
const at = (key, host, extra = {}) => src("x.ae", {source_key: key, base_url: `https://${host}`, part_name: key, ...extra});
const sites = [at("SANAD", "sanad.x.ae"), at("SUPPLY", "supply.x.ae")];
const stages = (studies) => whole(sites, {studies}).rows[0]._children.map((one) => one.stage).join("|");
is(() => stages([study(1, "sanad.x.ae", "building")]), "In build|Under study", "M1 a label speaks for the host it names");
is(() => stages([study(1, "x.ae", "building")]), "Under study|Under study", "R3 a study of a host with two tables names neither");
is(() => stages([study(1, "sanad.x.ae", "study-stopped"), study(2, "supply.x.ae")]), "Study stopped|Not built", "M1 two studies, one each");
is(() => whole([sites[1]], {studies: [study(1, "sanad.x.ae")]}).unmatched.join(), "1", "M1 a study of a site not listed is reported");
is(() => whole([built], {schedules: null}).rows[0].scheduled, "", "M2 schedules not read: no word");
is(() => whole([built], {schedules: null}).rows[0].stage, "Built", "M2 and no claim of active");
is(() => T.stageSentences(true, false).Built, "A collector exists. Whether a schedule runs it was not read.", "M2 the legend");
is(() => whole([built]).rows[0].scheduled, "Not scheduled", "M2 read and none");
const why = (over) => T.studiesFrom(200, body(over), T0).why;
const bad = "the published list could not be read";
is(() => why({}), "", "S2 a good list");
is(() => why({studies: [{...study(1, "a.com"), labels: [{name: "source-study"}]}]}), bad, "S2 labels as objects");
is(() => why({studies: [{...study(1, "a.com"), labels: ["needs-him"]}]}), bad, "S2 a study that is not labelled one");
is(() => why({published_at: "2099-01-01T00:00:00Z"}), bad, "S2 a future date");
is(() => why({published_at: 2027}), bad, "S2 a date that is a number");
is(() => why({published_at: "2027-01-02T20:00:00Z"}), "", "S2 a clock some hours behind");
is(() => why({unlabelled: "#1"}), bad, "S1 unlabelled is a list of numbers");
is(() => T.studiesFrom(200, body({unlabelled: [2241]}), T0).unlabelled.join(), "2241", "S1 the page is told of it");
is(() => T.sourceTableSummary(whole([built], {studies: [study(1, "a.com")], unlabelled: [2241]}), {now: T0})
  .includes("1 study has no label yet and is not shown: #2241."), true, "S1 and the line says it");
const live = [src("w.org", {source_key: "A.COM", part_name: "Prices", implemented: true, active: true}),
  src("w.org", {source_key: "W2", part_name: "Tenders", kind: "tender", implemented: true, active: true})];
const said = (row) => `${row.stage} · ${row.scheduled}`;
is(() => said(whole(live, {schedules: daily}).rows[0]), "Active · 1 of 2 tables", "S3 one scheduled table of two");
is(() => said(whole(live).rows[0]), "Built · Not scheduled", "S3 none scheduled");
is(() => said(whole(live, {schedules: [{...daily[0], enabled: 0}]}).rows[0]), "Built · Daily 09:00 · Off", "S3 a schedule turned off");
is(() => said(whole(live, {schedules: null}).rows[0]), "Built · ", "S3 schedules not read");
for (const [label, want] of [["tables-1", "1 of 2, told"], ["tables-4", "1 of 4"], ["tables-0", "1 of 2, told"],
  ["tables-999999", "1 of 2, told"], ["tables-two", "1 of 2, told"]]) {
  is(() => { const t = whole(two, {studies: [study(1, "a.com", label)]});
    return t.rows[0].tables + (t.miscounted?.length ? ", told" : ""); }, want, `S4 ${label}`);
}
is(() => whole([built], {studies: [study(1, "a.com", "tables-1")]}).rows[0].tables, "1 of 1", "S4 a count that is right");
is(() => whole(sites).rows[0].url, "", "S6 no invented address");
is(() => whole(sites).rows[0]._children[1].url, "https://supply.x.ae", "S6 each part links its own");
is(() => { const same = whole([at("P", "api.x.ae"), at("Q", "api.x.ae")]).rows[0];
  return `${same.url}|${same._children[0].url}`; }, "https://api.x.ae|", "S6 one address, once");
is(() => whole([at("P", "api.x.ae"), at("Q", "api.x.ae/")]).rows[0].url, "https://api.x.ae", "S6 a closing slash is the same address");
const failed = {status: "completed_with_errors", finished_at: "2026-12-01T00:00:00Z", error_summary: "503"};
const sick = () => whole([at("P", "x.ae", {implemented: true, last_run: failed}), at("Q", "x.ae", {implemented: true})]).rows[0];
is(() => sick().last_error_rank, Date.parse(failed.finished_at), "S7 a source sorts by its table's failure");
is(() => sick().last_crawl_rank, Date.parse(failed.finished_at), "S7 and by its last crawl");
is(() => whole([built]).rows[0].last_error_rank, null, "S7 no failure, nothing to sort by");
// Round 3.
const host2 = (o = {}) => [at("VENDORS", "one.x.ae", {implemented: true, ...o}), at("TENDERS", "one.x.ae")];
const r3 = (sources, studies, more = {}) => { const t = whole(sources, {studies, ...more}); const r = t.rows[0];
  return `${r.stage}: ${(r._children || []).map((c) => c.stage).join("|")}; ${r.tables}${t.miscounted.length ? ", told" : ""}`; };
is(() => r3(host2(), [study(1, "one.x.ae")]), "Partly built: Built|Under study; 1 of 2", "R3-1 one host, two tables, one studied");
is(() => r3(host2(), [study(1, "one.x.ae", "building")]), "In build: Built|Under study; 1 of 2", "R3-1 building is the source's word");
is(() => r3(host2(), [study(1, "one.x.ae", "needs-him")]), "Needs you: Built|Under study; 1 of 2", "R3-1 so is needs you");
is(() => r3(host2({implemented: false}), [study(1, "one.x.ae")]), "Not built: Under study|Under study; 0 of 2", "R3-1 none built, studied");
is(() => r3(host2({implemented: false}), [study(1, "one.x.ae", "study-stopped")]), "Study stopped: Under study|Under study; 0 of 2", "R3-1 none built, stopped");
is(() => r3(host2({implemented: false}), []), "Under study: Under study|Under study; 0 of 2", "R3-1 none built, no study");
const both = host2().map((o) => ({...o, implemented: true}));
is(() => r3(both, [study(1, "one.x.ae", "tables-1"), study(2, "one.x.ae", "tables-1")]), "Built: Built|Built; 2, told", "R3-2 BELOW WHAT IS LISTED, twice: told, and not 2 of 2");
is(() => r3(both, [study(1, "one.x.ae", "tables-3"), study(2, "one.x.ae", "tables-1")]), "Partly built: Built|Built; 2 of 3", "R3-2 the largest");
is(() => r3(both, [study(1, "one.x.ae", "tables-3"), study(2, "one.x.ae", "tables-0")]), "Built: Built|Built; 2, told", "R3-2 one that is no count");
const ended = (job) => { const r = whole([src("a.com", {implemented: true, last_run: job})]).rows[0]; return `${r.last_error}|${r.last_error_rank !== null}`; };
const when = failed.finished_at;
for (const s of ["failed", "partially_completed", "completed_with_errors"])
  is(() => ended({status: s, finished_at: when}), "No reason recorded|true", `R3-3 ${s} with no reason`);
is(() => ended({status: "failed", finished_at: when, error_summary: "503"}), "503|true", "R3-3 its reason");
is(() => ended({status: "completed", finished_at: when, error_summary: "a warning"}), "|false", "R3-3 a good crawl");
for (const s of ["cancelled", "running"]) is(() => ended({status: s, finished_at: when}), "|false", `R3-3 ${s} is no failure`);

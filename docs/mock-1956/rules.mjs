// What the stage and the published list must say, on made-up sources: every case by name.
import {pathToFileURL} from "node:url";
import assert from "node:assert/strict";
const T = await import(pathToFileURL(process.argv[2] + "/extension/sourcetable.js"));
const src = (domain, extra = {}) => ({source_key: domain.toUpperCase(), base_url: `https://${domain}`, domain,
  category: "products", implemented: false, active: false, ...extra});
const study = (n, domain, ...labels) => ({number: n, title: `STUDY: ${domain} — words`, url: "", labels: ["source-study", ...labels]});
const stage = (row, studies, schedules = []) => T.sourceTable([row].flat(), {studies, schedules, published: "2027-01-02T06:41:00Z"}).rows[0];
const daily = [{source_key: "A.COM", schedule_id: 1, frequency: "daily", enabled: 1}];
const built = src("a.com", {implemented: true, active: true});
let n = 0; const is = (got, want, name) => { n += 1; assert.equal(got, want, name); };
is(stage(built, [study(1, "a.com")], daily).stage, "Active", "scheduled and no label");
is(stage(built, [study(1, "a.com")]).stage, "Built", "no schedule");
is(stage(built, [study(1, "a.com", "needs-him")], daily).stage, "Needs you", "a built source that waits on him says so");
is(stage(built, [study(1, "a.com", "building")], daily).stage, "In build", "more of a built source is being built");
is(stage(built, [study(1, "a.com", "building", "needs-him")]).stage, "Needs you", "his answer stops the build, so it is said first");
is(stage(src("a.com"), [study(1, "a.com")]).stage, "Not built", "studied");
is(stage(src("a.com"), [study(1, "a.com", "study-stopped")]).stage, "Study stopped", "stopped");
is(stage(src("a.com"), [study(1, "a.com", "study-stopped", "needs-him")]).stage, "Needs you", "a stopped study that asks him");
is(stage(src("a.com"), []).stage, "Under study", "no study");
is(stage(src("a.com"), null).stage, "Not built", "state not read");
const two = [src("a.com", {implemented: true, part_name: "One"}), {...src("a.com", {part_name: "Two"}), source_key: "A2"}];
is(stage(two, [study(1, "a.com")]).stage, "Partly built", "one of two");
is(stage(two, [study(1, "a.com", "building")]).stage, "In build", "the second is being built");
const kids = stage(two, [study(1, "a.com", "building")])._children.map((one) => one.stage);
is(kids.join("|"), "Built|Under study", "the build is on the source, whose study names neither table");
const both = stage(built, [study(1, "a.com"), study(2, "a.com", "needs-him")]);
is(both.study, "#2 #1", "the study that waits on him is the first link");
const many = T.sourceTable([built, src("b.com"), src("c.com"), src("d.com")], {schedules: daily, published: "2027-01-02T06:41:00Z",
  studies: [study(1, "b.com", "building"), study(2, "c.com", "needs-him"), study(3, "d.com")]});
is(many.rows.map((one) => one.source).join(" "), "c.com b.com a.com d.com", "the list opens with what moves");
const now = Date.parse("2027-01-02T09:00:00Z");
is(T.sourceTableSummary(many, {now}), "4 sources, 1 table: 1 needs you, 1 in build, 1 active, 1 not built.", "fresh list");
is(T.sourceTableSummary(many, {now: now + 3 * 86_400_000, day: () => "2 January 2027"}),
  "4 sources, 1 table: 1 needs you, 1 in build, 1 active, 1 not built. Study and build state is from 2 January 2027 and may have changed since.", "old list");
const body = (over = {}) => ({published_at: "2027-01-02T06:41:00Z", studies: [study(1, "a.com")], ...over});
is(T.studiesFrom(200, body(), now).studies.length, 1, "a whole list");
for (const [name, bad] of Object.entries({empty: {studies: []}, undated: {published_at: undefined}, misdated: {published_at: "soon"}, hole: {studies: [null]}})) {
  is(T.studiesFrom(200, body(bad), now).why, "the published list could not be read", name);
}
is(T.studiesFrom(0, null).why, "GitHub did not answer", "no answer");
is(T.studiesFrom(404, null).why, "no list of studies is published yet", "no list");
is(T.studiesFrom(502, null).why, "GitHub refused the read (HTTP 502)", "refused");
console.log(n, "rules hold");

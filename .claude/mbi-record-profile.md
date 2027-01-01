# Record profile — ScrapeX

The project's half of the `mbi-record` skill. The skill is the same file in every project
and carries the commands for each kind of record and question. This carries what it
cannot know, and nothing else.

## 1. Where the record lives

This repository's issues and pull requests, `muhammadbayoumi/ScrapeX`. It is public:
nothing goes into it that could not be published — no token, no account detail, no
private path.

## 2. How this project records

- **A milestone here is a plan, one session's handover, or a queue of decisions waiting
  on the owner.** A handover milestone is titled `HANDOVER …`, `Handover …`, `Resume …` or
  `RESUME HERE …`; a waiting queue `Waiting on his word: …`. Match those words in any
  case, and count plans from the titles, never from the milestone total.
- **`plan-deferred`** marks work recorded so it is not lost, whose plan is deliberately
  not written yet. **`package:<name>`** marks one research package.
- **A handover is also an issue**, titled `HANDOVER <date> · <the session>: <what it
  left>`. When a handover is closed, and when a recorded plan may be built, are
  `CLAUDE.md`'s rules; this file does not repeat them.
- **Two markdown files are live records, not legacy ones**: `docs/CANDIDATE-SOURCES.md`,
  the queue of candidate sources, and `docs/SOURCES-REGISTER.md`, the per-source
  scoreboard, each opened on the owner's instruction quoted at its top. A change to a
  source's status is written into both.

## 3. Legacy records

- **Numbered rulings, requests and decisions, in `docs/archive/`.** `R-` is a heading in
  `RULINGS.md`, `REQ-` a heading in `REQUESTS.md`, `OP-`, `DEC-` and `BV-` headings in
  `BACKLOG.md`, `Q-` in `BACKLOG.md` a bold line (`**Q-14 ·`) from Q-1 to Q-18 and a
  heading from Q-24 (Q-19 to Q-23 never reached it), and `SR-1` to `SR-23` rows of the
  *Standing rules* table in `RULINGS.md`. Reach one with
  `git grep -n -E '^#+ R-26\b' -- docs/archive`, or for a bold line or a table row with
  `git grep -n -F 'Q-14' -- docs/archive`. The archive is frozen history, not live rules:
  each file opens by saying so. No new number of these kinds is issued — GitHub assigns
  the number now.
- **What was still open in the archive on 2026-09-04 is an issue titled by its number**
  (`OP-`, `DEC-`, `BV-`, `Q-`): `gh issue list --state all --search 'in:title "DEC-11"'`.
  That issue, not the heading, is the live record.
- **The old plans.** `docs/plans/` is verbatim history. Their remaining work is carried
  by issues labelled `plan:<name>`, whose description names the plan file; milestone 9
  holds one issue per old plan saying where it stopped. No new `plan:` label is created.
- **The frozen documents at the top of `docs/`**: `MASTER-PLAN.md` (superseded, cut to
  the one section still cited), `MIGRATION-PLAN.md`, `PLATFORM-PLAN.md` and the three
  `HANDOFF-*.md`. Code cites them in two forms. "`PLATFORM-PLAN` Decision N" is row N of
  the table under *1. The decisions*: `git grep -n -E '^\| 21 \|' -- docs/PLATFORM-PLAN.md`.
  A § number, there or in `MASTER-PLAN.md`, is a heading.

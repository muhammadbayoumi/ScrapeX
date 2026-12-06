"""scrapex — the harvest CLI (Phase 0 surface).

Commands land phase by phase; Phase 0 ships exactly what Phase 0 built:
  init-db            create/upgrade harvest.db (A10 lock + S6 migrations)
  validate-manifest  parse + validate sources.yaml (S5; same check runs in CI)
  export-contract    write contracts/funnel-payload.schema.json from the model (T8)
  export-version     write the capability baseline, version vectors, CHANGELOG
                     and the Data page ruling's generated column tables
  funnel-test        send a tiny self-test payload through the staging funnel
  status             per-source last-run age (S8 watchdog; stub until ingest lands)

Later phases add: probe, crawl, ingest, census, apply-decisions, feeds, publish.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import contractors, localinbox, source_settings, version, vocab
from . import db as dbmod
from .config import MANIFEST_FILE, load_manifest
from .connectors.factory import build_connector
from .databases import DatabaseRegistry
from .databases.registry import DATABASE_ROOT, REGISTRY_FILE
from .funnel import FunnelClient
from .ingest import ingest_payloads
from .payload import (
    PAYLOAD_COMPAT_VERSION,
    PAYLOAD_VERSION,
    export_json_schema,
    new_payload,
    utc_now_iso,
)
from .reports import recent_observations, source_summary
from .rowspec import ALL_SPECS
from .vocab import ExtractKind, PayloadClient

ROOT_DIR = Path(__file__).resolve().parent.parent
CONTRACTS_DIR = ROOT_DIR / "contracts"


def _engine_path(args: argparse.Namespace) -> Path:
    explicit = getattr(args, "db", None)
    if explicit:
        return Path(explicit)
    registry = DatabaseRegistry.defaults()
    registry.verify()
    return registry.engine.path


def _cmd_init_db(args: argparse.Namespace) -> int:
    if not args.db:
        # A BACKUP FIRST, AS AT THE ENGINE'S START (#2113). The registry's own errors send
        # a reader here ("delete it and run 'scrapex init-db'"), and `defaults()` names his
        # warehouse, so a bare `registry.initialize()` migrated it with no copy beside it,
        # and a migration may delete rows (0028 does). The corruption scan stays on: this
        # is a command run on purpose, not a start that must answer fast.
        registry = DatabaseRegistry.defaults()
        if not _make_ready(registry, integrity=True):
            return 1
        # AND THE POINTER, as `registry.initialize()` wrote it. `ensure_ready` writes one
        # only for a file it has just created, and `database-status`, `backup-databases`
        # and `restore-database` answer a missing pointer by sending the reader here: on a
        # current warehouse with none, the two would send him back and forth for ever.
        # `write` scans the file once more before it names it (`verify`).
        registry.write()
        print(f"Engine database at {registry.engine.path}: up to date")
        return 0
    db_path = Path(args.db)
    with dbmod.write_lock(db_path):
        conn = dbmod.connect(db_path)
        try:
            applied = dbmod.migrate(conn)
        finally:
            conn.close()
    if applied:
        print(f"harvest.db at {db_path}: applied migrations {applied}")
    else:
        print(f"harvest.db at {db_path}: already at version — nothing to apply")
    return 0


def _cmd_carry_over(args: argparse.Namespace) -> int:
    """Copy a two-database installation into the single file that replaced it."""
    from .databases.carry_over import carry_over, read_split_pointer

    plan = read_split_pointer(Path(args.registry) if args.registry else REGISTRY_FILE)
    print(f"carrying {', '.join(p.name for p in plan.sources)} -> {plan.destination}")
    report = carry_over(plan, dry_run=args.dry_run)

    for table, counts in sorted(report["tables"].items()):
        mark = " " if counts["written"] >= counts["read"] else "!"
        print(f"  {mark} {table:<34} read {counts['read']:>8}  "
              f"now holds {counts['written']:>8}")
    for skip in report["skipped"]:
        print(f"  - {skip['table']:<34} {skip['rows']:>8} rows LEFT BEHIND — "
              f"{skip['why']}")

    if args.dry_run:
        print()
        print("nothing was written and the pointer was not moved (--dry-run).")
        return 0
    if report["short"]:
        print()
        print("REFUSED to move the pointer: some tables hold fewer rows than "
              "were read.")
        print("The old files are untouched. Nothing now uses the new database.")
        return 1
    print()
    print(f"the pointer now names {report['pointer_moved_to']}.")
    print("The old files were opened read-only and are still where they were.")
    return 0


def _cmd_database_status(args: argparse.Namespace) -> int:
    registry = DatabaseRegistry.read(Path(args.registry) if args.registry else REGISTRY_FILE)
    health = registry.health()
    print(json.dumps(health, indent=2, ensure_ascii=False))
    return 0 if all(item["ok"] for item in health.values()) else 1


def _cmd_merge_warehouse(args) -> int:
    """`R-42`-era plumbing for his two machines: one warehouse, one holder at a time.

    A SHIPPED COMMAND AND NOT A SCRIPT, which is the lesson `contractors.py` was written
    to fix — every piece of the pipeline that built the first warehouse was committed and
    none of it had an invocation, so the other machine could read how it worked and could
    not run it. That is the exact failure this command exists to end.
    """
    from .warehousemerge import claim, holder, merge, release

    registry = DatabaseRegistry.defaults() if not args.registry else         DatabaseRegistry.from_pointer(Path(args.registry))
    conn = registry.engine.connect()
    try:
        if args.status:
            who = holder(conn)
            print(f"{registry.engine.path}")
            print(f"held by: {who!r}" if who else "held by: nobody")
            return 0
        if args.release:
            release(conn)
            print("released — the other machine may claim it now")
            return 0
        if not args.machine:
            print("--machine names which machine is taking the warehouse; a claim with "
                  "no name holds nothing", file=sys.stderr)
            return 2
        claim(conn, args.machine)
        if not args.source:
            print(f"claimed by {args.machine!r}")
            return 0
        print(merge(conn, args.source, machine=args.machine))
        return 0
    finally:
        conn.close()


def _cmd_backup_databases(args: argparse.Namespace) -> int:
    registry = DatabaseRegistry.read(Path(args.registry) if args.registry else REGISTRY_FILE)
    result = registry.backup_bundle(Path(args.folder))
    print(json.dumps({"status": "Succeeded", "backups": result}, indent=2))
    return 0


def _cmd_restore_database(args: argparse.Namespace) -> int:
    registry = DatabaseRegistry.read(Path(args.registry) if args.registry else REGISTRY_FILE)
    displaced = registry.engine.restore(Path(args.backup))
    kept = f" The replaced database remains at {displaced}." if displaced else ""
    print(
        f"Restored the engine database from {args.backup}.{kept} Restart ScrapeX, "
        "then run database-status."
    )
    return 0


def _cmd_wipe_source(args: argparse.Namespace) -> int:
    """Erase one source's ingested rows so it can be recrawled under new
    semantics. Registration and crawl audit history survive; a backup is taken
    first, unconditionally."""
    from . import db as dbmod
    from .storage import wipe_source

    if not args.yes:
        print("wipe-source deletes every row this source ever ingested "
              "(a backup is taken first). Re-run with --yes to proceed.",
              file=sys.stderr)
        return 2
    if args.db:
        db_path = Path(args.db)
    else:
        # The pointer names the live warehouse. The legacy single-file default
        # would "succeed" against an empty database and wipe nothing.
        registry = DatabaseRegistry.defaults()
        registry.verify()
        db_path = registry.engine.path
    conn = dbmod.connect(db_path)
    try:
        result = wipe_source(conn, db_path, args.source)
    finally:
        conn.close()
    print(result.detail)
    return 0


def _cmd_validate_manifest(args: argparse.Namespace) -> int:
    path = Path(args.manifest) if args.manifest else MANIFEST_FILE
    manifest = load_manifest(path)
    active = [s.source_key for s in manifest.sources if s.active]
    print(f"OK: {len(manifest.sources)} sources, active: {active or 'none yet'}")
    return 0


def _cmd_export_contract(args: argparse.Namespace) -> int:
    CONTRACTS_DIR.mkdir(parents=True, exist_ok=True)
    out = CONTRACTS_DIR / "funnel-payload.schema.json"
    out.write_text(
        json.dumps(export_json_schema(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {out} (payload_version {PAYLOAD_VERSION}, "
          f"compat generation {PAYLOAD_COMPAT_VERSION})")
    print(_write_header_baseline())
    return 0


def _write_header_baseline() -> str:
    """The FLOOR under every column name, pinned to the generation that owns it.

    A sheet built from the payload's own header treats a RENAMED column as a
    brand-new one: it writes the new name beside the old, which keeps filling
    with nothing and keeps being read. That is worse than an error, and it is
    the one thing the version gate has to catch — so the gate is only half of
    it, and this file is the other half. It records every column the current
    generation guarantees; tests/test_payload_compat.py fails the build if one
    of them disappears while PAYLOAD_COMPAT_VERSION stands still.

    It is a BASELINE, not a mirror, so it is never rewritten in place: an
    existing file for the current generation is left exactly as committed. Only
    a generation the file has never described gets a new one written — which is
    the same act as declaring the break.
    """
    path = CONTRACTS_DIR / "header-baseline.json"
    baseline = {
        "payload_compat_version": PAYLOAD_COMPAT_VERSION,
        "kinds": {spec.kind.value: list(spec.columns) for spec in ALL_SPECS},
    }
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing.get("payload_compat_version") == PAYLOAD_COMPAT_VERSION:
            return (f"kept {path} (generation {PAYLOAD_COMPAT_VERSION} baseline stands; "
                    "a baseline is never rewritten for the generation it describes)")
    path.write_text(json.dumps(baseline, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    return f"wrote {path} (new baseline for generation {PAYLOAD_COMPAT_VERSION})"


def _render_agents() -> str:
    """`AGENTS.md`, carrying `CLAUDE.md` whole.

    AN AGENT THAT IS NOT CLAUDE LOADS THIS NAME, not `CLAUDE.md`, and `main` has no
    branch protection -- GitHub offers Pro or a public repository and this one is
    neither -- so nothing mechanical stops such an agent pushing. The rules document
    is the only control there is, which is why this file carries the rules rather
    than a pointer to them: a pointer is an instruction an agent may skip, and there
    is no second line of defence behind it.

    GENERATED, so there is one source of truth and it stays `CLAUDE.md`. The first
    copy written under this name was written by another agent that found no such
    file, and it had already mangled a path by the time anyone read it.
    """
    header = """<!-- GENERATED from CLAUDE.md by `python -m scrapex.cli export-version`.
     Do not edit this file. Edit CLAUDE.md; this is a copy of it. -->

# ScrapeX — the rules, for any agent

You are reading a generated copy of `CLAUDE.md`. It is here because tools other than
Claude Code look for this name. Read all of it before you change anything, and make
your edits to `CLAUDE.md`, never to this file.

---

"""
    return header + (ROOT_DIR / "CLAUDE.md").read_text(encoding="utf-8")


def _cmd_export_version(args: argparse.Namespace) -> int:
    CONTRACTS_DIR.mkdir(parents=True, exist_ok=True)
    vectors = CONTRACTS_DIR / "version-vectors.json"
    vectors.write_text(
        json.dumps(version.export_vectors(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {vectors} (the compatibility rule, for the JavaScript copy)")
    print(_write_capability_baseline())
    # R-77: the contract baseline the version gate compares against. Written by the
    # SAME command, because a baseline the release procedure does not maintain is a
    # baseline that goes stale and then has to be argued with.
    from . import contractstamp
    contract_path = CONTRACTS_DIR / "contract-baseline.json"
    contract, written = contractstamp.write(contract_path, version.VERSION)
    if written:
        print(f"wrote {contract_path} ({len(contract['schema'])} migrations, "
              f"{len(contract['endpoints'])} routes, "
              f"protocol {contract['protocol']})")
    else:
        print(f"kept {contract_path} (the {version.VERSION} contract stands; a "
              "baseline is never rewritten for the version it describes)")
    changelog = ROOT_DIR / "CHANGELOG.md"
    changelog.write_text(_render_changelog(), encoding="utf-8")
    print(f"wrote {changelog} (generated from scrapex/version.py — do not hand-edit)")
    schema = ROOT_DIR / "docs" / "data-page-schema.md"
    schema.write_text(_render_data_page_schema() + chr(10), encoding="utf-8")
    print(f"wrote {schema} (column tables generated from scrapex/reports.py)")
    agents = ROOT_DIR / "AGENTS.md"
    agents.write_text(_render_agents(), encoding="utf-8")
    print(f"wrote {agents} (CLAUDE.md, for the tools that read this name)")
    return 0


_DATA_PAGE_RULES = """
## The rules behind it

1. **A column's name states the language of its content — in display and in
   storage.** English is the primary display language, so an unmarked column is
   English and Arabic lives in one marked `ar`. A source that publishes only
   Arabic fills only the marked column, and its single visible column reads
   `Record (AR)`, because the label describes the content, not the presence of
   a counterpart.
2. **One language at a time.** The AR|EN switch governs the table AND the
   container. Printing both languages side by side in the cards under the table
   is the same fact twice, not more detail.
3. **A missing translation shows the fact, never a blank.** Where a source
   published only one side of a pair, that side is shown under a heading that
   names its language.
4. **Presence is per source.** A column appears only where that source's own
   rows fill it — no global gate. A shop with no geography shows no Country
   column; a source with no variations gains no axis columns.
5. **The owner moves fields between the two places.** Choose Columns has two
   zones; hiding a field moves it into the container rather than losing it. It
   is reachable from the side panel and from the web page, and both write the
   same order — the panel is the control room, and nothing it cannot do may
   live on the page.
6. **An order you arranged is yours.** Until you move a column, the table shows
   the agreed order above and we may improve it. The moment you do, that
   arrangement wins on every surface and no update replaces it. Each screen
   says which of the two you are looking at.
7. **Nothing is computed into a price.** Every figure is what the source
   published; the Tax column states, per row, whether that figure includes tax.
   Where a shop names a container and what is in it — «4 كجم/صندوق» — both are
   stored, and a price per kilogram is arithmetic over two stated facts rather
   than a rewrite of one.

## What an export carries

The Excel download is not the view — it is the whole record: a `prices` sheet,
a `details` sheet, a `history` sheet and an `about` sheet naming the source,
the export time, the counts and what each sheet is. CSV and JSON stay the view
you are looking at, filters and column order included.
"""


def _render_data_page_schema() -> str:
    """The Data page ruling, with its column tables GENERATED (issue 32).

    The file calls itself the ruling, and it had drifted into stating the
    opposite of the code: it listed classification levels L1 to L4 while
    CATEGORY_LEVELS is 10, filed Brand under identity where reports.py files it
    under the classification, described the reading order as identity then
    classification then the offer — the order the agreement replaced — and named
    none of display_method, minimum_quantity, quantity_increment or
    stock_quantity, nor eight of the price columns.

    A ruling nobody can trust is worse than no ruling, and PR #63 was sent back
    partly for leaving this file behind. So the PROSE stays hand-written — those
    are the owner's decisions and no code can derive them — and the tables come
    from the same lists the table itself is built from. tests/test_docs.py fails
    when the committed file no longer matches.
    """
    from . import reports
    from .vocab import BLOCK_ORDER, DETAIL_GROUP_ORDER

    heading = {
        "identity": "**Identity** — which thing this row is",
        "offer": "**The offer** — what it costs and on what terms",
        "filing": "**The filing** — where the shop files it",
        "provenance": "**Provenance** — where the row came from, and when it was last true",
    }
    lines = [
        "# What the Data page shows, and where",
        "",
        "The column tables below are GENERATED from `scrapex/reports.py` by",
        "`python -m scrapex.cli export-version`. Do not hand-edit them: the code is the",
        "truth and this is its readable form. The prose is hand-written, because those",
        "are the owner's rulings and nothing derives them.",
        "",
        "The owner asked to review the schema of the Data page: what belongs in the",
        "table at the top, what belongs in the container that opens underneath when a",
        "row is selected, and what a language switch governs. This file is the ruling,",
        "so the answer stops being re-decided per screen.",
        "",
        "## The table, in reading order",
        "",
        "**The table answers \"how do these compare?\"** — what you scan across many",
        "rows at once and sort, filter or group by. Identity, then the offer, then the",
        "filing: the price is the reason the table exists, so nothing files in front",
        "of it.",
        "",
    ]
    columns = reports.browse_columns()
    for block in BLOCK_ORDER:
        members = [(key, label) for key, label in columns
                   if reports.COLUMN_BLOCK[key] is block]
        if not members:
            continue
        lines += [heading[block.value], "", "| column | what it means |", "|---|---|"]
        for key, label in members:
            note = (reports.COLUMN_NOTES.get(key) or "").strip()
            note = " ".join(note.split())
            if len(note) > 150:
                note = note[:147].rstrip() + "…"
            lines.append(f"| {label or key} | {note or '—'} |")
        lines.append("")
    lines += [
        f"Category levels are generated: `CATEGORY_LEVELS = {reports.CATEGORY_LEVELS}`,",
        "so raising the ceiling is one line and this table follows it.",
        "",
        "## The container, and what is filed where",
        "",
        "**The container answers \"what is this one thing?\"** — what describes a single",
        "record and would be noise repeated eighty-seven times.",
        "",
        "| group | |",
        "|---|---|",
    ]
    for group in DETAIL_GROUP_ORDER:
        lines.append(f"| {group} | |")
    lines += [
        "",
        "Selecting two or more rows turns the same container into a **comparison** of",
        "them, marking the fields that differ.",
        "",
    ]
    # THE PROSE. Hand-written and kept verbatim: these are the owner's rulings
    # and no list in the code derives them. Generating them would be inventing
    # decisions; leaving them out would lose the only part a reader argues with.
    lines += _DATA_PAGE_RULES.strip().split(chr(10))
    lines.append("")
    return chr(10).join(lines)


def _write_capability_baseline() -> str:
    """What VERSION deploys, pinned so the set cannot change without the number.

    The version gate can only refuse what it knows about, so the ledger deciding
    its own contents would be a gate holding its own key: add a capability, add
    its `since`, and every check still passes while the release it supposedly
    shipped in stayed exactly where it was. That is issue 32 §1.1 — the number
    must move when the behaviour does — and this file is what makes it move.

    Like contracts/header-baseline.json it is a BASELINE, never a mirror: an
    existing file describing the CURRENT version is left exactly as committed,
    and only a version it has never described gets a new one written. An
    exporter that refreshed it in place would go green on precisely the commit
    it exists to stop.
    """
    path = CONTRACTS_DIR / "capability-baseline.json"
    baseline = {
        "version": version.VERSION,
        "minimum_extension_version": version.MINIMUM_EXTENSION_VERSION,
        "capabilities": {c.key: c.since for c in version.CAPABILITIES},
    }
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing.get("version") == version.VERSION:
            return (f"kept {path} (the {version.VERSION} baseline stands; a baseline is "
                    "never rewritten for the version it describes)")
    path.write_text(json.dumps(baseline, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    return f"wrote {path} (new baseline for version {version.VERSION})"


def _render_changelog() -> str:
    """The release history, GENERATED from the ledger (issue 32 §1.5).

    Hand-written next to a machine-readable ledger, it would be a second truth
    that drifts silently — and the question it exists to answer ("has this
    shipped, and from which version?") is worthless from a stale answer. So it
    is generated and tests/test_version.py fails when the committed file no
    longer matches.
    """
    by_version: dict[str, list] = {}
    for capability in version.CAPABILITIES:
        by_version.setdefault(capability.since, []).append(capability)
    lines = [
        "# Changelog",
        "",
        "GENERATED from `scrapex/version.py` by `python -m scrapex.cli export-version`.",
        "Do not hand-edit: the ledger is the truth and this file is its readable form,",
        "and `tests/test_version.py` fails the build when the two disagree.",
        "",
        "Each entry names the version a capability is GUARANTEED from and, where the",
        "work predates this file, the commit that built it — evidence read out of",
        "`git log`, never remembered. The record of what was done is GitHub —",
        "`gh pr list`, `gh issue list` — and this file answers a narrower question:",
        "which version has it.",
        "",
    ]
    # A RELEASE THAT ADDED NO CAPABILITY STILL HAPPENED, and must still appear.
    # This file is generated from the capability ledger, so a fixes-only version
    # produced no section at all — and a released version missing from its own
    # changelog is a gap a reader reads as "that version does not exist".
    #
    # Found by 0.2.1: the first version deliberately cut with no new capability.
    # `since` stays a frozen literal on every existing one, which is the rule
    # that makes the compatibility floor mean anything, so the fix belongs here
    # and not in the ledger.
    by_version.setdefault(version.VERSION, [])

    for release in sorted(by_version, key=version.parse_version, reverse=True):
        capabilities = sorted(by_version[release], key=lambda c: c.key)
        lines.append(f"## {release}")
        lines.append("")
        minimum = version.MINIMUM_EXTENSION_VERSION
        lines.append(f"Minimum supported extension: `{minimum}`.")
        lines.append("")
        if not capabilities:
            lines.append("No new capabilities. Fixes and internal change only — "
                         "an extension and an engine that spoke to each other "
                         "before this version still do.")
            lines.append("")
        for capability in capabilities:
            surfaces = ", ".join(s.value for s in capability.surfaces)
            evidence = f" ({capability.commit})" if capability.commit else ""
            lines.append(f"- **{capability.key}**{evidence} — {capability.summary} "
                         f"_Runs in: {surfaces}._")
        lines.append("")
    return chr(10).join(lines)


def _cmd_funnel_test(args: argparse.Namespace) -> int:
    endpoint = args.endpoint or os.environ.get("SCRAPEX_FUNNEL_URL", "")
    token = args.token or os.environ.get("SCRAPEX_FUNNEL_TOKEN", "")
    client = FunnelClient(endpoint=endpoint, token=token)
    payload = new_payload(
        source_key="FUNNEL_SELFTEST",
        kind=ExtractKind.PRODUCT_PRICES,
        client=PayloadClient.CLI,
        scraped_at=utc_now_iso(),
        source_url="scrapex://funnel-test",
        header=["check"],
        rows=[["ok"]],
    )
    chunks = client.send(payload)
    print(f"funnel accepted the self-test payload ({chunks} chunk[s]). "
          "Check the staging sheet _INBOX tab for a FUNNEL_SELFTEST row.")
    return 0


def _cmd_sources(args: argparse.Namespace) -> int:
    """`scrapex sources` -- his «اى الجديد واى الى خلص», as a query.

    THE WAREHOUSE IS OPTIONAL, and that is the point rather than a nicety: a new
    installation has no database (`R-23` calls that the normal first run), and a
    report that needs data before it can list what could produce data is a report a
    new user cannot use. So the products half comes from the contract file and the
    organizations half is added only if a warehouse is actually there.
    """
    from . import sourceboard

    conn = None
    registry = DatabaseRegistry.defaults()
    if registry.engine.path.is_file():
        conn = registry.engine.connect()
    try:
        category = (vocab.SourceCategory(args.category) if args.category else None)
        found = sourceboard.board(conn, category=category)
        if args.json:
            print(json.dumps([{
                "key": one.key, "category": one.category.value, "name": one.name,
                "base_url": one.base_url, "collector": one.collector,
                "state": one.state, "registry": one.registry} for one in found],
                ensure_ascii=False, indent=2))
            return 0
        if conn is None:
            print("no warehouse yet, so only the contract file is listed. "
                  "Run 'scrapex init-db' to create one.\n")
        print(f"{'state':<11} {'category':<13} {'source':<18} "
              f"{'collector':<26} registry")
        for one in found:
            print(one)
        print()
        for category_name, states in sorted(sourceboard.summary(found).items()):
            counts = ", ".join(f"{n} {state}" for state, n in sorted(states.items()))
            print(f"  {category_name:<13} {counts}")
        # SAID OUT LOUD, because it is the answer to half his question: the state
        # that means "on the list, waiting its turn" is implemented and empty.
        if not any(one.state == "registered" for one in found):
            print("\n  nothing is in the 'registered' state — every source on "
                  "the list has a collector")
        return 0
    finally:
        if conn is not None:
            conn.close()


def _cmd_contractors(args: argparse.Namespace) -> int:
    """One line, because the implementation is shipped code and not a script.

    `contractors.run` is the same function `python -m scrapex.contractors` calls,
    so the subcommand cannot behave differently from the module — which is the
    failure `tools/crawl_muqawil_listing.py` was one copy away from.
    """
    return contractors.run(args)


def _cmd_crawl(args: argparse.Namespace) -> int:
    entry = load_manifest().get(args.source)
    # NO WAREHOUSE IS OPENED HERE -- this writes to the local inbox -- so the crawl runs
    # as the source shipped. The command line is not his surface; `capture_source`,
    # which the panel's jobs run, reads his choices.
    rules = source_settings.layered({}, entry.source_key, entry)
    connector, fetcher = build_connector(entry, rules)
    if getattr(args, "history", False):
        # The backfill is a MODE of the connector, not a different connector:
        # same frontier, same politeness, plus the published series per country.
        # Idempotent by construction (the observation dedupe key includes the
        # business date), so running it twice cannot double the history.
        if not hasattr(connector, "_history"):
            print(f"--history is not supported for family {entry.family.value!r}",
                  file=sys.stderr)
            return 2
        connector._history = True
    try:
        tables = list(connector.fetch(entry))
    finally:
        fetcher.close()
    base = args.inbox or localinbox.DEFAULT_INBOX_DIR
    rows = 0
    warnings: list[str] = []
    for table in tables:
        localinbox.write_payload(base, table.to_payload())
        rows += len(table.rows)
        warnings.extend(table.warnings)
    warnings = list(dict.fromkeys(
        warnings + list(getattr(fetcher, "degradations", []) or [])))
    print(f"crawled {entry.source_key}: {rows} rows "
          f"({fetcher.requests_count} requests) -> local inbox {base}")
    # A partial crawl that prints only its row count reads as a clean success.
    for warning in warnings:
        print(f"  warning: {warning}", file=sys.stderr)
    if warnings:
        print(f"  crawl completed with {len(warnings)} warning(s) — review "
              "whether rows are incomplete or the fallback merely cost more "
              "requests", file=sys.stderr)
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    entry = load_manifest().get(args.source)
    base = args.inbox or localinbox.DEFAULT_INBOX_DIR
    read = localinbox.read_payloads(base, entry.source_key)
    payloads = read.payloads
    # Said BEFORE the ingest and on stderr: if every payload was skipped, the
    # "no payloads" exit below is the only other thing printed, and "run
    # scrapex crawl" would be advice about the wrong problem entirely.
    for line in read.report():
        print(f"  ! {line}", file=sys.stderr)
    if not payloads:
        print(f"no payloads in local inbox for {entry.source_key} — run: scrapex crawl {entry.source_key}")
        return 1
    db_path = _engine_path(args)
    with dbmod.write_lock(db_path):
        conn = dbmod.connect(db_path)
        try:
            # Only a legacy --db session owns its migrations. A registry
            # database has its OWN numbered stream and was already
            # migrated when it was created; running the unified stream (1-17)
            # over it re-applies migration 1 and dies on "table offer_state
            # already exists". That broke crawl -> ingest, the core workflow,
            # for every split database — which is now the default.
            if getattr(args, "db", None):
                dbmod.migrate(conn)
            result = ingest_payloads(conn, entry, payloads)
            conn.commit()
        finally:
            conn.close()
    # confirmed and attributes were MISSING from this line: a re-crawl that
    # confirmed every price and refreshed 306 details printed a row of zeros
    # and read as if nothing had happened at all.
    print(f"ingested {result.source_key} (run {result.run_id}, status {result.status.value}): "
          f"{result.observations} new observations, {result.confirmed} confirmed, "
          f"{result.duplicates} duplicates, "
          f"{result.products} new products, {result.variants} new variants, "
          f"{result.attributes} details, "
          f"{result.skipped_ignored} skipped (ignored), "
          f"{result.rejected_out_of_scope} out-of-scope, {len(result.errors)} errors")
    for err in result.errors[:10]:
        print(f"  ! {err}")
    for note in result.contained:
        print(f"  ~ {note} (contained — the run itself was not degraded)")
    for note in result.notices:
        print(f"  . {note}")
    if not args.keep:
        localinbox.clear(base, entry.source_key)
    return 0


def _cmd_peek(args: argparse.Namespace) -> int:
    db_path = _engine_path(args)
    if not Path(db_path).exists():
        print("harvest.db not initialized — run: scrapex init-db")
        return 1
    conn = dbmod.connect(db_path)
    try:
        summary = source_summary(conn, args.source)
        if summary is None:
            print(f"no data for {args.source} yet — run: scrapex crawl {args.source} && scrapex ingest {args.source}")
            return 1
        sample = recent_observations(conn, args.source, args.limit)
    finally:
        conn.close()

    print(f"{summary.source_key} ({summary.source_name})")
    print(f"  last run: {summary.last_run or 'never'} ({summary.last_status or '-'})")
    print("  SOURCE-LOCAL layer (raw, as scraped):")
    print(f"    products: {summary.products} | variants: {summary.variants} | observations: {summary.observations}")
    print("    curation: " + ", ".join(f"{n} {status}" for status, n in sorted(summary.curation.items())))
    print("  UNIFIED layer (fills only after you curate — census/apply-decisions, Phase 2):")
    print(f"    matched variants: {summary.matched_variants} | published (in view): {summary.published_rows}")
    if sample:
        print(f"  {len(sample)} recent observations:")
        for row in sample:
            vat = "incl" if row["tax_included"] else "excl"
            name = (row["name"] or "")[:48]
            per = f"/{row['unit']}" if row.get("unit") else ""
            print(f"    • {name:50} {row['price']:>10} {row['currency']}{per:<10} "
                  f"({row['availability']}, vat={vat})")
    return 0


def _cmd_relaunch(args: argparse.Namespace) -> int:
    """The detached helper behind the Restart engine button.

    Not for a person to run: the engine spawns it, then exits, and this waits
    for the port and brings the engine back. It exists because a process cannot
    free its own port and then bind it.
    """
    from .relaunch import relaunch

    return relaunch(args.port, args.wait_pid)


def _cmd_native_host(args: argparse.Namespace) -> int:
    """Chrome launches this; it speaks framed JSON on stdio, not to a human."""
    from .native import serve

    # THE PATH, NOT A HEALTH VERDICT -- and this is a budget, not a preference.
    #
    # `_engine_path` calls `DatabaseRegistry.verify()`, which is
    # `health()` with its default `integrity=True`, which is
    # `PRAGMA quick_check(1)` plus `pragma_foreign_key_check`. That method's own
    # docstring records them as O(FILE SIZE), and the owner's warehouse is
    # 1,982 MB. MEASURED on it, 2026-09-05, while a crawl was running:
    #
    #     registry.engine.path          0.0 ms   <- everything this needs
    #     health(integrity=False)      17.3 ms
    #     health()                 38,157.7 ms
    #
    # `extension/transport.js:41` allows 5,000 ms for a whole spawn-and-reply,
    # and Chrome spawns a FRESH host per `sendNativeMessage` -- so PING,
    # AUTOSTART_STATUS, SET_AUTOSTART, CHECK_STARTUP and UPGRADE_DATABASE each
    # paid the scan. The panel answered "the helper did not answer in time" on
    # a machine where the helper was fine.
    #
    # Nothing is lost by skipping it. `serve()` opens the warehouse per command
    # and turns a bad one into a framed `engine_unavailable` reply the panel can
    # render; exiting before the first frame gives the panel nothing to say.
    #
    # NOT `_engine_path` WITH A FLAG. That helper answers "resolve and vouch for
    # the warehouse" for commands a person waits on; this answers "resolve fast
    # for a process Chrome will kill in five seconds". Same two lines, different
    # reasons to change.
    explicit = getattr(args, "db", None)
    db_path = Path(explicit) if explicit else DatabaseRegistry.defaults().engine.path
    # Migrate only an EXPLICIT legacy --db warehouse. The registry's own
    # database has its own migration stream and is already at head; the unified
    # stream over it dies on "table tax_rule already exists" — which killed the
    # host at startup and made the Start-engine button look uninstalled.
    return serve(db_path, migrate=bool(getattr(args, "db", None)))


def _cmd_install_native_host(args: argparse.Namespace) -> int:
    from .nativehost import install, install_instructions

    try:
        # replace=True: run by hand, this command means the ids it was GIVEN.
        # The panel's re-link route adds instead, because it repairs one id and
        # has no business retiring the others (see nativehost.install).
        written = install(args.extension_id, executable=args.executable, replace=True)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"native host manifest written to {written}")
    if sys.platform == "win32":
        print("registry key registered under HKCU (per-user, no admin rights needed)")
    print("\nNext:\n" + install_instructions())
    return 0


def _publish_with(args: argparse.Namespace, sink, verb: str) -> int:
    """Shared body for `push` (Google) and `export` (local): same data, same
    arrangement, different sink."""
    from .publish import publish_source

    db_path = _engine_path(args)
    if not Path(db_path).exists():
        print("harvest.db not initialized — crawl + ingest first", file=sys.stderr)
        return 1
    conn = dbmod.connect(db_path)
    try:
        n, location = publish_source(conn, args.source, sink, args.folder, args.workbook,
                                     schema=getattr(args, "schema", "original"))
        conn.commit()   # publish_source registered the columns it exported
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(f"{verb} {n} rows to tab '{args.source}' in '{args.workbook}'")
    print(f"  {location}")
    return 0




def _cmd_export(args: argparse.Namespace) -> int:
    try:
        from .localsheets import LocalSink
    except ImportError:
        print("local export needs: pip install -e .[local]", file=sys.stderr)
        return 1
    return _publish_with(args, LocalSink(), "exported")


# The one status that means "behind, and nothing else is wrong". Matched
# exactly, so "Needs a newer ScrapeX" (a DOWNgrade, never) and "Integrity check
# failed" (damage, never) both fall through to the refusal below.
# `BEHIND` LIVED HERE AND LIVES IN `scrapex/dbupgrade.py` NOW, beside the only rule that
# reads it. Not re-exported: measured, nothing outside imported it from this module, and a
# re-export nobody reads is a claim that something does. One spelling, one home -- two
# would be a check that silently stops matching (`LESSONS` section 9).


def _upgrade_what_is_only_behind(registry, report: dict) -> dict:
    """Back up and migrate a warehouse whose only fault is that it is behind.

    THIS REVERSES A DECISION THIS PROJECT HAD WRITTEN DOWN, at the owner's
    instruction on 2026-08-05, and the reversal is recorded rather than
    smuggled. registry.ensure_ready still says — truthfully — that IT never
    migrates an existing database, "advancing the schema of a file that already
    holds the owner's data is their decision (spec 40)". Its contract ends with
    "the caller decides what to do with a report that is not ok", and this is
    the caller deciding.

    WHY IT CHANGED. Migration 0061 merged and was never applied here, so the
    next time the engine started it refused — correctly, and with the exact
    command to run — and the owner saw only a dead engine. The rule protected
    the data and cost him the product, because the one person the refusal
    speaks to is the one who does not read a log. He asked for the upgrade to
    become part of the procedure instead.

    WHAT THE OLD RULE WAS PROTECTING IS KEPT, all of it:

      - A BACKUP FIRST, ALWAYS. If the copy cannot be made, nothing is
        migrated and the engine refuses exactly as before. There is no path
        through here that advances a schema without a restorable copy beside
        it, and the retention policy keeps those copies from piling up.
      - ONLY FORWARD, and only from "behind". A database written by a NEWER
        build reports a different status and is never touched — downgrading is
        how a warehouse dies.
      - ONLY WHEN NOTHING ELSE IS WRONG. A damaged file reports "Integrity
        check failed", and migrating damage is how a small corruption becomes
        an unrecoverable one.
      - IT SAYS SO, on stdout and in the log, naming the backup by path. Silent
        would have been the real breach.

    Returns the report after the attempt — the caller re-reads `ok` and does
    not have to know whether anything happened.
    """
    # THE RULE MOVED TO `scrapex/dbupgrade.py` AND THIS PRINTS ITS OUTCOME. It used to
    # live here and print as it went, which is why the panel's own «Upgrade database»
    # button could not use it: `native.serve` writes framed messages to
    # `sys.stdout.buffer`, and a `print` reached from a native command corrupts the
    # protocol stream. So the button called `registry.initialize()` bare, with none of the
    # four protections, on the one surface the owner actually presses -- `OP-127`.
    #
    # NOTHING ABOUT WHAT THIS COMMAND SAYS HAS CHANGED. The same lines, in the same order,
    # on the same streams: `Outcome.lines()` is the wording this function had.
    from .dbupgrade import upgrade_what_is_only_behind

    report, outcome = upgrade_what_is_only_behind(registry, report)
    for line in outcome.lines():
        print(line, file=sys.stderr if line.startswith("error: ") else sys.stdout)
    return report


def _make_ready(registry, *, integrity: bool) -> bool:
    """The one way a command readies the warehouse at its default path: create it when
    it is missing, back it up and migrate it when it is only behind, and otherwise name
    every fault. `scrapex ui` and `scrapex init-db` both come through here, so neither
    can advance a file the other would have copied first (#2113).

    `integrity` is `registry.ensure_ready`'s: the engine's start asks identity only.
    """
    report = registry.ensure_ready(integrity=integrity)
    for kind in report["created"]:
        print(f"created the {kind} database")
    if not report["ok"]:
        # A schema that is merely behind is setup, not a fault the owner must go and fix.
        report = _upgrade_what_is_only_behind(registry, report)
    if not report["ok"]:
        for state in report["databases"].values():
            if not state["ok"]:
                print(f"error: the {state['kind']} database is "
                      f"{state['status'].lower()} — {state['action']}",
                      file=sys.stderr)
    return report["ok"]


#: What the double-click's window says about Chrome's helper (#839): each outcome's own
#: line, HERE AND NOWHERE ELSE, because the words wait on the owner's stage-6 answer on
#: #839 and changing one must be changing this table. tests/test_the_helper_links_itself.py
#: pins each sentence to its outcome, so two cannot trade places. `{old}` is the program
#: Chrome started before, `{error}` what refused, `{entry}` the one that could not follow.
LINK_LINES = {
    "heading": "Linking Chrome to this engine...",
    "linked": "done. The ScrapeX panel can now start this engine itself.",
    "moved": "done. Chrome now starts this copy, not {old}.",
    "kept": "left as it is: Chrome starts your project files ({old}).",
    "already": "already linked to this copy.",
    "could not": "could not: {error}",
    # One line for each entry that followed, under the outcome's: that line speaks of
    # Chrome's helper alone, since Start with Windows or the task may have started a copy
    # other than the one the helper did.
    "startup moved": "Start with Windows now starts this copy too.",
    "startup repaired": ("Start with Windows now starts this copy at logon; the line it "
                         "held could not start it."),
    "schedule moved": "The ScrapeX schedules task now starts this copy too.",
    "startup": "Start with Windows",
    "schedule": "the ScrapeX schedules task",
    "could not move": "could not move {entry} to this copy: {error}",
    "restartable": "Once it is closed, Start engine in the ScrapeX panel starts it again.",
}


def _link_chrome() -> None:
    """Point Chrome's helper at THIS copy of the installed engine, and say so (#839).

    THE DOUBLE-CLICK'S, AND ONLY ITS. `packaging/engine_entry.py` asks `ui` for it with
    `--link-chrome`; Chrome's helper starting the engine, the Startup entry, a Restart and
    the Scheduled Task never pass it. A person who has just run this copy is the one
    reason to move the helper to it.

    ONLY ONCE THIS START WILL SERVE THE WAREHOUSE. `_cmd_ui` calls this after its own gate
    and its upgrade (`_make_ready`). An older copy run after a newer one meets a warehouse
    it refuses ("Needs a newer ScrapeX"), and an upgrade refuses too when there is no room
    for the backup it takes first; either way this copy serves nothing, and a helper moved
    to it would make Start engine fail for the copy that can. The link was the
    double-click's own step, which judged the warehouse a second way and ran before the
    upgrade that could still refuse (the merge gate on #2032).

    AND BEFORE THE APP IS BUILT: `create_app` reads which extensions may drive this engine
    from the manifest this writes (`webui.app.extension_origin_regex`), so the session that
    links already answers the panel alone. A build that cannot make its app at all is the
    release gate's to stop (`ScrapeX UI`, .github/workflows/release-engine.yml).

    WHAT IT WRITES, AND WHAT IT NEVER TAKES, is `nativehost.link_installed_engine`'s. Once
    Chrome starts this copy -- "linked", "moved" or "already" (the owner's answer on
    #2111) -- Start with Windows and the Scheduled Task follow, each through its own
    writer and only where it starts a copy of the installed engine, so the copy run last
    is the one that starts at logon and on the schedule as well. Start with Windows in
    the line cmd could not run (#2110) is repaired the same way.

    THIS STEP ONCE CLAIMED TO REGISTER THE NATIVE HOST, AND COULD NOT: it called
    `nativehost.install()` with no extension id, raised TypeError on every machine, and a
    bare `except` swallowed it. The id IS known: `extension/manifest.json`'s `key` pins it
    (`nativehost.PANEL_EXTENSION_ID`).

    SAID, NEVER FATAL: the panel's data path is plain HTTP and needs no helper, so nothing
    that goes wrong here may stop the engine starting.
    """
    from . import autostart, nativehost, osschedule

    def say(key: str, **values: object) -> None:
        print("        " + LINK_LINES[key].format(**values), flush=True)

    print("  " + LINK_LINES["heading"], flush=True)
    try:
        outcome, before = nativehost.link_installed_engine()
    except Exception as exc:
        say("could not", error=f"{type(exc).__name__}: {exc}")
        print(flush=True)
        return
    say(outcome, old=before.launcher)
    if outcome != "kept":
        # CHROME NOW STARTS THIS PROGRAM: after "kept" it starts the project files, and
        # after "could not" whatever it started before, so only here do the entries
        # follow it, and only here can the panel's Start engine bring this one back.
        for entry, follow in (("startup", autostart.move_to_this_copy),
                              ("schedule", osschedule.move_to_this_copy)):
            try:
                done = follow()
            except Exception as exc:
                say("could not move", entry=LINK_LINES[entry],
                    error=f"{type(exc).__name__}: {exc}")
                continue
            if done is not None:
                say(f"{entry} {done}")
        say("restartable")
    print(flush=True)


def _cmd_ui(args: argparse.Namespace) -> int:
    # THE ENGINE FIRST OF ALL. Launched from the Startup folder it runs
    # under pythonw, which hands the process no stdout and no stderr at
    # all — and the worker loop reports its failures with
    # traceback.print_exc(file=sys.stderr). Writing to None raises INSIDE
    # the handler, so the act of reporting the fault killed the thread
    # that hit it: the pages went on being served while nothing could
    # crawl, and no line was written anywhere explaining why. This one
    # call is what makes the worker able to speak at all.
    _bind_log_streams()
    # Second, and before the database work below, which is the heaviest thing a
    # start does. After the streams, so a refusal has somewhere to be written.
    _opt_out_of_eco_qos()
    try:
        import uvicorn

        from .webui.app import create_app
    except ImportError:
        print("the UI needs the ui extra: pip install -e .[ui]", file=sys.stderr)
        return 1
    registry = None if args.db else DatabaseRegistry.defaults()
    if registry is not None:
        # Starting the engine IS the setup. The side panel cannot create a
        # database — the local runtime owns both files (spec 5) — so the runtime
        # creates them on the way up instead of sending the owner to a terminal.
        #
        # IDENTITY ON THE WAY UP, CORRUPTION ON DEMAND (#1713, #1747). The question
        # a start asks is whether the file is readable, at the version this build
        # expects, and the right kind. A corruption scan is O(file size): 7-8 s warm
        # and 27-67 s cold on his 2.2 GB warehouse, and the way up ran it three times
        # (here, `create_app`'s verify, and the host's `startup_check` before the
        # spawn), so a Restart in his engine took about 50 s to answer. The Database
        # page's Check integrity still runs it, and an upgrade still scans after it
        # migrates. All three skip it together: a pre-check that passed a file the
        # engine then refused would start a process that exits at once.
        if not _make_ready(registry, integrity=False):
            return 1
        db_path = registry.engine.path
    else:
        db_path = Path(args.db)
        if not db_path.exists():
            print(f"no database at {db_path} — run: python -m scrapex.cli init-db",
                  file=sys.stderr)
            return 1
    # THE DOUBLE-CLICK'S LINK, HERE: after the gate and the upgrade (`_make_ready`), so a
    # copy that cannot serve this warehouse never takes the helper, and BEFORE the app is
    # built, because `create_app` reads which extensions may drive this engine from the
    # manifest the link writes: built first, a fresh machine's first session answered any
    # extension until a restart (#2032's merge gate, pass 2). `getattr` because a
    # Namespace built by hand, as several tests build one, has no such attribute.
    if getattr(args, "link_chrome", False):
        _link_chrome()
    # start_worker: the local runtime owns job execution, so a queued job runs
    # (and keeps running) whether or not the side panel is open (spec 4/23).
    app = create_app(
        db_path if registry is None else None,
        start_worker=True,
        databases=registry,
    )
    url = f"http://{args.host}:{args.port}"
    # `flush=True`, AND IT IS LOAD-BEARING. This is the last thing printed before
    # uvicorn takes the process for as long as the engine runs, so nothing after
    # it will ever flush the buffer for us. To a terminal that costs nothing —
    # stdout is line-buffered there and the line appears either way. To a PIPE it
    # is the whole message: Python block-buffers, the process is then killed
    # rather than allowed to exit, and the buffer dies with it.
    #
    # MEASURED, because it is not a theory. `timeout 20 python -m scrapex.cli ui
    # --port 8131 2>&1` captured **zero bytes** from a server that had started
    # perfectly. That is exactly how the release workflow runs the built engine —
    # a first run that WORKS never returns, so `timeout` killing it is how the
    # step passes — and this line is what that step reads to tell a serving
    # engine from the 0.3.0 build that printed three steps and died at
    # `create_app`. Unflushed, the gate would have failed every good release.
    #
    # `packaging/engine_entry.py:_say` flushes for the same reason and says so.
    print(f"ScrapeX UI → {url}   (Ctrl+C to stop)", flush=True)
    if not args.no_open:
        import threading
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    # S8 watchdog: fleshed out when ingest lands (Phase 1); the surface exists
    # now so the owner's habit starts on day one.
    db_path = _engine_path(args)
    if not Path(db_path).exists():
        print("harvest.db not initialized — run: scrapex init-db")
        return 1
    conn = dbmod.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT ss.source_key, MAX(cr.started_at) AS last_run "
            "FROM source_site ss LEFT JOIN crawl_run cr ON cr.source_id = ss.source_id "
            "GROUP BY ss.source_key ORDER BY ss.source_key"
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        print("no sources registered yet (sources land at first crawl/ingest)")
        return 0
    for row in rows:
        print(f"{row['source_key']:24} last run: {row['last_run'] or 'never'}")
    return 0


def _cmd_autostart(args) -> int:
    """One file in the Startup folder decides it; these three verbs manage it."""
    from . import autostart

    if args.action == "install":
        path = autostart.install(args.port)
        print(f"installed — the engine now starts with Windows: {path}")
    elif args.action == "remove":
        if autostart.remove():
            print("removed — the engine no longer starts with Windows")
        else:
            print("nothing to remove: autostart was not installed")
    else:
        state = autostart.status()
        word = "installed" if state["installed"] else "not installed"
        print(f"autostart {word}: {state['path']}")
    return 0


def _cmd_schedule(args) -> int:
    """One per-user Scheduled Task decides it; these three verbs manage it."""
    from . import osschedule

    try:
        if args.action == "install":
            name = osschedule.install(args.interval)
            print(f"installed — Windows now checks your schedules every "
                  f"{args.interval} minutes, whether ScrapeX is open or not: {name}")
        elif args.action == "remove":
            if osschedule.remove():
                print("removed — Windows no longer checks your schedules; they "
                      "fire only while the engine is running")
            else:
                print("nothing to remove: the schedule task was not installed")
        else:
            state = osschedule.status()
            word = "installed" if state["installed"] else "not installed"
            every = f", every {state['interval']} minutes" if state["interval"] else ""
            print(f"schedule task {word}: {state['path_or_name']}{every}")
    except osschedule.ScheduleTaskError as exc:
        # Printed verbatim, including the command that failed: a refusal the
        # owner cannot reproduce is a refusal they cannot fix.
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


# How long `run-due` waits for the write lock before deciding this tick is not
# its turn. Short on purpose — a task on a 15-minute clock has somewhere to be.
RUN_DUE_LOCK_TIMEOUT_S = 3.0
RUN_DUE_LOG = DATABASE_ROOT / "engine.log"


def _bind_log_streams() -> None:
    """pythonw hands a process NO stdout at all — give this run somewhere to talk.

    The Scheduled Task runs under the windowless interpreter precisely so
    nothing flashes, and the price is that the first print() would die on None
    and the whole run would vanish without a trace. Both streams go to the same
    ~/.scrapex/engine.log autostart appends to; run it from a terminal and this
    does nothing at all.
    """
    # Rotated HERE as well, and not only where the log is opened for a spawn:
    # the autostart launcher appends with a shell `>> engine.log` redirect that
    # no Python call can bound. Every engine start passes through this function,
    # so this is the one point that path can be capped at.
    from .relaunch import rotate_engine_log
    rotate_engine_log(RUN_DUE_LOG)
    if sys.stdout is not None and sys.stderr is not None:
        return
    RUN_DUE_LOG.parent.mkdir(parents=True, exist_ok=True)
    stream = open(RUN_DUE_LOG, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


# processthreadsapi.h: the ProcessPowerThrottling class of SetProcessInformation, the
# structure's version, and the one mechanism this engine controls.
_PROCESS_POWER_THROTTLING = 4
_PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
_PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1


def _opt_out_of_eco_qos() -> None:
    """Tell Windows the engine is not background work, so it is not run on slow cores.

    ES-7: a process that sets no EXECUTION_SPEED policy has its QoS inferred, and a
    windowless one is classed by the window its ancestry owns. Started through the native
    host, the engine descends from Chrome. Measured 2026-10-24 on his machine (#1767, on
    AC power): a windowless `pythonw` with no focused ancestor spent 4.4x the CPU-s of
    the same work under a focused one, within 6 s of starting. With this call made, it
    spent 1.0x. His engine spent 5.6 CPU-s per `/api/sources`.

    ControlMask selects the mechanism and a zero StateMask turns it off: Microsoft's
    HighQoS setting. He chose it on #1767 knowing it costs battery. The cost lasts as
    long as the engine runs, because its worker never idles (#1768), and it is not yet
    measured. Off Windows there is nothing to set. A refusal never stops the engine, which only
    runs slower, but it is written to the engine log as one JSON line.
    """
    if sys.platform != "win32":
        return
    import ctypes

    class PowerThrottlingState(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_uint32), ("ControlMask", ctypes.c_uint32),
                    ("StateMask", ctypes.c_uint32)]

    state = PowerThrottlingState(_PROCESS_POWER_THROTTLING_CURRENT_VERSION,
                                 _PROCESS_POWER_THROTTLING_EXECUTION_SPEED, 0)
    try:
        # A private instance, so the signatures set here change no other caller's.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetProcessInformation.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        if kernel32.SetProcessInformation(kernel32.GetCurrentProcess(),
                                          _PROCESS_POWER_THROTTLING,
                                          ctypes.byref(state), ctypes.sizeof(state)):
            return
        failure: Exception = ctypes.WinError(ctypes.get_last_error())
    except (AttributeError, OSError) as exc:
        # AttributeError: a kernel32 without SetProcessInformation, before Windows 8.
        failure = exc
    print(json.dumps({"at": utc_now_iso(), "event": "eco_qos_opt_out_failed",
                      "error": f"{type(failure).__name__}: {failure}",
                      "effect": "Windows may run this engine on its efficiency cores"}),
          file=sys.stderr, flush=True)


def _cmd_run_due(args) -> int:
    """The verb the Scheduled Task fires. Not for humans, and never noisy-red.

    Two shapes, decided by one honest question — is the engine answering?
      * Yes — its worker loop already calls fire_due twice a second. Firing
        again from here would race it and queue the same slot twice, so we say
        so and stop.
      * No — nothing else on this machine can act, so we fire the due schedules
        ourselves and then start the engine to run what we queued. Queueing into
        a database no worker is draining is the worst outcome available
        (jobs.worker_is_alive exists to refuse exactly that), so the engine
        start is not optional once something has been queued.
    """
    from . import native
    from .scheduler import fire_due_under_lock

    _bind_log_streams()
    port = int(getattr(args, "port", None) or native.DEFAULT_ENGINE_PORT)
    # Module attribute, not a from-import: the probe and the spawn stay ONE
    # definition shared with the panel's START_ENGINE button (and one seam the
    # tests already stub).
    if native._engine_listening(port):
        print(f"the engine is already running on port {port} — it checks due "
              "schedules on its own; nothing to do")
        return 0

    db_path = _engine_path(args)
    if not Path(db_path).exists():
        print(f"no database at {db_path} — nothing to fire", file=sys.stderr)
        return 1
    conn = dbmod.connect(db_path)
    try:
        # THE ENGINE LOOP'S RULE, NOT A COPY OF IT (#1596, ruling D5): a slot another
        # app holds back is recorded beside the lock file and skipped by whichever
        # pass next gets the lock -- this task's next tick or the engine's loop. A
        # record that cannot be read or written reaches `main`, which exits 1 with it.
        fired = fire_due_under_lock(conn, db_path, load_manifest(),
                                    RUN_DUE_LOCK_TIMEOUT_S)
    except dbmod.DbLockedError as exc:
        # Contention is a NORMAL state for something on a clock: another scrapex
        # is mid-write, and whatever is due is recorded for the next tick. Exiting
        # non-zero would paint the task red in taskschd.msc over nothing.
        print(f"skipped this tick — {exc}")
        return 0
    finally:
        conn.close()
    if not fired:
        print("no schedules were due")
        return 0
    print(f"queued {len(fired)} job(s) for due schedules: {', '.join(fired)}")
    native._spawn_engine(port)
    print(f"started the engine on port {port} to run them")
    return 0


def subcommands() -> frozenset[str]:
    """Every name `build_parser` accepts as a first positional argument.

    ASKED OF THE PARSER, NEVER LISTED. `packaging/engine_entry.py` has to know
    which arguments mean "the CLI" and which mean "Chrome started us", and it
    kept a hand-written copy of this set. The copy drifted to HALF: twelve of
    twenty-four subcommands were missing, so `scrapex-engine.exe
    database-status` fell through to the native messaging host and printed
    nothing at all -- measured on the published 0.2.1, zero bytes and exit 0,
    while the listed `status` answered in 94 (`OP-35`). Among the twelve were
    `database-status`, which is the one command that explains a warehouse the
    engine will not open, and `backup-databases`, `restore-database` and
    `carry-over`, which exist to protect the user's data.

    Reaching into `_actions` for the subparsers is the one private-argparse poke
    in this codebase, and it is HERE rather than in the entry point on purpose:
    if argparse ever changes shape, one function knows.
    """
    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return frozenset(action.choices)
    raise AssertionError("build_parser() has no subparsers; the CLI has no commands")


def build_parser() -> argparse.ArgumentParser:
    from .native import PROTOCOL_VERSION  # local, as everywhere else here

    parser = argparse.ArgumentParser(prog="scrapex", description=__doc__)
    # Answered without a subcommand, and it has to be: `--version` is what you
    # ask a tool you are not yet sure of, and a required subcommand would turn
    # the question into a usage error. argparse's `version` action exits before
    # that check runs. The frozen executable answers the same question in
    # packaging/engine_entry.py, which cannot reach this parser at all.
    parser.add_argument(
        "--version", "-V", action="version",
        version=f"ScrapeX-Engine {version.VERSION} (protocol {PROTOCOL_VERSION})")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "autostart",
        help="start the engine with Windows at logon (no terminal, ever)")
    p.add_argument("action", choices=["install", "remove", "status"])
    p.add_argument("--port", type=int, default=8000,
                   help="the port the boot-time engine serves on")
    p.set_defaults(func=_cmd_autostart)

    p = sub.add_parser(
        "schedule",
        help="let Windows check your schedules even when ScrapeX is closed")
    p.add_argument("action", choices=["install", "remove", "status"])
    p.add_argument("--interval", type=int, default=15,
                   help="minutes between checks (default: 15)")
    p.set_defaults(func=_cmd_schedule)

    p = sub.add_parser(
        "run-due",
        help="internal: the Scheduled Task's tick — fire whatever is due")
    p.add_argument("--port", type=int, default=8000,
                   help="the port the engine serves on")
    p.add_argument("--db", help="database path")
    p.set_defaults(func=_cmd_run_due)

    p = sub.add_parser("init-db", help="create/upgrade both isolated databases")
    p.add_argument(
        "--db",
        help="legacy unified database path (only for migration or rollback)",
    )
    p.set_defaults(func=_cmd_init_db)

    p = sub.add_parser(
        "carry-over",
        help="copy a two-database installation into the single database")
    p.add_argument("--registry", help="pointer file (default: ~/.scrapex/databases.json)")
    p.add_argument("--dry-run", action="store_true",
                   help="report what would be carried and write nothing")
    p.set_defaults(func=_cmd_carry_over)

    p = sub.add_parser("database-status", help="show the database's health")
    p.add_argument("--registry", help="database registry path")
    p.set_defaults(func=_cmd_database_status)

    p = sub.add_parser(
        "merge-warehouse",
        help="merge another machine's engine database into this one (evidence only). Use THIS and never restore-database for a second machine: restore replaces, this adds")
    p.add_argument("--from", dest="source",
                   help="the other machine's database file, downloaded from Drive")
    p.add_argument("--machine", help="which machine is taking the warehouse")
    p.add_argument("--claim", action="store_true",
                   help="take the warehouse without merging anything")
    p.add_argument("--release", action="store_true",
                   help="hand it back so the other machine may claim it")
    p.add_argument("--status", action="store_true", help="say who holds it")
    p.add_argument("--registry", help="database registry path")
    p.set_defaults(func=_cmd_merge_warehouse)

    p = sub.add_parser("backup-databases", help="back up the engine database")
    p.add_argument("--folder", required=True, help="folder that will receive the backup")
    p.add_argument("--registry", help="database registry path")
    p.set_defaults(func=_cmd_backup_databases)

    p = sub.add_parser("restore-database", help="restore the engine database from a backup")
    p.add_argument("backup", help="verified backup path")
    p.add_argument("--registry", help="database registry path")
    p.set_defaults(func=_cmd_restore_database)

    p = sub.add_parser(
        "wipe-source",
        help="erase one source's ingested rows for a clean recrawl (backup taken first)")
    p.add_argument("source", help="source_key whose rows to erase")
    p.add_argument("--db", help="database path")
    p.add_argument("--yes", action="store_true", help="actually do it")
    p.set_defaults(func=_cmd_wipe_source)

    p = sub.add_parser("validate-manifest", help="validate sources.yaml")
    p.add_argument("--manifest", help="manifest path (default: scraper/sources.yaml)")
    p.set_defaults(func=_cmd_validate_manifest)

    p = sub.add_parser("export-contract", help="write the funnel payload JSON schema")
    p.set_defaults(func=_cmd_export_contract)

    p = sub.add_parser("export-version",
                       help="write the capability baseline, version vectors and CHANGELOG")
    p.set_defaults(func=_cmd_export_version)

    p = sub.add_parser("funnel-test", help="send a self-test payload to the staging funnel")
    p.add_argument("--endpoint", help="funnel URL (default: env SCRAPEX_FUNNEL_URL)")
    p.add_argument("--token", help="funnel token (default: env SCRAPEX_FUNNEL_TOKEN)")
    p.set_defaults(func=_cmd_funnel_test)

    # WHAT SOURCES DOES THIS INSTALLATION HAVE, AND WHERE DOES EACH STAND. He asked
    # «اى الجديد واى الى خلص» and, measured 2026-08-21, no command could answer it:
    # eighteen subcommands and not one listed the sources. `R-32` / `REQ-25`.
    p = sub.add_parser(
        "sources", help="every source and its state, registry and manifest",
        description="Every source this installation has, whichever registry it "
                    "lives in, with its category and how far along it is. Works "
                    "without a warehouse: the products half is the contract file.")
    p.add_argument("--category", choices=[one.value for one in vocab.SourceCategory],
                   help="list only this category")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=_cmd_sources)

    # THE CONTRACTOR DIRECTORY, AND WHY IT IS HERE RATHER THAN IN `tools/`.
    # `pyproject.toml` ships `include = ["scrapex*"]`, so a `tools/` script never
    # reaches an installed user: measured, `scrapex crawl` takes a `source_key from
    # sources.yaml`, muqawil is not in `sources.yaml`, and `cli.py` had zero
    # references to `muqawil`, `partitioncrawl`, `snapshotcrawl` or
    # `generic_record`. Everything built for the directory — the provable
    # partition, the sightings ledger, the resume, the approval from disk — was
    # reachable only by cloning the repository. That is the gap this closes.
    p = sub.add_parser(
        "contractors",
        help="the contractor directory: plan, crawl, approve, or report coverage",
        description="A provable crawl of a contractor directory, and the "
                    "interpretation of it. Run --plan first: it prices the crawl "
                    "against the live directory before hours are spent.")
    contractors.add_arguments(p)
    p.set_defaults(func=_cmd_contractors)

    p = sub.add_parser("crawl", help="fetch a source into the local inbox (dev loop)")
    p.add_argument("source", help="source_key from sources.yaml")
    p.add_argument("--inbox", help="local inbox dir (default: ~/.scrapex/inbox)")
    p.add_argument("--history", action="store_true",
                   help="one-time backfill: also collect the source's published "
                        "history series as reported rows (GPP only)")
    p.set_defaults(func=_cmd_crawl)

    p = sub.add_parser("ingest", help="ingest a source's local-inbox payloads into harvest.db")
    p.add_argument("source", help="source_key from sources.yaml")
    p.add_argument("--inbox", help="local inbox dir (default: ~/.scrapex/inbox)")
    p.add_argument("--db", help="database path")
    p.add_argument("--keep", action="store_true", help="keep inbox payloads after ingest")
    p.set_defaults(func=_cmd_ingest)

    p = sub.add_parser("peek", help="show what landed for a source (both warehouse layers + sample)")
    p.add_argument("source", help="source_key from sources.yaml")
    p.add_argument("--db", help="database path")
    p.add_argument("--limit", type=int, default=10, help="how many recent observations to sample")
    p.set_defaults(func=_cmd_peek)

    # The `google-connect` and `push` subcommands were here until 2026-08-11.
    # Both drove scrapex/gdrive.py, a second Google identity on the engine with
    # its own client_secret.json and the SENSITIVE `spreadsheets` scope. The
    # owner ruled that the engine fetches and saves locally while the extension
    # owns every Google operation, so signing in and pushing to a sheet are the
    # side panel's now — see extension/sheets.js. `export` below is untouched:
    # it writes an .xlsx on this machine and involves no account at all.


    # ONE PLACE DECIDES WHERE A WORKBOOK LANDS. This read `str(Path.home() /
    # "ScrapeX")` and agreed with `localsheets.DEFAULT_EXPORT_DIR` only by
    # coincidence: once that constant started following `SCRAPEX_DATA_ROOT`, the
    # panel's route followed it and `scrapex export` did not. An adversary found
    # the divergence; it is the same knowledge changing for the same reason.
    from .localsheets import DEFAULT_EXPORT_DIR
    home_scrapex = str(DEFAULT_EXPORT_DIR)
    p = sub.add_parser("export", help="export a source's current prices to a local .xlsx (no Google)")
    p.add_argument("source", help="source_key from sources.yaml")
    p.add_argument("--folder", default=home_scrapex, help=f"local folder (default: {home_scrapex})")
    p.add_argument("--workbook", default="ScrapeX Data", help="workbook file name (without .xlsx)")
    p.add_argument("--schema", choices=("original", "current"), default="original",
                   help="original = every column with raw names; current = your saved view")
    p.add_argument("--db", help="database path")
    p.set_defaults(func=_cmd_export)

    p = sub.add_parser("ui", help="launch the local browse UI (needs: pip install -e .[ui])")
    p.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1, local only)")
    p.add_argument("--port", type=int, default=8000, help="port (default: 8000)")
    p.add_argument("--db", help="database path")
    p.add_argument("--no-open", action="store_true", help="do not auto-open the browser")
    # The double-click's alone (`packaging/engine_entry.py`): point Chrome's helper at
    # this copy once the start has passed its gate (`_link_chrome`). Hidden, because no
    # person types it and nothing else may pass it.
    p.add_argument("--link-chrome", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=_cmd_ui)

    p = sub.add_parser("relaunch",
                       help="internal: wait for the engine's port to free, then start it again")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--wait-pid", type=int, default=None,
                   help="the engine asking to be replaced")
    p.set_defaults(func=_cmd_relaunch)

    p = sub.add_parser("native-host",
                       help="serve the Chrome Native Messaging bridge on stdio (Chrome starts this)")
    p.add_argument("--db", help="harvest.db path")
    # CHROME PASSES ARGUMENTS AND THIS COMMAND REFUSED THEM, so the bridge could
    # never start. Chrome launches a native messaging host with the calling
    # extension's origin as a positional argument -- and on Windows also
    # `--parent-window=<handle>` -- neither of which this parser accepted.
    #
    # MEASURED 2026-09-03 by launching it exactly as Chrome does:
    #
    #     scrapex: error: unrecognized arguments:
    #       chrome-extension://ekcgggphcfdbjgfkcmjagehfjhijeang/
    #     exit: 2
    #
    # `argparse` exited before the host read one byte of stdin, so EVERY launch
    # died instantly and the panel reported "Native helper unavailable" and fell
    # back to HTTP. The registration was never the problem: the manifest, the
    # registry pointer under HKCU and the `.bat` were all correct and verified.
    #
    # ACCEPTED AND IGNORED, not parsed. The origin is not how the host decides who
    # may talk to it -- `allowed_origins` in the manifest is, and Chrome enforces
    # that before the process starts. Reading it here would invite a second,
    # weaker check in a place that cannot be trusted with one.
    p.add_argument("chrome_argv", nargs="*",
                   help=argparse.SUPPRESS)
    p.add_argument("--parent-window", default=None, help=argparse.SUPPRESS)
    p.set_defaults(func=_cmd_native_host)

    p = sub.add_parser("install-native-host",
                       help="register this engine as a Chrome native messaging host")
    p.add_argument("--extension-id", action="append", required=True,
                   help="an extension id allowed to call the engine (repeatable)")
    p.add_argument("--executable", help="launcher path (default: this Python)")
    p.set_defaults(func=_cmd_install_native_host)

    p = sub.add_parser("status", help="per-source last-run age (S8 watchdog)")
    p.add_argument("--db", help="database path")
    p.set_defaults(func=_cmd_status)

    return parser


def _force_utf8_output() -> None:
    """Windows consoles default to cp1252, which cannot encode Arabic product
    names or box-drawing chars (Q5: no locale-dependent I/O). Make stdout/stderr
    UTF-8 so `peek`/`ui` output never crashes on a raw console."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass  # already UTF-8, or a stream that can't be reconfigured


#: The one subcommand whose caller is a program rather than a person, and whose
#: caller's argument list is not this project's to agree with.
#:
#: Chrome launches a native messaging host with the calling extension's origin as a
#: positional argument and, on Windows, `--parent-window=<handle>`. It has added
#: arguments before and will again, and the host is not free to refuse: it is
#: started BY Chrome, so an argument it does not recognise is not a user error to
#: report, it is a launch to survive. Measured 2026-09-03 — before this, every
#: launch exited 2 with a usage message before reading one byte of stdin, and the
#: panel showed "Native helper unavailable" for as long as the bridge had existed.
#:
#: EVERY OTHER SUBCOMMAND STAYS STRICT. A person who mistypes a flag on `scrapex
#: crawl` must be told, and losing that is a worse trade than this tolerance is
#: worth. So the leftovers are accepted for this command only, and named in the
#: reason rather than swallowed everywhere.
_TOLERATES_UNKNOWN_ARGUMENTS = frozenset({"native-host"})


def main(argv: list[str] | None = None) -> int:
    _force_utf8_output()
    parser = build_parser()
    args, unknown = parser.parse_known_args(argv)
    if unknown and getattr(args, "command", None) not in _TOLERATES_UNKNOWN_ARGUMENTS:
        # `parse_args` would have exited 2 here, and it still should: this restores
        # the strictness for every command a PERSON types.
        parser.error(f"unrecognized arguments: {' '.join(unknown)}")
    try:
        return args.func(args)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

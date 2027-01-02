"""A source dataset becomes a linked, evidence-backed organization dataset."""
from __future__ import annotations

import collections
import dataclasses
import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from scrapex import catalog
from scrapex.catalog_models import (
    DatasetCreate,
    DiscoveryMethod,
    RelationshipCreate,
    RelationshipFieldPairCreate,
    RelationshipReviewStatus,
    SiteCreate,
)
from scrapex.catalog_relations import propose_relationship, review_relationship
from scrapex.config import MANIFEST_FILE
from scrapex.databases import DatabaseRegistry, EngineDatabase
from scrapex.enrichment import service as enrichment
from scrapex.enrichment.matching import email_domain, name_similarity, registrable_domain
from scrapex.enrichment.models import (
    DefinitionCreate,
    EnrichmentRunMode,
    FieldFact,
    OrganizationIdentity,
    OrganizationMergeCreate,
    OrganizationMergeReverseCreate,
    OutputField,
    ProviderResult,
    ReviewDecisionCreate,
)
from scrapex.enrichment.providers import website as website_provider
from scrapex.enrichment.providers.google_places import GooglePlacesProvider
from scrapex.enrichment.providers.website import FetchedPage, WebsiteProvider
from scrapex.extract import service as extraction
from scrapex.extract.models import ApprovalField, CandidateApproval, SnapshotCreate
from scrapex.extract.muqawil import bilingual_profile_candidate, listing_candidate
from scrapex.jobs import JobRunner, create_job, get_job
from scrapex.vocab import TERMINAL_JOB_STATUSES
from scrapex.webui.app import create_app

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "muqawil"
LISTING = (FIXTURES / "listing-en.html").read_text(encoding="utf-8")
PROFILE_EN = (FIXTURES / "profile-en.html").read_text(encoding="utf-8")
PROFILE_AR = (FIXTURES / "profile-ar.html").read_text(encoding="utf-8")


def _approve(conn, *, url: str, html: str, candidate, key: str, name: str) -> int:
    snapshot = extraction.save_snapshot(
        conn, SnapshotCreate(source_url=url, html_content=html)
    )
    result = extraction.approve_candidate(
        conn,
        int(snapshot["page_snapshot_id"]),
        CandidateApproval(
            table_index=0,
            site_key="muqawil_org",
            site_display_name="Saudi Contractors Authority",
            dataset_key=key,
            dataset_name=name,
            fields=[
                ApprovalField(
                    field_key=field.field_key,
                    display_name=field.source_name,
                    data_type="text",
                    identity=(field.field_key == "contractor_id"),
                )
                for field in candidate.fields
            ],
        ),
        candidate=candidate,
    )
    return int(result["dataset_definition_id"])


def _field_id(conn, dataset_id: int, key: str) -> int:
    row = conn.execute(
        "SELECT field_definition_id FROM field_definition "
        "WHERE dataset_definition_id = ? AND field_key = ? AND valid_to IS NULL",
        (dataset_id, key),
    ).fetchone()
    assert row is not None
    return int(row[0])


def _seed(registry: DatabaseRegistry) -> None:
    conn = registry.engine.connect()
    try:
        source_id = _approve(
            conn,
            url="https://muqawil.org/en/contractors?page=1",
            html=LISTING,
            candidate=listing_candidate(LISTING),
            key="contractors",
            name="Contractors",
        )
        detail_id = _approve(
            conn,
            url="https://muqawil.org/en/contractors/881/143",
            html=PROFILE_EN,
            candidate=bilingual_profile_candidate(
                PROFILE_EN, PROFILE_AR, contractor_id="881"
            ),
            key="contractor_profiles",
            name="Contractor Profiles",
        )
        propose_relationship(
            conn,
            "muqawil_org",
            RelationshipCreate(
                relationship_key="contractor_profile",
                parent_dataset_id=source_id,
                child_dataset_id=detail_id,
                cardinality="one_to_one",
                confidence=1.0,
                evidence={"joined_on": "contractor_id"},
                field_pairs=[RelationshipFieldPairCreate(
                    parent_field_id=_field_id(conn, source_id, "contractor_id"),
                    child_field_id=_field_id(conn, detail_id, "contractor_id"),
                )],
            ),
        )
        review_relationship(
            conn,
            "muqawil_org",
            "contractor_profile",
            status=RelationshipReviewStatus.CONFIRMED,
        )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def registry(tmp_path: Path) -> DatabaseRegistry:
    value = DatabaseRegistry(
        EngineDatabase(tmp_path / "scrapex-engine.db"),
        pointer_file=tmp_path / "databases.json",
    )
    value.initialize()
    _seed(value)
    return value


@pytest.fixture()
def conn(registry: DatabaseRegistry):
    connection = registry.engine.connect()
    try:
        yield connection
    finally:
        connection.close()


def _request(conn) -> DefinitionCreate:
    proposal = enrichment.propose_definition(conn, "contractors")["proposal"]
    return DefinitionCreate(**proposal)


def test_the_engine_migration_keeps_definitions_facts_and_job_kind(conn):
    objects = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    )}
    assert {
        "organization_enrichment_definition",
        "organization_entity",
        "organization_source_record",
        "organization_fact",
        "organization_enrichment_job",
    } <= objects
    columns = {row[1] for row in conn.execute("PRAGMA table_info(crawl_job)")}
    assert "job_kind" in columns
    indexes = {row[1] for row in conn.execute(
        "PRAGMA index_list(organization_source_record)"
    )}
    assert "ix_organization_source_record_org" in indexes


def test_muqawil_is_proposed_as_listing_plus_profile(conn, monkeypatch):
    monkeypatch.setenv("SCRAPEX_GOOGLE_PLACES_API_KEY", "configured-but-paid")
    payload = enrichment.propose_definition(conn, "contractors")
    proposal = payload["proposal"]

    assert proposal["site_key"] == "muqawil_org"
    assert proposal["detail_dataset_key"] == "contractor_profiles"
    assert proposal["entity_key_field"] == "contractor_id"
    assert proposal["detail_key_field"] == "contractor_id"
    assert proposal["output_dataset_key"] == "contractor_enrichment"
    assert proposal["field_mapping"]["company_name"] == "source:company_name"
    assert proposal["field_mapping"]["email"] == "detail:organization_email"
    assert proposal["field_mapping"]["latitude"] == "detail:latitude"
    assert payload["provider_availability"][0]["key"] == "website"
    assert next(item for item in payload["provider_availability"]
                if item["key"] == "google_places")["available"] is True
    assert proposal["providers"] == ["website"]


def test_duplicate_dataset_keys_require_the_site_instead_of_guessing(conn):
    catalog.register_site(
        conn,
        SiteCreate(
            site_key="other_directory",
            display_name="Other Directory",
            base_url="https://directory.example/",
        ),
    )
    catalog.register_dataset(
        conn,
        "other_directory",
        DatasetCreate(
            dataset_key="contractors",
            original_name="Contractors",
            dataset_kind="list",
            discovery_method=DiscoveryMethod.MANUAL,
        ),
    )

    with pytest.raises(enrichment.EnrichmentError, match="ambiguous across sites"):
        enrichment.propose_definition(conn, "contractors")

    exact = enrichment.propose_definition(
        conn, "contractors", site_key="muqawil_org"
    )
    assert exact["site"]["site_key"] == "muqawil_org"
    assert exact["proposal"]["site_key"] == "muqawil_org"
    exact_table = extraction.dataset_table_payload(
        conn, "contractors", site_key="muqawil_org"
    )
    assert exact_table is not None
    assert exact_table["total"] == 4


def test_creation_adds_a_wide_dataset_and_a_confirmed_link(conn):
    made = enrichment.create_definition(conn, _request(conn))

    assert made["output_dataset_key"] == "contractor_enrichment"
    output_id = conn.execute(
        "SELECT dataset_definition_id FROM dataset_definition "
        "WHERE dataset_key = 'contractor_enrichment'"
    ).fetchone()[0]
    fields = {row[0] for row in conn.execute(
        "SELECT field_key FROM field_definition WHERE dataset_definition_id = ?",
        (output_id,),
    )}
    assert {
        "website_url", "company_domain", "iso_certifications", "core_specialties",
        "careers_contact", "contact_page_url", "contact_emails", "contact_phones",
        "whatsapp_url", "linkedin_company_url", "key_decision_makers",
        "google_maps_url", "google_maps_cid_url", "gmaps_rating", "reviews_count",
        "verified_phone_secondary", "verification_score",
    } <= fields
    relation = conn.execute(
        "SELECT cardinality, review_status FROM dataset_relationship "
        "WHERE child_dataset_id = ? AND valid_to IS NULL",
        (output_id,),
    ).fetchone()
    assert tuple(relation) == ("one_to_one", "confirmed")


def test_creation_refuses_to_reuse_an_existing_dataset_as_output(conn):
    request = _request(conn).model_copy(
        update={"output_dataset_key": "contractor_profiles"}
    )

    with pytest.raises(
        enrichment.EnrichmentError,
        match="output dataset key 'contractor_profiles' is already in use",
    ):
        enrichment.create_definition(conn, request)

    assert conn.execute(
        "SELECT count(*) FROM organization_enrichment_definition"
    ).fetchone()[0] == 0


def test_definition_requires_evidence_and_a_distinct_detail_dataset(conn):
    proposal = enrichment.propose_definition(conn, "contractors")["proposal"]
    with pytest.raises(ValueError, match="at least 1 item"):
        DefinitionCreate(**{**proposal, "providers": []})

    same_detail = DefinitionCreate(**{
        **proposal,
        "detail_dataset_key": "contractors",
        "detail_key_field": proposal["entity_key_field"],
    })
    with pytest.raises(
        enrichment.EnrichmentError,
        match="source and detail datasets must be different",
    ):
        enrichment.create_definition(conn, same_detail)


def test_definition_creation_is_idempotent_but_never_ignores_changed_settings(conn):
    request = _request(conn)
    first = enrichment.create_definition(conn, request)

    repeated = enrichment.create_definition(conn, request)
    assert repeated["enrichment_definition_id"] == first["enrichment_definition_id"]

    changed = request.model_copy(update={"output_dataset_name": "Different Result"})
    with pytest.raises(
        enrichment.EnrichmentError,
        match="already has a different enrichment definition",
    ):
        enrichment.create_definition(conn, changed)


def test_fact_history_versions_changed_evidence_but_not_an_identical_recheck(conn):
    conn.execute("INSERT INTO organization_entity (organization_id) VALUES ('org_test')")
    first = FieldFact(
        "website_url", "https://example.com", "website",
        source_url="https://example.com", confidence=0.8,
        verification_status="probable", evidence={"published_name": "Example"},
    )
    changed_evidence = FieldFact(
        "website_url", "https://example.com", "website",
        source_url="https://example.com/about", confidence=0.9,
        verification_status="probable", evidence={"published_name": "Example LLC"},
    )

    assert enrichment._upsert_fact(conn, "org_test", first) is True
    assert enrichment._upsert_fact(conn, "org_test", first) is False
    assert enrichment._upsert_fact(conn, "org_test", changed_evidence) is True

    history = conn.execute(
        "SELECT count(*), sum(valid_to IS NOT NULL) FROM organization_fact "
        "WHERE organization_id = 'org_test' AND field_key = 'website_url'"
    ).fetchone()
    assert tuple(history) == (2, 1)


def test_an_ambiguous_field_key_uses_the_source_value_the_picker_names():
    definition = {
        "field_mapping_json": json.dumps({"company_name": "name", "email": "email"}),
        "entity_key_field": "id", "site_key": "site", "source_dataset_key": "firms",
        "base_url": "https://source.example",
    }
    source = {
        "data_json": json.dumps({
            "id": "42", "name": "Source Name", "email": "source@example.com",
        }),
        "generic_record_id": 7, "source_snapshot_id": 9,
        "source_url": "https://source.example/42",
    }

    identity = enrichment._identity(
        definition, source,
        {"name": "Detail Name", "email": "detail@example.com"},
    )

    assert identity.company_name == "Source Name"
    assert identity.email == "source@example.com"


@pytest.mark.parametrize(("value", "domain"), [
    # A COUNTRY'S REGISTRIES KEEP THREE LABELS (#1901): each ministry is its own organisation,
    # and before this every one of them read as `gov.sa`.
    ("https://pt-api.tvtc.gov.sa/api/v1", "tvtc.gov.sa"),
    ("https://www.hrsd.gov.sa/", "hrsd.gov.sa"),
    ("mim.gov.sa", "mim.gov.sa"),
    # TWO AGENCIES OF ONE STATE ARE TWO ORGANISATIONS (#1956): these read as `gob.ar`,
    # `gob.bo` and `govt.nz`, and the sources list joined them.
    ("https://comprar.gob.ar", "comprar.gob.ar"),
    ("https://contratar.gob.ar", "contratar.gob.ar"),
    ("https://proveedores.ypfb.gob.bo", "ypfb.gob.bo"),
    ("https://www.gets.govt.nz", "gets.govt.nz"),
    ("https://www.comprasestatales.gub.uy", "comprasestatales.gub.uy"),
    ("https://www.marches-publics.gouv.fr", "marches-publics.gouv.fr"),
    ("https://riigihanked.riik.ee", "riigihanked.riik.ee"),
    ("https://etendering.tenderboard.gov.om/", "tenderboard.gov.om"),
    ("https://kocaeli.edu.tr", "kocaeli.edu.tr"),
    ("https://shop.example.com.tr", "example.com.tr"),
    ("https://www.unra.go.ug", "unra.go.ug"),
    ("https://example.or.jp", "example.or.jp"),
    ("https://x.ac.uk", "x.ac.uk"),
    # The list this rule replaces still answers the same.
    ("https://www.example.co.uk", "example.co.uk"),
    ("https://store.madar.com.sa", "madar.com.sa"),
    ("https://example.com.au", "example.com.au"),
    # A generic word over a long top-level domain is an ordinary name.
    ("https://www.worldbank.org", "worldbank.org"),
    ("https://search.worldbank.org", "worldbank.org"),
    ("https://go.com", "go.com"),
    ("https://shop.com.net", "com.net"),
    # A platform that gives each customer a subdomain: two shops are two organisations.
    ("https://alpha.myshopify.com", "alpha.myshopify.com"),
    ("https://beta.github.io/x", "beta.github.io"),
    ("https://store.salla.sa", "store.salla.sa"),
    ("https://store.zid.store", "store.zid.store"),
    # A bare registry or platform is returned as it is, never padded.
    ("gov.sa", "gov.sa"),
    ("salla.sa", "salla.sa"),
    ("localhost", "localhost"),
    ("", ""),
])
def test_a_registrable_domain_is_one_organisation(value, domain):
    assert registrable_domain(value) == domain


def test_only_a_plausible_non_generic_email_can_propose_a_company_domain():
    assert email_domain("info@example.com") == "example.com"
    assert email_domain("person@gmail.com") == ""
    assert email_domain("@example.com") == ""
    assert email_domain("info@localhost") == ""
    assert email_domain("info@8.8.8.8") == ""
    assert email_domain("info@example.com/path") == ""
    assert email_domain("info@example..com") == ""
    assert email_domain("bad local@example.com") == ""
    assert email_domain("info@-example.com") == ""


def test_invalid_coordinates_are_omitted_before_a_provider_request():
    definition = {
        "field_mapping_json": json.dumps({
            "company_name": "name", "latitude": "lat", "longitude": "lng",
        }),
        "entity_key_field": "id", "site_key": "site", "source_dataset_key": "firms",
        "base_url": "https://source.example",
    }
    source = {
        "data_json": json.dumps({
            "id": "42", "name": "Source Name", "lat": "91", "lng": "Infinity",
        }),
        "generic_record_id": 7, "source_snapshot_id": 9,
        "source_url": "https://source.example/42",
    }

    identity = enrichment._identity(definition, source, None)

    assert identity.latitude is None
    assert identity.longitude is None


def test_first_enriched_at_stays_the_entity_creation_time(conn):
    conn.execute(
        "INSERT INTO organization_entity (organization_id, created_at) VALUES (?,?)",
        ("org_timestamp", "2020-01-02T03:04:05Z"),
    )
    enrichment._upsert_fact(
        conn,
        "org_timestamp",
        FieldFact(
            "website_url", "https://example.com", "website",
            confidence=0.9, verification_status="verified",
        ),
    )
    identity = OrganizationIdentity(
        organization_id="org_timestamp", external_id="1", source_record_id=1,
        source_snapshot_id=1, source_url="https://source.example/1",
    )

    materialized = enrichment._materialized_data(conn, identity)

    assert materialized["first_enriched_at"] == "2020-01-02T03:04:05Z"


def test_a_run_refuses_a_provider_that_is_no_longer_configured(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    monkeypatch.setattr(enrichment, "provider_availability", lambda: [{
        "key": "website", "available": False,
    }])

    with pytest.raises(
        enrichment.EnrichmentError,
        match=r"providers are no longer configured: \['website'\]",
    ):
        enrichment.create_enrichment_job(
            conn, definition["enrichment_definition_id"]
        )

    assert conn.execute("SELECT count(*) FROM crawl_job").fetchone()[0] == 0


class _FakeWebsite:
    name = "website"

    def __init__(self, changed_external_id: str | None = None):
        self.changed_external_id = changed_external_id

    def run(self, identity):
        suffix = "-new" if identity.external_id == self.changed_external_id else ""
        url = f"https://contractor-{identity.external_id}{suffix}.example"
        return ProviderResult("website", (
            FieldFact(
                "website_url", url, "website", source_url=url,
                confidence=0.96, verification_status="verified",
                evidence={"published_name": identity.company_name},
            ),
            FieldFact(
                "website_match_status", "verified", "website", source_url=url,
                confidence=0.96, verification_status="verified",
            ),
            FieldFact(
                "website_match_score", 0.96, "website", source_url=url,
                confidence=0.96, verification_status="verified",
            ),
        ))


class _SystemFailureProvider:
    name = "website"

    def __init__(self):
        self.calls = 0

    def run(self, identity):
        self.calls += 1
        return ProviderResult(
            self.name, checked=False, error="quota unavailable", system_error=True
        )


def _run(
    conn, definition_id: int, monkeypatch, provider,
    *, run_mode: EnrichmentRunMode = EnrichmentRunMode.COMPLETE,
) -> dict:
    monkeypatch.setattr(enrichment, "build_providers", lambda names: [provider])
    queued = enrichment.create_enrichment_job(
        conn, definition_id, run_mode=run_mode
    )
    return enrichment.run_enrichment_job_once(conn, queued["job_ref"])


def test_runs_are_resumable_idempotent_and_keep_changed_fact_history(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]
    first = _run(conn, definition_id, monkeypatch, _FakeWebsite())
    assert first["status"] == "completed", first["error_summary"]

    output_id = conn.execute(
        "SELECT output_dataset_id FROM organization_enrichment_definition "
        "WHERE enrichment_definition_id = ?", (definition_id,)
    ).fetchone()[0]
    row_count = conn.execute(
        "SELECT count(*) FROM generic_record WHERE dataset_definition_id = ?",
        (output_id,),
    ).fetchone()[0]
    revisions = conn.execute(
        "SELECT count(*) FROM generic_record_revision AS revision "
        "JOIN generic_record AS record "
        "ON record.generic_record_id = revision.generic_record_id "
        "WHERE record.dataset_definition_id = ?", (output_id,)
    ).fetchone()[0]
    assert row_count == revisions == 4
    sightings = conn.execute(
        "SELECT external_id, first_run_ref FROM dataset_sighting "
        "WHERE dataset_key = 'contractor_enrichment' ORDER BY external_id"
    ).fetchall()
    assert len(sightings) == 4
    assert all(row["first_run_ref"] == first["job_ref"] for row in sightings)
    table = extraction.dataset_table_payload(
        conn, "contractor_enrichment", site_key="muqawil_org"
    )
    assert table is not None
    assert {row["observed_state"] for row in table["rows"]} == {"new"}

    _run(conn, definition_id, monkeypatch, _FakeWebsite())
    unchanged_revisions = conn.execute(
        "SELECT count(*) FROM generic_record_revision AS revision "
        "JOIN generic_record AS record "
        "ON record.generic_record_id = revision.generic_record_id "
        "WHERE record.dataset_definition_id = ?", (output_id,)
    ).fetchone()[0]
    assert unchanged_revisions == revisions

    changed_id = conn.execute(
        "SELECT source_external_id FROM organization_source_record ORDER BY rowid LIMIT 1"
    ).fetchone()[0]
    _run(conn, definition_id, monkeypatch, _FakeWebsite(changed_id))
    changed_revisions = conn.execute(
        "SELECT count(*) FROM generic_record_revision AS revision "
        "JOIN generic_record AS record "
        "ON record.generic_record_id = revision.generic_record_id "
        "WHERE record.dataset_definition_id = ?", (output_id,)
    ).fetchone()[0]
    assert changed_revisions == revisions + 1
    history = conn.execute(
        "SELECT count(*), sum(valid_to IS NOT NULL) FROM organization_fact AS fact "
        "JOIN organization_source_record AS source "
        "ON source.organization_id = fact.organization_id "
        "WHERE source.source_external_id = ? AND fact.field_key = 'website_url'",
        (changed_id,),
    ).fetchone()
    assert tuple(history) == (2, 1)

    linked = conn.execute(
        "SELECT source.generic_record_id, link.organization_id "
        "FROM organization_source_record AS link "
        "JOIN generic_record AS source "
        "ON source.generic_record_id = link.generic_record_id "
        "WHERE link.source_external_id = ?", (changed_id,)
    ).fetchone()
    conn.execute(
        "UPDATE generic_record SET status = 'unavailable' WHERE generic_record_id = ?",
        (linked["generic_record_id"],),
    )
    conn.commit()
    _run(conn, definition_id, monkeypatch, _FakeWebsite(changed_id))
    output_status = conn.execute(
        "SELECT status FROM generic_record WHERE dataset_definition_id = ? "
        "AND source_locator = ?",
        (output_id, f"organization:{linked['organization_id']}"),
    ).fetchone()[0]
    assert output_status == "unavailable"
    assert enrichment.get_definition(conn, definition_id)["counts"]["organizations"] == 3

    conn.execute(
        "UPDATE generic_record SET status = 'active' WHERE generic_record_id = ?",
        (linked["generic_record_id"],),
    )
    conn.commit()
    _run(conn, definition_id, monkeypatch, _FakeWebsite(changed_id))
    reactivated = conn.execute(
        "SELECT status FROM generic_record WHERE dataset_definition_id = ? "
        "AND source_locator = ?",
        (output_id, f"organization:{linked['organization_id']}"),
    ).fetchone()[0]
    assert reactivated == "active"
    assert enrichment.get_definition(conn, definition_id)["counts"]["organizations"] == 4


def test_the_enrichment_output_downloads_as_a_workbook(registry, monkeypatch, tmp_path):
    """He pressed Export to Excel on `/source/contractor_enrichment` and no file
    arrived: the route answered 500 with an empty body.

    An enrichment output declares SIX `json` fields (`enrichment/models.py`),
    and `providers_checked` and `evidence_urls` are written on EVERY row — so
    every row of this dataset carried a Python list into openpyxl, which
    refuses one outright. This presses the actual button, through the route,
    and opens the file that comes back.

    The path the download takes is shared: `publish.workbook_tables` also feeds
    the Apps Script funnel and the Google sink, and both CAN reach this branch
    — from `cli.py`'s `export` and from `/api/outputs/excel/export`, which
    validates no key. The test below holds that half.
    """
    openpyxl = pytest.importorskip("openpyxl")
    from io import BytesIO

    conn = registry.engine.connect()
    try:
        definition = enrichment.create_definition(conn, _request(conn))
        job = _run(conn, definition["enrichment_definition_id"], monkeypatch,
                   _FakeWebsite())
        assert job["status"] == "completed", job["error_summary"]
    finally:
        conn.close()

    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    client = TestClient(create_app(databases=registry, manifest_path=manifest))

    response = client.get("/export/contractor_enrichment.xlsx")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].endswith("spreadsheetml.sheet")
    sheet = openpyxl.load_workbook(BytesIO(response.content)).worksheets[0]
    header = [cell.value for cell in sheet[1]]
    rows = [dict(zip(header, [cell.value for cell in row], strict=True))
            for row in sheet.iter_rows(min_row=2)]
    assert len(rows) == 4, "the workbook lost rows the dataset holds"
    # THE TEXT, not a repr: `['source', 'website']` in a cell would be a list
    # that had merely survived the writer rather than one a reader can use.
    # This fixture reproduces production's own three-provider cell, so the
    # separator is proved here on a real row and not only on a made-up one.
    assert {row["providers_checked"] for row in rows} == {
        "email_domain_candidate, source, website"}
    assert all(row["evidence_urls"].startswith("https://contractor-")
               for row in rows), [row["evidence_urls"] for row in rows]


def test_the_funnel_and_the_sink_carry_the_same_flattened_cell(conn, monkeypatch):
    """WHERE the join lives is a claim, and nothing was holding it.

    `publish.dataset_workbook_tables` argues the flattening belongs there and
    not in the xlsx writer because `workbook_tables` has three consumers. Move
    the join down into `localsheets.workbook_bytes` and every test of the
    `.xlsx` download still passes — while these two consumers regress in
    SILENCE: `outputs._canonical_cell` stringifies whatever it does not
    recognise, so the Google Sheet the add-in reads would take the text
    `"['email_domain_candidate', 'source', 'website']"` with no exception
    raised and no test going red.
    """
    from scrapex import outputs
    from scrapex.publish import publish_source, workbook_tables
    from tests.test_outputs import FakeFunnel, FakeSink

    definition = enrichment.create_definition(conn, _request(conn))
    _run(conn, definition["enrichment_definition_id"], monkeypatch, _FakeWebsite())
    flat = "email_domain_candidate, source, website"

    # THE PIN: the tabs leave `workbook_tables` already flat, which is what
    # makes the join's location a fact rather than an intention.
    _, header, rows = workbook_tables(conn, "contractor_enrichment")[0]
    column = header.index("providers_checked")
    assert all(isinstance(row[column], str) for row in rows), (
        "a cell left `workbook_tables` still a list, so the join moved out of "
        "it — the funnel and the sink now carry a repr into a flat tab")
    assert {row[column] for row in rows} == {flat}

    sink = FakeSink()
    publish_source(conn, "contractor_enrichment", sink, "folder", "book")
    sink_header, sink_rows = sink.tabs["contractor_enrichment"]
    assert {row[sink_header.index("providers_checked")] for row in sink_rows} == {flat}

    client = FakeFunnel()
    outputs.apps_script_send(conn, "contractor_enrichment", client=client)
    sent = client.sent[0]
    # Not `isinstance(cell, str)`: `_canonical_cell` returns a string on every
    # branch, so that can never fail. The TEXT is the pin.
    assert {row[sent.header.index("providers_checked")] for row in sent.rows} == {flat}


def test_an_unexportable_dataset_skips_its_own_source_without_killing_the_run(
        conn, monkeypatch, tmp_path):
    """One source failing never kills a run, and `UnexportableCell` nearly took
    that away.

    `outputs.excel_export` catches per source INSIDE the loop so the others are
    still written. openpyxl used to raise its own `ValueError("Cannot convert
    [...] to Excel")` from within `sink.write_tab`, and that clause caught it.
    Refusing earlier in `workbook_tables` is the better place — but it moved
    the exception out of that catch, and a `TypeError` would have aborted the
    whole run before `conn.commit()` and before the run record, reaching
    `_integration`, which maps only `NotConfiguredError`: the bare 500 with
    nothing to read that this change exists to remove.
    """
    from scrapex import outputs, settings
    from tests.test_outputs import FakeSink

    definition = enrichment.create_definition(conn, _request(conn))
    _run(conn, definition["enrichment_definition_id"], monkeypatch, _FakeWebsite())
    # A nested cell, written the way a provider would write one. `json` is the
    # declared type of six output fields, so this is the shape the next
    # provider can produce and not an invented one.
    conn.execute(
        "UPDATE generic_record SET data_json = json_set(data_json, "
        "'$.key_decision_makers', json('[{\"name\": \"Sara\"}]')) "
        "WHERE generic_record_id = (SELECT MIN(generic_record_id) FROM generic_record "
        "  WHERE dataset_definition_id = (SELECT output_dataset_id "
        "    FROM organization_enrichment_definition LIMIT 1))")
    settings.save(conn, {"excel_folder": str(tmp_path), "excel_workbook": "book.xlsx"})

    result = outputs.excel_export(
        conn, ["contractor_enrichment", "contractors"], sink=FakeSink())

    assert "key_decision_makers" in result.detail, (
        "the refusal must name the field he has to go and look at")
    assert "Skipped" in result.detail
    assert result.rows > 0, (
        "the other source was dropped with the failing one — the run was killed")
    assert outputs.excel_status(conn)["last"] is not None, (
        "the run left no record, so nothing on the page can say what happened")


def test_a_control_character_skips_its_source_instead_of_killing_the_run(
        conn, monkeypatch, tmp_path):
    """The same invariant as the test above, for the refusal that reaches the
    REAL writer rather than `workbook_tables`.

    This change is what lets these rows reach openpyxl at all: on `main` the
    list itself was refused first, with openpyxl's own `ValueError` that
    `excel_export` caught. Joining the list moves the refusal to a character
    openpyxl will not carry, and `IllegalCharacterError` inherits straight from
    `Exception` — so before `_append_rows` converted it, this run aborted before
    `conn.commit()` and before the run record. Measured on the same input:
    `main` wrote 4 rows and left a record, this branch left neither.

    The real `LocalSink`, deliberately, and not the `FakeSink` above: the whole
    defect lives inside openpyxl's `append`, and a fake sink never calls it.
    """
    pytest.importorskip("openpyxl")
    from scrapex import outputs, settings

    definition = enrichment.create_definition(conn, _request(conn))
    _run(conn, definition["enrichment_definition_id"], monkeypatch, _FakeWebsite())
    # A control character in a list cell — a crawled page controls this string,
    # and CLAUDE.md rules scraped content untrusted input.
    # PARAMETERISED, and json.dumps writes the escape SQLite's JSON parser
    # needs: a raw control byte inside a JSON literal is malformed JSON, which
    # this machine's SQLite accepted and CI's rejected.
    conn.execute(
        "UPDATE generic_record SET data_json = json_set(data_json, "
        "'$.evidence_urls', json(?)) "
        "WHERE generic_record_id = (SELECT MIN(generic_record_id) FROM generic_record "
        "  WHERE dataset_definition_id = (SELECT output_dataset_id "
        "    FROM organization_enrichment_definition LIMIT 1))",
        (json.dumps(["http://a\x01b"]),))
    settings.save(conn, {"excel_folder": str(tmp_path), "excel_workbook": "book.xlsx"})

    result = outputs.excel_export(conn, ["contractor_enrichment", "contractors"])

    assert "Skipped" in result.detail
    assert "Evidence" in result.detail or "evidence_urls" in result.detail, (
        f"the refusal must name the column he has to go and look at: {result.detail}")
    assert result.rows > 0, (
        "the other source was dropped with the failing one — the run was killed")
    assert outputs.excel_status(conn)["last"] is not None, (
        "the run left no record, so nothing on the page can say what happened")


def test_the_funnel_says_what_is_wrong_instead_of_sending_him_to_crawl(conn, monkeypatch):
    """The whole reason `UnexportableCell` is not a `ValueError`.

    `apps_script_send` reads a ValueError out of `workbook_tables` as "nothing
    ingested", so a shape defect reported through that clause would tell him to
    crawl and ingest a source that is already ingested.
    """
    from scrapex import outputs
    from tests.test_outputs import FakeFunnel

    definition = enrichment.create_definition(conn, _request(conn))
    _run(conn, definition["enrichment_definition_id"], monkeypatch, _FakeWebsite())
    conn.execute(
        "UPDATE generic_record SET data_json = json_set(data_json, "
        "'$.key_decision_makers', json('[{\"name\": \"Sara\"}]')) "
        "WHERE dataset_definition_id = (SELECT output_dataset_id "
        "  FROM organization_enrichment_definition LIMIT 1)")

    with pytest.raises(outputs.NotConfiguredError) as refusal:
        outputs.apps_script_send(conn, "contractor_enrichment", client=FakeFunnel())

    assert "key_decision_makers" in str(refusal.value)
    assert "crawl" not in str(refusal.value), (
        "it sent him to re-run a crawl that was never the problem")


def test_the_cli_needs_no_clause_of_its_own_and_this_is_why(
        registry, monkeypatch, tmp_path, capsys):
    """WHY `cli.py` carries no `UnexportableCell` clause, recorded rather than
    argued.

    Two reviews in a row said the CLI's `except ValueError` had turned a
    sentence into a traceback, and both were wrong. `cli.main` wraps every
    command in `except Exception` and prints `error: {exc}`, so the refusal
    already reaches stderr with exit 1 and a clause in `_publish_with` would
    change nothing observable. It was written, measured against a revert,
    found to be dead code, and taken back out.

    IT HOLDS TWO THINGS, and an earlier sentence here claimed it held neither
    by saying it "passes against `main` on purpose". It does not pass against a
    tree without this change: openpyxl's own refusal names the VALUE and never
    the field, so `assert "key_decision_makers" in stderr` fails there. What it
    holds is (1) the backstop the exemption depends on — remove `cli.main`'s
    `except Exception` and the export path answers a person with a traceback —
    and (2) that the sentence he reads names the FIELD he has to go and look at.

    Neither is incidental, and the deleted sentence invited a reader to remove
    this test as noise under rule 3 of the loop.
    """
    from scrapex import cli

    conn = registry.engine.connect()
    try:
        definition = enrichment.create_definition(conn, _request(conn))
        _run(conn, definition["enrichment_definition_id"], monkeypatch, _FakeWebsite())
        conn.execute(
            "UPDATE generic_record SET data_json = json_set(data_json, "
            "'$.key_decision_makers', json('[{\"name\": \"Sara\"}]')) "
            "WHERE dataset_definition_id = (SELECT output_dataset_id "
            "  FROM organization_enrichment_definition LIMIT 1)")
        conn.commit()
    finally:
        conn.close()

    code = cli.main(["export", "contractor_enrichment",
                     "--db", str(registry.engine.path),
                     "--folder", str(tmp_path), "--workbook", "book"])

    assert code == 1
    stderr = capsys.readouterr().err
    assert stderr.startswith("error: "), f"a traceback, not a sentence: {stderr!r}"
    assert "key_decision_makers" in stderr


def test_every_caller_of_the_export_path_names_the_type_it_can_raise():
    """A four-place invariant, and #828 is the proof it can be missed.

    `workbook_tables` refuses two different ways — `ValueError` for "nothing
    ingested", `UnexportableCell` for a shape no cell can carry — and a caller
    that catches only the first swallows the second into the wrong sentence or
    lets it kill a run. Three of the four sites were missed on the first pass of
    that change; the fifth consumer is one `except ValueError` away from the
    same miss, and nothing but this would notice.

    Read from the AST rather than by regex, so a reformatted `except` line
    cannot make the guard quietly stop looking. What a rename does to it is the
    floor's business, below.
    """
    import ast

    from scrapex import publish

    root = Path(__file__).resolve().parent.parent / "scrapex"
    # DERIVED, NEVER TYPED. Spelled as strings, a rename left this scanning for
    # a name that no longer existed — finding nothing, reporting green, and
    # doing it permanently. Read off the objects, the same rename either updates
    # this set or fails the import on the line above.
    raisers = {publish.workbook_tables.__name__,
               publish.dataset_workbook_tables.__name__,   # where the raise is
               publish.publish_source.__name__}
    missed, inspected = [], []
    for path in sorted(root.rglob("*.py")):
        if path == root / "cli.py":
            # MEASURED, not assumed: `cli.main` catches `Exception` and prints
            # `error: {exc}`, so no clause there can produce a wrong answer —
            # its ValueError handler and that backstop say the same sentence.
            # `test_the_cli_needs_no_clause_of_its_own_and_this_is_why` holds
            # the backstop this exemption depends on. BY PATH AND NOT BY NAME:
            # `scrapex/` already carries six duplicated basenames, and exempting
            # by basename would exempt every future `**/cli.py` tree-wide.
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # An alias is a name this guard would otherwise never see.
        aliases = {a.asname: a.name for node in ast.walk(tree)
                   if isinstance(node, ast.ImportFrom)
                   for a in node.names if a.asname}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            # A CALL IS A CALL WHICHEVER WAY IT IS SPELLED. `workbook_tables(...)`
            # is an `ast.Name`; `publish.workbook_tables(...)` is an
            # `ast.Attribute` and is how ~20 modules here already spell their
            # imports, so reading only the first was blind to the majority style.
            calls = set()
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                if isinstance(call.func, ast.Name):
                    calls.add(aliases.get(call.func.id, call.func.id))
                elif isinstance(call.func, ast.Attribute):
                    calls.add(call.func.attr)
            if not (calls & raisers):
                continue
            inspected.append(f"{path.relative_to(root).as_posix()}:{node.lineno}")
            # PER TRY BLOCK AND IN ORDER, not per handler: both correct
            # spellings must pass — one clause naming the pair, or a dedicated
            # `except UnexportableCell` AHEAD of the `except ValueError`.
            # Order is checked even though the TypeError base makes it moot
            # today, so the guard still holds if that base is ever changed.
            seen = False
            for handler in node.handlers:
                caught = handler.type or ast.Pass()
                # `except publish.UnexportableCell` is a correct site spelled
                # dotted; reading only `ast.Name` reported it as a miss.
                names = {n.id for n in ast.walk(caught) if isinstance(n, ast.Name)}
                names |= {n.attr for n in ast.walk(caught)
                          if isinstance(n, ast.Attribute)}
                seen = seen or "UnexportableCell" in names
                if "ValueError" in names and not seen:
                    missed.append(
                        f"{path.relative_to(root).as_posix()}:{handler.lineno}")

    # THE FLOOR, and it is the whole reason this test can be trusted. A source
    # scanner that stops finding anything passes, and this repo has been bitten
    # by exactly that twice — `test_the_crawls_own_report_names_no_command.py:98`
    # and `test_a_lit_capability_is_a_switch_and_not_a_claim.py:209` both carry
    # one for the same reason. Raise this number when a consumer is added; a
    # failure here means the guard stopped looking, not that the code is wrong.
    assert len(inspected) >= 3, (
        "this guard inspects fewer call sites than it is meant to, so it is no "
        f"longer guarding anything: {inspected}")

    assert not missed, (
        "these catch a ValueError from the export path, and UnexportableCell is "
        "NOT one — it is a TypeError, so it never lands in these clauses at all. "
        "It escapes them, uncaught, which is the run killed past the commit and "
        "the bare 500 with nothing to read that #828 exists to remove. Name it "
        f"in the clause, or ahead of the ValueError: {missed}")

def test_repeated_system_errors_open_a_provider_circuit(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    provider = _SystemFailureProvider()

    completed = _run(
        conn, definition["enrichment_definition_id"], monkeypatch, provider
    )

    assert provider.calls == enrichment._PROVIDER_CIRCUIT_LIMIT
    assert completed["status"] == "completed_with_errors"
    assert completed["counters"]["provider_errors"] == 3
    assert completed["counters"]["providers_disabled"] == 1
    assert "3 provider request(s) failed" in completed["error_summary"]


def test_update_only_queues_changed_inputs(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]
    monkeypatch.setattr(
        enrichment, "build_providers", lambda names: [_FakeWebsite()]
    )
    complete = enrichment.create_enrichment_job(
        conn, definition_id, run_mode=EnrichmentRunMode.COMPLETE
    )
    enrichment.run_enrichment_job_once(conn, complete["job_ref"])

    detail = conn.execute(
        "SELECT generic_record_id, data_json FROM generic_record "
        "WHERE dataset_definition_id=(SELECT detail_dataset_id FROM "
        "organization_enrichment_definition WHERE enrichment_definition_id=?)",
        (definition_id,),
    ).fetchone()
    detail_data = json.loads(detail["data_json"])
    detail_data["city"] = "Changed city"
    conn.execute(
        "UPDATE generic_record SET data_json=?, content_hash=? "
        "WHERE generic_record_id=?",
        (json.dumps(detail_data), "changed-detail-hash", detail["generic_record_id"]),
    )
    conn.commit()

    update = enrichment.create_enrichment_job(
        conn, definition_id, run_mode=EnrichmentRunMode.UPDATE
    )
    assert update["mode"] == "update"
    assert update["source_organizations"] == 4
    assert update["organizations"] == 1
    assert update["unchanged_skipped"] == 3
    assert update["baseline_job_ref"] == complete["job_ref"]
    enrichment.run_enrichment_job_once(conn, update["job_ref"])

    output_id = conn.execute(
        "SELECT output_dataset_id FROM organization_enrichment_definition "
        "WHERE enrichment_definition_id=?",
        (definition_id,),
    ).fetchone()[0]
    assert conn.execute(
        "SELECT count(*) FROM generic_record "
        "WHERE dataset_definition_id=? AND status='active'",
        (output_id,),
    ).fetchone()[0] == 4

    no_changes = enrichment.create_enrichment_job(
        conn, definition_id, run_mode=EnrichmentRunMode.UPDATE
    )
    assert no_changes["organizations"] == 0
    assert no_changes["unchanged_skipped"] == 4
    assert no_changes["baseline_job_ref"] == update["job_ref"]


def test_update_ignores_cancelled_snapshots_as_incremental_baselines(
    conn, monkeypatch
):
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]
    monkeypatch.setattr(
        enrichment, "build_providers", lambda names: [_FakeWebsite()]
    )
    complete = enrichment.create_enrichment_job(
        conn, definition_id, run_mode=EnrichmentRunMode.COMPLETE
    )
    enrichment.run_enrichment_job_once(conn, complete["job_ref"])
    conn.execute(
        "UPDATE generic_record SET content_hash='changed-after-complete' "
        "WHERE generic_record_id=(SELECT generic_record_id FROM generic_record "
        "WHERE dataset_definition_id=(SELECT detail_dataset_id FROM "
        "organization_enrichment_definition WHERE enrichment_definition_id=?) "
        "LIMIT 1)",
        (definition_id,),
    )
    conn.commit()

    cancelled = enrichment.create_enrichment_job(conn, definition_id)
    conn.execute(
        "UPDATE crawl_job SET status='cancelled' WHERE job_ref=?",
        (cancelled["job_ref"],),
    )
    conn.commit()
    resumed = enrichment.create_enrichment_job(conn, definition_id)

    assert cancelled["organizations"] == resumed["organizations"] == 1
    assert resumed["baseline_job_ref"] == complete["job_ref"]


@pytest.mark.parametrize("status", sorted(status.value for status in TERMINAL_JOB_STATUSES))
def test_a_finished_job_of_any_kind_does_not_hold_the_definition(conn, status):
    """`skipped` (#1596) included. The three "is one still active?" queries typed the
    terminal list out by hand, so a status added to `vocab` read here as a job active for
    ever: no new run, no status change, no edit of that definition again. All three
    are called, so each query's own parameters are exercised."""
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]
    earlier = enrichment.create_enrichment_job(conn, definition_id)
    conn.execute("UPDATE crawl_job SET status=? WHERE job_ref=?",
                 (status, earlier["job_ref"]))
    conn.commit()

    assert enrichment.set_definition_status(conn, definition_id, "paused")["status"] \
        == "paused"
    enrichment.set_definition_status(conn, definition_id, "active")
    assert enrichment.update_definition(conn, definition_id, _request(conn))[
        "enrichment_definition_id"] == definition_id
    assert enrichment.create_enrichment_job(conn, definition_id)["job_ref"] \
        != earlier["job_ref"]


def test_a_queued_job_still_holds_the_definition(conn):
    """The other side of the test above, so it cannot pass by never refusing."""
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]
    enrichment.create_enrichment_job(conn, definition_id)
    with pytest.raises(enrichment.EnrichmentError, match="is active"):
        enrichment.set_definition_status(conn, definition_id, "paused")
    with pytest.raises(enrichment.EnrichmentError, match="update after it finishes"):
        enrichment.update_definition(conn, definition_id, _request(conn))
    with pytest.raises(enrichment.EnrichmentError, match="already active"):
        enrichment.create_enrichment_job(conn, definition_id)


def test_update_retries_what_failed_at_the_provider_not_at_the_site(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]
    failed = _run(conn, definition_id, monkeypatch, _SystemFailureProvider())
    assert failed["status"] == "completed_with_errors"

    retry = enrichment.create_enrichment_job(conn, definition_id)

    assert retry["organizations"] == retry["source_organizations"] == 4
    assert retry["unchanged_skipped"] == 0
    assert retry["baseline_job_ref"] == failed["job_ref"]


class _SiteProvider:
    """The website provider's shape: it declares a TTL, and says who it was asked about."""

    name = "website"
    ttl_seconds = 7 * 24 * 60 * 60

    def __init__(self, *, failing: bool = False):
        self.failing = failing
        self.asked: list[str] = []

    def run(self, identity):
        self.asked.append(identity.external_id)
        if self.failing:
            return ProviderResult(self.name, error="website candidate does not resolve")
        url = f"https://{identity.external_id}.example"
        return ProviderResult(self.name, (FieldFact(
            "website_url", url, self.name, source_url=url, confidence=0.96,
            verification_status="verified",
        ),))


def _age_observations(conn, *, days: float, status: str | None = None) -> None:
    """Put the website observations `days` in the past, as `observed_at` records them."""
    stamp = datetime.fromtimestamp(
        datetime.now(UTC).timestamp() - days * 86400, UTC
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "UPDATE organization_provider_observation SET observed_at=? "
        "WHERE provider='website' AND observation_status=coalesce(?, observation_status)",
        (stamp, status),
    )
    conn.commit()


def _change_source_row(conn, definition_id: int, **fields) -> str:
    """Change one source row's fields and hash, and return its id. A crawl also moves its
    snapshot, which this does not, so a row's revisions all stay under one snapshot."""
    row = conn.execute(
        "SELECT generic_record_id, data_json FROM generic_record "
        "WHERE dataset_definition_id=(SELECT source_dataset_id FROM "
        "organization_enrichment_definition WHERE enrichment_definition_id=?) "
        "ORDER BY generic_record_id LIMIT 1",
        (definition_id,),
    ).fetchone()
    data = {**json.loads(row["data_json"]), **fields}
    conn.execute(
        "UPDATE generic_record SET data_json=?, content_hash=? WHERE generic_record_id=?",
        (json.dumps(data), f"changed-{sorted(fields.items())}", row["generic_record_id"]),
    )
    conn.commit()
    return str(data["contractor_id"])


def _website_status(conn, job: dict, external_id: str) -> str:
    return conn.execute(
        "SELECT observation.observation_status "
        "FROM organization_provider_observation AS observation "
        "JOIN organization_source_record AS link "
        "ON link.organization_id=observation.organization_id "
        "WHERE observation.job_id=? AND observation.provider='website' "
        "AND link.source_external_id=?",
        (job["job_id"], external_id),
    ).fetchone()[0]


def test_an_update_does_not_ask_again_when_only_a_field_no_provider_reads_changed(
    conn, monkeypatch
):
    """Any field moved `source_content_hash`, so a changed customer rating re-fetched a
    company's website: 872 such rows on his warehouse, 256 of them with anything a provider
    reads changed. Aged past the TTL, because inside it the old code held back too."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    changed = _change_source_row(conn, definition_id, membership_level="Changed")

    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider,
               run_mode=EnrichmentRunMode.UPDATE)

    assert job["progress_total"] == 1, "the changed row left the run"
    assert provider.asked == []
    assert _website_status(conn, job, changed) == "cached"


def test_an_update_asks_again_when_a_field_a_provider_reads_changed(conn, monkeypatch):
    """The other side of the test above, so it cannot pass by never asking."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    changed = _change_source_row(conn, definition_id, company_name="A new name")

    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)

    assert provider.asked == [changed]


@pytest.mark.parametrize(("days", "waiting"), [(89, True), (91, False)])
def test_a_failed_site_stays_out_of_the_run_until_its_wait_ends(
    conn, monkeypatch, days, waiting
):
    """Re-asked within days, 33 of 2,708 recovered and 0 of 745 that did not resolve did,
    while a site whose robots.txt said no was asked again on every run."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=days)

    monkeypatch.setattr(enrichment, "build_providers", lambda names: [_SiteProvider()])
    queued = enrichment.create_enrichment_job(
        conn, definition_id, run_mode=EnrichmentRunMode.UPDATE)

    assert queued["organizations"] == (0 if waiting else 4)
    assert queued["unchanged_skipped"] == (4 if waiting else 0)


def test_a_waiting_site_whose_row_changed_gets_no_request_and_its_clock_does_not_restart(
    conn, monkeypatch
):
    """A changed row brings it back into the run, and the wait still holds it. Recording
    that must not restart the wait, or a row that keeps changing is never asked again."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    changed = _change_source_row(conn, definition_id, membership_level="Changed")

    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider,
               run_mode=EnrichmentRunMode.UPDATE)

    assert provider.asked == []
    assert job["status"] == "completed", "a site waiting its turn is not a run's error"
    assert job["counters"]["provider_waits"] == 1
    assert _website_status(conn, job, changed) == "skipped"
    output = conn.execute(
        "SELECT json_extract(data_json, '$.freshness_status') FROM generic_record "
        "WHERE json_extract(data_json, '$.source_external_id')=?",
        (changed,),
    ).fetchone()[0]
    assert output == "provider_error", "the row says current over a site that failed"

    still = _SiteProvider()
    _run(conn, definition_id, monkeypatch, still, run_mode=EnrichmentRunMode.UPDATE)
    assert still.asked == [], "the next run asked a site that is still waiting"

    _age_observations(conn, days=91, status="failed")
    due = _SiteProvider()
    _run(conn, definition_id, monkeypatch, due, run_mode=EnrichmentRunMode.UPDATE)
    assert changed in due.asked, "recording the wait restarted its clock"


def test_the_wait_and_cache_counts_are_companies_even_when_a_record_is_retried(
    conn, monkeypatch
):
    """`counters` survives the rollback of a failed attempt, so a count written during the
    attempt counted the same company twice. `provider_errors` is held local for this."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    _change_source_row(conn, definition_id, membership_level="Changed")
    real = enrichment._write_output
    failures = {"left": 1}

    def fails_once(*args, **kwargs):
        if failures["left"]:
            failures["left"] -= 1
            raise RuntimeError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(enrichment, "_write_output", fails_once)

    waiting = _run(conn, definition_id, monkeypatch, _SiteProvider(),
                   run_mode=EnrichmentRunMode.UPDATE)

    assert waiting["counters"]["record_attempt_errors"] == 1
    assert waiting["counters"]["provider_waits"] == 1

    # And the answers on file, through the same two lines of the loop.
    monkeypatch.setattr(enrichment, "_write_output", real)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    _change_source_row(conn, definition_id, membership_level="Changed again")
    failures["left"] = 1
    monkeypatch.setattr(enrichment, "_write_output", fails_once)

    cached = _run(conn, definition_id, monkeypatch, _SiteProvider(),
                  run_mode=EnrichmentRunMode.UPDATE)

    assert cached["counters"]["record_attempt_errors"] == 1
    assert cached["counters"]["provider_cache_hits"] == 1


def test_a_failed_site_is_asked_at_once_when_what_it_is_asked_changed(conn, monkeypatch):
    """A corrected email or website is a different question, so no wait applies to it."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    changed = _change_source_row(conn, definition_id, company_name="A new name")

    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)

    assert provider.asked == [changed]


def test_a_site_that_failed_after_answering_waits_and_keeps_what_it_gave(
    conn, monkeypatch
):
    """Its last attempt is what counts, not an older answer. Facts are preserved."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    changed = _change_source_row(conn, definition_id, membership_level="Changed")

    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider,
               run_mode=EnrichmentRunMode.UPDATE)

    assert provider.asked == []
    assert _website_status(conn, job, changed) == "skipped"
    assert conn.execute(
        "SELECT count(*) FROM organization_fact AS fact "
        "JOIN organization_source_record AS link "
        "ON link.organization_id=fact.organization_id "
        "WHERE link.source_external_id=? AND fact.field_key='website_url' "
        "AND fact.provider='website' AND fact.valid_to IS NULL",
        (changed,),
    ).fetchone()[0] == 1


def test_a_complete_pass_still_asks_a_site_that_is_waiting(conn, monkeypatch):
    """The button that says "Recheck every active organization" is how he overrides it."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)

    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider)

    assert len(provider.asked) == 4


def test_an_open_circuit_or_a_system_error_is_not_a_site_failure(conn, monkeypatch):
    """Both say the provider failed, not the site. Three system errors open the circuit
    and the fourth company is recorded `failed` with no question asked, so holding either
    for 90 days would punish every company for one bad quarter hour."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _SystemFailureProvider())

    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)

    assert len(provider.asked) == 4


def _define(conn, providers=None) -> int:
    request = _request(conn)
    if providers:
        request = request.model_copy(update={"providers": providers})
    return enrichment.create_definition(conn, request)["enrichment_definition_id"]


def _statuses(conn, job, provider) -> dict[str, tuple[str, str | None]]:
    return {row[0]: (row[1], row[2]) for row in conn.execute(
        "SELECT link.source_external_id, o.observation_status, o.error "
        "FROM organization_provider_observation AS o "
        "JOIN organization_source_record AS link ON link.organization_id=o.organization_id "
        "WHERE o.job_id=? AND o.provider=?", (job["job_id"], provider))}


def _source_rows(conn, definition_id):
    return conn.execute(
        "SELECT generic_record_id, data_json FROM generic_record "
        "WHERE dataset_definition_id=(SELECT source_dataset_id FROM "
        "organization_enrichment_definition WHERE enrichment_definition_id=?) "
        "ORDER BY generic_record_id", (definition_id,)).fetchall()


def _change_all(conn, definition_id, **fields) -> list[str]:
    ids = []
    for row in _source_rows(conn, definition_id):
        data = {**json.loads(row["data_json"]), **fields}
        conn.execute(
            "UPDATE generic_record SET data_json=?, content_hash=? WHERE generic_record_id=?",
            (json.dumps(data), f"all-{sorted(fields.items())}", row["generic_record_id"]))
        ids.append(str(data["contractor_id"]))
    conn.commit()
    return ids


def _change_detail(conn, definition_id, **fields) -> str:
    row = conn.execute(
        "SELECT generic_record_id, data_json FROM generic_record "
        "WHERE dataset_definition_id=(SELECT detail_dataset_id FROM "
        "organization_enrichment_definition WHERE enrichment_definition_id=?) "
        "ORDER BY generic_record_id LIMIT 1", (definition_id,)).fetchone()
    data = {**json.loads(row["data_json"]), **fields}
    conn.execute(
        "UPDATE generic_record SET data_json=?, content_hash=? WHERE generic_record_id=?",
        (json.dumps(data), f"detail-{sorted(fields.items())}", row["generic_record_id"]))
    conn.commit()
    return str(data["contractor_id"])


def _set_observed(conn, stamp, *, status=None, provider="website"):
    conn.execute(
        "UPDATE organization_provider_observation SET observed_at=? "
        "WHERE provider=? AND observation_status=coalesce(?, observation_status)",
        (stamp, provider, status))
    conn.commit()


class _Named:
    def __init__(self, name, *, failing=False, ttl=7 * 86400, raises_once=False):
        self.name = name
        self.ttl_seconds = ttl
        self.failing = failing
        self.raises_once = raises_once
        self.asked: list[str] = []

    def run(self, identity):
        self.asked.append(identity.external_id)
        if self.raises_once:
            self.raises_once = False
            raise RuntimeError("provider blew up")
        if self.failing:
            return ProviderResult(self.name, error=f"{self.name} refused")
        field = "google_place_id" if self.name == "google_places" else "website_url"
        return ProviderResult(self.name, (FieldFact(
            field, f"{self.name}-{identity.external_id}", self.name,
            source_url=f"https://{identity.external_id}.example",
            confidence=0.96, verification_status="verified"),))


def _run_both(conn, definition_id, monkeypatch, providers, run_mode):
    monkeypatch.setattr(enrichment, "build_providers", lambda names: list(providers))
    queued = enrichment.create_enrichment_job(conn, definition_id, run_mode=run_mode)
    return queued, enrichment.run_enrichment_job_once(conn, queued["job_ref"])


def test_exactly_at_the_cutoff_still_waits_in_both_arms_and_a_second_older_does_not(
    conn, monkeypatch
):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    cutoff, older = "2026-08-04T00:00:00Z", "2026-08-03T23:59:59Z"
    _set_observed(conn, cutoff)
    real = enrichment._stamp_ago
    monkeypatch.setattr(
        enrichment, "_stamp_ago",
        lambda s: cutoff if s == enrichment._FAILED_SITE_WAIT_SECONDS else real(s))
    held = enrichment.create_enrichment_job(conn, definition_id, run_mode=EnrichmentRunMode.UPDATE)
    assert held["organizations"] == 0, "the run filter let a site through at the cutoff"
    enrichment.run_enrichment_job_once(conn, held["job_ref"])

    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == [], "the run asked a site exactly at the cutoff"
    assert _website_status(conn, job, changed) == "skipped"

    _set_observed(conn, older, status="failed")
    due = _SiteProvider()
    _run(conn, definition_id, monkeypatch, due, run_mode=EnrichmentRunMode.UPDATE)
    assert changed in due.asked


def test_two_providers_the_failed_one_waits_and_the_answered_one_stands(conn, monkeypatch):
    monkeypatch.setenv("SCRAPEX_GOOGLE_PLACES_API_KEY", "x")
    definition_id = _define(conn, ["google_places", "website"])
    google, site = _Named("google_places", failing=True, ttl=30 * 86400), _Named("website")
    _run_both(conn, definition_id, monkeypatch, [google, site], EnrichmentRunMode.COMPLETE)
    assert len(google.asked) == len(site.asked) == 4

    google, site = _Named("google_places", ttl=30 * 86400), _Named("website")
    queued, _ = _run_both(conn, definition_id, monkeypatch, [google, site], EnrichmentRunMode.UPDATE)
    assert queued["organizations"] == 0, "a young failure of one provider holds the row out"

    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    google, site = _Named("google_places", ttl=30 * 86400), _Named("website")
    _, job = _run_both(conn, definition_id, monkeypatch, [google, site], EnrichmentRunMode.UPDATE)
    assert google.asked == [] and site.asked == []
    assert _statuses(conn, job, "google_places")[changed][0] == "skipped"
    assert _statuses(conn, job, "website")[changed][0] == "cached"
    assert job["counters"]["provider_waits"] == 1
    assert job["counters"]["provider_cache_hits"] == 1
    assert conn.execute(
        "SELECT json_extract(data_json, '$.freshness_status') FROM generic_record "
        "WHERE json_extract(data_json, '$.source_external_id')=?", (changed,)
    ).fetchone()[0] == "provider_error"

    stamp = "2020-01-01T00:00:00Z"
    _set_observed(conn, stamp, status="failed", provider="google_places")
    google, site = _Named("google_places", ttl=30 * 86400), _Named("website")
    queued, _ = _run_both(conn, definition_id, monkeypatch, [google, site], EnrichmentRunMode.UPDATE)
    assert queued["organizations"] == 4
    assert len(google.asked) == 4, "the provider that waited out its time is asked"
    assert site.asked == [], "the provider that answered is not"


def test_retrying_a_record_keeps_the_failure_a_first_provider_recorded(conn, monkeypatch):
    """Provider A fails and is committed by the commit before provider B is asked. B raises,
    so the record retries, and the retry must not turn A's failure into a wait."""
    monkeypatch.setenv("SCRAPEX_GOOGLE_PLACES_API_KEY", "x")
    definition_id = _define(conn, ["google_places", "website"])
    _run_both(conn, definition_id, monkeypatch,
              [_Named("google_places", ttl=30 * 86400), _Named("website")], EnrichmentRunMode.COMPLETE)
    changed = _change_source_row(conn, definition_id, company_name="A new name")

    google = _Named("google_places", failing=True, ttl=30 * 86400)
    site = _Named("website", raises_once=True)
    _, job = _run_both(conn, definition_id, monkeypatch, [google, site], EnrichmentRunMode.UPDATE)

    assert job["counters"]["record_attempt_errors"] == 1
    status, error = _statuses(conn, job, "google_places")[changed]
    assert (status, error) == ("failed", "google_places refused"), (status, error)

    again = _Named("google_places", ttl=30 * 86400)
    _, _next = _run_both(conn, definition_id, monkeypatch, [again, _Named("website")], EnrichmentRunMode.UPDATE)
    assert again.asked == [], "the site that failed was asked again at once"


def _control_after_first_output(conn, monkeypatch, job_ref, control):
    real = enrichment._write_output
    seen = {"n": 0}

    def wrapped(*args, **kwargs):
        seen["n"] += 1
        if seen["n"] == 1:
            conn.execute("UPDATE crawl_job SET control=? WHERE job_ref=?", (control, job_ref))
        return real(*args, **kwargs)

    monkeypatch.setattr(enrichment, "_write_output", wrapped)
    return real


def test_a_paused_and_resumed_job_counts_each_wait_once(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    ids = _change_all(conn, definition_id, membership_level="Changed")
    provider = _SiteProvider()
    monkeypatch.setattr(enrichment, "build_providers", lambda names: [provider])
    queued = enrichment.create_enrichment_job(conn, definition_id, run_mode=EnrichmentRunMode.UPDATE)
    real = _control_after_first_output(conn, monkeypatch, queued["job_ref"], "pause")

    paused = enrichment.run_enrichment_job_once(conn, queued["job_ref"])
    assert paused["status"] == "paused"
    assert paused["counters"]["provider_waits"] == 1

    monkeypatch.setattr(enrichment, "_write_output", real)
    done = enrichment.run_enrichment_job_once(conn, queued["job_ref"])
    assert done["status"] == "completed"
    assert done["counters"]["provider_waits"] == 4
    assert provider.asked == []
    assert {_website_status(conn, done, i) for i in ids} == {"skipped"}


def test_a_job_cancelled_while_sites_wait_restarts_no_clock(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    _change_all(conn, definition_id, membership_level="Changed")
    provider = _SiteProvider()
    monkeypatch.setattr(enrichment, "build_providers", lambda names: [provider])
    queued = enrichment.create_enrichment_job(conn, definition_id, run_mode=EnrichmentRunMode.UPDATE)
    real = _control_after_first_output(conn, monkeypatch, queued["job_ref"], "cancel")
    cancelled = enrichment.run_enrichment_job_once(conn, queued["job_ref"])
    assert cancelled["status"] == "cancelled"
    monkeypatch.setattr(enrichment, "_write_output", real)

    after = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, after, run_mode=EnrichmentRunMode.UPDATE)
    assert job["progress_total"] == 4
    assert after.asked == []
    assert job["counters"]["provider_waits"] == 4

    _age_observations(conn, days=91, status="failed")
    due = _SiteProvider()
    _run(conn, definition_id, monkeypatch, due, run_mode=EnrichmentRunMode.UPDATE)
    assert len(due.asked) == 4


def test_a_skipped_older_than_the_wait_neither_holds_nor_drops_the_row(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    _run(conn, definition_id, monkeypatch, _SiteProvider(), run_mode=EnrichmentRunMode.UPDATE)
    _age_observations(conn, days=100, status="failed")
    _age_observations(conn, days=95, status="skipped")

    due = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, due, run_mode=EnrichmentRunMode.UPDATE)
    assert changed in due.asked
    assert _website_status(conn, job, changed) == "completed"


@pytest.mark.parametrize(("field", "asked"), [("organization_email", True), ("not_mapped", False)])
def test_a_detail_row_alone_changing(conn, monkeypatch, field, asked):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    changed = _change_detail(conn, definition_id, **{field: "info@changed.example"})
    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert job["progress_total"] == 1
    assert provider.asked == ([changed] if asked else [])
    assert _website_status(conn, job, changed) == ("completed" if asked else "cached")


@pytest.mark.parametrize(("field", "asked"), [("organization_email", True), ("not_mapped", False)])
def test_a_detail_row_alone_changing_on_a_waiting_site(conn, monkeypatch, field, asked):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    changed = _change_detail(conn, definition_id, **{field: "info@changed.example"})
    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == ([changed] if asked else [])
    assert _website_status(conn, job, changed) == ("completed" if asked else "skipped")


def test_a_waiting_company_whose_record_fails_three_times_asks_nothing(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    real = enrichment._write_output

    def always(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(enrichment, "_write_output", always)
    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == []
    assert job["counters"]["record_attempt_errors"] == 3
    assert job["counters"]["errors"] == 1
    assert job["counters"].get("provider_waits", 0) == 0
    assert job["status"] == "completed_with_errors"

    monkeypatch.setattr(enrichment, "_write_output", real)
    again = _SiteProvider()
    next_job = _run(conn, definition_id, monkeypatch, again, run_mode=EnrichmentRunMode.UPDATE)
    assert again.asked == []
    assert next_job["counters"]["provider_waits"] == 1
    assert _website_status(conn, next_job, changed) == "skipped"


def test_a_first_ask_whose_record_fails_is_asked_again_and_still_waits_after(conn, monkeypatch):
    """One provider: the failure is rolled back with the attempt, so the retry really asks."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    changed = _change_source_row(conn, definition_id, company_name="A new name")
    real = enrichment._write_output
    left = {"n": 1}

    def once(*args, **kwargs):
        if left["n"]:
            left["n"] -= 1
            raise RuntimeError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(enrichment, "_write_output", once)
    provider = _SiteProvider(failing=True)
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == [changed, changed]
    assert _website_status(conn, job, changed) == "failed"

    monkeypatch.setattr(enrichment, "_write_output", real)
    again = _SiteProvider()
    queued = enrichment.create_enrichment_job
    monkeypatch.setattr(enrichment, "build_providers", lambda names: [again])
    q = queued(conn, definition_id, run_mode=EnrichmentRunMode.UPDATE)
    enrichment.run_enrichment_job_once(conn, q["job_ref"])
    assert again.asked == []


def test_an_open_circuit_does_not_hide_an_answer_on_file(conn, monkeypatch):
    """A Complete pass past the TTL hits a bad provider: three system errors, then the circuit.
    Every company holds an answer under this input. The rule: not asked again, at any age."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    _run(conn, definition_id, monkeypatch, _SystemFailureProvider())
    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == []


def test_an_open_circuit_does_not_end_a_wait(conn, monkeypatch):
    """The same with a site that failed 10 days ago: three companies keep waiting through a
    system error, and the fourth is asked only because the circuit reached it first."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    _run(conn, definition_id, monkeypatch, _SystemFailureProvider())
    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == []


def test_a_system_error_does_not_hide_an_answer_or_end_a_wait(conn, monkeypatch):
    """The sibling of the two above. One provider run, three companies only, no circuit."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    monkeypatch.setattr(enrichment, "_PROVIDER_CIRCUIT_LIMIT", 100)
    _run(conn, definition_id, monkeypatch, _SystemFailureProvider())
    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert job["progress_total"] == 4
    assert provider.asked == []


def test_three_updates_in_a_row_stay_cached(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    changed = _change_source_row(conn, definition_id, membership_level="First")
    _run(conn, definition_id, monkeypatch, _SiteProvider(), run_mode=EnrichmentRunMode.UPDATE)
    _change_source_row(conn, definition_id, membership_level="Second")
    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == []
    assert _website_status(conn, job, changed) == "cached"
    assert job["counters"]["provider_cache_hits"] == 1


def test_a_not_found_answer_is_not_asked_again(conn, monkeypatch):
    definition_id = _define(conn)

    class _Nothing(_SiteProvider):
        def run(self, identity):
            self.asked.append(identity.external_id)
            return ProviderResult(self.name)

    _run(conn, definition_id, monkeypatch, _Nothing())
    _age_observations(conn, days=30)
    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == []
    assert _website_status(conn, job, changed) == "cached"


@pytest.mark.parametrize("failing", [False, True])
def test_a_new_provider_version_is_asked_whatever_the_old_one_said(conn, monkeypatch, failing):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=failing))
    _age_observations(conn, days=10)

    class _Newer(_SiteProvider):
        version = "a-newer-version"

    monkeypatch.setattr(enrichment, "provider_versions", lambda names: {"website": "a-newer-version"})
    provider = _Newer()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert job["status"] == "completed", job["error_summary"]
    assert len(provider.asked) == 4


def test_another_company_with_the_same_identity_does_not_lend_its_answer(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    rows = _source_rows(conn, definition_id)
    donor = json.loads(rows[-1]["data_json"])
    target = rows[-2]
    target_id = json.loads(target["data_json"])["contractor_id"]
    conn.execute(
        "UPDATE generic_record SET data_json=?, content_hash='twin' WHERE generic_record_id=?",
        (json.dumps({**donor, "contractor_id": target_id}), target["generic_record_id"]))
    conn.commit()
    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == [str(target_id)]


@pytest.mark.parametrize(("days", "asked"), [(89, False), (91, True)])
def test_the_wait_holds_inside_a_run_to_the_same_day_as_the_filter(
    conn, monkeypatch, days, asked
):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=days)
    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert (changed in provider.asked) is asked


def test_a_provider_with_no_ttl_is_always_asked(conn, monkeypatch):
    definition_id = _define(conn)

    class _NoTtl(_SiteProvider):
        ttl_seconds = 0

    _run(conn, definition_id, monkeypatch, _NoTtl())
    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    provider = _NoTtl()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == [changed]


def test_a_complete_pass_inside_the_ttl_asks_a_failure_and_caches_an_answer(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider)
    assert len(provider.asked) == 4
    again = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, again)
    assert again.asked == []
    assert job["counters"]["provider_cache_hits"] == 4


def test_cached_keeps_the_answers_facts(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    changed = _change_source_row(conn, definition_id, membership_level="Changed")
    _run(conn, definition_id, monkeypatch, _SiteProvider(), run_mode=EnrichmentRunMode.UPDATE)
    assert conn.execute(
        "SELECT count(*) FROM organization_fact AS fact "
        "JOIN organization_source_record AS link "
        "ON link.organization_id=fact.organization_id "
        "WHERE link.source_external_id=? AND fact.field_key='website_url' "
        "AND fact.provider='website' AND fact.valid_to IS NULL",
        (changed,),
    ).fetchone()[0] == 1


def test_the_changed_row_reaches_the_output_when_its_answer_is_on_file(conn, monkeypatch):
    """`profile_url` is in no provider hash; the output's evidence_urls reads it."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    mapping = _request(conn).field_mapping
    scope_key = mapping["profile_url"].split(":", 1)
    field = scope_key[-1]
    new_url = "https://muqawil.org/en/contractors/a-new-profile"
    changed = _change_source_row(conn, definition_id, **{field: new_url})
    provider = _SiteProvider()
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)
    assert provider.asked == []
    urls = conn.execute(
        "SELECT json_extract(data_json, '$.evidence_urls') FROM generic_record "
        "WHERE json_extract(data_json, '$.source_external_id')=?", (changed,)
    ).fetchone()[0]
    assert new_url in urls


def test_the_helpers_move_what_the_tests_say(conn, monkeypatch):
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    first_hash = conn.execute(
        "SELECT o.input_hash, link.source_external_id "
        "FROM organization_provider_observation AS o "
        "JOIN organization_source_record AS link ON link.organization_id=o.organization_id "
        "WHERE o.provider='website' ORDER BY o.observation_id LIMIT 1").fetchone()
    changed = _change_source_row(conn, definition_id, membership_level="X")
    assert changed == first_hash["source_external_id"]
    _run(conn, definition_id, monkeypatch, _SiteProvider(), run_mode=EnrichmentRunMode.UPDATE)
    last = conn.execute(
        "SELECT input_hash FROM organization_provider_observation WHERE provider='website' "
        "ORDER BY observation_id DESC LIMIT 1").fetchone()[0]
    assert last == first_hash["input_hash"], "membership_level moved the provider's input"
    _change_source_row(conn, definition_id, company_name="Other")
    _run(conn, definition_id, monkeypatch, _SiteProvider(), run_mode=EnrichmentRunMode.UPDATE)
    last = conn.execute(
        "SELECT input_hash FROM organization_provider_observation WHERE provider='website' "
        "ORDER BY observation_id DESC LIMIT 1").fetchone()[0]
    assert last != first_hash["input_hash"], "company_name did not move the provider's input"
    assert conn.execute(
        "SELECT count(DISTINCT observed_at) FROM organization_provider_observation "
        "WHERE provider='website'").fetchone()[0] >= 1


def test_a_site_that_answered_failed_and_waited_can_answer_again(conn, monkeypatch):
    """The only way back from the wait. Same source row, so the same snapshot, and the same
    facts, so the row's content returns to what it was before the failure."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=91)

    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)

    assert job["counters"].get("record_attempt_errors", 0) == 0, job["error_summary"]
    assert len(provider.asked) == 4
    assert job["status"] == "completed"


def test_a_system_error_over_an_answer_on_file_reads_current_again(conn, monkeypatch):
    """What "system_error does not wait" comes to when the company held an answer."""
    definition_id = _define(conn)
    monkeypatch.setattr(enrichment, "_PROVIDER_CIRCUIT_LIMIT", 100)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    _run(conn, definition_id, monkeypatch, _SystemFailureProvider())

    provider = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)

    assert provider.asked == []
    assert job["counters"].get("record_attempt_errors", 0) == 0, job["error_summary"]
    assert job["status"] == "completed"


def _first_company_name(conn, definition_id) -> str:
    return json.loads(_source_rows(conn, definition_id)[0]["data_json"])["company_name"]


class _Answers(_SiteProvider):
    """Answers with a fact that says which input it answered, so a stale one can be seen."""

    def __init__(self, marker: str):
        super().__init__()
        self.marker = marker

    def run(self, identity):
        self.asked.append(identity.external_id)
        url = f"https://{self.marker}.example"
        return ProviderResult(self.name, (FieldFact(
            "website_url", url, self.name, source_url=url, confidence=0.96,
            verification_status="verified",
        ),))


def test_an_input_that_changes_back_is_asked_again_and_the_row_follows(conn, monkeypatch):
    """Answered under one input, then another, then back. What the provider reads has changed,
    and the facts on the row are the second input's. Main's TTL corrected this at the next
    Update; reading any past answer to this hash left it wrong for good."""
    definition_id = _define(conn)
    first = _first_company_name(conn, definition_id)
    _run(conn, definition_id, monkeypatch, _Answers("first-input"))
    changed = _change_source_row(conn, definition_id, company_name="A second name")
    _run(conn, definition_id, monkeypatch, _Answers("second-input"),
         run_mode=EnrichmentRunMode.UPDATE)
    _age_observations(conn, days=400)
    _change_source_row(conn, definition_id, company_name=first)

    provider = _Answers("first-input")
    _run(conn, definition_id, monkeypatch, provider, run_mode=EnrichmentRunMode.UPDATE)

    assert provider.asked == [changed]
    assert conn.execute(
        "SELECT json_extract(data_json, '$.website_url') FROM generic_record "
        "WHERE json_extract(data_json, '$.source_external_id')=?", (changed,)
    ).fetchone()[0] == "https://first-input.example"


def test_a_failure_under_an_old_input_does_not_hold_a_company_that_answered_since(
    conn, monkeypatch
):
    """Its last attempt is the answer, so the older failure under that input is history."""
    definition_id = _define(conn)
    first = _first_company_name(conn, definition_id)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    changed = _change_source_row(conn, definition_id, company_name="Another name")
    other = _SiteProvider()
    _run(conn, definition_id, monkeypatch, other, run_mode=EnrichmentRunMode.UPDATE)
    assert other.asked == [changed]

    _change_source_row(conn, definition_id, company_name=first)
    back = _SiteProvider()
    job = _run(conn, definition_id, monkeypatch, back, run_mode=EnrichmentRunMode.UPDATE)

    assert back.asked == [changed]
    assert _website_status(conn, job, changed) == "completed"


def test_an_email_that_vanishes_for_one_crawl_is_asked_when_it_returns(conn, monkeypatch):
    """The detail row maps the email, so a crawl that misses it reads as no site at all. The
    provider answers `not_found` and the facts expire, so the return must ask again."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider())
    _age_observations(conn, days=30)
    email = json.loads(conn.execute(
        "SELECT data_json FROM generic_record WHERE dataset_definition_id=(SELECT "
        "detail_dataset_id FROM organization_enrichment_definition WHERE "
        "enrichment_definition_id=?) ORDER BY generic_record_id LIMIT 1", (definition_id,)
    ).fetchone()[0])["organization_email"]
    changed = _change_detail(conn, definition_id, organization_email="")
    gone = _SiteProvider()
    _run(conn, definition_id, monkeypatch, gone, run_mode=EnrichmentRunMode.UPDATE)
    assert gone.asked == [changed]

    _change_detail(conn, definition_id, organization_email=email)
    back = _SiteProvider()
    _run(conn, definition_id, monkeypatch, back, run_mode=EnrichmentRunMode.UPDATE)

    assert back.asked == [changed]


def test_a_failed_site_reads_provider_error_on_its_row(conn, monkeypatch):
    """The run that failed, not only the later one that recorded the wait."""
    definition_id = _define(conn)

    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))

    assert {row[0] for row in conn.execute(
        "SELECT json_extract(data_json, '$.freshness_status') FROM generic_record "
        "WHERE json_extract(data_json, '$.source_external_id') IS NOT NULL"
    )} == {"provider_error"}


def _log_of(conn, job_id: int) -> list[str]:
    return [row[0] for row in conn.execute(
        "SELECT message FROM job_log_entry WHERE job_id=? ORDER BY job_log_id", (job_id,))]


def test_a_run_says_how_many_it_left_out_and_how_many_sites_wait(conn, monkeypatch):
    """The panel has no metric for this yet, so the job's log is where he can read it. A run
    that left 1,993 sites unasked read `completed`, with Provider errors 0 and no other word."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=10)
    _change_source_row(conn, definition_id, membership_level="Changed")

    job = _run(conn, definition_id, monkeypatch, _SiteProvider(),
               run_mode=EnrichmentRunMode.UPDATE)

    log = _log_of(conn, job["job_id"])
    assert any(line.startswith("3 of 4 organizations left out:") for line in log), log
    assert any(line.startswith("1 site not asked:") and "90 days" in line for line in log), log


def test_an_update_that_leaves_nobody_out_does_not_say_it_did(conn, monkeypatch):
    """A baseline exists and every site has waited out its time, so all of them are in."""
    definition_id = _define(conn)
    _run(conn, definition_id, monkeypatch, _SiteProvider(failing=True))
    _age_observations(conn, days=91)

    job = _run(conn, definition_id, monkeypatch, _SiteProvider(),
               run_mode=EnrichmentRunMode.UPDATE)

    assert job["progress_total"] == 4
    assert not [line for line in _log_of(conn, job["job_id"]) if "left out" in line]


def test_a_retried_record_keeps_the_answer_its_first_provider_gave(conn, monkeypatch):
    """The first provider's answer is durable through the commit before the second, so a
    retry finds it fresh and records it as `cached`, over the `completed`. That row is then
    the only answer on file, so it has to count as one or the next Update asks again."""
    monkeypatch.setenv("SCRAPEX_GOOGLE_PLACES_API_KEY", "x")
    definition_id = _define(conn, ["google_places", "website"])
    changed = _change_source_row(conn, definition_id, membership_level="First")
    _, job = _run_both(
        conn, definition_id, monkeypatch,
        [_Named("google_places", ttl=30 * 86400), _Named("website", raises_once=True)],
        EnrichmentRunMode.COMPLETE,
    )
    assert job["counters"]["record_attempt_errors"] == 1
    assert _statuses(conn, job, "google_places")[changed][0] == "cached"

    _change_source_row(conn, definition_id, membership_level="Second")
    again = _Named("google_places", ttl=30 * 86400)
    _run_both(conn, definition_id, monkeypatch, [again, _Named("website")],
              EnrichmentRunMode.UPDATE)

    assert again.asked == []


def test_a_run_with_nothing_to_say_about_waiting_says_nothing(conn, monkeypatch):
    """The other side: a Complete pass leaves nobody out, and nothing waited."""
    definition_id = _define(conn)

    job = _run(conn, definition_id, monkeypatch, _SiteProvider())

    log = _log_of(conn, job["job_id"])
    assert not [line for line in log if "left out" in line or "not asked" in line], log


def test_duplicate_detail_join_keys_are_refused_instead_of_last_row_winning(conn):
    detail_id = conn.execute(
        "SELECT dataset_definition_id FROM dataset_definition "
        "WHERE dataset_key = 'contractor_profiles'"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO generic_record "
        "(dataset_definition_id, record_key, schema_version_id, data_json, "
        "source_snapshot_id, source_locator, content_hash) "
        "SELECT dataset_definition_id, record_key || '-duplicate', schema_version_id, "
        "data_json, source_snapshot_id, source_locator || '#duplicate', content_hash "
        "FROM generic_record WHERE dataset_definition_id = ? LIMIT 1",
        (detail_id,),
    )
    with pytest.raises(
        enrichment.EnrichmentError, match="detail join key is not unique"
    ):
        enrichment.create_definition(conn, _request(conn))


def test_snapshot_items_are_processed_in_bounded_pages(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    monkeypatch.setattr(enrichment, "_SOURCE_BATCH_SIZE", 2)
    statements = []
    conn.set_trace_callback(statements.append)
    try:
        completed = _run(
            conn, definition["enrichment_definition_id"], monkeypatch, _FakeWebsite()
        )
    finally:
        conn.set_trace_callback(None)

    assert completed["progress_done"] == 4
    assert any(
        "FROM organization_enrichment_run_item" in statement
        and "LIMIT 2" in statement
        for statement in statements
    )


def test_the_extension_api_creates_and_queues_the_same_definition(registry, tmp_path):
    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    client = TestClient(create_app(databases=registry, manifest_path=manifest))

    proposal = client.get("/api/enrichment/sources/contractors")
    assert proposal.status_code == 200
    created = client.post(
        "/api/enrichment/definitions", json=proposal.json()["proposal"]
    )
    assert created.status_code == 201
    definition_id = created.json()["enrichment_definition_id"]
    queued = client.post(f"/api/enrichment/definitions/{definition_id}/runs", json={})
    assert queued.status_code == 202
    assert queued.json()["mode"] == "update"
    assert queued.json()["source_organizations"] == 4
    job = client.get(f"/api/jobs/{queued.json()['job_ref']}").json()
    assert job["job_kind"] == "organization_enrichment"
    assert job["progress"]["unit"] == "organizations"
    refreshed = client.get("/api/enrichment/sources/contractors").json()
    assert refreshed["definition"]["latest_job"] == {
        "job_ref": queued.json()["job_ref"], "status": "queued",
    }
    duplicate = client.post(
        f"/api/enrichment/definitions/{definition_id}/runs", json={}
    )
    assert duplicate.status_code == 400
    invalid = client.post(
        f"/api/enrichment/definitions/{definition_id}/runs", json={"mode": "all"}
    )
    assert invalid.status_code == 422
    diagnostics = client.get(
        f"/api/enrichment/definitions/{definition_id}/diagnostics"
    )
    assert diagnostics.status_code == 200
    assert diagnostics.json()["compliance"] == {
        "google_storage_mode": "place_id_only",
        "legacy_durable_google_fact_count": 0,
        "legacy_google_output_row_count": 0,
        "legacy_google_output_revision_count": 0,
        "requires_owner_cleanup": False,
    }


def test_the_background_runner_dispatches_the_enrichment_job(registry, monkeypatch):
    # This test proves JobRunner dispatch, not whether a live website answers
    # during the suite. Keep the provider deterministic and network-free.
    monkeypatch.setattr(
        enrichment, "build_providers", lambda names: [_FakeWebsite()]
    )
    conn = registry.engine.connect()
    try:
        definition = enrichment.create_definition(conn, _request(conn))
        queued = enrichment.create_enrichment_job(
            conn, definition["enrichment_definition_id"]
        )
    finally:
        conn.close()

    path = str(registry.engine.path)
    runner = JobRunner(path, lambda: None, path_provider=lambda: path)
    runner._start_job(queued["job_ref"], None)
    deadline = time.monotonic() + 8
    while runner._running[queued["job_ref"]].is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    runner._running[queued["job_ref"]].join(timeout=1)

    check = registry.engine.connect()
    try:
        completed = get_job(check, queued["job_ref"])
    finally:
        check.close()
    assert completed["status"] == "completed", completed["error_summary"]
    assert completed["progress_done"] == 4


def _identity(**changes):
    from scrapex.enrichment.models import OrganizationIdentity

    values = {
        "organization_id": "org_1", "external_id": "1", "source_record_id": 1,
        "source_snapshot_id": 1, "source_url": "https://source.example/1",
        "company_name": "Example Builders", "email": "info@example.com",
    }
    values.update(changes)
    return OrganizationIdentity(**values)


def test_website_provider_extracts_only_after_the_published_name_matches():
    root = """<html><head><title>Example Builders</title>
      <meta name='description' content='Infrastructure and bridge construction'>
      <script type='application/ld+json'>{"@type":"Organization",
        "name":"Example Builders","serviceType":["Infrastructure","Bridges"]}</script>
      </head><body><h1>Example Builders</h1><a href='/careers'>Careers</a></body></html>"""
    careers = """<html><body>Certified ISO 9001 and ISO 45001.
      <a href='mailto:hr@example.com'>Recruitment</a>
      <a href='tel:+966112223333'>Call</a></body></html>"""

    def fetch(url):
        return FetchedPage(url, careers if url.endswith("/careers") else root)

    result = WebsiteProvider(fetch).run(_identity())
    facts = {fact.field_key: fact.value for fact in result.facts}
    assert facts["website_match_status"] == "verified"
    assert facts["iso_certifications"] == ["ISO 45001", "ISO 9001"]
    assert facts["core_specialties"] == ["Infrastructure", "Bridges"]
    assert facts["careers_contact"] == "hr@example.com"
    assert facts["verified_phone_secondary"] == "+966112223333"

    mismatch = WebsiteProvider(lambda url: FetchedPage(
        url, "<html><head><title>Unrelated Bakery</title></head><body>ISO 9001"
             "<a href='mailto:info@example.com'>Email</a>"
             "<a href='https://linkedin.com/company/example-builders'>LinkedIn</a>"
             "</body></html>"
    )).run(_identity())
    mismatch_facts = {fact.field_key: fact.value for fact in mismatch.facts}
    assert mismatch_facts["website_match_status"] == "manual_review"
    assert "iso_certifications" not in mismatch_facts
    assert "contact_emails" not in mismatch_facts
    assert "linkedin_company_url" not in mismatch_facts

    mention_only = WebsiteProvider(lambda url: FetchedPage(
        url, "<html><head><title>Example Builders</title></head>"
             "<body>Our consultants can explain ISO 9001 to customers.</body></html>"
    )).run(_identity())
    mention_facts = {fact.field_key: fact.value for fact in mention_only.facts}
    assert "iso_certifications" not in mention_facts

    negated = WebsiteProvider(lambda url: FetchedPage(
        url, "<html><head><title>Example Builders</title></head>"
             "<body>We are not certified to ISO 9001.</body></html>"
    )).run(_identity())
    negated_facts = {fact.field_key: fact.value for fact in negated.facts}
    assert "iso_certifications" not in negated_facts


def test_website_provider_uses_official_contact_and_linkedin_links_as_evidence():
    root = """<html><head><title>Example Builders</title></head><body>
      <a href='/about-company'>About the company</a>
      <a href='/contact-us'>Contact us</a>
      <a href='https://www.linkedin.com/company/example-builders/about/?trk=site'>LinkedIn</a>
      <a href='https://linkedin.com/in/not-the-company'>Founder</a>
      <a href='https://linkedin.com.evil.example/company/example-builders'>Fake</a>
      </body></html>"""
    contact = """<html><head><title>Contact Example Builders</title></head><body>
      <a href='mailto:INFO@EXAMPLE.COM?subject=Hello'>Email</a>
      <a href='mailto:hr@example.com'>Careers</a>
      <a href='mailto:media@outside-agency.com'>External media agency</a>
      <a href='tel:+966 11 222 3333'>Main phone</a>
      <a href='tel:+966112224444'>Second phone</a>
      <a href='https://wa.me/966501112233?text=Hello'>WhatsApp</a>
      </body></html>"""

    def fetch(url):
        return FetchedPage(url, contact if url.endswith("/contact-us") else root)

    result = WebsiteProvider(fetch).run(
        _identity(phone="+966 11 222 3333")
    )
    facts = {fact.field_key: fact for fact in result.facts}

    assert facts["contact_page_url"].value == "https://example.com/contact-us"
    assert facts["contact_emails"].value == ["info@example.com", "hr@example.com"]
    assert facts["contact_phones"].value == ["+966 11 222 3333", "+966112224444"]
    assert facts["verified_phone_secondary"].value == "+966112224444"
    assert facts["whatsapp_url"].value == "https://wa.me/966501112233"
    assert facts["linkedin_company_url"].value \
        == "https://www.linkedin.com/company/example-builders/"
    assert facts["linkedin_match_status"].value == "verified"
    assert facts["linkedin_match_score"].value == facts["website_match_score"].value
    assert facts["linkedin_company_url"].provider == "website"
    assert facts["linkedin_company_url"].evidence == {
        "relationship": "official_website_outbound_link",
        "linkedin_page_fetched": False,
    }


def test_multiple_official_linkedin_company_links_require_manual_review():
    root = """<html><head><title>Example Builders</title></head><body>
      <a href='https://linkedin.com/company/example-builders'>LinkedIn</a>
      <a href='https://linkedin.com/company/example-holdings'>Holding company</a>
      </body></html>"""

    result = WebsiteProvider(lambda url: FetchedPage(url, root)).run(_identity())
    facts = {fact.field_key: fact for fact in result.facts}

    assert "linkedin_company_url" not in facts
    assert facts["linkedin_match_status"].value == "manual_review"
    assert facts["linkedin_match_status"].evidence["candidates"] == [
        "https://www.linkedin.com/company/example-builders/",
        "https://www.linkedin.com/company/example-holdings/",
    ]


def test_website_accepts_an_exact_source_email_even_when_its_domain_is_generic():
    root = """<html><head><title>Example Builders</title></head><body>
      <a href='mailto:owner@gmail.com'>Source-confirmed email</a>
      <a href='mailto:media@outside-agency.com'>External media agency</a>
      </body></html>"""

    result = WebsiteProvider(lambda url: FetchedPage(url, root)).run(
        _identity(website="https://example.com", email="owner@gmail.com")
    )
    facts = {fact.field_key: fact for fact in result.facts}

    assert facts["contact_emails"].value == ["owner@gmail.com"]


def test_contact_page_is_not_starved_by_many_careers_links():
    html = "<html><body>" + "".join(
        f"<a href='/careers/{index}'>Careers {index}</a>" for index in range(6)
    ) + "<a href='/contact'>Contact</a></body></html>"

    links = website_provider._useful_links(
        website_provider.BeautifulSoup(html, "lxml"), "https://example.com"
    )

    assert links[0] == "https://example.com/contact"
    assert "https://example.com/contact" in links[:4]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://linkedin.com/company/acme", "https://www.linkedin.com/company/acme/"),
        ("http://sa.linkedin.com/company/123/about", "https://www.linkedin.com/company/123/"),
        ("https://linkedin.com/in/person", ""),
        ("https://linkedin.com/shareArticle?url=x", ""),
        ("https://linkedin.com.evil.example/company/acme", ""),
        ("javascript:alert(1)", ""),
    ],
)
def test_linkedin_company_links_are_canonical_and_fail_closed(value, expected):
    assert website_provider._linkedin_company_url(value) == expected


def test_website_provider_deduplicates_specialties_across_discovery_pages():
    root = """<html><head><title>Example Builders</title>
      <script type='application/ld+json'>{"@type":"Organization",
        "name":"Example Builders","serviceType":["Bridges","Roads"]}</script>
      </head><body><a href='/about'>About</a></body></html>"""
    about = """<html><head><title>About Example Builders</title>
      <script type='application/ld+json'>{"@type":"Organization",
        "name":"Example Builders","serviceType":["Bridges","Roads"]}</script>
      </head></html>"""

    result = WebsiteProvider(
        lambda url: FetchedPage(url, about if url.endswith("/about") else root)
    ).run(_identity())
    facts = {fact.field_key: fact.value for fact in result.facts}

    assert facts["core_specialties"] == ["Bridges", "Roads"]


def test_website_peer_verification_fails_closed_for_rebinding_or_missing_peer():
    class Stream:
        def __init__(self, address):
            self.address = address

        def get_extra_info(self, name):
            return self.address if name == "server_addr" else None

    public = httpx.Response(
        200, extensions={"network_stream": Stream(("8.8.8.8", 443))}
    )
    private = httpx.Response(
        200, extensions={"network_stream": Stream(("127.0.0.1", 443))}
    )

    assert website_provider._public_peer(public) is True
    assert website_provider._public_peer(private) is False
    assert website_provider._public_peer(httpx.Response(200)) is False


def test_website_request_connects_to_the_address_that_was_validated(monkeypatch):
    class Stream:
        def get_extra_info(self, name):
            return ("8.8.8.8", 443) if name == "server_addr" else None

    seen = {}

    def answer(request):
        seen["host"] = request.url.host
        seen["header"] = request.headers["host"]
        seen["sni"] = request.extensions["sni_hostname"]
        return httpx.Response(
            200, headers={"content-type": "text/html"}, text="<h1>Example</h1>",
            extensions={"network_stream": Stream()}, request=request,
        )

    monkeypatch.setattr(
        website_provider, "_public_addresses", lambda host, port=443: ("8.8.8.8",)
    )
    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        page = website_provider._fetch_with_client(client, "https://example.com/about")

    assert page.url == "https://example.com/about"
    assert seen == {"host": "8.8.8.8", "header": "example.com", "sni": "example.com"}


def test_website_request_refuses_nonstandard_ports_before_connect(monkeypatch):
    called = False

    def answer(request):
        nonlocal called
        called = True
        return httpx.Response(200, request=request)

    with httpx.Client(transport=httpx.MockTransport(answer)) as client, pytest.raises(
        ValueError, match="non-standard network port"
    ):
        website_provider._fetch_with_client(client, "https://example.com:8443/")
    assert called is False


def test_website_dns_resolution_has_a_bounded_wait(monkeypatch):
    monkeypatch.setenv("SCRAPEX_DNS_TIMEOUT_SECONDS", "0.01")

    def slow_resolution(*args, **kwargs):
        time.sleep(0.2)
        return []

    monkeypatch.setattr(website_provider.socket, "getaddrinfo", slow_resolution)

    started = time.monotonic()
    assert website_provider._public_addresses("slow.example") == ()
    assert time.monotonic() - started < 0.15


def test_website_rejects_redirects_outside_the_candidate_domain(monkeypatch):
    class Stream:
        def get_extra_info(self, name):
            return ("8.8.8.8", 443) if name == "server_addr" else None

    calls = 0

    def answer(request):
        nonlocal calls
        calls += 1
        return httpx.Response(
            302, headers={"location": "https://unrelated.invalid/landing"},
            extensions={"network_stream": Stream()}, request=request,
        )

    monkeypatch.setattr(
        website_provider, "_public_addresses", lambda host, port=443: ("8.8.8.8",)
    )
    with httpx.Client(transport=httpx.MockTransport(answer)) as client, pytest.raises(
        ValueError, match="outside its organization domain"
    ):
        website_provider._fetch_with_client(client, "https://example.com/")
    assert calls == 1


def test_website_obeys_robots_for_discovered_pages():
    fetched = []

    def fetch(url):
        fetched.append(url)
        if url.endswith("/private"):
            return FetchedPage(
                url,
                "<html><title>Example Builders</title>"
                "<p>We are certified to ISO 9001.</p></html>",
            )
        return FetchedPage(
            "https://example.com/",
            "<html><title>Example Builders</title>"
            "<a href='/private'>About our company</a></html>",
        )

    provider = WebsiteProvider(fetch)
    provider._robots_fetch = lambda url: FetchedPage(
        url, "User-agent: *\nDisallow: /private\n", 200
    )
    result = provider.run(_identity())

    assert fetched == ["https://example.com"]
    assert "iso_certifications" not in {fact.field_key for fact in result.facts}


class _Network:
    """A site behind the provider's real fetch path, which records every request sent."""

    def __init__(self, pages: dict[str, tuple[int, dict, str]]):
        self.pages = pages
        self.asked: list[str] = []

    def __call__(self, request):
        pinned = request.url.host

        class Stream:
            def get_extra_info(self, name):
                return (pinned, 443) if name == "server_addr" else None

        path = f"{request.headers['host']}{request.url.path}"
        self.asked.append(path)
        status, headers, body = self.pages.get(path, (404, {}, ""))
        return httpx.Response(
            status, headers={"content-type": "text/html", **headers}, text=body,
            extensions={"network_stream": Stream()}, request=request,
        )


def _provider_on(
    network: _Network, monkeypatch, addresses: tuple[str, ...] = ("8.8.8.8",)
) -> WebsiteProvider:
    monkeypatch.setenv("SCRAPEX_WEBSITE_MIN_INTERVAL_MS", "0")
    monkeypatch.setattr(
        website_provider, "_public_addresses", lambda host, port=443: addresses
    )
    monkeypatch.setattr(
        website_provider, "_new_client",
        lambda: httpx.Client(transport=httpx.MockTransport(network)),
    )
    return WebsiteProvider()


_NAMED_SITE = ("<html><title>Example Builders</title><h1>Example Builders</h1>"
               "<a href='/contact'>Contact</a><a href='/careers'>Careers</a>"
               "<a href='/about'>About our company</a></html>")


def test_the_limit_his_ruling_set_is_ten_requests_per_company():
    assert website_provider.REQUESTS_PER_COMPANY == 10


def test_a_redirect_is_a_request_the_count_sees(monkeypatch):
    """A hop reached the site and was not counted, so `request_count` read low."""
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "example.com/": (302, {"location": "https://example.com/home"}, ""),
        "example.com/home": (200, {}, "<html><title>Elsewhere</title></html>"),
    })
    provider = _provider_on(network, monkeypatch)

    provider.run(_identity())

    assert network.asked == ["example.com/robots.txt", "example.com/", "example.com/home"]
    assert provider.requests_made == len(network.asked)


def test_a_name_that_does_not_resolve_costs_no_request(monkeypatch):
    """4,776 of job 148's 7,400 "requests" were this, and none of them left the machine."""
    network = _Network({})
    provider = _provider_on(network, monkeypatch)
    monkeypatch.setattr(website_provider, "_public_addresses", lambda host, port=443: ())

    result = provider.run(_identity())

    assert "does not resolve" in result.error
    assert network.asked == []
    assert provider.requests_made == 0


def test_a_company_stops_at_the_limit_and_keeps_what_it_read(monkeypatch):
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 3)
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "example.com/": (200, {}, _NAMED_SITE),
        "example.com/contact": (200, {}, "<html><a href='tel:+966112223333'>Call</a></html>"),
    })
    provider = _provider_on(network, monkeypatch)

    result = provider.run(_identity())

    assert network.asked == ["example.com/robots.txt", "example.com/", "example.com/contact"]
    assert provider.requests_made == 3
    assert result.error == "", "stopping at the limit is not a site that failed"
    assert "limit of 3 requests" in result.stopped_early
    facts = {fact.field_key: fact.value for fact in result.facts}
    assert facts["website_match_status"] == "verified"
    assert facts["verified_phone_secondary"] == "+966112223333"


def test_a_limit_reached_on_a_linked_pages_robots_keeps_what_was_read(monkeypatch):
    """A link to the same host on another scheme is a new origin with its own robots.txt,
    so the limit can land on that check, outside the page fetch. The company keeps its
    home page's facts rather than losing them to an exception."""
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 2)
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "example.com/": (200, {}, "<html><title>Example Builders</title>"
                                  "<a href='http://example.com/contact'>Contact</a></html>"),
    })
    provider = _provider_on(network, monkeypatch)

    result = provider.run(_identity())

    assert network.asked == ["example.com/robots.txt", "example.com/"]
    assert "limit of 2 requests" in result.stopped_early
    assert {fact.field_key: fact.value for fact in result.facts}[
        "website_match_status"] == "verified"


def test_a_company_inside_the_limit_did_not_stop_early(monkeypatch):
    """The other side of the test above, so it cannot be written on every result."""
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "example.com/": (200, {}, _NAMED_SITE),
    })
    provider = _provider_on(network, monkeypatch)

    result = provider.run(_identity())

    assert result.error == ""
    assert result.stopped_early == ""


def test_the_next_company_starts_its_own_count(monkeypatch):
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 2)
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "example.com/": (200, {}, _NAMED_SITE),
        "other.example/robots.txt": (200, {}, ""),
        "other.example/": (200, {}, _NAMED_SITE),
    })
    provider = _provider_on(network, monkeypatch)

    provider.run(_identity())
    second = provider.run(_identity(organization_id="org_2", email="info@other.example"))

    assert "other.example/" in network.asked
    assert provider.requests_made == 4
    assert second.error == ""


def test_a_company_that_stops_short_of_the_limit_leaves_the_next_its_full_count(monkeypatch):
    """The other way a count can leak: a first company that failed having spent some."""
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 3)
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "www.example.com/robots.txt": (200, {}, ""),
        "other.example/robots.txt": (200, {}, ""),
        "other.example/": (200, {}, _NAMED_SITE),
        "other.example/contact": (200, {}, "<html></html>"),
    })
    provider = _provider_on(network, monkeypatch)

    first = provider.run(_identity())
    second = provider.run(_identity(organization_id="org_2", email="info@other.example"))

    assert first.error
    assert second.error == ""
    assert network.asked.count("other.example/contact") == 1


def test_a_retry_of_the_same_company_does_not_start_its_count_again(monkeypatch):
    """A record that fails is run again by the job, and each run restarted the count: the
    review counted 30 requests to one site in one job. The provider lives for the job."""
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 3)
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "example.com/": (200, {}, _NAMED_SITE),
    })
    provider = _provider_on(network, monkeypatch)

    provider.run(_identity())
    assert provider.requests_made == 3

    retried = provider.run(_identity())

    assert provider.requests_made == 3, "the retry was sent more requests"
    assert len(network.asked) == 3
    assert "limit of 3 requests" in retried.stopped_early


def test_a_job_retrying_a_company_stays_inside_the_limit_on_one_site(conn, monkeypatch):
    """End to end: a link `urljoin` refuses escapes `run`, so the item fails three times, and
    the pages that answered 500 were asked again each time, at each address, on a fresh count.
    500 and not 404: a 404 is no longer asked at the next address, which keeps a run under
    the limit whether or not the count restarts, so this would prove nothing."""
    pages: dict[str, tuple[int, dict, str]] = {}
    for company in ("881", "20008518", "20075373", "20014964"):
        host = f"c{company}.example.com"
        pages[f"{host}/robots.txt"] = (200, {}, "")
        pages[f"{host}/"] = (200, {}, _NAMED_SITE + "<a href='/jobs'>Jobs</a>")
        pages[f"{host}/contact"] = (200, {}, "<html><a href='http://['>Broken</a></html>")
        pages[f"{host}/careers"] = (500, {}, "")
        pages[f"{host}/about"] = (500, {}, "")
        pages[f"{host}/jobs"] = (500, {}, "")
    network = _Network(pages)
    provider = _provider_on(network, monkeypatch, ("8.8.4.4", "8.8.8.8"))
    plain_run = provider.run
    provider.run = lambda identity: plain_run(dataclasses.replace(
        identity, company_name="Example Builders", email="",
        website=f"https://c{identity.external_id}.example.com",
    ))
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]

    job = _run(conn, definition_id, monkeypatch, provider)

    assert job["counters"]["record_attempt_errors"] > 0, "nothing retried, so this proves nothing"
    per_site = collections.Counter(path.split("/", 1)[0] for path in network.asked)
    assert per_site and max(per_site.values()) <= 10, per_site


def test_a_page_the_job_already_holds_costs_no_request(monkeypatch):
    """Two companies on one site: the second reads the job's copy, and is not charged."""
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 3)
    network = _Network({
        "example.com/robots.txt": (200, {}, ""),
        "example.com/": (200, {}, "<html><title>Example Builders</title></html>"),
    })
    provider = _provider_on(network, monkeypatch)

    provider.run(_identity())
    spent = provider.requests_made
    second = provider.run(_identity(organization_id="org_2"))

    assert spent == 2
    assert provider.requests_made == spent
    assert second.error == ""
    assert second.stopped_early == ""


@pytest.mark.parametrize("status", [403, 404, 429])
def test_a_refusal_from_a_live_server_is_not_asked_again_at_its_other_addresses(
    monkeypatch, status
):
    """The review counted 8 of a company's 10 requests as `robots.txt` 404s on one CDN.
    The address answered, and its siblings are the same server."""
    network = _Network({"example.com/robots.txt": (status, {}, "")})
    provider = _provider_on(network, monkeypatch, ("8.8.4.4", "8.8.8.8", "1.1.1.1"))

    provider._robots_allows("https://example.com/")

    assert network.asked == ["example.com/robots.txt"]
    assert provider.requests_made == 1


def test_a_server_error_or_a_dead_address_still_tries_the_next_address(monkeypatch):
    """The other side: one edge can be down while another answers, so these do move on,
    and each address tried is a request the count sees."""
    answers = iter((
        (500, {}, ""),
        (200, {}, "<html><title>Example Builders</title></html>"),
    ))
    tried: list[str] = []

    def transport(request):
        tried.append(request.url.host)
        if request.url.host == "1.1.1.1":
            raise httpx.ConnectError("refused", request=request)
        status, headers, body = next(answers)

        class Stream:
            def get_extra_info(self, name):
                return (request.url.host, 443) if name == "server_addr" else None

        return httpx.Response(
            status, headers={"content-type": "text/html", **headers}, text=body,
            extensions={"network_stream": Stream()}, request=request,
        )

    counted: list[None] = []
    monkeypatch.setenv("SCRAPEX_WEBSITE_MIN_INTERVAL_MS", "0")
    monkeypatch.setattr(
        website_provider, "_public_addresses",
        lambda host, port=443: ("1.1.1.1", "8.8.4.4", "8.8.8.8"),
    )
    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        page = website_provider._fetch_with_client(
            client, "https://example.com/", before_request=lambda: counted.append(None),
        )

    assert tried == ["1.1.1.1", "8.8.4.4", "8.8.8.8"]
    assert len(counted) == 3
    assert page.html.startswith("<html><title>Example Builders")


def test_a_company_whose_limit_ends_before_its_home_page_fails_and_says_why(monkeypatch):
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 1)
    network = _Network({"example.com/robots.txt": (200, {}, "")})
    provider = _provider_on(network, monkeypatch)

    result = provider.run(_identity())

    assert network.asked == ["example.com/robots.txt"]
    assert result.error == "stopped at the limit of 1 request for one company"


def test_a_limit_reached_on_robots_is_not_remembered_as_no_rule(monkeypatch):
    """An unreadable robots.txt means "no rule" for the whole job. Running out of requests
    is not the site saying anything, so the next company must still read the real rule."""
    network = _Network({
        "example.com/robots.txt": (200, {}, "User-agent: *\nDisallow: /\n"),
        "example.com/": (200, {}, _NAMED_SITE),
    })
    provider = _provider_on(network, monkeypatch)

    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 0)
    stopped = provider.run(_identity())
    assert "limit of 0 requests" in stopped.error
    assert network.asked == []

    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 10)
    result = provider.run(_identity(organization_id="org_2"))

    assert result.error == "robots.txt disallows organization enrichment"
    assert "example.com/" not in network.asked


def test_a_fetch_handed_in_counts_against_the_limit_too(monkeypatch):
    monkeypatch.setattr(website_provider, "REQUESTS_PER_COMPANY", 2)
    fetched = []

    def fetch(url):
        fetched.append(url)
        return FetchedPage(url, _NAMED_SITE)

    provider = WebsiteProvider(fetch)
    result = provider.run(_identity())

    assert len(fetched) == 2
    assert provider.requests_made == 2
    assert "limit of 2 requests" in result.stopped_early


class _LimitedProvider:
    """Reads the whole site, or stops early with only part of it."""

    name = "website"

    def __init__(self, *, stopped: bool):
        self.stopped = stopped

    def run(self, identity):
        url = f"https://{identity.external_id}.example"
        common = {"source_url": url, "confidence": 0.96, "verification_status": "verified"}
        facts = [FieldFact("website_url", url, self.name, **common)]
        if self.stopped:
            return ProviderResult(self.name, tuple(facts), stopped_early=_STOPPED)
        facts.append(FieldFact("contact_phones", ["+966112223333"], self.name, **common))
        return ProviderResult(self.name, tuple(facts))


_STOPPED = "stopped at the limit of 10 requests for one company"


def _current_phones(conn) -> int:
    return conn.execute(
        "SELECT count(*) FROM organization_fact WHERE provider='website' "
        "AND field_key='contact_phones' AND valid_to IS NULL"
    ).fetchone()[0]


def test_a_company_stopped_at_the_limit_keeps_the_facts_it_did_not_read_again(
    conn, monkeypatch
):
    """The review's must fix. A fact on a page the run did not reach is not a fact that went
    away: the site said nothing, and the job read `completed` over the loss."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _LimitedProvider(stopped=False))
    assert _current_phones(conn) == 4

    job = _run(conn, definition_id, monkeypatch, _LimitedProvider(stopped=True))

    assert job["status"] == "completed"
    assert _current_phones(conn) == 4, "a stopped run expired what it never read"


def test_a_company_read_in_full_still_expires_what_the_site_no_longer_says(conn, monkeypatch):
    """The other side, so the guard above cannot pass by never expiring anything."""
    class Withdrawn(_LimitedProvider):
        def run(self, identity):
            return ProviderResult(self.name, super().run(identity).facts)

    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _LimitedProvider(stopped=False))

    _run(conn, definition_id, monkeypatch, Withdrawn(stopped=True))

    assert _current_phones(conn) == 0


def test_a_company_stopped_at_the_limit_is_counted_and_logged_and_is_not_an_error(
    conn, monkeypatch
):
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]

    job = _run(conn, definition_id, monkeypatch, _LimitedProvider(stopped=True))

    assert job["status"] == "completed"
    assert job["counters"]["provider_limited"] == 4
    assert job["counters"]["provider_errors"] == 0
    logged = [row[0] for row in conn.execute(
        "SELECT level FROM job_log_entry WHERE job_id=? AND message LIKE ?",
        (job["job_id"], f"%{_STOPPED}%"),
    )]
    assert logged == ["warning"] * 4


def test_the_stopped_count_is_companies_even_when_a_record_is_retried(conn, monkeypatch):
    """`counters` survives the rollback of a failed attempt, so a count written during the
    attempt read 5 stopped companies out of 4. `provider_errors` is held local for this."""
    definition_id = enrichment.create_definition(
        conn, _request(conn))["enrichment_definition_id"]
    real = enrichment._write_output
    failures = {"left": 1}

    def fails_once(*args, **kwargs):
        if failures["left"]:
            failures["left"] -= 1
            raise RuntimeError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(enrichment, "_write_output", fails_once)

    job = _run(conn, definition_id, monkeypatch, _LimitedProvider(stopped=True))

    assert job["counters"]["record_attempt_errors"] == 1
    assert job["counters"]["provider_limited"] == job["counters"]["organizations"] == 4


def test_google_places_requires_identity_evidence_before_verification():
    place = {
        "id": "place-1",
        "displayName": {"text": "Example Builders"},
        "formattedAddress": "Riyadh, Saudi Arabia",
        "internationalPhoneNumber": "+966 11 222 3333",
        "websiteUri": "https://example.com",
        "googleMapsUri": "https://maps.google.com/?cid=123",
        "businessStatus": "OPERATIONAL",
        "rating": 4.7,
        "userRatingCount": 91,
        "location": {"latitude": 24.7136, "longitude": 46.6753},
    }
    provider = GooglePlacesProvider("secret", post=lambda key, body: {"places": [place]})
    result = provider.run(_identity(
        phone="+966500000000", latitude=24.7136, longitude=46.6753,
        city="Riyadh", country="Saudi Arabia",
    ))
    facts = {fact.field_key: fact.value for fact in result.facts}
    assert facts["google_place_id"] == "place-1"
    assert facts["google_attribution"] == "Google Maps"
    assert "google_match_status" not in facts
    assert "google_match_score" not in facts
    assert "reviews_count" not in facts
    assert "google_maps_url" not in facts
    assert "google_maps_cid_url" not in facts
    assert "verified_phone_secondary" not in facts

    malformed_phone = provider.run(_identity(phone="N/A", email=""))
    malformed_facts = {fact.field_key: fact.value for fact in malformed_phone.facts}
    assert malformed_facts == {}

    mismatch = provider.run(_identity(
        company_name="Another Company", email="info@another.example",
        phone="+966500000000", latitude=24.7136, longitude=46.6753,
    ))
    mismatch_facts = {fact.field_key: fact.value for fact in mismatch.facts}
    assert mismatch_facts == {}


def test_business_activity_words_remain_identity_evidence():
    assert name_similarity("Advanced Contracting", "Advanced Trading") < 0.88
    assert name_similarity("المتقدمة للمقاولات", "المتقدمة للتجارة") < 0.88


class _ChangingFactsProvider:
    name = "website"

    def __init__(self, *, fail: bool = False, include_phone: bool = True):
        self.fail = fail
        self.include_phone = include_phone

    def run(self, identity):
        if self.fail:
            return ProviderResult(
                self.name, checked=False, error="temporary outage", system_error=True
            )
        facts = [FieldFact(
            "website_url", f"https://{identity.external_id}.example", self.name,
            confidence=0.95, verification_status="verified",
        )]
        if self.include_phone:
            facts.append(FieldFact(
                "verified_phone_secondary", "+966112223333", self.name,
                confidence=0.9, verification_status="verified",
            ))
        return ProviderResult(self.name, tuple(facts))


def test_successful_observation_expires_missing_facts_but_failure_keeps_them(
    conn, monkeypatch
):
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _ChangingFactsProvider())

    _run(conn, definition_id, monkeypatch, _ChangingFactsProvider(fail=True))
    assert conn.execute(
        "SELECT count(*) FROM organization_fact WHERE provider='website' "
        "AND field_key='verified_phone_secondary' AND valid_to IS NULL"
    ).fetchone()[0] == 4

    _run(conn, definition_id, monkeypatch, _ChangingFactsProvider(include_phone=False))
    assert conn.execute(
        "SELECT count(*) FROM organization_fact WHERE provider='website' "
        "AND field_key='verified_phone_secondary' AND valid_to IS NULL"
    ).fetchone()[0] == 0


def test_removed_provider_facts_remain_consistent_until_the_next_run(
    conn, monkeypatch
):
    request = _request(conn)
    definition = enrichment.create_definition(conn, request)
    definition_id = definition["enrichment_definition_id"]
    _run(conn, definition_id, monkeypatch, _FakeWebsite())
    monkeypatch.setattr(enrichment, "provider_availability", lambda: [
        {"key": "website", "available": True},
        {"key": "replacement", "available": True},
    ])
    enrichment.update_definition(
        conn, definition_id, request.model_copy(update={"providers": ["replacement"]})
    )
    assert conn.execute(
        "SELECT count(*) FROM organization_fact WHERE provider='website' "
        "AND valid_to IS NULL"
    ).fetchone()[0] > 0

    class ReplacementProvider:
        name = "replacement"

        def run(self, identity):
            return ProviderResult(self.name)

    _run(conn, definition_id, monkeypatch, ReplacementProvider())
    assert conn.execute(
        "SELECT count(*) FROM organization_fact WHERE provider='website' "
        "AND valid_to IS NULL"
    ).fetchone()[0] == 0
    output_id = enrichment._definition_row(conn, definition_id)["output_dataset_id"]
    assert conn.execute(
        "SELECT count(*) FROM generic_record WHERE dataset_definition_id=? "
        "AND status='active' AND json_extract(data_json,'$.website_url') IS NOT NULL",
        (output_id,),
    ).fetchone()[0] == 0


def test_provider_cache_is_invalidated_by_a_provider_version_change(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]

    class CachedProvider:
        name = "website"
        ttl_seconds = 3600

        def __init__(self):
            self.calls = 0

        def run(self, identity):
            self.calls += 1
            return ProviderResult(self.name, (
                FieldFact(
                    "website_url", f"https://{identity.external_id}.example",
                    self.name, confidence=0.9, verification_status="verified",
                ),
            ))

    first = CachedProvider()
    _run(conn, definition_id, monkeypatch, first)
    same = CachedProvider()
    _run(conn, definition_id, monkeypatch, same)
    conn.execute(
        "UPDATE organization_provider_observation SET provider_version='obsolete' "
        "WHERE provider='website'"
    )
    changed = CachedProvider()
    _run(conn, definition_id, monkeypatch, changed)

    assert first.calls == 4
    assert same.calls == 0
    assert changed.calls == 4


def test_job_creation_can_join_a_larger_atomic_transaction(conn):
    job_ref = create_job(
        conn, ["contractors"], job_kind="organization_enrichment", commit=False
    )
    assert get_job(conn, job_ref) is not None
    conn.rollback()
    assert get_job(conn, job_ref) is None


def test_job_reads_the_source_snapshot_captured_when_it_was_queued(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    queued = enrichment.create_enrichment_job(
        conn, definition["enrichment_definition_id"]
    )
    first = conn.execute(
        "SELECT generic_record_id, data_json FROM generic_record "
        "WHERE dataset_definition_id=(SELECT source_dataset_id FROM "
        "organization_enrichment_definition WHERE enrichment_definition_id=?) "
        "ORDER BY generic_record_id LIMIT 1",
        (definition["enrichment_definition_id"],),
    ).fetchone()
    original = json.loads(first["data_json"])["company_name"]
    conn.execute(
        "UPDATE generic_record SET data_json=json_set(data_json, '$.company_name', ?) "
        "WHERE generic_record_id=?",
        ("Mutated after queue", first["generic_record_id"]),
    )
    conn.commit()

    captured = []

    class CaptureProvider:
        name = "website"

        def run(self, identity):
            captured.append(identity.company_name)
            return ProviderResult(self.name)

    monkeypatch.setattr(enrichment, "build_providers", lambda names: [CaptureProvider()])
    enrichment.run_enrichment_job_once(conn, queued["job_ref"])

    assert original in captured
    assert "Mutated after queue" not in captured
    compacted = conn.execute(
        "SELECT count(*) AS total, "
        "sum(source_data_json IS NULL AND length(source_content_hash) > 0) AS compacted "
        "FROM organization_enrichment_run_item WHERE job_id=("
        "SELECT job_id FROM crawl_job WHERE job_ref=?)",
        (queued["job_ref"],),
    ).fetchone()
    assert compacted["compacted"] == compacted["total"] == 4


def test_job_uses_the_mapping_version_captured_when_it_was_queued(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    queued = enrichment.create_enrichment_job(
        conn, definition["enrichment_definition_id"]
    )
    conn.execute(
        "UPDATE organization_enrichment_definition SET field_mapping_json=? "
        "WHERE enrichment_definition_id=?",
        (
            json.dumps({"company_name": "source:profile_url"}),
            definition["enrichment_definition_id"],
        ),
    )
    conn.commit()
    captured = []

    class CaptureProvider:
        name = "website"

        def run(self, identity):
            captured.append(identity.company_name)
            return ProviderResult(self.name)

    monkeypatch.setattr(enrichment, "build_providers", lambda names: [CaptureProvider()])
    enrichment.run_enrichment_job_once(conn, queued["job_ref"])

    assert captured
    assert all(name and not name.startswith("http") for name in captured)


def test_definition_status_controls_runs_and_retirement_is_recoverable(conn):
    definition = enrichment.create_definition(conn, _request(conn))
    definition_id = definition["enrichment_definition_id"]

    assert enrichment.set_definition_status(conn, definition_id, "paused")["status"] \
        == "paused"
    with pytest.raises(enrichment.EnrichmentError, match="is paused"):
        enrichment.create_enrichment_job(conn, definition_id)
    assert enrichment.set_definition_status(conn, definition_id, "active")["status"] \
        == "active"
    assert enrichment.set_definition_status(conn, definition_id, "retired")["status"] \
        == "retired"
    assert enrichment.set_definition_status(conn, definition_id, "active")["status"] \
        == "active"


def test_reviewed_cross_source_merge_shares_evidence_but_keeps_dataset_lineage(
    conn, monkeypatch
):
    first = enrichment.create_definition(conn, _request(conn))
    first_id = first["enrichment_definition_id"]
    _run(conn, first_id, monkeypatch, _FakeWebsite())

    _approve(
        conn,
        url="https://muqawil.org/en/other-contractors?page=1",
        html=LISTING,
        candidate=listing_candidate(LISTING),
        key="other_contractors",
        name="Other Contractors",
    )
    second_request = DefinitionCreate(**enrichment.propose_definition(
        conn, "other_contractors"
    )["proposal"])
    second = enrichment.create_definition(conn, second_request)
    second_id = second["enrichment_definition_id"]
    _run(conn, second_id, monkeypatch, _FakeWebsite())

    external_id = conn.execute(
        "SELECT source_external_id FROM organization_source_record "
        "WHERE enrichment_definition_id=? ORDER BY generic_record_id LIMIT 1",
        (first_id,),
    ).fetchone()[0]
    source_org = conn.execute(
        "SELECT organization_id FROM organization_source_record "
        "WHERE enrichment_definition_id=? AND source_external_id=?",
        (first_id, external_id),
    ).fetchone()[0]
    target_org = conn.execute(
        "SELECT organization_id FROM organization_source_record "
        "WHERE enrichment_definition_id=? AND source_external_id=?",
        (second_id, external_id),
    ).fetchone()[0]
    alias = "shared.example"
    conn.executemany(
        "INSERT INTO organization_identity_alias "
        "(organization_id,alias_type,normalized_value,value_hash,source_provider,"
        "confidence,review_status) VALUES (?,?,?,?,?,?,?)",
        [
            (source_org, "domain", alias, enrichment._digest(alias), "test", 0.8,
             "candidate"),
            (target_org, "domain", alias, enrichment._digest(alias), "test", 0.8,
             "candidate"),
        ],
    )
    enrichment._upsert_fact(
        conn,
        target_org,
        FieldFact(
            "website_url", "https://different.example", "website",
            confidence=0.96, verification_status="verified",
        ),
    )

    candidates = enrichment.identity_candidates(conn, first_id)["items"]
    assert any(item["candidate_id"] == target_org for item in candidates)
    merged = enrichment.merge_organization(
        conn,
        first_id,
        source_org,
        OrganizationMergeCreate(
            target_organization_id=target_org,
            reason="Owner confirmed both directory records describe one company",
        ),
    )
    assert merged["canonical_organization_id"] == target_org

    output_id = conn.execute(
        "SELECT output_dataset_id FROM organization_enrichment_definition "
        "WHERE enrichment_definition_id=?",
        (first_id,),
    ).fetchone()[0]
    output = json.loads(conn.execute(
        "SELECT data_json FROM generic_record WHERE dataset_definition_id=? "
        "AND source_locator=? AND status='active'",
        (output_id, f"organization:{target_org}"),
    ).fetchone()[0])
    assert output["organization_id"] == target_org
    assert output["source_external_id"] == external_id
    assert output["verification_status"] == "needs_manual_review"
    assert any(
        item["field_key"] == "website_url"
        for item in enrichment.review_queue(conn, first_id)["items"]
    )
    history = enrichment.merge_history(conn, first_id)["items"]
    assert history[0]["organization_merge_id"] == merged["organization_merge_id"]
    reversed_merge = enrichment.reverse_organization_merge(
        conn,
        first_id,
        merged["organization_merge_id"],
        OrganizationMergeReverseCreate(
            reason="Owner determined that the shared domain was not exclusive",
        ),
    )
    assert reversed_merge["status"] == "reversed"
    restored = json.loads(conn.execute(
        "SELECT data_json FROM generic_record WHERE dataset_definition_id=? "
        "AND source_locator=? AND status='active'",
        (output_id, f"organization:{source_org}"),
    ).fetchone()[0])
    assert restored["organization_id"] == source_org
    assert restored["source_external_id"] == external_id
    assert not any(
        item["field_key"] == "website_url"
        for item in enrichment.review_queue(conn, first_id)["items"]
    )


def test_record_exceptions_retry_the_same_snapshot_item(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    attempts = {}
    target = {"id": None}

    class FlakyProvider:
        name = "website"

        def run(self, identity):
            if target["id"] is None:
                target["id"] = identity.external_id
            attempts[identity.external_id] = attempts.get(identity.external_id, 0) + 1
            if identity.external_id == target["id"] and attempts[identity.external_id] < 3:
                raise RuntimeError("transient parser failure")
            return ProviderResult(self.name)

    completed = _run(
        conn, definition["enrichment_definition_id"], monkeypatch, FlakyProvider()
    )

    assert attempts[target["id"]] == 3
    assert completed["progress_done"] == 4
    assert conn.execute(
        "SELECT attempts FROM organization_enrichment_run_item AS item "
        "JOIN organization_enrichment_job AS job ON job.job_id=item.job_id "
        "WHERE job.enrichment_definition_id=? AND item.source_external_id=? "
        "ORDER BY item.job_id DESC LIMIT 1",
        (definition["enrichment_definition_id"], target["id"]),
    ).fetchone()[0] == 3


def test_output_schema_upgrades_additively(conn, monkeypatch):
    definition = enrichment.create_definition(conn, _request(conn))
    row = enrichment._definition_row(conn, definition["enrichment_definition_id"])
    monkeypatch.setattr(
        enrichment, "OUTPUT_FIELDS",
        (*enrichment.OUTPUT_FIELDS, OutputField("future_verified_signal")),
    )

    enrichment._create_output_schema(conn, int(row["output_dataset_id"]))

    versions = conn.execute(
        "SELECT version_number, valid_to FROM dataset_schema_version "
        "WHERE dataset_definition_id=? ORDER BY version_number",
        (row["output_dataset_id"],),
    ).fetchall()
    assert [item["version_number"] for item in versions] == [1, 2]
    assert versions[0]["valid_to"] is not None and versions[1]["valid_to"] is None


def test_definition_update_versions_configuration_and_review_can_resolve_a_fact(
    conn, monkeypatch
):
    request = _request(conn)
    definition = enrichment.create_definition(conn, request)
    updated = enrichment.update_definition(
        conn,
        definition["enrichment_definition_id"],
        request.model_copy(update={"output_dataset_name": "Verified Organizations"}),
    )
    assert updated["configuration_version"] == 2
    assert conn.execute(
        "SELECT count(*) FROM organization_enrichment_definition_history"
    ).fetchone()[0] == 1

    _run(conn, updated["enrichment_definition_id"], monkeypatch, _FakeWebsite())
    organization_id = conn.execute(
        "SELECT organization_id FROM organization_source_record LIMIT 1"
    ).fetchone()[0]
    fact_id = conn.execute(
        "INSERT INTO organization_fact "
        "(organization_id,field_key,value_json,value_hash,provider,confidence,"
        "verification_status,evidence_json) VALUES (?,?,?,?,?,?,?,?) "
        "RETURNING organization_fact_id",
        (
            organization_id, "careers_url", json.dumps("https://candidate.example/jobs"),
            enrichment._digest(json.dumps("https://candidate.example/jobs")),
            "website", 0.5, "manual_review", "{}",
        ),
    ).fetchone()[0]
    queue = enrichment.review_queue(conn, updated["enrichment_definition_id"])
    assert any(item["organization_fact_id"] == fact_id for item in queue["items"])

    with pytest.raises(enrichment.EnrichmentError, match="must be url"):
        enrichment.decide_review(
            conn, updated["enrichment_definition_id"], fact_id,
            ReviewDecisionCreate(action="override", value="javascript:alert(1)"),
        )

    decision = enrichment.decide_review(
        conn, updated["enrichment_definition_id"], fact_id,
        ReviewDecisionCreate(action="approve", reason="Official careers page"),
    )
    assert decision["materialized_value"] == "https://candidate.example/jobs"
    assert conn.execute(
        "SELECT count(*) FROM organization_fact WHERE organization_id=? "
        "AND field_key='careers_url' AND provider='owner_review' AND valid_to IS NULL",
        (organization_id,),
    ).fetchone()[0] == 1

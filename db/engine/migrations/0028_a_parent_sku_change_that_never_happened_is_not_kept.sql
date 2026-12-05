-- The parent_sku events that record a change that never happened leave the warehouse (#1902).
--
-- WHY THEY EXIST. `_get_product` (`scrapex/ingest.py`) read every column
-- `TRACKED_PRODUCT_FIELDS` (`scrapex/changes.py`) compares except `parent_sku`, so the
-- stored parent always looked empty. Every crawl then wrote a `field_updated` event from ''
-- to the value the product already held, once per row of the product, so a product with
-- seven variations gained seven a crawl. On his warehouse (mode=ro, 2026-12-04 20:21 UTC)
-- that was 85,060 of 194,603 events: MADAR 82,384 on 553 products, SAMEHGABRIEL 2,676 on
-- 18. The release carrying this migration reads the column, so no new ones are written.
--
-- WHAT THE ROWS TELL. Every parent_sku event this migration meets has an empty previous
-- value, because no release before it read the column, so a real change and a repeat were
-- written in one shape. What still tells them apart: an empty incoming value never
-- replaces a stored one (`changes.product_field_diffs`), and nothing else writes the
-- column, so a product's events, in order, are the parents it held, one per row and crawl.
--
-- WHAT IS KEPT, EACH FROM THE PRODUCT'S OWN ROWS:
--   - A PRODUCT THAT MOVED. One whose events name more than one parent changed parent at
--     least once, and every one of its events stays, its repeats with them: the rule
--     deletes only from a product whose events all name one parent.
--   - A FILL. A product's first event is real when the product was there before that
--     event's crawl run started, holding no parent until then: it came before its source
--     sent parents at all, or it came without one and gained it later. Where the event
--     names no run, the event's own time stands in.
-- Everything else repeats a parent the product already held. That is every later event of
-- a product that never moved, and its first event too when the product was first seen
-- inside that event's run: it arrived with its parent, and a later row of the same crawl
-- wrote the first repeat. "Inside" includes the second the run started, because that is
-- when a run inserts its first product: 33 of 35 runs on his warehouse did.
--
-- WHAT IT CANNOT PROVE, IT KEEPS. A product with one row writes no event in the crawl that
-- inserted it, so one that arrived with its parent then wrote its first repeat in a later
-- crawl, and that repeat looks exactly like a fill. It stays. No date or count decides
-- anything below, because this ships to every installation. On his warehouse, at that
-- same reading, the rule keeps 405, MADAR 387 and SAMEHGABRIEL 18, and deletes 84,655. Of
-- the 405, 26 are that limitation: MADAR products first seen on 2026-10-25 or later.
--
-- A SECOND RUN DELETES NOTHING. A first run leaves each product either all of its events,
-- because it moved, or at most its first, which the same rule keeps again.
--
-- ONLY THE SIGNATURE ABOVE IS TOUCHED: an empty previous value. The release that reads the
-- column records what a parent replaced, so an event that carries a previous value is a
-- change it saw, and this leaves it alone wherever it sits.
--
-- THE BACKUP COMES FIRST AND IS NAMED. Every door that advances the warehouse at its
-- default path goes through `dbupgrade.upgrade_what_is_only_behind`: `scrapex ui`, the
-- panel's «Upgrade database» (`native.upgrade_database`) and `scrapex init-db`. It copies
-- the file before any migration (`archive.backup_database(path, tag="pre-upgrade")`,
-- written beside it as `<stem>.pre-upgrade-<UTC stamp>.backup.db`) and names that copy in
-- what it reports. The deleted rows live on in that copy until his retention policy
-- replaces it. A path given with `--db` is not one of those doors (#2117). His word of
-- 2026-12-04 on #1902: «احذفها بعد نسخة احتياطية (موصى به)».
--
-- NO TRIGGER guards `change_event`, so this needs no rebuild, and it adds none: that would
-- be a schema change nobody has asked for. `retention.py` already deletes from it.

PRAGMA user_version = 28;

WITH parent AS (
    SELECT c.change_event_id, c.source_product_id, c.new_value, c.detected_at, c.run_id,
           ROW_NUMBER() OVER (PARTITION BY c.source_product_id
                              ORDER BY c.detected_at, c.change_event_id) AS n
      FROM change_event c
     WHERE c.field_key = 'parent_sku'
),
moved AS (
    SELECT source_product_id
      FROM parent
     GROUP BY source_product_id
    HAVING COUNT(DISTINCT new_value) > 1
),
filled AS (
    SELECT p.change_event_id
      FROM parent p
      JOIN source_product sp ON sp.source_product_id = p.source_product_id
      LEFT JOIN crawl_run r ON r.run_id = p.run_id
     WHERE p.n = 1
       AND sp.first_seen_at < COALESCE(r.started_at, p.detected_at)
)
DELETE FROM change_event
 WHERE field_key = 'parent_sku'
   AND COALESCE(previous_value, '') = ''
   AND source_product_id NOT IN (SELECT source_product_id FROM moved)
   AND change_event_id NOT IN (SELECT change_event_id FROM filled);

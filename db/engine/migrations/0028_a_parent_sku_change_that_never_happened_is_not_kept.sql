-- The parent_sku events that record a change that never happened leave the warehouse (#1902).
--
-- WHY THEY EXIST. `_get_product` (`scrapex/ingest.py`) read every column
-- `TRACKED_PRODUCT_FIELDS` (`scrapex/changes.py`) compares except `parent_sku`, so the
-- stored parent always looked empty. Every crawl then wrote a `field_updated` event from ''
-- to the value the product already held, once per row of the product, so a product with
-- seven variations gained seven a crawl. On his warehouse (mode=ro, 2026-12-04 13:21 UTC)
-- that was 81,007 of 190,425 events: MADAR 78,438 on 553 products, SAMEHGABRIEL 2,569 on
-- 18. The release carrying this migration reads the column, so no new ones are written.
--
-- WHICH ONES ARE REAL, FROM EACH WAREHOUSE'S OWN ROWS. A product first seen before its
-- source began sending parent_sku held '' until a crawl filled it, so its FIRST event is a
-- real change. Every later event of that product is false, and so is every event of a
-- product that arrived with its parent already set. "Began sending" is the start of the
-- crawl run that wrote the source's first parent_sku event. It is the run, not the event,
-- because a product inserted earlier in that same run arrived with its parent: its later
-- rows in the run already wrote false events, and none of them is real. Where that event
-- names no run, the event's own time stands in. No date or count is written here, because
-- this ships to every installation. On his warehouse the rule keeps 379 (MADAR 361,
-- SAMEHGABRIEL 18) and deletes 80,628.
--
-- ONLY THE FALSE SIGNATURE IS TOUCHED. Until this release a parent_sku event could not
-- carry a previous value, since the column was never read. So `previous_value` is empty
-- on every one written before it, and the condition below leaves anything else alone,
-- including a real change from one parent to another. The rule is recomputed from what
-- remains, so running this a second time deletes nothing.
--
-- THE BACKUP COMES FIRST AND IS NAMED. Nothing advances an existing warehouse except
-- `dbupgrade.upgrade_what_is_only_behind`. It copies the file before any migration
-- (`archive.backup_database(path, tag="pre-upgrade")`, written beside it as
-- `<stem>.pre-upgrade-<UTC stamp>.backup.db`) and names that copy in what it reports. The
-- deleted rows live on in that copy until his retention policy replaces it. His word of
-- 2026-12-04 on #1902: «احذفها بعد نسخة احتياطية (موصى به)».
--
-- NO TRIGGER guards `change_event`. Only `price_observation` is append-only, so this needs
-- no rebuild, and it adds no trigger: that would be a schema change nobody has asked for.

PRAGMA user_version = 28;

WITH first_event AS (
    SELECT sp.source_id, c.detected_at, c.run_id,
           ROW_NUMBER() OVER (PARTITION BY sp.source_id
                              ORDER BY c.detected_at, c.change_event_id) AS n
      FROM change_event c
      JOIN source_product sp ON sp.source_product_id = c.source_product_id
     WHERE c.field_key = 'parent_sku'
),
began AS (
    SELECT f.source_id, COALESCE(r.started_at, f.detected_at) AS at
      FROM first_event f
      LEFT JOIN crawl_run r ON r.run_id = f.run_id
     WHERE f.n = 1
),
real_first AS (
    SELECT MIN(c.change_event_id) AS change_event_id
      FROM change_event c
      JOIN source_product sp ON sp.source_product_id = c.source_product_id
      JOIN began b ON b.source_id = sp.source_id
     WHERE c.field_key = 'parent_sku'
       AND sp.first_seen_at < b.at
     GROUP BY c.source_product_id
)
DELETE FROM change_event
 WHERE field_key = 'parent_sku'
   AND COALESCE(previous_value, '') = ''
   AND change_event_id NOT IN (SELECT change_event_id FROM real_first);

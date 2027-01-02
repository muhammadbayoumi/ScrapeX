-- A stored period that only the price key opened joins the period before it (#1903).
--
-- WHY THEY EXIST. `pricehistory._same_price` opened a period whenever the price key moved:
-- a brand or a unit joining or leaving the key (`fields_changed`), its text changing, or a
-- key-version change (`key_version_changed`). The text change was even labelled
-- `price_change`. None of those is the price moving, and the table's «Price changed on»
-- never counted them (#2145). The release carrying this migration opens a period only when
-- the price or the currency moves, so no new ones are written. On his warehouse (a one-step
-- copy, 2026-12-07) 4,194 of 32,760 periods were such boundaries. The stored periods were
-- exactly what main's rule derives from the observations: 0 of 19,930 offers differed.
--
-- WHAT IT DOES. Each offer's periods, in order, fall into runs of one price in one currency,
-- the rows the new rule would have continued. Each run becomes its first period, which
-- keeps the day the run opened and takes:
--   - the run's end (`closed_at`), so a run still open stays open;
--   - the latest confirmation any of its periods held, so no proof that a price was still
--     true is lost (`rebuild_offer` carries the same);
--   - the key, the field list and the money of the run's newest observation, which is what
--     the rule hands an open period, so ingest's gate (`ingest._still_the_same_price`)
--     compares the next crawl against the key it last stored, and appends nothing new;
--   - a reason that says what moved: `first_seen` for an offer's first run,
--     `currency_change` where the currency moved, and `price_change` otherwise. A price that
--     moved while a unit or brand joined loses its `fields_changed` label here.
-- The rule's own definition is `pricehistory._same_price`. A price compares as `IS NOT`
-- and a currency through COALESCE, so a NULL is told apart exactly as Python's `!=` and
-- `or ""` tell it there.
--
-- WHAT IT LEAVES. No observation is touched, and nothing else reads a period's id. After it,
-- no period holds `fields_changed` or `key_version_changed`; the CHECK keeps both names,
-- because changing it would rebuild the table, which is a schema change for no row. A
-- second run merges nothing, because no two neighbouring periods then share a price and a
-- currency.
--
-- THE BACKUP COMES FIRST AND IS NAMED, as for 0028: every door that advances the warehouse
-- at its default path copies it before any migration
-- (`archive.backup_database(path, tag="pre-upgrade")`, `dbupgrade.py`), and the merged
-- periods live on in that copy until his retention policy replaces it. A path given with
-- `--db` is not one of those doors (#2117).
--
-- His words of 2026-12-07 on #1903: «صحّحها في مكانها (موصى به)», asked as correcting the
-- stored periods in place, after the backup, with an engine release.
--
-- NO TRIGGER guards `price_period`: it is derived, and `pricehistory.rebuild_offer` rewrites
-- an offer's periods on every crawl that touches it.

PRAGMA user_version = 30;

CREATE TEMP TABLE period_run AS
WITH ordered AS (
    SELECT price_period_id, offer_id, first_detected_at, last_confirmed_at,
           ROW_NUMBER() OVER w AS n,
           CASE
               WHEN LAG(price_period_id) OVER w IS NULL THEN 'first_seen'
               WHEN COALESCE(LAG(currency) OVER w, '') <> COALESCE(currency, '')
                   THEN 'currency_change'
               WHEN LAG(price) OVER w IS NOT price THEN 'price_change'
           END AS opens
      FROM price_period
    WINDOW w AS (PARTITION BY offer_id ORDER BY first_detected_at, price_period_id)
),
numbered AS (
    SELECT *, COUNT(opens) OVER (PARTITION BY offer_id ORDER BY n
                                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS run
      FROM ordered
)
SELECT price_period_id, offer_id, first_detected_at, opens,
       FIRST_VALUE(price_period_id) OVER whole AS head_id,
       LAST_VALUE(price_period_id) OVER whole AS tail_id,
       MAX(last_confirmed_at) OVER whole AS run_confirmed
  FROM numbered
WINDOW whole AS (PARTITION BY offer_id, run ORDER BY n
                 ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING);

CREATE TEMP TABLE period_merge (
    head_id           INTEGER PRIMARY KEY,
    opens             TEXT NOT NULL,
    closed_at         TEXT,
    last_confirmed_at TEXT NOT NULL,
    newest_id         INTEGER
);

-- The run's newest observation: the last one we made at or after its first day and before
-- its end. `ix_price_obs_offer_time` answers each in one seek.
INSERT INTO period_merge (head_id, opens, closed_at, last_confirmed_at, newest_id)
SELECT r.head_id, r.opens, t.closed_at, r.run_confirmed,
       (SELECT po.price_observation_id
          FROM price_observation po
         WHERE po.offer_id = r.offer_id
           AND po.provenance = 'observed'
           AND po.observed_at >= r.first_detected_at
           AND (t.closed_at IS NULL OR po.observed_at < t.closed_at)
         ORDER BY po.observed_at DESC, po.price_observation_id DESC
         LIMIT 1)
  FROM period_run r
  JOIN price_period t ON t.price_period_id = r.tail_id
 WHERE r.price_period_id = r.head_id;

-- The absorbed periods go first: an offer may hold one open period
-- (`ux_price_period_open`), and a run's last period is the open one until its first
-- period takes its end.
DELETE FROM price_period
 WHERE price_period_id IN (SELECT price_period_id FROM period_run
                            WHERE price_period_id <> head_id);

UPDATE price_period
   SET closed_at = m.closed_at,
       last_confirmed_at = m.last_confirmed_at,
       opened_because = m.opens
  FROM period_merge m
 WHERE price_period.price_period_id = m.head_id;

-- Apart, so a run with no observation left keeps its end, confirmation and reason, and only
-- its own key. Such runs exist: one crawl stating an offer twice at two prices leaves a
-- zero-length period with no observation in its range, and a compaction copies every period
-- but only the observations its policy keeps.
UPDATE price_period
   SET price_hash = COALESCE(po.price_hash, ''),
       price_fields = COALESCE(po.price_fields, ''),
       price_before = po.price_before,
       price_sale = po.price_sale,
       tax_included = po.tax_included
  FROM period_merge m
  JOIN price_observation po ON po.price_observation_id = m.newest_id
 WHERE price_period.price_period_id = m.head_id;

DROP TABLE period_merge;
DROP TABLE period_run;

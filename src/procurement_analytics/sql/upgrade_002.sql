DROP VIEW mart.line_fulfillment, mart.delivery_timeliness, mart.department_budget,
    mart.supplier_ranking, mart.category_spend, mart.monthly_procurement, mart.overview,
    mart.receipt_events, mart.ordered_lines, mart.active_orders;

CREATE TABLE core.units (
    unit_code VARCHAR(12) PRIMARY KEY CHECK (unit_code ~ '^[A-Z][A-Z0-9_]{0,11}$'),
    name VARCHAR(160) NOT NULL CHECK (btrim(name) <> '')
);
INSERT INTO core.units VALUES ('PCS', 'штука');

ALTER TABLE core.materials ADD COLUMN unit_code VARCHAR(12) NOT NULL DEFAULT 'PCS'
    REFERENCES core.units (unit_code);
ALTER TABLE core.materials ALTER COLUMN unit_code DROP DEFAULT;
ALTER TABLE core.order_items ALTER COLUMN quantity TYPE NUMERIC(13,3),
    ADD COLUMN is_price_anomaly BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE core.deliveries ALTER COLUMN quantity TYPE NUMERIC(13,3);

ALTER TABLE audit.data_quality_events ADD COLUMN severity TEXT;
UPDATE audit.data_quality_events
SET severity = CASE disposition WHEN 'rejected' THEN 'ERROR' ELSE 'INFO' END;
ALTER TABLE audit.data_quality_events ALTER COLUMN severity SET NOT NULL,
    ADD CHECK (severity IN ('ERROR', 'WARNING', 'INFO') AND (severity = 'ERROR') = (disposition = 'rejected'));
ALTER TABLE audit.etl_runs ADD COLUMN publication_decision JSONB;
CREATE INDEX etl_runs_retention_idx ON audit.etl_runs (finished_at) WHERE finished_at IS NOT NULL;

CREATE TABLE audit.published_snapshots (
    snapshot_id UUID PRIMARY KEY,
    run_id UUID UNIQUE REFERENCES audit.etl_runs,
    source_sha256 TEXT CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    published_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    counts JSONB NOT NULL,
    legacy BOOLEAN NOT NULL DEFAULT FALSE,
    CHECK (legacy OR (run_id IS NOT NULL AND source_sha256 IS NOT NULL))
);
CREATE TABLE audit.current_snapshot (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    snapshot_id UUID NOT NULL REFERENCES audit.published_snapshots
);

WITH totals AS (
    SELECT jsonb_build_object(
        'units', 1,
        'suppliers', (SELECT COUNT(*) FROM core.suppliers),
        'categories', (SELECT COUNT(*) FROM core.categories),
        'departments', (SELECT COUNT(*) FROM core.departments),
        'materials', (SELECT COUNT(*) FROM core.materials),
        'budgets', (SELECT COUNT(*) FROM core.budgets),
        'price_history', (SELECT COUNT(*) FROM core.price_history),
        'purchase_orders', (SELECT COUNT(*) FROM core.purchase_orders),
        'order_items', (SELECT COUNT(*) FROM core.order_items),
        'deliveries', (SELECT COUNT(*) FROM core.deliveries)
    ) AS counts
), prior AS (
    SELECT run_id, source_sha256, finished_at, accepted_count
    FROM audit.etl_runs WHERE status = 'succeeded' ORDER BY finished_at DESC, run_id DESC LIMIT 1
), published AS (
    INSERT INTO audit.published_snapshots (snapshot_id, run_id, source_sha256, published_at, counts, legacy)
    SELECT gen_random_uuid(), run_id, source_sha256, COALESCE(finished_at, clock_timestamp()), counts, TRUE
    FROM totals
    LEFT JOIN prior ON prior.accepted_count = (
        SELECT SUM(value::bigint) FROM jsonb_each_text(counts) WHERE key <> 'units'
    )
    WHERE EXISTS (SELECT 1 FROM jsonb_each_text(counts) WHERE key <> 'units' AND value <> '0')
    RETURNING snapshot_id
)
INSERT INTO audit.current_snapshot (snapshot_id) SELECT snapshot_id FROM published;

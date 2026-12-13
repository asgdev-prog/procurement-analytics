CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS audit;

CREATE TABLE IF NOT EXISTS audit.etl_runs (
    run_id UUID PRIMARY KEY,
    source_path TEXT NOT NULL,
    source_files JSONB,
    source_sha256 TEXT CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'succeeded', 'failed')),
    input_count BIGINT CHECK (input_count >= 0),
    accepted_count BIGINT CHECK (accepted_count >= 0),
    rejected_count BIGINT CHECK (rejected_count >= 0),
    duplicate_count BIGINT CHECK (duplicate_count >= 0 AND duplicate_count <= rejected_count),
    error_type TEXT,
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK (accepted_count + rejected_count = input_count),
    CHECK ((status = 'failed') = (error_type IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS etl_runs_fingerprint_idx ON audit.etl_runs (source_sha256);
CREATE INDEX IF NOT EXISTS etl_runs_started_idx ON audit.etl_runs (started_at DESC);

CREATE TABLE IF NOT EXISTS staging.source_records (
    run_id UUID NOT NULL REFERENCES audit.etl_runs,
    entity TEXT NOT NULL,
    source_row INTEGER NOT NULL CHECK (source_row > 0),
    payload JSON NOT NULL,
    PRIMARY KEY (run_id, entity, source_row)
);
CREATE TABLE IF NOT EXISTS audit.data_quality_events (
    run_id UUID NOT NULL,
    entity TEXT NOT NULL,
    source_row INTEGER NOT NULL,
    source_key JSON NOT NULL,
    code TEXT NOT NULL,
    field TEXT NOT NULL,
    disposition TEXT NOT NULL CHECK (disposition IN ('accepted', 'rejected')),
    PRIMARY KEY (run_id, entity, source_row, code, field),
    FOREIGN KEY (run_id, entity, source_row) REFERENCES staging.source_records
);
CREATE INDEX IF NOT EXISTS quality_code_idx ON audit.data_quality_events (run_id, code);
CREATE TABLE IF NOT EXISTS audit.rejected_records (
    run_id UUID NOT NULL,
    entity TEXT NOT NULL,
    source_row INTEGER NOT NULL,
    code TEXT NOT NULL,
    field TEXT NOT NULL,
    PRIMARY KEY (run_id, entity, source_row),
    FOREIGN KEY (run_id, entity, source_row, code, field) REFERENCES audit.data_quality_events
);

CREATE TABLE IF NOT EXISTS core.suppliers (
    supplier_id INTEGER PRIMARY KEY CHECK (supplier_id > 0),
    name VARCHAR(160) NOT NULL CHECK (btrim(name) <> ''),
    lead_days INTEGER NOT NULL CHECK (lead_days > 0)
);
CREATE TABLE IF NOT EXISTS core.categories (
    category_id INTEGER PRIMARY KEY CHECK (category_id > 0),
    name VARCHAR(160) NOT NULL CHECK (btrim(name) <> '')
);
CREATE TABLE IF NOT EXISTS core.departments (
    department_id INTEGER PRIMARY KEY CHECK (department_id > 0),
    name VARCHAR(160) NOT NULL CHECK (btrim(name) <> '')
);
CREATE TABLE IF NOT EXISTS core.materials (
    material_id INTEGER PRIMARY KEY CHECK (material_id > 0),
    category_id INTEGER NOT NULL REFERENCES core.categories,
    name VARCHAR(160) NOT NULL CHECK (btrim(name) <> '')
);
CREATE INDEX IF NOT EXISTS materials_category_idx ON core.materials (category_id);

CREATE TABLE IF NOT EXISTS core.budgets (
    department_id INTEGER NOT NULL REFERENCES core.departments,
    month DATE NOT NULL CHECK (EXTRACT(DAY FROM month) = 1),
    amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
    PRIMARY KEY (department_id, month)
);
CREATE INDEX IF NOT EXISTS budgets_month_idx ON core.budgets (month);

CREATE TABLE IF NOT EXISTS core.price_history (
    material_id INTEGER NOT NULL REFERENCES core.materials,
    effective_date DATE NOT NULL,
    reference_price NUMERIC(12,2) NOT NULL CHECK (reference_price > 0),
    PRIMARY KEY (material_id, effective_date)
);

CREATE TABLE IF NOT EXISTS core.purchase_orders (
    order_id INTEGER PRIMARY KEY CHECK (order_id > 0),
    supplier_id INTEGER NOT NULL REFERENCES core.suppliers,
    department_id INTEGER NOT NULL REFERENCES core.departments,
    order_date DATE NOT NULL,
    due_date DATE NOT NULL CHECK (due_date >= order_date),
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'CANCELLED'))
);
CREATE INDEX IF NOT EXISTS orders_supplier_idx ON core.purchase_orders (supplier_id);
CREATE INDEX IF NOT EXISTS orders_dept_date_idx ON core.purchase_orders (department_id, order_date);
CREATE INDEX IF NOT EXISTS orders_date_idx ON core.purchase_orders (order_date);

CREATE TABLE IF NOT EXISTS core.order_items (
    item_id INTEGER PRIMARY KEY CHECK (item_id > 0),
    order_id INTEGER NOT NULL REFERENCES core.purchase_orders,
    material_id INTEGER NOT NULL REFERENCES core.materials,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price NUMERIC(12,2) NOT NULL CHECK (unit_price > 0)
);
CREATE INDEX IF NOT EXISTS items_order_idx ON core.order_items (order_id);
CREATE INDEX IF NOT EXISTS items_material_idx ON core.order_items (material_id);

CREATE TABLE IF NOT EXISTS core.deliveries (
    delivery_id INTEGER PRIMARY KEY CHECK (delivery_id > 0),
    item_id INTEGER NOT NULL REFERENCES core.order_items,
    delivery_date DATE NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0)
);
CREATE INDEX IF NOT EXISTS deliveries_item_idx ON core.deliveries (item_id);
CREATE INDEX IF NOT EXISTS deliveries_date_idx ON core.deliveries (delivery_date);

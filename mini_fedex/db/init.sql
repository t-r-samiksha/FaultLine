-- Mini FedEx database. All data is synthetic.
CREATE SCHEMA platform;
SET search_path = platform;

CREATE TABLE stations (
    station_code text PRIMARY KEY,
    kind         text NOT NULL CHECK (kind IN ('hub', 'station')),
    timezone     text NOT NULL
);

-- One old code per new code. Merged stations must share the same promise.
CREATE TABLE station_alias (
    new_code text PRIMARY KEY,
    old_code text NOT NULL
);

CREATE TABLE delivery_promise (
    station_code  text NOT NULL,
    service       text NOT NULL,
    promised_time time NOT NULL,
    PRIMARY KEY (station_code, service)
);

CREATE TABLE shipments (
    tracking_no  text PRIMARY KEY,
    service      text NOT NULL,
    priority     text NOT NULL,
    origin_hub   text NOT NULL,
    dest_station text NOT NULL,
    promise_date date NOT NULL
);

CREATE TABLE raw_scans (
    scan_id      bigint PRIMARY KEY,
    tracking_no  text NOT NULL,
    station_code text NOT NULL,
    event_type   text NOT NULL,         -- HUB_DEPARTED, OUT_FOR_DELIVERY, DELIVERED
    event_at     timestamptz NOT NULL,  -- scanner clock
    received_at  timestamptz NOT NULL,  -- server clock
    batch_id     text NOT NULL
);

-- Every version of every pipeline model that was ever deployed.
CREATE TABLE deployed_models (
    model       text NOT NULL,
    version     int NOT NULL,
    sql_text    text NOT NULL,
    deployed_at timestamptz NOT NULL,
    PRIMARY KEY (model, version)
);

CREATE TABLE change_log (
    change_id    text PRIMARY KEY,
    layer        text NOT NULL,         -- code, config, schema, permission, infra, source, network
    target       text NOT NULL,
    summary      text NOT NULL,
    before_ref   text,
    after_ref    text,
    effective_at timestamptz NOT NULL,  -- from when it applies
    recorded_at  timestamptz            -- when somebody made it, if that was later
);

CREATE TABLE job_runs (
    run_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job         text NOT NULL,
    version     int NOT NULL,
    status      text NOT NULL,          -- success, failed, skipped
    rows_out    bigint,
    started_at  timestamptz NOT NULL,
    finished_at timestamptz NOT NULL,
    log_text    text
);

-- settings_history (the old values of each setting) and components (the system inventory) are created by `python manage.py setup` (pipeline.py).

-- The pipeline's jobs run as pipeline_job, a limited account. pipeline.py creates it and grants access.

-- FAULTLINE's login. It can read and nothing else. Local development password only.
CREATE ROLE faultline_reader LOGIN PASSWORD 'reader';
GRANT USAGE ON SCHEMA platform TO faultline_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA platform TO faultline_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA platform GRANT SELECT ON TABLES TO faultline_reader;

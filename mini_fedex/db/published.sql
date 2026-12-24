-- What each successful run told the business. The pipeline rebuilds every table each time, so without these tables
-- nobody could see that a past day used to have another number. `python manage.py setup` starts them again empty.
DROP TABLE IF EXISTS published_results, published_steps, published_groups;

CREATE TABLE published_results (
    run_no          int NOT NULL,
    day             date NOT NULL,
    on_time_pct     numeric NOT NULL,
    parcels_counted bigint NOT NULL,
    published_at    timestamptz NOT NULL,
    PRIMARY KEY (run_no, day)
);

-- One measurement of one pipeline step for one day, such as the share of parcels from each station.
CREATE TABLE published_steps (
    run_no  int NOT NULL,
    step    text NOT NULL,
    measure text NOT NULL,
    item    text NOT NULL,              -- the station, scan type or promise it is about, or empty
    day     date NOT NULL,
    value   numeric,
    PRIMARY KEY (step, day, measure, item, run_no)
);

-- Late and uncounted parcels of each day, by station, hub, service and priority.
CREATE TABLE published_groups (
    run_no       int NOT NULL,
    metric       text NOT NULL,         -- on_time_pct counts late parcels, parcels_counted_pct counts missing ones
    day          date NOT NULL,
    field        text NOT NULL,
    value        text NOT NULL,
    records      bigint NOT NULL,
    bad          bigint NOT NULL,
    priority_bad bigint NOT NULL,       -- the healthcare parcels among them
    PRIMARY KEY (metric, day, field, value, run_no)
);

CREATE OR REPLACE FUNCTION refuse_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON published_results
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_rewrite();
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON published_steps
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_rewrite();
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON published_groups
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_rewrite();

GRANT SELECT ON published_results, published_steps, published_groups TO faultline_reader;

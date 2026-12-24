-- Demo Courier is a fictional company. All data is synthetic, and no table holds a name or an address.
-- `python manage_demo_courier.py setup` runs this file, so every setup starts from an empty platform.
DROP SCHEMA IF EXISTS courier CASCADE;
CREATE SCHEMA courier;
SET search_path = courier;

-- ---- Raw data ----

CREATE TABLE depots (
    depot_id int PRIMARY KEY,
    town     text NOT NULL
);

CREATE TABLE bookings (
    parcel_ref text PRIMARY KEY,
    tier       text NOT NULL,           -- economy, express, chilled
    depot_id   int NOT NULL,
    visit_on   date NOT NULL            -- the day of the first visit
);

-- One row each time a driver taps a result on the phone.
CREATE TABLE van_taps (
    tap_id     bigint PRIMARY KEY,
    parcel_ref text NOT NULL,
    van_no     int NOT NULL,
    outcome    text NOT NULL,           -- DOOR, NEIGHBOUR, LOCKER, NOBODY_HOME
    tapped_at  timestamptz NOT NULL,
    corrected  boolean NOT NULL         -- true when the driver replaced this tap a few minutes later
);

-- Every value a business rule has had, and from when.
CREATE TABLE rule_history (
    rule      text NOT NULL,            -- visit_window_minutes, or counts_as_delivered/LOCKER
    value     text NOT NULL,
    starts_at timestamptz NOT NULL,
    PRIMARY KEY (rule, starts_at)
);

-- ---- Records about the pipeline ----

-- Every build of every step. A build is named after its SQL, not numbered.
CREATE TABLE sql_library (
    step      text NOT NULL,
    build     text NOT NULL,
    body      text NOT NULL,
    live_from timestamptz NOT NULL,
    PRIMARY KEY (step, live_from)
);

CREATE TABLE releases (
    release_no text PRIMARY KEY,
    kind       text NOT NULL,           -- sql, rule, access, servers
    touches    text NOT NULL,
    note       text NOT NULL,
    was        text,
    became     text,
    went_live  timestamptz NOT NULL
);

-- One row for each step of each run.
CREATE TABLE run_log (
    run_no    int NOT NULL,
    step      text NOT NULL,
    build     text NOT NULL,
    state     text NOT NULL,            -- ok, error, not run
    rows_made bigint,
    began     timestamptz NOT NULL,
    ended     timestamptz NOT NULL,
    message   text,
    PRIMARY KEY (run_no, step)
);

-- The system inventory: the tables each system can write to.
CREATE TABLE systems (
    system    text PRIMARY KEY,
    writes_to text[] NOT NULL
);

-- What each run told the business. first_visit_daily is rebuilt every time, so without this table
-- nobody could see that a past day used to have another number.
CREATE TABLE published_results (
    run_no          int NOT NULL,
    day             date NOT NULL,
    first_visit_pct numeric NOT NULL,
    parcels_counted bigint NOT NULL,
    published_at    timestamptz NOT NULL,
    PRIMARY KEY (run_no, day)
);

CREATE FUNCTION refuse_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'published_results is append-only';
END $$;
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON published_results
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_rewrite();

-- ---- Access ----

GRANT USAGE, CREATE ON SCHEMA courier TO courier_job;
GRANT SELECT ON depots, bookings, van_taps, rule_history TO courier_job;
GRANT INSERT ON published_results TO courier_job;           -- add rows, never change them

GRANT USAGE ON SCHEMA courier TO faultline_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA courier TO faultline_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE courier_job IN SCHEMA courier GRANT SELECT ON TABLES TO faultline_reader;

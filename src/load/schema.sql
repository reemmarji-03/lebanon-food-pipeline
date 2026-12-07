-- DuckDB warehouse schema (plan, section 7). Applied by src/load/load.py: apply_schema().
--
-- Safe to run on every pipeline run: every statement is CREATE ... IF NOT EXISTS, so applying it
-- to an existing warehouse changes nothing and never deletes data.
--
-- Keys are deterministic natural keys, never auto-numbers, so rebuilding a dimension gives every
-- row the same key again and the facts that point at it stay valid:
--   date_key       INTEGER YYYYMM                    202301
--   commodity_key  standard commodity slug           'wheat_flour'   (seeds/map_commodity.csv)
--   geo_key        'LBN' national, governorate P-code 'LB1', district P-code 'LB11',
--                  WFP market 'M' || market_id 'M1684'               (seeds/map_market.csv)
--   analysis_key   IPC period start | ipc_type        '2023-10-01|current'
--
-- No FOREIGN KEY constraints, on purpose: DuckDB refuses to replace a table that another table
-- references, which would block rebuilding dimensions with CREATE OR REPLACE. Relationships are
-- enforced by data tests T5 (fact_price) and T15 (fact_food_insecurity), both severity "stop".
--
-- Idempotent loading: dimensions and mart_* are rebuilt each run (except dim_ipc_analysis, which is
-- upserted because IPC is extracted incrementally); facts are upserted on their primary keys, writing
-- only new or changed rows, and quarantine uses INSERT OR REPLACE, so a second run changes nothing.
-- run_log, run_stage and data_test_result are the only tables that grow by design (rows per run).
--
-- Staging tables (stg_*) are created by src/transform/stg_*.py, not here.

-- ---------------------------------------------------------------------------------------------
-- Dimensions
-- ---------------------------------------------------------------------------------------------

-- One month.
CREATE TABLE IF NOT EXISTS dim_date (
    date_key      INTEGER PRIMARY KEY,            -- YYYYMM
    month_start   DATE    NOT NULL UNIQUE,
    year          INTEGER NOT NULL,
    month         INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    quarter       INTEGER NOT NULL CHECK (quarter BETWEEN 1 AND 4),
    crisis_phase  VARCHAR                         -- from seeds/crisis_events.csv
);

-- One standard commodity (several WFP names can map to one).
CREATE TABLE IF NOT EXISTS dim_commodity (
    commodity_key VARCHAR PRIMARY KEY,
    name_std      VARCHAR NOT NULL,
    category      VARCHAR,
    std_unit      VARCHAR NOT NULL CHECK (std_unit IN ('kg', 'L', 'item')),  -- D4
    in_basket     BOOLEAN NOT NULL DEFAULT FALSE,                            -- D2
    wfp_name      VARCHAR                                                    -- WFP commodity name(s)
);

-- One market, district, governorate or national row. Markets roll up to their district (D3);
-- merged IPC areas map to their governorate (D12).
CREATE TABLE IF NOT EXISTS dim_geography (
    geo_key           VARCHAR PRIMARY KEY,
    level             VARCHAR NOT NULL CHECK (level IN ('market', 'district', 'governorate', 'national')),
    market_id         INTEGER,                    -- WFP market_id, markets only
    market_name       VARCHAR,
    district_name     VARCHAR,
    district_pcode    VARCHAR,
    governorate_name  VARCHAR,
    governorate_pcode VARCHAR,
    lat               DOUBLE,
    lon               DOUBLE
);

-- One IPC analysis period (current or projection).
CREATE TABLE IF NOT EXISTS dim_ipc_analysis (
    analysis_key     VARCHAR PRIMARY KEY,         -- period_start | ipc_type
    resource_hdx_id  VARCHAR,
    period_start     DATE    NOT NULL,
    period_end       DATE    NOT NULL,
    ipc_type         VARCHAR NOT NULL
                     CHECK (ipc_type IN ('current', 'first projection', 'second projection')),
    -- No separate UNIQUE (period_start, ipc_type): analysis_key is built from them, so the primary key
    -- already guarantees it, and DuckDB cannot upsert columns that carry a UNIQUE constraint.
    CHECK (period_end >= period_start)
);

-- One year: side table joined by year only (D8), never spread over months.
CREATE TABLE IF NOT EXISTS ind_year (
    year               INTEGER PRIMARY KEY,
    cpi_inflation_pct  DOUBLE,                    -- FP.CPI.TOTL.ZG
    cpi_index_2019     DOUBLE,                    -- 2019 = 100
    official_fx        DOUBLE                     -- PA.NUS.FCRF: context only, never used to convert (D5)
);

-- ---------------------------------------------------------------------------------------------
-- Facts
-- ---------------------------------------------------------------------------------------------

-- One observed price per commodity, market and month (BR3, D6, D7).
CREATE TABLE IF NOT EXISTS fact_price (
    date_key       INTEGER NOT NULL,
    commodity_key  VARCHAR NOT NULL,
    geo_key        VARCHAR NOT NULL,              -- a market
    price_lbp_std  DOUBLE  NOT NULL CHECK (price_lbp_std > 0),   -- BR1: LBP per kg / L / item
    price_usd_std  DOUBLE  CHECK (price_usd_std > 0),            -- BR2: NULL if no market rate (T8)
    fx_rate_used   DOUBLE  CHECK (fx_rate_used > 0),             -- RTP market rate, never official
    price_raw      DOUBLE,                        -- median raw WFP price for the month
    unit_raw       VARCHAR,                       -- WFP unit before conversion
    n_obs          INTEGER NOT NULL CHECK (n_obs >= 1),          -- raw rows behind the median (D7)
    run_id         VARCHAR NOT NULL,
    loaded_at      TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (date_key, commodity_key, geo_key)                -- T1
);

-- One row per IPC area, analysis (period start + type) and phase. The key is D15's
-- (area, period start, type, phase), with period start and type carried by analysis_key.
CREATE TABLE IF NOT EXISTS fact_food_insecurity (
    analysis_key         VARCHAR NOT NULL,
    geo_key              VARCHAR NOT NULL,        -- district, governorate (merged areas) or 'LBN'
    date_key             INTEGER NOT NULL,        -- month of period start
    ipc_phase            VARCHAR NOT NULL CHECK (ipc_phase IN ('1', '2', '3', '4', '5', '3+', 'all')),  -- T11
    population_in_phase  BIGINT  CHECK (population_in_phase >= 0),
    population_analysed  BIGINT  CHECK (population_analysed >= 0),
    fraction_in_phase    DOUBLE  CHECK (fraction_in_phase BETWEEN 0 AND 1),
    source_areas         VARCHAR,                 -- IPC area name(s) behind the row; several = summed merged areas
    run_id               VARCHAR NOT NULL,
    loaded_at            TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (analysis_key, geo_key, ipc_phase)                -- T14
);
-- Added Nov 25: warehouses created before then get the column here.
ALTER TABLE fact_food_insecurity ADD COLUMN IF NOT EXISTS source_areas VARCHAR;

-- ---------------------------------------------------------------------------------------------
-- Mart (rebuilt each run by src/transform/marts.py)
-- ---------------------------------------------------------------------------------------------

-- One area per month: the chain-linked basket index (BR4), in LBP and USD, base month = 100.
-- Districts from their markets' median prices; governorates and the country = mean of their districts.
CREATE TABLE IF NOT EXISTS mart_basket_index (
    geo_key      VARCHAR NOT NULL,                -- district P-code, governorate P-code or 'LBN'
    level        VARCHAR NOT NULL CHECK (level IN ('district', 'governorate', 'national')),
    date_key     INTEGER NOT NULL,
    basket       VARCHAR NOT NULL CHECK (basket IN ('old', 'new')),   -- D2: which basket the month uses
    index_lbp    DOUBLE  CHECK (index_lbp > 0),
    index_usd    DOUBLE  CHECK (index_usd > 0),
    n_items      INTEGER NOT NULL,                -- basket items priced (fewest over the districts averaged)
    n_districts  INTEGER NOT NULL CHECK (n_districts >= 1),
    PRIMARY KEY (geo_key, date_key)
);

-- One area per IPC analysis: Phase 3+ share (BR5), governorates rolled up from their areas (BR6).
CREATE TABLE IF NOT EXISTS mart_ipc_share (
    geo_key           VARCHAR NOT NULL,
    level             VARCHAR NOT NULL CHECK (level IN ('district', 'governorate', 'national')),
    analysis_key      VARCHAR NOT NULL,
    period_start      DATE    NOT NULL,
    period_end        DATE    NOT NULL,
    ipc_type          VARCHAR NOT NULL,
    phase3plus_pop    BIGINT,
    pop_analysed      BIGINT,
    phase3plus_share  DOUBLE  CHECK (phase3plus_share BETWEEN 0 AND 1),
    n_areas           INTEGER NOT NULL,           -- areas behind the value (1 when reported directly)
    method            VARCHAR NOT NULL CHECK (method IN ('reported', 'rollup')),
    PRIMARY KEY (geo_key, analysis_key)
);

-- One district per current IPC analysis (BR5, BR7, BR8): the answer to the main question.
-- basket_* NULL when the district had no basket index during the analysis period (no WFP prices).
-- Rebuilt with marts.build() from its own definition, so columns added here reach existing warehouses.
CREATE TABLE IF NOT EXISTS mart_affordability_vs_ipc (
    district_pcode       VARCHAR NOT NULL,
    analysis_key         VARCHAR NOT NULL,
    period_start         DATE,
    period_end           DATE,
    district_name        VARCHAR,
    governorate_name     VARCHAR,
    basket_index_at_ipc  DOUBLE,                  -- BR7: mean USD index (Jan 2019 = 100) over the period
    basket_rise_pct      DOUBLE,                  -- BR8: fraction, 0.60 = +60 % since Jan 2019
    n_months             INTEGER,                 -- months of index behind BR7
    phase3plus_share     DOUBLE CHECK (phase3plus_share BETWEEN 0 AND 1),
    phase3plus_pop       BIGINT,
    pop_analysed         BIGINT,
    n_basket_items       INTEGER,                 -- fewest basket items priced in any month used
    PRIMARY KEY (district_pcode, analysis_key)
);

-- ---------------------------------------------------------------------------------------------
-- Operations
-- ---------------------------------------------------------------------------------------------

-- One row per failed row (plan, section 6). Keyed on (source, natural key, test), so a re-run that
-- finds the same problem replaces the row instead of adding a copy. Nothing is deleted silently.
CREATE TABLE IF NOT EXISTS quarantine (
    source          VARCHAR NOT NULL,             -- wfp, rtp_fx, worldbank, hapi_ipc
    natural_key     VARCHAR NOT NULL,             -- e.g. 'M1684|wheat_flour|2023-01'
    test_id         VARCHAR NOT NULL,             -- T2, T3, ...
    reason          VARCHAR NOT NULL,
    raw_values      JSON,                         -- the row as staged
    run_id          VARCHAR NOT NULL,
    quarantined_at  TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (source, natural_key, test_id)
);

-- One row per pipeline run; run_id matches the log file name (logs/pipeline_<run_id>.log).
CREATE TABLE IF NOT EXISTS run_log (
    run_id            VARCHAR PRIMARY KEY,        -- UTC time, e.g. 20261122T105157Z
    started_at        TIMESTAMP NOT NULL,
    ended_at          TIMESTAMP,
    status            VARCHAR NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    full_run          BOOLEAN NOT NULL,
    rows_extracted    BIGINT,
    rows_loaded       BIGINT,
    rows_quarantined  BIGINT,
    error             VARCHAR
);

-- One row per stage of a run (extract, staging, tests, load, watermark), written when the stage starts
-- and updated when it ends, so the dashboard can show a run's progress and where it failed.
CREATE TABLE IF NOT EXISTS run_stage (
    run_id      VARCHAR NOT NULL,                 -- run_log.run_id
    stage       VARCHAR NOT NULL,
    status      VARCHAR NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    started_at  TIMESTAMP NOT NULL,
    ended_at    TIMESTAMP,
    rows        BIGINT,                           -- the stage's main count (records extracted, rows staged...)
    detail      VARCHAR,                          -- one-line summary, or the error when failed
    PRIMARY KEY (run_id, stage)
);

-- One row per data test per run, written by the tests stage (src/quality/tests.py: save_results), also when a
-- stop test ends the run. Grows by one set of rows per run, like run_log. Read by the alerts (a warning or
-- quarantine count that grew since the previous run) and by the Health tab.
CREATE TABLE IF NOT EXISTS data_test_result (
    run_id      VARCHAR NOT NULL,                 -- run_log.run_id
    test_id     VARCHAR NOT NULL,                 -- T1 ... T15
    severity    VARCHAR NOT NULL CHECK (severity IN ('stop', 'quarantine', 'warn')),
    table_name  VARCHAR,
    failed      INTEGER NOT NULL CHECK (failed >= 0),
    passed      BOOLEAN NOT NULL,
    detail      VARCHAR,
    PRIMARY KEY (run_id, test_id, severity)       -- T15 has a quarantine half and a stop half
);

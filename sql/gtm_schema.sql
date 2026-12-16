-- GTM / product demo schema: a small B2B SaaS company's CRM, billing and product events.
-- Column names are short and a bit cryptic on purpose (amt, stg, mrr_cents), the way real
-- warehouses look, so the business glossary has to explain them. No glossary is written by hand:
-- `python -m app.catalog.draft --schema gtm` drafts one.

DROP SCHEMA IF EXISTS gtm CASCADE;
CREATE SCHEMA gtm;
SET search_path TO gtm;

CREATE TABLE acct (
    acct_id    VARCHAR(16) PRIMARY KEY,
    nm         VARCHAR(128) NOT NULL,
    seg        VARCHAR(8)   NOT NULL,          -- SMB | MM | ENT
    rgn        VARCHAR(8)   NOT NULL,          -- NA | EMEA | APAC
    created_ts TIMESTAMPTZ  NOT NULL
);

CREATE TABLE cntc (
    cntc_id    VARCHAR(16) PRIMARY KEY,
    acct_id    VARCHAR(16) NOT NULL REFERENCES acct (acct_id),
    email      VARCHAR(128) NOT NULL,
    ttl        VARCHAR(64),
    is_champ   BOOLEAN NOT NULL DEFAULT FALSE,
    created_ts TIMESTAMPTZ NOT NULL
);

CREATE TABLE opp (
    opp_id     VARCHAR(16) PRIMARY KEY,
    acct_id    VARCHAR(16) NOT NULL REFERENCES acct (acct_id),
    stg        VARCHAR(16) NOT NULL,           -- prospecting | discovery | proposal | negotiation | closed_won | closed_lost
    amt        NUMERIC(12, 2) NOT NULL,        -- USD
    close_dt   DATE NOT NULL,                  -- expected close date while open, actual once closed
    own_rep    VARCHAR(32) NOT NULL,
    src_cd     VARCHAR(8)  NOT NULL,           -- inb | outb | ptnr
    created_ts TIMESTAMPTZ NOT NULL
);

CREATE TABLE sub (
    sub_id         VARCHAR(16) PRIMARY KEY,
    acct_id        VARCHAR(16) NOT NULL REFERENCES acct (acct_id),
    plan_cd        VARCHAR(16) NOT NULL,       -- starter | growth | scale
    seat_qty       INTEGER NOT NULL,
    mrr_cents      INTEGER NOT NULL,           -- 0 while trialing or if the trial expired
    trial_start_dt DATE NOT NULL,
    start_dt       DATE,                       -- first paid day; NULL if the trial never converted
    cancel_dt      DATE,
    stat           VARCHAR(16) NOT NULL        -- trialing | expired | active | canceled
);

CREATE TABLE evt (
    evt_id   BIGINT PRIMARY KEY,
    acct_id  VARCHAR(16) NOT NULL REFERENCES acct (acct_id),
    cntc_id  VARCHAR(16) REFERENCES cntc (cntc_id),
    evt_nm   VARCHAR(32) NOT NULL,             -- signup | activation | feature_used
    feat_cd  VARCHAR(32),                      -- set when evt_nm = 'feature_used'
    evt_ts   TIMESTAMPTZ NOT NULL
);

CREATE INDEX ON opp (close_dt);
CREATE INDEX ON evt (acct_id, evt_ts);
CREATE INDEX ON evt (evt_nm);

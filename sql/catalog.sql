-- Governed business catalog. Holds only APPROVED terms; drafts live in catalog/<schema>.draft.yaml.
-- Idempotent: `python -m app.catalog.approve` runs it before every sync.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS catalog;

CREATE TABLE IF NOT EXISTS catalog.business_terms (
    id             BIGSERIAL PRIMARY KEY,
    dataset        VARCHAR(64)  NOT NULL,          -- the analytics schema the term describes, e.g. gtm
    name           VARCHAR(80)  NOT NULL,
    synonyms       TEXT[]       NOT NULL DEFAULT '{}',
    description    TEXT         NOT NULL,
    table_name     VARCHAR(64)  NOT NULL,
    column_name    VARCHAR(64),
    sql_expression TEXT         NOT NULL DEFAULT '',
    is_ambiguous   BOOLEAN      NOT NULL DEFAULT FALSE,
    readings       JSONB        NOT NULL DEFAULT '[]',   -- [{id, label, definition, sql_expression}]
    source         VARCHAR(8)   NOT NULL DEFAULT 'auto', -- auto | manual
    content_hash   VARCHAR(16)  NOT NULL,                -- re-embed only when this changes
    embedding      vector(768),                          -- gemini-embedding-001 of name + synonyms + description
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (dataset, name)
);

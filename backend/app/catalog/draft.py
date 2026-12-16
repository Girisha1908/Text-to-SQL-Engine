"""Draft a business glossary for a schema with the LLM.

    python -m app.catalog.draft --schema gtm        (run from backend/)

Reads information_schema, foreign keys and ~20 sample rows per table (read-only), asks Gemini for
business terms as Pydantic objects (one repair retry on invalid JSON), and upserts them into
catalog/<schema>.draft.yaml with status: draft. Nothing reaches the engine until it is approved.
"""

import argparse
import time
from datetime import datetime, timezone

from sqlalchemy import create_engine

from app.ask.config import get_ask_settings
from app.ask.llm import LLMClient, make_gemini, structured
from app.catalog import store
from app.catalog.introspect import Table, read_schema, schema_doc
from app.catalog.models import DraftOutput, DraftTerm

SYSTEM = (
    "You are a senior analytics engineer who writes the business glossary for a company's data warehouse. "
    "Business users (sales, marketing, customer success, product) will ask questions in their own words; "
    "your glossary maps their vocabulary onto the tables and columns."
)


def draft_prompt(tables: list[Table], schema: str) -> str:
    return (
        f"PostgreSQL schema `{schema}` (tables, columns, foreign keys and random sample rows):\n\n"
        f"{schema_doc(tables, with_samples=True)}\n\n"
        "Write the business glossary for this schema: 20-40 terms that cover\n"
        "- the metrics people ask for (e.g. totals, rates, counts, recurring revenue), each with the exact SQL\n"
        "  aggregate or expression that computes it,\n"
        "- the entities and dimensions they group or filter by, and what cryptic columns and codes mean,\n"
        "- status or stage values and lifecycle events that have business names.\n\n"
        "For each term give: name (the business name, lower case), synonyms (other words people use), "
        "description (one or two plain sentences, mention the columns), table, column (or null), and "
        "sql_expression (valid PostgreSQL over that table, using unqualified column names; for metrics the "
        "aggregate, e.g. SUM(x) / 100.0, for filters a boolean condition).\n\n"
        "Mark is_ambiguous: true only when a phrase business people commonly use has two or more reasonable "
        "readings that give materially different results (for example a 'best' / 'top' / 'biggest' entity, "
        "an 'active' or 'churned' population, a 'conversion' rate). For those give 2-4 readings, each with a "
        "snake_case id, a short label, a precise definition and its own sql_expression, and leave the "
        "term's sql_expression empty. Most terms are not ambiguous."
    )


def validate_against_schema(terms: list[DraftTerm], tables: list[Table]) -> tuple[list[DraftTerm], list[str]]:
    """Drop terms that point at a table or column that does not exist."""
    cols = {t.name: {c for c, _ in t.columns} for t in tables}
    kept, dropped = [], []
    for term in terms:
        if term.table not in cols or (term.column and term.column not in cols[term.table]):
            dropped.append(f"{term.name} ({term.table}.{term.column})")
        else:
            kept.append(term)
    return kept, dropped


def run(schema: str, llm: LLMClient, database_url: str) -> dict:
    t0 = time.perf_counter()
    tables = read_schema(create_engine(database_url), schema)
    if not tables:
        raise SystemExit(f"Schema {schema!r} has no tables (is it seeded?).")
    out = structured(llm, SYSTEM, draft_prompt(tables, schema), DraftOutput)
    terms, dropped = validate_against_schema(out.terms, tables)
    seconds = round(time.perf_counter() - t0, 1)

    path = store.yaml_path(schema)
    header, existing = store.load(path)
    entries, stats = store.merge(existing, terms)
    header.update({"schema": schema, "model": getattr(llm, "model", llm.name),
                   "drafted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "draft_seconds": seconds, "drafted_terms": len(terms), "dropped_invalid": dropped})
    store.save(path, header, entries)
    return {"seconds": seconds, "drafted": len(terms), "dropped": dropped, **stats, "path": path}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", required=True)
    args = ap.parse_args()
    s = get_ask_settings()
    r = run(args.schema, make_gemini(s), s.database_url)
    print(f"Drafted {r['drafted']} terms in {r['seconds']}s -> {r['path']}")
    print(f"  added {r['added']}, refreshed {r['refreshed']}, kept {r['kept']} (approved/edited/rejected)")
    if r["dropped"]:
        print(f"  dropped (unknown table/column): {', '.join(r['dropped'])}")
    print(f"Review it, then: python -m app.catalog.approve --schema {args.schema} [--all]")


if __name__ == "__main__":
    main()

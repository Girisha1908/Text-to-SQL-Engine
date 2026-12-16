"""Approve drafted terms and load the approved catalog into the database.

    python -m app.catalog.approve --schema gtm --all   approve every draft entry, then sync
    python -m app.catalog.approve --schema gtm         sync entries you set to status: approved by hand

Sync upserts approved entries into catalog.business_terms, removes ones no longer approved, and
embeds only entries whose content changed (batched).
"""

import argparse

from sqlalchemy import create_engine

from app.ask.config import get_ask_settings
from app.ask.llm import make_gemini
from app.catalog import store
from app.catalog.search import embed_missing


def approve_all(entries: list[store.CatalogEntry]) -> int:
    n = 0
    for e in entries:
        if e.status == "draft":
            e.status, n = "approved", n + 1
    return n


def review_stats(entries: list[store.CatalogEntry]) -> dict[str, int]:
    approved = [e for e in entries if e.status == "approved"]
    return {"total": len(entries), "approved": len(approved),
            "approved_unchanged": sum(1 for e in approved if e.source == "auto" and not e.edited),
            "edited": sum(1 for e in entries if e.edited), "rejected": sum(e.status == "rejected" for e in entries),
            "draft": sum(e.status == "draft" for e in entries)}


def run(schema: str, approve: bool, database_url: str, embedder) -> dict:
    path = store.yaml_path(schema)
    header, entries = store.load(path)
    if not entries:
        raise SystemExit(f"No catalog at {path}. Run: python -m app.catalog.draft --schema {schema}")
    newly = approve_all(entries) if approve else 0
    if newly:
        store.save(path, header, entries)
    engine = create_engine(database_url)
    store.ensure_tables(engine)
    synced = store.sync(engine, schema, entries)
    embedded = embed_missing(engine, schema, embedder)
    return {"newly_approved": newly, **review_stats(entries), **synced, "embedded": embedded}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--schema", required=True)
    ap.add_argument("--all", action="store_true", help="approve every entry still in draft")
    args = ap.parse_args()
    s = get_ask_settings()
    r = run(args.schema, args.all, s.database_url, make_gemini(s))
    print(f"Approved {r['newly_approved']} now; {r['approved']}/{r['total']} approved "
          f"({r['approved_unchanged']} unchanged from the draft, {r['edited']} edited), "
          f"{r['rejected']} rejected, {r['draft']} still draft.")
    print(f"Synced to catalog.business_terms: {r['changed']} changed, {r['removed']} removed, "
          f"{r['embedded']} embedded.")


if __name__ == "__main__":
    main()

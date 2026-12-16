"""The catalog's two homes: a YAML file people review, and the business_terms table the engine reads.

YAML (catalog/<schema>.draft.yaml) is the source of truth for review. Only entries with
status: approved are synced into catalog.business_terms; the engine never sees anything else.
"""

import json
from pathlib import Path

from sqlalchemy import Engine, text

from app.catalog.models import CatalogEntry, DraftTerm

ROOT = Path(__file__).resolve().parents[3]
CATALOG_DIR = ROOT / "catalog"
CATALOG_SQL = ROOT / "sql" / "catalog.sql"


def yaml_path(schema: str) -> Path:
    return CATALOG_DIR / f"{schema}.draft.yaml"


# --- YAML ------------------------------------------------------------------------------


def load(path: Path) -> tuple[dict, list[CatalogEntry]]:
    """(header fields, entries). A missing file is an empty catalog."""
    import yaml  # dev/CLI dependency only; the deployed API never reads YAML

    if not path.exists():
        return {}, []
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = [CatalogEntry.model_validate(t) for t in doc.pop("terms", None) or []]
    return doc, entries


def save(path: Path, header: dict, entries: list[CatalogEntry]) -> None:
    import yaml

    path.parent.mkdir(parents=True, exist_ok=True)
    order = ["name", "status", "source", "synonyms", "description", "table", "column", "sql_expression",
             "is_ambiguous", "readings", "drafted_hash"]
    terms = [{k: e.model_dump()[k] for k in order} for e in entries]
    body = yaml.safe_dump({**header, "terms": terms}, sort_keys=False, allow_unicode=True, width=110)
    note = ("# Review each entry, then set status: approved (or rejected), or run\n"
            "#   python -m app.catalog.approve --schema <schema> --all\n"
            "# Re-drafting never overwrites approved, rejected or edited entries.\n")
    path.write_text(note + body, encoding="utf-8", newline="\n")


def merge(existing: list[CatalogEntry], drafted: list[DraftTerm]) -> tuple[list[CatalogEntry], dict[str, int]]:
    """Upsert a new draft into the existing entries.

    Keeps (never overwrites) entries that are approved, rejected, written by hand or edited
    since they were drafted. Replaces untouched drafts; adds new terms; never duplicates a name.
    """
    stats = {"added": 0, "refreshed": 0, "kept": 0}
    by_key = {e.key: e for e in existing}
    result = list(existing)
    for d in drafted:
        new = CatalogEntry(**d.model_dump(), status="draft", source="auto")
        new.drafted_hash = new.content_hash()
        old = by_key.get(new.key)
        if old is None:
            result.append(new)
            by_key[new.key] = new
            stats["added"] += 1
        elif old.status == "draft" and old.source == "auto" and not old.edited:
            result[result.index(old)] = new
            by_key[new.key] = new
            stats["refreshed"] += 1
        else:
            stats["kept"] += 1
    return result, stats


# --- database ------------------------------------------------------------------------------


def ensure_tables(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(CATALOG_SQL.read_text(encoding="utf-8"))


def sync(engine: Engine, dataset: str, entries: list[CatalogEntry]) -> dict[str, int]:
    """Make catalog.business_terms hold exactly the approved entries for this dataset."""
    approved = [e for e in entries if e.status == "approved"]
    stats = {"approved": len(approved), "changed": 0, "removed": 0}
    with engine.begin() as conn:
        current = dict(conn.execute(text(
            "SELECT name, content_hash FROM catalog.business_terms WHERE dataset = :d"), {"d": dataset}).all())
        for e in approved:
            h = e.content_hash()
            if current.get(e.name) == h:
                continue
            stats["changed"] += 1
            conn.execute(text(
                "INSERT INTO catalog.business_terms (dataset, name, synonyms, description, table_name, column_name, "
                "  sql_expression, is_ambiguous, readings, source, content_hash, updated_at) "
                "VALUES (:dataset, :name, :synonyms, :description, :table, :column, :sql_expression, :is_ambiguous, "
                "  CAST(:readings AS jsonb), :source, :hash, now()) "
                "ON CONFLICT (dataset, name) DO UPDATE SET synonyms = EXCLUDED.synonyms, "
                "  description = EXCLUDED.description, table_name = EXCLUDED.table_name, "
                "  column_name = EXCLUDED.column_name, sql_expression = EXCLUDED.sql_expression, "
                "  is_ambiguous = EXCLUDED.is_ambiguous, readings = EXCLUDED.readings, source = EXCLUDED.source, "
                "  content_hash = EXCLUDED.content_hash, embedding = NULL, updated_at = now()"),
                {"dataset": dataset, "name": e.name, "synonyms": e.synonyms, "description": e.description,
                 "table": e.table, "column": e.column, "sql_expression": e.sql_expression,
                 "is_ambiguous": e.is_ambiguous, "readings": json.dumps([r.model_dump() for r in e.readings]),
                 "source": e.source, "hash": h})
        gone = [n for n in current if n not in {e.name for e in approved}]
        if gone:
            conn.execute(text("DELETE FROM catalog.business_terms WHERE dataset = :d AND name = ANY(:names)"),
                         {"d": dataset, "names": gone})
        stats["removed"] = len(gone)
    return stats


def load_approved(engine: Engine, dataset: str) -> list[CatalogEntry]:
    """Every approved term for the dataset (the 'full glossary')."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT name, synonyms, description, table_name, column_name, sql_expression, is_ambiguous, readings, "
            "source FROM catalog.business_terms WHERE dataset = :d ORDER BY name"), {"d": dataset}).mappings().all()
    return [_entry(r) for r in rows]


def _entry(r) -> CatalogEntry:
    return CatalogEntry(name=r["name"], synonyms=list(r["synonyms"] or []), description=r["description"],
                        table=r["table_name"], column=r["column_name"], sql_expression=r["sql_expression"] or "",
                        is_ambiguous=r["is_ambiguous"], readings=r["readings"] or [], source=r["source"],
                        status="approved")


"""Read a schema's structure and a few sample rows, read-only."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Engine, text

SAMPLE_ROWS = 20
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def check_ident(name: str) -> str:
    if not _IDENT.fullmatch(name):
        raise ValueError(f"Invalid identifier: {name!r}")
    return name


@dataclass
class Table:
    name: str
    columns: list[tuple[str, str]]  # (column, data type)
    foreign_keys: list[tuple[str, str, str]] = field(default_factory=list)  # (column, ref table, ref column)
    sample: list[dict] = field(default_factory=list)


def _val(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.isoformat(timespec="minutes")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str) and len(v) > 60:
        return v[:60] + "…"
    return v


def read_schema(engine: Engine, schema: str, sample_rows: int = SAMPLE_ROWS) -> list[Table]:
    schema = check_ident(schema)
    with engine.connect() as conn:
        try:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            cols = conn.execute(text(
                "SELECT table_name, column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = :s ORDER BY table_name, ordinal_position"), {"s": schema}).all()
            fks = conn.execute(text(
                "SELECT kcu.table_name, kcu.column_name, ccu.table_name, ccu.column_name "
                "FROM information_schema.table_constraints tc "
                "JOIN information_schema.key_column_usage kcu "
                "  ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema "
                "JOIN information_schema.constraint_column_usage ccu "
                "  ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema "
                "WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = :s "
                "ORDER BY 1, 2"), {"s": schema}).all()
            tables: dict[str, Table] = {}
            for t, c, typ in cols:
                tables.setdefault(t, Table(t, [])).columns.append((c, typ))
            for t, c, rt, rc in fks:
                tables[t].foreign_keys.append((c, rt, rc))
            # A fixed seed keeps the sample (and so the drafting prompt) reproducible.
            conn.exec_driver_sql("SELECT setseed(0.42)")
            for t in tables.values():
                q = f'SELECT * FROM "{schema}"."{check_ident(t.name)}" ORDER BY random() LIMIT {int(sample_rows)}'
                res = conn.exec_driver_sql(q)
                keys = list(res.keys())
                t.sample = [{k: _val(v) for k, v in zip(keys, row, strict=True)} for row in res.all()]
        finally:
            conn.rollback()
    return list(tables.values())


def schema_doc(tables: list[Table], with_samples: bool = False) -> str:
    """Compact text description of the tables, for prompts."""
    out = []
    for t in tables:
        cols = ", ".join(f"{c} {typ}" for c, typ in t.columns)
        out.append(f"{t.name}({cols})")
        for c, rt, rc in t.foreign_keys:
            out.append(f"  FK {t.name}.{c} -> {rt}.{rc}")
        if with_samples and t.sample:
            out.append(f"  sample rows ({len(t.sample)}):")
            out += [f"    {row}" for row in t.sample]
    return "\n".join(out)

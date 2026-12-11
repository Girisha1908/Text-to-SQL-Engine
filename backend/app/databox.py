"""Databox: root-cause tools for "why did X change?" questions.

The AI never writes SQL here. Metrics and dimensions are fixed lists that map to SQL
written below, and dates come from parse_period. Every query still runs through the
executor, so the SQL guard and the READ ONLY transaction apply as usual.
Business rules match the Ask engine: canceled orders are excluded except where the
metric is about cancellations.
"""

import re
import statistics
from datetime import date, timedelta

from app.ask.executor import Executor
from app.ask.periods import Period, parse_period

NOT_CANCELED = "o.order_status <> 'canceled'"

# metric -> aggregate over orders `o`; {p} is replaced by the period condition.
PERIOD_METRICS = {
    "revenue": f"SUM(o.order_value) FILTER (WHERE {NOT_CANCELED} AND {{p}})",
    "orders": f"COUNT(*) FILTER (WHERE {NOT_CANCELED} AND {{p}})",
    "aov": f"AVG(o.order_value) FILTER (WHERE {NOT_CANCELED} AND {{p}})",
    "buyers": f"COUNT(DISTINCT o.customer_id) FILTER (WHERE {NOT_CANCELED} AND {{p}})",
    "cancellation_rate": "AVG(CASE WHEN o.order_status = 'canceled' THEN 1.0 ELSE 0.0 END) FILTER (WHERE {p})",
}

# dimension -> (group-by expression, FROM clause, value of one row for "revenue")
DIMENSIONS = {
    "category": ("p.category", "order_items oi JOIN orders o USING (order_id) JOIN products p USING (product_id)",
                 "oi.quantity * oi.unit_price - oi.discount"),
    "product": ("p.product_name", "order_items oi JOIN orders o USING (order_id) JOIN products p USING (product_id)",
                "oi.quantity * oi.unit_price - oi.discount"),
    "customer": ("o.customer_id", "orders o", "o.order_value"),
    "state": ("c.customer_state", "orders o JOIN customers c USING (customer_id)", "o.order_value"),
}
MOVER_METRICS = ("revenue", "orders", "canceled_orders")
ANOMALY_METRICS = ("revenue", "orders", "aov")
Z_THRESHOLD = 3.0


# --- periods ---------------------------------------------------------------------------


def resolve_period(text: str, as_of: date) -> Period:
    """'September 2026', 'last month', or an exact range '2026-09-01 to 2026-09-12' (end included)."""
    if m := re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})\s*", text):
        start, last = date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))
        if last < start:
            raise ValueError(f"Period {text!r} ends before it starts.")
        return Period(start, last + timedelta(days=1), text.strip())
    period = parse_period(text, as_of)
    if period is None:
        raise ValueError(f"Could not read the period {text!r}. Use e.g. 'September 2026', 'last month' "
                         "or '2026-09-01 to 2026-09-12'.")
    return period


def _in(period: Period) -> str:
    return f"o.order_date >= DATE '{period.start}' AND o.order_date < DATE '{period.end}'"


def _days(period: Period) -> int:
    return (period.end - period.start).days


def period_warnings(a: Period, b: Period, as_of: date) -> list[str]:
    warnings = []
    # Calendar months differ by a day or two; only flag a real mismatch (e.g. a full month vs 12 days).
    if min(_days(a), _days(b)) < 0.9 * max(_days(a), _days(b)):
        warnings.append(f"The periods have different lengths ({_days(a)} vs {_days(b)} days); "
                        "compare equal ranges for a fair comparison.")
    for p in (a, b):
        if p.end > as_of:
            warnings.append(f"{p.describe()} is still in progress: data only runs up to {as_of - timedelta(days=1)}.")
    if a.start < b.end and b.start < a.end:
        warnings.append("The periods overlap.")
    return warnings


# --- math (pure, no database) -------------------------------------------------------------


def pct_change(a: float | None, b: float | None) -> float | None:
    if a in (None, 0) or b is None:
        return None
    return round((b - a) / a * 100, 1)


def zscores(values: list[float]) -> list[float]:
    if len(values) < 3:
        return [0.0] * len(values)
    mean, sd = statistics.mean(values), statistics.pstdev(values)
    return [0.0 if sd == 0 else (v - mean) / sd for v in values]


def _num(v) -> float | None:
    return None if v is None else round(float(v), 4)


# --- tools ------------------------------------------------------------------------------


def compare_periods(ex: Executor, as_of: date, metric: str, period_a: str, period_b: str) -> dict:
    if metric not in PERIOD_METRICS:
        raise ValueError(f"Unknown metric {metric!r}. Use one of: {', '.join(PERIOD_METRICS)}.")
    a, b = resolve_period(period_a, as_of), resolve_period(period_b, as_of)
    expr = PERIOD_METRICS[metric]
    sql = (f"SELECT {expr.format(p=_in(a))} AS a, {expr.format(p=_in(b))} AS b "
           f"FROM orders o WHERE ({_in(a)}) OR ({_in(b)})")
    va, vb = (_num(v) for v in ex.run(sql).rows[0])
    return {
        "metric": metric,
        "period_a": a.describe(), "value_a": va,
        "period_b": b.describe(), "value_b": vb,
        "change": None if va is None or vb is None else round(vb - va, 4),
        "pct_change": pct_change(va, vb),
        "warnings": period_warnings(a, b, as_of),
        "sql": sql,
    }


def top_movers(ex: Executor, as_of: date, dimension: str, period_a: str, period_b: str,
               metric: str = "revenue", limit: int = 5) -> dict:
    if dimension not in DIMENSIONS:
        raise ValueError(f"Unknown dimension {dimension!r}. Use one of: {', '.join(DIMENSIONS)}.")
    if metric not in MOVER_METRICS:
        raise ValueError(f"Unknown metric {metric!r}. Use one of: {', '.join(MOVER_METRICS)}.")
    a, b = resolve_period(period_a, as_of), resolve_period(period_b, as_of)
    key, source, line_value = DIMENSIONS[dimension]
    status = "o.order_status = 'canceled'" if metric == "canceled_orders" else NOT_CANCELED
    agg = f"SUM({line_value})" if metric == "revenue" else "COUNT(DISTINCT o.order_id)"
    limit = max(1, min(int(limit), 20))
    sql = (
        f"WITH t AS (SELECT {key} AS key, {agg} FILTER (WHERE {_in(a)}) AS a, {agg} FILTER (WHERE {_in(b)}) AS b "
        f"FROM {source} WHERE {status} AND (({_in(a)}) OR ({_in(b)})) GROUP BY 1) "
        "SELECT key, COALESCE(a, 0) AS a, COALESCE(b, 0) AS b, "
        "SUM(COALESCE(b, 0) - COALESCE(a, 0)) OVER () AS total_change "
        f"FROM t ORDER BY ABS(COALESCE(b, 0) - COALESCE(a, 0)) DESC, key LIMIT {limit}"
    )
    rows = ex.run(sql).rows
    total = _num(rows[0][3]) if rows else 0.0
    movers = [{
        "key": k, "value_a": _num(va), "value_b": _num(vb), "change": _num(vb - va),
        # Share of the overall change this key explains: the core of a root-cause answer.
        "share_of_total_change_pct": None if not total else round(float(vb - va) / total * 100, 1),
    } for k, va, vb, _ in rows]
    warnings = period_warnings(a, b, as_of)
    if metric != "revenue" and dimension in ("category", "product"):
        warnings.append("An order with items in several categories/products counts once for each of them.")
    return {"dimension": dimension, "metric": metric, "period_a": a.describe(), "period_b": b.describe(),
            "total_change": total, "movers": movers, "warnings": warnings, "sql": sql}


def find_anomalies(ex: Executor, as_of: date, period: str, metric: str = "revenue",
                   granularity: str = "day") -> dict:
    if metric not in ANOMALY_METRICS:
        raise ValueError(f"Unknown metric {metric!r}. Use one of: {', '.join(ANOMALY_METRICS)}.")
    if granularity not in ("day", "week"):
        raise ValueError("granularity must be 'day' or 'week'.")
    p = resolve_period(period, as_of)
    bucket = "CAST(o.order_date AS DATE)" if granularity == "day" else "CAST(date_trunc('week', o.order_date) AS DATE)"
    sql = (f"SELECT {bucket} AS bucket, {PERIOD_METRICS[metric].format(p='TRUE')} AS value "
           f"FROM orders o WHERE {_in(p)} GROUP BY 1 ORDER BY 1")
    result = ex.run(sql)
    # Days with no orders are missing from the result; for counts and sums they are real zeros.
    by_bucket = {str(r[0]): float(r[1] or 0) for r in result.rows}
    if granularity == "day" and metric != "aov":
        last = min(p.end, as_of)
        by_bucket = {str(p.start + timedelta(days=i)): by_bucket.get(str(p.start + timedelta(days=i)), 0.0)
                     for i in range((last - p.start).days)}
    buckets, values = list(by_bucket), list(by_bucket.values())
    z = zscores(values)
    anomalies = [{"bucket": k, "value": round(v, 2), "z_score": round(s, 1), "direction": "high" if s > 0 else "low"}
                 for k, v, s in zip(buckets, values, z) if abs(s) >= Z_THRESHOLD]
    warnings = ["Result was cut at the row limit; use granularity='week' or a shorter period."] if result.truncated else []
    if len(values) < 7:
        warnings.append(f"Only {len(values)} {granularity}s of data: too few to judge what is unusual.")
    return {
        "metric": metric, "period": p.describe(), "granularity": granularity,
        "typical": {"mean": round(statistics.mean(values), 2) if values else None,
                    "stdev": round(statistics.pstdev(values), 2) if values else None},
        "threshold_z": Z_THRESHOLD, "anomalies": anomalies, "warnings": warnings, "sql": sql,
    }

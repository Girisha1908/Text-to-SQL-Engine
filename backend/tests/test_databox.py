"""Tests for the Databox root-cause tools. No database: a fake executor returns canned rows."""

from datetime import date

import pytest

from app import databox
from app.ask.executor import QueryResult
from app.ask.sql_guard import check_sql

AS_OF = date(2026, 10, 13)


class FakeExecutor:
    def __init__(self, rows, truncated=False):
        self.rows, self.truncated, self.sql = rows, truncated, []

    def run(self, sql: str) -> QueryResult:
        self.sql.append(check_sql(sql))  # every generated query must pass the real guard
        return QueryResult(columns=[], rows=self.rows, truncated=self.truncated)


# --- periods and math -------------------------------------------------------------------


def test_resolve_period_accepts_phrases_and_exact_ranges():
    assert databox.resolve_period("September 2026", AS_OF).start == date(2026, 9, 1)
    p = databox.resolve_period("2026-09-01 to 2026-09-12", AS_OF)
    assert (p.start, p.end) == (date(2026, 9, 1), date(2026, 9, 13))  # end included -> exclusive


@pytest.mark.parametrize("text", ["sometime", "2026-09-12 to 2026-09-01"])
def test_resolve_period_rejects_bad_input(text):
    with pytest.raises(ValueError):
        databox.resolve_period(text, AS_OF)


def test_pct_change():
    assert databox.pct_change(100, 169) == 69.0
    assert databox.pct_change(0, 5) is None


def test_zscores_flag_the_outlier():
    # With n values one outlier can reach at most z = (n-1)/sqrt(n), so a month of days is needed.
    z = databox.zscores([10, 11, 9, 10, 12, 9, 10, 11] * 3 + [100])
    assert z[-1] > databox.Z_THRESHOLD and all(abs(v) < 1 for v in z[:-1])


# --- compare_periods ----------------------------------------------------------------------


def test_compare_periods_reports_change_and_excludes_cancellations():
    ex = FakeExecutor([[34966.0, 59142.0]])
    r = databox.compare_periods(ex, AS_OF, "revenue", "August 2026", "September 2026")
    assert (r["value_a"], r["value_b"], r["pct_change"]) == (34966.0, 59142.0, 69.1)
    assert "DATE '2026-08-01'" in ex.sql[0] and "DATE '2026-10-01'" in ex.sql[0]
    assert "order_status <> 'canceled'" in ex.sql[0]
    assert r["warnings"] == []  # 31 vs 30 days is close enough


def test_compare_periods_warns_about_a_period_in_progress():
    r = databox.compare_periods(FakeExecutor([[1, 2]]), AS_OF, "orders", "last month", "this month")
    assert any("still in progress" in w for w in r["warnings"])
    assert any("different lengths (30 vs 13 days)" in w for w in r["warnings"])


def test_compare_periods_rejects_unknown_metric():
    with pytest.raises(ValueError):
        databox.compare_periods(FakeExecutor([[1, 2]]), AS_OF, "DROP TABLE orders", "August 2026", "September 2026")


# --- top_movers ------------------------------------------------------------------------------


def test_top_movers_computes_share_of_total_change():
    rows = [["Electronics", 100.0, 300.0, 150.0], ["Fashion", 100.0, 50.0, 150.0]]
    r = databox.top_movers(FakeExecutor(rows), AS_OF, "category", "August 2026", "September 2026")
    assert r["movers"][0]["key"] == "Electronics"
    assert [m["share_of_total_change_pct"] for m in r["movers"]] == [133.3, -33.3]
    assert r["movers"][1]["change"] == -50.0


def test_top_movers_counts_cancellations_for_cancellation_questions():
    ex = FakeExecutor([])
    databox.top_movers(ex, AS_OF, "state", "August 2026", "September 2026", metric="canceled_orders")
    assert "o.order_status = 'canceled'" in ex.sql[0]


def test_top_movers_rejects_unknown_dimension():
    with pytest.raises(ValueError):
        databox.top_movers(FakeExecutor([]), AS_OF, "password", "August 2026", "September 2026")


# --- find_anomalies -----------------------------------------------------------------------


def test_find_anomalies_flags_the_spike_day_and_fills_empty_days():
    rows = [[f"2026-09-{d:02d}", 2000.0] for d in range(1, 31) if d not in (5, 18)] + [["2026-09-18", 20000.0]]
    r = databox.find_anomalies(FakeExecutor(rows), AS_OF, "September 2026")
    assert [a["bucket"] for a in r["anomalies"]] == ["2026-09-18"]
    assert r["anomalies"][0]["direction"] == "high"


def test_find_anomalies_warns_when_truncated():
    r = databox.find_anomalies(FakeExecutor([["2026-01-05", 1.0]], truncated=True), AS_OF, "2026", granularity="week")
    assert any("row limit" in w for w in r["warnings"])

"""Create and seed the `gtm` schema: a small B2B SaaS company's CRM, billing and product events.

Deterministic: the same seed always produces the same rows. Data runs from 2025-11-01 up to the
day before ANCHOR (the demo "today", the same as the shop dataset).

Planted so that "best account" really has three different answers:
  Northwind Labs   highest MRR (scale plan)
  Bigseat Retail   most seats (a large starter plan)
  Busybee Studio   most product activity (feature_used events)

Usage (from the repo root):  python scripts/seed_gtm_demo.py
"""

from __future__ import annotations

import random
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import create_engine, text  # noqa: E402

ANCHOR = date(2026, 10, 13)
START = date(2025, 11, 1)
SCHEMA_SQL = ROOT / "sql" / "gtm_schema.sql"
TABLES = ("acct", "cntc", "opp", "sub", "evt")

SEAT_PRICE_CENTS = {"starter": 1500, "growth": 3500, "scale": 6000}
PLAN_MIX = {"SMB": {"starter": 7, "growth": 3}, "MM": {"starter": 2, "growth": 6, "scale": 2},
            "ENT": {"growth": 3, "scale": 7}}
SEATS = {"SMB": (3, 25), "MM": (20, 80), "ENT": (60, 120)}
DEAL_SIZE = {"SMB": (2_000, 15_000), "MM": (15_000, 60_000), "ENT": (60_000, 250_000)}
OPEN_STAGES = ["prospecting", "discovery", "proposal", "negotiation"]
REPS = ["ana.r", "ben.k", "chloe.m", "dev.p", "eli.s"]
TITLES = ["VP Sales", "RevOps Manager", "Head of Product", "Data Analyst", "CFO", "Engineer", "Founder"]
FEATURES = {"dashboards": 35, "exports": 25, "alerts": 20, "api": 12, "sso": 8}
FIRST = ["Blue", "North", "Silver", "Bright", "Red", "Green", "Swift", "Iron", "Clear", "Open", "Prime", "True"]
SECOND = ["Harbor", "Pine", "Wave", "Forge", "Field", "Stone", "Peak", "Grid", "Path", "Leaf", "Bay", "Arc"]
KIND = ["Labs", "Systems", "Health", "Logistics", "Media", "Finance", "Retail", "Cloud", "Analytics", "Foods"]

PLANTED = [  # name, seg, plan, seats, created, feature events per week
    ("Northwind Labs", "ENT", "scale", 140, date(2026, 1, 12), 4),
    ("Bigseat Retail", "ENT", "starter", 420, date(2026, 2, 3), 3),
    ("Busybee Studio", "MM", "growth", 60, date(2026, 1, 20), 30),
]


def _ts(rng: random.Random, day: date) -> datetime:
    return datetime(day.year, day.month, day.day, rng.randint(7, 20), rng.randint(0, 59), tzinfo=timezone.utc)


def _pick(rng: random.Random, weights: dict[str, int]) -> str:
    return rng.choices(list(weights), list(weights.values()))[0]


def build_dataset(seed: int = 7) -> dict[str, list[dict]]:
    rng = random.Random(seed)
    last_day = ANCHOR - timedelta(days=1)
    span = (last_day - START).days
    data: dict[str, list[dict]] = {t: [] for t in TABLES}
    names: set[str] = {p[0] for p in PLANTED}

    accounts = []
    for _ in range(260):
        while (nm := f"{rng.choice(FIRST)}{rng.choice(SECOND).lower()} {rng.choice(KIND)}") in names:
            pass
        names.add(nm)
        seg = rng.choices(["SMB", "MM", "ENT"], [60, 30, 10])[0]
        # Growth: more sign-ups in later months.
        created = START + timedelta(days=int(span * rng.random() ** 0.8))
        accounts.append((nm, seg, None, None, created, None))
    accounts += [(n, s, p, q, c, w) for n, s, p, q, c, w in PLANTED]

    evt_id = 0
    for i, (nm, seg, plan, seats, created, weekly) in enumerate(accounts, start=1):
        planted = plan is not None
        acct_id = f"A{i:04d}"
        data["acct"].append({"acct_id": acct_id, "nm": nm, "seg": seg,
                             "rgn": rng.choices(["NA", "EMEA", "APAC"], [55, 30, 15])[0],
                             "created_ts": _ts(rng, created)})
        domain = nm.lower().replace(" ", "") + ".com"
        contacts = []
        for j in range(rng.randint(1, 3) + (2 if seg == "ENT" else 0)):
            cid = f"C{i:04d}{j}"
            contacts.append(cid)
            data["cntc"].append({"cntc_id": cid, "acct_id": acct_id, "email": f"user{j + 1}@{domain}",
                                 "ttl": rng.choice(TITLES), "is_champ": j == 0 and rng.random() < 0.6,
                                 "created_ts": _ts(rng, min(created + timedelta(days=rng.randint(0, 20)), last_day))})

        # --- product events and trial -> paid ---------------------------------------
        def event(name: str, day: date, feat: str | None = None, acct_id: str = acct_id,
                  contacts: list[str] = contacts) -> None:
            nonlocal evt_id
            evt_id += 1
            data["evt"].append({"evt_id": evt_id, "acct_id": acct_id, "cntc_id": rng.choice(contacts),
                                "evt_nm": name, "feat_cd": feat, "evt_ts": _ts(rng, day)})

        event("signup", created)
        activated_on = None
        if planted or rng.random() < 0.55:
            activated_on = created + timedelta(days=rng.randint(1, 10))
            if activated_on <= last_day:
                event("activation", activated_on)
            else:
                activated_on = None

        trial_end = created + timedelta(days=14)
        plan = plan or _pick(rng, PLAN_MIX[seg])
        seats = seats or rng.randint(*SEATS[seg])
        start_dt = cancel_dt = None
        if trial_end > last_day:
            stat, mrr = "trialing", 0
        elif planted or rng.random() < (0.65 if activated_on else 0.12):
            start_dt, mrr, stat = trial_end, seats * SEAT_PRICE_CENTS[plan], "active"
            if not planted and rng.random() < 0.3 and (last_day - start_dt).days > 30:
                cancel_dt = start_dt + timedelta(days=rng.randint(30, (last_day - start_dt).days))
                stat = "canceled"
        else:
            stat, mrr = "expired", 0
        data["sub"].append({"sub_id": f"S{i:04d}", "acct_id": acct_id, "plan_cd": plan, "seat_qty": seats,
                            "mrr_cents": mrr, "trial_start_dt": created, "start_dt": start_dt,
                            "cancel_dt": cancel_dt, "stat": stat})

        # Feature usage: busy while paying (or trialing), quiet otherwise.
        use_until = cancel_dt or (last_day if stat in ("active", "trialing") else trial_end)
        day = created + timedelta(days=1)
        while day <= min(use_until, last_day):
            per_week = weekly if weekly is not None else (rng.randint(2, 7) if activated_on else rng.randint(0, 1))
            for _ in range(per_week):
                d = day + timedelta(days=rng.randint(0, 6))
                if d <= min(use_until, last_day):
                    event("feature_used", d, _pick(rng, FEATURES))
            day += timedelta(days=7)

        # --- deals ---------------------------------------------------------------------
        deals = 1 if rng.random() < 0.75 else 0
        deals += 1 if stat == "active" and rng.random() < 0.3 else 0  # expansion
        for k in range(deals):
            opened = min(created + timedelta(days=rng.randint(0, 40) + 60 * k), last_day)
            close = opened + timedelta(days=rng.randint(15, 90))
            if close <= last_day:
                stg = "closed_won" if rng.random() < 0.4 else "closed_lost"
            else:
                stg = rng.choice(OPEN_STAGES)
            lo, hi = DEAL_SIZE[seg]
            data["opp"].append({"opp_id": f"O{i:04d}{k}", "acct_id": acct_id, "stg": stg,
                                "amt": Decimal(rng.randrange(lo, hi, 250)), "close_dt": close,
                                "own_rep": rng.choice(REPS), "src_cd": rng.choices(["inb", "outb", "ptnr"], [50, 35, 15])[0],
                                "created_ts": _ts(rng, opened)})
    return data


def seed(database_url: str, seed_value: int = 7) -> dict[str, int]:
    """Recreate the gtm schema and load the dataset. Returns row counts."""
    data = build_dataset(seed_value)
    engine = create_engine(database_url)
    with engine.begin() as conn:
        conn.exec_driver_sql(SCHEMA_SQL.read_text(encoding="utf-8"))
        conn.exec_driver_sql("SET search_path TO gtm")
        for table in TABLES:
            rows = data[table]
            cols = list(rows[0])
            conn.execute(
                text(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"),
                rows,
            )
    engine.dispose()
    return {t: len(r) for t, r in data.items()}


if __name__ == "__main__":
    from app.ask.config import get_ask_settings

    counts = seed(get_ask_settings().database_url)
    print("Seeded gtm:", ", ".join(f"{t}={n}" for t, n in counts.items()))

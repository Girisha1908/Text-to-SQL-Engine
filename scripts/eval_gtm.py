"""Evaluate the catalog-backed engine on the GTM dataset: full glossary in the prompt vs pgvector top-8.

For each of the 20 questions in eval/gtm_cases.json, and for each arm:
  full : every approved catalog term goes into the prompt
  top8 : only the 8 terms closest in meaning to the question (pgvector)
If the engine asks a clarifying question, a simulated user answers with the case's intent.
A run is correct when its result matches the hand-written gold SQL (same rules as the shop eval).

Gemini calls are recorded once and replayed by default, so this runs without an API key:
  python scripts/eval_gtm.py              # replay eval/gtm_cassette.json
  python scripts/eval_gtm.py --record     # call Gemini (needs GEMINI_API_KEY) and re-record
  python scripts/eval_gtm.py --reseed     # rebuild the gtm schema first
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text  # noqa: E402

from app.ask.config import get_ask_settings  # noqa: E402
from app.ask.executor import PostgresExecutor  # noqa: E402
from app.ask.llm import make_gemini  # noqa: E402
from app.ask.replay import Cassette  # noqa: E402
from app.ask.schemas import AskRequest, ResolvedTerm  # noqa: E402
from app.catalog import store  # noqa: E402
from app.catalog.approve import review_stats  # noqa: E402
from app.catalog.engine import CatalogEngine  # noqa: E402
from app.catalog.models import term_key  # noqa: E402
from app.catalog.search import embed_missing  # noqa: E402
from scripts.eval_ask import results_match  # noqa: E402
from scripts.report import REPORT, write_section  # noqa: E402

CASES = ROOT / "eval" / "gtm_cases.json"
CASSETTE = ROOT / "eval" / "gtm_cassette.json"
RAW = ROOT / "data" / "gtm_eval.json"
ARMS = ("full", "top8")


def run_case(engine: CatalogEngine, case: dict) -> tuple:
    """Ask, answering clarifying questions as the simulated user. Returns (response, asked, prompt chars, terms)."""
    asked, clar = [], []
    resp = engine.ask(AskRequest(question=case["question"], dataset="gtm"))
    chars, terms = engine.last_prompt_chars, engine.last_terms
    for _ in range(2):
        if resp.status != "needs_clarification":
            break
        for c in resp.clarifications:
            asked.append(c.term)
            option = case.get("intent", {}).get(c.term) or c.options[0].id
            clar.append(ResolvedTerm(term=c.term, option_id=option))
        resp = engine.ask(AskRequest(question=case["question"], dataset="gtm", clarifications=clar))
    return resp, asked, chars, terms


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="call Gemini and re-record the cassette")
    ap.add_argument("--reseed", action="store_true")
    args = ap.parse_args()

    s = get_ask_settings()
    if args.reseed:
        from scripts.seed_gtm_demo import seed
        print("Seeded:", seed(s.database_url))
    llm = Cassette(CASSETTE, inner=make_gemini(s) if args.record else None)
    spec = json.loads(CASES.read_text(encoding="utf-8"))
    as_of = date.fromisoformat(spec["as_of"])
    db = create_engine(s.database_url)

    # Load the approved catalog and (re-)embed it through the cassette, so replay is self-contained.
    header, entries = store.load(store.yaml_path("gtm"))
    store.ensure_tables(db)
    store.sync(db, "gtm", entries)
    with db.begin() as conn:
        conn.execute(text("UPDATE catalog.business_terms SET embedding = NULL WHERE dataset = 'gtm'"))
    embed_missing(db, "gtm", llm)
    vocabulary = {term_key(w) for e in entries if e.status == "approved" for w in [e.name, *e.synonyms]}

    executor = PostgresExecutor(db, "gtm", 1000, 30000)
    records = []
    for case in spec["cases"]:
        gold = executor.run(case["gold_sql"])
        rec = {"id": case["id"], "kind": case["kind"], "question": case["question"],
               "synonym_in_glossary": term_key(case.get("synonym", "")) in vocabulary if case.get("synonym") else None}
        for arm in ARMS:
            engine = CatalogEngine(executor, db, "gtm", as_of, llm, retrieval=arm, cache=False)
            resp, asked, chars, terms = run_case(engine, case)
            rec[arm] = {"ok": resp.status == "answered" and results_match(gold, resp.columns, resp.rows,
                                                                         case.get("match_columns")),
                        "status": resp.status, "asked": asked, "prompt_chars": chars, "terms": terms,
                        "sql": resp.sql, "detail": resp.detail, "rows": resp.rows[:3]}
        rec["gold"] = gold.rows[:3]
        records.append(rec)
        print(f"{case['id']}  " + "  ".join(f"{a}={'OK ' if rec[a]['ok'] else 'BAD'} asked={','.join(rec[a]['asked']) or '-'}"
                                            for a in ARMS))
    llm.save()
    write_report(records, header, review_stats(entries), as_of, llm.model)
    RAW.parent.mkdir(parents=True, exist_ok=True)
    RAW.write_text(json.dumps(records, indent=2, default=str), encoding="utf-8")
    print(f"\nReport: {REPORT.relative_to(ROOT)}   Raw: {RAW.relative_to(ROOT)}")


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "n/a"


def write_report(records: list[dict], header: dict, review: dict, as_of: date, model: str | None) -> None:
    def ok(arm: str, kind: str | None = None) -> str:
        rs = [r for r in records if kind is None or r["kind"] == kind]
        return _pct(sum(r[arm]["ok"] for r in rs), len(rs))

    amb = [r for r in records if r["kind"] == "ambiguous"]
    clear = [r for r in records if r["kind"] != "ambiguous"]

    def asked(arm: str, rs: list[dict]) -> str:
        return _pct(sum(bool(r[arm]["asked"]) for r in rs), len(rs))

    def chars(arm: str) -> str:
        n = sum(r[arm]["prompt_chars"] for r in records) / len(records)
        return f"{n:,.0f} chars (~{n / 4:,.0f} tokens)"

    lines = [
        "## GTM dataset: self-serve answers from an auto-drafted glossary",
        "",
        f"> Generated by `scripts/eval_gtm.py` on {datetime.now():%Y-%m-%d %H:%M} · generator: **{model}** + "
        f"approved catalog · as-of date: {as_of} · {len(records)} questions "
        f"({sum(r['kind'] == 'clear' for r in records)} clear, {sum(r['kind'] == 'synonym' for r in records)} "
        f"using words not in the glossary, {len(amb)} ambiguous) · replayed from `eval/gtm_cassette.json`",
        "",
        "### a) Drafting and review",
        "",
        f"- Drafted **{header.get('drafted_terms', '?')} terms in {header.get('draft_seconds', '?')} s** "
        f"from information_schema, foreign keys and 20 sample rows per table ({header.get('model', '?')}); "
        f"{len(header.get('dropped_invalid') or [])} dropped for pointing at a missing column.",
        f"- Approved: {review['approved']}/{review['total']} · approved unchanged: **{review['approved_unchanged']}** · "
        f"edited: {review['edited']} · rejected: {review['rejected']}.",
        "  \"Unchanged\" means the entry's content still matches the draft. Bulk `approve --all` counts every entry as "
        "unchanged, so this number only means something after someone reviews the YAML.",
        "",
        "### b) Full glossary in the prompt vs pgvector top-8",
        "",
        "| | Full glossary | pgvector top-8 |",
        "|---|---|---|",
        f"| **All questions** | {ok('full')} | {ok('top8')} |",
        f"| Clear questions | {ok('full', 'clear')} | {ok('top8', 'clear')} |",
        f"| Words not in the glossary | {ok('full', 'synonym')} | {ok('top8', 'synonym')} |",
        f"| Ambiguous (after clarifying) | {ok('full', 'ambiguous')} | {ok('top8', 'ambiguous')} |",
        f"| Avg. prompt size | {chars('full')} | {chars('top8')} |",
        "",
        "### c) Clarification",
        "",
        "| | Full glossary | pgvector top-8 |",
        "|---|---|---|",
        f"| Asked on ambiguous questions | {asked('full', amb)} | {asked('top8', amb)} |",
        f"| Asked on clear questions (over-asking) | {asked('full', clear)} | {asked('top8', clear)} |",
        "",
        "### Per question",
        "",
        "| id | kind | question | full | top-8 | asked (top-8) |",
        "|---|---|---|---|---|---|",
    ]
    mark = lambda r: "✅" if r["ok"] else f"❌ {'' if r['status'] == 'answered' else r['status']}".strip()  # noqa: E731
    for r in records:
        lines.append(f"| {r['id']} | {r['kind']} | {r['question']} | {mark(r['full'])} | {mark(r['top8'])} | "
                     f"{', '.join(r['top8']['asked']) or '—'} |")
    lines += ["", "Raw SQL for every run: `data/gtm_eval.json` (git-ignored)."]
    write_section("gtm", "\n".join(lines))


if __name__ == "__main__":
    main()

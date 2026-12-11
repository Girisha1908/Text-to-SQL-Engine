"""Databox MCP server: lets an AI assistant ask the Ask Your Data engine questions and
investigate why a number changed.

Run: python backend/mcp_server.py   (speaks MCP over stdin/stdout, so never print() here)
"""

import os
from datetime import date
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

from app import databox
from app.ask import glossary
from app.ask.config import get_ask_settings
from app.ask.engine import AskEngine
from app.ask.executor import Executor, get_executor
from app.ask.llm import SCHEMA_DOC, make_llm
from app.ask.schemas import AskRequest, ResolvedTerm

# Read by the AI host when it connects: how the tools fit together.
INSTRUCTIONS = """\
Databox answers questions about a shop's sales data (read-only).
- "What" questions (a number, a list, a top-N): use ask_database.
- "Why" questions (why did revenue drop/jump, why are cancellations up): investigate step by step:
  1. compare_periods to size the change (prefer equal-length periods),
  2. top_movers by category, product, customer and state to find what drove it,
  3. find_anomalies on the period to spot unusual days,
  4. ask_database for one targeted follow-up if needed.
  Then answer with numbers, and say plainly what the data cannot show (there is no inventory,
  returns, delivery or marketing data).
"""

# The name is what the AI host shows for this server.
mcp = FastMCP("databox", instructions=INSTRUCTIONS)


def get_engine() -> AskEngine:
    # Same wiring as backend/app/api/ask.py. Tests replace this with a fake executor.
    s = get_ask_settings()
    return AskEngine(get_executor(), s.as_of, make_llm(s))


def get_data() -> tuple[Executor, date]:
    # What the Databox tools need: the read-only executor and "today". Tests replace this too.
    return get_executor(), get_ask_settings().as_of


# @mcp.tool() registers the function. FastMCP turns its name, type hints and
# docstring into the tool description the AI reads before deciding to call it.
@mcp.tool()
def ask_database(question: str, clarifications: list[ResolvedTerm] | None = None) -> dict:
    """Answer a business question about the shop's data (customers, orders, products, payments).

    Before calling: if the question uses a vague word that is not in the glossary
    (resource glossary://terms), such as "loyal", "profitable", "engaged" or "at risk", do not
    guess. Ask the user what they mean, offering 2-3 concrete readings (e.g. loyal = most orders,
    most money spent, or customer for the longest time), then call with a concrete question.

    Returns a dict with a `status`:
    - "needs_clarification": the question is ambiguous (e.g. "best customer" could mean
      revenue, orders or frequency). Do NOT guess. Show the user each item in `clarifications`
      with its options' labels and definitions, ask which they mean, then call this tool again
      with the same question and clarifications=[{"term": <term>, "option_id": <chosen id>}].
    - "answered": `sql`, `columns` and `rows` hold the result; `assumptions` lists what was assumed.
      Tell the user the answer and mention the assumptions.
    - "unsupported", "rejected" or "error": explain `detail` to the user.

    The database is read-only: only SELECT queries ever run.
    """
    # None instead of [] as the default: a mutable default would be shared between calls.
    req = AskRequest(question=question, clarifications=clarifications or [])
    return get_engine().ask(req).model_dump()


@mcp.tool()
def describe_schema() -> str:
    """Describe the tables and columns available to ask_database. Use it to see what questions can be answered."""
    return SCHEMA_DOC


@mcp.tool()
def compare_periods(metric: Literal["revenue", "orders", "aov", "buyers", "cancellation_rate"],
                    period_a: str, period_b: str) -> dict:
    """Compare one metric between two periods. First step of any "why did X change?" question.

    Periods: "September 2026", "last month", "this month", or an exact range
    "2026-09-01 to 2026-09-12" (end included). aov = average order value; buyers = distinct
    customers who ordered. Read `warnings`: a period still in progress or of a different length
    makes the comparison unfair, so re-run with equal date ranges.
    """
    return databox.compare_periods(*get_data(), metric, period_a, period_b)


@mcp.tool()
def top_movers(dimension: Literal["category", "product", "customer", "state"], period_a: str, period_b: str,
               metric: Literal["revenue", "orders", "canceled_orders"] = "revenue", limit: int = 5) -> dict:
    """Find which categories, products, customers or states changed the most between two periods.

    Each mover has `share_of_total_change_pct`: how much of the overall change it explains
    (e.g. one customer explaining 70% of a revenue jump is the root cause, not a trend).
    Try several dimensions; use metric="canceled_orders" for cancellation questions.
    """
    return databox.top_movers(*get_data(), dimension, period_a, period_b, metric, limit)


@mcp.tool()
def find_anomalies(period: str, metric: Literal["revenue", "orders", "aov"] = "revenue",
                   granularity: Literal["day", "week"] = "day") -> dict:
    """List days (or weeks) in a period whose value is unusually far from the typical level (|z-score| >= 3).

    Use it to tell a one-off spike or drop (one big order, one bad day) from a steady trend.
    """
    return databox.find_anomalies(*get_data(), period, metric, granularity)


@mcp.resource("glossary://terms")
def glossary_terms() -> str:
    """The ambiguous business terms ask_database already knows, and what each option means."""
    return "\n\n".join(
        f"{t.id}: {t.prompt}\n" + "\n".join(f"  - {o.id}: {o.label} ({o.definition})" for o in t.options)
        for t in glossary.TERMS
    )


@mcp.prompt()
def investigate_change(question: str) -> str:
    """A ready-made checklist for a "why did this number change?" investigation."""
    return (f"Investigate: {question}\n\n"
            "1. compare_periods to size the change, with equal-length periods.\n"
            "2. top_movers by category, customer, product and state; note each share_of_total_change_pct.\n"
            "3. find_anomalies on the later period to check for one-off days.\n"
            "4. ask_database for one targeted follow-up if needed.\n"
            "Finish with: the main cause (with numbers), anything secondary, and what the data cannot tell us.")


if __name__ == "__main__":
    # Settings look for .env in the current folder or its parent; start in backend/ so the
    # repo's .env is found no matter where the AI host launches us from.
    os.chdir(Path(__file__).resolve().parent)
    mcp.run(transport="stdio")

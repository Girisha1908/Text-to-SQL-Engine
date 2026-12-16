"""Ask Your Data MCP server: lets an AI assistant ask the engine questions about the data.

Run: python backend/mcp_server.py   (speaks MCP over stdin/stdout, so never print() here)
"""

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from app.ask import glossary
from app.ask.config import get_ask_settings
from app.ask.engine import AskEngine
from app.ask.executor import get_executor
from app.ask.llm import SCHEMA_DOC, make_llm
from app.ask.schemas import AskRequest, ResolvedTerm

# The name is what the AI host shows for this server.
mcp = FastMCP("ask-your-data")


def get_engine() -> AskEngine:
    # Same wiring as backend/app/api/ask.py. Tests replace this with a fake executor.
    s = get_ask_settings()
    return AskEngine(get_executor(), s.as_of, make_llm(s))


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


@mcp.resource("glossary://terms")
def glossary_terms() -> str:
    """The ambiguous business terms ask_database already knows, and what each option means."""
    return "\n\n".join(
        f"{t.id}: {t.prompt}\n" + "\n".join(f"  - {o.id}: {o.label} ({o.definition})" for o in t.options)
        for t in glossary.TERMS
    )


if __name__ == "__main__":
    # Settings look for .env in the current folder or its parent; start in backend/ so the
    # repo's .env is found no matter where the AI host launches us from.
    os.chdir(Path(__file__).resolve().parent)
    mcp.run(transport="stdio")

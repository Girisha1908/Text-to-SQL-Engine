"""Tests for the MCP server tools. No database or AI host needed: the engine gets a fake executor."""

import json
from datetime import date

import pytest

import mcp_server
from app.ask.engine import AskEngine
from app.ask.executor import QueryResult
from app.ask.sql_guard import check_sql

AS_OF = date(2026, 10, 13)
Q = "Show me last month's best customer."


class FakeExecutor:
    def __init__(self):
        self.sql: list[str] = []

    def run(self, sql: str) -> QueryResult:
        self.sql.append(check_sql(sql))
        return QueryResult(columns=["x"], rows=[[1]], truncated=False)


class FakeLLM:
    name = "fake"

    def __init__(self, replies: list[str]):
        self.replies = replies

    def complete_json(self, system: str, user: str) -> str:
        return self.replies.pop(0)


@pytest.fixture
def executor(monkeypatch):
    ex = FakeExecutor()
    monkeypatch.setattr(mcp_server, "get_engine", lambda: AskEngine(ex, AS_OF))
    return ex


def test_ambiguous_question_needs_clarification(executor):
    resp = mcp_server.ask_database(Q)
    assert resp["status"] == "needs_clarification"
    assert [o["id"] for o in resp["clarifications"][0]["options"]] == ["revenue", "orders", "frequency"]
    assert executor.sql == []  # nothing ran before the user chose


def test_sending_the_choice_answers(executor):
    resp = mcp_server.ask_database(Q, clarifications=[{"term": "best_customer", "option_id": "orders"}])
    assert resp["status"] == "answered"
    assert resp["interpretation"] == {"best_customer": "orders"}
    assert resp["rows"] == [[1]]


def test_write_attempt_is_rejected(monkeypatch):
    ex = FakeExecutor()
    llm = FakeLLM([json.dumps({"sql": "DELETE FROM orders"})])
    monkeypatch.setattr(mcp_server, "get_engine", lambda: AskEngine(ex, AS_OF, llm))
    resp = mcp_server.ask_database("Delete all orders placed last month")
    assert resp["status"] == "rejected"
    assert ex.sql == []  # the DELETE never reached the database


def test_describe_schema_lists_tables():
    assert "orders(" in mcp_server.describe_schema()


def test_tools_and_resource_are_registered():
    import asyncio

    tools = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert tools == {"ask_database", "describe_schema"}
    assert "best_customer" in mcp_server.glossary_terms()

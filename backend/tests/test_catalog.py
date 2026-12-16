"""Tests for the governed catalog: drafting, merge/approve rules, embeddings, retrieval-backed engine, replay.

No database or API key needed: the engine gets fake terms, a fake retriever, a fake LLM and a fake executor.
"""

import json
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.ask import catalog_engine_factory
from app.ask.executor import QueryResult
from app.ask.llm import GeminiClient, LLMError, structured
from app.ask.replay import Cassette
from app.ask.schemas import AskRequest, ResolvedTerm
from app.ask.sql_guard import check_sql
from app.catalog import store
from app.catalog.approve import approve_all, review_stats
from app.catalog.draft import validate_against_schema
from app.catalog.engine import CatalogEngine
from app.catalog.introspect import Table
from app.catalog.models import CatalogEntry, DraftOutput, DraftTerm, Reading
from app.main import app

AS_OF = date(2026, 10, 13)


def term(name, sql="x", **kw) -> DraftTerm:
    return DraftTerm(name=name, description=f"{name} desc", table="t", sql_expression=sql, **kw)


WIN_RATE = CatalogEntry(name="win rate", description="Share of deals won", table="opp", is_ambiguous=True, readings=[
    Reading(id="of_closed", label="Of closed deals", definition="won / closed", sql_expression="A"),
    Reading(id="of_all", label="Of all deals", definition="won / all", sql_expression="B")], status="approved")
ARR = CatalogEntry(name="arr", description="Annual recurring revenue", table="sub", sql_expression="SUM(mrr_cents)*12",
                   synonyms=["annual recurring revenue"], status="approved")
TERMS = [WIN_RATE, ARR] + [CatalogEntry(name=f"filler {i}", description="d", table="t", sql_expression="1",
                                        status="approved") for i in range(10)]


# --- models and drafting --------------------------------------------------------------------


def test_ambiguous_term_needs_two_readings():
    with pytest.raises(ValidationError):
        DraftTerm(name="best", description="d", table="t", is_ambiguous=True,
                  readings=[Reading(id="a", label="A", definition="a", sql_expression="1")])


def test_plain_term_needs_sql():
    with pytest.raises(ValidationError):
        DraftTerm(name="arr", description="d", table="t")


def test_draft_output_gets_one_repair_retry():
    class LLM:
        name, calls = "fake", []

        def complete_json(self, system, user):
            self.calls.append(user)
            return "not json" if len(self.calls) == 1 else json.dumps({"terms": [term("arr").model_dump()]})

    out = structured(LLM(), "s", "u", DraftOutput)
    assert out.terms[0].name == "arr" and "previous reply was invalid" in LLM.calls[-1]


def test_terms_pointing_at_missing_columns_are_dropped():
    tables = [Table("sub", [("mrr_cents", "integer")])]
    ok, dropped = validate_against_schema(
        [DraftTerm(name="mrr", description="d", table="sub", column="mrr_cents", sql_expression="x"),
         DraftTerm(name="ghost", description="d", table="sub", column="nope", sql_expression="x")], tables)
    assert [t.name for t in ok] == ["mrr"] and dropped == ["ghost (sub.nope)"]


# --- merge / approve -------------------------------------------------------------------------


def _drafted(name, sql="x") -> CatalogEntry:
    e = CatalogEntry(**term(name, sql).model_dump())
    e.drafted_hash = e.content_hash()
    return e


def test_redraft_upserts_and_never_overwrites_reviewed_entries():
    approved = _drafted("arr")
    approved.status = "approved"
    edited = _drafted("mrr")
    edited.description = "my own words"
    rejected = _drafted("noise")
    rejected.status = "rejected"
    untouched = _drafted("pipeline")
    manual = CatalogEntry(**term("bookings").model_dump(), source="manual")

    merged, stats = store.merge([approved, edited, rejected, untouched, manual], [
        term("ARR", "changed"), term("mrr", "changed"), term("noise", "changed"),
        term("pipeline", "new sql"), term("bookings", "changed"), term("win rate")])
    by = {e.key: e for e in merged}
    assert len(merged) == 6  # no duplicates ("ARR" matches "arr")
    assert by["arr"].sql_expression == "x" and by["arr"].status == "approved"
    assert by["mrr"].description == "my own words"
    assert by["noise"].status == "rejected" and by["noise"].sql_expression == "x"
    assert by["bookings"].sql_expression == "x"
    assert by["pipeline"].sql_expression == "new sql"
    assert by["win rate"].status == "draft"
    assert stats == {"added": 1, "refreshed": 1, "kept": 4}


def test_yaml_round_trip_and_approve_stats(tmp_path):
    a, b = _drafted("arr"), _drafted("mrr")
    path = tmp_path / "x.draft.yaml"
    store.save(path, {"schema": "x"}, [a, b])
    header, entries = store.load(path)
    assert header == {"schema": "x"} and [e.name for e in entries] == ["arr", "mrr"]
    entries[1].description = "edited before approval"
    assert approve_all(entries) == 2
    stats = review_stats(entries)
    assert stats["approved"] == 2 and stats["approved_unchanged"] == 1 and stats["edited"] == 1


# --- Gemini embeddings -------------------------------------------------------------------------


def test_embeddings_are_batched_with_task_and_dimension():
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(200, json={"embeddings": [{"values": [0.1, 0.2]} for _ in body["requests"]]})

    client = GeminiClient("k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    vectors = client.embed([f"t{i}" for i in range(250)], "RETRIEVAL_QUERY")
    assert len(vectors) == 250 and [len(b["requests"]) for b in bodies] == [100, 100, 50]
    req = bodies[0]["requests"][0]
    assert req["taskType"] == "RETRIEVAL_QUERY" and req["outputDimensionality"] == 768
    assert req["model"] == "models/gemini-embedding-001"


def test_gemini_also_backs_off_when_overloaded():
    replies = [httpx.Response(503, text="overloaded"),
               httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})]
    waits = []
    client = GeminiClient("k", http=httpx.Client(transport=httpx.MockTransport(lambda r: replies.pop(0))),
                          sleep=waits.append)
    assert client.complete_json("s", "u") == "{}" and waits == [1]


# --- catalog engine --------------------------------------------------------------------------------


class FakeExecutor:
    def __init__(self):
        self.sql = []

    def run(self, sql):
        self.sql.append(check_sql(sql))
        return QueryResult(columns=["x"], rows=[[1]], truncated=False)


class FakeLLM:
    name = "fake"

    def __init__(self, *replies):
        self.replies, self.prompts, self.embedded = list(replies), [], []

    def complete_json(self, system, user):
        self.prompts.append(user)
        return json.dumps(self.replies.pop(0))

    def embed(self, texts, task="RETRIEVAL_DOCUMENT"):
        self.embedded.append((texts, task))
        return [[0.0] * 3 for _ in texts]


def make_engine(llm, retrieval="top8", executor=None, top=(WIN_RATE, ARR)):
    CatalogEngine._answers.clear()
    CatalogEngine._query_vectors.clear()
    return CatalogEngine(executor or FakeExecutor(), None, "gtm", AS_OF, llm, retrieval=retrieval,
                         load_terms=lambda: TERMS, nearest=lambda v: [(t, 0.9) for t in top],
                         schema_text="opp(stg varchar, amt numeric)")


def ask(engine, q="What's our win rate?", **kw):
    return engine.ask(AskRequest(question=q, dataset="gtm", **kw))


def test_top8_sends_only_retrieved_terms_and_full_sends_all():
    llm = FakeLLM({"sql": "SELECT 1"}, {"sql": "SELECT 1"})
    ask(make_engine(llm, "top8"), "ARR?")
    ask(make_engine(llm, "full"), "ARR?")
    top8_prompt, full_prompt = llm.prompts
    assert "- arr (sub)" in top8_prompt and "filler" not in top8_prompt
    assert "filler 9" in full_prompt and len(full_prompt) > len(top8_prompt)
    assert llm.embedded == [(["ARR?"], "RETRIEVAL_QUERY")]  # only the top8 arm embeds the question


def test_ambiguous_term_is_clarified_with_catalog_options_before_any_sql():
    ex = FakeExecutor()
    resp = ask(make_engine(FakeLLM({"clarify": ["win rate"]}), executor=ex), "What % of deals do we close?")
    assert resp.status == "needs_clarification" and ex.sql == []
    assert [o.id for o in resp.clarifications[0].options] == ["of_closed", "of_all"]


def test_llm_cannot_invent_clarifications():
    # 'arr' is not ambiguous and 'loyalty' is not in the catalog: neither may be asked about.
    resp = ask(make_engine(FakeLLM({"clarify": ["arr", "loyalty"], "sql": "SELECT 1"})), "ARR?")
    assert resp.status == "answered"


def test_chosen_reading_reaches_the_prompt():
    llm = FakeLLM({"sql": "SELECT 1"})
    resp = ask(make_engine(llm), clarifications=[ResolvedTerm(term="win rate", option_id="of_all")])
    assert resp.status == "answered" and resp.interpretation == {"win rate": "of_all"}
    assert "win rate: use reading of_all" in llm.prompts[0]


def test_unknown_reading_is_rejected():
    resp = ask(make_engine(FakeLLM()), clarifications=[ResolvedTerm(term="win rate", option_id="nope")])
    assert resp.status == "rejected"


def test_unsupported_question():
    resp = ask(make_engine(FakeLLM({"unsupported": "No weather data."})), "Weather in Paris?")
    assert resp.status == "unsupported" and resp.detail == "No weather data."


def test_unsafe_sql_never_runs():
    ex = FakeExecutor()
    resp = ask(make_engine(FakeLLM({"sql": "DELETE FROM opp"}), executor=ex), "ARR?")
    assert resp.status == "rejected" and ex.sql == []


def test_repeated_question_is_served_from_cache():
    llm = FakeLLM({"sql": "SELECT 1"})
    engine = make_engine(llm)
    first, second = ask(engine, "ARR?"), ask(engine, "  arr? ")
    assert first == second and len(llm.prompts) == 1 and len(llm.embedded) == 1


# --- replay ---------------------------------------------------------------------------------------------


def test_cassette_records_then_replays_without_a_client(tmp_path):
    path = tmp_path / "c.json"
    rec = Cassette(path, inner=FakeLLM({"sql": "SELECT 1"}))
    assert rec.complete_json("s", "u") == '{"sql": "SELECT 1"}'
    assert rec.embed(["a", "b"]) == [[0.0] * 3, [0.0] * 3]
    rec.save()
    play = Cassette(path)
    assert play.complete_json("s", "u") == '{"sql": "SELECT 1"}' and play.embed(["b"]) == [[0.0] * 3]
    with pytest.raises(LLMError):
        play.complete_json("s", "a prompt that was never recorded")


# --- API ----------------------------------------------------------------------------------------------------


def test_api_routes_gtm_questions_to_the_catalog_engine():
    engine = make_engine(FakeLLM({"clarify": ["win rate"]}))
    app.dependency_overrides[catalog_engine_factory] = lambda: (lambda: engine)
    try:
        body = TestClient(app).post("/api/ask", json={"question": "What's our win rate?", "dataset": "gtm"}).json()
    finally:
        app.dependency_overrides.pop(catalog_engine_factory, None)
    assert body["status"] == "needs_clarification" and body["clarifications"][0]["term"] == "win rate"


def test_api_glossary_for_shop_needs_no_database():
    names = [t["name"] for t in TestClient(app).get("/api/glossary?dataset=shop").json()]
    assert "best_customer" in names


# --- pgvector placement ------------------------------------------------------------------

def _sql(name: str) -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parents[2] / "sql" / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["schema.sql", "catalog.sql"])
def test_pgvector_is_created_in_public_before_any_search_path_change(name):
    # Regression: on Neon the extension landed in ask_demo because search_path pointed there,
    # and approve then failed with 'type "vector" does not exist'.
    sql = _sql(name)
    create = sql.index("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;")
    for later in ("SET search_path", "DROP SCHEMA", "CREATE TABLE"):
        if later in sql:
            assert create < sql.index(later), f"{later} runs before pgvector is created in {name}"


def test_catalog_sql_references_vector_type_by_schema():
    import re
    from pathlib import Path

    from app.catalog import search
    for text_ in (_sql("catalog.sql"), Path(search.__file__).read_text(encoding="utf-8")):
        assert not re.search(r"(?<!public\.)\bvector\s*\(\d", text_)   # column types
        assert not re.search(r"AS\s+vector\b", text_)                   # casts
        assert not re.search(r"embedding\s*<=>", text_)                 # operator must be OPERATOR(public.<=>)


@pytest.mark.skipif(not __import__("os").getenv("ASK_TEST_DATABASE_URL"),
                    reason="set ASK_TEST_DATABASE_URL to run against Postgres")
def test_pgvector_installed_in_wrong_schema_is_moved_back_and_search_works():
    import os

    from sqlalchemy import create_engine, text

    from app.catalog.search import nearest
    url = os.environ["ASK_TEST_DATABASE_URL"]
    db = create_engine(url)
    store.ensure_tables(db)
    with db.begin() as conn:  # reproduce the Neon state: extension sitting in another schema
        conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS wrong_ext_home")
        conn.exec_driver_sql("ALTER EXTENSION vector SET SCHEMA wrong_ext_home")
    try:
        store.ensure_tables(db)
        with db.connect() as conn:
            home = conn.execute(text("SELECT n.nspname FROM pg_extension e JOIN pg_namespace n "
                                     "ON n.oid = e.extnamespace WHERE e.extname = 'vector'")).scalar_one()
        assert home == "public"
        # Search must work even when public is not on the search_path.
        narrow = create_engine(url, connect_args={"options": "-csearch_path=catalog"})
        assert isinstance(nearest(narrow, "no_such_dataset", [0.0] * 767 + [1.0]), list)
    finally:
        with db.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA IF EXISTS wrong_ext_home")


@pytest.mark.parametrize("provider,key,shop,gtm", [
    ("offline", "", "offline", False),
    ("offline", "secret-key-123", "offline", True),
    ("gemini", "secret-key-123", "gemini", True),
    ("gemini", "", "offline", False),
])
def test_health_reports_engine_without_leaking_the_key(monkeypatch, provider, key, shop, gtm):
    from app.ask.config import get_ask_settings
    monkeypatch.setenv("ASK_LLM_PROVIDER", provider)
    monkeypatch.setenv("GEMINI_API_KEY", key)
    get_ask_settings.cache_clear()
    try:
        r = TestClient(app).get("/api/health")
    finally:
        get_ask_settings.cache_clear()
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ok"
    assert body["shop_generator"] == shop and body["gtm_ready"] is gtm and body["gemini_key_configured"] is gtm
    assert "secret-key-123" not in r.text

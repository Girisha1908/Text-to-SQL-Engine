"""Ask a catalog-backed dataset (gtm): retrieve approved terms -> clarify / refuse / SQL -> execute.

The LLM only sees approved catalog terms. With retrieval="top8" it sees the 8 closest in meaning
to the question (pgvector); with retrieval="full" it sees every approved term (the baseline the
eval compares against). Clarifying options always come from the catalog, never from the LLM.
"""

from collections import OrderedDict
from datetime import date
from typing import Callable, Literal

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.ask.executor import Executor
from app.ask.llm import LLMError, structured
from app.ask.schemas import AskRequest, AskResponse, CatalogPlan, Clarification, ClarificationOption
from app.ask.sql_guard import UnsafeSQL
from app.catalog import search, store
from app.catalog.introspect import read_schema, schema_doc
from app.catalog.models import CatalogEntry

Retrieval = Literal["top8", "full"]
CACHE_SIZE = 256


class CatalogEngine:
    # Shared across requests: repeated questions cost no LLM or embedding calls (free-tier safety).
    _answers: "OrderedDict[tuple, AskResponse]" = OrderedDict()
    _query_vectors: dict[str, list[float]] = {}
    _schema_docs: dict[str, str] = {}

    def __init__(self, executor: Executor, db: Engine, dataset: str, as_of: date, llm,
                 retrieval: Retrieval = "top8", cache: bool = True,
                 load_terms: Callable[[], list[CatalogEntry]] | None = None,
                 nearest: Callable[[list[float]], list[tuple[CatalogEntry, float]]] | None = None,
                 schema_text: str | None = None):
        self.executor, self.db, self.dataset, self.as_of, self.llm = executor, db, dataset, as_of, llm
        self.retrieval, self.cache = retrieval, cache
        self._load_terms = load_terms or (lambda: store.load_approved(db, dataset))
        self._nearest = nearest or (lambda v: search.nearest(db, dataset, v, search.TOP_K))
        self._schema_text = schema_text
        self.last_prompt_chars = 0
        self.last_terms: list[str] = []

    @property
    def generator(self) -> str:
        return f"{self.llm.name} + catalog ({self.retrieval})"

    # --- public ----------------------------------------------------------------------------

    def ask(self, req: AskRequest) -> AskResponse:
        base = {"question": req.question, "generator": self.generator}
        key = (self.dataset, self.retrieval, req.mode, " ".join(req.question.lower().split()),
               tuple(sorted((c.term, c.option_id) for c in req.clarifications)))
        if self.cache and key in self._answers:
            self._answers.move_to_end(key)
            return self._answers[key]
        try:
            resp = self._ask(req, base)
        except UnsafeSQL as e:
            return AskResponse(status="rejected", detail=str(e), **base)
        except (LLMError, SQLAlchemyError) as e:
            return AskResponse(status="error", detail=str(e).splitlines()[0][:300], **base)
        if self.cache and resp.status in ("answered", "needs_clarification", "unsupported"):
            self._answers[key] = resp
            while len(self._answers) > CACHE_SIZE:
                self._answers.popitem(last=False)
        return resp

    # --- steps -------------------------------------------------------------------------------

    def terms_for(self, question: str) -> list[CatalogEntry]:
        if self.retrieval == "full":
            return self._load_terms()
        vec = self._query_vectors.get(question)
        if vec is None:
            vec = self.llm.embed([question], "RETRIEVAL_QUERY")[0]
            self._query_vectors[question] = vec
        return [t for t, _sim in self._nearest(vec)]

    def _ask(self, req: AskRequest, base: dict) -> AskResponse:
        terms = self.terms_for(req.question)
        self.last_terms = [t.name for t in terms]

        # The user's choices must name a reading of an approved ambiguous term.
        by_name = {t.name: t for t in terms}
        chosen: dict[str, tuple[CatalogEntry, str]] = {}
        for c in req.clarifications:
            term = by_name.get(c.term) or next((t for t in self._load_terms() if t.name == c.term), None)
            reading = next((r for r in term.readings if r.id == c.option_id), None) if term else None
            if reading is None:
                return AskResponse(status="rejected", detail=f"Unknown option {c.option_id!r} for {c.term}.", **base)
            by_name[term.name] = term
            chosen[term.name] = (term, reading.id)
        terms = list(by_name.values())

        system = self._system()
        user = prompt(req.question, terms, chosen, allow_clarify=req.mode == "engine")
        self.last_prompt_chars = len(system) + len(user)
        plan = structured(self.llm, system, user, CatalogPlan)

        if req.mode == "engine":
            pending = [by_name[n] for n in plan.clarify
                       if n in by_name and by_name[n].is_ambiguous and n not in chosen]
            if pending:
                return AskResponse(status="needs_clarification", clarifications=[_clarification(t) for t in pending],
                                   **base)
        if plan.unsupported or not plan.sql:
            return AskResponse(status="unsupported", detail=plan.unsupported or "No query could be written.", **base)

        assumptions = [f"{t.name}: {next(r.label for r in t.readings if r.id == rid)} (your choice)"
                       for t, rid in chosen.values()] + plan.assumptions
        result = self.executor.run(plan.sql)
        return AskResponse(
            status="answered", sql=plan.sql, columns=result.columns, rows=result.rows, row_count=len(result.rows),
            truncated=result.truncated, assumptions=assumptions,
            interpretation={n: rid for n, (_t, rid) in chosen.items()}, **base)

    def _system(self) -> str:
        if self._schema_text is None:
            if self.dataset not in self._schema_docs:
                self._schema_docs[self.dataset] = schema_doc(read_schema(self.db, self.dataset, sample_rows=0))
            self._schema_text = self._schema_docs[self.dataset]
        d = self.as_of.isoformat()
        return (
            "You are a careful analytics engineer who turns business questions into PostgreSQL.\n\n"
            f"Tables (search_path is set; use unqualified names):\n{self._schema_text}\n\n"
            f"Today is {d}. Write dates as literals, e.g. DATE '{d}'; never use CURRENT_DATE or NOW(). "
            "'This month / quarter / year' is the full current calendar period; 'last month / quarter / year' is "
            "the previous full calendar period.\n"
            "Write exactly one read-only SELECT (or WITH ... SELECT). No comments, no semicolons. "
            "Return identifiers plus the metric asked about, and break ties deterministically."
        )


def _clarification(t: CatalogEntry) -> Clarification:
    return Clarification(term=t.name, prompt=f"What does '{t.name}' mean here?", options=[
        ClarificationOption(id=r.id, label=r.label, definition=r.definition) for r in t.readings])


def render_term(t: CatalogEntry) -> str:
    where = f"{t.table}.{t.column}" if t.column else t.table
    syn = f" Synonyms: {', '.join(t.synonyms)}." if t.synonyms else ""
    if not t.is_ambiguous:
        return f"- {t.name} ({where}): {t.description}{syn} SQL: {t.sql_expression}"
    readings = "".join(f"\n    * {r.id}: {r.label} - {r.definition} SQL: {r.sql_expression}" for r in t.readings)
    return f"- {t.name} ({where}) [AMBIGUOUS]: {t.description}{syn} Readings:{readings}"


def prompt(question: str, terms: list[CatalogEntry], chosen: dict[str, tuple[CatalogEntry, str]],
           allow_clarify: bool) -> str:
    glossary = "\n".join(render_term(t) for t in terms) or "(none)"
    picked = "\n".join(f"- {n}: use reading {rid} exactly" for n, (_t, rid) in chosen.items())
    if allow_clarify:
        ambiguity = ('If the question relies on an [AMBIGUOUS] term (by its name, a synonym or a paraphrase) whose '
                     'reading the user has not chosen and the question does not settle, return '
                     '{"clarify": ["<term name>"]} and no SQL.')
    else:
        ambiguity = "If the question relies on an [AMBIGUOUS] term with no chosen reading, pick the most reasonable reading."
    return (
        f"Question: {question}\n\n"
        "Approved business glossary (when the question uses a term, a synonym or a paraphrase, use the term's "
        f"SQL exactly; never invent another definition for it):\n{glossary}\n\n"
        + (f"The user chose these readings:\n{picked}\n\n" if picked else "")
        + f"{ambiguity}\n"
        'If the tables cannot answer the question, return {"unsupported": "<short reason>"}.\n'
        'Otherwise return {"sql": "...", "assumptions": ["..."]}.'
    )

"""Ask Your Data API: POST /api/ask, GET /api/glossary."""

from typing import Callable, Literal

from fastapi import APIRouter, Depends

from app.ask import glossary
from app.ask.config import get_ask_settings
from app.ask.engine import AskEngine
from app.ask.executor import get_db, get_executor
from app.ask.llm import LLMError, make_gemini, make_llm
from app.ask.schemas import AskRequest, AskResponse
from app.catalog import store
from app.catalog.engine import CatalogEngine

router = APIRouter()


def get_engine() -> AskEngine:
    s = get_ask_settings()
    return AskEngine(get_executor(), s.as_of, make_llm(s))


def get_catalog_engine() -> CatalogEngine:
    s = get_ask_settings()
    return CatalogEngine(get_executor("gtm"), get_db(), "gtm", s.as_of, make_gemini(s))


def catalog_engine_factory() -> Callable[[], CatalogEngine]:
    # A factory, so shop questions never build it (it needs GEMINI_API_KEY).
    return get_catalog_engine


@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, engine: AskEngine = Depends(get_engine),
        catalog_engine: Callable[[], CatalogEngine] = Depends(catalog_engine_factory)) -> AskResponse:
    """Answer a business question, asking for clarification first when it is ambiguous.

    Send the same question again with `clarifications` filled in to get the answer.
    """
    if req.dataset == "gtm":
        try:
            return catalog_engine().ask(req)
        except LLMError as e:  # e.g. no GEMINI_API_KEY on this deployment
            return AskResponse(status="error", question=req.question, detail=str(e))
    return engine.ask(req)


@router.get("/glossary")
def get_glossary(dataset: Literal["shop", "gtm"] = "shop") -> list[dict]:
    """The approved terms the engine uses for a dataset (read-only)."""
    if dataset == "shop":
        return [{"name": t.id, "description": t.prompt, "synonyms": [], "is_ambiguous": True,
                 "readings": [o.model_dump() for o in t.options]} for t in glossary.TERMS]
    return [{"name": e.name, "description": e.description, "synonyms": e.synonyms, "is_ambiguous": e.is_ambiguous,
             "readings": [{"id": r.id, "label": r.label, "definition": r.definition} for r in e.readings]}
            for e in store.load_approved(get_db(), "gtm")]

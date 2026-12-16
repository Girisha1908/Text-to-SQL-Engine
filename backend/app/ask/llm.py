"""Gemini client with Pydantic-validated JSON output.

Uses plain httpx (already a project dependency) instead of the vendor SDK.
Model names change often; override with ASK_LLM_MODEL.
"""

import json
import time
from datetime import date
from typing import Callable, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.ask.config import AskSettings
from app.ask.glossary import GOVERNED_DEFAULTS

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMClient(Protocol):
    name: str

    def complete_json(self, system: str, user: str) -> str: ...


class GeminiClient:
    name = "gemini"
    BASE = "https://generativelanguage.googleapis.com/v1beta/models"
    RETRIES_ON_429 = 4  # waits 1, 2, 4, 8 s (15 s in total) before giving up
    RETRY_STATUS = (429, 500, 503)  # rate limited, or the free tier is briefly overloaded
    EMBED_BATCH = 100  # the API's limit per batchEmbedContents call
    EMBED_DIM = 768

    def __init__(self, api_key: str, model: str | None = None, http: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep, embed_model: str | None = None):
        self.api_key, self.model = api_key, model or "gemini-2.5-flash"
        self.embed_model = embed_model or "gemini-embedding-001"
        self.http = http or httpx.Client(timeout=180)
        self.sleep = sleep

    def _post(self, url: str, body: dict) -> dict:
        for attempt in range(self.RETRIES_ON_429 + 1):
            r = self.http.post(url, headers={"x-goog-api-key": self.api_key}, json=body)
            if r.status_code not in self.RETRY_STATUS or attempt == self.RETRIES_ON_429:
                break
            self.sleep(2 ** attempt)  # exponential backoff
        if r.status_code != 200:
            raise LLMError(f"Gemini returned {r.status_code}: {r.text[:300]}")
        try:
            return r.json()
        except ValueError as e:
            raise LLMError(f"Unexpected LLM response shape: {r.text[:300]}") from e

    def complete_json(self, system: str, user: str) -> str:
        body = self._post(f"{self.BASE}/{self.model}:generateContent", {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        })
        try:
            return body["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"Unexpected LLM response shape: {str(body)[:300]}") from e

    def embed(self, texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        """Embed texts in batches of EMBED_BATCH. task: RETRIEVAL_DOCUMENT or RETRIEVAL_QUERY."""
        out: list[list[float]] = []
        model = f"models/{self.embed_model}"
        for k in range(0, len(texts), self.EMBED_BATCH):
            batch = texts[k:k + self.EMBED_BATCH]
            body = self._post(f"{self.BASE}/{self.embed_model}:batchEmbedContents", {"requests": [
                {"model": model, "content": {"parts": [{"text": t}]}, "taskType": task,
                 "outputDimensionality": self.EMBED_DIM} for t in batch]})
            try:
                out += [e["values"] for e in body["embeddings"]]
            except (KeyError, TypeError) as e:
                raise LLMError(f"Unexpected embedding response shape: {str(body)[:300]}") from e
        return out


def make_gemini(s: AskSettings) -> GeminiClient:
    if not s.GEMINI_API_KEY:
        raise LLMError("GEMINI_API_KEY is not set.")
    return GeminiClient(s.GEMINI_API_KEY, s.ASK_LLM_MODEL, embed_model=s.ASK_EMBED_MODEL)


def make_llm(s: AskSettings) -> LLMClient | None:
    """SQL generator for the shop dataset: None means the offline planner."""
    return make_gemini(s) if s.ASK_LLM_PROVIDER == "gemini" else None


def structured(client: LLMClient, system: str, user: str, model: type[T]) -> T:
    """Call the LLM and validate its JSON against `model`, with one repair attempt."""
    schema = json.dumps(model.model_json_schema())
    prompt = f"{user}\n\nReply with a single JSON object matching this JSON Schema:\n{schema}"
    raw = client.complete_json(system, prompt)
    try:
        return model.model_validate_json(raw)
    except ValidationError as e:
        retry = f"{prompt}\n\nYour previous reply was invalid:\n{raw[:1000]}\nErrors: {e}\nReturn corrected JSON only."
        try:
            return model.model_validate_json(client.complete_json(system, retry))
        except ValidationError as e2:
            raise LLMError(f"LLM output failed validation twice: {e2}") from e2


SCHEMA_DOC = """\
PostgreSQL tables (search_path is already set; use unqualified names):

customers(customer_id varchar PK, customer_unique_id varchar, customer_city varchar, customer_state varchar,
          customer_country varchar, created_at timestamptz  -- sign-up date)
orders(order_id varchar PK, customer_id varchar FK customers, order_date timestamptz,
       order_status varchar  -- 'delivered' | 'shipped' | 'processing' | 'canceled',
       order_value numeric  -- total of the order)
order_items(order_id varchar FK orders, product_id varchar FK products, customer_id varchar, quantity int,
            unit_price numeric, discount numeric  -- absolute amount off the line;
            line value = quantity * unit_price - discount)
products(product_id varchar PK, product_name varchar, category varchar, brand varchar, price numeric,
         cost numeric, created_at timestamptz)
payments(order_id varchar FK orders, payment_sequential int, payment_type varchar
         -- 'credit_card' | 'debit_card' | 'boleto' | 'voucher', payment_installments int, payment_value numeric)
"""


def system_prompt(as_of: date) -> str:
    rules = "\n".join(f"- {r}" for r in GOVERNED_DEFAULTS)
    return (
        "You are a careful analytics engineer who turns business questions into PostgreSQL.\n\n"
        f"{SCHEMA_DOC}\n"
        f"Today is {as_of.isoformat()}. Always write dates as literals, e.g. DATE '{as_of.isoformat()}'; "
        "never use CURRENT_DATE, NOW() or CURRENT_TIMESTAMP.\n\n"
        f"Company metric definitions (always apply):\n{rules}\n\n"
        "Write exactly one read-only SELECT (or WITH ... SELECT). No comments, no semicolons. "
        "Return identifiers plus the metric the question is about. Break ties deterministically."
    )


def generate_prompt(question: str, interpretation: dict[str, str] | None) -> str:
    if interpretation is None:
        guidance = "If any part of the question is ambiguous, choose the most reasonable interpretation."
    elif interpretation:
        chosen = "\n".join(f"- {term}: {definition}" for term, definition in interpretation.items())
        guidance = f"The user clarified what they mean. Follow these definitions exactly:\n{chosen}"
    else:
        guidance = "The question has been checked and is unambiguous."
    return (
        f"Question: {question}\n\n{guidance}\n\n"
        'Return {"sql": "...", "explanation": "one sentence", "assumptions": ["..."]}.'
    )

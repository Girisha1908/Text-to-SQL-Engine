"""Ask Your Data API entrypoint."""

from fastapi import FastAPI

from app.api import ask
from app.ask.config import get_ask_settings

app = FastAPI(
    title="Ask Your Data",
    description="Text-to-SQL that asks before it guesses.",
    version="1.0.0",
)

app.include_router(ask.router, prefix="/api", tags=["ask"])


@app.get("/api/health", tags=["system"])
def health() -> dict:
    """Liveness probe, plus which SQL generator each dataset uses. Never touches the database and never
    returns the key itself, only whether one is configured."""
    s = get_ask_settings()
    has_key = bool((s.GEMINI_API_KEY or "").strip())
    return {
        "status": "ok",
        "gemini_key_configured": has_key,
        "shop_generator": "gemini" if s.ASK_LLM_PROVIDER == "gemini" and has_key else "offline",
        "gtm_ready": has_key,
    }

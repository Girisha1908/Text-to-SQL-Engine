"""Ask Your Data API entrypoint."""

from fastapi import FastAPI

from app.api import ask

app = FastAPI(
    title="Ask Your Data",
    description="Text-to-SQL that asks before it guesses.",
    version="1.0.0",
)

app.include_router(ask.router, prefix="/api/ask", tags=["ask"])


@app.get("/api/health", tags=["system"])
def health() -> dict:
    """Liveness probe for uptime monitors. Does not touch the database."""
    return {"status": "ok"}

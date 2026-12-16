"""Record/replay for Gemini calls, so the eval runs without an API key after one recorded run.

Record: Cassette(path, inner=real_client) calls Gemini and stores every reply.
Replay: Cassette(path) answers from the file and fails loudly on a prompt it has not seen.
Keys are hashes of the exact prompt, so any change to a prompt needs a re-record.
"""

import hashlib
import json
from pathlib import Path

from app.ask.llm import LLMError


def _key(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:24]


class Cassette:
    name = "gemini"

    def __init__(self, path: Path, inner=None):
        self.path, self.inner = Path(path), inner
        self.recording = inner is not None
        self.model = getattr(inner, "model", None)
        self.data: dict = {"complete": {}, "embed": {}, "meta": {}}
        if not self.recording:
            if not self.path.exists():
                raise LLMError(f"No recording at {self.path}. Run once with --record (needs GEMINI_API_KEY).")
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            self.model = self.data.get("meta", {}).get("model")

    def complete_json(self, system: str, user: str) -> str:
        k = _key(system, user)
        if k not in self.data["complete"]:
            if not self.recording:
                raise LLMError("This prompt was not recorded; re-record the eval with --record.")
            self.data["complete"][k] = self.inner.complete_json(system, user)
        return self.data["complete"][k]

    def embed(self, texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        keys = [_key(task, t) for t in texts]
        missing = [(k, t) for k, t in zip(keys, texts, strict=True) if k not in self.data["embed"]]
        if missing:
            if not self.recording:
                raise LLMError("This text was not embedded in the recording; re-record the eval with --record.")
            vectors = self.inner.embed([t for _, t in missing], task)  # one batched call
            for (k, _), v in zip(missing, vectors, strict=True):
                self.data["embed"][k] = [round(x, 6) for x in v]
        return [self.data["embed"][k] for k in keys]

    def save(self) -> None:
        if self.recording:
            self.data["meta"] = {"model": self.model, "embed_model": getattr(self.inner, "embed_model", None)}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, sort_keys=True), encoding="utf-8", newline="\n")

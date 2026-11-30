"""Записаний провайдер: replay (тести) | record | passthrough. Ключ запису — sha256 від запиту."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from ..errors import AppError
from ..telemetry import mask
from .base import LLMRequest, LLMResult


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _canon_messages(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        c = m["content"]
        if isinstance(c, list):
            c = [{"type": "image", "sha256": _sha(p["image_url"]["url"])} if p.get("type") == "image_url" else p
                 for p in c]
        out.append({"role": m["role"], "content": c})
    return out


def request_key(req: LLMRequest) -> str:
    """Назва моделі + повідомлення + параметри + схема. Дата й id запиту в повідомленнях ламали б ключ."""
    payload = {"model": req.model, "temperature": req.temperature, "max_tokens": req.max_tokens,
               "schema": req.schema_name,
               "schema_hash": _sha(json.dumps(req.response_schema, sort_keys=True)),
               "messages": _canon_messages(req.messages)}
    return _sha(json.dumps(payload, sort_keys=True, ensure_ascii=False))


class RecordedProvider:
    name = "recorded"

    def __init__(self, directory: str, mode: str = "replay", inner=None):
        self.dir, self.mode, self.inner = Path(directory), mode, inner
        if mode != "replay" and inner is None:
            raise ValueError("record/passthrough потребують справжнього провайдера")

    @property
    def billable(self) -> bool:
        return self.mode != "replay"

    def complete(self, req: LLMRequest) -> LLMResult:
        if self.mode == "passthrough":
            return self.inner.complete(req)
        key = request_key(req)
        path = self.dir / f"{key}.json"
        if self.mode == "replay":
            if not path.exists():
                raise AppError("recording_missing", detail=key)
            r = json.loads(path.read_text(encoding="utf-8"))["result"]
            return LLMResult(**r)
        res = self.inner.complete(req)  # record
        self.dir.mkdir(parents=True, exist_ok=True)
        record = {
            "key": key,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "request": {"model": req.model, "temperature": req.temperature, "max_tokens": req.max_tokens,
                        "schema": req.schema_name, "messages": [m["role"] for m in req.messages]},
            "result": {"text": mask(res.text), "model": res.model, "input_tokens": res.input_tokens,
                       "output_tokens": res.output_tokens, "cost_usd": res.cost_usd, "latency_s": res.latency_s},
        }
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return res

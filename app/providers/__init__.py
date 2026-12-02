from __future__ import annotations

from .mock import MockProvider
from .recorded import RecordedProvider


def build_provider(s):
    """Режим — змінна середовища LLM_PROVIDER. Справжній SDK імпортується лише тут і лише за потреби."""
    if s.llm_provider == "mock":
        return MockProvider(s.mock_mode)
    if s.llm_provider == "recorded":
        inner = None
        if s.record_mode != "replay":
            from .openai_compat import OpenAICompatProvider
            inner = OpenAICompatProvider(s)
        return RecordedProvider(s.recordings_dir, s.record_mode, inner)
    if s.llm_provider == "openai_compat":
        from .openai_compat import OpenAICompatProvider
        return OpenAICompatProvider(s)
    raise ValueError(f"Невідомий LLM_PROVIDER: {s.llm_provider}")

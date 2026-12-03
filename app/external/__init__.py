from __future__ import annotations

from .fx import MockFxClient, NbuFxClient, ResilientFx


def build_fx(s):
    """Режим — змінна FX_PROVIDER. None означає «зовнішній API вимкнено»: суми в гривнях немає."""
    if s.fx_provider == "off":
        return None
    if s.fx_provider == "mock":
        return MockFxClient(s.fx_mock_mode)
    if s.fx_provider == "nbu":
        return ResilientFx(NbuFxClient(timeout_s=s.fx_timeout_s), ttl_s=s.fx_cache_ttl_s,
                           fail_threshold=s.circuit_threshold, cooldown_s=s.circuit_cooldown_s)
    raise ValueError(f"Невідомий FX_PROVIDER: {s.fx_provider}")

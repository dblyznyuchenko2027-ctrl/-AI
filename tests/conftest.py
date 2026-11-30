import socket

import pytest

from app.config import Settings

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 200

_real_connect = socket.socket.connect
_LOCAL = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """Жоден тест без маркера live не виходить у зовнішню мережу.
    Локальні (loopback) підключення дозволені: їх потребує asyncio на Windows."""
    if request.node.get_closest_marker("live"):
        return

    def guarded(self, address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if host in _LOCAL:
            return _real_connect(self, address, *args, **kwargs)
        raise RuntimeError("Мережа заблокована у тестах (справжній провайдер — лише pytest -m live)")

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture
def settings():
    return Settings(llm_provider="mock", db_path=":memory:", gateway_retries=2, gateway_backoff_s=0.0,
                    llm_api_key="sk-test-SECRET123456")

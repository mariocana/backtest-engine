import socket
import threading
import time
import urllib.request

import pytest

from lab import avvia


def test_host(monkeypatch):
    for k in ("HOST", "RAILWAY_SERVICE_ID"):
        monkeypatch.delenv(k, raising=False)
    assert avvia.host() == "127.0.0.1"
    monkeypatch.setenv("RAILWAY_SERVICE_ID", "x")
    assert avvia.host() == "::"
    monkeypatch.setenv("HOST", "0.0.0.0")
    assert avvia.host() == "0.0.0.0"


@pytest.mark.skipif(not socket.has_ipv6, reason="senza IPv6")
def test_su_doppio_stack_risponde_anche_in_ipv4(db_url, monkeypatch):
    """Il socket "::" del Lab risponde sia su 127.0.0.1 sia su ::1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
    for k, v in {"HOST": "::", "PORT": str(porta), "DATABASE_URL": db_url, "LAB_TOKEN_MARIO": "m" * 40,
                 "LAB_WORKER": "0"}.items():
        monkeypatch.setenv(k, v)
    threading.Thread(target=avvia.main, daemon=True).start()
    for ind in (f"http://127.0.0.1:{porta}/health", f"http://[::1]:{porta}/health"):
        for _ in range(50):
            try:
                assert urllib.request.urlopen(ind, timeout=2).status == 200
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail(f"nessuna risposta da {ind}")

"""I token: uno per Mario (UI e CLI), uno per gli agenti.

    LAB_TOKEN_MARIO    vede tutto
    LAB_TOKEN_AGENTE   vede gli eventi senza numeri (vedi api.CAMPI_AGENTE): chi scrive non vede i numeri

Un token non impostato spegne quel ruolo. Un token corto è un errore all'avvio, non un avviso.
Si genera con:  python3 -c "import secrets; print(secrets.token_urlsafe(32))"
"""
from __future__ import annotations

import hmac
import os

RUOLI = {"mario": "LAB_TOKEN_MARIO", "agente": "LAB_TOKEN_AGENTE"}
LUNGHEZZA_MIN = 32


def tokens() -> dict[str, str]:
    """{ruolo: token} dei ruoli accesi. Solleva se un token è troppo corto o se due coincidono."""
    out = {r: os.environ.get(v, "") for r, v in RUOLI.items()}
    out = {r: t for r, t in out.items() if t}
    for r, t in out.items():
        if len(t) < LUNGHEZZA_MIN:
            raise RuntimeError(f"{RUOLI[r]} è lungo {len(t)} caratteri, ne servono almeno {LUNGHEZZA_MIN}")
    if len(set(out.values())) < len(out):
        raise RuntimeError("LAB_TOKEN_MARIO e LAB_TOKEN_AGENTE devono essere diversi")
    return out


def ruolo(authorization: str | None, accesi: dict[str, str]) -> str | None:
    """Il ruolo del token in `Authorization: Bearer <token>`, o None."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    dato = authorization.removeprefix("Bearer ").strip().encode()
    trovato = None
    for r, t in accesi.items():                     # confronta con tutti: il tempo non dice quale
        if hmac.compare_digest(dato, t.encode()):
            trovato = r
    return trovato

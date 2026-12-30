"""I CSV a 1 minuto di MultiCharts per il motore: da datalake, in cache sul volume del Lab.

- Su Railway: DATALAKE_URL (es. http://datalake.railway.internal:8080). Per ogni file si chiede l'ETag
  (HEAD /api/raccolta/multicharts/file/<nome>) e si riscarica solo se è cambiato.
- In locale: senza DATALAKE_URL si usano i file che ci sono già in LAB_DATI/multicharts.

LAB_DATI è la cartella che il motore legge come DATALAKE_DATA (dati.py vuole <DATI>/multicharts/<nome>):
default backtest-engine/.cache/lab-dati.

`prepara` restituisce l'impronta dei dati usati (nome, dimensione, sha256, ETag): finisce nell'esito della
run, così si sa sempre su quali dati è stato fatto un numero.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

import dati

ENGINE = Path(__file__).resolve().parents[1]
TIMEOUT_S = 600


class ErroreDati(Exception):
    pass


def cartella() -> Path:
    return Path(os.environ.get("LAB_DATI") or ENGINE / ".cache" / "lab-dati")


def _sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for pezzo in iter(lambda: f.read(1 << 20), b""):
            h.update(pezzo)
    return h.hexdigest()


def _meta(p: Path) -> Path:
    return p.with_name(p.name + ".meta.json")


def _locale(p: Path) -> dict:
    """Impronta di un file locale; lo sha si ricalcola solo se dimensione o data cambiano."""
    st = p.stat()
    m = json.loads(_meta(p).read_text()) if _meta(p).exists() else {}
    if m.get("size") != st.st_size or m.get("mtime") != int(st.st_mtime):
        m = {"size": st.st_size, "mtime": int(st.st_mtime), "sha256": _sha_file(p), "etag": m.get("etag")}
        _meta(p).write_text(json.dumps(m))
    return {"nome": p.name, "size": m["size"], "sha256": m["sha256"], "etag": m.get("etag")}


def _richiesta(url: str, metodo: str):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, method=metodo), timeout=TIMEOUT_S)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise ErroreDati(f"datalake {metodo} {url}: HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise ErroreDati(f"datalake non raggiungibile ({url}): {e.reason}") from None


_BLOCCHI: dict[str, threading.Lock] = {}
_BLOCCO = threading.Lock()


def _scarica(base: str, nome: str, p: Path) -> bool:
    """True se il file c'è su datalake (e in cache è aggiornato), False se su datalake non c'è. Un file alla volta:
    i thread del Lab (run, modello, Paperlab) possono chiedere lo stesso file insieme (10/12/2026)."""
    with _BLOCCO:
        blocco = _BLOCCHI.setdefault(str(p), threading.Lock())
    with blocco:
        return _scarica_uno(base, nome, p)


def _scarica_uno(base: str, nome: str, p: Path) -> bool:
    url = f"{base.rstrip('/')}/api/raccolta/multicharts/file/{nome}"
    h = _richiesta(url, "HEAD")
    if h is None:
        p.unlink(missing_ok=True)                       # sparito su datalake: niente copia vecchia
        _meta(p).unlink(missing_ok=True)
        return False
    etag = h.headers.get("etag")
    h.close()
    if p.exists() and _meta(p).exists() and etag and json.loads(_meta(p).read_text()).get("etag") == etag:
        return True
    r = _richiesta(url, "GET")
    if r is None:
        raise ErroreDati(f"{nome}: sparito durante lo scaricamento")
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.parziale")
    sha = hashlib.sha256()
    try:
        with r, open(tmp, "wb") as f:
            for pezzo in iter(lambda: r.read(1 << 20), b""):
                f.write(pezzo)
                sha.update(pezzo)
        tmp.replace(p)
    finally:
        tmp.unlink(missing_ok=True)                     # uno scaricamento fallito non lascia il file a metà
    st = p.stat()
    _meta(p).write_text(json.dumps({"size": st.st_size, "mtime": int(st.st_mtime), "sha256": sha.hexdigest(),
                                    "etag": etag}))
    return True


def prepara(simbolo: str, extra=()) -> list[dict]:
    """Storico <SIM>_1min.csv (obbligatorio) e recente <SIM>_recent.csv (se c'è), aggiornati. extra: le serie in più
    dichiarate dalla strategia (chiave `extra` dei dati del motore), file <SIM>_<nome>.csv, obbligatorie."""
    base = cartella() / "multicharts"
    base.mkdir(parents=True, exist_ok=True)
    url = os.environ.get("DATALAKE_URL")
    out = []
    for nome in (f"{simbolo}_1min.csv", f"{simbolo}_recent.csv"):
        p = base / nome
        if url and not _scarica(url, nome, p):
            continue
        if p.exists():
            out.append(_locale(p))
    if not out or out[0]["nome"] != f"{simbolo}_1min.csv":
        dove = f"su datalake ({url})" if url else f"in {base}"
        raise ErroreDati(f"mancano i dati di {simbolo}: {simbolo}_1min.csv non c'è {dove}")
    for serie in extra:
        nome = f"{simbolo}_{serie}.csv"
        p = base / nome
        if url:
            _scarica(url, nome, p)
        if not p.exists():
            raise ErroreDati(f"la strategia chiede {nome}, che non c'è")
        # l'età massima dichiarata dal datalake finisce nell'impronta: None = questa serie non è controllata (NQ_flip)
        out.append(_locale(p) | {"eta_max_giorni": dati.eta_max(str(p))})
    return out

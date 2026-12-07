"""I report di MultiCharts dello storico, letti dal Lab (07/12/2026).

I report .xlsx di `multicharts/strategies/` sono nel Lab dall'import dello storico, con il file originale (`report.xlsx`).
La copia nella cartella e nella storia git di multicharts pesava 800 MB e non serviva più: è stata tolta. Resta
`multicharts/strategies/report_nel_lab.tsv`, una riga per file: il percorso relativo a `multicharts/` e lo sha256.

Chi leggeva i file (l'import dello storico, i test d'oro dei verdetti, la prova d'ingresso e il simulatore nei test)
passa da qui: se il file è sul disco si legge quello, se no si prende dal database del Lab per sha256, in sola
lettura. Sei file dell'elenco non sono nel Lab (run non validi, mai importati): si elencano ma non si leggono.

Il database: `LAB_ARCHIVIO_URL`, oppure il Postgres del compose locale (`127.0.0.1:5432`, utente e base `lab`,
password `PG_PASSWORD` di `mario-desk/locale/.env`).
"""
from __future__ import annotations

import functools
import os
from pathlib import Path

import psycopg

from lab.semina import TRADING_LAB

MC = TRADING_LAB / "multicharts"
ELENCO = MC / "strategies" / "report_nel_lab.tsv"


@functools.cache
def elenco() -> dict[str, str]:
    """percorso relativo a multicharts/ -> sha256."""
    if not ELENCO.is_file():
        return {}
    out = {}
    for riga in ELENCO.read_text(encoding="utf8").splitlines():
        if riga.strip() and not riga.startswith("#"):
            rel, sha = riga.split("\t")[:2]
            out[rel] = sha
    return out


def _rel(p: Path) -> str | None:
    try:
        return Path(p).resolve().relative_to(MC.resolve()).as_posix()
    except ValueError:
        return None


def _url() -> str | None:
    if os.environ.get("LAB_ARCHIVIO_URL"):
        return os.environ["LAB_ARCHIVIO_URL"]
    env = TRADING_LAB / "mario-desk" / "locale" / ".env"
    if not env.is_file():
        return None
    for riga in env.read_text(encoding="utf8").splitlines():
        k, _, v = riga.partition("=")
        if k.strip() == "PG_PASSWORD" and v.strip():
            from urllib.parse import quote
            return f"postgresql://lab:{quote(v.strip().strip(chr(34)).strip(chr(39)), safe='')}@127.0.0.1:5432/lab"
    return None


_conn: psycopg.Connection | None = None


def _connessione() -> psycopg.Connection:
    global _conn
    if _conn is None or _conn.closed:
        url = _url()
        if not url:
            raise FileNotFoundError("archivio dei report non configurato: LAB_ARCHIVIO_URL o mario-desk/locale/.env")
        _conn = psycopg.connect(url, connect_timeout=3, autocommit=True)
        _conn.read_only = True
    return _conn


@functools.cache
def disponibile() -> bool:
    """I report si possono leggere: tutti sul disco, oppure il database del Lab risponde."""
    if not (MC / "strategies").is_dir():
        return False
    if all((MC / rel).is_file() for rel in elenco()):
        return True
    try:
        _connessione().execute("SELECT 1 FROM report LIMIT 1")
        return True
    except Exception:
        return False


def esiste(p: Path) -> bool:
    return Path(p).is_file() or _rel(p) in elenco()


def leggi(p: Path) -> bytes:
    """Il file: dal disco se c'è, se no dal Lab per sha256."""
    p = Path(p)
    if p.is_file():
        return p.read_bytes()
    rel = _rel(p)
    sha = elenco().get(rel) if rel else None
    if sha is None:
        raise FileNotFoundError(f"{p}: né sul disco né in {ELENCO.name}")
    r = _connessione().execute("SELECT xlsx FROM report WHERE sha256 = %s AND xlsx IS NOT NULL LIMIT 1",
                               (sha,)).fetchone()
    if r is None:
        raise FileNotFoundError(f"{rel}: lo sha256 {sha[:12]} non è tra i report del Lab")
    return bytes(r[0])


def elenca(cartella: Path) -> list[Path]:
    """I file di una cartella: quelli sul disco più quelli dell'elenco che stavano lì, in ordine di nome."""
    cartella = Path(cartella)
    sul_disco = {f.name: f for f in cartella.iterdir() if f.is_file()} if cartella.is_dir() else {}
    base = _rel(cartella)
    if base is not None:
        for rel in elenco():
            if rel.rpartition("/")[0] == base:
                nome = rel.rpartition("/")[2]
                sul_disco.setdefault(nome, cartella / nome)
    return [sul_disco[n] for n in sorted(sul_disco)]


def su_disco(p: Path, dove: Path) -> Path:
    """Un percorso da passare a chi vuole un file (book_sim.py, il client): quello vero se c'è, se no il file
    scritto dal Lab in `dove`, con lo stesso percorso relativo a multicharts/."""
    p = Path(p)
    if p.is_file():
        return p
    rel = _rel(p)
    if rel is None:
        raise FileNotFoundError(f"{p}: fuori da multicharts/")
    out = Path(dove) / rel
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(leggi(p))
    return out

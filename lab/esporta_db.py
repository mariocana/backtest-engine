"""L'export del database del Lab (05/12/2026): una copia di tutto Postgres, a mano, dal bottone in Settings del desk.

- `pg_dump` in formato custom (compresso), da ripristinare con `pg_restore` (lab/README.md, "L'export del database");
- prima si scrive `<nome>.dump.tmp`, poi `pg_restore --list` controlla che si legga, e solo allora diventa
  `lab_AAAA-MM-GG_HHMMSSZ.dump` (ora UTC): un file a metà non sembra mai un export finito;
- in locale nella cartella montata `LAB_BACKUP_DIR` (la cartella del Mac `~/Documents/trading-lab-backup`); senza
  cartella (Railway) il file si scarica dal browser;
- uno alla volta (un lucchetto); la password non va sulla riga di comando (`/proc/<pid>/cmdline` lo legge chiunque,
  anche l'utente `strategia` che fa girare il codice delle strategie): passa nell'ambiente del processo.

Fuori dall'export c'è solo la cache delle barre (`LAB_DATI`), che il Lab riscarica dal datalake.
A mano:  python -m lab.esporta_db [--cartella DIR]
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

from lab import db

SUFFISSO = ".dump"
TIMEOUT_S = 3600
# le chiavi della connessione che pg_dump legge dall'ambiente
_PG = {"host": "PGHOST", "hostaddr": "PGHOSTADDR", "port": "PGPORT", "user": "PGUSER", "password": "PGPASSWORD",
       "dbname": "PGDATABASE", "sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT", "connect_timeout": "PGCONNECT_TIMEOUT"}
_lucchetto = threading.Lock()


class ErroreExport(Exception):
    pass


class Occupato(ErroreExport):
    pass


def cartella() -> Path | None:
    d = os.environ.get("LAB_BACKUP_DIR")
    return Path(d) if d else None


def _programma(nome: str) -> str:
    """pg_dump e pg_restore: dal PATH, o da LAB_PG_CLIENT (una cartella) se impostata."""
    p = shutil.which(nome, path=os.environ.get("LAB_PG_CLIENT") or None)
    if not p:
        raise ErroreExport(f"{nome} non c'è: serve il client di Postgres (postgresql-client) accanto al Lab")
    return p


def _ambiente(dsn: str) -> dict[str, str]:
    """L'ambiente di pg_dump: la connessione come variabili PG*, e niente dell'ambiente del Lab (token compresi)."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
    for k, v in conninfo_to_dict(dsn).items():
        if k not in _PG:
            raise ErroreExport(f"DATABASE_URL: il parametro {k} non è supportato dall'export")
        env[_PG[k]] = str(v)
    return env


def _esegui(cmd: list[str], env: dict[str, str]) -> str:
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise ErroreExport(f"{Path(cmd[0]).name}: oltre {TIMEOUT_S} secondi") from None
    if r.returncode != 0:
        raise ErroreExport(f"{Path(cmd[0]).name} è uscito con {r.returncode}: {(r.stderr or r.stdout).strip()[-2000:]}")
    return r.stdout


def _info(f: Path) -> dict:
    s = f.stat()
    return {"nome": f.name, "byte": s.st_size,
            "il": dt.datetime.fromtimestamp(s.st_mtime, dt.timezone.utc).isoformat(timespec="seconds")}


def scrivi(dove: Path, dsn: str | None = None) -> dict:
    """Un export nella cartella `dove`: il file, il suo peso e quante tabelle con dati contiene."""
    if not _lucchetto.acquire(blocking=False):
        raise Occupato("c'è già un export in corso")
    try:
        dove = Path(dove)
        if not dove.is_dir():
            raise ErroreExport(f"la cartella {dove} non c'è")
        env = _ambiente(dsn or db.url())
        nome = "lab_" + dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d_%H%M%SZ") + SUFFISSO
        f, tmp = dove / nome, dove / (nome + ".tmp")
        try:
            _esegui([_programma("pg_dump"), "--format=custom", "--no-owner", "--no-privileges", "--file", str(tmp)], env)
            indice = _esegui([_programma("pg_restore"), "--list", str(tmp)], env)
            tabelle = sum(1 for r in indice.splitlines() if " TABLE DATA " in r)
            if not tabelle:
                raise ErroreExport("l'export non contiene dati: non lo tengo")
            tmp.replace(f)
        finally:
            tmp.unlink(missing_ok=True)
        return _info(f) | {"tabelle": tabelle, "cartella": str(dove)}
    finally:
        _lucchetto.release()


def elenco(dove: Path | None = None, limite: int = 20) -> list[dict]:
    """Gli export finiti nella cartella, il più recente prima."""
    dove = dove or cartella()
    if not dove or not dove.is_dir():
        return []
    ff = sorted(dove.glob("lab_*" + SUFFISSO), key=lambda p: p.stat().st_mtime, reverse=True)
    return [_info(f) for f in ff[:limite]]


def stato() -> dict:
    d = cartella()
    return {"cartella": str(d) if d else None, "montata": bool(d and d.is_dir()), "export": elenco(d)}


def in_temporanea(dsn: str | None = None) -> tuple[Path, dict]:
    """Senza cartella montata: l'export in una cartella temporanea, da scaricare e poi cancellare."""
    t = Path(tempfile.mkdtemp(prefix="lab-export-"))
    try:
        r = scrivi(t, dsn)
    except BaseException:
        shutil.rmtree(t, ignore_errors=True)
        raise
    return t / r["nome"], r


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.esporta_db", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cartella", type=Path, default=cartella())
    a = ap.parse_args(argv)
    if not a.cartella:
        raise SystemExit("serve --cartella (o LAB_BACKUP_DIR)")
    print(scrivi(a.cartella.expanduser()))


if __name__ == "__main__":
    main()

"""L'export del database del Lab (05/12/2026): una copia di tutto Postgres, a mano, dal bottone in Settings del desk.

- `pg_dump` in formato custom (compresso), da ripristinare con `pg_restore` (lab/README.md, "L'export del database");
- prima si scrive `<nome>.dump.tmp`, poi `pg_restore --list` controlla che si legga, e solo allora diventa
  `lab_AAAA-MM-GG_HHMMSSZ.dump` (ora UTC): un file a metà non sembra mai un export finito;
- in locale nella cartella montata `LAB_BACKUP_DIR` (la cartella del Mac `~/Documents/trading-lab-backup`); senza
  cartella (Railway) il file si scarica dal browser;
- uno alla volta (un lucchetto); la password non va sulla riga di comando (`/proc/<pid>/cmdline` lo legge chiunque,
  anche l'utente `strategia` che fa girare il codice delle strategie): passa nell'ambiente del processo.

Il backup automatico (28/12/2026, `automatico()`): se `LAB_BACKUP_AUTO_DIR` è impostata (nel compose una cartella
di iCloud Drive) e l'ultimo automatico riuscito ha più di 24 ore, il lavoratore delle run lo fa fra un lavoro e
l'altro (lab/run.py, `ciclo`): mai insieme a una run o a una simulazione, e al massimo dopo quella in corso.
- il dump nasce in una cartella locale, si rilegge tutto, poi si copia nella destinazione e si confronta la copia;
- `lab-auto_AAAA-MM-GG_HHMMSSZ.dump`; la rotazione tocca solo questi nomi, e solo dopo un backup riuscito;
- dei file vecchi si usano solo nome e peso: iCloud può averli tolti dal disco, e non si riscaricano.

Fuori dall'export c'è solo la cache delle barre (`LAB_DATI`), che il Lab riscarica dal datalake.
A mano:  python -m lab.esporta_db [--cartella DIR]
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

from lab import db

SUFFISSO = ".dump"
TIMEOUT_S = 3600
# le chiavi della connessione che pg_dump legge dall'ambiente
_PG = {"host": "PGHOST", "hostaddr": "PGHOSTADDR", "port": "PGPORT", "user": "PGUSER", "password": "PGPASSWORD",
       "dbname": "PGDATABASE", "sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT", "connect_timeout": "PGCONNECT_TIMEOUT"}
_lucchetto = threading.Lock()
log = logging.getLogger("lab.esporta_db")

# il backup automatico
AUTO_NOME = re.compile(r"lab-auto_(\d{4}-\d{2}-\d{2}_\d{6})Z\.dump")
AUTO_OGNI = dt.timedelta(hours=24)
AUTO_RITARDO = dt.timedelta(days=2)          # oltre, il desk avvisa
AUTO_RIPROVA = dt.timedelta(hours=1)         # dopo un tentativo fallito
AUTO_CONTROLLO_S = 60
GIORNALIERI, SETTIMANALI = 7, 4
_prossimo_controllo = 0.0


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


@contextlib.contextmanager
def _uno_alla_volta():
    """Un dump alla volta: nel servizio (bottone e automatico) e fra processi dello stesso contenitore."""
    if not _lucchetto.acquire(blocking=False):
        raise Occupato("c'è già un export in corso")
    try:
        with open(Path(tempfile.gettempdir()) / "lab-export.lock", "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Occupato("c'è già un export in corso") from None
            yield                                    # chiudendo il file il lucchetto si libera
    finally:
        _lucchetto.release()


def _dump(tmp: Path, env: dict[str, str]) -> int:
    """pg_dump in `tmp`, riletto dall'indice; torna quante tabelle hanno dati."""
    _esegui([_programma("pg_dump"), "--format=custom", "--no-owner", "--no-privileges", "--file", str(tmp)], env)
    indice = _esegui([_programma("pg_restore"), "--list", str(tmp)], env)
    tabelle = sum(1 for r in indice.splitlines() if " TABLE DATA " in r)
    if not tabelle:
        raise ErroreExport("l'export non contiene dati: non lo tengo")
    return tabelle


def _adesso() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _nome(prefisso: str, quando: dt.datetime) -> str:
    return prefisso + quando.strftime("%Y-%m-%d_%H%M%SZ") + SUFFISSO


def scrivi(dove: Path, dsn: str | None = None) -> dict:
    """Un export nella cartella `dove`: il file, il suo peso e quante tabelle con dati contiene."""
    with _uno_alla_volta():
        dove = Path(dove)
        if not dove.is_dir():
            raise ErroreExport(f"la cartella {dove} non c'è")
        env = _ambiente(dsn or db.url())
        nome = _nome("lab_", _adesso())
        f, tmp = dove / nome, dove / (nome + ".tmp")
        try:
            tabelle = _dump(tmp, env)
            tmp.replace(f)
        finally:
            tmp.unlink(missing_ok=True)
        return _info(f) | {"tabelle": tabelle, "cartella": str(dove)}


def elenco(dove: Path | None = None, limite: int = 20) -> list[dict]:
    """Gli export finiti nella cartella, il più recente prima."""
    dove = dove or cartella()
    if not dove or not dove.is_dir():
        return []
    ff = sorted(dove.glob("lab_*" + SUFFISSO), key=lambda p: p.stat().st_mtime, reverse=True)
    return [_info(f) for f in ff[:limite]]


def stato() -> dict:
    d = cartella()
    r = {"cartella": str(d) if d else None, "montata": bool(d and d.is_dir()), "export": elenco(d)}
    if cartella_auto():
        r["automatico"] = stato_automatico()
    return r


# ---------------------------------------------------------------- il backup automatico

def cartella_auto() -> Path | None:
    d = os.environ.get("LAB_BACKUP_AUTO_DIR")
    return Path(d) if d else None


def _file_stato() -> Path:
    """Gli esiti dei tentativi: in locale nel volume del Lab, così restano dopo un riavvio."""
    return Path(os.environ.get("LAB_BACKUP_STATO") or Path(tempfile.gettempdir()) / "lab-backup-auto.json")


def _leggi_stato() -> dict:
    try:
        s = json.loads(_file_stato().read_text())
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def _salva_stato(s: dict) -> None:
    f = _file_stato()
    try:
        t = f.with_name(f.name + ".tmp")
        t.write_text(json.dumps(s, ensure_ascii=False))
        t.replace(f)
    except OSError as e:
        log.warning("backup automatico: non scrivo %s: %s", f, e)


def _quando(nome: str) -> dt.datetime | None:
    m = AUTO_NOME.fullmatch(nome)
    if not m:
        return None
    try:
        return dt.datetime.strptime(m[1], "%Y-%m-%d_%H%M%S").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def elenco_automatici(dove: Path) -> list[tuple[dt.datetime, str, Path]]:
    """(ora dal nome, nome, percorso) degli automatici, il più recente prima. Solo nomi: un file tolto dal disco da
    iCloud resta con lo stesso nome, o (macOS più vecchi) diventa `.<nome>.icloud`; in nessun caso si apre."""
    ff = []
    for p in dove.iterdir():
        nome = p.name[1:-len(".icloud")] if p.name.startswith(".") and p.name.endswith(".icloud") else p.name
        quando = _quando(nome)
        if quando:
            ff.append((quando, nome, p))
    return sorted(ff, reverse=True)


def da_tenere(date: list[dt.datetime]) -> set[dt.datetime]:
    """Il più recente di ciascuno degli ultimi 7 giorni che hanno un backup, poi il più recente di ciascuna delle
    4 settimane precedenti (ISO) non già coperte dai giornalieri. Giorni UTC, come i nomi."""
    ordine = sorted(date, reverse=True)
    giorni: dict = {}
    for d in ordine:
        if d.date() not in giorni and len(giorni) < GIORNALIERI:
            giorni[d.date()] = d
    coperte = {d.isocalendar()[:2] for d in giorni.values()}
    settimane: dict = {}
    for d in ordine:
        s = d.isocalendar()[:2]
        if s not in coperte and s not in settimane and len(settimane) < SETTIMANALI:
            settimane[s] = d
    return set(giorni.values()) | set(settimane.values())


def _ruota(dove: Path, nuovo: str) -> list[str]:
    """Cancella gli automatici di troppo; `nuovo` resta sempre. Torna gli avvisi (il backup è comunque riuscito)."""
    avvisi = []
    try:
        ff = elenco_automatici(dove)
        tieni = da_tenere([q for q, _, _ in ff])
        for quando, nome, p in ff:
            if nome != nuovo and quando not in tieni:
                try:
                    p.unlink()
                except OSError as e:
                    avvisi.append(f"non cancello {nome}: {e.strerror}")
    except OSError as e:
        avvisi.append(f"rotazione non fatta: {e.strerror}")
    return avvisi


def _sha256(f: Path) -> str:
    with f.open("rb") as h:
        return hashlib.file_digest(h, "sha256").hexdigest()


def _scrivi_automatico(dove: Path, dsn: str | None, quando: dt.datetime) -> dict:
    """Con il lucchetto già preso."""
    if not dove.is_dir():
        raise ErroreExport(f"la cartella {dove} non c'è")
    env = _ambiente(dsn or db.url())
    # i resti di un backup ucciso a metà: solo i nostri
    for p in Path(tempfile.gettempdir()).glob("lab-auto-*"):
        shutil.rmtree(p, ignore_errors=True)
    for p in dove.glob("lab-auto_*" + SUFFISSO + ".tmp"):
        if _quando(p.name.removesuffix(".tmp")):
            p.unlink(missing_ok=True)
    nome = _nome("lab-auto_", quando)
    f, tmp = dove / nome, dove / (nome + ".tmp")
    with tempfile.TemporaryDirectory(prefix="lab-auto-") as t:
        locale = Path(t) / nome
        tabelle = _dump(locale, env)
        _esegui([_programma("pg_restore"), "--file", os.devnull, str(locale)], env)     # si legge fino in fondo
        try:
            shutil.copyfile(locale, tmp)
            if _sha256(tmp) != _sha256(locale):
                raise ErroreExport("la copia nella cartella non è uguale al dump")
            tmp.replace(f)
        finally:
            tmp.unlink(missing_ok=True)
    return _info(f) | {"tabelle": tabelle, "il": quando.isoformat(timespec="seconds")}


def _ultimo_riuscito(s: dict) -> dict | None:
    """Il più recente fra gli automatici nella cartella (se la cartella c'è, contano i file: se li togli, si rifà);
    senza cartella, quello scritto nello stato."""
    d = cartella_auto()
    try:
        if d and d.is_dir():
            for quando, nome, p in elenco_automatici(d):
                byte = p.stat().st_size if p.name == nome else None
                return {"nome": nome, "il": quando.isoformat(timespec="seconds"), "byte": byte}
            return None
    except OSError:
        pass
    return s.get("riuscito")


def scaduto(adesso: dt.datetime | None = None) -> bool:
    """È ora di un backup automatico? Più di 24 ore dall'ultimo riuscito, e non appena dopo un fallimento."""
    adesso = adesso or _adesso()
    s = _leggi_stato()
    u = _ultimo_riuscito(s)
    if u and adesso - dt.datetime.fromisoformat(u["il"]) < AUTO_OGNI:
        return False
    t = s.get("tentativo")
    return not (t and not t["ok"] and adesso - dt.datetime.fromisoformat(t["il"]) < AUTO_RIPROVA)


def automatico(dsn: str | None = None, adesso: dt.datetime | None = None) -> dict | None:
    """Il backup automatico, se è ora: None se non c'è niente da fare (o c'è già un export), altrimenti l'esito.
    Non solleva mai: il motivo di un fallimento resta nello stato, per il desk."""
    d = cartella_auto()
    if not d:
        return None
    adesso = adesso or _adesso()
    try:
        with _uno_alla_volta():
            if not scaduto(adesso):
                return None
            try:
                r = _scrivi_automatico(d, dsn, adesso)
            except Exception as e:                   # noqa: BLE001 - qualunque sia, si deve vedere nel desk
                motivo = str(e)[-600:] if isinstance(e, ErroreExport) else f"{type(e).__name__}: {e}"[-600:]
                log.warning("backup automatico fallito: %s", motivo)
                esito = {"il": adesso.isoformat(timespec="seconds"), "ok": False, "motivo": motivo}
                _salva_stato(_leggi_stato() | {"tentativo": esito})
                return esito
            avvisi = _ruota(d, r["nome"])
            esito = {"il": r["il"], "ok": True, "motivo": "; ".join(avvisi)[:600] or None}
            _salva_stato({"tentativo": esito, "riuscito": {k: r[k] for k in ("nome", "il", "byte")}})
            log.info("backup automatico: %s", r["nome"])
            return esito
    except Occupato:
        return None                                  # c'è il bottone: si riprova al giro dopo


def se_serve() -> None:
    """Il giro del lavoratore (lab/run.py): guarda al più una volta al minuto."""
    global _prossimo_controllo
    if not cartella_auto() or time.monotonic() < _prossimo_controllo:
        return
    _prossimo_controllo = time.monotonic() + AUTO_CONTROLLO_S
    try:
        automatico()
    except Exception:                                # noqa: BLE001 - il lavoratore non muore
        log.exception("backup automatico")


def stato_automatico(adesso: dt.datetime | None = None) -> dict:
    """Per il desk: dove va, l'ultimo riuscito, l'ultimo tentativo e gli avvisi già pronti."""
    adesso = adesso or _adesso()
    d, s = cartella_auto(), _leggi_stato()
    montata = bool(d and d.is_dir())
    u, t = _ultimo_riuscito(s), s.get("tentativo")
    avvisi = []
    if not montata:
        avvisi.append(f"La cartella del backup automatico non c'è ({d}): se la ricrei, riavvia il Lab.")
    if t and not t["ok"]:
        avvisi.append(f"L'ultimo tentativo di backup automatico è fallito: {t['motivo']}")
    if not u:
        avvisi.append("Nessun backup automatico riuscito.")
    elif adesso - dt.datetime.fromisoformat(u["il"]) > AUTO_RITARDO:
        avvisi.append("L'ultimo backup automatico riuscito ha più di 2 giorni.")
    return {"dove": os.environ.get("LAB_BACKUP_AUTO_DOVE") or str(d), "montata": montata,
            "ultimo": u, "tentativo": t, "avvisi": avvisi}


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

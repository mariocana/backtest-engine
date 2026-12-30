"""Le run del motore: chi può chiederle, su quali finestre, e il lavoratore che le esegue.

Le run del motore. L'OOS è il passo di pipeline (fase 5b): solo dopo l'IS passato, una volta sola, e lo chiedono
solo Mario e il giudice.

| tipo   | finestra                                   | codice                       | chi           |
|--------|--------------------------------------------|------------------------------|---------------|
| misura | perimetro.misura.periodo (2020-2024)       | legato a ipotesi o SPEC      | Mario, agente |
| meccanica | come la misura, ma solo conteggi, giorni e orari (meccanica.py): non conta nel tetto | ipotesi o SPEC | Mario, agente |
| s1     | gli ultimi s1_giorni di dati (meccanica)   | legato a una SPEC bloccata   | Mario, agente |
| is     | pipeline.finestre is_dal -> is_al          | legato a una SPEC bloccata   | Mario         |
| oos    | oos_dal -> ultimo giorno completo          | legato a una SPEC bloccata   | Mario, giudice|
| griglia | come is                                   | legato a una SPEC bloccata   | Mario, giudice|
| ritardo | come is, dopo l'IS valido (ritardo.py)    | legato a una SPEC bloccata   | Mario, giudice|

Prima di ogni run (tranne la meccanica) il troncamento della meccanica deve passare, e prima dell'OOS serve la
revisione critica: le due regole stanno in lab/cancelli.py.

griglia e ritardo sono informative: niente report, niente posti nel tetto, non contano come sguardo.

Le regole, da misura.py, cli.py e dal perimetro del Lab:
- ogni run è uno sguardo ai dati e resta nella catena (voce `run`), anche se fallisce;
- tetto mensile della misura (perimetro.misura.idee_al_mese_max): conta le idee la cui PRIMA misura
  cade nel mese, per catena; rimisurare un'idea non è uno sguardo nuovo;
- la misura si legge con i minimi di ogni destinazione del perimetro, nella versione della richiesta (dal
  07/12/2026 un'idea non ha destinazione: la ricerca non sa a quale conto andrà): è SOTTO soglia solo se manca i
  minimi di tutte; la voce `measure` dice quali passa e cosa manca a ciascuna, non uccide (lo decide chi legge);
- un'idea uccisa non si rimisura e non si rigira.

Il lavoratore prende una run alla volta (FOR UPDATE SKIP LOCKED), prepara i CSV da datalake e lancia
lab.esecutore in un processo senza DATABASE_URL né token.

Run interrotte (28/12/2026): chi esegue una run tiene un lock di sessione di Postgres sul suo numero, che cade quando
il processo muore. Una run presa, senza esito e senza lock è rimasta a metà: il lavoratore la chiude subito come
errore "interrotta" (alla partenza, senza aspettare) e la richiede da capo, una volta sola, con gli stessi cancelli
di ogni richiesta. L'OOS mai: resta segnato e lo richiede chi decide.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psycopg

from lab import cancelli, catena, dati_lake, esporta_db, impostazioni, strategie
from lab.strategie import Doppione, NonTrovata, Rifiutata, Vietato

ENGINE = Path(__file__).resolve().parents[1]
TIPI = ("misura", "meccanica", "s1", "is", "oos", "griglia", "ritardo")
TIPI_AGENTE = ("misura", "meccanica", "s1")
TIPI_GIUDICE = ("oos", "griglia", "ritardo")   # griglia (fase 6) e ritardo mai a chi scrive: sarebbero macchine per tarare
TIMEOUT_S = int(os.environ.get("LAB_RUN_TIMEOUT", "1800"))
TIMEOUT_GRIGLIA_S = 4 * TIMEOUT_S        # la griglia (fase 6): fino a 200 punti, circa 10 s l'uno su NQ a 1 minuto
MEMORIA_MAX = int(os.environ.get("LAB_RUN_MEMORIA_MB", "6144")) * 2**20
log = logging.getLogger("lab.run")
BLOCCO_RUN = 0x72756E                     # pg_advisory_lock(BLOCCO_RUN, id): la run ha un processo vivo


# ---------------------------------------------------------------- richiesta

def _mese(ts: str) -> str:
    return ts[:7]


def idee_misurate_nel_mese(conn: psycopg.Connection, catena_: str, mese: str) -> dict[str, str]:
    """{idea: ts della prima misura} per le idee la cui prima misura (voce `measure` importata o
    run di tipo misura) cade nel mese "AAAA-MM"."""
    prima: dict[str, str] = {}
    for (raw,) in conn.execute("SELECT raw FROM evento WHERE catena = %s AND kind IN ('measure', 'run') "
                               "ORDER BY seq", (catena_,)):
        v = json.loads(raw)
        if v["kind"] == "measure" or v.get("tipo") == "misura":
            prima.setdefault(v["idea"], v["ts"])
    return {i: ts for i, ts in prima.items() if _mese(ts) == mese}


def misurate_e_passate(conn: psycopg.Connection, catena_: str, mese: str) -> dict:
    """Quanti tentativi ci sono stati in un mese, per leggere accanto a un «sopra i minimi» (28/12/2026). Solo
    informazione: nessuna soglia la usa.

    provate: le idee di quella catena con almeno una misura finita (voce `measure`) nel mese "AAAA-MM" (UTC). Ogni
    slug conta una volta, anche se misurato più volte; una variante è un'idea a sé; una run di misura in errore non
    conta. passate: fra quelle, le idee con almeno una misura del mese sopra i minimi di almeno una destinazione,
    ognuna con il perimetro del suo giorno."""
    passate: dict[str, bool] = {}
    for (raw,) in conn.execute("SELECT raw FROM evento WHERE catena = %s AND kind = 'measure' AND idea IS NOT NULL "
                               "ORDER BY seq", (catena_,)):
        v = json.loads(raw)
        if _mese(v["ts"]) == mese:
            sopra = bool(v["sopra_per"]) if "sopra_per" in v else not v.get("sotto_soglia")
            passate[v["idea"]] = passate.get(v["idea"], False) or sopra
    return {"mese": mese, "provate": len(passate), "passate": sum(passate.values())}


def con_la_misura(conn: psycopg.Connection, r: dict) -> dict:
    """Una run di misura finita, con l'esito sulle soglie (la sua voce `measure`) e i tentativi del suo mese."""
    if r["tipo"] != "misura" or r["stato"] != "fatta":
        return r
    for e in reversed(strategie.eventi(conn, r["slug"])):
        if e.get("kind") == "measure" and e.get("run_id") == r["id"]:
            return r | {"misura": {"sopra_per": e.get("sopra_per"), "sotto_soglia": e.get("sotto_soglia"),
                                   "nel_mese": misurate_e_passate(conn, e["catena"], _mese(e["ts"]))}}
    return r


def _parametri(p: dict) -> dict:
    if not isinstance(p, dict):
        raise Rifiutata("parametri: un oggetto nome -> valore")
    for k, v in p.items():
        if not isinstance(k, str) or not k.isidentifier():
            raise Rifiutata(f"parametro {k!r}: nome non valido")
        if not isinstance(v, (int, float, bool)):
            raise Rifiutata(f"parametro {k}: solo numeri o true/false, come --set di esegui.py")
    return p


def chiedi(conn: psycopg.Connection, slug: str, tipo: str, ruolo: str, parametri: dict | None = None,
           codice_versione: int | None = None, giorno: str | None = None, rilancio_di: int | None = None) -> dict:
    if tipo not in TIPI:
        raise Rifiutata(f"il tipo è uno di {TIPI}")
    permessi = {"mario": TIPI, "agente": TIPI_AGENTE, "giudice": TIPI_GIUDICE}.get(ruolo, ())
    if tipo not in permessi:
        raise Vietato(f"il ruolo {ruolo} chiede solo {permessi}")
    parametri = _parametri(parametri or {})
    if giorno is not None:
        if tipo != "meccanica":
            raise Rifiutata("giorno vale solo per la meccanica (come meccanica.py --giorno)")
        try:
            dt.date.fromisoformat(giorno)
        except ValueError:
            raise Rifiutata(f"giorno {giorno!r}: AAAA-MM-GG") from None
        parametri = parametri | {"__giorno__": giorno}
    if tipo == "griglia" and parametri:
        raise Rifiutata("la griglia prende gli intervalli dalla SPEC bloccata, non dalla richiesta")
    if tipo == "ritardo" and parametri:
        raise Rifiutata("il ritardo gira con gli input della SPEC: non prende parametri")
    if tipo == "s1" and parametri:
        raise Rifiutata("lo S1 gira con gli input della SPEC: guarda gli ultimi giorni, che sono OOS, e non si tara "
                        "(esegui.py: un input cambiato va scritto nella SPEC)")
    with conn.transaction():
        strategie._lock(conn, slug)
        s, _ = strategie._aperta(conn, slug, "una run")
        k = strategie.codice(conn, slug, "python", codice_versione)
        _notte_come_orizzonte(conn, s, k)
        if tipo == "oos":
            _oos_permesso(conn, slug)
        if tipo == "ritardo":
            _is_valido(conn, slug, "il ritardo si misura")
        if tipo in ("s1", "is", "oos", "griglia", "ritardo") and k["doc_tipo"] != "spec":
            raise Rifiutata(f"{tipo}: il codice python v{k['versione']} è legato all'ipotesi, non a una SPEC bloccata")
        extra = {}
        if tipo == "griglia":
            extra = _griglia_permessa(conn, slug, k)
        # i cancelli (lab/cancelli.py) prima di tutto ciò che consuma: tetto, sguardo, riga della run
        if tipo == "oos":
            extra |= cancelli.oos_motore(conn, slug, k, parametri)
        if tipo in cancelli.CON_TRONCAMENTO:
            extra |= cancelli.troncamento(conn, slug, tipo, ruolo, k, parametri)
        if tipo == "meccanica":
            imp_tipo, imp_v = "perimetro", impostazioni.ultima(conn, "perimetro")["versione"]
        elif tipo == "misura":
            per = impostazioni.ultima(conn, "perimetro")
            imp_tipo, imp_v = "perimetro", per["versione"]
            mese = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
            gia = idee_misurate_nel_mese(conn, s["catena"], mese)
            tetto = impostazioni.modello(conn, "perimetro", imp_v).misura.idee_al_mese_max
            if not _misurata_prima(conn, s["catena"], slug) and len(gia) >= tetto:
                raise Rifiutata(f"tetto mensile raggiunto: {len(gia)} idee misurate in {mese} nella catena "
                                f"{s['catena']} (massimo {tetto}, perimetro v{imp_v}). L'idea aspetta il mese prossimo")
        else:
            pp = impostazioni.ultima(conn, "pipeline")
            imp_tipo, imp_v = "pipeline", pp["versione"]
        (rid,) = conn.execute(
            "INSERT INTO run (slug, tipo, codice_versione, parametri, impostazione_tipo, impostazione_versione, autore) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (slug, tipo, k["versione"], json.dumps(parametri), imp_tipo, imp_v, ruolo)).fetchone()
        catena.aggiungi(conn, s["catena"], "run", {
            "idea": slug, "run_id": rid, "tipo": tipo, "codice_versione": k["versione"], "codice_sha256": k["sha256"],
            "parametri": parametri, f"{imp_tipo}_versione": imp_v} | extra
            | ({} if rilancio_di is None else {"rilancio_di": rilancio_di}))
    return leggi(conn, rid)


def _griglia_permessa(conn: psycopg.Connection, slug: str, k: dict) -> dict:
    """La griglia (fase 6): intervalli dal blocco griglia della SPEC bloccata del codice, punti entro il massimo.
    Ritorna quello che va nella catena: lo sha della SPEC, degli intervalli e quanti punti."""
    from lab import robustezza
    spec = strategie.documento(conn, slug, "spec", k["doc_versione"])
    try:
        interv = robustezza.intervalli(spec["testo"])
        if interv is None:
            raise Rifiutata(f"la SPEC v{k['doc_versione']} di {slug} non ha il blocco griglia con gli intervalli: "
                            "si scrivono nella SPEC prima delle run (decisione d)")
        pts = robustezza.punti(interv, robustezza.default_di(k["testo"]))
    except robustezza.GrigliaNonValida as e:
        raise Rifiutata(f"griglia: {e}") from None
    h = hashlib.sha256(json.dumps(interv, sort_keys=True).encode()).hexdigest()
    return {"spec_versione": k["doc_versione"], "spec_sha256": spec["sha256"], "griglia_sha256": h,
            "griglia_punti": len(pts)}


def _notte_come_orizzonte(conn: psycopg.Connection, s: dict, k: dict) -> None:
    """Un'idea daily o swing misurata da un motore che chiude a fine sessione (o il contrario) darebbe numeri
    di un'altra strategia, senza errori: il motore deve tenere la notte se e solo se l'orizzonte la tiene."""
    o = impostazioni.modello(conn, "perimetro", impostazioni.ultima(conn, "perimetro")["versione"]) \
        .orizzonti.get(s["orizzonte"] or "")
    if o is None:
        return
    notte = bool((k["motore"] or {}).get("notte", False))
    if notte == o.flat_a_fine_giornata:
        cosa = ("terrebbe le posizioni oltre la sessione, ma l'orizzonte è flat a fine giornata (togli notte=True)"
                if notte else "chiuderebbe le posizioni a fine sessione, ma l'orizzonte le tiene la notte "
                              "(serve notte=True nei dati del motore)")
        raise Rifiutata(f"orizzonte {s['orizzonte']!r}: il codice python v{k['versione']} {cosa}")


def _is_valido(conn: psycopg.Connection, slug: str, cosa: str) -> None:
    from lab import verdetti
    if (verdetti.finale(conn, slug, "is") or {}).get("esito") not in verdetti.DEVE_ESSERE["is"]:
        raise Rifiutata(f"{cosa} solo dopo l'IS giudicato valido")


def _oos_permesso(conn: psycopg.Connection, slug: str) -> None:
    """L'OOS dal motore è il passo della costruzione: dopo l'IS valido, una volta sola."""
    from lab import verdetti
    _is_valido(conn, slug, "l'OOS si gira")
    if any(v["fase"] == "oos" and v["esito"] != "invalido" for v in verdetti._verdetti(conn, [slug])):
        raise Doppione(f"l'OOS di {slug} è già stato giudicato: non si rigira")
    rep = conn.execute("SELECT fonte FROM report WHERE slug = %s AND fase = 'oos' LIMIT 1", (slug,)).fetchone()
    if rep:                                               # anche un OOS di MultiCharts: il motore sarebbe un secondo sguardo
        raise Doppione(f"c'è già un report OOS di {slug} ({rep[0]}): l'OOS si gira una volta sola; "
                       "se è di MultiCharts, il motore non lo rigira (la replica va dal motore a MC, non al contrario)")
    # una run OOS già fatta, in corso, o finita in errore DOPO aver calcolato (metriche salvate: l'OOS è stato
    # visto) conta come lo sguardo; un errore prima del calcolo (dati, eccezione della strategia) no
    usata = conn.execute("SELECT r.id FROM run r LEFT JOIN run_esito e ON e.run_id = r.id WHERE r.slug = %s "
                         "AND r.tipo = 'oos' AND (e.esito IS NULL OR e.esito = 'fatta' OR e.metriche IS NOT NULL "
                         "AND e.metriche <> 'null'::jsonb)", (slug,)).fetchone()
    if usata:
        raise Doppione(f"c'è già una run OOS di {slug} (run {usata[0]}): l'OOS si gira una volta sola")


def _misurata_prima(conn: psycopg.Connection, catena_: str, slug: str) -> bool:
    for (raw,) in conn.execute("SELECT raw FROM evento WHERE catena = %s AND idea = %s AND kind IN ('measure', 'run')",
                               (catena_, slug)):
        v = json.loads(raw)
        if v["kind"] == "measure" or v.get("tipo") == "misura":
            return True
    return False


# ---------------------------------------------------------------- lettura

_COLS = ("r.id, r.slug, r.tipo, r.codice_versione, r.parametri, r.impostazione_tipo, r.impostazione_versione, "
         "r.autore, r.chiesta_il, p.lavoratore, p.presa_il, e.esito, e.dal, e.al, e.motore_commit, e.dati, "
         "e.parametri, e.metriche, e.report_ids, e.errore, e.durata_s, e.finita_il")
_DA = "FROM run r LEFT JOIN run_presa p ON p.run_id = r.id LEFT JOIN run_esito e ON e.run_id = r.id"


def _riga(t: tuple) -> dict:
    (i, slug, tipo, cv, par, it, iv, aut, chiesta, lav, presa, esito, dal, al, commit, dati, usati, met,
     rep, err, dur, finita) = t
    stato = esito or ("in corso" if presa else "in coda")
    iso = lambda x: x.isoformat() if x else None
    return {"id": i, "slug": slug, "tipo": tipo, "codice_versione": cv, "parametri": par,
            "impostazione": {"tipo": it, "versione": iv}, "autore": aut, "chiesta_il": iso(chiesta),
            "stato": stato, "lavoratore": lav, "presa_il": iso(presa), "dal": iso(dal), "al": iso(al),
            "motore_commit": commit, "dati": dati, "parametri_usati": usati, "metriche": met,
            "report_ids": list(rep or []), "errore": err, "durata_s": float(dur) if dur is not None else None,
            "finita_il": iso(finita)}


def leggi(conn: psycopg.Connection, run_id: int) -> dict:
    t = conn.execute(f"SELECT {_COLS} {_DA} WHERE r.id = %s", (run_id,)).fetchone()
    if t is None:
        raise NonTrovata(f"nessuna run {run_id}")
    return _riga(t)


def elenco(conn: psycopg.Connection, slug: str) -> list[dict]:
    strategie.strategia(conn, slug)
    out = [_riga(t) for t in conn.execute(f"SELECT {_COLS} {_DA} WHERE r.slug = %s ORDER BY r.id", (slug,))]
    for r in out:                         # la curva della misura (un punto per trade) solo leggendo la run
        if isinstance(r["metriche"], dict) and "curva" in r["metriche"]:
            r["metriche"] = {k: v for k, v in r["metriche"].items() if k != "curva"} | {"curva_punti": len(r["metriche"]["curva"])}
        if isinstance(r["metriche"], dict) and "punti" in r["metriche"]:      # la griglia: i punti nella robustezza
            r["metriche"] = {k: v for k, v in r["metriche"].items() if k != "punti"} | {"punti_n": len(r["metriche"]["punti"])}
    return out


def per_ruolo(r: dict, ruolo: str) -> dict:
    """Chi scrive non vede i numeri: all'agente solo quanti trade, niente report né dati. Anche per lo S1,
    che guarda gli ultimi giorni (OOS): il netto lì sarebbe uno sguardo all'OOS."""
    from lab.auth import vede_numeri
    if vede_numeri(ruolo):
        return r
    out = dict(r, report_ids=None, dati=None)
    if r["tipo"] == "ritardo":                                    # niente, neanche quanti trade
        out["metriche"] = None
    elif r["metriche"] is not None and r["tipo"] != "meccanica":    # la meccanica è fatta per chi scrive
        out["metriche"] = {"trade": r["metriche"].get("trade")}
    return out


# ---------------------------------------------------------------- il lavoratore

def _blocca(conn: psycopg.Connection, run_id: int) -> bool:
    return conn.execute("SELECT pg_try_advisory_lock(%s, %s)", (BLOCCO_RUN, run_id)).fetchone()[0]


def _sblocca(conn: psycopg.Connection, run_id: int) -> None:
    conn.execute("SELECT pg_advisory_unlock(%s, %s)", (BLOCCO_RUN, run_id))


def recupera_interrotte(conn: psycopg.Connection) -> int:
    """Chiude le run prese e mai finite che nessun processo sta eseguendo (riavvio, lavoratore morto) e richiede da
    capo quelle che si possono rifare da sole (_rilancia). Ritorna quante ne ha chiuse."""
    orfane = [r for (r,) in conn.execute(
        "SELECT p.run_id FROM run_presa p LEFT JOIN run_esito e ON e.run_id = p.run_id WHERE e.run_id IS NULL "
        "ORDER BY p.run_id").fetchall()]
    chiuse = 0
    for rid in orfane:
        if not _blocca(conn, rid):                    # qualcuno la sta eseguendo
            continue
        try:
            with conn.transaction():
                conn.execute("SELECT 1 FROM run WHERE id = %s FOR UPDATE", (rid,))
                if conn.execute("SELECT 1 FROM run_esito WHERE run_id = %s", (rid,)).fetchone():
                    continue                          # finita nel frattempo
                errore = "interrotta: " + _rilancia(conn, leggi(conn, rid))
                _chiudi(conn, rid, {"ok": False, "errore": errore}, None, 0.0, [])
            chiuse += 1
            log.warning("run %d %s", rid, errore)
        except Exception:                             # noqa: BLE001 - una run non chiudibile non ferma le altre
            log.exception("run %d interrotta: non riesco a chiuderla", rid)
        finally:
            _sblocca(conn, rid)
    return chiuse


def _rilancia(conn: psycopg.Connection, r: dict) -> str:
    """Richiede da capo una run interrotta, se si può fare da soli, e dice com'è andata (finisce nel suo errore).
    Mai l'OOS (si guarda una volta sola: decide chi lo chiede) e una volta sola: una run che fa cadere il Lab lo
    farebbe a ogni partenza."""
    if r["tipo"] == "oos":
        visto = conn.execute("SELECT 1 FROM report WHERE slug = %s AND fase = 'oos' LIMIT 1", (r["slug"],)).fetchone()
        return "l'OOS non si rifà da solo. " + ("C'è già un report OOS: non si rigira" if visto else
                                               "Nessun risultato salvato: va richiesto a mano")
    voce = next((v for v in strategie.eventi(conn, r["slug"]) if v["kind"] == "run" and v["run_id"] == r["id"]), {})
    if "rilancio_di" in voce:
        return "era già un rilancio, non la rifaccio da sola: va richiesta a mano"
    par = dict(r["parametri"])
    giorno = par.pop("__giorno__", None)
    try:
        nuova = chiedi(conn, r["slug"], r["tipo"], r["autore"], par, r["codice_versione"], giorno, rilancio_di=r["id"])
    except strategie.ErroreStrategia as e:
        return f"non rifatta: {e}"
    except Exception as e:                       # noqa: BLE001 - si chiude comunque: la coda non si deve fermare
        log.exception("run %d: rilancio fallito", r["id"])
        return f"non rifatta: {type(e).__name__}: {e}"
    return f"rifatta da sola nella run #{nuova['id']}"


def prendi(conn: psycopg.Connection, lavoratore: str) -> int | None:
    """La prossima run in coda, con il suo lock (da prima che la presa si veda): lo toglie esegui_prossima."""
    with conn.transaction():
        r = conn.execute("SELECT r.id FROM run r WHERE NOT EXISTS (SELECT 1 FROM run_presa p WHERE p.run_id = r.id) "
                         "ORDER BY r.id LIMIT 1 FOR UPDATE OF r SKIP LOCKED").fetchone()
        if r is None:
            return None
        if not _blocca(conn, r[0]):
            return None
        conn.execute("INSERT INTO run_presa (run_id, lavoratore) VALUES (%s, %s)", (r[0], lavoratore))
    return r[0]


def ambiente(dati_dir: Path) -> dict:
    """L'ambiente del processo della strategia: niente segreti."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONPATH": str(ENGINE),
           "DATALAKE_DATA": str(dati_dir), "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    if os.environ.get("DATI_CACHE_MAX_GB"):          # il tetto della cache dei minuti (dati.py)
        env["DATI_CACHE_MAX_GB"] = os.environ["DATI_CACHE_MAX_GB"]
    return env


UTENTE = os.environ.get("LAB_RUN_UTENTE", "strategia")


def utente_strategia() -> str | None:
    """Se il servizio gira come root (il container), il codice della strategia gira come un utente senza
    privilegi: non legge /proc/1/environ (DATABASE_URL, token) né scrive il codice del servizio.
    Da root senza quell'utente non si esegue niente."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    import pwd
    try:
        pwd.getpwnam(UTENTE)
    except KeyError:
        raise RuntimeError(f"il servizio gira come root e manca l'utente {UTENTE!r}: "
                           "non eseguo codice di strategie come root (Dockerfile: useradd)") from None
    return UTENTE


def _commit_motore() -> str:
    sha = os.environ.get("RAILWAY_GIT_COMMIT_SHA")
    if sha:
        return sha[:12]
    try:
        return subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=ENGINE, capture_output=True,
                              text=True, check=True).stdout.strip() or "?"
    except (OSError, subprocess.CalledProcessError):
        return "?"


def esegui(conn: psycopg.Connection, run_id: int) -> dict:
    r = leggi(conn, run_id)
    k = strategie.codice(conn, r["slug"], "python", r["codice_versione"])
    inizio = time.monotonic()
    if r["tipo"] == "oos" and (no := _oos_alla_partenza(conn, r, k)):
        return _chiudi(conn, run_id, {"ok": False, "errore": no}, None, 0.0, [])
    req = {"tipo": r["tipo"], "codice": k["testo"], "motore": k["motore"], "parametri": r["parametri"],
           "nome": r["slug"], "dal": None, "al": None, "s1_giorni": None, "memoria_max": MEMORIA_MAX}
    imp = impostazioni.modello(conn, r["impostazione"]["tipo"], r["impostazione"]["versione"])
    if r["tipo"] in ("misura", "meccanica"):
        req["dal"], req["al"] = (d.isoformat() for d in imp.misura.periodo)
        req["slippage_tick_per_lato"] = imp.slippage(k["motore"]["simbolo"])   # la meccanica non lo usa
        req["giorno"] = req["parametri"].pop("__giorno__", None) if isinstance(req["parametri"], dict) else None
    elif r["tipo"] in ("is", "griglia", "ritardo"):   # griglia e ritardo solo sull'IS (decisione c): mai oltre is_al
        req["dal"], req["al"] = imp.finestre.is_dal.isoformat(), imp.finestre.is_al.isoformat()
        if r["tipo"] == "griglia":
            from lab import robustezza
            spec = strategie.documento(conn, r["slug"], "spec", k["doc_versione"])
            req["intervalli"] = robustezza.intervalli(spec["testo"])
            req["punti"] = robustezza.punti(req["intervalli"], robustezza.default_di(k["testo"]))
            pv, tick_di = simulatore_tick(conn)
            req["slippage_tick_per_lato"] = tick_di(k["motore"]["simbolo"])
    elif r["tipo"] == "oos":
        req["dal"] = imp.finestre.oos_dal.isoformat()       # fino all'ultimo giorno completo dei dati
    else:
        req["s1_giorni"] = imp.finestre.s1_giorni
    if r["tipo"] in ("s1", "is", "oos", "ritardo"):   # lo slippage è nel report (lab/slippage.py)
        req["slippage_tick_per_lato"] = simulatore_tick(conn)[1](k["motore"]["simbolo"])
    ris, impronta, file_report = in_processo(req, k["motore"]["simbolo"], f"run{run_id}_",
                                             TIMEOUT_GRIGLIA_S if r["tipo"] == "griglia" else TIMEOUT_S)
    return _chiudi(conn, run_id, ris, impronta, time.monotonic() - inizio, file_report, k)


def _oos_alla_partenza(conn: psycopg.Connection, r: dict, k: dict) -> str | None:
    """L'OOS non si disfa: mentre la run era in coda il codice può essere cambiato, o è arrivata una revisione con
    errori. Chiusa prima del calcolo non conta come sguardo. Solo per le richieste passate dai cancelli: quelle in
    coda da prima non hanno la revisione nella loro voce `run` e girano. (Le altre run non si ricontrollano: con una
    meccanica in coda non vengono accettate, e quelle chieste dopo girano dopo.)"""
    voce = next((v for v in strategie.eventi(conn, r["slug"]) if v["kind"] == "run" and v["run_id"] == r["id"]), {})
    if "revisione" not in voce:
        return None
    try:
        cancelli.oos_motore(conn, r["slug"], k, r["parametri"])
        cancelli.troncamento(conn, r["slug"], "oos", r["autore"], k, r["parametri"])
    except strategie.ErroreStrategia as e:
        return f"non partita: {e}"
    return None


def simulatore_tick(conn: psycopg.Connection):
    from lab import simulatore
    return simulatore.tick_perimetro(conn)


def in_processo(req: dict, simbolo: str, prefisso: str, timeout: int = TIMEOUT_S) -> tuple[dict, object, list]:
    """Il codice della strategia in un processo a parte: utente senza privilegi, ambiente senza segreti,
    memoria e tempo limitati. Ritorna (risultato, impronta dei dati, report .xlsx scritti)."""
    impronta = None
    with tempfile.TemporaryDirectory(prefix=prefisso) as tmp:
        cart = Path(tmp)
        try:
            impronta = dati_lake.prepara(simbolo, (req.get("motore") or {}).get("extra", ()))
            (cart / "richiesta.json").write_text(json.dumps(req))
            utente = utente_strategia()
            if utente:                                       # la cartella della run è sua
                import pwd
                u = pwd.getpwnam(utente)
                os.chown(cart, u.pw_uid, u.pw_gid)
                os.chown(cart / "richiesta.json", u.pw_uid, u.pw_gid)
            p = subprocess.run([sys.executable, "-m", "lab.esecutore", str(cart)], cwd=ENGINE,
                               env=ambiente(dati_lake.cartella()), timeout=timeout, capture_output=True,
                               user=utente, group=utente)
            f = cart / "risultato.json"
            ris = json.loads(f.read_text()) if f.exists() else {
                "ok": False, "errore": f"il processo non ha scritto un risultato (codice {p.returncode}; "
                                       f"memoria oltre {MEMORIA_MAX // 2**20} MB?): "
                                       + p.stderr.decode(errors="replace")[-1500:]}
        except dati_lake.ErroreDati as e:
            ris = {"ok": False, "errore": f"dati: {e}"}
        except RuntimeError as e:
            ris = {"ok": False, "errore": str(e)}
        except subprocess.TimeoutExpired:
            ris = {"ok": False, "errore": f"oltre {timeout} s"}
        file_report = [(x["nome_file"], (cart / x["nome_file"]).read_bytes()) for x in ris.get("report", [])] if ris.get("ok") else []
    return ris, impronta, file_report


def _pulisci(x):
    """NaN e infiniti (es. t con deviazione zero) diventano null: Postgres non li accetta nel JSON."""
    if isinstance(x, float) and (x != x or x in (float("inf"), float("-inf"))):
        return None
    if isinstance(x, dict):
        return {k: _pulisci(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_pulisci(v) for v in x]
    return x


def _chiudi(conn: psycopg.Connection, run_id: int, ris: dict, impronta, durata: float,
            file_report: list[tuple[str, bytes]], k: dict | None = None) -> dict:
    ris = _pulisci(ris)
    r = leggi(conn, run_id)
    s = strategie.strategia(conn, r["slug"])
    rep_ids, errore = [], None if ris.get("ok") else ris.get("errore", "errore")
    with conn.transaction():                      # report ed esito insieme: un riavvio non lascia report a metà
        conn.execute("SELECT 1 FROM run WHERE id = %s FOR UPDATE", (run_id,))
        if conn.execute("SELECT 1 FROM run_esito WHERE run_id = %s", (run_id,)).fetchone():
            return leggi(conn, run_id)            # già chiusa: di esiti ce n'è uno solo
        if ris.get("ok") and file_report:
            try:
                for nome, dati in file_report:
                    rep_ids.append(strategie.carica_report(conn, r["slug"], r["tipo"], k["doc_versione"], nome, dati,
                                                           "motore")["id"])
            except strategie.ErroreStrategia as e:            # es. idea uccisa mentre la run girava
                errore = f"report non salvato: {e}"
        esito = "fatta" if errore is None else "errore"
        conn.execute(
            "INSERT INTO run_esito (run_id, esito, dal, al, motore_commit, dati, parametri, metriche, report_ids, "
            "errore, durata_s) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (run_id, esito, ris.get("dal"), ris.get("al"), _commit_motore(), json.dumps(impronta),
             json.dumps(ris.get("parametri")), json.dumps(ris.get("metriche")), rep_ids,
             errore if errore is None else (errore + ("\n" + ris["traccia"] if ris.get("traccia") else ""))[:8000],
             round(durata, 2)))
        catena.aggiungi(conn, s["catena"], "run_esito", {"idea": r["slug"], "run_id": run_id, "esito": esito})
        if esito == "fatta" and r["tipo"] == "misura":
            per = impostazioni.modello(conn, "perimetro", r["impostazione"]["versione"])
            mancati = {d: per.check_measure(ris["metriche"], d) for d in per.destinazioni}
            sopra = [d for d, m in mancati.items() if not m]
            catena.aggiungi(conn, s["catena"], "measure", {
                # la curva (un punto per trade) resta nella run: nella catena i numeri, non i trade
                "idea": r["slug"], "metrics": {k: v for k, v in ris["metriche"].items() if k != "curva"}, "run_id": run_id,
                "perimetro_versione": r["impostazione"]["versione"], "destination": None,
                # quale statistica ha deciso (08/12/2026): il t dal perimetro v6, gli errori standard prima
                "statistica": "t" if any(d.t_min is not None for d in per.destinazioni.values()) else "errori_standard",
                "sopra_per": sopra, "mancati_per_destinazione": mancati,
                "sotto_soglia": [] if sopra else [f"{d}: {x}" for d, m in mancati.items() for x in m],
                "da_guardare": [f"{d}: {x}" for d in per.destinazioni for x in per.to_watch(ris["metriche"], d)]})
    return leggi(conn, run_id)


def esegui_prossima(conn: psycopg.Connection, lavoratore: str = "") -> dict | None:
    rid = prendi(conn, lavoratore or socket.gethostname())
    if rid is None:
        return None
    try:
        return esegui(conn, rid)
    finally:
        _sblocca(conn, rid)


def ciclo(pool, ferma: threading.Event, pausa_s: float = 2.0) -> None:
    """Il lavoratore dentro il servizio: una run alla volta, finché `ferma` non è acceso."""
    nome = f"{socket.gethostname()}:{os.getpid()}"
    while not ferma.is_set():
        esporta_db.se_serve()                               # il backup automatico: fra un lavoro e l'altro, mai insieme
        try:
            with pool.connection() as c:
                recupera_interrotte(c)
                fatta = esegui_prossima(c, nome)
                if fatta is None:                           # niente run: le simulazioni (lab/simulatore.py)
                    from lab import simulatore
                    fatta = simulatore.esegui_prossima(c, nome)
        except Exception:                                   # noqa: BLE001 - il lavoratore non muore
            import traceback
            traceback.print_exc()
            fatta = None
        if fatta is None:
            ferma.wait(pausa_s)

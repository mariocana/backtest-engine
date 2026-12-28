"""L'API del Lab.

Fase 1, eventi:
    GET  /health                              pubblico: il servizio e il DB rispondono
    GET  /api/io                              il ruolo del token
    GET  /api/verifica                        ogni catena (eventi e impostazioni) ricontrollata dal raw
    GET  /api/eventi                          gli eventi; il ruolo agente li vede senza numeri

Fase 2, impostazioni versionate (perimetro, pipeline, verifiche, prop_eval, prop_funded, book):
    GET  /api/impostazioni                    l'ultima versione di ogni tipo, senza corpo
    GET  /api/impostazioni/{tipo}             l'ultima versione (?versione=N per una vecchia, ?testo=1 col file d'origine)
    GET  /api/impostazioni/{tipo}/versioni    la storia
    GET  /api/impostazioni/{tipo}/diff        cosa cambia fra due versioni (?da=&a=, default l'ultima e quella prima)
    POST /api/impostazioni/{tipo}             solo Mario: {corpo, nota, base_versione} -> la versione successiva
    Il book ha una catena per prop: GET/diff/versioni vogliono ?chiave=<prop>; POST la prende da corpo.prop
    (base_versione: l'ultima di quella prop, 0 per il primo book). GET /api/impostazioni lo elenca con `libri`.
    GET  /api/book                            solo mario: le prop di prop_eval, ognuna con il suo book o nessuno
    GET  /api/book/{prop}                     solo mario: il book della prop, con il t IS e OOS di ogni voce e le soglie

La pagina della strategia, solo informativa (17/12/2026, nessuno stato e nessuna prova d'ingresso):
    GET  /api/strategie/{slug}/verifica-book   solo mario: la via A come checklist (soglie di verifica_prop) e, per ogni
                                               prop con un book, quante volte la strategia è stata misurata contro di lui
    POST /api/strategie/{slug}/misura-book {prop, micro?, dal?, al?}   solo mario: il gate marginale contro il book in
                                               vigore della prop (inverso se è già nel book); scrive la riga del contatore

Fase 3, strategie (agente = gli agenti locali: scrivono, ma non leggono report, trade, dossier e note):
    GET  /api/regole                                          le regole in vigore: versioni, regole fisse, soglie, prop
    GET  /api/strategie                                       elenco con passo, uccisa, ferma e i numeri (?catena=)
    PUT  /api/strategie/{slug}/versione {nome?, sessione?, fuso?, nota?}   solo mario: la scheda della versione
    GET  /api/destinazioni/live                              solo mario: le versioni con lo stato per il live
    GET  /api/destinazioni/{dest}/prove[?slug=]              solo mario: le prove d'ingresso (GET .../prove/{id}: il testo;
                                                             per la prop sono la sola storia, dal 17/12/2026 niente di nuovo)
    POST /api/destinazioni/live/{slug}/prova {micro?}        solo mario: la prova d'ingresso live (per la prop: 422)
    POST /api/destinazioni/live/{slug}/esclusione {esclusa, nota}  solo mario: esclude o riammette (per la prop: 422)
    GET  /api/conti[?destinazione=prop|live]                 solo mario: i conti, con i totali
    GET  /api/conti/{id}                                     solo mario: le versioni e i file
    GET  /api/conti/{id}/file/{file_id}                      solo mario: un file (dashboard, ordini, log, report)
    POST /api/conti {id, destinazione, corpo, nota}          solo mario: apre un conto
    POST /api/conti/{id} {corpo, nota, base_n}               solo mario: una versione nuova (numeri, chiusura)
    POST /api/conti/{id}/file?nome=                          solo mario: carica un file (corpo: i byte)
    GET  /api/sentinella                                     solo mario: l'ultimo battito, gli avvisi, il dal vivo
    GET  /api/sentinella/regole                              solo mario: le regole che il Lab manda alla sentinella
    GET  /api/conti/{id}/sentinella                          solo mario: le foto e gli avvisi di un conto
    GET  /api/bridge                                         solo mario: il bridge VPS-Mac (per la spia del desk)

Dal 02/12/2026 una strategia non ha uno stato di giudizio (niente VALIDATED, LIVE, verifiche, messa in live): la
costruzione finisce all'OOS; dove gira lo dicono i tab Prop e Live.
Strategie e versioni (01/12/2026): una riga del Lab è una VERSIONE; la STRATEGIA è la radice della sua famiglia
(madre). Elenco e dettaglio hanno `versione`: strategia, nome, grafico (simbolo, timeframe, sessione, fuso) e input.
Il book di una prop è l'impostazione `book` (prop, deciso_il, attivo_dal, strategie: [{slug, micro}]): una catena
di versioni per ogni prop, a scelta di Mario.

Il simulatore delle prop (mario e giudice; lab/simulatore.py, in background come le run):
    POST /api/simulazioni {strategie: [{slug, report_id?, micro?}], micro?, prop?, dal?, al?, n_sim?,
         funded?: {sezione?, prop?, migliori?, soglie?, n_sim?}, titolo?}
    GET  /api/simulazioni                                     le ultime, con lo stato
    GET  /api/simulazioni/{id}                                la richiesta e il risultato

L'export nel repo git (solo mario; lab/esporta.py): SPEC, codice, checklist e stato delle strategie del Lab.
    GET  /api/export                                          dove scrive (LAB_EXPORT_DIR, o null: solo zip)
    POST /api/export                                          scrive nella cartella montata: nuovi, cambiati, estranei
    GET  /api/export.zip                                      lo stesso export, da scaricare

L'export del database (solo mario; lab/esporta_db.py): pg_dump di tutto Postgres, dal bottone in Settings del desk.
    GET  /api/db/export                                       la cartella (LAB_BACKUP_DIR), se è montata, gli export fatti;
                                                             con LAB_BACKUP_AUTO_DIR anche `automatico` (ultimo backup,
                                                             ultimo tentativo, avvisi): lo fa il lavoratore delle run
    POST /api/db/export                                       un export nella cartella montata
    GET  /api/db/export.dump                                  senza cartella: un export da scaricare
    GET  /api/db/export/{nome}                                un export della cartella, da scaricare
    POST /api/strategie                                       un'idea nasce, dentro il perimetro
    GET  /api/strategie/{slug}                                nascita, stato, versioni, cronologia
    POST /api/strategie/{slug}/uccidi                         {passo, motivo}; l'agente solo al passo critic
    POST /api/strategie/{slug}/documenti/{tipo}               {testo}: ipotesi, critica, spec, dossier, nota
    GET  /api/strategie/{slug}/documenti/{tipo}               ?versione=
    POST /api/strategie/{slug}/spec/{versione}/blocca         pre-registrazione
    POST /api/strategie/{slug}/codice/{linguaggio}            {testo, nome_file, spec_versione, motore?}
    GET  /api/strategie/{slug}/codice/{linguaggio}            ?versione=
    GET  /api/strategie/{slug}/codice/{linguaggio}/esporta    il file, da incollare nel PowerLanguage Editor
    POST /api/strategie/{slug}/report?fase=&spec_versione=&nome_file=   solo Mario, corpo = il .xlsx
    GET  /api/report/{id}                                     solo Mario: settings e trade
    GET  /api/report/{id}/xlsx                                solo Mario: il file

Fase 4, run del motore (il lavoratore gira dentro il servizio; LAB_WORKER=0 lo spegne):
    POST /api/strategie/{slug}/run                            {tipo: misura|s1|is, parametri?, codice_versione?}
    POST /api/strategie/{slug}/run {tipo: "ritardo"}          l'IS con gli ingressi una barra dopo (mario, giudice)
    GET  /api/strategie/{slug}/run                            le run della strategia
    GET  /api/run/{id}                                        una run; all'agente niente metriche di misura e IS

I cancelli (lab/cancelli.py: troncamento prima di ogni run, revisione prima dell'OOS):
    POST /api/strategie/{slug}/deroghe-troncamento {run_id, motivo}   solo mario: la meccanica «non verificabile»
    POST /api/strategie/{slug}/revisioni {spec_versione, codice_versione?, el_versione?, errori_aperti, obiezioni, testo}
                                                              solo mario
    GET  /api/strategie/{slug}/revisioni                      mario e giudice

Fase 5a, giudizi e verdetti (mario e giudice; l'agente vede solo fase ed esito):
    POST /api/strategie/{slug}/giudizi                        {fase, report_id, report_x10_id?, entrata?, max_giorno?, flat?}
                                                              la costruzione: s1 (passa / bug), is e oos (valido)
    GET  /api/strategie/{slug}/giudizi                        i giudizi con i loro verdetti
    GET  /api/giudizi/{id}                                    un giudizio: esito dello script, metriche, preliminari, avvisi, testo
    POST /api/giudizi/{id}/verbale                            {esito?, nota?}: l'esito dello script, o invalido / sospeso / bug
                                                              (nessun verdetto manda al cimitero: uccide solo Mario)

Fase 7, per i client locali (lab/cliente.py):
    GET  /api/cerca?q=parole                                  cosa c'è già (lab.py cerca); all'agente niente dossier e note
    POST /api/note {slug?, testo}                             il diario (lab.py annota); senza slug, il log generale
    GET  /api/note                                            il log generale (mario, giudice)
    GET  /api/strategie/{slug}/spec/{v}/preregistrazione      via, k, varianti della famiglia, soglia t (lab.py prereg)

Fase 5b (mario e giudice):
    POST /api/strategie/{slug}/run {tipo: "oos"}              l'OOS dal motore: dopo l'IS passato, una volta sola
    (la verifica prop con un book scritto a mano non c'è più dal 02/12/2026: è la prova d'ingresso, /api/destinazioni)
    POST /api/giudizi/{id}/replica {report_mc_id}             il report MC che replica un giudizio del motore
    POST /api/strategie/{slug}/replica-python                 la replica sul python che c'è già (storico); esito dal Lab

Si avvia con:  DATABASE_URL=... LAB_TOKEN_MARIO=... uvicorn lab.api:app
Le migrazioni si applicano all'avvio.
"""
from __future__ import annotations

import datetime as dt
import logging
import json
import os
import shutil
import threading
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.background import BackgroundTask
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from lab import auth, book, cancelli, catena, conti, dal_vivo, db, sentinella, esporta, esporta_db, impostazioni, ingressi, modello, numeri, paperlab, python_storico, regole, trade_reali, robustezza, run, simulatore, slippage, strategie, verdetti, verifica_book
from lab.schemi import SUPERATI, TIPI

# Cosa vede un agente di un evento: chi, quando, cosa, di quale idea. Mai metriche, motivi o
# testi liberi, che portano numeri ("errori standard 2,75 < 3,0"). Lista bianca, non nera:
# un campo nuovo resta nascosto finché qualcuno non lo aggiunge qui.
CAMPI_AGENTE = ("seq", "ts", "kind", "idea", "title", "door", "horizon", "market", "destination",
                "parent", "step", "perimetro_versione", "tipo", "versione", "linguaggio", "spec_versione",
                "fase", "fonte", "sostituisce", "pipeline_versione",
                "ipotesi_versione", "run_id", "esito")


@asynccontextmanager
async def ciclo(app: FastAPI):
    app.state.tokens = auth.tokens()
    if not app.state.tokens:
        raise RuntimeError("nessun token: imposta LAB_TOKEN_MARIO (e LAB_TOKEN_AGENTE per gli agenti)")
    app.state.pool = ConnectionPool(db.url(), min_size=1, max_size=5, kwargs={"autocommit": True}, open=True)
    with app.state.pool.connection() as conn:
        app.state.migrazioni = db.migra(conn)
        strategie.allinea(conn)
    ferma = threading.Event()
    lavoratore = None
    if os.environ.get("LAB_WORKER", "1") != "0":
        lavoratore = threading.Thread(target=run.ciclo, args=(app.state.pool, ferma), name="lab-run", daemon=True)
        lavoratore.start()
    mod = None
    if os.environ.get("LAB_WORKER", "1") != "0":   # il modello in avanti (lab/modello.py): quando cambiano i dati
        mod = threading.Thread(target=modello.ciclo, args=(app.state.pool, ferma), name="lab-modello", daemon=True)
        mod.start()
    pl = None
    if os.environ.get("LAB_WORKER", "1") != "0":   # il Paperlab (lab/paperlab.py): giri e una generazione al giorno
        pl = threading.Thread(target=paperlab.ciclo, args=(app.state.pool, ferma), name="lab-paperlab", daemon=True)
        pl.start()
    sent = None
    if sentinella.configurata():                # regole.json e diario della sentinella, dal bridge (lab/sentinella.py)
        sent = threading.Thread(target=sentinella.ciclo, args=(app.state.pool, ferma), name="lab-sentinella", daemon=True)
        sent.start()
    yield
    ferma.set()
    for t in (lavoratore, mod, pl, sent):
        if t:
            t.join(timeout=10)
    app.state.pool.close()


app = FastAPI(title="lab", version="0.2.0", lifespan=ciclo)


@app.exception_handler(slippage.CostoNonRiconosciuto)
def _costo_non_riconosciuto(request: Request, e: slippage.CostoNonRiconosciuto):
    """Un report con un costo che non si legge: il conto si ferma e il motivo si vede (lab/slippage.py)."""
    logging.getLogger("lab.api").warning("%s: %s", request.url.path, e)
    return JSONResponse({"detail": {"errore": "CostoNonRiconosciuto", "dettagli": str(e)}}, status_code=422)


def conn(request: Request):
    with request.app.state.pool.connection() as c:
        yield c


def ruolo(request: Request, authorization: Annotated[str | None, Header()] = None) -> str:
    r = auth.ruolo(authorization, request.app.state.tokens)
    if r is None:
        raise HTTPException(401, "token mancante o non valido", headers={"WWW-Authenticate": "Bearer"})
    return r


Conn = Annotated[object, Depends(conn)]
Ruolo = Annotated[str, Depends(ruolo)]


@app.get("/health")
def health(request: Request):
    try:
        with request.app.state.pool.connection(timeout=5) as c:
            c.execute("SELECT 1")
    except Exception as e:                           # noqa: BLE001 - la salute dice cosa non va
        return JSONResponse({"ok": False, "db": False, "errore": type(e).__name__}, status_code=503)
    return {"ok": True, "db": True, "migrazioni": request.app.state.migrazioni}


@app.get("/api/io")
def io(r: Ruolo):
    return {"ruolo": r}


@app.get("/api/verifica")
def verifica(r: Ruolo, c: Conn):
    stati = [catena.verifica(c, k) for k in catena.CATENE]
    imp = [impostazioni.verifica(c, t) for t in TIPI]
    return {"ok": all(s["ok"] for s in stati + imp), "catene": stati, "impostazioni": imp}


def per_ruolo(voce: dict, r: str) -> dict:
    if auth.vede_numeri(r):
        return voce
    return {k: voce[k] for k in CAMPI_AGENTE if k in voce}


@app.get("/api/eventi")
def eventi(r: Ruolo, c: Conn,
           catena_: Annotated[str, Query(alias="catena")] = "registro",
           idea: str | None = None,
           dopo: Annotated[int, Query(ge=-1)] = -1,
           limite: Annotated[int, Query(ge=1, le=1000)] = 200):
    if catena_ not in catena.CATENE:
        raise HTTPException(422, f"la catena è una di {catena.CATENE}")
    if catena_ in ("conti", "paperlab") and r != "mario":
        raise HTTPException(403, f"la catena {catena_} è di Mario")
    sql = "SELECT raw, importato FROM evento WHERE catena = %s AND seq > %s"
    par: list = [catena_, dopo]
    if idea is not None:
        sql += " AND idea = %s"
        par.append(idea)
    sql += " ORDER BY seq LIMIT %s"
    par.append(limite)
    out = []
    for raw, importato in c.execute(sql, par):
        v = per_ruolo(json.loads(raw), r)
        v["catena"], v["importato"] = catena_, importato
        out.append(v)
    return {"catena": catena_, "eventi": out}


@app.get("/api/tetto")
def tetto(r: Ruolo, c: Conn, catena_: Annotated[str, Query(alias="catena")] = "registro"):
    """Quanti posti restano nel tetto mensile delle idee misurate: lo stesso conto del rifiuto di run.chiedi.
    Serve prima di un'idea provata su più asset, che ne occupa uno per asset (22/12/2026)."""
    if catena_ not in catena.CATENE:
        raise HTTPException(422, f"la catena è una di {catena.CATENE}")
    per = impostazioni.ultima(c, "perimetro")
    if per is None:
        raise HTTPException(409, "nessun perimetro")
    massimo = impostazioni.modello(c, "perimetro", per["versione"]).misura.idee_al_mese_max
    mese = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    gia = sorted(run.idee_misurate_nel_mese(c, catena_, mese))
    return {"catena": catena_, "mese": mese, "massimo": massimo, "misurate": gia,
            "liberi": max(0, massimo - len(gia)), "perimetro_versione": per["versione"]}


# ---------------------------------------------------------------- impostazioni (fase 2)

Tipo = Annotated[str, Path(description=" | ".join(TIPI))]


def _chiave(tipo: str, chiave: str | None) -> str | None:
    """La prop per i tipi con una catena per prop (book); per gli altri nessuna."""
    if tipo in impostazioni.CON_CHIAVE and not chiave:
        raise HTTPException(422, {"errore": "chiave", "dettagli": f"{tipo}: serve ?chiave=<prop> (una catena per prop)"})
    return chiave if tipo in impostazioni.CON_CHIAVE else None


def _tipo(tipo: str) -> str:
    if tipo not in TIPI:
        raise HTTPException(404, f"tipo sconosciuto: {tipo!r}; i tipi sono {sorted(TIPI)}")
    return tipo


def solo_mario(r: Ruolo) -> str:
    if r != "mario":
        raise HTTPException(403, "solo Mario")
    return r


def permessi(*ruoli: str):
    """Dipendenza: il ruolo del token deve essere uno di `ruoli`."""
    def controlla(r: Ruolo) -> str:
        if r not in ruoli:
            raise HTTPException(403, f"il ruolo {r} non può farlo (serve: {', '.join(ruoli)})")
        return r
    return controlla


Scrive = Annotated[str, Depends(permessi("mario", "agente"))]          # idee, documenti, SPEC, codice, run
Giudica = Annotated[str, Depends(permessi("mario", "giudice"))]       # giudizi e verbali
Numeri = Annotated[str, Depends(permessi("mario", "giudice"))]        # report e trade


@app.get("/api/impostazioni")
def impostazioni_tutte(r: Ruolo, c: Conn):
    out = []
    for t in TIPI:
        if t in impostazioni.CON_CHIAVE:           # una catena per prop: l'elenco delle prop con la loro ultima versione
            libri = impostazioni.libri(c)
            ult = max(libri.values(), key=lambda u: u["creata_il"], default=None)
            out.append({"tipo": t, "versione": None, "libri": {k: u["versione"] for k, u in libri.items()},
                        "creata_il": ult["creata_il"] if ult else None, "autore": ult["autore"] if ult else None,
                        "nota": ult["nota"] if ult else None, "superata_da": None})
            continue
        u = impostazioni.ultima(c, t)
        out.append({"tipo": t, "versione": u["versione"] if u else None,
                    "creata_il": u["creata_il"] if u else None, "autore": u["autore"] if u else None,
                    "nota": u["nota"] if u else None, "superata_da": SUPERATI.get(t)})
    return {"impostazioni": out}


@app.get("/api/impostazioni/{tipo}")
def impostazione(r: Ruolo, c: Conn, tipo: Tipo, versione: Annotated[int | None, Query(ge=1)] = None,
                 testo: bool = False, chiave: str | None = None):
    _tipo(tipo)
    k = _chiave(tipo, chiave)
    if versione is None:
        u = impostazioni.ultima(c, tipo, k)
        rec = impostazioni.versione(c, tipo, u["versione"], con_testo=testo, chiave=k) if u else None
    else:
        rec = impostazioni.versione(c, tipo, versione, con_testo=testo, chiave=k)
    if rec is None:
        raise HTTPException(404, f"{tipo}: nessuna versione" + (f" {versione}" if versione else ""))
    return rec


@app.get("/api/impostazioni/{tipo}/versioni")
def impostazione_versioni(r: Ruolo, c: Conn, tipo: Tipo, chiave: str | None = None):
    return {"tipo": _tipo(tipo), "versioni": impostazioni.storia(c, tipo, _chiave(tipo, chiave))}


@app.get("/api/impostazioni/{tipo}/diff")
def impostazione_diff(r: Ruolo, c: Conn, tipo: Tipo, da: Annotated[int | None, Query(ge=1)] = None,
                      a: Annotated[int | None, Query(ge=1)] = None, chiave: str | None = None):
    _tipo(tipo)
    k = _chiave(tipo, chiave)
    u = impostazioni.ultima(c, tipo, k)
    if u is None:
        raise HTTPException(404, f"{tipo}: nessuna versione")
    a = a or u["versione"]
    da = da if da is not None else a - 1                  # da = 0: la prima versione contro il vuoto
    vb = impostazioni.versione(c, tipo, a, chiave=k)
    va = impostazioni.versione(c, tipo, da, chiave=k) if da >= 1 else None
    if vb is None or (da >= 1 and va is None):
        raise HTTPException(404, f"{tipo}: versione inesistente")
    return {"tipo": tipo, "da": da or None, "a": a,
            "cambi": impostazioni.diff(va["corpo"] if va else {}, vb["corpo"])}


class NuovaVersione(BaseModel):
    corpo: dict
    nota: str
    base_versione: int


@app.post("/api/impostazioni/{tipo}", status_code=201)
def impostazione_salva(r: Annotated[str, Depends(solo_mario)], c: Conn, tipo: Tipo, body: NuovaVersione):
    _tipo(tipo)
    try:
        return impostazioni.salva(c, tipo, body.corpo, body.nota, autore=r, base_versione=body.base_versione)
    except impostazioni.Invalida as e:
        raise HTTPException(422, {"errore": "schema", "dettagli": e.errori}) from None
    except impostazioni.SenzaProva as e:
        raise HTTPException(422, {"errore": "senza_prova", "dettagli": str(e)}) from None
    except impostazioni.RiferimentoMancante as e:
        raise HTTPException(422, {"errore": "riferimento", "dettagli": str(e)}) from None
    except (impostazioni.Conflitto, impostazioni.NessunCambiamento, impostazioni.CatenaRotta) as e:
        raise HTTPException(409, {"errore": type(e).__name__, "dettagli": str(e)}) from None


# ---------------------------------------------------------------- i book delle prop (17/12/2026)

@app.get("/api/book")
def book_elenco(r: Annotated[str, Depends(solo_mario)], c: Conn):
    return _esegui(book.elenco, c)


@app.get("/api/book/{prop}")
def book_prop(r: Annotated[str, Depends(solo_mario)], c: Conn, prop: str):
    return _esegui(book.vista, c, prop)


class MisuraBook(BaseModel):
    prop: str
    micro: float | None = None
    dal: str | None = None
    al: str | None = None


@app.get("/api/strategie/{slug}/verifica-book")
def strategia_verifica_book(r: Annotated[str, Depends(solo_mario)], c: Conn, slug: str):
    def f():
        strategie.strategia(c, slug)
        return {"via_a": verifica_book.via_a(c, slug), "book": verifica_book.misure(c, slug)}
    return _esegui(f)


@app.post("/api/strategie/{slug}/misura-book", status_code=201)
def strategia_misura_book(r: Annotated[str, Depends(solo_mario)], c: Conn, slug: str, body: MisuraBook):
    return _esegui(verifica_book.misura, c, slug, body.prop, r, body.micro, body.dal, body.al)


# ---------------------------------------------------------------- strategie (fase 3)

MAX_REPORT = 50 * 1024 * 1024
_HTTP = ((strategie.NonTrovata, 404), (strategie.Vietato, 403), (strategie.Doppione, 409),
         (strategie.Rifiutata, 422))


def _esegui(f, *a, **k):
    try:
        return f(*a, **k)
    except strategie.ErroreStrategia as e:
        codice = next(c for t, c in _HTTP if isinstance(e, t))
        if codice == 422:                          # il motivo anche nel log: il desk lo mostra, il log lo ricorda
            logging.getLogger("lab.api").warning("%s rifiutata: %s", getattr(f, "__qualname__", f), e)
        raise HTTPException(codice, {"errore": type(e).__name__, "dettagli": str(e)}) from None


class NuovaStrategia(BaseModel):
    slug: str
    titolo: str
    porta: str
    orizzonte: str
    mercato: str
    madre: str | None = None
    catena: str = "registro"


class Uccisione(BaseModel):
    passo: str
    motivo: str


class Testo(BaseModel):
    testo: str


class NuovoCodice(BaseModel):
    testo: str
    nome_file: str
    spec_versione: int | None = None
    ipotesi_versione: int | None = None            # solo python, solo per la misura
    motore: dict | None = None


@app.get("/api/strategie")
def strategie_elenco(r: Ruolo, c: Conn, catena_: Annotated[str | None, Query(alias="catena")] = None):
    el = strategie.elenco(c, catena_)
    for s in el:                     # i numeri dei report rappresentativi, come l'elenco del Lab Terminal
        s["numeri"] = _numeri(c, s["slug"]) if auth.vede_numeri(r) else None
    return {"strategie": el}


def _numeri(c, slug: str, ev: list[dict] | None = None) -> dict:
    rapp = strategie.rappresentativi(c, slug, strategie.eventi(c, slug) if ev is None else ev)
    return {fase: numeri.di_report(c, rid) | {"report_id": rid} for fase, rid in rapp.items()}


@app.post("/api/strategie", status_code=201)
def strategia_nuova(r: Scrive, c: Conn, body: NuovaStrategia):
    return _esegui(strategie.crea, c, body.slug, body.titolo, body.porta, body.orizzonte, body.mercato,
                   body.madre, body.catena)


@app.get("/api/strategie/{slug}")
def strategia_dettaglio(r: Ruolo, c: Conn, slug: str):
    s = _esegui(strategie.strategia, c, slug)
    ev = strategie.eventi(c, slug)
    ind = strategie.indice(c, slug)
    if not auth.vede_numeri(r):
        ind["report"] = None
        ind["documenti"] = {t: v for t, v in ind["documenti"].items() if t in strategie.DOC_AGENTE_LEGGE}
        num = None
    else:
        for x in ind["report"]:
            x["numeri"] = numeri.di_report(c, x["id"])
        num = _numeri(c, slug, ev)
    rad = strategie.radici(c)
    ver = strategie.versione_di(c, slug, ev, rad)
    sorelle = [x for x, rr in rad.items() if rr == ver["strategia"]]
    ver["versioni"] = sorted(({"slug": x, "nome": strategie.versione_di(c, x, rad=rad)["nome"]} for x in sorelle),
                             key=lambda v: (v["slug"] != ver["strategia"], v["slug"]))
    cronologia = [per_ruolo(e, r) | {"catena": e["catena"]} for e in ev]
    if auth.vede_numeri(r):                                 # accanto a «sopra i minimi», quanti tentativi nel mese
        for e in cronologia:
            if e["kind"] == "measure":
                e["nel_mese"] = run.misurate_e_passate(c, e["catena"], e["ts"][:7])
    return s | strategie.stato(c, slug, ev) | ind | {"numeri": num, "versione": ver} | {"cronologia": cronologia}


class Scheda(BaseModel):
    nome: str | None = None
    sessione: str | None = None
    fuso: str | None = None
    nota: str | None = None


# ---------------------------------------------------------------- destinazioni (02/12/2026)

class ProvaIngresso(BaseModel):
    model_config = ConfigDict(extra="forbid")
    micro: float = Field(default=1.0, gt=0)
    dal: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    al: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class Esclusione(BaseModel):
    model_config = ConfigDict(extra="forbid")
    esclusa: bool
    nota: str


@app.get("/api/destinazioni/{dest}")
def destinazione(r: Annotated[str, Depends(solo_mario)], c: Conn, dest: str):
    return _esegui(ingressi.versioni, c, dest)


@app.get("/api/destinazioni/{dest}/prove")
def destinazione_prove(r: Annotated[str, Depends(solo_mario)], c: Conn, dest: str, slug: str | None = None):
    return {"prove": _esegui(ingressi.prove, c, dest, slug)}


@app.get("/api/destinazioni/{dest}/prove/{ingresso_id}")
def destinazione_prova(r: Annotated[str, Depends(solo_mario)], c: Conn, dest: str, ingresso_id: int):
    p = _esegui(ingressi.prova, c, ingresso_id)
    if p["destinazione"] != dest:
        raise HTTPException(404, f"la prova {ingresso_id} è della destinazione {p['destinazione']}")
    return p


@app.post("/api/destinazioni/{dest}/{slug}/prova", status_code=201)
def destinazione_prova_nuova(r: Annotated[str, Depends(solo_mario)], c: Conn, dest: str, slug: str, body: ProvaIngresso):
    return _esegui(ingressi.prova_ingresso, c, dest, slug, r, body.micro, body.dal, body.al)


@app.post("/api/destinazioni/{dest}/{slug}/esclusione", status_code=201)
def destinazione_esclusione(r: Annotated[str, Depends(solo_mario)], c: Conn, dest: str, slug: str, body: Esclusione):
    return _esegui(ingressi.escludi, c, dest, slug, body.esclusa, body.nota, r)


# ---------------------------------------------------------------- il Paperlab (10/12/2026, fase 8): solo Mario

class SegnoPaperlab(BaseModel):
    tipo: str
    nota: str | None = None


class NotaPaperlab(BaseModel):
    nota: str | None = None


class CollegaPaperlab(BaseModel):
    slug: str


@app.get("/api/paperlab")
def paperlab_elenco(r: Annotated[str, Depends(solo_mario)], c: Conn, ritirati: bool = False):
    return paperlab.elenco(c, ritirati)


@app.post("/api/paperlab/evolvi", status_code=201)
def paperlab_evolvi(r: Annotated[str, Depends(solo_mario)], c: Conn):
    """EVOLVE: una generazione adesso, sui risultati dell'ultimo giro."""
    return _esegui(paperlab.evolvi, c, r)


@app.post("/api/paperlab/proposte/{proposta_id}/collega", status_code=201)
def paperlab_collega(r: Annotated[str, Depends(solo_mario)], c: Conn, proposta_id: int, body: CollegaPaperlab):
    return _esegui(paperlab.collega, c, proposta_id, body.slug, r)


@app.get("/api/paperlab/{gid}")
def paperlab_genoma(r: Annotated[str, Depends(solo_mario)], c: Conn, gid: str):
    return _esegui(paperlab.dettaglio, c, gid)


@app.post("/api/paperlab/{gid}/segno", status_code=201)
def paperlab_segno(r: Annotated[str, Depends(solo_mario)], c: Conn, gid: str, body: SegnoPaperlab):
    return _esegui(paperlab.segna, c, gid, body.tipo, body.nota, r)


@app.post("/api/paperlab/{gid}/proponi", status_code=201)
def paperlab_proponi(r: Annotated[str, Depends(solo_mario)], c: Conn, gid: str, body: NotaPaperlab):
    return _esegui(paperlab.proponi, c, gid, body.nota, r)


# ---------------------------------------------------------------- conti (02/12/2026)

class NuovoConto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    destinazione: str
    corpo: dict
    nota: str


class VersioneConto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    corpo: dict
    nota: str
    base_n: int


MAX_FILE_CONTO = 20 * 1024 * 1024
_TIPI_FILE = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".csv": "text/csv; charset=utf-8",
              ".md": "text/markdown; charset=utf-8", ".txt": "text/plain; charset=utf-8",
              ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


@app.get("/api/conti")
def conti_elenco(r: Annotated[str, Depends(solo_mario)], c: Conn, destinazione: str | None = None):
    return _esegui(conti.elenco, c, destinazione)


@app.get("/api/sentinella")
def sentinella_stato(r: Annotated[str, Depends(solo_mario)], c: Conn):
    return sentinella.stato(c)


@app.get("/api/modello")
def modello_elenco(r: Numeri, c: Conn):
    """Il modello in avanti: ogni strategia del book (e della panchina, tipo) con il suo ultimo giro."""
    return {"modelli": modello.elenco(c), "thread": modello._ULTIMO}


@app.get("/api/dal-vivo/{destinazione}")
def dal_vivo_elenco(destinazione: str, r: Numeri, c: Conn):
    """Il dal vivo contro il backtest (fase 3): lo stato e i numeri di ogni strategia nel book di ogni prop."""
    if destinazione != "prop":
        raise HTTPException(404, "per ora solo la prop: il portafoglio live non c'è ancora")
    return dal_vivo.elenco(c, destinazione)


@app.get("/api/strategie/{slug}/robustezza")
def robustezza_leggi(slug: str, r: Numeri, c: Conn):
    """La robustezza della versione (fase 6): i controlli senza griglia sui trade dell'IS. Informativa."""
    try:
        return _esegui(robustezza.calcola, c, slug)
    except robustezza.SenzaIS as e:
        raise HTTPException(404, str(e)) from None


@app.get("/api/modello/panchina")
def modello_panchina(r: Numeri, c: Conn):
    """Il modello in avanti per il Paperlab: le strategie con il python fuori dal book (tipo panchina) e quelle
    del book (tipo book), sui giorni nuovi, con la catena (idea o storico)."""
    righe = modello.panchina(c, ("book", "panchina"))
    conf = dal_vivo.per_modelli(c, [r["modello_id"] for r in righe])
    return {"strategie": [{**r, "confronto": conf.get(r["modello_id"])} for r in righe], "thread": modello._ULTIMO}


@app.get("/api/modello/{modello_id}/confronto")
def modello_confronto(modello_id: int, r: Numeri, c: Conn):
    """In avanti contro il backtest di un modello (book o panchina) con un OOS: tutti i numeri, il ventaglio e le tabelle."""
    x = dal_vivo.per_modelli(c, [modello_id], con_dettagli=True).get(modello_id)
    if x is None:
        raise HTTPException(404, "nessun confronto per questo modello: manca un OOS di riferimento")
    return x


@app.get("/api/modello/giro/{giro_id}/trade")
def modello_trade(giro_id: int, r: Numeri, c: Conn):
    return {"giro_id": giro_id, "trade": modello.trade(c, giro_id)}


@app.get("/api/bridge")
def bridge_stato(r: Annotated[str, Depends(solo_mario)]):
    return sentinella.bridge_stato()


@app.get("/api/sentinella/regole")
def sentinella_regole(r: Annotated[str, Depends(solo_mario)], c: Conn):
    return sentinella.regole(c)


@app.get("/api/conti/{cid}/sentinella")
def conto_sentinella(r: Annotated[str, Depends(solo_mario)], c: Conn, cid: str):
    _esegui(conti.leggi, c, cid)
    return sentinella.storia(c, cid)


@app.get("/api/conti/{cid}/equity")
def conto_equity(r: Annotated[str, Depends(solo_mario)], c: Conn, cid: str, periodo: str = "tutto"):
    """La serie dell'equity del conto per il grafico, ridotta nel server (sentinella.serie)."""
    _esegui(conti.leggi, c, cid)
    if periodo not in sentinella.PERIODI:
        raise HTTPException(422, "periodo: giorno, settimana o tutto")
    return sentinella.serie(c, cid, periodo)


@app.get("/api/conti/{cid}/trade")
def conto_trade(r: Annotated[str, Depends(solo_mario)], c: Conn, cid: str):
    """I fill del conto attribuiti alle strategie con il modello in avanti (fase 2)."""
    return _esegui(trade_reali.calcola, c, cid)


@app.get("/api/conti/{cid}")
def conto_leggi(r: Annotated[str, Depends(solo_mario)], c: Conn, cid: str):
    return _esegui(conti.leggi, c, cid)


@app.get("/api/conti/{cid}/file/{fid}")
def conto_file(r: Annotated[str, Depends(solo_mario)], c: Conn, cid: str, fid: int):
    nome, dati = _esegui(conti.file, c, cid, fid)
    est = os.path.splitext(nome)[1].lower()
    return Response(dati, media_type=_TIPI_FILE.get(est, "application/octet-stream"),
                    headers={"Content-Disposition": f'inline; filename="{nome}"'})


@app.post("/api/conti", status_code=201)
def conto_apri(r: Annotated[str, Depends(solo_mario)], c: Conn, body: NuovoConto):
    return _esegui(conti.apri, c, body.id, body.destinazione, body.corpo, body.nota, r)


@app.post("/api/conti/{cid}", status_code=201)
def conto_aggiorna(r: Annotated[str, Depends(solo_mario)], c: Conn, cid: str, body: VersioneConto):
    return _esegui(conti.aggiorna, c, cid, body.corpo, body.nota, r, body.base_n)


@app.post("/api/conti/{cid}/file", status_code=201)
async def conto_carica(r: Annotated[str, Depends(solo_mario)], c: Conn, cid: str, nome: str, request: Request):
    dati = await request.body()
    if len(dati) > MAX_FILE_CONTO:
        raise HTTPException(413, f"file oltre {MAX_FILE_CONTO // (1024 * 1024)} MB")
    return await run_in_threadpool(_esegui, conti.carica_file, c, cid, nome, dati, r)


@app.put("/api/strategie/{slug}/versione")
def strategia_scheda(r: Annotated[str, Depends(solo_mario)], c: Conn, slug: str, body: Scheda):
    """Il nome della versione, la sessione e il fuso del grafico (gli input vengono dai report)."""
    return _esegui(strategie.scrivi_scheda, c, slug, body.nome, body.sessione, body.fuso, body.nota, r)


@app.get("/api/regole")
def regole_in_vigore(r: Ruolo, c: Conn):
    """Quale versione e quali condizioni sono attive: al posto dei documenti, per Mario, le skill e gli agenti."""
    return regole.regole(c)


@app.get("/api/export")
def export_dove(r: Annotated[str, Depends(solo_mario)]):
    d = esporta.cartella()
    return {"cartella": str(d) if d else None, "montata": bool(d and d.is_dir())}


@app.post("/api/export")
def export_scrivi(r: Annotated[str, Depends(solo_mario)], c: Conn):
    return _esegui(esporta.scrivi, c)


@app.get("/api/export.zip")
def export_zip(r: Annotated[str, Depends(solo_mario)], c: Conn):
    return Response(esporta.zip_(c), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="lab-strategie.zip"'})


def _export_db(f, *a):
    try:
        return f(*a)
    except esporta_db.Occupato as e:
        raise HTTPException(409, {"errore": "Occupato", "dettagli": str(e)}) from None
    except esporta_db.ErroreExport as e:
        raise HTTPException(500, {"errore": "ErroreExport", "dettagli": str(e)}) from None


@app.get("/api/db/export")
def db_export_stato(r: Annotated[str, Depends(solo_mario)]):
    return esporta_db.stato()


@app.post("/api/db/export")
def db_export_scrivi(r: Annotated[str, Depends(solo_mario)]):
    d = esporta_db.cartella()
    if not (d and d.is_dir()):
        raise HTTPException(409, {"errore": "SenzaCartella", "dettagli": "nessuna cartella montata (LAB_BACKUP_DIR): "
                                  "usa GET /api/db/export.dump"})
    return _export_db(esporta_db.scrivi, d)


@app.get("/api/db/export.dump")
def db_export_scarica(r: Annotated[str, Depends(solo_mario)]):
    f, _ = _export_db(esporta_db.in_temporanea)
    return FileResponse(f, media_type="application/octet-stream", filename=f.name,
                        background=BackgroundTask(shutil.rmtree, f.parent, True))


@app.get("/api/db/export/{nome}")
def db_export_file(r: Annotated[str, Depends(solo_mario)], nome: str):
    d = esporta_db.cartella()
    if not (d and d.is_dir()) or nome not in {x["nome"] for x in esporta_db.elenco(d, limite=10_000)}:
        raise HTTPException(404, "export non trovato")
    return FileResponse(d / nome, media_type="application/octet-stream", filename=nome)


@app.post("/api/simulazioni", status_code=201)
def simulazione_nuova(r: Numeri, c: Conn, body: dict):
    return _esegui(simulatore.chiedi, c, body, r)


@app.get("/api/simulazioni")
def simulazioni(r: Numeri, c: Conn, limite: Annotated[int, Query(ge=1, le=500)] = 100):
    return {"simulazioni": simulatore.elenco(c, limite)}


@app.get("/api/simulazioni/{simulazione_id}")
def simulazione_leggi(r: Numeri, c: Conn, simulazione_id: int):
    return _esegui(simulatore.leggi, c, simulazione_id)


@app.post("/api/strategie/{slug}/uccidi")
def strategia_uccidi(r: Scrive, c: Conn, slug: str, body: Uccisione):
    return _esegui(strategie.uccidi, c, slug, body.passo, body.motivo, r)


@app.post("/api/strategie/{slug}/documenti/{tipo}", status_code=201)
def documento_nuovo(r: Scrive, c: Conn, slug: str, tipo: str, body: Testo):
    return _esegui(strategie.scrivi_documento, c, slug, tipo, body.testo, r)


@app.get("/api/strategie/{slug}/documenti/{tipo}")
def documento_leggi(r: Ruolo, c: Conn, slug: str, tipo: str, versione: Annotated[int | None, Query(ge=1)] = None):
    if not auth.vede_numeri(r) and tipo not in strategie.DOC_AGENTE_LEGGE:
        raise HTTPException(403, f"un agente legge solo {strategie.DOC_AGENTE_LEGGE}: chi scrive non vede i numeri")
    return _esegui(strategie.documento, c, slug, tipo, versione)


@app.post("/api/strategie/{slug}/spec/{versione}/blocca", status_code=201)
def spec_blocca(r: Scrive, c: Conn, slug: str, versione: int):
    d = _esegui(strategie.blocca_spec, c, slug, versione)
    return d | {"preregistrazione": verdetti.preregistrazione(c, slug, versione)}


@app.get("/api/strategie/{slug}/spec/{versione}/preregistrazione")
def spec_prereg(r: Ruolo, c: Conn, slug: str, versione: int):
    return _esegui(verdetti.preregistrazione, c, slug, versione)


@app.post("/api/strategie/{slug}/codice/{linguaggio}", status_code=201)
def codice_nuovo(r: Scrive, c: Conn, slug: str, linguaggio: str, body: NuovoCodice):
    return _esegui(strategie.carica_codice, c, slug, linguaggio, body.testo, body.nome_file, body.spec_versione,
                   r, body.motore, body.ipotesi_versione)


@app.get("/api/strategie/{slug}/codice/{linguaggio}")
def codice_leggi(r: Ruolo, c: Conn, slug: str, linguaggio: str, versione: Annotated[int | None, Query(ge=1)] = None):
    return _esegui(strategie.codice, c, slug, linguaggio, versione)


@app.get("/api/strategie/{slug}/codice/{linguaggio}/esporta")
def codice_esporta(r: Ruolo, c: Conn, slug: str, linguaggio: str,
                   versione: Annotated[int | None, Query(ge=1)] = None):
    k = _esegui(strategie.codice, c, slug, linguaggio, versione)
    nome = k["nome_file"].replace('"', "")
    return Response(k["testo"], media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"',
                             "X-Lab-Versione": str(k["versione"]), "X-Lab-Sha256": k["sha256"]})


@app.post("/api/strategie/{slug}/report", status_code=201)
async def report_nuovo(request: Request, r: Annotated[str, Depends(solo_mario)], c: Conn, slug: str,
                       fase: str, spec_versione: int, nome_file: str):
    dati = await request.body()
    if not dati:
        raise HTTPException(422, "corpo vuoto: il corpo della richiesta è il file .xlsx")
    if len(dati) > MAX_REPORT:
        raise HTTPException(413, f"report oltre {MAX_REPORT // 2**20} MB")
    return await run_in_threadpool(_esegui, strategie.carica_report, c, slug, fase, spec_versione, nome_file,
                                   dati, r)


@app.get("/api/report/{report_id}")
def report_leggi(r: Numeri, c: Conn, report_id: int):
    return _esegui(strategie.report, c, report_id)


@app.get("/api/report/{report_id}/xlsx")
def report_file(r: Numeri, c: Conn, report_id: int):
    nome, dati = _esegui(strategie.xlsx, c, report_id)
    return Response(dati, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nome.replace(chr(34), "")}"'})


# ---------------------------------------------------------------- run del motore (fase 4)

class NuovaRun(BaseModel):
    tipo: str
    parametri: dict = {}
    codice_versione: int | None = None
    giorno: str | None = None                # solo meccanica: i trade di quel giorno


@app.post("/api/strategie/{slug}/run", status_code=201)
def run_nuova(r: Annotated[str, Depends(permessi("mario", "agente", "giudice"))], c: Conn, slug: str, body: NuovaRun):
    return run.per_ruolo(_esegui(run.chiedi, c, slug, body.tipo, r, body.parametri, body.codice_versione, body.giorno), r)


@app.get("/api/strategie/{slug}/run")
def run_elenco(r: Ruolo, c: Conn, slug: str):
    return {"run": [run.per_ruolo(x, r) for x in _esegui(run.elenco, c, slug)]}


@app.get("/api/run/{run_id}")
def run_leggi(r: Ruolo, c: Conn, run_id: int):
    x = _esegui(run.leggi, c, run_id)
    return run.per_ruolo(run.con_la_misura(c, x) if auth.vede_numeri(r) else x, r)


# ---------------------------------------------------------------- i cancelli (lab/cancelli.py)

class Deroga(BaseModel):
    run_id: int                              # la meccanica «non verificabile»
    motivo: str


class Revisione(BaseModel):
    spec_versione: int
    codice_versione: int | None = None       # python letto dal revisore
    el_versione: int | None = None           # EasyLanguage letto; senza, non copre il report OOS di MultiCharts
    errori_aperti: int
    obiezioni: int
    testo: str


@app.post("/api/strategie/{slug}/deroghe-troncamento", status_code=201)
def deroga_nuova(r: Annotated[str, Depends(solo_mario)], c: Conn, slug: str, body: Deroga):
    return _esegui(cancelli.deroga, c, slug, body.run_id, body.motivo, r)


@app.post("/api/strategie/{slug}/revisioni", status_code=201)
def revisione_nuova(r: Annotated[str, Depends(solo_mario)], c: Conn, slug: str, body: Revisione):
    return _esegui(cancelli.registra_revisione, c, slug, body.spec_versione, body.codice_versione,
                   body.errori_aperti, body.obiezioni, body.testo, r, body.el_versione)


@app.get("/api/strategie/{slug}/revisioni")
def revisioni_elenco(r: Numeri, c: Conn, slug: str):
    return {"revisioni": _esegui(cancelli.revisioni, c, slug)}


# ---------------------------------------------------------------- giudizi e verdetti (fase 5a)

class NuovoGiudizio(BaseModel):
    fase: str
    report_id: int
    report_x10_id: int | None = None          # s1
    entrata: str | None = None                # s1
    max_giorno: int | None = None             # s1
    flat: bool = False                        # s1


class Replica(BaseModel):
    report_mc_id: int


class Verbale(BaseModel):
    esito: str | None = None
    nota: str | None = None


@app.post("/api/strategie/{slug}/giudizi", status_code=201)
def giudizio_nuovo(r: Giudica, c: Conn, slug: str, body: NuovoGiudizio):
    return _esegui(verdetti.giudica, c, slug, body.fase, body.report_id, r, report_x10_id=body.report_x10_id,
                   entrata=body.entrata, max_giorno=body.max_giorno, flat=body.flat)


@app.post("/api/giudizi/{giudizio_id}/replica", status_code=201)
def giudizio_replica(r: Giudica, c: Conn, giudizio_id: int, body: Replica):
    return _esegui(verdetti.replica, c, giudizio_id, body.report_mc_id, r)


@app.post("/api/strategie/{slug}/replica-python", status_code=201)
def replica_python(r: Giudica, c: Conn, slug: str):
    # senza corpo di proposito: l'esito lo calcola il Lab dai report, chi chiede non lo può dire
    return _esegui(python_storico.registra_replica, c, slug, r)


@app.get("/api/strategie/{slug}/giudizi")
def giudizi_elenco(r: Ruolo, c: Conn, slug: str):
    return {"giudizi": [verdetti.per_ruolo(g, auth.vede_numeri(r)) for g in _esegui(verdetti.elenco, c, slug)]}


@app.get("/api/giudizi/{giudizio_id}")
def giudizio_leggi(r: Ruolo, c: Conn, giudizio_id: int):
    return verdetti.per_ruolo(_esegui(verdetti.giudizio, c, giudizio_id), auth.vede_numeri(r))


@app.post("/api/giudizi/{giudizio_id}/verbale", status_code=201)
def giudizio_verbale(r: Giudica, c: Conn, giudizio_id: int, body: Verbale):
    return _esegui(verdetti.verbale, c, giudizio_id, r, body.esito, body.nota)


# ---------------------------------------------------------------- client locali (fase 7)

class Nota(BaseModel):
    slug: str | None = None
    testo: str


@app.get("/api/cerca")
def cerca(r: Ruolo, c: Conn, q: str):
    return {"risultati": _esegui(strategie.cerca, c, q.split(), auth.vede_numeri(r))}


@app.post("/api/note", status_code=201)
def nota_nuova(r: Ruolo, c: Conn, body: Nota):
    v = _esegui(strategie.annota, c, body.slug, body.testo, r)
    return per_ruolo(v, r)


@app.get("/api/note")
def note(r: Numeri, c: Conn, limite: Annotated[int, Query(ge=1, le=1000)] = 200):
    return {"note": strategie.note_generali(c, limite)}

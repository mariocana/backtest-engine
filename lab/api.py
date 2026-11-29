"""L'API del Lab.

Fase 1, eventi:
    GET  /health                              pubblico: il servizio e il DB rispondono
    GET  /api/io                              il ruolo del token
    GET  /api/verifica                        ogni catena (eventi e impostazioni) ricontrollata dal raw
    GET  /api/eventi                          gli eventi; il ruolo agente li vede senza numeri

Fase 2, impostazioni versionate (perimetro, pipeline_prop, pipeline_live, prop_eval, prop_funded):
    GET  /api/impostazioni                    l'ultima versione di ogni tipo, senza corpo
    GET  /api/impostazioni/{tipo}             l'ultima versione (?versione=N per una vecchia, ?testo=1 col file d'origine)
    GET  /api/impostazioni/{tipo}/versioni    la storia
    GET  /api/impostazioni/{tipo}/diff        cosa cambia fra due versioni (?da=&a=, default l'ultima e quella prima)
    POST /api/impostazioni/{tipo}             solo Mario: {corpo, nota, base_versione} -> la versione successiva

Si avvia con:  DATABASE_URL=... LAB_TOKEN_MARIO=... uvicorn lab.api:app
Le migrazioni si applicano all'avvio.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from lab import auth, catena, db, impostazioni
from lab.schemi import TIPI

# Cosa vede un agente di un evento: chi, quando, cosa, di quale idea. Mai metriche, motivi o
# testi liberi, che portano numeri ("errori standard 2,75 < 3,0"). Lista bianca, non nera:
# un campo nuovo resta nascosto finché qualcuno non lo aggiunge qui.
CAMPI_AGENTE = ("seq", "ts", "kind", "idea", "title", "door", "horizon", "market", "destination",
                "parent", "step")


@asynccontextmanager
async def ciclo(app: FastAPI):
    app.state.tokens = auth.tokens()
    if not app.state.tokens:
        raise RuntimeError("nessun token: imposta LAB_TOKEN_MARIO (e LAB_TOKEN_AGENTE per gli agenti)")
    app.state.pool = ConnectionPool(db.url(), min_size=1, max_size=5, kwargs={"autocommit": True}, open=True)
    with app.state.pool.connection() as conn:
        app.state.migrazioni = db.migra(conn)
    yield
    app.state.pool.close()


app = FastAPI(title="lab", version="0.2.0", lifespan=ciclo)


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
    if r == "mario":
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


# ---------------------------------------------------------------- impostazioni (fase 2)

Tipo = Annotated[str, Path(description=" | ".join(TIPI))]


def _tipo(tipo: str) -> str:
    if tipo not in TIPI:
        raise HTTPException(404, f"tipo sconosciuto: {tipo!r}; i tipi sono {sorted(TIPI)}")
    return tipo


def solo_mario(r: Ruolo) -> str:
    if r != "mario":
        raise HTTPException(403, "le impostazioni le cambia solo Mario")
    return r


@app.get("/api/impostazioni")
def impostazioni_tutte(r: Ruolo, c: Conn):
    out = []
    for t in TIPI:
        u = impostazioni.ultima(c, t)
        out.append({"tipo": t, "versione": u["versione"] if u else None,
                    "creata_il": u["creata_il"] if u else None, "autore": u["autore"] if u else None,
                    "nota": u["nota"] if u else None})
    return {"impostazioni": out}


@app.get("/api/impostazioni/{tipo}")
def impostazione(r: Ruolo, c: Conn, tipo: Tipo, versione: Annotated[int | None, Query(ge=1)] = None,
                 testo: bool = False):
    _tipo(tipo)
    if versione is None:
        u = impostazioni.ultima(c, tipo)
        rec = impostazioni.versione(c, tipo, u["versione"], con_testo=testo) if u else None
    else:
        rec = impostazioni.versione(c, tipo, versione, con_testo=testo)
    if rec is None:
        raise HTTPException(404, f"{tipo}: nessuna versione" + (f" {versione}" if versione else ""))
    return rec


@app.get("/api/impostazioni/{tipo}/versioni")
def impostazione_versioni(r: Ruolo, c: Conn, tipo: Tipo):
    return {"tipo": _tipo(tipo), "versioni": impostazioni.storia(c, tipo)}


@app.get("/api/impostazioni/{tipo}/diff")
def impostazione_diff(r: Ruolo, c: Conn, tipo: Tipo, da: Annotated[int | None, Query(ge=1)] = None,
                      a: Annotated[int | None, Query(ge=1)] = None):
    _tipo(tipo)
    u = impostazioni.ultima(c, tipo)
    if u is None:
        raise HTTPException(404, f"{tipo}: nessuna versione")
    a = a or u["versione"]
    da = da if da is not None else a - 1                  # da = 0: la prima versione contro il vuoto
    vb = impostazioni.versione(c, tipo, a)
    va = impostazioni.versione(c, tipo, da) if da >= 1 else None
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
    except impostazioni.RiferimentoMancante as e:
        raise HTTPException(422, {"errore": "riferimento", "dettagli": str(e)}) from None
    except (impostazioni.Conflitto, impostazioni.NessunCambiamento, impostazioni.CatenaRotta) as e:
        raise HTTPException(409, {"errore": type(e).__name__, "dettagli": str(e)}) from None

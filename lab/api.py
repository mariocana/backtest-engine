"""L'API del Lab. Fase 1: salute, verifica delle catene, lettura degli eventi.

    GET /health                 pubblico: il servizio e il DB rispondono
    GET /api/io                 il ruolo del token
    GET /api/verifica           ogni catena ricontrollata dal raw
    GET /api/eventi             gli eventi; il ruolo agente li vede senza numeri

Si avvia con:  DATABASE_URL=... LAB_TOKEN_MARIO=... uvicorn lab.api:app
Le migrazioni si applicano all'avvio.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool

from lab import auth, catena, db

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
    return {"ok": all(s["ok"] for s in stati), "catene": stati}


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

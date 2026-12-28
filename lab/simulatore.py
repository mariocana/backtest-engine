"""Il simulatore delle prop: Mario sceglie le strategie, i micro, le prop e una finestra, e il Lab gli dice
come andrebbe il book (book_sim di multicharts) e, se lo chiede, quanto rende il conto funded (funded_sim).

- Le strategie: una per riga, ciascuna con un report (di default il rappresentativo: l'OOS se c'è, se no l'IS).
- I micro: le combinazioni esplicite (2/1/1, ...) o la griglia dei micro di ciascuna (di default 0, 1, 2).
- Le prop: le chiavi di prop_eval (di default quella della verifica prop). Le regole vengono dal Lab:
  prop_firms.ini e prop_funded.ini si generano dalla versione in vigore, quindi la fonte è una sola.
- I costi (lab/slippage.py): al report si ridanno i costi che ha già nel profitto e si mette la commissione vera del
  micro della prop (comm_rt, o comm_micro_rt se il micro non c'è, con un avviso) più lo slippage del perimetro in
  vigore per il simbolo, un decimo di quello del contratto intero.
- Gli avvisi (`affidabilita`): replica MultiCharts non ok, al lancio e oggi, e periodi dei report che non
  coincidono. Si ricavano leggendo, anche per le simulazioni già fatte; non cambiano il calcolo. Periodi senza
  nessun giorno in comune: la richiesta è rifiutata.

Gira in background (lo stesso lavoratore delle run, lab/run.py), con le copie identiche dei simulatori in
lab/giudici/, in un processo a parte. Il risultato resta salvato con la richiesta: si riapre e si confronta.
Non è un verdetto: non cambia lo stato di nessuna strategia. Le size scelte guardando queste tabelle sono
scelte sugli stessi dati: il pass rate vero sarà più basso (lo dice book_sim).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lab import giudice, impostazioni, numeri, slippage, strategie
from lab.strategie import NonTrovata, Rifiutata

SIMULATORI = ("book_sim.py", "audit_stress.py", "funded_sim.py", "rovina_sim.py")
FILE = giudice.FILE_GIUDICI + SIMULATORI
SOGLIE_FUNDED = (1000.0, 2000.0, 3000.0, 4000.0, 5000.0, 6000.0)
MAX_COMBINAZIONI = 200
TIMEOUT_S = 3600
PRESA_SCADUTA_MIN = 90
TOLLERANZA_GIORNI = 7          # per MultiCharts il periodo va dal primo all'ultimo trade: qualche giorno non è un buco


class Parte(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slug: str
    report_id: int | None = None
    micro: list[int] = Field(default=[0, 1, 2], description="la griglia di micro di questa strategia")


class Funded(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sezione: str | None = None                 # chiave di prop_funded; di default la prima
    prop: str | None = None                    # la prop dell'eval di cui è il funded; di default la prima scelta
    migliori: int = Field(default=3, ge=1, le=10, description="le combinazioni con il pass rate più alto")
    soglie: list[float] = Field(default=list(SOGLIE_FUNDED), min_length=1, description="quando si chiede il payout")
    n_sim: int = Field(default=2000, ge=200, le=20000)


class Personale(BaseModel):
    """Il conto personale (fase 5 del piano del live, 09/12/2026): il rischio di rovina per size."""
    model_config = ConfigDict(extra="forbid")
    conto: float = Field(gt=0, description="il capitale del conto, $")
    rovina_pct: float = Field(gt=0, le=100, description="la rovina: un drawdown di questa % del conto")
    rischio_pct: float = Field(gt=0, lt=100, description="il rischio di rovina che si accetta, %")
    dal_massimo: bool = Field(default=True, description="drawdown dal saldo più alto (sì) o dal saldo iniziale (no)")
    mesi: int = Field(default=12, ge=1, le=36)
    margine_micro: float = Field(default=100.0, ge=0, description="il margine per micro in un giorno, $")
    # le commissioni del proprio broker non sono nel Lab: si scrivono qui (andata e ritorno per micro); lo slippage
    # è quello del perimetro, come per le prop
    commissione_micro_rt: float = Field(ge=0)
    size_max: int = Field(default=20, ge=1, le=50)
    n_sim: int = Field(default=2000, ge=200, le=10000)


class Richiesta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    modo: str = Field(default="prop", pattern="^(prop|personale)$")
    titolo: str = ""
    strategie: list[Parte] = Field(min_length=1, max_length=8)
    micro: list[list[int]] | None = None       # combinazioni esplicite, nell'ordine delle strategie
    prop: list[str] | None = None
    dal: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    al: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    n_sim: int = Field(default=10000, ge=500, le=50000)
    funded: Funded | None = None
    personale: Personale | None = None


def sha_simulatori() -> dict[str, str]:
    return {f: hashlib.sha256((giudice.GIUDICI / f).read_bytes()).hexdigest()[:16] for f in FILE}


def ini_da_prop_funded(corpo: dict) -> str:
    """prop_funded.ini dalla versione di prop_funded, come lo legge funded_sim.regole()."""
    v = lambda x: "none" if x is None else str(x)
    righe = ["# generato dal Lab da prop_funded: non si modifica a mano", ""]
    for chiave, p in corpo["programmi"].items():
        righe.append(f"[{chiave}]")
        righe += [f"{k} = {v(x)}" for k, x in p.items() if k not in ("fonte",)]
        righe.append("")
    return "\n".join(righe)


def _costi(sett: dict, prop: dict, tick_lato: float = 0) -> tuple[float, float, str | None, float]:
    """(i costi andata e ritorno del contratto intero che il report ha già nel profitto, commissione vera del micro
    della prop + slippage del perimetro, avviso, lo slippage andata e ritorno del micro dentro quel costo)."""
    rep = slippage.del_report(sett)
    slip, avv_slip = slippage.del_perimetro(sett, tick_lato)
    slip_micro = round(slip / 10, 4)                    # il micro è un decimo, come in prop_sim.per_giorno
    if rep["pct"] is None:
        c_mic, avv = slippage.micro_del_programma(prop, slippage.simbolo(sett))
    else:       # in percentuale: è già nel profitto di ogni trade e un decimo è il costo del micro; il fisso del
        c_mic, avv = rep["commissione"] / 10, None      # programma (comm_rt) non si applica
    avvisi = "; ".join(x for x in (rep["avviso"], avv, avv_slip) if x) or None
    return round(rep["dentro"], 4), round(c_mic + slip_micro, 4), avvisi, slip_micro


def tick_perimetro(conn: psycopg.Connection):
    """(versione del perimetro in vigore, i tick di slippage per lato di un simbolo: simbolo -> tick)."""
    per = impostazioni.ultima(conn, "perimetro")
    if per is None:
        return None, lambda simbolo: 0.0
    return per["versione"], impostazioni.modello(conn, "perimetro", per["versione"]).slippage


def chiedi(conn: psycopg.Connection, corpo: dict, autore: str) -> dict:
    try:
        r = Richiesta.model_validate(corpo)
    except ValidationError as e:
        raise Rifiutata(f"richiesta: {e.errors(include_url=False)}") from None
    pe, pf = impostazioni.ultima(conn, "prop_eval"), impostazioni.ultima(conn, "prop_funded")
    vp = impostazioni.ultima(conn, "verifica_prop")
    if pe is None or pf is None or vp is None:
        raise Rifiutata("mancano le impostazioni delle prop: lancia prima lab.semina")
    programmi = pe["corpo"]["programmi"]
    personale = r.modo == "personale"
    if personale and r.personale is None:
        raise Rifiutata("il conto personale vuole le sue impostazioni (personale)")
    if personale and r.funded is not None:
        raise Rifiutata("il conto funded è delle prop, non del conto personale")
    # per il conto personale la prop serve solo a caricare i report: i costi sono quelli scritti nella richiesta
    props = r.prop or [vp["corpo"]["gate_marginale"]["prop"]]
    if personale:
        props = props[:1]
    if fuori := [p for p in props if p not in programmi]:
        raise Rifiutata(f"prop sconosciute {fuori}: sono {sorted(programmi)}")
    parti, avvisi, nomi = [], [], set()
    per_v, tick_di = tick_perimetro(conn)
    for p in r.strategie:
        s = strategie.strategia(conn, p.slug)
        if p.report_id is None:
            rapp = strategie.rappresentativi(conn, p.slug, strategie.eventi(conn, p.slug))
            rid = rapp.get("oos") or rapp.get("is")
            if rid is None:
                raise Rifiutata(f"{p.slug}: nessun report IS o OOS da simulare")
        else:
            rid = p.report_id
        rep = strategie.report(conn, rid, con_trade=False)
        if rep["slug"] != p.slug or rep["fase"] not in ("is", "oos"):
            raise Rifiutata(f"il report {rid} è un {rep['fase']} di {rep['slug']}: serve un IS o un OOS di {p.slug}")
        if re.search(r"x10", rep["nome_file"], re.I):
            avvisi.append(f"{rep['nome_file']}: è un report x10, i numeri sono dieci volte quelli di 1 contratto")
        nome = p.slug if p.slug not in nomi else f"{p.slug}#{rid}"
        nomi.add(nome)
        costi, tick_lato = {}, tick_di(slippage.simbolo(rep["settings"]))
        for k in props:
            full, micro, avv, slip = _costi(rep["settings"], programmi[k], tick_lato)
            costi[k] = {"report_rt": full, "micro_rt": micro, "slippage_micro_rt": slip,
                        "slippage_tick_per_lato": tick_lato}
            if avv and avv not in avvisi:
                avvisi.append(avv)
        if personale:
            full, _, _, slip = _costi(rep["settings"], programmi[props[0]], tick_lato)
            costi["personale"] = {"report_rt": full, "micro_rt": round(r.personale.commissione_micro_rt + slip, 4),
                                  "slippage_micro_rt": slip, "slippage_tick_per_lato": tick_lato}
        parti.append({"nome": nome, "slug": p.slug, "titolo": s["titolo"], "report_id": rid, "fase": rep["fase"],
                      "nome_file": rep["nome_file"], "micro": p.micro, "costi": costi})
    _periodi_con_un_giorno_in_comune(conn, parti)
    if r.micro is not None:
        combo = [list(c) for c in r.micro]
        if any(len(c) != len(parti) or min(c) < 0 for c in combo):
            raise Rifiutata(f"micro: ogni combinazione vuole {len(parti)} numeri non negativi")
    else:
        combo = [list(c) for c in itertools.product(*[p["micro"] for p in parti]) if any(c)]
    if not combo or len(combo) > MAX_COMBINAZIONI:
        raise Rifiutata(f"combinazioni di micro: fra 1 e {MAX_COMBINAZIONI} (sono {len(combo)})")
    if personale and len(combo) != 1:
        raise Rifiutata(f"il conto personale vuole una combinazione sola di micro, la size ×1 (sono {len(combo)})")
    funded = None
    if r.funded is not None:
        sezioni = pf["corpo"]["programmi"]
        sez = r.funded.sezione or next(iter(sezioni))
        if sez not in sezioni:
            raise Rifiutata(f"funded: sezione {sez!r} non è in prop_funded ({sorted(sezioni)})")
        prop_f = r.funded.prop or props[0]
        if prop_f not in props:
            raise Rifiutata(f"funded: la prop dell'eval {prop_f!r} deve essere fra quelle simulate")
        funded = r.funded.model_dump() | {"sezione": sez, "prop": prop_f}
    richiesta = {"modo": r.modo, "strategie": parti, "micro": combo, "prop": props, "dal": r.dal, "al": r.al,
                 "n_sim": r.n_sim, "funded": funded, "avvisi": avvisi,
                 "personale": r.personale.model_dump() if personale else None,
                 "slippage": {"perimetro_versione": per_v}}
    titolo = r.titolo.strip() or f"{' / '.join(p['nome'] for p in parti)} · " + (
        f"conto personale ${r.personale.conto:,.0f}" if personale else ", ".join(props))
    (sid,) = conn.execute(
        "INSERT INTO simulazione (titolo, richiesta, prop_eval_versione, prop_funded_versione, autore) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (titolo, json.dumps(richiesta), pe["versione"], pf["versione"], autore)).fetchone()
    return leggi(conn, sid)


# ---------------------------------------------------------------- quanto ci si può fidare del risultato

def _giorno(d: dt.date) -> str:
    return d.strftime("%d/%m/%Y")


def _periodo(conn: psycopg.Connection, report_id: int) -> tuple[dt.date, dt.date] | None:
    m = numeri.di_report(conn, report_id)
    return (dt.date.fromisoformat(m["periodo_dal"]), dt.date.fromisoformat(m["periodo_al"])) if m["n"] else None


def _elenco_periodi(periodi: dict) -> str:
    return "; ".join(f"{n} {_giorno(a)} → {_giorno(b)}" for n, (a, b) in periodi.items())


def _periodi_con_un_giorno_in_comune(conn: psycopg.Connection, parti: list[dict]) -> None:
    periodi = {p["nome"]: x for p in parti if (x := _periodo(conn, p["report_id"]))}
    if periodi and max(a for a, _ in periodi.values()) > min(b for _, b in periodi.values()):
        raise Rifiutata(f"i periodi dei report non si sovrappongono: {_elenco_periodi(periodi)}. "
                        "Scegli report che hanno dei giorni in comune")


def avvisi_periodo(periodi: dict, dal: str | None = None, al: str | None = None) -> list[str]:
    """`periodi`: {nome: (dal, al)}. Dentro la finestra chiesta, i giorni coperti solo da alcune strategie (i pezzi
    fino a TOLLERANZA_GIORNI non contano)."""
    da = dt.date.fromisoformat(dal) if dal else dt.date.min
    fino = dt.date.fromisoformat(al) if al else dt.date.max
    dentro = {n: (max(a, da), min(b, fino)) for n, (a, b) in periodi.items() if max(a, da) <= min(b, fino)}
    out = [f"{n}: nessun giorno nella finestra scelta" for n in periodi if n not in dentro]
    if not dentro:
        return out
    uno = dt.timedelta(days=1)
    tagli = sorted({a for a, _ in dentro.values()} | {b + uno for _, b in dentro.values()})
    pezzi = []
    for a, dopo in zip(tagli, tagli[1:]):
        chi = tuple(n for n, (x, y) in dentro.items() if x <= a and dopo - uno <= y)
        if pezzi and pezzi[-1][2] == chi:
            pezzi[-1][1] = dopo - uno
        else:
            pezzi.append([a, dopo - uno, chi])
    parziali = [(a, b, chi) for a, b, chi in pezzi
                if len(chi) < len(periodi) and (b - a).days + 1 > TOLLERANZA_GIORNI]
    if not parziali:
        return out
    inizio, fine = max(a for a, _ in dentro.values()), min(b for _, b in dentro.values())
    comune = (f"Tutte insieme dal {_giorno(inizio)} al {_giorno(fine)}" if len(dentro) == len(periodi) and inizio <= fine
              else "Nessun giorno con tutte le strategie")
    pezzi = "; ".join(f"dal {_giorno(a)} al {_giorno(b)} {('solo ' + ', '.join(chi)) if chi else 'nessuna'}"
                      for a, b, chi in parziali)
    return out + [f"I periodi non coincidono. {comune}. Negli altri giorni il book ha solo una parte delle strategie: {pezzi}."]


def _testo_replica(allora: list[str], oggi: list[str], fase: str) -> str | None:
    if not (allora or oggi):
        return None
    f = lambda x: ", ".join(y.upper() for y in x)
    if allora == oggi:
        t = f"replica non ok ({f(oggi)})"
    elif not oggi:
        t = f"al lancio la replica non era ok ({f(allora)}); oggi è a posto"
    elif not allora:
        t = f"oggi la replica non è ok ({f(oggi)}); al lancio non risultava"
    else:
        t = f"replica non ok ({f(oggi)}); al lancio era ({f(allora)})"
    return t + (" · è la fase usata qui" if fase in allora + oggi else "")


def affidabilita(conn: psycopg.Connection, richiesta: dict, chiesta_il: dt.datetime) -> dict:
    """Ricavata da quello che c'è nel Lab: la richiesta salvata non si riscrive. `allora` = le repliche registrate
    fino al lancio, `oggi` = tutte; conta l'ultima per fase (strategie.stato)."""
    parti, periodi = [], {}
    for p in richiesta["strategie"]:
        ev = strategie.eventi(conn, p["slug"])
        prima = [e for e in ev if dt.datetime.fromisoformat(e["ts"]) <= chiesta_il]
        allora, oggi = (strategie.stato(conn, p["slug"], x)["ferma"] for x in (prima, ev))
        per = _periodo(conn, p["report_id"])
        if per:
            periodi[p["nome"]] = per
        parti.append({"nome": p["nome"], "fase": p["fase"], "dal": per and per[0].isoformat(),
                      "al": per and per[1].isoformat(), "replica": _testo_replica(allora, oggi, p["fase"])})
    return {"strategie": parti, "periodi": avvisi_periodo(periodi, richiesta.get("dal"), richiesta.get("al"))}


_COLS = ("s.id, s.titolo, s.richiesta, s.prop_eval_versione, s.prop_funded_versione, s.autore, s.chiesta_il, "
         "e.esito, e.risultato, e.errore, e.simulatori, e.durata_s, e.finita_il, "
         "(SELECT max(p.presa_il) FROM simulazione_presa p WHERE p.simulazione_id = s.id)")


def _riga(r: tuple, completa: bool = True) -> dict:
    (sid, titolo, ric, pev, pfv, autore, chiesta, esito, ris, err, sims, durata, finita, presa) = r
    stato = esito or ("in corso" if presa else "in coda")
    d = {"id": sid, "titolo": titolo, "richiesta": ric, "prop_eval_versione": pev, "prop_funded_versione": pfv,
         "autore": autore, "chiesta_il": chiesta.isoformat(), "stato": stato, "errore": err,
         "durata_s": float(durata) if durata is not None else None,
         "finita_il": finita.isoformat() if finita else None}
    if completa:
        d |= {"risultato": ris, "simulatori": sims}
    return d


def leggi(conn: psycopg.Connection, sid: int) -> dict:
    r = conn.execute(f"SELECT {_COLS} FROM simulazione s LEFT JOIN simulazione_esito e ON e.simulazione_id = s.id "
                     "WHERE s.id = %s", (sid,)).fetchone()
    if r is None:
        raise NonTrovata(f"nessuna simulazione {sid}")
    d = _riga(r)
    return d | {"affidabilita": affidabilita(conn, d["richiesta"], r[6])}


def elenco(conn: psycopg.Connection, limite: int = 100) -> list[dict]:
    return [_riga(r, completa=False) for r in conn.execute(
        f"SELECT {_COLS} FROM simulazione s LEFT JOIN simulazione_esito e ON e.simulazione_id = s.id "
        "ORDER BY s.id DESC LIMIT %s", (limite,))]


# ---------------------------------------------------------------- il lavoratore

def prendi(conn: psycopg.Connection, lavoratore: str) -> int | None:
    """La prossima simulazione senza esito: mai presa, o presa da un lavoratore che non ha finito da più di
    PRESA_SCADUTA_MIN minuti (il servizio è ripartito). Rifarla non vede niente di nuovo: non è un giudizio."""
    with conn.transaction():
        r = conn.execute(
            "SELECT s.id FROM simulazione s WHERE NOT EXISTS (SELECT 1 FROM simulazione_esito e WHERE "
            "e.simulazione_id = s.id) AND NOT EXISTS (SELECT 1 FROM simulazione_presa p WHERE p.simulazione_id = s.id "
            "AND p.presa_il > now() - make_interval(mins => %s)) ORDER BY s.id LIMIT 1 FOR UPDATE SKIP LOCKED",
            (PRESA_SCADUTA_MIN,)).fetchone()
        if r is None:
            return None
        conn.execute("INSERT INTO simulazione_presa (simulazione_id, lavoratore) VALUES (%s,%s)", (r[0], lavoratore))
    return r[0]


_WRAPPER = r'''
import json, os, sys, itertools, statistics as st
qui = sys.argv[1]
sys.path.insert(0, qui)
import prop_sim as ps, gate_marginale as gm, book_sim as bs
a = json.load(open(sys.argv[2], encoding="utf8"))
tutte = ps.leggi_prop()
nomi = [s["nome"] for s in a["strategie"]]
n = a["n_sim"]
out = {"prop": {}, "correlazioni": None, "funded": None, "personale": None}
cache = {}


if a.get("modo") == "personale":                   # il rischio di rovina del conto personale (rovina_sim)
    import audit_stress as au, rovina_sim as rv
    pers = a["personale"]
    gm.DAL, gm.AL = a["dal"], a["al"]
    strat = [(s["nome"], s["file"], str(s["costi"]["personale"]["report_rt"]), str(s["costi"]["personale"]["micro_rt"]))
             for s in a["strategie"]]
    P = bs.carica(strat, tutte[a["prop"][0]])
    cal = ps.feriali(set().union(*[set(g) for g in P.values()]))
    if not cal:
        raise SystemExit("nessun giorno di trading nella finestra scelta")
    if len(nomi) > 1:
        serie = {k: [sum(t for t, _ in P[k].get(d, [])) for d in cal] for k in nomi}
        out["correlazioni"] = [{"a": x, "b": y, "r": round(st.correlation(serie[x], serie[y]), 3)}
                               for x, y in itertools.combinations(nomi, 2)]
    base = dict(zip(nomi, a["micro"][0]))
    r = rv.misura(au.giorni(P, base), pers["conto"], pers["rovina_pct"], pers["rischio_pct"], pers["dal_massimo"],
                  pers["n_sim"], range(1, pers["size_max"] + 1), sum(a["micro"][0]), pers["margine_micro"],
                  orizzonte=21 * pers["mesi"])
    out["personale"] = r | {"giorni": len(cal), "dal": str(cal[0]), "al": str(cal[-1]), "calendario": "feriali",
                            "base": a["micro"][0]}
    print("@@RISULTATO@@" + json.dumps(out))
    sys.exit(0)
for chiave in a["prop"]:
    prop = tutte[chiave]
    gm.DAL, gm.AL = a["dal"], a["al"]
    strat = [(s["nome"], s["file"], str(s["costi"][chiave]["report_rt"]), str(s["costi"][chiave]["micro_rt"]))
             for s in a["strategie"]]
    P = bs.carica(strat, prop)
    cache[chiave] = P
    cal = ps.feriali(set().union(*[set(g) for g in P.values()]))
    if not cal:
        raise SystemExit("nessun giorno di trading nella finestra scelta")
    if out["correlazioni"] is None and len(nomi) > 1:
        serie = {k: [sum(t for t, _ in P[k].get(d, [])) for d in cal] for k in nomi}
        out["correlazioni"] = [{"a": x, "b": y, "r": round(st.correlation(serie[x], serie[y]), 3)}
                               for x, y in itertools.combinations(nomi, 2)]
    righe = []
    for c in a["micro"]:
        ps.usa_prop(prop)
        r = bs.misura(P, nomi, c, n, bs.gmax(prop))
        lo, hi = ps.wilson(round(r["iid"] * n / 100.0), n)
        r = {k: (float(v) if isinstance(v, (int, float)) else v) for k, v in r.items()}
        r.update(micro=list(c), iid_lo=round(100 * lo, 2), iid_hi=round(100 * hi, 2),
                 oltre_dll=bool(ps.DLL and r["peggiore"] < -ps.DLL),
                 oltre_max_micro=bool(prop["max_micro"] is not None and sum(c) > prop["max_micro"]))
        righe.append(r)
    out["prop"][chiave] = {"nome": prop["nome"], "automazione": prop["automazione"], "max_micro": prop["max_micro"],
                           "dll": ps.DLL, "costo_tentativo": ps.COSTO_TENT, "attivazione": ps.ATTIVAZIONE,
                           "giorni": len(cal), "calendario": "feriali", "dal": str(cal[0]), "al": str(cal[-1]),
                           "giorni_max": bs.gmax(prop), "righe": righe, "proposta": bs.proposta(righe)}
f = a.get("funded")
if f:
    import audit_stress as au, funded_sim as fs
    prop = tutte[f["prop"]]
    ps.usa_prop(prop)
    R = fs.regole(f["sezione"])
    righe_eval = sorted(out["prop"][f["prop"]]["righe"], key=lambda r: -r["iid"])[:f["migliori"]]
    funded = []
    for re_ in righe_eval:
        gg = au.giorni(cache[f["prop"]], dict(zip(nomi, re_["micro"])))
        soglie = []
        for s in f["soglie"]:
            m = fs.misura(gg, R, s, f["n_sim"])
            soglie.append({"soglia": s} | {k: (float(v) if isinstance(v, (int, float)) else v) for k, v in m.items()})
        meglio = max(soglie, key=lambda x: x["ev"])
        funded.append({"micro": re_["micro"], "pass_iid": re_["iid"], "soglie": soglie, "migliore": meglio,
                       "ev_tentativo": re_["iid"] / 100.0 * meglio["ev"] - (ps.COSTO_TENT or 0.0)})
    out["funded"] = {"sezione": f["sezione"], "nome": R["nome"], "split": R["split"], "righe": funded,
                     "regole": {k: R[k] for k in R if k != "nome"}, "attivazione": ps.ATTIVAZIONE,
                     "proposta": max(range(len(funded)), key=lambda i: funded[i]["ev_tentativo"]) if funded else None,
                     "orizzonte_giorni": fs.ORIZZONTE, "blocco_giorni": fs.BLOCCO, "calendario": "feriali"}
print("@@RISULTATO@@" + json.dumps(out))
'''


def esegui(conn: psycopg.Connection, sid: int) -> dict:
    s = leggi(conn, sid)
    ric = s["richiesta"]
    t0 = time.monotonic()
    risultato, errore = None, None
    try:
        pe = impostazioni.versione(conn, "prop_eval", s["prop_eval_versione"])["corpo"]
        pf = impostazioni.versione(conn, "prop_funded", s["prop_funded_versione"])["corpo"]
        with tempfile.TemporaryDirectory(prefix="simula_") as tmp:
            for f in FILE:
                Path(tmp, f).write_bytes((giudice.GIUDICI / f).read_bytes())
            Path(tmp, "prop_firms.ini").write_text(giudice.ini_da_prop_eval(pe), encoding="utf8")
            Path(tmp, "prop_funded.ini").write_text(ini_da_prop_funded(pf), encoding="utf8")
            strat = []
            for i, p in enumerate(ric["strategie"]):
                nome_f, dati = strategie.xlsx(conn, p["report_id"])
                path = Path(tmp, f"{i}_{os.path.basename(nome_f)}")
                path.write_bytes(dati)
                strat.append(p | {"file": str(path)})
            Path(tmp, "args.json").write_text(json.dumps(ric | {"strategie": strat}), encoding="utf8")
            r = subprocess.run([sys.executable, "-c", _WRAPPER, tmp, str(Path(tmp, "args.json"))], cwd=tmp,
                               capture_output=True, text=True, timeout=TIMEOUT_S,
                               env={"PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8"})
            testo = (r.stdout + r.stderr).replace(tmp + os.sep, "")
            if r.returncode or "@@RISULTATO@@" not in r.stdout:
                errore = "il simulatore è uscito con errore:\n" + testo[-3000:]
            else:
                risultato = json.loads(r.stdout.split("@@RISULTATO@@", 1)[1])
    except subprocess.TimeoutExpired:
        errore = f"simulazione oltre {TIMEOUT_S} s: meno combinazioni o meno simulazioni"
    except Exception as e:                                   # noqa: BLE001 - finisce nell'esito, non nel lavoratore
        errore = f"{type(e).__name__}: {e}"
    conn.execute("INSERT INTO simulazione_esito (simulazione_id, esito, risultato, errore, simulatori, durata_s) "
                 "VALUES (%s,%s,%s,%s,%s,%s)",
                 (sid, "errore" if errore else "fatta", json.dumps(risultato) if risultato else None, errore,
                  json.dumps(sha_simulatori()), round(time.monotonic() - t0, 2)))
    return leggi(conn, sid)


def esegui_prossima(conn: psycopg.Connection, lavoratore: str = "lab") -> dict | None:
    sid = prendi(conn, lavoratore)
    return esegui(conn, sid) if sid is not None else None

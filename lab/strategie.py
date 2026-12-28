"""Strategie: nascita, documenti, SPEC bloccata, codice, report, uccisione. Le regole stanno qui.

Ogni scrittura è una transazione sola: la riga nella sua tabella e la voce nella catena `evento`
(stessa catena dell'idea: `registro` o `prova`). Il formato delle voci `idea` e `killed` è quello
di research-engine/src/ricerca/registry.py, così le idee importate e quelle nuove si leggono uguali.

Le regole, portate da registry.py, cli.py e dal vecchio lab.py di multicharts:
- un'idea nasce dentro il perimetro della versione in vigore, e ne salva il numero;
- un'idea esiste una volta sola; una variante è un'idea nuova con `madre`;
- un'idea uccisa non si riapre: niente SPEC, codice o report dopo l'uccisione (le note sì);
- il codice e i report si legano a una SPEC già bloccata;
- un report esportato prima del blocco della SPEC non entra (margine FUSO_ORE: l'Export Time di
  MultiCharts è nell'ora del PC che esporta, fuso ignoto); senza Export Time non entra;
- la fase si controlla sulle date dei trade, con le finestre della pipeline: un IS non ha trade
  dal primo giorno dell'OOS, un OOS (e un book) non ne ha prima, uno S1 copre al massimo il doppio di s1_giorni.
  Altrimenti un OOS caricato come "is" scavalcherebbe la regola che segue;
- l'OOS si carica una volta sola per strategia e per fonte (vincolo nel DB);
- le strategie della catena `storico` (lab.py, importate da lab/storico.py: SPEC, codice e report) sono un archivio: niente
  documenti, codice, report, run o giudizi nuovi, solo note e uccisione. Il loro stato è quello che lab.py
  aveva deciso (voce `importata`), non un verdetto del Lab.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import json
import re
from typing import Annotated

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lab import catena, impostazioni, report_mc

FUSO_ORE = 14                       # lab.py: margine sull'Export Time
S1_MASSIMO_X = 2                    # lo S1 copre s1_giorni, ma il grafico parte prima per il riscaldamento:
                                    # gli S1 veri di multicharts vanno da 104 a 186 giorni. Il doppio basta a
                                    # fermare un IS travestito da S1
_LOCK = 7_361_300
DOC_TIPI = ("ipotesi", "critica", "spec", "dossier", "nota")             # quelli che si scrivono
DOC_AGENTE_LEGGE = ("ipotesi", "critica", "spec")       # chi scrive non vede i numeri
DOC_DOPO_UCCISIONE = ("nota", "dossier")
LINGUAGGI = ("easylanguage", "python")
FASI = ("s1", "is", "oos", "book")
PASSI = ("nata", "ipotesi", "critica", "misurata", "spec", "spec bloccata", "codice",
         "s1", "is", "oos", "book")
IMPORT_PERMESSI = {"datetime", "math", "statistics", "collections", "itertools", "functools", "bisect"}
# Vietati come nome, come attributo e come nome importato: i moduli permessi ne importano altri
# (statistics.sys, collections._sys) e da sys.modules si arriva a os e ai file.
NOMI_VIETATI = {"eval", "exec", "compile", "open", "__import__", "globals", "locals", "vars", "getattr",
                "setattr", "delattr", "input", "breakpoint", "memoryview", "sys", "modules", "builtins", "os",
                "io", "environ", "system", "popen", "subprocess", "importlib", "socket", "shutil", "pathlib",
                "ctypes", "signal", "resource", "posix", "nt", "gc", "inspect", "types", "code", "pty"}


class ErroreStrategia(Exception):
    pass


class NonTrovata(ErroreStrategia):
    pass


class Rifiutata(ErroreStrategia):
    """La richiesta viola una regola: fuori perimetro, idea chiusa, SPEC non bloccata..."""


class Doppione(ErroreStrategia):
    pass


class Vietato(ErroreStrategia):
    pass


def sha(testo: str | bytes) -> str:
    return hashlib.sha256(testo.encode() if isinstance(testo, str) else testo).hexdigest()


def _lock(conn: psycopg.Connection, slug: str) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (_LOCK, slug))


# ---------------------------------------------------------------- lettura

_STRATEGIA = ("slug, catena, titolo, porta, orizzonte, mercato, destinazione, madre, perimetro_versione, "
              "nata_il, evento_seq")


def _riga(r: tuple) -> dict:
    k = [c.strip() for c in _STRATEGIA.split(",")]
    d = dict(zip(k, r))
    d["nata_il"] = d["nata_il"].isoformat()
    return d


def strategia(conn: psycopg.Connection, slug: str) -> dict:
    r = conn.execute(f"SELECT {_STRATEGIA} FROM strategia WHERE slug = %s", (slug,)).fetchone()
    if r is None:
        raise NonTrovata(f"nessuna strategia {slug!r}")
    return _riga(r)


def eventi(conn: psycopg.Connection, slug: str) -> list[dict]:
    out = []
    for cat, raw, imp in conn.execute("SELECT catena, raw, importato FROM evento WHERE idea = %s "
                                      "ORDER BY ts, seq", (slug,)):
        v = json.loads(raw)
        v["catena"], v["importato"] = cat, imp
        out.append(v)
    return out


def uccisione(ev: list[dict]) -> dict | None:
    return next((e for e in ev if e["kind"] == "killed"), None)


def spec_bloccate(ev: list[dict]) -> dict[int, dict]:
    """{versione della SPEC: voce spec_locked}"""
    return {e["spec_versione"]: e for e in ev if e["kind"] == "spec_locked"}


def importata(ev: list[dict]) -> dict | None:
    """La voce `importata` di una strategia dello storico (lab.py), se c'è."""
    return next((e for e in ev if e["kind"] == "importata"), None)


def rappresentativi(conn: psycopg.Connection, slug: str, ev: list[dict]) -> dict[str, int]:
    """Il report che rappresenta ogni fase (i numeri dell'elenco, come il "representative run" del Lab Terminal):
    per lo storico quello che lab.py aveva giudicato (MANIFESTO); per il Lab quello dell'ultimo giudizio della
    fase, o l'ultimo report caricato. Mai un ×10 (i numeri sarebbero dieci volte)."""
    imp = importata(ev)
    out = {}
    for fase in ("s1", "is", "oos"):
        r = None
        if imp:
            nome = (imp.get("rappresentativi") or {}).get(fase)
            r = conn.execute("SELECT id FROM report WHERE slug = %s AND nome_file = %s", (slug, nome)).fetchone() if nome else None
        else:
            r = conn.execute("SELECT report_id FROM giudizio WHERE slug = %s AND fase = %s ORDER BY id DESC LIMIT 1",
                             (slug, fase)).fetchone() or conn.execute(
                "SELECT id FROM report WHERE slug = %s AND fase = %s AND nome_file !~* 'x10' ORDER BY id DESC LIMIT 1",
                (slug, fase)).fetchone()
        if r:
            out[fase] = r[0]
    return out


def stato(conn: psycopg.Connection, slug: str, ev: list[dict] | None = None) -> dict:
    """Dal 02/12/2026 una strategia non ha uno stato di giudizio (niente VALIDATED, LIVE, verifiche): la
    costruzione finisce all'OOS, e dove gira (book prop, portafoglio live) lo dicono i tab Prop e Live, ognuno
    con il suo stato per versione. Qui restano i fatti:
    - `passo`: il più avanti raggiunto (nata ... spec bloccata, codice, s1, is, oos);
    - `uccisa`: uccisa da Mario nel Lab, oppure al cimitero di lab.py per lo storico (`da` dice quale);
    - `ferma`: le fasi la cui replica in MultiCharts non regge;
    - `verdetti`: gli esiti della costruzione (s1, is, oos; per lo storico quelli di lab.py). Il gate marginale
      di lab.py (stadio 8) è una prova d'ingresso storica (lab/ingressi.py), come la vecchia verifica prop."""
    ev = eventi(conn, slug) if ev is None else ev
    imp = importata(ev)
    finali = {e["fase"]: e["esito"] for e in ev if e["kind"] == "verdetto" and e["fase"] in ("s1", "is", "oos")
              and e["esito"] in ("passa", "non passa", "valido")}
    if imp:                                   # il book di lab.py (stadio 8) è una prova d'ingresso, non un verdetto
        finali = {f: e for f, e in imp["verdetti"].items() if f != "book"}
    repliche = {e["fase"]: e["esito"] for e in ev if e["kind"] == "replica"}       # l'ultima per fase
    passi = {"nata"}
    for e in ev:
        k = e["kind"]
        if k == "documento" and e["tipo"] in ("ipotesi", "critica", "spec"):
            passi.add(e["tipo"])
        elif k == "measure":
            passi.add("misurata")
        elif k == "spec_locked":
            passi.add("spec bloccata")
        elif k == "codice" and e.get("spec_versione") is not None:   # il codice della SPEC, non della misura
            passi.add("codice")
        elif k == "report":
            passi.add(e["fase"])
    passo = max(passi, key=PASSI.index)
    morta = uccisione(ev)
    # il cimitero dei verdetti è quello di lab.py (lo storico); nel Lab una strategia la uccide solo Mario
    cimitero = next((f for f, e in imp["verdetti"].items() if e == "non passa"), None) if imp else None
    if morta:
        uccisa = {"passo": morta["step"], "ts": morta["ts"], "da": "Lab"}
    elif imp and imp["stato"] == "DEBUNKED":
        uccisa = {"passo": cimitero or "storico", "ts": imp["ts"], "da": "lab.py"}
    else:
        uccisa = None
    return {"passo": passo, "uccisa": uccisa, "verdetti": finali, "cimitero": cimitero, "repliche": repliche,
            "storico": {"stadi": imp["stadi"], "origine": imp["origine"], "nome": imp["nome"]} if imp else None,
            # lab.py: una replica non ok ferma la strategia finché non si capisce la differenza
            "ferma": sorted(f for f, e in repliche.items() if e == "non ok")}


def elenco(conn: psycopg.Connection, catena_: str | None = None) -> list[dict]:
    sql, par = f"SELECT {_STRATEGIA} FROM strategia", []
    if catena_:
        sql, par = sql + " WHERE catena = %s", [catena_]
    out = []
    rad = radici(conn)
    for r in conn.execute(sql + " ORDER BY nata_il, slug", par).fetchall():
        d = _riga(r)
        ev = eventi(conn, d["slug"])
        d |= stato(conn, d["slug"], ev)
        d["versione"] = versione_di(conn, d["slug"], ev, rad)
        out.append(d)
    return out


# ---------------------------------------------------------------- strategie e versioni (01/12/2026)
#
# Una STRATEGIA è il codice e l'idea: la radice di una famiglia (la catena di `madre`). Le sue VERSIONI sono le
# righe di `strategia` della famiglia, radice compresa: ognuna con la sua SPEC, i suoi input e il suo grafico, i
# suoi report, verdetti e stato. Gli input vengono dai settings del report rappresentativo (MultiCharts li scrive
# lì); nome, sessione e fuso dalla scheda della versione (tabella scheda_versione, l'ultima riga).

# i settings di MultiCharts che non sono input della strategia (gli stessi in ogni report)
NON_INPUT = frozenset({
    "End Date", "Start Date", "Export Time", "Compression", "Symbol Name", "Point Value", "Commission", "Slippage",
    "Slippage nel profitto",
    "Bar Magnifier", "Interest Rate", "Ask Data Series", "Bid Data Series", "Initial Capital", "Symbol Currency",
    "Strategy Currency", "Display Currency as", "Backtesting Mode", "Backtesting Assumptions",
    "Automate Trading (H)", "Number of Standard Deviations", "Minimum Acceptable Rate of Return",
    "Degree of Risk Aversion of the Investor", "Fonte"})


def radici(conn: psycopg.Connection) -> dict[str, str]:
    """{slug: la radice della sua famiglia}: la strategia di cui è una versione."""
    madre = dict(conn.execute("SELECT slug, madre FROM strategia").fetchall())
    out = {}
    for s in madre:
        r, visti = s, set()
        while madre.get(r) and r not in visti:
            visti.add(r)
            r = madre[r]
        out[s] = r
    return out


def nome_versione(slug: str, radice: str) -> str:
    """Il nome di default: "base" per la radice, altrimenti lo slug senza quello della radice (vaultbreak_v8 → v8)."""
    if slug == radice:
        return "base"
    return slug[len(radice) + 1:] if slug.startswith(radice + "_") else slug


def scheda(conn: psycopg.Connection, slug: str) -> dict | None:
    r = conn.execute("SELECT n, nome, sessione, fuso, nota, autore, creata_il FROM scheda_versione WHERE slug = %s "
                     "ORDER BY n DESC LIMIT 1", (slug,)).fetchone()
    if r is None:
        return None
    return dict(zip(("n", "nome", "sessione", "fuso", "nota", "autore", "creata_il"), r[:6] + (r[6].isoformat(),)))


def versione_di(conn: psycopg.Connection, slug: str, ev: list[dict] | None = None,
             rad: dict[str, str] | None = None) -> dict:
    """Di quale strategia è versione, il suo nome, il grafico e gli input (dal report rappresentativo: l'OOS,
    altrimenti l'IS, altrimenti lo S1)."""
    rad = radici(conn) if rad is None else rad
    radice = rad.get(slug, slug)
    (titolo,) = conn.execute("SELECT titolo FROM strategia WHERE slug = %s", (radice,)).fetchone()
    sk = scheda(conn, slug)
    rapp = rappresentativi(conn, slug, eventi(conn, slug) if ev is None else ev)
    rid = next((rapp[f] for f in ("oos", "is", "s1") if f in rapp), None)
    settings, nome_file = {}, None
    if rid is not None:
        settings, nome_file = conn.execute("SELECT settings, nome_file FROM report WHERE id = %s", (rid,)).fetchone()
    return {"strategia": radice, "strategia_titolo": titolo,
            "nome": (sk or {}).get("nome") or nome_versione(slug, radice),
            "grafico": {"simbolo": settings.get("Symbol Name"), "timeframe": settings.get("Compression"),
                        "sessione": (sk or {}).get("sessione"), "fuso": (sk or {}).get("fuso")},
            "input": {k: v for k, v in settings.items() if k not in NON_INPUT},
            "input_da": nome_file, "scheda": sk}


def scrivi_scheda(conn: psycopg.Connection, slug: str, nome: str | None, sessione: str | None, fuso: str | None,
                  nota: str | None, autore: str) -> dict:
    """Il nome della versione, la sessione e il fuso del grafico: una riga nuova, la vecchia resta. Vale anche per lo
    storico: descrive il grafico, non tocca SPEC, codice e report."""
    pulito = lambda x: (x or "").strip() or None
    nuova = {"nome": pulito(nome), "sessione": pulito(sessione), "fuso": pulito(fuso), "nota": pulito(nota)}
    with conn.transaction():
        _lock(conn, slug)
        strategia(conn, slug)
        prima = scheda(conn, slug)
        if prima and all(prima[k] == nuova[k] for k in nuova):
            raise Doppione(f"{slug}: la scheda della versione è già così")
        n = (prima or {}).get("n", 0) + 1
        conn.execute("INSERT INTO scheda_versione (slug, n, nome, sessione, fuso, nota, autore) "
                     "VALUES (%s,%s,%s,%s,%s,%s,%s)", (slug, n, *nuova.values(), autore))
    return versione_di(conn, slug)


def documento(conn: psycopg.Connection, slug: str, tipo: str, versione: int | None = None) -> dict:
    sql = ("SELECT versione, testo, sha256, autore, creato_il FROM documento WHERE slug = %s AND tipo = %s"
           + (" AND versione = %s" if versione else " ORDER BY versione DESC LIMIT 1"))
    r = conn.execute(sql, (slug, tipo, versione) if versione else (slug, tipo)).fetchone()
    if r is None:
        raise NonTrovata(f"{slug}: nessun documento {tipo}" + (f" v{versione}" if versione else ""))
    bloccata = spec_bloccate(eventi(conn, slug)).get(r[0]) if tipo == "spec" else None
    return {"slug": slug, "tipo": tipo, "versione": r[0], "testo": r[1], "sha256": r[2], "autore": r[3],
            "creato_il": r[4].isoformat(), "bloccata_il": bloccata["ts"] if bloccata else None}


def codice(conn: psycopg.Connection, slug: str, linguaggio: str, versione: int | None = None) -> dict:
    sql = ("SELECT versione, nome_file, testo, sha256, doc_tipo, doc_versione, motore, autore, creato_il FROM codice "
           "WHERE slug = %s AND linguaggio = %s" + (" AND versione = %s" if versione else " ORDER BY versione DESC LIMIT 1"))
    r = conn.execute(sql, (slug, linguaggio, versione) if versione else (slug, linguaggio)).fetchone()
    if r is None:
        raise NonTrovata(f"{slug}: nessun codice {linguaggio}" + (f" v{versione}" if versione else ""))
    return {"slug": slug, "linguaggio": linguaggio, "versione": r[0], "nome_file": r[1], "testo": r[2],
            "sha256": r[3], "doc_tipo": r[4], "doc_versione": r[5],
            "spec_versione": r[5] if r[4] == "spec" else None, "ipotesi_versione": r[5] if r[4] == "ipotesi" else None,
            "motore": r[6], "autore": r[7], "creato_il": r[8].isoformat()}


def indice(conn: psycopg.Connection, slug: str) -> dict:
    """Le versioni di documenti e codice, e i report (senza numeri)."""
    docs = {}
    for t, v, h, a, c in conn.execute("SELECT tipo, versione, sha256, autore, creato_il FROM documento "
                                      "WHERE slug = %s ORDER BY tipo, versione", (slug,)):
        docs.setdefault(t, []).append({"versione": v, "sha256": h, "autore": a, "creato_il": c.isoformat()})
    cod = {}
    for l, v, f, h, dtp, dv, c in conn.execute("SELECT linguaggio, versione, nome_file, sha256, doc_tipo, doc_versione, "
                                               "creato_il FROM codice WHERE slug = %s ORDER BY linguaggio, versione", (slug,)):
        cod.setdefault(l, []).append({"versione": v, "nome_file": f, "sha256": h, "doc_tipo": dtp, "doc_versione": dv,
                                      "creato_il": c.isoformat()})
    importati = {r[0] for r in conn.execute("SELECT id FROM report WHERE slug = %s AND importato", (slug,))}
    rep = [{"id": i, "fase": f, "fonte": fo, "spec_versione": s, "nome_file": n, "caricato_il": c.isoformat()}
           for i, f, fo, s, n, c in conn.execute("SELECT id, fase, fonte, spec_versione, nome_file, caricato_il "
                                                 "FROM report WHERE slug = %s ORDER BY id", (slug,))]
    for x in rep:
        x["importato"] = x["id"] in importati
    return {"documenti": docs, "codice": cod, "report": rep}


def report(conn: psycopg.Connection, report_id: int, con_trade: bool = True) -> dict:
    r = conn.execute("SELECT id, slug, fase, fonte, spec_versione, pipeline_versione, nome_file, sha256, export_time, settings, "
                     "n_trade, netto, autore, caricato_il FROM report WHERE id = %s", (report_id,)).fetchone()
    if r is None:
        raise NonTrovata(f"nessun report {report_id}")
    out = dict(zip(("id", "slug", "fase", "fonte", "spec_versione", "pipeline_versione", "nome_file", "sha256", "export_time",
                    "settings", "n_trade", "netto", "autore", "caricato_il"), r))
    out["export_time"] = out["export_time"].isoformat() if out["export_time"] else None
    out["caricato_il"] = out["caricato_il"].isoformat()
    out["netto"] = float(out["netto"])
    if con_trade:
        cols = ("n", "lato", "qta", "t_in", "p_in", "segnale_in", "t_out", "p_out", "segnale_out", "profitto",
                "run_up", "drawdown")
        out["trade"] = []
        for t in conn.execute(f"SELECT {', '.join(cols)} FROM trade WHERE report_id = %s ORDER BY n", (report_id,)):
            d = dict(zip(cols, t))
            for k in ("t_in", "t_out"):
                d[k] = d[k].isoformat() if d[k] else None
            for k in ("p_in", "p_out", "profitto", "run_up", "drawdown"):
                d[k] = float(d[k]) if d[k] is not None else None
            out["trade"].append(d)
    return out


def xlsx(conn: psycopg.Connection, report_id: int) -> tuple[str, bytes]:
    r = conn.execute("SELECT nome_file, xlsx FROM report WHERE id = %s", (report_id,)).fetchone()
    if r is None:
        raise NonTrovata(f"nessun report {report_id}")
    return r[0], bytes(r[1])


# ---------------------------------------------------------------- scrittura

def allinea(conn: psycopg.Connection) -> int:
    """Una riga `strategia` per ogni voce `idea` della catena che ancora non ce l'ha (le idee importate)."""
    n = 0
    with conn.transaction():
        for cat, seq, ts, raw in conn.execute(
                "SELECT e.catena, e.seq, e.ts, e.raw FROM evento e LEFT JOIN strategia s ON s.slug = e.idea "
                "WHERE e.kind = 'idea' AND s.slug IS NULL ORDER BY e.ts").fetchall():
            v = json.loads(raw)
            conn.execute("INSERT INTO strategia (slug, catena, titolo, porta, orizzonte, mercato, destinazione, "
                         "madre, perimetro_versione, nata_il, evento_seq) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (v["idea"], cat, v.get("title") or v["idea"], v.get("door"), v.get("horizon"),
                          v.get("market"), v.get("destination"), v.get("parent"), v.get("perimetro_versione"),
                          ts, seq))
            n += 1
    return n


SLUG = re.compile(r"^[a-z][a-z0-9_]*$")


def crea(conn: psycopg.Connection, slug: str, titolo: str, porta: str, orizzonte: str, mercato: str,
         madre: str | None = None, catena_: str = "registro") -> dict:
    """Un'idea nasce: dentro il perimetro in vigore, una volta sola. Senza destinazione (dal 07/12/2026): la ricerca
    non sa a quale conto andrà; la misura si legge contro i minimi di tutte le destinazioni (lab/run.py)."""
    if not SLUG.match(slug):
        raise Rifiutata(f"slug {slug!r} non valido: minuscole, cifre e _, comincia con una lettera")
    if catena_ not in catena.CATENE:
        raise Rifiutata(f"la catena è una di {catena.CATENE}")
    if catena_ == "storico":
        raise Rifiutata("nella catena storico non nasce niente: è lo storico di lab.py, importato da lab.storico")
    if catena_ == "conti":
        raise Rifiutata("la catena conti è dei conti, non delle strategie")
    if catena_ == "paperlab":
        raise Rifiutata("la catena paperlab è del Paperlab: un'idea nata da una proposta nasce nel registro")
    if porta not in ("user", "researcher"):
        raise Rifiutata("la porta è user o researcher")
    if not titolo.strip():
        raise Rifiutata("serve un titolo")
    per = impostazioni.ultima(conn, "perimetro")
    if per is None:
        raise Rifiutata("nessun perimetro: lancia prima lab.semina")
    fuori = impostazioni.modello(conn, "perimetro", per["versione"]).check_idea(orizzonte, mercato)
    if fuori:
        raise Rifiutata("fuori dal perimetro v%d: %s" % (per["versione"], "; ".join(fuori)))
    with conn.transaction():
        _lock(conn, slug)
        if conn.execute("SELECT 1 FROM strategia WHERE slug = %s", (slug,)).fetchone():
            raise Doppione(f"l'idea {slug!r} esiste già: una variante è un'idea nuova con madre=")
        if madre is not None and not conn.execute("SELECT 1 FROM strategia WHERE slug = %s", (madre,)).fetchone():
            raise Rifiutata(f"la madre {madre!r} non è un'idea del Lab")
        v = catena.aggiungi(conn, catena_, "idea", {
            "idea": slug, "title": titolo.strip(), "door": porta, "parent": madre, "horizon": orizzonte,
            "market": mercato, "destination": None, "perimetro_versione": per["versione"]})
        conn.execute("INSERT INTO strategia (slug, catena, titolo, porta, orizzonte, mercato, destinazione, madre, "
                     "perimetro_versione, nata_il, evento_seq) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (slug, catena_, titolo.strip(), porta, orizzonte, mercato, None, madre, per["versione"],
                      dt.datetime.fromisoformat(v["ts"]), v["seq"]))
    return strategia(conn, slug)


def _archivio(s: dict, slug: str, cosa: str) -> None:
    if s["catena"] == "storico":
        raise Rifiutata(f"{slug} è nello storico di lab.py: {cosa} non si aggiunge, è un archivio. "
                        "Un nuovo tentativo è un'idea nuova con madre=")


def _aperta(conn: psycopg.Connection, slug: str, cosa: str, archivio_ok: bool = False) -> tuple[dict, list[dict]]:
    s = strategia(conn, slug)
    if not archivio_ok:
        _archivio(s, slug, cosa)
    ev = eventi(conn, slug)
    m = uccisione(ev)
    if m:
        raise Rifiutata(f"{slug} è stata uccisa ({m['step']}): {cosa} non si aggiunge; "
                        "un nuovo tentativo è un'idea nuova con madre=")
    return s, ev


def uccidi(conn: psycopg.Connection, slug: str, passo: str, motivo: str, ruolo: str) -> dict:
    if passo not in ("critic", "measure", "user"):
        raise Rifiutata("il passo è critic, measure o user")
    if ruolo == "agente" and passo != "critic":
        raise Vietato("un agente uccide solo al passo critic")
    if not motivo.strip():
        raise Rifiutata("serve un motivo")
    with conn.transaction():
        _lock(conn, slug)
        s, _ = _aperta(conn, slug, "un'uccisione", archivio_ok=True)
        catena.aggiungi(conn, s["catena"], "killed", {"idea": slug, "step": passo, "reason": motivo.strip()})
    return stato(conn, slug)


def scrivi_documento(conn: psycopg.Connection, slug: str, tipo: str, testo: str, autore: str) -> dict:
    if tipo not in DOC_TIPI:
        raise Rifiutata(f"il tipo è uno di {DOC_TIPI}")
    if not testo.strip():
        raise Rifiutata("documento vuoto")
    with conn.transaction():
        _lock(conn, slug)
        s = strategia(conn, slug)
        _archivio(s, slug, "un documento")
        if uccisione(eventi(conn, slug)) and tipo not in DOC_DOPO_UCCISIONE:
            raise Rifiutata(f"{slug} è stata uccisa: dopo si scrivono solo {DOC_DOPO_UCCISIONE}")
        (n,) = conn.execute("SELECT coalesce(max(versione), 0) + 1 FROM documento WHERE slug = %s AND tipo = %s",
                            (slug, tipo)).fetchone()
        h = sha(testo)
        conn.execute("INSERT INTO documento (slug, tipo, versione, testo, sha256, autore) VALUES (%s,%s,%s,%s,%s,%s)",
                     (slug, tipo, n, testo, h, autore))
        catena.aggiungi(conn, s["catena"], "documento", {"idea": slug, "tipo": tipo, "versione": n, "sha256": h})
    return documento(conn, slug, tipo, n)


def blocca_spec(conn: psycopg.Connection, slug: str, versione: int) -> dict:
    """Pre-registrazione: da qui la SPEC è quella, con un'ora che non si riscrive."""
    with conn.transaction():
        _lock(conn, slug)
        s, ev = _aperta(conn, slug, "un blocco della SPEC")
        d = documento(conn, slug, "spec", versione)
        if versione in spec_bloccate(ev):
            raise Doppione(f"la SPEC v{versione} di {slug} è già bloccata")
        if any(e["kind"] == "verdetto" and e["esito"] != "sospeso" for e in ev):
            raise Rifiutata(f"{slug} ha già un verdetto: una SPEC nuova è una variante, va in un'idea nuova con madre=")
        prima = sorted(spec_bloccate(ev))
        catena.aggiungi(conn, s["catena"], "spec_locked", {"idea": slug, "spec_versione": versione,
                                                           "sha256": d["sha256"], "sostituisce": prima[-1] if prima else None})
    return documento(conn, slug, "spec", versione)


def _spec_bloccata(ev: list[dict], slug: str, versione: int) -> dict:
    b = spec_bloccate(ev).get(versione)
    if b is None:
        raise Rifiutata(f"la SPEC v{versione} di {slug} non è bloccata: prima si pre-registra, poi codice e report")
    return b


class Motore(BaseModel):
    """Come una riga di backtest-engine/strategie/__init__.py."""
    model_config = ConfigDict(extra="forbid")
    classe: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    simbolo: str = Field(pattern=r"^[A-Z0-9]+$")
    tf: list[int] = Field(min_length=1)
    punto: float = Field(gt=0)
    comm_lato: float = Field(ge=0)
    comm_pct: float = Field(default=0, ge=0, le=1)   # % del controvalore per lato (perpetual crypto), oltre a comm_lato
    riscaldamento: int = Field(ge=0)
    tick: float = Field(default=0.25, gt=0)
    ore: int = 0
    notte: bool = False          # tiene le posizioni oltre la sessione (senza SetExitOnClose)
    sessione: bool = False       # barre contate dall'apertura della sessione, non dall'orologio
    # serie in più del datalake, <SIM>_<nome>.csv (dati.extra): il nome finisce in un percorso, quindi solo lettere e cifre
    extra: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9]*$")]] = Field(default_factory=list)


def controlla_python(testo: str, motore: dict) -> dict:
    """Senza eseguirlo: sintassi, la classe con __init__ e su_barra, DEFAULT, import e nomi permessi.
    Non è una sandbox (quella è il processo separato della fase 4): è un muro sul caso ovvio."""
    try:
        m = Motore.model_validate(motore)
    except ValidationError as e:
        raise Rifiutata(f"motore: {e.errors(include_url=False)}") from None
    try:
        albero = ast.parse(testo)
    except SyntaxError as e:
        raise Rifiutata(f"python non valido, riga {e.lineno}: {e.msg}") from None
    for n in ast.walk(albero):
        if isinstance(n, ast.Import):
            nomi = [a.name.split(".")[0] for a in n.names]
            if any("." in a.name for a in n.names):
                raise Rifiutata("import di sottomoduli non permesso")
        elif isinstance(n, ast.ImportFrom):
            nomi = [(n.module or "").split(".")[0]] if n.level == 0 else ["(import relativo)"]
            for a in n.names:
                if a.name == "*" or a.name.startswith("_") or a.name in NOMI_VIETATI:
                    raise Rifiutata(f"nome importato non permesso: {a.name}")
        else:
            nomi = []
        cattivi = [x for x in nomi if x not in IMPORT_PERMESSI]
        if cattivi:
            raise Rifiutata(f"import non permesso: {cattivi}; permessi {sorted(IMPORT_PERMESSI)}")
        if isinstance(n, ast.Name) and (n.id in NOMI_VIETATI or n.id.startswith("__")):
            raise Rifiutata(f"nome non permesso: {n.id}")
        if isinstance(n, ast.Attribute):
            proprio = isinstance(n.value, ast.Name) and n.value.id == "self" and not n.attr.startswith("__")
            if n.attr in NOMI_VIETATI or (n.attr.startswith("_") and not proprio):
                raise Rifiutata(f"attributo non permesso: {n.attr} (solo self._x è ammesso fra quelli con _)")
    classi = {n.name: n for n in albero.body if isinstance(n, ast.ClassDef)}
    if m.classe not in classi:
        raise Rifiutata(f"manca la classe {m.classe} al primo livello")
    metodi = {f.name for f in classi[m.classe].body if isinstance(f, ast.FunctionDef)}
    if not {"__init__", "su_barra"} <= metodi:
        raise Rifiutata(f"la classe {m.classe} deve avere __init__ e su_barra (ha {sorted(metodi)})")
    if not any(isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DEFAULT" for t in n.targets)
               for n in albero.body):
        raise Rifiutata("manca DEFAULT = dict(...) con gli input della strategia")
    d = m.model_dump()
    if not d["extra"]:
        del d["extra"]          # chi non ne ha resta com'era prima della chiave
    return d


def carica_codice(conn: psycopg.Connection, slug: str, linguaggio: str, testo: str, nome_file: str,
                  spec_versione: int | None, autore: str, motore: dict | None = None,
                  ipotesi_versione: int | None = None) -> dict:
    """Il codice si lega a una SPEC bloccata; il Python, solo per la misura preliminare, può legarsi
    invece a una versione dell'ipotesi (la sua "Regola eseguibile"), che c'è prima della SPEC."""
    if (spec_versione is None) == (ipotesi_versione is None):
        raise Rifiutata("il codice si lega o a una SPEC (spec_versione) o a un'ipotesi (ipotesi_versione)")
    if ipotesi_versione is not None and linguaggio != "python":
        raise Rifiutata("solo il python della misura si lega a un'ipotesi; l'EasyLanguage vuole la SPEC bloccata")
    if linguaggio not in LINGUAGGI:
        raise Rifiutata(f"il linguaggio è uno di {LINGUAGGI}")
    if not testo.strip() or not nome_file.strip():
        raise Rifiutata("servono testo e nome del file")
    if linguaggio == "python":
        if motore is None:
            raise Rifiutata("il codice python vuole i dati del motore: classe, simbolo, tf, punto, comm_lato, riscaldamento")
        motore = controlla_python(testo, motore)
    elif motore is not None:
        raise Rifiutata("i dati del motore servono solo al python")
    with conn.transaction():
        _lock(conn, slug)
        s, ev = _aperta(conn, slug, "il codice")
        # un errore di copia (idea su CL, motore su NQ) misurerebbe un altro mercato senza avvisi (22/12/2026)
        if motore and motore["simbolo"] != s["mercato"]:
            raise Rifiutata(f"il codice gira su {motore['simbolo']} ma l'idea {slug} è su {s['mercato']}: il simbolo "
                            "del motore deve essere il mercato dell'idea")
        if spec_versione is not None:
            doc_tipo, doc_v = "spec", spec_versione
            _spec_bloccata(ev, slug, spec_versione)
        else:
            doc_tipo, doc_v = "ipotesi", ipotesi_versione
            documento(conn, slug, "ipotesi", ipotesi_versione)          # deve esistere
        (n,) = conn.execute("SELECT coalesce(max(versione), 0) + 1 FROM codice WHERE slug = %s AND linguaggio = %s",
                            (slug, linguaggio)).fetchone()
        h = sha(testo)
        conn.execute("INSERT INTO codice (slug, linguaggio, versione, nome_file, testo, sha256, doc_tipo, doc_versione, "
                     "motore, autore) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (slug, linguaggio, n, nome_file.strip(), testo, h, doc_tipo, doc_v,
                      json.dumps(motore) if motore else None, autore))
        catena.aggiungi(conn, s["catena"], "codice", {"idea": slug, "linguaggio": linguaggio, "versione": n,
                                                     "sha256": h, f"{doc_tipo}_versione": doc_v})
    return codice(conn, slug, linguaggio, n)


def _finestra(fase: str, trade: list, f) -> None:
    """La fase dichiarata deve tornare con le date dei trade (finestre della pipeline)."""
    if not trade:
        return
    primo, ultimo = min(t.t_in for t in trade).date(), max(t.t_in for t in trade).date()
    if fase == "is" and ultimo >= f.oos_dal:
        raise Rifiutata(f"report IS con trade dal {ultimo:%d/%m/%Y}: l'OOS comincia il {f.oos_dal:%d/%m/%Y}. "
                        "Un report che tocca l'OOS non è un IS")
    if fase in ("oos", "book") and primo < f.oos_dal:
        raise Rifiutata(f"report {fase.upper()} con trade dal {primo:%d/%m/%Y}, prima dell'OOS ({f.oos_dal:%d/%m/%Y})")
    if fase == "s1" and (ultimo - primo).days > f.s1_giorni * S1_MASSIMO_X:
        raise Rifiutata(f"report S1 su {(ultimo - primo).days} giorni: lo S1 ne copre {f.s1_giorni} "
                        f"(al massimo {f.s1_giorni * S1_MASSIMO_X} con il riscaldamento del grafico)")


def carica_report(conn: psycopg.Connection, slug: str, fase: str, spec_versione: int, nome_file: str,
                  dati: bytes, autore: str) -> dict:
    if fase not in FASI:
        raise Rifiutata(f"la fase è una di {FASI}")
    try:
        r = report_mc.leggi(dati)
    except report_mc.ReportInvalido as e:
        raise Rifiutata(f"report: {e}") from None
    if r.export_time is None:
        raise Rifiutata("report senza Export Time nel foglio Settings: non si può dire se è dopo il blocco della SPEC")
    h = sha(dati)
    with conn.transaction():
        _lock(conn, slug)
        s, ev = _aperta(conn, slug, "un report")
        pipe = impostazioni.ultima(conn, "pipeline")
        if pipe is None:
            raise Rifiutata("nessuna pipeline: lancia prima lab.semina")
        _finestra(fase, r.trade, impostazioni.modello(conn, "pipeline", pipe["versione"]).finestre)
        b = _spec_bloccata(ev, slug, spec_versione)
        bloccata_il = dt.datetime.fromisoformat(b["ts"])
        esportato = r.export_time.replace(tzinfo=dt.timezone.utc)
        if esportato + dt.timedelta(hours=FUSO_ORE) < bloccata_il:
            raise Rifiutata(f"report esportato il {r.export_time:%d/%m/%Y %H:%M}, prima del blocco della SPEC "
                            f"v{spec_versione} ({bloccata_il:%d/%m/%Y %H:%M} UTC): non è stato girato su quella SPEC")
        if conn.execute("SELECT 1 FROM report WHERE slug = %s AND sha256 = %s", (slug, h)).fetchone():
            raise Doppione(f"questo file è già caricato per {slug}")
        if fase == "oos" and conn.execute("SELECT 1 FROM report WHERE slug = %s AND fase = 'oos' AND fonte = %s",
                                          (slug, r.fonte)).fetchone():
            raise Doppione(f"{slug}: l'OOS ({r.fonte}) è già stato caricato. L'OOS si gira una volta sola")
        # il report che apre l'OOS vuole la revisione critica: un OOS, o un book (ha solo trade dell'OOS) quando un
        # report OOS non c'è ancora. Quello che il lavoratore salva dopo la sua run no
        if fase in ("oos", "book") and autore != "motore":
            from lab import cancelli
            if fase == "oos" or not cancelli.oos_caricato(conn, slug):
                cancelli.oos_multicharts(conn, slug, spec_versione, fase)
        (rid,) = conn.execute(
            "INSERT INTO report (slug, fase, fonte, spec_versione, pipeline_versione, pipeline_tipo, nome_file, xlsx, "
            "sha256, export_time, settings, n_trade, netto, autore) "
            "VALUES (%s,%s,%s,%s,%s,'pipeline',%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (slug, fase, r.fonte, spec_versione, pipe["versione"], nome_file, dati, h, r.export_time, json.dumps(r.settings),
             len(r.trade), r.netto, autore)).fetchone()
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO trade (report_id, n, lato, qta, t_in, p_in, segnale_in, t_out, p_out, segnale_out, "
                "profitto, run_up, drawdown) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(rid, t.n, t.lato, t.qta, t.t_in, t.p_in, t.segnale_in, t.t_out, t.p_out, t.segnale_out,
                  t.profitto, t.run_up, t.drawdown) for t in r.trade])
        catena.aggiungi(conn, s["catena"], "report", {
            "idea": slug, "report_id": rid, "fase": fase, "fonte": r.fonte, "spec_versione": spec_versione,
            "pipeline_versione": pipe["versione"], "sha256": h, "export_time": r.export_time.isoformat()})
    return report(conn, rid, con_trade=False)


# ---------------------------------------------------------------- diario e ricerca (fase 7)

def annota(conn: psycopg.Connection, slug: str | None, testo: str, autore: str) -> dict:
    """Il diario (lab.py annota): una voce `note` nella catena, come quelle del registro. Senza slug è il
    log generale (catena registro): decisioni, idee scartate senza una strategia."""
    if not testo.strip():
        raise Rifiutata("nota vuota")
    with conn.transaction():
        if slug is None:
            v = catena.aggiungi(conn, "registro", "note", {"idea": None, "text": testo.strip(), "autore": autore})
        else:
            _lock(conn, slug)
            s = strategia(conn, slug)
            v = catena.aggiungi(conn, s["catena"], "note", {"idea": slug, "text": testo.strip(), "autore": autore})
    return v


def note_generali(conn: psycopg.Connection, limite: int = 200) -> list[dict]:
    return [json.loads(r[0]) for r in conn.execute(
        "SELECT raw FROM evento WHERE catena = 'registro' AND kind = 'note' AND idea IS NULL ORDER BY seq DESC LIMIT %s",
        (limite,))]


def cerca(conn: psycopg.Connection, termini: list[str], vede_numeri: bool) -> list[dict]:
    """Cosa c'è già su un'idea (lab.py cerca): nelle strategie del Lab, per slug e titolo, nell'ultima versione
    dei documenti e nelle note. All'agente solo ipotesi, critiche e SPEC (niente dossier, note, motivi)."""
    termini = [t.lower() for t in termini if t.strip()]
    if not termini:
        raise Rifiutata("cerca: almeno una parola")
    tipi = DOC_TIPI if vede_numeri else DOC_AGENTE_LEGGE
    testi: dict[str, list[tuple[str, str]]] = {}
    for slug, titolo in conn.execute("SELECT slug, titolo FROM strategia"):
        testi.setdefault(slug, []).append(("nome", f"{slug} {titolo}"))
    for slug, tipo, testo in conn.execute(
            "SELECT DISTINCT ON (slug, tipo) slug, tipo, testo FROM documento WHERE tipo = ANY(%s) "
            "ORDER BY slug, tipo, versione DESC", (list(tipi),)):
        testi.setdefault(slug, []).append((tipo, testo))
    if vede_numeri:
        for (raw,) in conn.execute("SELECT raw FROM evento WHERE kind IN ('note', 'killed') AND idea IS NOT NULL"):
            v = json.loads(raw)
            testi.setdefault(v["idea"], []).append(("nota" if v["kind"] == "note" else "uccisione",
                                                    v.get("text") or v.get("reason") or ""))
    out = []
    for slug, voci in testi.items():
        dove, estratto = [], ""
        for nome, t in voci:
            basso = t.lower()
            if all(x in basso for x in termini):
                dove.append(nome)
                if not estratto:
                    i = basso.find(termini[0])
                    estratto = " ".join(t[max(0, i - 80):i + 160].split())
        if dove:
            try:
                s = strategia(conn, slug)
            except NonTrovata:
                continue
            out.append({"slug": slug, "titolo": s["titolo"], "catena": s["catena"], **stato(conn, slug),
                        "trovato_in": dove, "estratto": estratto})
    return sorted(out, key=lambda x: (("registro", "storico", "prova").index(x["catena"]), x["slug"]))[:50]

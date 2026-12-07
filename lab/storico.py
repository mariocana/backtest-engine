"""Fase 8: le strategie di lab.py (pipeline_status.json, ora in lab/semi/) entrano nel Lab.

    DATABASE_URL=... python -m lab.storico --prova      # il piano, senza scrivere niente
    DATABASE_URL=... python -m lab.storico              # l'import (si può rilanciare: salta quelle già dentro)

Cosa diventa cosa, per ognuna delle voci di pipeline_status.json, lo dice MANIFESTO qui sotto, a mano:
lo slug, la madre (le famiglie: il k della via B le conta), la cartella, la SPEC, il codice, e lo stato.
Lo stato è una decisione di Mario e non si ricava dagli stadi: VaultBreak v8 ha passato lo stadio 8 ma è
fuori dal book, DriftPullback è "in run", Counter Trend ha fallito l'IS ma il "next" dice di rifarlo.

- Le strategie vanno nella catena `storico` e sono un archivio (lab/strategie.py): i verdetti di lab.py
  restano di lab.py, nella voce `importata`, con il commit di pipeline_status.json e la data della SPEC.
  Niente si retrodata: l'ora delle voci è quella dell'import.
- Dello storico entrano i numeri, non i log: i report .xlsx diventano report del Lab (con i trade: i numeri,
  l'equity, il k della famiglia, il book di riferimento), segnati `importato`: non sono passati dai controlli
  di carica_report. La fase viene dal nome del file e si ricontrolla sulle date dei trade; quelli che il nome
  dice non validi (BUG, non-valido, RANGE-CORTO...) restano fuori, come log, csv, README e verbali di lab.py.
- `rapp` nel MANIFESTO: il report IS e OOS che lab.py aveva giudicato, quello di cui l'elenco mostra i numeri.
- Monday Long è viva (stadio 0, codice pronto) e la sua idea monday_long è già nel registro, uccisa alla
  misura: entra come idea nuova del registro, monday_long_mc con madre monday_long, SPEC bloccata ora.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from lab import archivio, catena, db, impostazioni, report_mc, strategie
from lab.semina import SEMI, TRADING_LAB

MC = TRADING_LAB / "multicharts"
STRATEGIE_MC = MC / "strategies"
PIPELINE = SEMI / "pipeline_status.json"          # congelato: da multicharts/docs, tolto da lì il 30/11/2026
AUTORE = "storico"
# gli stadi di lab.py che hanno una fase nel Lab (4 migliorie, 6 bootstrap, 7 prop sim restano negli stadi)
FASE_DI_STADIO = {"1": "s1", "2": "is", "5": "oos", "8": "book"}
ESITO = {"pass": "passa", "fail": "non passa"}
NON_VALIDO = [(re.compile(r, re.I), m) for r, m in (
    (r"non-valido", "run non valido (dal nome)"), (r"_BUG\b|_BUG\.", "run con il bug, poi corretto"),
    (r"RANGE-CORTO", "range corto, non valido"),
    (r"OOS_visto", "run che ha visto l'OOS"), (r"NOcosti", "senza costi, non valido"))]
# un IS girato fuori dalla pre-registrazione è uno sguardo vero: resta un report, perché il k della famiglia lo conti
NOTA_DAL_NOME = [(re.compile(r"fuori-preregistrazione", re.I), "fuori dalla pre-registrazione")]
FASE_DAL_NOME = [(re.compile(r, re.I), f) for r, f in (
    (r"_S1_|Stage1", "s1"), (r"_S5_|_OOS", "oos"), (r"_S2_|_S4_|Stage2|_IS|meta[12]|IS20", "is"))]
OOS_DAL = dt.date(2025, 1, 1)


@dataclass
class Voce:
    nome: str                       # come in pipeline_status.json
    slug: str
    cartella: str | None            # relativa a multicharts/strategies
    stato: str | None               # lo stato di lab.py, scritto nella voce `importata`: DEBUNKED vuol dire uccisa
                                    # (dal 02/12/2026 VALIDATED e LIVE non decidono più niente); None = viva nel registro
    mercato: str
    spec: str = "SPEC.md"
    el: tuple[str, ...] = ()        # le versioni dell'EasyLanguage, in ordine
    py: str | None = None           # la chiave in backtest-engine/strategie/__init__.py
    checklist: str | None = "CHECKLIST_Stage1.md"
    madre: str | None = None
    prefissi: tuple[str, ...] = ()  # in una cartella divisa: i file di reports/ e verdicts/ che sono suoi
    report_fase: dict = field(default_factory=dict)   # nome file -> fase, dove il nome non lo dice
    rapp: dict = field(default_factory=dict)          # fase -> il report che lab.py aveva giudicato
    record: dict | None = None      # per una versione che pipeline_status.json non ha come voce sua: nome e stadi
    nota: str | None = None         # va nella voce `importata`


MANIFESTO = [
    Voce("ORB Breakout", "orb_breakout", "ORB_Breakout", "DEBUNKED", "NQ", el=("ORB_Breakout.txt",),
         prefissi=("ORB_", "Backtesting Strategy Performance Report _ @NQ", "Optimization Report"),
         report_fase={"Backtesting Strategy Performance Report _ @NQ - 5 Minutes.xlsx": "s1",
                      "Backtesting Strategy Performance Report _ @NQ - 5 Minutes_SizingMode_1.xlsx": "s1",
                      "ORB_MaxRisk3000_IS-intero.xlsx": "is", "ORB_MaxRisk3000_TP05_IS-intero.xlsx": "is",
                      "ORB_MaxRisk3000_Delta_IS-intero.xlsx": "is",
                      "ORB_MaxRisk3000_Delta_Cutoff11_IS-intero.xlsx": "is"},
         rapp={'is': 'ORB_S2_IS_nocutoff_costi-onesti.xlsx', 'oos': 'ORB_S5_OOS_nocutoff_2025-2026.xlsx'}),
    Voce("ORB Breakout su ES", "orb_breakout_es", "ORB_Breakout", "DEBUNKED", "ES", spec="SPEC_ES.md",
         el=("ORB_Breakout.txt",), checklist=None, madre="orb_breakout",
         prefissi=("ORB_ES_", "Backtesting Strategy Performance Report _ @ES"),
         report_fase={"Backtesting Strategy Performance Report _ @ES - 5 Minutes.xlsx": "s1"},
         rapp={'is': 'ORB_ES_S2_IS_long.xlsx'}),
    Voce("Rebalancing (fondi 60/40)", "rebalancing", "Rebalancing", "DEBUNKED", "ES", el=("Rebalancing.txt",),
         rapp={'is': 'RB_S2_IS.xlsx'}),
    Voce("FX Fix (EUR)", "fx_fix", "FXFix", "DEBUNKED", "6E", el=("FXFix.txt",),
         rapp={'is': 'FX_S2_IS_A.xlsx'}),
    Voce("Last Half-Hour", "last_half_hour", "LastHalfHour", "DEBUNKED", "NQ", el=("LastHalfHour.txt",),
         rapp={'is': 'LHH_S2_IS_2020-2024.xlsx'}),
    Voce("ON Reversal", "on_reversal", "ON_Reversal", "DEBUNKED", "YM", el=("ON_Reversal.txt",),
         rapp={'is': 'ONR_S2_IS_2016-2024.xlsx'}),
    Voce("VWAP Fade", "vwap_fade", "VWAP_Fade", "DEBUNKED", "NQ", checklist=None),   # solo uno studio, niente codice
    Voce("VaultBreak", "vaultbreak", "VaultBreak", "DEBUNKED", "NQ", el=("VaultBreak.txt",), checklist=None,
         prefissi=("VB_",),
         rapp={'is': 'VB_Stage2_IS-intero_costi-onesti.xlsx', 'oos': 'VB_S5_OOS_2025-2026.xlsx'}),
    Voce("VWAP Pullback", "vwap_pullback", "VWAP_Pullback", "DEBUNKED", "NQ", el=("VWAP_Pullback.txt",),
         prefissi=("VWAP_",),
         rapp={'is': 'VWAP_S2_IS_filtrata.xlsx', 'oos': 'VWAP_S5_OOS_filtrata_2025-2026.xlsx'}),
    Voce("Gold Asian Range", "gold_asian_range", "GoldAsianRange", "DEBUNKED", "GC", el=("GoldAsianRange.txt",),
         py="gar", prefissi=("GAR_",),
         rapp={'is': 'GAR_S2_IS_A_tp0.xlsx', 'oos': 'GAR_S5_OOS_A_2025-2026.xlsx'}),
    # 01/12/2026: la versione del book (decisione di Mario del 04/11/2026). In pipeline_status.json sta nelle note di
    # Gold Asian Range ("pct1 nel gate marginale (OOS visto): passa i quattro criteri"), non in una voce sua: la
    # prima import l'aveva lasciata dentro la variante A, morta al gate marginale
    Voce("Gold Asian Range pct1", "gold_asian_range_pct1", "GoldAsianRange", "LIVE", "GC", el=("GoldAsianRange.txt",),
         py="gar", madre="gold_asian_range", prefissi=("GAR_S4_IS_A_pct1", "GAR_S5_OOS_A_pct1"),
         rapp={'is': 'GAR_S4_IS_A_pct1.xlsx', 'oos': 'GAR_S5_OOS_A_pct1_2025-2026.xlsx'},
         record={"name": "Gold Asian Range pct1", "stages": {"8": "pass"}},
         nota="OOS visto: girato dopo quello della variante A, nella stessa famiglia (verdetto asimmetrico, k = 2). "
              "Gate marginale con DPB 2 micro: +9,0 pp iid, +15,6 contiguo, giornata peggiore -$1.034."),
    Voce("NQ First5", "nq_first5", "NQ_First5", "DEBUNKED", "NQ", el=("NQ_First5.txt",),
         rapp={'is': 'F5_S2_IS_base.xlsx'}),
    Voce("DriftPullback", "drift_pullback", "DriftPullback", "LIVE", "NQ",
         el=("DriftPullback.txt", "DriftPullback_v21.txt"), py="dpb", checklist=None,
         rapp={'is': 'DPB_S2_IS_mode0.xlsx', 'oos': 'DPB_S5_OOS_2025-2026.xlsx'}),
    Voce("BTC First30 Short", "btc_first30_short", "BTC_First30", "DEBUNKED", "BTC", el=("BTC_First30.txt",),
         rapp={'is': 'B30_S2_C_orstop_IS.xlsx'}),
    Voce("ESCounter (Unger)", "es_counter", "unger_clean/ESCounter", "DEBUNKED", "ES", el=("ESCounter.txt",),
         rapp={'is': 'ESC_S2_A_orig_IS.xlsx'}),
    Voce("Counter Trend (Unger) su GC", "counter_trend_gc", "unger_clean/CounterTrend", "DEBUNKED", "GC",
         el=("UngerCT.txt",),
         rapp={'is': 'CT_S2_GC_A_IS.xlsx'}),
    Voce("GoldGapper (Unger)", "gold_gapper", "unger_clean/Gap", "DEBUNKED", "GC", el=("GoldGapper.txt",),
         checklist=None,
         rapp={'is': 'GG_S2_A_IS.xlsx'}),
    Voce("Trend Following (Unger)", "trend_following", "unger_clean/TrendFollowing", "DEBUNKED", "6E",
         el=("UngerTF.txt",), checklist=None,
         rapp={'is': 'TF_S2_NQ_B_IS_comm0.xlsx', 'oos': 'TF_S5_OOS_NQ_B_2025-2026.xlsx'}),
    Voce("VaultBreak v8 (corso)", "vaultbreak_v8", "VaultBreak", "VALIDATED", "NQ", spec="SPEC_v8.md",
         el=("VaultBreak.txt",), checklist=None, madre="vaultbreak", prefissi=("VB8_", "SPEC_v8_"),
         rapp={'is': 'VB8_S2_IS_2020-2024.xlsx', 'oos': 'VB8_S5_OOS_2025-2026.xlsx'}),
    Voce("VWAP Pullback + ADX (v4 corso)", "vwap_pullback_adx", "VWAP_Pullback", "DEBUNKED", "NQ",
         spec="SPEC_ADX.md", el=("VWAP_Pullback.txt",), checklist=None, madre="vwap_pullback",
         prefissi=("VWAPADX_", "SPEC_ADX_"),
         rapp={'is': 'VWAPADX_S2_IS_2020-2024.xlsx'}),
    Voce("Overnight Bias ORB (corso)", "overnight_bias_orb", "OvernightBiasORB", "LIVE", "NQ",
         el=("OvernightBiasORB.txt",), py="obo",
         rapp={'is': 'OBO_S2_IS_2020-2024.xlsx', 'oos': 'OBO_S5_OOS_2025-2026.xlsx'}),
    Voce("First5 Pre-Open", "first5_preopen", "First5PreOpen", "DEBUNKED", "NQ", el=("First5PreOpen.txt",),
         rapp={'is': 'F5P_S2_IS_2020-2024.xlsx', 'oos': 'F5P_S5_OOS_2025-2026.xlsx'}),
    Voce("Monday Long", "monday_long_mc", "MondayLong", None, "ES", el=("MondayLong.txt",), py="monday_long",
         madre="monday_long"),
]
FUORI = {"Evento macro": "nessuna cartella, nessuno stadio: un appunto (\"Dopo i primi tre\"), non una strategia"}


# ---------------------------------------------------------------- il piano (solo file, niente DB)

def _git(path: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(path.parent), *args, "--", path.name], capture_output=True, text=True)
    return r.stdout.strip()


def _commit(path: Path) -> dict | None:
    """Il primo commit del file (la pre-registrazione di lab.py) e l'ultimo."""
    tutti = _git(path, "log", "--follow", "--format=%h %cI").splitlines()
    if not tutti:
        return None
    primo, ultimo = tutti[-1].split(), tutti[0].split()
    return {"primo": primo[0], "primo_il": primo[1], "ultimo": ultimo[0], "ultimo_il": ultimo[1]}


def _rel(p: Path) -> str:
    return str(p.relative_to(TRADING_LAB))


def _non_valido(nome: str) -> str | None:
    return next((m for r, m in NON_VALIDO if r.search(nome)), None)


def _fase(nome: str, v: Voce) -> str | None:
    if nome in v.report_fase:
        return v.report_fase[nome]
    return next((f for r, f in FASE_DAL_NOME if r.search(nome)), None)


def _proprietario(nome: str, voci: list[Voce]) -> Voce:
    """In una cartella divisa, il file è della voce con il prefisso più lungo che gli corrisponde."""
    con = [(len(p), v) for v in voci for p in v.prefissi if nome.startswith(p)]
    if con:
        return max(con, key=lambda x: x[0])[1]
    return voci[0]           # la prima voce della cartella (la madre): ci finisce il non attribuito


def _controlla_date(f: Path, fase: str, p: dict):
    """La fase dal nome deve tornare con le date dei trade: un "IS" con i trade nell'OOS è uno S1 di 100 giorni
    (o non è un IS), un OOS che comincia ben prima del 2025 non è un OOS."""
    r = report_mc.leggi(archivio.leggi(f))
    d = [t.t_in.date() for t in r.trade]
    if not d:
        p["fuori"].append((f, "report senza trade"))
        return None
    primo, ultimo = min(d), max(d)
    if fase == "is" and ultimo >= OOS_DAL:
        if (ultimo - primo).days <= 200:
            p["avvisi"].append(f"{f.name}: dal nome IS, ma i trade sono {primo} → {ultimo}: è uno s1")
            return f, "s1"
        p["fuori"].append((f, f"IS con trade nell'OOS ({primo} → {ultimo})"))
        return None
    if fase == "oos" and primo < OOS_DAL - dt.timedelta(days=30):
        p["fuori"].append((f, f"OOS con trade dal {primo}: non è un OOS"))
        return None
    if fase == "oos" and primo < OOS_DAL:
        p["avvisi"].append(f"{f.name}: OOS con i primi trade dal {primo} (il riscaldamento del grafico)")
    return f, fase


def piano(manifesto: list[Voce] = MANIFESTO) -> dict:
    pipe = json.loads(PIPELINE.read_text(encoding="utf8"))
    record = {s["name"]: s for s in pipe["strategies"]}
    nomi = {v.nome for v in manifesto}
    mancano = sorted(set(record) - nomi - set(FUORI))
    if mancano and manifesto is MANIFESTO:
        raise SystemExit(f"voci di pipeline_status.json senza riga nel MANIFESTO: {mancano}")
    per_cartella: dict[str, list[Voce]] = {}
    for v in manifesto:
        if v.cartella:
            per_cartella.setdefault(v.cartella, []).append(v)
    out = {}
    for v in manifesto:
        r = record.get(v.nome) or v.record
        if r is None:
            raise SystemExit(f"{v.slug}: {v.nome!r} non è in pipeline_status.json e la voce non ha un record suo")
        base = STRATEGIE_MC / v.cartella
        voci_cart = per_cartella[v.cartella]
        prima = voci_cart[0] is v
        p = {"voce": v, "record": r, "spec": base / v.spec, "el": [base / x for x in v.el],
             "checklist": base / v.checklist if v.checklist and (base / v.checklist).exists() else None,
             "report": [], "fuori": [], "avvisi": []}
        if not p["spec"].exists():
            raise SystemExit(f"{v.slug}: manca {p['spec']}")
        for e in p["el"]:
            if not e.exists():
                raise SystemExit(f"{v.slug}: manca {e}")
        # reports/ e verdicts/
        for sotto in ("reports", "verdicts"):
            for f in archivio.elenca(base / sotto):     # i report .xlsx non sono più sul disco: dall'elenco
                if f.name.startswith(".") or _proprietario(f.name, voci_cart) is not v:
                    continue
                if len(voci_cart) > 1 and not any(f.name.startswith(x) for x in v.prefissi):
                    p["avvisi"].append(f"{f.name}: nessun prefisso lo attribuisce, va alla madre della cartella")
                if sotto == "verdicts":
                    p["fuori"].append((f, "verbale di lab.py"))
                elif f.suffix.lower() != ".xlsx":
                    p["fuori"].append((f, {".txt": "log", ".csv": "dati esportati"}.get(f.suffix.lower(),
                                                                                       f"file {f.suffix}")))
                elif (m := _non_valido(f.name)):
                    p["fuori"].append((f, m))
                elif (fase := _fase(f.name, v)) is None:
                    p["fuori"].append((f, "fase non riconoscibile dal nome"))
                else:
                    p["report"].append((f, fase))
        # il resto della cartella, alla prima voce della cartella
        if prima:
            presi = {x for w in voci_cart for x in (w.spec, w.checklist, *w.el) if x}
            for f in archivio.elenca(base):
                if not f.name.startswith(".") and f.name not in presi:
                    p["fuori"].append((f, "file della cartella"))
        p["report"] = [x for x in (_controlla_date(f, fase, p) for f, fase in p["report"]) if x]
        visti: dict[str, str] = {}
        for f, fase in list(p["report"]):                # lo stesso file due volte: il secondo resta fuori
            h = strategie.sha(archivio.leggi(f))
            if h in visti:
                p["report"].remove((f, fase))
                p["fuori"].append((f, f"copia identica di {visti[h]}"))
            else:
                visti[h] = f.name
        nomi_rep = {f.name: fase for f, fase in p["report"]}
        for fase, nome in v.rapp.items():
            if nomi_rep.get(nome) != fase:
                raise SystemExit(f"{v.slug}: il rappresentativo {fase} {nome} non è un report {fase} del piano")
        p["verdetti"] = {FASE_DI_STADIO[k]: ESITO[e] for k, e in r.get("stages", {}).items()
                         if k in FASE_DI_STADIO and e in ESITO}
        out[v.slug] = p
    return out


def stampa(pl: dict) -> None:
    from collections import Counter
    for slug, p in pl.items():
        v, r = p["voce"], p["record"]
        stadi = " ".join(f"{k}={e}" for k, e in r.get("stages", {}).items())
        dove = "registro (viva)" if v.stato is None else "storico"
        print(f"\n{slug}  [{dove}]  {v.stato or 'TESTING'}" + (f"  madre {v.madre}" if v.madre else ""))
        print(f"  da: {v.nome!r}  stadi: {stadi or '—'}  →  verdetti {p['verdetti'] or '—'}")
        print(f"  SPEC {v.spec}" + (f" · checklist {v.checklist}" if p["checklist"] else "")
              + (f" · EL {', '.join(v.el)}" if v.el else " · niente EL") + (f" · python {v.py}" if v.py else ""))
        fasi = Counter(f for _, f in p["report"])
        print(f"  report {len(p['report'])}: " + ", ".join(f"{k} {fasi[k]}" for k in ("s1", "is", "oos") if fasi[k]))
        for f, fase in p["report"]:
            print(f"    {fase:4} {f.name}" + ("  ← numeri" if v.rapp.get(fase) == f.name else ""))
        if v.rapp:
            print("  numeri da: " + ", ".join(f"{k} {x}" for k, x in v.rapp.items()))
        if p["fuori"]:
            print(f"  non importati {len(p['fuori'])}: " + ", ".join(f"{f.name} ({m})" for f, m in p["fuori"]))
        for a in p["avvisi"]:
            print(f"  ! {a}")
    print("\nnon importate:")
    for n, m in FUORI.items():
        print(f"  {n}: {m}")
    cartelle = {v.cartella.split("/")[0] if not v.cartella.startswith("unger_clean") else v.cartella
                for v in MANIFESTO}
    altre = sorted(d.name for d in STRATEGIE_MC.iterdir() if d.is_dir() and d.name not in cartelle
                   and d.name != "unger_clean") + sorted(
        f"unger_clean/{d.name}" for d in (STRATEGIE_MC / "unger_clean").iterdir()
        if d.is_dir() and f"unger_clean/{d.name}" not in cartelle)
    print(f"  cartelle senza voce in pipeline_status.json, restano in multicharts: {', '.join(altre)}")


# ---------------------------------------------------------------- l'import

def _doc(conn, slug: str, cat: str, tipo: str, testo: str) -> int:
    (n,) = conn.execute("SELECT coalesce(max(versione), 0) + 1 FROM documento WHERE slug = %s AND tipo = %s",
                        (slug, tipo)).fetchone()
    h = strategie.sha(testo)
    conn.execute("INSERT INTO documento (slug, tipo, versione, testo, sha256, autore) VALUES (%s,%s,%s,%s,%s,%s)",
                 (slug, tipo, n, testo, h, AUTORE))
    catena.aggiungi(conn, cat, "documento", {"idea": slug, "tipo": tipo, "versione": n, "sha256": h})
    return n


def _codice(conn, slug: str, cat: str, linguaggio: str, path: Path, motore: dict | None) -> int:
    testo = path.read_text(encoding="utf8", errors="replace")
    (n,) = conn.execute("SELECT coalesce(max(versione), 0) + 1 FROM codice WHERE slug = %s AND linguaggio = %s",
                        (slug, linguaggio)).fetchone()
    h = strategie.sha(testo)
    conn.execute("INSERT INTO codice (slug, linguaggio, versione, nome_file, testo, sha256, doc_tipo, doc_versione, "
                 "motore, autore) VALUES (%s,%s,%s,%s,%s,%s,'spec',1,%s,%s)",
                 (slug, linguaggio, n, path.name, testo, h, json.dumps(motore) if motore else None, AUTORE))
    catena.aggiungi(conn, cat, "codice", {"idea": slug, "linguaggio": linguaggio, "versione": n, "sha256": h,
                                          "spec_versione": 1, "percorso": _rel(path)})
    return n


def _report(conn, slug: str, cat: str, path: Path, fase: str, pipe_v: int) -> int | None:
    dati = archivio.leggi(path)
    h = strategie.sha(dati)
    if conn.execute("SELECT 1 FROM report WHERE slug = %s AND sha256 = %s", (slug, h)).fetchone():
        raise SystemExit(f"{slug}: {path.name} è già un report: il piano doveva lasciarlo fuori")
    r = report_mc.leggi(dati)
    (rid,) = conn.execute(
        "INSERT INTO report (slug, fase, fonte, spec_versione, pipeline_versione, nome_file, xlsx, sha256, "
        "export_time, settings, n_trade, netto, autore, importato, pipeline_tipo) "
        "VALUES (%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,'pipeline') RETURNING id",
        (slug, fase, r.fonte, pipe_v, path.name, dati, h, r.export_time, json.dumps(r.settings), len(r.trade),
         r.netto, AUTORE)).fetchone()
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO trade (report_id, n, lato, qta, t_in, p_in, segnale_in, t_out, p_out, segnale_out, "
            "profitto, run_up, drawdown) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [(rid, t.n, t.lato, t.qta, t.t_in, t.p_in, t.segnale_in, t.t_out, t.p_out, t.segnale_out,
              t.profitto, t.run_up, t.drawdown) for t in r.trade])
    nota = next((m for rx, m in NOTA_DAL_NOME if rx.search(path.name)), None)
    catena.aggiungi(conn, cat, "report", {
        "idea": slug, "report_id": rid, "fase": fase, "fonte": r.fonte, "spec_versione": 1, "pipeline_versione": pipe_v,
        "sha256": h, "export_time": r.export_time.isoformat() if r.export_time else None, "importato": True,
        "percorso": _rel(path), **({"nota": nota} if nota else {})})
    return rid


def importa(conn: psycopg.Connection, pl: dict) -> list[str]:
    commit = _commit(PIPELINE)
    pp = impostazioni.ultima(conn, "pipeline")
    if pp is None or impostazioni.ultima(conn, "perimetro") is None:
        raise SystemExit("nessuna impostazione: lancia prima lab.semina")
    from lab.cliente import motore_da_registro
    righe = []
    for slug, p in pl.items():
        v, r = p["voce"], p["record"]
        if conn.execute("SELECT 1 FROM strategia WHERE slug = %s", (slug,)).fetchone():
            righe.append(f"{slug}: già nel Lab, saltata")
            continue
        spec_commit = _commit(p["spec"])
        motore = None
        if v.py:
            motore, py = motore_da_registro(v.py)
            try:
                motore = strategie.controlla_python(py.read_text(encoding="utf8"), motore)
            except strategie.Rifiutata as e:
                p["avvisi"].append(f"{py.name}: python del motore che il Lab non accetta: {e}")
                motore = None
        with conn.transaction():
            if v.stato is None:                                  # viva: un'idea nuova del registro
                cat = "registro"
                strategie.crea(conn, slug, r["name"], "user", "intraday", v.mercato, madre=v.madre)
                strategie.scrivi_documento(conn, slug, "spec", p["spec"].read_text(encoding="utf8"), AUTORE)
                strategie.blocca_spec(conn, slug, 1)
                for e in p["el"]:
                    strategie.carica_codice(conn, slug, "easylanguage", e.read_text(encoding="utf8"), e.name, 1, AUTORE)
                if motore:
                    strategie.carica_codice(conn, slug, "python", py.read_text(encoding="utf8"), py.name, 1, AUTORE,
                                            motore)
                if p["checklist"]:
                    strategie.scrivi_documento(conn, slug, "nota", p["checklist"].read_text(encoding="utf8"), AUTORE)
            else:
                cat = "storico"
                ev = catena.aggiungi(conn, cat, "idea", {
                    "idea": slug, "title": r["name"], "door": "user", "parent": v.madre, "horizon": "intraday",
                    "market": v.mercato, "destination": "prop", "perimetro_versione": None})
                conn.execute("INSERT INTO strategia (slug, catena, titolo, porta, orizzonte, mercato, destinazione, "
                             "madre, perimetro_versione, nata_il, evento_seq) VALUES (%s,%s,%s,'user','intraday',%s,"
                             "'prop',%s,NULL,%s,%s)",
                             (slug, cat, r["name"], v.mercato, v.madre, dt.datetime.fromisoformat(ev["ts"]), ev["seq"]))
                catena.aggiungi(conn, cat, "importata", {
                    "idea": slug, "nome": r["name"], "stato": v.stato, "stadi": r.get("stages", {}),
                    "verdetti": p["verdetti"], "rappresentativi": v.rapp, **({"nota": v.nota} if v.nota else {}),
                    "origine": {"file": _rel(PIPELINE), "commit": commit, "spec": _rel(p["spec"]), "spec_commit": spec_commit}})
                _doc(conn, slug, cat, "spec", p["spec"].read_text(encoding="utf8"))
                for e in p["el"]:
                    _codice(conn, slug, cat, "easylanguage", e, None)
                if motore:
                    _codice(conn, slug, cat, "python", py, motore)
                if p["checklist"]:
                    _doc(conn, slug, cat, "nota", p["checklist"].read_text(encoding="utf8"))
            n_rep = 0
            for f, fase in p["report"]:
                if v.stato is None:
                    raise SystemExit(f"{slug}: report per una strategia viva, non previsto")
                n_rep += _report(conn, slug, cat, f, fase, pp["versione"]) is not None
        righe.append(f"{slug}: importata ({cat}, {v.stato or strategie.stato(conn, slug)['passo']}), "
                     f"{n_rep} report")
    return righe


# ---------------------------------------------------------------- versioni e book (01/12/2026)

# il nome della versione, la sessione e il fuso del grafico, dalle SPEC (gli input li danno i report)
SCHEDE = {
    "vaultbreak": ("base", "RTH 08:30-15:00 CT", "Exchange (CT)"),
    "vaultbreak_v8": ("v8", "Globex", "Exchange (CT)"),
    "gold_asian_range": ("A", "24/7", "Exchange (COMEX: ora di New York)"),
    "gold_asian_range_pct1": ("pct1", "24/7", "Exchange (COMEX: ora di New York)"),
    "drift_pullback": (None, "Globex 24h (data1 5 min, data2 15 min)", "CT"),
    "overnight_bias_orb": (None, "Globex 17:00-16:00 CT", "Exchange (CT)"),
}
# il book deciso da Mario il 04/11/2026 (pipeline_status.json): in AA dal 16/11, VaultBreak v8 fuori
BOOK = {"prop": "lucidflex_50k", "deciso_il": "2026-11-04", "attivo_dal": "2026-11-16",
        "strategie": [{"slug": "drift_pullback", "micro": 1}, {"slug": "gold_asian_range_pct1", "micro": 1},
                      {"slug": "overnight_bias_orb", "micro": 1}]}


def prove_storiche(conn: psycopg.Connection) -> list[str]:
    """02/12/2026: il gate marginale di lab.py (stadio 8, "book") diventa una prova d'ingresso prop `storico`,
    senza un book del Lab: la versione che non è nel book risulta "da riprovare" contro il book in vigore. Una
    per versione; si può rilanciare."""
    righe = []
    for slug, cat in conn.execute("SELECT slug, catena FROM strategia WHERE catena = 'storico' ORDER BY slug").fetchall():
        imp = strategie.importata(strategie.eventi(conn, slug))
        esito = (imp or {}).get("verdetti", {}).get("book")
        if esito not in ("passa", "non passa") or conn.execute(
                "SELECT 1 FROM ingresso WHERE slug = %s AND storico", (slug,)).fetchone():
            continue
        nota = (f"lab.py, stadio 8 (gate marginale contro il book di allora): {imp['stadi'].get('8')}. "
                "Non è contro il book in vigore: va riprovata.")
        with conn.transaction():
            (iid,) = conn.execute(
                "INSERT INTO ingresso (destinazione, slug, storico, esito, via, opzioni, nota, autore) "
                "VALUES ('prop', %s, true, %s, %s, %s, %s, %s) RETURNING id",
                (slug, esito, "book" if esito == "passa" else None,
                 json.dumps({"stadi": imp["stadi"], "origine": imp["origine"]}), nota, AUTORE)).fetchone()
            catena.aggiungi(conn, cat, "ingresso", {"idea": slug, "destinazione": "prop", "ingresso_id": iid,
                                                   "book_versione": None, "esito": esito, "storico": True})
        righe.append(f"{slug}: prova d'ingresso storica ({esito})")
    return righe


def versioni_e_book(conn: psycopg.Connection) -> list[str]:
    """Le schede delle versioni che non ne hanno una, le prove d'ingresso storiche e il book se non c'è: si può
    rilanciare."""
    righe = []
    for slug, (nome, sessione, fuso) in SCHEDE.items():
        if conn.execute("SELECT 1 FROM strategia WHERE slug = %s", (slug,)).fetchone() and strategie.scheda(conn, slug) is None:
            strategie.scrivi_scheda(conn, slug, nome, sessione, fuso, "dalla SPEC (lab.storico)", AUTORE)
            righe.append(f"{slug}: scheda della versione")
    righe += prove_storiche(conn)
    presenti = {r[0] for r in conn.execute("SELECT slug FROM strategia WHERE slug = ANY(%s)",
                                           ([v["slug"] for v in BOOK["strategie"]],))}
    if impostazioni.ultima(conn, "book") is None and len(presenti) == len(BOOK["strategie"]):
        impostazioni.salva(conn, "book", BOOK, "il book deciso da Mario il 04/11/2026 (pipeline_status.json): "
                           "DPB 1 + Gold pct1 1 + Overnight Bias ORB 1 micro su LucidFlex, in AA dal 16/11",
                           AUTORE, 0, origine=_rel(PIPELINE))
        righe.append("book v1")
    return righe


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.storico", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prova", action="store_true", help="stampa il piano e non scrive niente")
    a = ap.parse_args(argv)
    pl = piano()
    stampa(pl)
    if a.prova:
        print(f"\n--prova: {len(pl)} strategie, "
              f"{sum(len(p['report']) for p in pl.values())} report, "
              f"{sum(len(p['fuori']) for p in pl.values())} file non importati. Niente scritto.")
        return
    with db.connetti() as c:
        db.migra(c)
        for riga in importa(c, pl) + versioni_e_book(c):
            print(riga)
        for k in catena.CATENE:
            s = catena.verifica(c, k)
            print(f"catena {k}: {s['voci']} voci, {'ok' if s['ok'] else 'ROTTA: ' + s['errore']}")


if __name__ == "__main__":
    sys.exit(main())

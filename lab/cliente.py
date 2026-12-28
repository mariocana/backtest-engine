#!/usr/bin/env python3
"""Il client del Lab per le skill /ricerca e /lab e i loro agenti. Solo libreria standard, Python 3.9+.

    python3 backtest-engine/lab/cliente.py --ruolo mario|agente|giudice [--json] <comando> ...

Indirizzo e token dall'ambiente (mai nel repo): LAB_URL (default http://127.0.0.1:8010) e LAB_TOKEN_MARIO,
LAB_TOKEN_AGENTE, LAB_TOKEN_GIUDICE. --ruolo sceglie quale token usare ed è obbligatorio: il desk usa mario,
ricercatore, critico e coder usano agente, il judge usa giudice. Il server decide cosa ciascuno vede. Senza un
default, un agente che dimentica il ruolo riceve un errore invece della vista di Mario.

Comandi (al posto di `ricerca ...` e del vecchio `lab.py` di multicharts):
  stato [--idee] [--catena lavoro|registro|storico|prova|tutte] [--tutti]
                                                    le strategie (dalla SPEC in poi) e a che punto sono; con --idee
                                                    le idee, mai arrivate a una SPEC (ricerca status, lab.py stato);
                                                    lavoro (default) = registro + storico di lab.py
  cerca <parole...>                                 cosa c'è già nel Lab (lab.py cerca)
  idea <slug> --titolo T --porta user|researcher --orizzonte O --mercato M
       [--madre SLUG] [--catena registro|prova]     un'idea nasce, dentro il perimetro (ricerca idea)
  mostra <slug>                                     stato, versioni, cronologia di una strategia
  documento <slug> <tipo> <file|->                  carica ipotesi, critica, spec, dossier o nota (- = stdin)
  leggi <slug> <tipo> [--versione N] [--a FILE]     l'ultima versione (o la N) di un documento
  blocca <slug> [--versione N]                      pre-registra la SPEC (lab.py prereg + il commit)
  codice <slug> <linguaggio> <file> (--spec N | --ipotesi N) [--motore-da CHIAVE | --motore JSON]
                                                    carica EasyLanguage o Python; --motore-da prende i dati
                                                    del motore da backtest-engine/strategie/__init__.py
  esporta <slug> [--linguaggio easylanguage] [--versione N] [--a FILE]   il file per MultiCharts
  run <slug> <misura|meccanica|s1|is|oos|griglia|ritardo> [k=v ...] [--giorno AAAA-MM-GG] [--versione N] [--attendi]
                                                    ritardo (mario, giudice): l'IS con gli ingressi una barra dopo
  run-leggi <id> [--attendi]
  controllo <run_misura> [--anni 2021,2022] [--mesi 1,2] [--giorni lun,ven] [--uscita 0830-1000] [--date FILE]
                                                    (mario) il controllo negativo sui trade della misura: dentro il
                                                    filtro contro il resto; non lancia niente
  revisione <slug> [--togli]                        (mario, giudice) il pacchetto del revisore critico, in
                                                    .lab-revisione/<slug>: mai OOS né giudizi
  revisione-registra <slug> <file|-> --spec N --codice N [--el N] --errori N --obiezioni N
                                                    (--el: l'EasyLanguage letto; senza, niente report OOS di MC)
                                                    (mario) registra il testo del revisore: senza, l'OOS non si apre
  revisioni <slug>                                  (mario, giudice) le revisioni registrate
  deroga-troncamento <slug> <run_meccanica> --motivo TESTO
                                                    (mario, solo dopo il suo sì) la run vale con troncamento NON VERIFICABILE
  run-elenco <slug>                                 le run già fatte: id, tipo, versione di codice, periodo, trade
  costi [MERCATO...]                                costo a giro di 1 contratto intero e 1 micro, commissione più
                                                    slippage del perimetro in vigore (senza argomenti: le schede)
  report <slug> <s1|is|oos> <file.xlsx> --spec N    carica un report di MultiCharts (solo mario)
  giudica <slug> s1|is|oos <report_id> [--x10 ID] [--entrata HHMM-HHMM] [--max-giorno N] [--flat]
                                                    la costruzione: s1 la meccanica (passa / bug), is e oos validi
  book [PROP]                                       (solo mario) le prop con il loro book; con PROP il book con il t IS e OOS
  destinazione [live]                               (solo mario) ogni versione con il suo stato per il live: esclusa,
                                                    attiva, pronta, non entra, da riprovare, da provare (la prop non ne ha più)
  prova <slug> --live [--micro M]                   (solo mario) la prova d'ingresso live; per la prop non c'è più
  prove [--slug S] [--id N] [--live]                (solo mario) le prove d'ingresso; per la prop sono la storia
  escludi <slug> --nota TESTO [--riammetti] --live  (solo mario) esclude dal live (o di nuovo sì)
  conti [prop|live]                                 (solo mario) i conti: pass rate, soldi, dal vivo
  conto <id>                                        (solo mario) l'ultima versione, la storia e i file
  conto-file <id> <file>                            (solo mario) carica un file nel conto (dashboard, ordini, log...)
  sentinella                                        (solo mario) la sentinella: battito, dal vivo, avvisi
  verbale <giudizio_id> [--esito invalido|sospeso|bug] [--nota TESTO]   l'esito è quello dello script
  giudizi <slug>                                    i giudizi con i verdetti
  replica <giudizio_id> <report_mc_id>              il report MC che replica un giudizio del motore
  replica-python <slug>                             la replica sul python che c'è già (storico); gira il motore
  uccidi <slug> --passo critic|measure|user --motivo TESTO
  annota <slug|-> <testo>                           il diario (lab.py annota); - = log generale
  impostazione <tipo> [--versione N] [--chiave PROP]   perimetro, pipeline, verifica_prop, verifica_live, prop_eval,
                                                    prop_funded, commissioni_base, book (una catena per prop: --chiave)
  verifica                                          le catene di hash
  regole                                            le regole in vigore: versioni, costruzione, prove d'ingresso, prop
  simula --strat SLUG[:REPORT_ID][=0,1,2] ... [--micro 2/1/1,1/1/1] [--prop a,b] [--dal D] [--al D]
         [--sim N] [--funded [SEZIONE]] [--titolo T] [--attendi]
                                                    il simulatore delle prop (mario, giudice): pass rate iid e
                                                    contiguo, edge zero, giorni, $ per funded; con --funded l'EV
  simulazione <id> [--attendi]                      il risultato di una simulazione
  simulazioni                                       le ultime simulazioni

Lo storico (fase 8): le strategie di lab.py sono nella catena storico, in sola lettura, con i verdetti di
lab.py e i loro report (i numeri). Un nuovo tentativo su una di loro è un'idea nuova con --madre.

I numeri (mario e giudice): `stato` mostra quelli del report rappresentativo, IS e OOS come nell'elenco del Lab
Terminal (N, trade al giorno, PF, win rate, t); `mostra` quelli di ogni report.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import csv
import datetime as dt
import io
import json
import math
import os
import re
import shutil
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
RUOLI = ("mario", "agente", "giudice")
PASSI_IDEA = ("nata", "ipotesi", "critica", "misurata")   # mai arrivate a una SPEC: idee, non strategie


class Errore(Exception):
    pass


# ---------------------------------------------------------------- lo S1 nascosto

# Lo S1 gira sugli ultimi giorni, che sono OOS: con il ruolo mario il client non mostra netto, PF, t, win rate né i
# P&L dei trade. Solo a video: il Lab, i file e il ruolo giudice (che lo giudica) non cambiano.
S1_NUMERI = ("n", "trade_al_giorno", "dal", "al", "periodo_dal", "periodo_al", "report_id")
S1_NASCOSTO = "risultati dello S1 nascosti (gira su giorni che sono OOS)"


def _output_s1(testo: str) -> str:
    """Dell'output del giudizio restano i preliminari e i controlli della meccanica, senza MISURE e punti."""
    misure, stage = testo.find("\nMISURE"), testo.find("STAGE 1")
    if misure < 0 or stage < 0:
        return S1_NASCOSTO
    controlli = [re.sub(r"\s+punti:.*$", "", r) for r in testo[stage:].split("\n")
                 if "(uno stop o un target" not in r and "il valore e' lo stop" not in r]
    return testo[:misure] + f"\n\n{S1_NASCOSTO}\n\n" + "\n".join(controlli)


def _solo(d, chiavi):
    return {k: v for k, v in d.items() if k in chiavi} if isinstance(d, dict) else d


def senza_s1(d):
    """Una risposta del Lab senza i risultati dello S1: run (`tipo`), report, giudizi e repliche (`fase`), e i
    numeri per fase delle strategie (`numeri.s1`)."""
    if isinstance(d, list):
        return [senza_s1(x) for x in d]
    if not isinstance(d, dict):
        return d
    out = {k: senza_s1(v) for k, v in d.items()}
    if isinstance(out.get("numeri"), dict) and "s1" in out["numeri"]:
        out["numeri"] = out["numeri"] | {"s1": _solo(out["numeri"]["s1"], S1_NUMERI)}
    if out.get("tipo") == "s1" and out.get("metriche"):
        out["metriche"] = _solo(out["metriche"], ("trade",))
    if out.get("fase") != "s1":
        return out
    for k in ("netto", "quota", "scarto"):
        out.pop(k, None)
    if isinstance(out.get("trade"), list):
        del out["trade"]
    if "numeri" in out:                                   # la riga di un report, nel dettaglio della strategia
        out["numeri"] = _solo(out["numeri"], S1_NUMERI)
    if "metriche" in out:
        out["metriche"] = _solo(out["metriche"], ("n",))
    if out.get("output"):
        out["output"] = _output_s1(out["output"])
    if out.get("testo"):                                  # la replica: resta quanti trade coincidono e l'esito
        out["testo"] = "\n".join(r for r in out["testo"].split("\n") if "punti netti" not in r)
    if out.get("nota"):
        out["nota"] = "nota nascosta (può contenere risultati dello S1)"
    return out


# ---------------------------------------------------------------- HTTP

def _chiama(a, metodo: str, percorso: str, corpo=None, dati: bytes | None = None, grezzo: bool = False):
    url = os.environ.get("LAB_URL", "http://127.0.0.1:8010").rstrip("/") + "/api" + percorso
    tok = os.environ.get(f"LAB_TOKEN_{a.ruolo.upper()}")
    if not tok:
        raise Errore(f"manca LAB_TOKEN_{a.ruolo.upper()} nell'ambiente (il token del ruolo {a.ruolo})")
    h = {"Authorization": f"Bearer {tok}"}
    body = None
    if corpo is not None:
        body, h["Content-Type"] = json.dumps(corpo).encode(), "application/json"
    elif dati is not None:
        body, h["Content-Type"] = dati, "application/octet-stream"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, method=metodo, headers=h), timeout=600) as r:
            b = r.read()
            if grezzo:
                return b
            d = json.loads(b)
            return senza_s1(d) if a.ruolo == "mario" else d
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read()).get("detail")
        except ValueError:
            d = e.reason
        if isinstance(d, dict):
            dd = d.get("dettagli")
            d = "; ".join(f"{'.'.join(map(str, x.get('loc', [])))}: {x.get('msg')}" for x in dd) if isinstance(dd, list) else dd
        elif isinstance(d, list):
            d = "; ".join(f"{'.'.join(map(str, x.get('loc', [])))}: {x.get('msg')}" for x in d)
        raise Errore(f"{e.code}: {d}") from None
    except urllib.error.URLError as e:
        raise Errore(f"il Lab non risponde a {url}: {e.reason}") from None


get = lambda a, p: _chiama(a, "GET", p)
post = lambda a, p, c=None: _chiama(a, "POST", p, c if c is not None else {})
q = urllib.parse.quote


def _stampa(a, d, testo: str | None = None):
    print(json.dumps(d, ensure_ascii=False, indent=2, default=str) if a.json or testo is None else testo)


# ---------------------------------------------------------------- comandi

def _num(m, tr_g: bool = False) -> str:
    """N, (trade al giorno), PF, win rate, t: le colonne dell'elenco del Lab Terminal."""
    if not m or not m.get("n"):
        return "—"
    f = lambda x, d=2: "—" if x is None else f"{x:.{d}f}"
    return (f"{m['n']:>5}" + (f" {f(m['trade_al_giorno']):>5}" if tr_g else "") +
            f" {f(m['pf']):>5} {m['win']:>5.0%} {f(m.get('t')):>5}")


def _numeri_report(m) -> str:
    if not m or not m.get("n"):
        return "nessun trade"
    if "netto" not in m:                                   # lo S1 (senza_s1)
        return f"N {m['n']} · {m['dal']} → {m['al']} · {S1_NASCOSTO}"
    f = lambda x, d=2: "—" if x is None else f"{x:,.{d}f}"
    anni = " ".join(f"{a}:{v:+,.0f}" for a, v in m["anni"].items())
    return (f"N {m['n']} · {f(m['trade_al_giorno'])}/g · PF {f(m['pf'])} · WIN {m['win']:.1%} · R:R {f(m['rr'])} · "
            f"t {f(m['t'])} · netto ${f(m['netto'], 0)} · media ${f(m['media'])} · max DD ${f(m['max_dd'], 0)} · "
            f"giorno peggiore ${f(m['giorno_peggiore'], 0)} · {m['dal']} → {m['al']}\n        anni {anni}")


def c_stato(a):
    el = get(a, "/strategie")["strategie"]
    if a.catena == "lavoro":
        el = [s for s in el if s["catena"] in ("registro", "storico")]
    elif a.catena != "tutte":
        el = [s for s in el if s["catena"] == a.catena]
    el = [s for s in el if (s["passo"] in PASSI_IDEA) == a.idee]
    if not a.tutti:
        el = [s for s in el if not s.get("uccisa")]
    righe = []
    if not a.idee and any(s.get("numeri") for s in el):
        righe.append(f"{'':32} {'':14} {'':4} {'IS: N  tr/g    PF   WIN     t':31} OOS: N    PF   WIN     t")
    for s in sorted(el, key=lambda x: x["nata_il"]):
        v = " ".join(f"{f}:{e}" for f, e in s.get("verdetti", {}).items())
        extra = f" cimitero({s['cimitero']})" if s.get("cimitero") else f" UCCISA({s['uccisa']['passo']})" if s.get("uccisa") else ""
        extra += f" FERMA({','.join(s['ferma'])})" if s.get("ferma") else ""
        extra += " [storico lab.py]" if s.get("storico") else ""
        num = s.get("numeri") or {}
        if num and not a.idee:
            v = f"{_num(num.get('is'), True):31} {_num(num.get('oos'))}  {v}"
        righe.append(f"{s['slug']:32} {s['passo']:14} {s.get('mercato') or '':4} {v}{extra}")
    cosa = "idea" if a.idee else "strategia"
    _stampa(a, el, "\n".join(righe) or f"nessuna {cosa} (--tutti mostra anche le uccise"
            + (", --idee le idee mai arrivate a una SPEC)" if not a.idee else ")"))


def c_tetto(a):
    d = get(a, "/tetto?catena=" + q(a.catena))
    _stampa(a, d, f"tetto {d['mese']} ({d['catena']}, perimetro v{d['perimetro_versione']}): {d['liberi']} posti "
                  f"liberi su {d['massimo']}; già misurate: {', '.join(d['misurate']) or 'nessuna'}")


def c_cerca(a):
    r = get(a, "/cerca?q=" + q(" ".join(a.parole)))["risultati"]
    _stampa(a, r, "\n".join(f"{x['slug']} [{x['passo']}{', uccisa' if x.get('uccisa') else ''}{', storico lab.py' if x['catena'] == 'storico' else ''}] "
                            f"in {', '.join(x['trovato_in'])}: …{x['estratto']}…"
                            for x in r) or "niente nel Lab")


def c_idea(a):
    r = post(a, "/strategie", {"slug": a.slug, "titolo": a.titolo, "porta": a.porta, "orizzonte": a.orizzonte,
                               "mercato": a.mercato, "madre": a.madre, "catena": a.catena})
    _stampa(a, r, f"idea {r['slug']} registrata ({r['porta']}, {r['orizzonte']}, {r['mercato']}, "
                  f"catena {r['catena']}, perimetro v{r['perimetro_versione']})")


def c_mostra(a):
    d = get(a, f"/strategie/{q(a.slug)}")
    doc = ", ".join(f"{t} v{v[-1]['versione']}" for t, v in d["documenti"].items())
    cod = ", ".join(f"{l} v{v[-1]['versione']} ({v[-1]['doc_tipo']} v{v[-1]['doc_versione']})" for l, v in d["codice"].items())
    rapp = {x.get("report_id") for x in (d.get("numeri") or {}).values()}
    rep = "".join(f"\n    #{x['id']} {x['fase']} {x['fonte']} {x['nome_file']}{' ← rappresentativo' if x['id'] in rapp else ''}"
                  f"\n        {_numeri_report(x.get('numeri'))}" for x in d["report"] or [])
    v = d.get("versione") or {}
    t = [f"{d['slug']}: {d['titolo']}" + (f" (versione {v['nome']} di {v['strategia']})" if v else ""),
         f"  passo {d['passo']}" + (f", UCCISA al passo {d['uccisa']['passo']} ({d['uccisa']['da']})" if d.get("uccisa") else "")
         + f", verdetti {d['verdetti']}",
         f"  documenti: {doc or '—'}", f"  codice: {cod or '—'}"]
    if d.get("storico"):
        st = d["storico"]
        stadi = " ".join(f"{k}={e}" for k, e in st["stadi"].items())
        t.insert(1, f"  STORICO di lab.py ({st['nome']!r}, {st['origine']['file']} @ "
                    f"{(st['origine'].get('commit') or {}).get('ultimo', '?')}): stadi {stadi}. Sola lettura: "
                    "i verdetti sono di lab.py; un nuovo tentativo è un'idea nuova con --madre")
    if d["report"] is not None:
        t.append(f"  report: {rep or '—'}")
    misura = next((e for e in reversed(d["cronologia"]) if e["kind"] == "measure"), None)
    if misura and ("sopra_per" in misura or "sotto_soglia" in misura):
        t.append(f"  misura del {misura['ts'][:10]}:")
        t += ["  " + x for x in _soglie_righe(misura)]
    t.append("  cronologia:")
    for e in d["cronologia"][-15:]:
        info = {k: v for k, v in e.items() if k not in ("seq", "ts", "kind", "catena", "idea", "hash", "prev", "importato", "nel_mese")}
        t.append(f"    {e['ts'][:16]} {e['kind']:12} {json.dumps(info, ensure_ascii=False)[:150]}")
    _stampa(a, d, "\n".join(t))


def c_documento(a):
    testo = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf8")
    r = post(a, f"/strategie/{q(a.slug)}/documenti/{a.tipo}", {"testo": testo})
    _stampa(a, r, f"{a.slug}: {a.tipo} v{r['versione']} caricata (sha {r['sha256'][:12]})")


def c_leggi(a):
    r = get(a, f"/strategie/{q(a.slug)}/documenti/{a.tipo}" + (f"?versione={a.versione}" if a.versione else ""))
    if a.a:
        Path(a.a).write_text(r["testo"], encoding="utf8")
        print(f"{a.slug}: {a.tipo} v{r['versione']} scritta in {a.a}")
    else:
        _stampa(a, r, r["testo"])


def c_blocca(a):
    v = a.versione or get(a, f"/strategie/{q(a.slug)}/documenti/spec")["versione"]
    r = post(a, f"/strategie/{q(a.slug)}/spec/{v}/blocca")
    p = r["preregistrazione"]
    t = [f"{a.slug}: SPEC v{v} bloccata il {r['bloccata_il']} (pre-registrata)",
         f"  famiglia {', '.join(p['famiglia'])}: varianti IS già girate {p['varianti_is_famiglia']}, con questa {p['k']}"]
    t += [f"  ATTENZIONE: {x}" for x in p["avvisi"]]
    _stampa(a, r, "\n".join(t))


def motore_da_registro(chiave: str) -> tuple[dict, Path]:
    """I dati del motore di una strategia da backtest-engine/strategie/__init__.py, letti senza importarlo."""
    init = ENGINE / "strategie" / "__init__.py"
    albero = ast.parse(init.read_text(encoding="utf8"))
    moduli = {n.names[0].asname or n.names[0].name: n.module for n in albero.body
              if isinstance(n, ast.ImportFrom) and n.level == 1}
    for n in albero.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "STRATEGIE" for t in n.targets):
            for k, v in zip(n.value.keys, n.value.values):
                if ast.literal_eval(k) != chiave:
                    continue
                m = {}
                for kw in v.keywords:
                    if kw.arg == "classe":
                        m["classe"] = kw.value.id
                    else:
                        m[kw.arg] = ast.literal_eval(kw.value)
                m["tf"] = list(m["tf"])
                return m, ENGINE / "strategie" / f"{moduli[m['classe']]}.py"
    raise Errore(f"{chiave!r} non è in backtest-engine/strategie/__init__.py")


def c_codice(a):
    motore = json.loads(a.motore) if a.motore else None
    if a.motore_da:
        motore, _ = motore_da_registro(a.motore_da)
    r = post(a, f"/strategie/{q(a.slug)}/codice/{a.linguaggio}", {
        "testo": Path(a.file).read_text(encoding="utf8"), "nome_file": Path(a.file).name,
        "spec_versione": a.spec, "ipotesi_versione": a.ipotesi, "motore": motore})
    _stampa(a, r, f"{a.slug}: {a.linguaggio} v{r['versione']} caricato, legato a {r['doc_tipo']} v{r['doc_versione']} "
                  f"(sha {r['sha256'][:12]})")


def c_esporta(a):
    v = a.versione or get(a, f"/strategie/{q(a.slug)}/codice/{a.linguaggio}")["versione"]
    b = _chiama(a, "GET", f"/strategie/{q(a.slug)}/codice/{a.linguaggio}/esporta?versione={v}", grezzo=True)
    if a.a:
        Path(a.a).write_bytes(b)
        print(f"{a.slug}: {a.linguaggio} v{v} in {a.a}")
    else:
        sys.stdout.write(b.decode("utf8"))


def _attendi(a, r):
    while r["stato"] in ("in coda", "in corso"):
        time.sleep(3)
        r = get(a, f"/run/{r['id']}")
    return r


def _troncamento_testo(t):
    """L'esito del test di troncamento (troncamento.riga, qui senza importare il motore: il client è solo stdlib)."""
    if not t:
        return "troncamento non fatto"
    s = f"troncamento: {t['esito'].upper()} · {t['tagli']} tagli"
    if t.get("date_tagli"):
        s += f" ({', '.join(t['date_tagli'])})"
    s += f" · decisioni che non coincidono: {t['non_coincidono']}"
    for k, prima in (("prima_differenza", "la prima il "), ("motivo", "")):
        if t.get(k):
            s += f" · {prima}{t[k]}"
    return s


RITARDO_ASSENTE = "ritardo di una barra: questo Lab non ha ancora il controllo (va ricostruito il container)"


def _ritardo_righe(m):
    """Il risultato del ritardo di una barra, in righe. Le stesse in `run`, `run-leggi` e `robustezza`."""
    if m.get("esito") != "misurato":
        return [f"  non verificabile: {m.get('motivo')}"]
    f = lambda x, d=2: "—" if x is None else f"{x:.{d}f}"
    a, b, i = m["normale"], m["ritardato"], m["ingressi"]
    resta = ("il netto normale non è positivo: nessun vantaggio da confrontare" if m.get("resta_pct") is None
             else f"resta il {f(m['resta_pct'], 0)}% del netto")
    return [f"  {'':14}{'trade':>8}{'netto $':>12}{'PF':>8}{'media $':>10}",
            f"  {'normale':14}{a['trade']:>8}{f(a['netto'], 0):>12}{f(a['pf']):>8}{f(a['media']):>10}",
            f"  {'una barra dopo':14}{b['trade']:>8}{f(b['netto'], 0):>12}{f(b['pf']):>8}{f(b['media']):>10}",
            f"  {resta} · ingressi rinviati {i['rinviati']}: eseguiti {i['eseguiti']}, non più al prezzo la barra dopo "
            f"{i['prezzo']} (l'ordine può scattare ancora), persi a sessione finita {i['sessione']}, per uscita già "
            f"chiesta {i['segnale']}"]


MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre")


def _soglie_righe(x):
    """«sopra i minimi» con accanto quanti tentativi nello stesso mese (x: la voce measure, o `misura` di una run).
    Un Lab non ancora ricostruito non manda il conto."""
    sopra = x.get("sopra_per")
    if sopra is None and x.get("sotto_soglia") is None:
        return []
    ok = bool(sopra) if sopra is not None else not x["sotto_soglia"]
    t = [(f"  sopra i minimi di: {', '.join(sopra)}" if sopra else "  sopra soglia") if ok
         else "  sotto i minimi: " + "; ".join(x.get("sotto_soglia") or [])]
    n = x.get("nel_mese")
    if n:
        anno, mese = n["mese"].split("-")
        t.append(f"  a {MESI[int(mese) - 1]} {anno}: idee misurate {n['provate']}, sopra i minimi {n['passate']} "
                 "(con tanti tentativi qualcuna passa per caso; solo informazione)")
    return t


def _run_testo(r):
    t = [f"run {r['id']} {r['tipo']} di {r['slug']}: {r['stato']}" + (f" ({r['dal']} -> {r['al']})" if r.get("dal") else "")]
    if r.get("errore"):
        t.append("  errore: " + r["errore"].splitlines()[0])
    m = r.get("metriche") or {}
    if r.get("tipo") == "griglia" and "punti" in m:          # la griglia: i punti si leggono con `robustezza`
        m = {k: v for k, v in m.items() if k != "punti"} | {"punti_n": len(m["punti"])}
    if r.get("tipo") == "ritardo" and m.get("esito"):
        t += _ritardo_righe(m)
        m = {}
    for k, v in m.items():
        if k == "troncamento":
            continue
        t.append(f"  {k:30} {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}")
    if r.get("tipo") == "s1" and m and "netto" not in m:
        t.append("  " + S1_NASCOSTO)
    if r.get("tipo") == "meccanica" and r.get("stato") == "fatta" and "giorno" not in m:
        t.append("  " + _troncamento_testo(m.get("troncamento")))
    t += _soglie_righe(r.get("misura") or {})
    if r.get("report_ids"):
        t.append(f"  report: {', '.join('#' + str(x) for x in r['report_ids'])}")
    return "\n".join(t)


def c_run(a):
    par = {}
    for x in a.parametri:
        k, v = x.split("=", 1)
        par[k] = (v.lower() == "true") if v.lower() in ("true", "false") else (int(v) if v.lstrip("-").isdigit() else float(v))
    try:
        r = post(a, f"/strategie/{q(a.slug)}/run", {"tipo": a.tipo, "parametri": par, "codice_versione": a.versione,
                                                    "giorno": a.giorno})
    except Errore as e:                           # un Lab non ancora ricostruito non conosce il tipo: si va avanti
        if a.tipo == "ritardo" and "il tipo è uno di" in str(e):
            return _stampa(a, {"disponibile": False}, RITARDO_ASSENTE)
        raise
    if a.attendi:
        r = _attendi(a, r)
    _stampa(a, r, _run_testo(r))


SENZA_CANCELLI = "questo Lab non ha ancora {} (va ricostruito il container): annota e prosegui come prima"


def _nuovo_o_assente(a, percorso: str, corpo: dict, cosa: str):
    """Un Lab non ancora ricostruito non ha la rotta: lo dice FastAPI con «Not Found», diverso da «nessuna
    strategia». Ritorna None dopo averlo stampato."""
    try:
        return post(a, percorso, corpo)
    except Errore as e:
        if str(e) != "404: Not Found":
            raise
        _stampa(a, {"disponibile": False}, SENZA_CANCELLI.format(cosa))


def c_deroga(a):
    r = _nuovo_o_assente(a, f"/strategie/{q(a.slug)}/deroghe-troncamento", {"run_id": a.run, "motivo": a.motivo},
                         "la deroga al troncamento")
    if r:
        _stampa(a, r, f"{a.slug}: deroga #{r['id']} sul codice python v{r['codice_versione']} (meccanica run "
                      f"{r['run_id']}), nella catena")


def c_revisione_registra(a):
    testo = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf8")
    r = _nuovo_o_assente(a, f"/strategie/{q(a.slug)}/revisioni",
                         {"spec_versione": a.spec, "codice_versione": a.codice, "el_versione": a.el,
                          "errori_aperti": a.errori, "obiezioni": a.obiezioni, "testo": testo},
                         "il registro delle revisioni")
    if r:
        _stampa(a, r, f"{a.slug}: revisione #{r['id']} registrata · {_revisione_riga(r)}")


def _revisione_riga(r):
    letto = " · ".join(f"{n} v{r[k]}" for n, k in (("python", "codice_versione"), ("EasyLanguage", "el_versione"),
                                                   ("SPEC", "spec_versione")) if r[k])
    return f"{letto} · errori aperti {r['errori_aperti']} · obiezioni {r['obiezioni']}"


def c_revisioni(a):
    r = get(a, f"/strategie/{q(a.slug)}/revisioni")["revisioni"]
    _stampa(a, r, "\n\n".join(f"#{x['id']} {x['creata_il'][:16]} {x['autore']}: {_revisione_riga(x)}\n{x['testo'].rstrip()}"
                              for x in r) or f"{a.slug}: nessuna revisione registrata")


def c_run_elenco(a):
    """Le run già chieste su una strategia: chi viene dopo legge queste invece di rilanciarle."""
    d = get(a, f"/strategie/{q(a.slug)}")
    py = d["codice"].get("python")
    el = get(a, f"/strategie/{q(a.slug)}/run")["run"]
    righe = [f"{a.slug}: codice python in vigore {'v' + str(py[-1]['versione']) if py else '—'}"]
    for r in el:
        par = dict(r.get("parametri") or {})
        giorno = par.pop("__giorno__", None)
        n = (r.get("metriche") or {}).get("trade")
        x = [f"run {r['id']:<5} {r['tipo']:9} codice v{r['codice_versione']} · {r['autore']:8} {r['stato']}"]
        if r.get("dal"):
            x.append(f"{r['dal']} -> {r['al']}")
        if giorno:
            x.append(f"solo il giorno {giorno}")
        elif isinstance(n, int):
            x.append(f"trade {n}")
        if par:
            x.append(f"parametri {json.dumps(par)}")
        righe.append(" · ".join(x))
    _stampa(a, el, "\n".join(righe if el else righe + ["nessuna run"]))


def _costi_mercato(sim: str, perimetro: dict, base: dict | None) -> dict:
    """I costi a giro (entrata e uscita) di 1 contratto intero e 1 micro di un mercato. Quello che manca resta None:
    non si ricava dall'altro contratto né da un altro mercato."""
    import asset
    from lab import slippage
    s = asset.SCHEDE.get(sim)
    if s is None:
        return {"mercato": sim, "intero": None, "micro": None, "nome_micro": None}
    per_mercato = (perimetro.get("mercati") or {}).get(sim) or {}
    ticks = per_mercato.get("slippage_tick_per_lato")
    if ticks is None:                                    # come Perimetro.slippage: 0 tick è un valore
        ticks = perimetro["costi"]["slippage_tick_per_lato"]
    slip = None if s["tick"] is None else slippage.per_trade(ticks, s["tick"], s["punto"])
    out = {"mercato": sim, "tick_per_lato": ticks, "intero": None, "micro": None, "nome_micro": s["micro"]}
    if s["comm_pct"]:                                    # in percentuale: in dollari dipende dal prezzo
        out["intero"] = {"commissione_pct": 2 * s["comm_pct"], "slippage": slip}
        return out
    if s["comm_lato"] is not None and slip is not None:
        comm = 2 * s["comm_lato"]
        out["intero"] = {"commissione": comm, "slippage": slip, "totale": comm + slip}
    tick_usd = slippage.TICK_MICRO_USD.get(s["micro"])
    if base is not None and tick_usd is not None:
        try:
            comm, avviso = slippage.micro_del_programma(base, sim)
        except KeyError:
            comm, avviso = None, None
        if comm is not None and not avviso:              # l'avviso è il ripiego sul costo di MNQ: qui non vale
            out["micro"] = {"commissione": comm, "slippage": 2 * ticks * tick_usd,
                            "totale": comm + 2 * ticks * tick_usd}
    return out


def c_costi(a):
    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))
    import asset
    per = get(a, "/impostazioni/perimetro")
    try:
        base = get(a, "/impostazioni/commissioni_base")
    except Errore as e:
        if not str(e).startswith("404"):
            raise
        base = None
    mercati = [m.upper() for m in a.mercati] or list(asset.SCHEDE)
    el = [_costi_mercato(m, per["corpo"], base and base["corpo"]) for m in mercati]

    def voce(c):
        if c is None:
            return "non disponibile"
        return f"${c['totale']:.2f} (commissione ${c['commissione']:.2f} + slippage ${c['slippage']:.2f})"

    righe = [f"costi a giro (entrata e uscita) di 1 contratto: commissione vera più slippage del perimetro "
             f"v{per['versione']}; commissione dei micro: "
             + (f"commissioni_base v{base['versione']}" if base else "commissioni_base non disponibile")]
    for c in el:
        i = c["intero"]
        if i and "commissione_pct" in i:
            slip = "non disponibile" if i["slippage"] is None else f"${i['slippage']:.2f}"
            righe.append(f"{c['mercato']:8} commissione {i['commissione_pct']:g}% del controvalore + slippage {slip} "
                         f"per 1 unità ({c['tick_per_lato']:g} tick per lato) · micro Lucid: non c'è · funding escluso")
            continue
        micro = f"micro {c['nome_micro']}" if c["nome_micro"] else "micro"
        righe.append(f"{c['mercato']:8} intero {voce(i)} · {micro} {voce(c['micro'])}")
    _stampa(a, {"perimetro_versione": per["versione"],
                "commissioni_base_versione": base and base["versione"], "costi": el}, "\n".join(righe))


def c_robustezza(a):
    """I controlli della fase 6 (solo l'IS, informativi): 1-6 dai trade dell'IS, 7-11 dall'ultima griglia."""
    r = get(a, f"/strategie/{q(a.slug)}/robustezza")
    f = lambda x, d=2: "—" if x is None else f"{x:.{d}f}"
    e = r.get("esiti") or {}
    g = r.get("griglia") or {}
    eg = g.get("esiti_griglia") or {}
    es = lambda d, k: "" if k not in d or d[k] is None else ("  passa" if d[k] else "  NON PASSA")
    t = [f"robustezza di {r['slug']}: IS {r['nome_file']} ({r['dal']} -> {r['al']}, {r['trade']} trade), "
         f"costo {f(r['costo_per_trade'])} $ a trade · informativa, non ferma la prova d'ingresso",
         f"  1 costi x2            netto {f(r['costi_x2']['netto'], 0)} $  t {f(r['costi_x2']['t'])}{es(e, 'costi_x2')}",
         f"  2 costi x4            netto {f(r['costi_x4']['netto'], 0)} $  t {f(r['costi_x4']['t'])}{es(e, 'costi_x4')}",
         f"  3 senza i 5 migliori  PF {f(r['senza_migliori']['pf'])}{es(e, 'senza_migliori')}",
         f"  4 permutazione segno  p {f(r['permutazione']['p'], 4)}{es(e, 'permutazione')}",
         f"  5 anni dell'IS        " + ", ".join(f"{x['anno']} {f(x['netto'], 0)}" for x in r["anni"]) + es(e, "anni"),
         f"  6 DSR                 {f(r['dsr']['dsr'], 3)} (prove {r['dsr']['prove']}){es(e, 'dsr')}"]
    if g:
        wf = g.get("wf") or {}
        t += [f"  griglia: run {g['run_id']}, {g['punti']} punti, codice v{g['codice_versione']} SPEC v{g.get('spec_versione')}",
              f"  7 vicini              {f((g['vicini']['quota'] or 0) * 100, 0)}% di {g['vicini']['n']} in guadagno{es(eg, 'vicini')}",
              f"  8 griglia in guadagno {f(g['quota_in_guadagno'] * 100, 0)}%{es(eg, 'griglia')}",
              f"  9 walk-forward        {f((wf.get('quota_anni') or 0) * 100, 0)}% degli anni{es(eg, 'wf')}",
              f" 10 in fila (pseudo-OOS) netto {f(wf.get('netto'), 0)} $  t {f(wf.get('t'))}{es(eg, 'wf_fila')}",
              f" 11 PBO                 {f(g.get('pbo'))}{es(eg, 'pbo')}"]
    else:
        t.append("  7-11: nessuna griglia (serve il blocco griglia nella SPEC e `run <slug> griglia`)")
    if "ritardo" not in r:
        t.append("  " + RITARDO_ASSENTE)
    elif r["ritardo"] is None:
        t.append("  ritardo di una barra: nessuna run sul codice in vigore (`run <slug> ritardo`)")
    else:
        x = r["ritardo"]
        t += [f"  ritardo di una barra (informativo, fuori dal conto): run {x['run_id']}, codice v{x['codice_versione']}"]
        t += _ritardo_righe(x)
    t.append(f"  {r['passati']} su {r['controlli']} passati" if r.get("esiti") else "  nessun esito: le soglie non sono nel perimetro")
    _stampa(a, r, "\n".join(t))


# Il pacchetto del revisore critico (/lab, prima dell'OOS): un elenco CHIUSO di cose, scritte fuori dal repo. Niente
# OOS, giudizi, verbali, cronologia o diario: il revisore legge solo questa cartella e il motore. Sta dentro la radice
# del progetto (fuori dai repo) perché l'agente possa leggerla senza permessi in più; porta numeri, quindi il desk la
# cancella quando ha riaperto le prove, prima di chiamare il coder o il judge.
REVISIONE_DIR = ENGINE.parent / ".lab-revisione"


def _catturato(fn, a) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn(a)
    return out.getvalue()


def _impostazione(a, tipo):
    return get(a, f"/impostazioni/{tipo}")["corpo"]


def c_revisione(a):
    if not re.fullmatch(r"[a-z0-9_]+", a.slug):
        raise Errore(f"slug non valido: {a.slug!r}")
    cart = REVISIONE_DIR / a.slug
    shutil.rmtree(cart, ignore_errors=True)
    if a.togli:
        return print(f"{a.slug}: pacchetto di revisione cancellato")
    d = get(a, f"/strategie/{q(a.slug)}")
    if not d["codice"].get("python"):
        raise Errore(f"{a.slug}: non c'è codice python")
    py = get(a, f"/strategie/{q(a.slug)}/codice/python")
    if py["doc_tipo"] != "spec":
        raise Errore(f"{a.slug}: il codice python in vigore è legato all'ipotesi, non a una SPEC")
    spec = get(a, f"/strategie/{q(a.slug)}/documenti/spec?versione={py['doc_versione']}")
    file = {"SPEC.md": spec["testo"], "codice_python.py": py["testo"],
            "motore.json": json.dumps(py["motore"], ensure_ascii=False, indent=2)}
    if d["codice"].get("easylanguage"):
        file["codice_easylanguage.txt"] = get(a, f"/strategie/{q(a.slug)}/codice/easylanguage")["testo"]

    runs = get(a, f"/strategie/{q(a.slug)}/run")["run"]
    fatte = [r for r in runs if r["stato"] == "fatta" and r["codice_versione"] == py["versione"]]
    for tipo in ("meccanica", "is", "ritardo"):
        x = [r for r in fatte if r["tipo"] == tipo and "giorno" not in (r.get("metriche") or {})]
        file[f"run_{tipo}.txt"] = _run_testo(x[-1]) if x else f"nessuna run {tipo} sul codice in vigore"

    try:
        rob = get(a, f"/strategie/{q(a.slug)}/robustezza")
        file["robustezza_e_ritardo.txt"] = _catturato(c_robustezza, a)
    except Errore as e:                           # senza un IS di riferimento: lo dice, il resto c'è
        rob = {}
        file["robustezza_e_ritardo.txt"] = f"robustezza e ritardo non disponibili: {e}\n"
    # l'IS: il report dell'ultima run `is` del codice in vigore, altrimenti quello della robustezza
    dal_codice = [i for r in fatte if r["tipo"] == "is" for i in (r.get("report_ids") or [])]
    rid = dal_codice[-1] if dal_codice else rob.get("report_id")
    if rid is None:
        raise Errore(f"{a.slug}: nessun report IS: la revisione viene dopo l'IS")
    rep = get(a, f"/report/{rid}")
    oos_dal = _impostazione(a, "pipeline")["finestre"]["oos_dal"]
    if rep["fase"] != "is" or any(t["t_in"] >= oos_dal or (t["t_out"] or "") >= oos_dal for t in rep["trade"]):
        raise Errore(f"il report #{rid} non è solo in-sample: pacchetto non scritto")
    numeri = next((x.get("numeri") for x in d["report"] or [] if x["id"] == rid), None)
    avvisi = []
    if not dal_codice:
        avvisi.append("ATTENZIONE: nessuna run `is` sul codice in vigore: il report IS può essere di un altro codice")
    if rob and rid != rob["report_id"]:
        avvisi.append(f"ATTENZIONE: la robustezza è calcolata su un altro report IS (#{rob['report_id']})")
    file["is_report.txt"] = "\n".join(avvisi + [
        f"report #{rid} · {rep['fonte']} · {rep['nome_file']} · SPEC v{rep['spec_versione']} · caricato il "
        f"{rep['caricato_il'][:16]} · codice python v{py['versione']} caricato il {py['creato_il'][:16]}",
        _numeri_report(numeri), "", "impostazioni del report:",
        json.dumps(rep["settings"], ensure_ascii=False, indent=2)]) + "\n"
    col = ["n", "lato", "qta", "t_in", "p_in", "segnale_in", "t_out", "p_out", "segnale_out", "profitto"]
    righe = io.StringIO()
    w = csv.writer(righe, lineterminator="\n")
    w.writerow(col)
    w.writerows([t[k] for k in col] for t in rep["trade"])
    file["is_trade.csv"] = righe.getvalue()
    costi = argparse.Namespace(**vars(a) | {"mercati": [py["motore"]["simbolo"]]})
    file["costi_e_finestre.txt"] = _catturato(c_costi, costi) + f"finestre: {json.dumps(_impostazione(a, 'pipeline')['finestre'])}\n"

    cart.mkdir(parents=True, mode=0o700)
    for nome, testo in file.items():
        (cart / nome).write_text(testo, encoding="utf8")
    _stampa(a, {"cartella": str(cart), "file": sorted(file)},
            f"{a.slug}: pacchetto di revisione in {cart} ({', '.join(sorted(file))}). Senza OOS e senza giudizi. "
            f"Dopo la revisione: `revisione {a.slug} --togli`, poi `revisione-registra {a.slug} - --codice "
            f"{py['versione']} --spec {py['doc_versione']}"
            + (f" --el {d['codice']['easylanguage'][-1]['versione']}" if d["codice"].get("easylanguage") else "")
            + " --errori <n> --obiezioni <m>` con il testo del revisore")


GIORNI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]


def _filtro_controllo(a):
    """La funzione «questo trade è nel controllo?» da data e ora di USCITA: è tutto quello che la curva della misura
    porta. Più filtri insieme si sommano in «e»."""
    prove = []
    try:
        if a.anni:
            anni = {int(x) for x in a.anni.split(",")}
            prove.append(lambda t: t.year in anni)
        if a.mesi:
            mesi = {int(x) for x in a.mesi.split(",")}
            prove.append(lambda t: t.month in mesi)
        if a.giorni:
            giorni = {GIORNI.index(x) for x in a.giorni.split(",")}
            prove.append(lambda t: t.weekday() in giorni)
        if a.uscita:
            da, fino = (int(x) for x in a.uscita.split("-"))
            prove.append(lambda t: da <= t.hour * 100 + t.minute <= fino)
        if a.date:
            date = {dt.date.fromisoformat(x.strip()) for x in Path(a.date).read_text().split() if x.strip()}
            prove.append(lambda t: t.date() in date)
    except (ValueError, OSError) as e:
        raise Errore(f"filtro non valido: {e}") from None
    if not prove:
        raise Errore("serve il filtro dichiarato nell'ipotesi: --anni, --mesi, --giorni, --uscita o --date")
    return lambda t: all(p(t) for p in prove)


def c_controllo(a):
    """Il controllo negativo di /ricerca sui trade della misura già fatta: dentro il controllo contro il resto.
    Non lancia niente, quindi non è uno sguardo nuovo."""
    dentro_f = _filtro_controllo(a)
    r = get(a, f"/run/{a.id}")
    curva = (r.get("metriche") or {}).get("curva")
    if r["tipo"] != "misura" or not curva:
        raise Errore(f"run {a.id}: serve una run `misura` fatta, letta con un ruolo che vede i numeri")

    def riga(d):
        n = len(d)
        media = sum(d) / n if n else None
        t = media / statistics.stdev(d) * math.sqrt(n) if n > 1 and statistics.stdev(d) > 0 else None
        return {"trade": n, "netto": round(sum(d), 2), "media": None if media is None else round(media, 2),
                "t": None if t is None else round(t, 2)}

    gruppi = {"controllo": [], "resto": []}
    for quando, v in curva:
        gruppi["controllo" if dentro_f(dt.datetime.fromisoformat(quando)) else "resto"].append(v)
    out = {"run": a.id, "slug": r["slug"]} | {k: riga(v) for k, v in gruppi.items()}
    f = lambda x, d=2: "—" if x is None else f"{x:.{d}f}"
    _stampa(a, out, "\n".join(
        [f"controllo negativo su {r['slug']}, misura run {a.id} (per data e ora di uscita)",
         f"  {'':12}{'trade':>7}{'netto $':>12}{'media $':>10}{'t':>8}"]
        + [f"  {k:12}{out[k]['trade']:>7}{f(out[k]['netto'], 0):>12}{f(out[k]['media']):>10}{f(out[k]['t']):>8}"
           for k in gruppi]))


def c_run_leggi(a):
    r = get(a, f"/run/{a.id}")
    if a.attendi:
        r = _attendi(a, r)
    _stampa(a, r, _run_testo(r))


def c_report(a):
    r = _chiama(a, "POST", f"/strategie/{q(a.slug)}/report?fase={a.fase}&spec_versione={a.spec}&nome_file={q(Path(a.file).name)}",
                dati=Path(a.file).read_bytes())
    _stampa(a, r, f"{a.slug}: report #{r['id']} {r['fase']} ({r['fonte']}), {r['n_trade']} trade, SPEC v{r['spec_versione']}")


def _giudizio_testo(g):
    t = [g.get("output", "").rstrip()] if g.get("output") else []
    t += [f"AVVISO: {x}" for x in g.get("avvisi", [])]
    t += [f"DA CONFERMARE: {p[1]}" for p in g.get("prelim", []) if p[0] == "?"]
    t += [f"PRELIMINARE NO: {p[1]}" for p in g.get("prelim", []) if p[0] == "NO"]
    t.append(f"GIUDIZIO {g['id']} ({g['fase']}): esito dello script {g.get('esito_script')}"
             + "".join(f" · verdetto {v['esito']}" for v in g.get("verdetti", [])))
    return "\n".join(t)


def c_giudica(a):
    corpo = {"fase": a.fase, "report_id": a.report_id, "report_x10_id": a.x10, "entrata": a.entrata,
             "max_giorno": a.max_giorno, "flat": a.flat}
    g = post(a, f"/strategie/{q(a.slug)}/giudizi", corpo)
    _stampa(a, g, _giudizio_testo(g) + f"\nOra: verbale {g['id']} [--esito invalido|sospeso|bug] --nota \"...\"")


def c_verbale(a):
    g = post(a, f"/giudizi/{a.id}/verbale", {"esito": a.esito, "nota": a.nota})
    v = g["verdetti"][-1]
    _stampa(a, g, f"verbale del giudizio {a.id} ({g['fase']}): {v['esito']}")


def c_giudizi(a):
    gg = get(a, f"/strategie/{q(a.slug)}/giudizi")["giudizi"]
    _stampa(a, gg, "\n".join(f"#{g['id']} {g['fase']:4} script {g.get('esito_script', '—')}"
                             + "".join(f" · {v['esito']}" for v in g["verdetti"]) for g in gg) or "nessun giudizio")


def c_replica(a):
    r = post(a, f"/giudizi/{a.id}/replica", {"report_mc_id": a.report_mc_id})
    _stampa(a, r, r["testo"])


def c_replica_python(a):
    r = post(a, f"/strategie/{q(a.slug)}/replica-python", {})
    righe = [f"{a.slug}: replica del python v{r['versione']} registrata: {r['esito'].upper()}"]
    righe += [f"  {x['fase'].upper()} {x['nome_file']}: {100 * x['quota']:.1f}% dei trade di MC "
              f"({x['in_comune']}/{x['trade_mc']}, il motore ne fa {x['trade_motore']}), scarto "
              + (f"{100 * x['scarto']:+.2f}%" if x["scarto"] is not None else "non calcolabile")
              + ("" if x["ok"] else "  NON OK") for x in r["report"]]
    _stampa(a, r, "\n".join(righe))


def c_uccidi(a):
    r = post(a, f"/strategie/{q(a.slug)}/uccidi", {"passo": a.passo, "motivo": a.motivo})
    _stampa(a, r, f"{a.slug}: chiusa al passo {r['uccisa']['passo']}")


def c_regole(a):
    r = get(a, "/regole")
    _stampa(a, r, r["testo"])


def _tab_simulazione(d) -> str:
    t = [f"SIMULAZIONE #{d['id']} {d['titolo']} · {d['stato']}"
         + (f" · {d['durata_s']:.0f} s" if d.get("durata_s") else "")]
    ric = d["richiesta"]
    aff = d.get("affidabilita") or {}                      # un Lab non ancora ricostruito non la manda
    per = {x["nome"]: x for x in aff.get("strategie", [])}
    for p in ric["strategie"]:
        x = per.get(p["nome"]) or {}
        t.append(f"  {p['nome']}: {p['nome_file']} ({p['fase']})"
                 + (f" · periodo {x['dal']} → {x['al']}" if x.get("dal") else ""))
    t += [f"  REPLICA NON OK · {x['nome']}: {x['replica']}" for x in per.values() if x.get("replica")]
    t += [f"  PERIODI: {x}" for x in aff.get("periodi", [])]
    t += [f"  AVVISO: {x}" for x in ric.get("avvisi", [])]
    if d["stato"] == "errore":
        return "\n".join(t + [d.get("errore") or ""])
    r = d.get("risultato")
    if not r:
        return "\n".join(t + ["  (non ancora fatta)"])
    if r.get("correlazioni"):
        t.append("  correlazione del P&L giornaliero: " + " · ".join(f"{c['a']}/{c['b']} {c['r']:.2f}"
                                                                    for c in r["correlazioni"]))
    nomi = "/".join(p["nome"][:6] for p in ric["strategie"])
    for k, p in r["prop"].items():
        t.append(f"\n{p['nome']} ({k}) · {p['giorni']} giorni {p['dal']} → {p['al']} · ${p['costo_tentativo'] or 0:.0f} "
                 f"a tentativo · DLL ${p['dll'] or 0:.0f} · automazione {p['automazione']}")
        t.append(f"  {nomi:20} {'net $':>9} {'t':>6} {'maxDD':>7} {'peggiore':>9} | {'iid':>6} {'(95%)':>13} "
                 f"{'contig':>7} | {'edge0':>6} | {'gg':>4} {'$/funded':>9}")
        for x in p["righe"]:
            flag = (" DLL" if x["oltre_dll"] else "") + (" >max_micro" if x["oltre_max_micro"] else "")
            costo = f"${x['costo']:.0f}" if x.get("costo") is not None else "n/d"
            t.append(f"  {'/'.join(map(str, x['micro'])):20} {x['net']:9.0f} {x['t']:6.2f} {x['dd']:7.0f} "
                     f"{x['peggiore']:9.0f} | {x['iid']:5.1f}% [{x['iid_lo']:4.1f}-{x['iid_hi']:4.1f}%] "
                     f"{x['contiguo']:6.1f}% | {x['edge0']:5.1f}% | {x['gg']:4.0f} {costo:>9}{flag}")
    if r.get("funded"):
        f = r["funded"]
        t.append(f"\nFUNDED {f['nome']} · split {100 * f['split']:.0f}% · {f['orizzonte_giorni']} giorni "
                 "(EV = $ incassati dal trader per conto)")
        t.append(f"  {'micro':20} {'pass':>6} {'soglia':>7} {'EV $':>7} {'mediana':>8} {'>=1 pay':>8} "
                 f"{'bruciati':>9} {'EV/tentativo':>13}")
        for x in f["righe"]:
            m = x["migliore"]
            t.append(f"  {'/'.join(map(str, x['micro'])):20} {x['pass_iid']:5.1f}% {m['soglia']:7.0f} {m['ev']:7.0f} "
                     f"{m['mediana']:8.0f} {m['almeno1']:7.0f}% {m['bruciati']:8.0f}% {x['ev_tentativo']:13.0f}")
    t.append("\nScelte sugli stessi dati: il pass rate vero sarà più basso. Non è un verdetto.")
    return "\n".join(t)


def _attendi_sim(a, sid):
    while True:
        d = get(a, f"/simulazioni/{sid}")
        if d["stato"] in ("fatta", "errore"):
            return d
        time.sleep(3)


def c_simula(a):
    strat = []
    for x in a.strat:
        testa, _, griglia = x.partition("=")
        slug, _, rid = testa.partition(":")
        p = {"slug": slug}
        if rid:
            p["report_id"] = int(rid)
        if griglia:
            p["micro"] = [int(v) for v in griglia.split(",")]
        strat.append(p)
    corpo = {"strategie": strat, "titolo": a.titolo or "", "dal": a.dal, "al": a.al}
    if a.micro:
        corpo["micro"] = [[int(v) for v in c.split("/")] for c in a.micro.split(",")]
    if a.prop:
        corpo["prop"] = a.prop.split(",")
    if a.sim:
        corpo["n_sim"] = a.sim
    if a.funded is not None:
        corpo["funded"] = {"sezione": a.funded} if a.funded else {}
    d = post(a, "/simulazioni", corpo)
    if a.attendi:
        d = _attendi_sim(a, d["id"])
    _stampa(a, d, _tab_simulazione(d))


def c_simulazione(a):
    d = _attendi_sim(a, a.id) if a.attendi else get(a, f"/simulazioni/{a.id}")
    _stampa(a, d, _tab_simulazione(d))


def c_simulazioni(a):
    el = get(a, "/simulazioni")["simulazioni"]
    _stampa(a, el, "\n".join(f"#{x['id']:<4} {x['stato']:9} {x['chiesta_il'][:16]} {x['titolo']}" for x in el)
            or "nessuna simulazione")


def c_annota(a):
    r = post(a, "/note", {"slug": None if a.slug == "-" else a.slug, "testo": a.testo})
    _stampa(a, r, f"annotato ({'log generale' if a.slug == '-' else a.slug}, voce {r['seq']})")


def c_destinazione(a):
    r = get(a, f"/destinazioni/{a.dest}")
    b = r["book"]
    righe = [f"{a.dest}: " + (f"portafoglio v{b['versione']}" if b else "il portafoglio (non ancora)")
             + ("" if r["prova_possibile"] else " · la prova d'ingresso non si fa ancora"), ""]
    for v in sorted(r["versioni"], key=lambda x: (r["stati"].index(x["stato"]), x["slug"])):
        u = v["ultima_prova"]
        prova = (f"prova #{u['id']} {u['esito']}" + (f" (portafoglio v{u['book_versione']})" if u["book_versione"] else
                 " (lab.py)")) if u else ""
        extra = [f"{v['micro']:g} micro" if v["micro"] else "", f"DEROGA: {v['deroga']}" if v["deroga"] else "",
                 f"esclusa: {v['esclusione']['nota']}" if v["esclusione"] else "", prova,
                 f"{v['simulazioni']} simulazioni" if v["simulazioni"] else ""]
        righe.append(f"{v['slug']:32} {v['stato']:13} " + " · ".join(x for x in extra if x))
    _stampa(a, r, "\n".join(righe))


def c_prova(a):
    r = post(a, f"/destinazioni/{'live' if a.live else 'prop'}/{q(a.slug)}/prova",
             {"micro": a.micro, "dal": a.dal, "al": a.al})
    _stampa(a, r, r["output"] + "\n" + "\n".join(f"avviso: {x}" for x in r["avvisi"])
            + f"\nprova d'ingresso #{r['id']}: {r['esito']} contro il portafoglio v{r['book_versione']} "
            f"(dopo {r['simulazioni_prima']} simulazioni con la versione)")


def c_prove(a):
    d = "live" if a.live else "prop"
    if a.id:
        r = get(a, f"/destinazioni/{d}/prove/{a.id}")
        return _stampa(a, r, r["output"])
    r = get(a, f"/destinazioni/{d}/prove" + (f"?slug={q(a.slug)}" if a.slug else ""))
    _stampa(a, r, "\n".join(f"#{p['id']:<4} {p['slug']:32} {p['esito']:9} "
                             + (f"book v{p['book_versione']}" if p["book_versione"] else "lab.py")
                             + f"  {p['creata_il'][:10]}  dopo {p['simulazioni_prima']} simulazioni"
                             for p in r["prove"]) or "nessuna prova d'ingresso")


def c_escludi(a):
    d = "live" if a.live else "prop"
    r = post(a, f"/destinazioni/{d}/{q(a.slug)}/esclusione", {"esclusa": not a.riammetti, "nota": a.nota})
    _stampa(a, r, f"{a.slug}: {'esclusa dal' if r['attiva'] else 'riammessa nel'} {d} ({r['nota']})")


def _usd(x):
    return "—" if x is None else f"{'-' if x < 0 else ''}${abs(x):,.2f}"


def _vivo(v):
    if not v:
        return ""
    return (f"\n{'':34} dal vivo {v['ts'][:16]}: equity {_usd(v['equity'])}"
            + (f", MLL a {_usd(v['distanza'])} (limite {_usd(v['limite'])})" if v.get("distanza") is not None else "")
            + (f", {v['avvisi_24h']} avvis{'o' if v['avvisi_24h'] == 1 else 'i'} in 24 ore" if v.get("avvisi_24h") else ""))


def c_sentinella(a):
    r = get(a, "/sentinella")
    b = r["battito"]
    righe = ["sentinella: " + ("non collegata a questo Lab (LAB_BRIDGE_URL, LAB_BRIDGE_TOKEN)" if not r["configurata"]
                               else "nessun battito ricevuto" if not b
                               else f"ultimo battito {b['ts'][:19]}, mercato {'aperto' if b['mercato_aperto'] else 'chiuso'}"
                               + (f", regole del {b['regole'][:16]}" if b.get("regole") else ""))]
    righe += [f"{c}: equity {_usd(v['equity'])}" + (f", MLL a {_usd(v['distanza'])}" if v.get("distanza") is not None else "")
              + f" ({v['ts'][:16]})" for c, v in r["dal_vivo"].items()]
    righe += ["", "avvisi:"] + [f"  {x['ts'][:16]} {x['livello']:10} {x['testo']}" for x in r["avvisi"]] if r["avvisi"] else []
    _stampa(a, r, "\n".join(righe))


def c_conti(a):
    r = get(a, "/conti" + (f"?destinazione={a.dest}" if a.dest else ""))
    t = r["totali"]
    righe = [f"{x['id']:34} {x['destinazione']:5} {x['versione']['corpo']['esito']:18} "
             f"{x['versione']['corpo'].get('prop') or x['versione']['corpo'].get('broker') or '':16} "
             f"costo {_usd(x['versione']['corpo']['costo_usd']):>9}  P&L {_usd(x['versione']['corpo']['pnl_netto_usd']):>10}  "
             + (f"payout {_usd(x['versione']['corpo']['payout_usd'])}" if x["destinazione"] == "prop" else
                (f"P&L dal saldo {_usd(x['dal_saldo']['realizzato_usd'])} · {x['dal_saldo']['trade']} trade"
                 if (x.get("dal_saldo") or {}).get("foto") else "")) + _vivo(x.get("dal_vivo")) for x in r["conti"]]
    righe += ["", f"{t['conti']} conti, {t['aperti']} aperti · pass {t['passati']}/{t['decisi']}"
              + (f" ({t['pass_rate']:g}%)" if t["pass_rate"] is not None else "")
              + f" · costi {_usd(t['costo_usd'] + t['attivazione_usd'])}"
              + ("" if a.dest == "live" else f" · payout {_usd(t['payout_usd'])} · guadagnati {_usd(t['guadagno_usd'])}")]
    _stampa(a, r, "\n".join(righe) if r["conti"] else "nessun conto")


def c_conto(a):
    r = get(a, f"/conti/{q(a.id)}")
    c = r["versione"]["corpo"]
    righe = [f"{r['id']} ({r['destinazione']}) · v{r['versione']['n']} · {c['esito']}",
             "  " + ", ".join(f"{v['slug']} {v['micro']:g}" for v in c["strategie"])
             + (f" · book v{c['book_versione']}" if c.get("book_versione") else "")]
    righe += [f"  {k}: {c[k]}" for k in ("prop", "broker", "account_id", "picco_usd", "acquisto", "inizio", "fine", "trade", "vinti",
                                         "pnl_lordo_usd", "pnl_netto_usd", "costo_usd", "attivazione_usd", "payout_usd",
                                         "nota") if c.get(k) not in (None, "") and not (k == "payout_usd" and r["destinazione"] == "live")]
    righe += ["", "versioni:"] + [f"  v{v['n']} {v['creata_il'][:16]} {v['autore']}: {v['nota']}" for v in r["versioni"]]
    righe += ["", "file:"] + [f"  #{f['id']} {f['nome']} ({f['tipo']}, {f['byte']} byte)" for f in r["file"]]
    _stampa(a, r, "\n".join(righe))


def c_conto_file(a):
    r = _chiama(a, "POST", f"/conti/{q(a.id)}/file?nome={q(Path(a.file).name)}", dati=Path(a.file).read_bytes())
    _stampa(a, r, f"{a.id}: file #{r['id']} {r['nome']} ({r['tipo']})")


def c_book(a):
    if not a.prop:
        r = get(a, "/book")
        return _stampa(a, r, "\n".join(f"{p['prop']:24} " + (f"book v{p['book']['versione']}: {p['book']['strategie']} versioni, "
                                                            f"{p['book']['micro']:g} micro" if p["book"] else "nessun book")
                                       for p in r["prop"]))
    r = get(a, f"/book/{a.prop}")
    s = r["soglie"]
    righe = [f"{r['nome']} ({r['prop']}): " + (f"book v{r['versione']}" if r["versione"] else "nessun book"),
             f"soglie del perimetro v{r['perimetro_versione']}: t IS ≥ {s['t_min']}, t OOS ≥ {s['oos_t_min']}"]
    for x in r["strategie"]:
        f = lambda t, sotto: "—" if t is None else f"{t:.2f}" + (" (SOTTO)" if sotto else "")
        righe.append(f"{x['slug']:32} {x['micro']:g} micro · t IS {f(x['t_is'], x['sotto_is'])} · t OOS {f(x['t_oos'], x['sotto_oos'])}")
    _stampa(a, r, "\n".join(righe))


def c_impostazione(a):
    q_ = [f"versione={a.versione}"] if a.versione else []
    if a.chiave:
        q_.append(f"chiave={q(a.chiave)}")
    r = get(a, f"/impostazioni/{a.tipo}" + ("?" + "&".join(q_) if q_ else ""))
    _stampa(a, r, f"{a.tipo} v{r['versione']} ({r['autore']}, {r['creata_il'][:10]}): {r['nota']}\n"
                  + json.dumps(r["corpo"], ensure_ascii=False, indent=2))


def c_verifica(a):
    r = get(a, "/verifica")
    righe = [f"{x['catena']:14} {x['voci']:5} voci  {'ok' if x['ok'] else 'ROTTA: ' + x['errore']}" for x in r["catene"]]
    righe += [f"{x['tipo']:14} {x['versioni']:5} vers. {'ok' if x['ok'] else 'ROTTA: ' + x['errore']}" for x in r["impostazioni"]]
    _stampa(a, r, "\n".join(righe))


# ---------------------------------------------------------------- argomenti

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cliente.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ruolo", choices=RUOLI, required=True, help="obbligatorio: nessun ruolo di default")
    ap.add_argument("--json", action="store_true", help="l'uscita grezza dell'API")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(nome, fn, *argomenti):
        p = sub.add_parser(nome)
        for nomi, kw in argomenti:
            p.add_argument(*nomi, **kw)
        p.set_defaults(fn=fn)

    A = lambda *n, **k: (n, k)
    cmd("stato", c_stato, A("--catena", default="lavoro", choices=["lavoro", "registro", "storico", "prova", "tutte"]),
        A("--tutti", action="store_true"),
        A("--idee", action="store_true", help="le idee (mai arrivate a una SPEC) invece delle strategie"))
    cmd("cerca", c_cerca, A("parole", nargs="+"))
    cmd("tetto", c_tetto, A("--catena", default="registro", choices=["registro", "prova"]))
    cmd("idea", c_idea, A("slug"), A("--titolo", required=True), A("--porta", required=True, choices=["user", "researcher"]),
        A("--orizzonte", required=True), A("--mercato", required=True),
        A("--madre"), A("--catena", default="registro", choices=["registro", "prova"]))
    cmd("mostra", c_mostra, A("slug"))
    cmd("documento", c_documento, A("slug"), A("tipo", choices=["ipotesi", "critica", "spec", "dossier", "nota"]), A("file"))
    cmd("leggi", c_leggi, A("slug"), A("tipo"), A("--versione", type=int), A("--a"))
    cmd("blocca", c_blocca, A("slug"), A("--versione", type=int))
    cmd("codice", c_codice, A("slug"), A("linguaggio", choices=["easylanguage", "python"]), A("file"),
        A("--spec", type=int), A("--ipotesi", type=int), A("--motore-da"), A("--motore"))
    cmd("esporta", c_esporta, A("slug"), A("--linguaggio", default="easylanguage"), A("--versione", type=int), A("--a"))
    cmd("run", c_run, A("slug"), A("tipo", choices=["misura", "meccanica", "s1", "is", "oos", "griglia", "ritardo"]), A("parametri", nargs="*"),
        A("--giorno"), A("--versione", type=int), A("--attendi", action="store_true"))
    cmd("run-elenco", c_run_elenco, A("slug"))
    cmd("costi", c_costi, A("mercati", nargs="*"))
    cmd("robustezza", c_robustezza, A("slug"))
    cmd("revisione", c_revisione, A("slug"), A("--togli", action="store_true"))
    cmd("revisione-registra", c_revisione_registra, A("slug"), A("file"), A("--codice", type=int), A("--el", type=int),
        A("--spec", type=int, required=True), A("--errori", type=int, required=True), A("--obiezioni", type=int, required=True))
    cmd("revisioni", c_revisioni, A("slug"))
    cmd("deroga-troncamento", c_deroga, A("slug"), A("run", type=int), A("--motivo", required=True))
    cmd("controllo", c_controllo, A("id", type=int), A("--anni"), A("--mesi"), A("--giorni"), A("--uscita"), A("--date"))
    cmd("run-leggi", c_run_leggi, A("id", type=int), A("--attendi", action="store_true"))
    cmd("report", c_report, A("slug"), A("fase", choices=["s1", "is", "oos"]), A("file"), A("--spec", type=int, required=True))
    cmd("giudica", c_giudica, A("slug"), A("fase", choices=["s1", "is", "oos"]), A("report_id", type=int),
        A("--x10", type=int), A("--entrata"), A("--max-giorno", type=int), A("--flat", action="store_true"))
    cmd("verbale", c_verbale, A("id", type=int), A("--esito"), A("--nota"))
    cmd("giudizi", c_giudizi, A("slug"))
    cmd("replica", c_replica, A("id", type=int), A("report_mc_id", type=int))
    cmd("replica-python", c_replica_python, A("slug"))
    cmd("uccidi", c_uccidi, A("slug"), A("--passo", required=True, choices=["critic", "measure", "user"]), A("--motivo", required=True))
    cmd("annota", c_annota, A("slug"), A("testo"))
    cmd("simula", c_simula, A("--strat", action="append", required=True), A("--micro"), A("--prop"), A("--dal"),
        A("--al"), A("--sim", type=int), A("--funded", nargs="?", const=""), A("--titolo"),
        A("--attendi", action="store_true"))
    cmd("simulazione", c_simulazione, A("id", type=int), A("--attendi", action="store_true"))
    cmd("simulazioni", c_simulazioni)
    cmd("book", c_book, A("prop", nargs="?"))
    cmd("destinazione", c_destinazione, A("dest", nargs="?", default="live", choices=["prop", "live"]))
    cmd("prova", c_prova, A("slug"), A("--micro", type=float, default=1.0), A("--dal"), A("--al"),
        A("--live", action="store_true"))
    cmd("prove", c_prove, A("--slug"), A("--id", type=int), A("--live", action="store_true"))
    cmd("escludi", c_escludi, A("slug"), A("--nota", required=True), A("--riammetti", action="store_true"),
        A("--live", action="store_true"))
    cmd("conti", c_conti, A("dest", nargs="?", choices=["prop", "live"]))
    cmd("conto", c_conto, A("id"))
    cmd("conto-file", c_conto_file, A("id"), A("file"))
    cmd("sentinella", c_sentinella)
    cmd("impostazione", c_impostazione, A("tipo"), A("--versione", type=int), A("--chiave"))
    cmd("verifica", c_verifica)
    cmd("regole", c_regole)
    return ap


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        a.fn(a)
    except Errore as e:
        print(f"lab: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

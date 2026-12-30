"""Esegue UNA run del motore su codice preso dal DB, in un processo a parte.

    python -m lab.esecutore <cartella>

Il lavoratore (lab/run.py) prepara <cartella>/richiesta.json e lancia questo processo con un ambiente
ridotto: niente DATABASE_URL, niente token, solo DATALAKE_DATA (i CSV) e PYTHONPATH (il motore). Il
risultato va in <cartella>/risultato.json, i report .xlsx in <cartella>; lo stdout resta per i print
della strategia.

Fa quello che fanno esegui.gira() e misura.misura_strategia(), con la strategia caricata dal testo
invece che dal registro di strategie/__init__.py. Il motore (motore.py, dati.py, report.py,
misura.py) è lo stesso, non una copia.

richiesta.json:
    {"tipo": "misura"|"meccanica"|"s1"|"is"|"oos"|"replica"|"modello"|"griglia"|"ritardo", "codice": "...", "motore": {classe, simbolo, tf, punto, comm_lato,
     riscaldamento, tick, ore}, "parametri": {...}, "dal": "AAAA-MM-GG"|null, "al": ...|null,
     "s1_giorni": 100, "nome": "slug"}
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
import traceback
from pathlib import Path

MICRO = 10


def _carica(testo: str, cartella: Path):
    f = cartella / "strategia_lab.py"
    f.write_text(testo)
    spec = importlib.util.spec_from_file_location("strategia_lab", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _serie(st: dict, dal: dt.date, al: dt.date):
    import dati
    caldo = dal - dt.timedelta(days=st["riscaldamento"])
    return [dati.barre(st["simbolo"], tf, caldo, al, st.get("ore", 0), st.get("sessione", False)) for tf in st["tf"]]


def _monta(st: dict, classe, serie, extra: dict, inp: dict, molt: int = 1, avvolgi=None):
    """Strategia e motore, pronti a girare. avvolgi: il Registro del test di troncamento (troncamento.py)."""
    from motore import Motore
    s = classe(*serie[1:], **inp, **extra)
    s = avvolgi(s) if avvolgi else s
    return Motore(serie[0], s, punto=st["punto"], comm_lato=st["comm_lato"], tick=st.get("tick", 0.25),
                  esci_a_chiusura=not st.get("notte", False), molt=molt, comm_pct=st.get("comm_pct", 0.0)), s


def _gira(st: dict, dal: dt.date, al: dt.date, inp: dict, molt: int = 1, con_fine: bool = False, serie=None,
          avvolgi=None):
    """Come esegui.gira(), con `st` già pronto (classe compresa). con_fine: anche il trade ancora aperto
    all'ultima barra (nome_out "FINE"), per il modello in avanti. serie: le barre già caricate (la griglia).
    Una strategia con l'attributo di classe `tieni_fine = True` tiene sempre i trade FINE: le sotto-posizioni aperte
    all'ultima barra contano come trade della fase (s1, IS, OOS, x10, griglia, replica). Default: tolti."""
    serie = serie if serie is not None else _serie(st, dal, al)
    import dati
    m, s = _monta(st, st["classe"], serie, dati.argomenti_extra(st, al), inp, molt, avvolgi)
    tr = m.gira(dt.datetime.combine(dal, dt.time(0, 0)))
    tieni = con_fine or bool(getattr(st["classe"], "tieni_fine", False))
    return [t for t in tr if tieni or t.nome_out != "FINE"], s.p


def _qta_p_in(t):
    """(quantità, prezzo d'ingresso) di un trade per chi li moltiplica (modello, replica: (p_out - p_in) x lato x qta).
    Con le gambe parziali (ribilanciamento) sono la quantità equivalente (volume/2) e il prezzo d'ingresso che dà
    lo stesso P&L lordo; senza gambe in calo, quelli del trade, com'era."""
    if not t.parziali or t.p_out is None:
        return t.qta, t.p_in
    return t.qta_eq, t.p_out - t.lordo / (t.lato * t.qta_eq)


def _aperti_a_fine_dati(st: dict, trade: list, barre: list, al: dt.date, ultimo: dt.date) -> None:
    """Modello in avanti: i dati si tagliano alla mezzanotte di `al`, e il motore chiude a fine sessione anche la
    posizione che sta solo all'ultima barra caricata. Se la seduta dell'asset non è finita lì, il trade EOD torna
    FINE (posizione aperta).

    La sessione la dicono i dati dell'asset dopo il taglio, con la regola del motore: è finita se il primo minuto
    successivo arriva più di 30 minuti dopo l'ultima barra (venerdì, festa, chiusura anticipata, pausa del giorno).
    Se dopo il taglio non c'è ancora niente, non si sa: resta aperta. Solo il modello: backtest, misure, repliche e
    Paperlab non passano di qui."""
    import dati
    if not barre:
        return
    fine = barre[-1].t
    coda = [t for t in trade if t.nome_out == "EOD" and t.t_out == fine]
    if not coda:                                     # il file a 1 minuto si rilegge solo quando serve
        return
    dopo = dati.minuti(st["simbolo"], al + dt.timedelta(days=1), ultimo)
    if dopo and dopo[0][0] + dt.timedelta(hours=st.get("ore", 0)) - fine > dati.PAUSA:
        return
    for t in coda:
        t.nome_out = "FINE"


def esegui(req: dict, cartella: Path) -> dict:
    import dati
    import misura
    import report

    mod = _carica(req["codice"], cartella)
    m = req["motore"]
    st = dict(m, classe=getattr(mod, m["classe"]), tf=tuple(m["tf"]))
    default = getattr(mod, "DEFAULT")
    if req["tipo"] == "griglia":
        return _griglia(req, st, default)
    if req["tipo"] == "ritardo":
        return _ritardo(req, st, default, cartella)
    if req["tipo"] == "paperlab":
        return _paperlab(req, st, default)
    ignoti = sorted(set(req["parametri"]) - set(default))
    if ignoti:
        raise ValueError(f"parametri che la strategia non ha: {ignoti}; i suoi sono {sorted(default)}")

    if req["tipo"] == "modello":                    # il modello in avanti (lab/modello.py): dal giorno d'ingresso
        ultimo = dati.ultimo_giorno(m["simbolo"])   # nel book all'ultimo giorno completo, o a quando ne è uscito
        if ultimo is None:
            raise ValueError(f"nessun dato per {m['simbolo']}")
        dal, al = dt.date.fromisoformat(req["dal"]), ultimo - dt.timedelta(days=1)
        if req.get("al"):
            al = min(al, dt.date.fromisoformat(req["al"]))
        if al < dal:
            return {"dal": dal.isoformat(), "al": al.isoformat(), "parametri": {}, "report": [], "trade": [],
                    "aperti": []}
        serie = _serie(st, dal, al)
        tutti, usati = _gira(st, dal, al, req["parametri"], con_fine=True, serie=serie)
        _aperti_a_fine_dati(st, tutti, serie[0], al, ultimo)
        riga = lambda t: {"t_in": t.t_in.isoformat(), "lato": t.lato, "qta": _qta_p_in(t)[0], "p_in": _qta_p_in(t)[1],
                          "t_out": t.t_out.isoformat() if t.t_out else None, "p_out": t.p_out,
                          "nome_out": t.nome_out}
        return {"dal": dal.isoformat(), "al": al.isoformat(), "parametri": usati, "report": [],
                "trade": [riga(t) for t in tutti if t.nome_out != "FINE"],
                "aperti": [riga(t) for t in tutti if t.nome_out == "FINE"]}   # p_out: l'ultimo prezzo

    if req["tipo"] in ("s1", "oos"):                 # come esegui.finestra('s1') e ('oos')
        ultimo = dati.ultimo_giorno(m["simbolo"])
        if ultimo is None:
            raise ValueError(f"nessun dato per {m['simbolo']}")
        al = ultimo - dt.timedelta(days=1)          # l'ultimo giorno può essere parziale
        if req["tipo"] == "s1":
            dal = al - dt.timedelta(days=req["s1_giorni"])
        else:
            dal = dt.date.fromisoformat(req["dal"])
            if al < dal:
                raise ValueError(f"nessun dato nell'OOS: i dati finiscono il {ultimo}, l'OOS comincia il {dal}")
    else:
        dal, al = dt.date.fromisoformat(req["dal"]), dt.date.fromisoformat(req["al"])

    registro = []                                   # la meccanica annota le decisioni per il test di troncamento
    avvolgi = None
    if req["tipo"] == "meccanica" and not req.get("giorno"):
        import troncamento

        def avvolgi(s):
            registro.append(troncamento.Registro(s))
            return registro[0]
    trade, usati = _gira(st, dal, al, req["parametri"], avvolgi=avvolgi)
    if req["tipo"] == "replica":                    # i trade, per il confronto con un report di MC
        return {"dal": dal.isoformat(), "al": al.isoformat(), "parametri": usati, "report": [], "trade": [
            {"t_in": t.t_in.isoformat(), "lato": t.lato, "qta": _qta_p_in(t)[0], "p_in": _qta_p_in(t)[1],
             "t_out": t.t_out.isoformat() if t.t_out else None, "p_out": t.p_out, "nome_out": t.nome_out}
            for t in trade]}
    from lab import slippage                       # commissione vera + slippage del perimetro, una volta sola
    comm = slippage.commissione_vera(m["simbolo"], m["comm_lato"])
    tick_lato = req.get("slippage_tick_per_lato") or 0
    dollari = [t.dollari(m["punto"], comm, m.get("comm_pct", 0.0))
               - slippage.per_trade(tick_lato, m.get("tick", 0.25), m["punto"], t.qta_eq) for t in trade]
    out = {"dal": dal.isoformat(), "al": al.isoformat(), "parametri": usati, "report": []}

    if req["tipo"] == "meccanica":                  # come meccanica.py: niente che dica se guadagna
        import meccanica
        if req.get("giorno"):
            g = dt.date.fromisoformat(req["giorno"])
            out["metriche"] = {"giorno": req["giorno"], "trade": [list(x) for x in meccanica.del_giorno(trade, g)]}
            return out
        giorni = {b.t.date() for b in dati.barre(m["simbolo"], m["tf"][0], dal, al) if b.t.weekday() < 5}
        out["metriche"] = meccanica.meccanica(trade, len(giorni))
        out["metriche"]["troncamento"] = _troncamento(req, st, dal, al, registro[0], len(trade), cartella)
        return out

    if req["tipo"] == "misura":                     # come misura.misura_strategia()
        giorni = {b.t.date() for b in dati.barre(m["simbolo"], m["tf"][0], dal, al) if b.t.weekday() < 5}
        met = misura.misura(dollari, len(giorni))
        met.update(strategia=req["nome"], simbolo=m["simbolo"], periodo=[dal.isoformat(), al.isoformat()],
                   commissione_per_lato=comm, slippage_tick_per_lato=tick_lato, parametri=usati)
        from lab import numeri                     # gli stessi numeri dei report (tab Prop e Live), per l'idea nel desk
        met["numeri"] = numeri.calcola([(t.t_in, t.t_out, d) for t, d in zip(trade, dollari)])
        # la curva equity nel desk: [uscita, dollari] per trade in ordine di uscita, netti di costi e slippage
        met["curva"] = [[(t.t_out or t.t_in).isoformat(timespec="minutes"), round(d, 2)]
                        for t, d in sorted(zip(trade, dollari), key=lambda x: x[0].t_out or x[0].t_in)]
        out["metriche"] = met
        return out

    out["metriche"] = {"trade": len(trade), "netto": round(sum(dollari), 2)}
    comp = "%d Minutes" % m["tf"][0]
    pref = req["nome"].upper()
    giri = {"s1": [(1, f"{pref}_S1_100gg_motore"), (10, f"{pref}_S1_100gg_motore_x10")],
            "is": [(1, f"{pref}_S2_IS_{dal.year}-{al.year}_motore")],
            "oos": [(1, f"{pref}_S5_OOS_{dal.year}-{al.year}_motore")]}[req["tipo"]]
    for molt, base in giri:
        tr, p = _gira(st, dal, al, req["parametri"], molt) if molt != 1 else (trade, usati)
        path = cartella / f"{base}.xlsx"
        report.scrivi(str(path), tr, st | {"comm_lato": comm, "tick": m.get("tick", 0.25)}, p, req["nome"], comp, dal, al,
                      slippage_tick=tick_lato)
        out["report"].append({"nome_file": path.name, "molt": molt})
    return out


def _troncamento(req: dict, st: dict, dal: dt.date, al: dt.date, pieno, n_trade: int, cartella: Path) -> dict:
    """Il test di troncamento sulla run di meccanica appena fatta. Ogni run tagliata ricarica il codice da capo (niente
    stato di modulo o di classe della run completa). Non solleva: un errore è «non verificabile»."""
    import dati
    import troncamento

    def monta(serie, extra, fino):
        classe = getattr(_carica(req["codice"], cartella), req["motore"]["classe"])
        return _monta(st, classe, serie, extra, req["parametri"], avvolgi=lambda s: troncamento.Registro(s, fino))

    try:
        extra = dati.argomenti_extra(st, al)
    except BaseException as e:                       # noqa: BLE001
        return {"esito": "non verificabile", "tagli": 0, "date_tagli": [], "non_coincidono": 0,
                "motivo": f"errore del test ({type(e).__name__})"}
    return troncamento.verifica(pieno, n_trade, lambda: _serie(st, dal, al), extra, monta,
                                dt.datetime.combine(dal, dt.time(0, 0)))


def _griglia(req: dict, st: dict, default: dict) -> dict:
    """La robustezza (fase 6): tutti i punti della griglia sull'IS, con le barre caricate una volta. Per ogni punto
    il netto con lo slippage del perimetro, e per anno (trade, somma, somma dei quadrati) e per mese (somma): bastano
    al walk-forward e al PBO senza tenere i trade."""
    from lab import slippage
    m = req["motore"]
    dal, al = dt.date.fromisoformat(req["dal"]), dt.date.fromisoformat(req["al"])
    serie = _serie(st, dal, al)
    tick_lato = req.get("slippage_tick_per_lato") or 0
    out = []
    for p in req["punti"]:
        ignoti = sorted(set(p) - set(default))
        if ignoti:
            raise ValueError(f"parametri che la strategia non ha: {ignoti}")
        trade, _ = _gira(st, dal, al, p, serie=serie)
        anni, mesi, d_tot = {}, {}, []
        for t in trade:
            d = t.dollari(m["punto"], slippage.commissione_vera(m["simbolo"], m["comm_lato"]),
                          m.get("comm_pct", 0.0)) - slippage.per_trade(tick_lato, m.get("tick", 0.25), m["punto"], t.qta_eq)
            q = (t.t_out or t.t_in)
            a = anni.setdefault(str(q.year), [0, 0.0, 0.0])
            a[0] += 1; a[1] += d; a[2] += d * d
            mesi[q.strftime("%Y-%m")] = mesi.get(q.strftime("%Y-%m"), 0.0) + d
            d_tot.append(d)
        n, s = len(d_tot), sum(d_tot)
        t_ = None
        if n > 1:
            media = s / n
            var = sum((x - media) ** 2 for x in d_tot) / (n - 1)
            t_ = media / var ** 0.5 * n ** 0.5 if var > 0 else None
        out.append({"p": p, "trade": n, "netto": round(s, 2), "t": t_,
                    "anni": {k: [v[0], round(v[1], 2), round(v[2], 2)] for k, v in anni.items()},
                    "mesi": {k: round(v, 2) for k, v in mesi.items()}})
    spec = {k: default[k] for k in req["intervalli"]}
    return {"dal": dal.isoformat(), "al": al.isoformat(), "parametri": spec, "report": [],
            "metriche": {"trade": sum(x["trade"] for x in out), "punti": out, "intervalli": req["intervalli"],
                         "spec": spec, "slippage_tick_per_lato": tick_lato}}


def _ritardo(req: dict, st: dict, default: dict, cartella: Path) -> dict:
    """Il ritardo di una barra (ritardo.py): l'IS com'e' e l'IS con gli ingressi una barra dopo, sulle stesse barre e
    con gli stessi costi. La seconda run ricarica il codice da capo."""
    import dati
    import ritardo
    from lab import slippage
    m = req["motore"]
    ignoti = sorted(set(req["parametri"]) - set(default))
    if ignoti:
        raise ValueError(f"parametri che la strategia non ha: {ignoti}")
    dal, al = dt.date.fromisoformat(req["dal"]), dt.date.fromisoformat(req["al"])
    out = {"dal": req["dal"], "al": req["al"], "parametri": dict(default, **req["parametri"]), "report": []}
    motivo = ritardo.non_applicabile(st["classe"])
    if motivo:
        out["metriche"] = ritardo.non_verificabile(motivo)
        return out
    tick_lato = req.get("slippage_tick_per_lato") or 0
    comm = slippage.commissione_vera(m["simbolo"], m["comm_lato"])

    def netti(trade):
        return [t.dollari(m["punto"], comm, m.get("comm_pct", 0.0))
                - slippage.per_trade(tick_lato, m.get("tick", 0.25), m["punto"], t.qta_eq) for t in trade]

    serie = _serie(st, dal, al)
    trade, _ = _gira(st, dal, al, req["parametri"], serie=serie)
    normale = netti(trade)
    try:
        classe = getattr(_carica(req["codice"], cartella), m["classe"])
        s = classe(*serie[1:], **req["parametri"], **dati.argomenti_extra(st, al))
        motore = ritardo.MotoreRitardo(serie[0], s, punto=st["punto"], comm_lato=st["comm_lato"],
                                       tick=st.get("tick", 0.25), esci_a_chiusura=not st.get("notte", False),
                                       comm_pct=st.get("comm_pct", 0.0))
        tieni = bool(getattr(classe, "tieni_fine", False))
        dopo = [t for t in motore.gira(dt.datetime.combine(dal, dt.time(0, 0))) if tieni or t.nome_out != "FINE"]
        out["metriche"] = ritardo.confronto(normale, netti(dopo), motore.conta)
    except BaseException as e:                       # noqa: BLE001 - mai il testo: puo' contenere prezzi
        out["metriche"] = ritardo.non_verificabile(f"con il ritardo la strategia si ferma ({type(e).__name__})",
                                                   len(normale))
    out["metriche"]["slippage_tick_per_lato"] = tick_lato
    return out


def _paperlab(req: dict, st: dict, default: dict) -> dict:
    """Il Paperlab (fase 8): i genomi di un mercato in paper, ognuno dal suo giorno di nascita all'ultimo giorno
    completo, con le barre caricate una volta per timeframe. Solo giorni nuovi: prima della nascita è riscaldamento."""
    import dati
    m = req["motore"]
    ultimo = dati.ultimo_giorno(m["simbolo"])
    if ultimo is None:
        raise ValueError(f"nessun dato per {m['simbolo']}")
    al = ultimo - dt.timedelta(days=1)
    riga = lambda t: {"t_in": t.t_in.isoformat(), "lato": t.lato, "p_in": t.p_in,
                      "t_out": t.t_out.isoformat() if t.t_out else None, "p_out": t.p_out, "nome_out": t.nome_out,
                      "punti": round(t.punti, 6) if t.p_out is not None else None}
    serie, out = {}, {}
    for g in req["genomi"]:
        ignoti = sorted(set(g["parametri"]) - set(default))
        if ignoti:
            raise ValueError(f"{g['id']}: parametri che il genoma non ha: {ignoti}")
        dal = dt.date.fromisoformat(g["dal"])
        if al < dal:
            out[g["id"]] = {"trade": [], "aperti": []}
            continue
        tf = int(g["tf"])
        if tf not in serie:
            primo = min(dt.date.fromisoformat(x["dal"]) for x in req["genomi"] if int(x["tf"]) == tf)
            serie[tf] = _serie(dict(st, tf=(tf,)), primo, al)
        tutti, _ = _gira(dict(st, tf=(tf,)), dal, al, g["parametri"], con_fine=True, serie=serie[tf])
        out[g["id"]] = {"trade": [riga(t) for t in tutti if t.nome_out != "FINE"],
                        "aperti": [riga(t) for t in tutti if t.nome_out == "FINE"]}
    return {"dal": None, "al": al.isoformat(), "parametri": {}, "report": [], "genomi": out}


def _limita_memoria(byte: int | None) -> None:
    """Prima di caricare la strategia: soft e hard insieme, così lei non può rialzarli."""
    if not byte:
        return
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (byte, byte))
    except (ImportError, ValueError, OSError):
        pass                                          # macOS non applica RLIMIT_AS: in locale va bene così


def main() -> None:
    cartella = Path(sys.argv[1])
    req = json.loads((cartella / "richiesta.json").read_text())
    _limita_memoria(req.get("memoria_max"))
    try:
        ris = {"ok": True} | esegui(req, cartella)
    except BaseException as e:                       # noqa: BLE001 - qualunque errore della strategia
        ris = {"ok": False, "errore": f"{type(e).__name__}: {e}",
               "traccia": "".join(traceback.format_exc(limit=8))[-4000:]}
    (cartella / "risultato.json").write_text(json.dumps(ris, default=str))


if __name__ == "__main__":
    main()

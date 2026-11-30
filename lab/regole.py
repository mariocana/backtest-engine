"""Le regole in vigore, dette dal Lab (30/11/2026): al posto dei documenti (pipeline_semplice.md, prop_vs_live.md,
factory_trading.md), che sono stati tolti. Il Lab comanda: le soglie sono le impostazioni versionate in vigore, le
regole fisse sono quelle del codice (lab/strategie.py, lab/verdetti.py). Skill e agenti leggono qui
(`cliente.py regole`, `GET /api/regole`), così sanno sempre quale versione e quali condizioni sono attive.
Non ci sono numeri di strategie: lo può leggere anche l'agente.
"""
from __future__ import annotations

import psycopg

from lab import impostazioni

REGOLE_FISSE = [
    "Una strategia si **costruisce** una volta sola, senza destinazione: SPEC → s1 → IS → OOS. Poi si **verifica** "
    "per ciascuna destinazione (prop, live).",
    "La SPEC si carica e si **blocca prima** di codice e report: il blocco è la pre-registrazione. Una SPEC cambiata "
    "dopo un verdetto è una **variante**: un'idea nuova con madre.",
    "Un report esportato prima del blocco della SPEC non entra; la fase si controlla sulle date dei trade (un IS non "
    "ha trade nell'OOS, uno S1 copre al massimo il doppio dei giorni dello S1).",
    "**s1** (la meccanica): passa o bug. Il bug si corregge nel codice (non nella SPEC) e si rigira lo s1.",
    "**IS e OOS**: validi se i preliminari tornano (simbolo, timeframe, date, costi). **Nessuna soglia di edge**: "
    "t, WR e il resto si guardano, non si giudicano.",
    "**L'OOS si guarda una volta sola** per strategia (anche dal motore: la run OOS è lo sguardo). Se una sorella "
    "della famiglia l'ha già visto, il verdetto è asimmetrico.",
    "**Nessun verdetto manda al cimitero**: una strategia la uccide solo Mario. Una verifica che non passa resta "
    "scritta ('prop: non passa').",
    "Una verifica passata porta a **VALIDATED**; in **LIVE** la mette Mario (e la toglie), mai un verdetto.",
    "Le varianti di una famiglia (madre e discendenti) si contano: più prove sulla stessa idea vogliono dire più "
    "fortuna possibile nei numeri (il blocco della SPEC lo stampa).",
    "Chi scrive le strategie (ruolo agente) non vede numeri, report, dossier e verdetti con i loro numeri.",
]


def regole(conn: psycopg.Connection) -> dict:
    v = {t: impostazioni.ultima(conn, t) for t in ("pipeline", "verifica_prop", "verifica_live", "prop_eval",
                                                   "prop_funded", "perimetro")}
    if any(x is None for x in v.values()):
        raise ValueError("impostazioni mancanti: lancia prima lab.semina")
    pl, vp, vl = v["pipeline"]["corpo"], v["verifica_prop"]["corpo"], v["verifica_live"]["corpo"]
    pe = v["prop_eval"]["corpo"]["programmi"]
    gm = vp["gate_marginale"]
    prop_book = pe.get(gm["prop"], {})
    f = pl["finestre"]
    a, o = vp["via_a"], vp["gate_oos"]
    righe = ["# Le regole in vigore nel Lab", "",
             "Versioni: " + ", ".join(f"{t} v{x['versione']}" for t, x in v.items()) + ".", "",
             "## Regole fisse (il codice del Lab)", ""] + [f"- {r}" for r in REGOLE_FISSE]
    righe += ["", f"## La costruzione (pipeline v{v['pipeline']['versione']})", "",
              f"- Finestre: S1 gli ultimi {f['s1_giorni']} giorni · IS {f['is_dal']} → {f['is_al']} · "
              f"OOS dal {f['oos_dal']}."]
    righe += [f"- **{s['id']}. {s['nome']}**: {s['gate']}" for s in pl["stage"]]
    righe += ["", f"## La verifica prop (verifica_prop v{v['verifica_prop']['versione']})", "",
              "Passa in uno dei due modi; si fa una volta per strategia, dopo l'OOS valido.", "",
              f"1. **Da sola, via A**: IS con t ≥ {a['t_min']}, WR ≥ {a['wr_min']}%, R:R fra {a['rr_min']} e "
              f"{a['rr_max']}; e OOS con t ≥ {o['t_min']}, WR ≥ {o['wr_min']}%, R:R fra {o['rr_min']} e {o['rr_max']}"
              + (f", DD ≤ {o['dd_max_x_is']}× quello dell'IS" if o.get("dd_max_x_is") else "") + ".",
              f"2. **Con il book**: aggiunta al book di riferimento ne alza il pass rate fuori campione sulla prop "
              f"**{prop_book.get('nome', gm['prop'])}** (`{gm['prop']}`): Δ pass rate iid ≥ {gm['delta_iid_min_pp']:+} pp, "
              f"Δ contiguo ≥ {gm['delta_contiguo_min_pp']:+} pp"
              + (", giornata peggiore del book entro il DLL" if gm["giornata_peggiore_entro_dll"] else "")
              + f", media OOS della strategia > ${gm['avg_trade_candidata_min']:g}; e il trade peggiore dell'IS ≤ "
              f"${vp['trade_peggiore_per_micro_max']:g} per micro. {gm['n_sim']} simulazioni, seme {gm['seed']}.",
              "", "Anche una strategia senza edge passa con il book, se lo aiuta.", "",
              f"## La verifica live (verifica_live v{v['verifica_live']['versione']})", "",
              "Non ancora attiva" + (" (è una bozza)" if vl.get("bozza") else "") + ": le strategie risultano "
              "'non verificate' per il live.", "",
              f"## Le prop (prop_eval v{v['prop_eval']['versione']})", "",
              "| chiave | nome | conto | target | MLL | DLL | trailing | $ tentativo | max micro | automazione |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for k, p in pe.items():
        righe.append(f"| `{k}` | {p['nome']} | {p['conto']:g} | {p['target']:g} | {p['mll']:g} | "
                     f"{p['dll'] if p['dll'] is not None else '—'} | {p['trailing']} | {p['costo_tentativo']} | "
                     f"{p['max_micro'] if p['max_micro'] is not None else '—'} | {p['automazione']} |")
    return {"versioni": {t: x["versione"] for t, x in v.items()}, "regole_fisse": REGOLE_FISSE,
            "pipeline": pl, "verifica_prop": vp, "verifica_live": {"attiva": False, "bozza": vl.get("bozza")},
            "prop": {k: p["nome"] for k, p in pe.items()}, "testo": "\n".join(righe) + "\n"}

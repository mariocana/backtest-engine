"""Le regole in vigore, dette dal Lab (30/11/2026): al posto dei documenti (pipeline_semplice.md, prop_vs_live.md,
factory_trading.md), che sono stati tolti. Il Lab comanda: le soglie sono le impostazioni versionate in vigore, le
regole fisse sono quelle del codice (lab/strategie.py, lab/verdetti.py). Skill e agenti leggono qui
(`cliente.py regole`, `GET /api/regole`), così sanno sempre quale versione e quali condizioni sono attive.
Non ci sono numeri di strategie: lo può leggere anche l'agente.
"""
from __future__ import annotations

import psycopg

from lab import impostazioni, sentinella

REGOLE_FISSE = [
    "Una strategia si **costruisce** una volta sola, senza destinazione: SPEC → s1 → IS → OOS. La costruzione "
    "finisce all'OOS: **non c'è uno stato di giudizio** (niente VALIDATED né LIVE), restano il passo e i numeri.",
    "**Dove gira** lo decide Mario: nel tab **Prop** ogni prop ha il suo **book** (le versioni e i micro; se ne crea "
    "uno solo per le prop che sceglie, le altre non hanno un book), nel tab **Live** il portafoglio, con il suo stato per "
    "versione e la sua prova d'ingresso. Un book si cambia senza prove né deroghe: per ogni strategia il tab mostra il t "
    "dell'IS e dell'OOS contro le soglie del perimetro. Le simulazioni sono libere e non decidono niente.",
    "La SPEC si carica e si **blocca prima** di codice e report: il blocco è la pre-registrazione. Una SPEC cambiata "
    "dopo un verdetto è una **variante**: un'idea nuova con madre.",
    "Un report esportato prima del blocco della SPEC non entra; la fase si controlla sulle date dei trade (un IS non "
    "ha trade nell'OOS, uno S1 copre al massimo il doppio dei giorni dello S1).",
    "**s1** (la meccanica): passa o bug. Il bug si corregge nel codice (non nella SPEC) e si rigira lo s1.",
    "**Niente misura senza troncamento**: misura, s1, IS, griglia, ritardo e OOS partono solo se l'ultima meccanica "
    "intera di quella versione di codice, con gli stessi parametri, ha il troncamento «passa». Un FALLISCE ferma la "
    "versione (si corregge il codice); NON VERIFICABILE si supera solo con la deroga di Mario, con il motivo.",
    "**Niente OOS senza revisione critica**: registrata nel Lab per il codice e la SPEC in vigore, senza errori "
    "dimostrati aperti. La run OOS vuole anche una run `is` fatta sul codice in vigore.",
    "**IS e OOS**: validi se i preliminari tornano (simbolo, timeframe, date, costi). **Nessuna soglia di edge**: "
    "t, WR e il resto si guardano, non si giudicano.",
    "**L'OOS si guarda una volta sola** per strategia (anche dal motore: la run OOS è lo sguardo). Se una sorella "
    "della famiglia l'ha già visto, il verdetto è asimmetrico.",
    "**Nessun verdetto manda al cimitero**: una strategia la uccide solo Mario. Una prova d'ingresso che non passa "
    "resta scritta nel tab della sua destinazione.",
    "Le varianti di una famiglia (madre e discendenti) si contano: più prove sulla stessa idea vogliono dire più "
    "fortuna possibile nei numeri (il blocco della SPEC lo stampa).",
    "Chi scrive le strategie (ruolo agente) non vede numeri, report, dossier e verdetti con i loro numeri.",
    "**I conti** (eval, funded, live) stanno nel Lab, con le loro versioni e i file: li vede solo Mario (catena "
    "`conti`). Un conto si guarda dal vivo solo se ha il **numero del conto** del broker.",
    "**La sentinella** (live-sentinel, sul VPS) guarda i conti aperti con le regole che le manda il Lab "
    "(`regole.json`: la prop del giorno d'apertura, il picco del trailing, le soglie degli avvisi) e avvisa su "
    "Telegram; il Lab importa il suo diario. Non decide niente e non tocca gli ordini.",
]


def regole(conn: psycopg.Connection) -> dict:
    v = {t: impostazioni.ultima(conn, t) for t in ("pipeline", "verifica_prop", "verifica_live", "prop_eval",
                                                   "prop_funded", "perimetro")}
    if any(x is None for x in v.values()):
        raise ValueError("impostazioni mancanti: lancia prima lab.semina")
    pl, vp, vl = v["pipeline"]["corpo"], v["verifica_prop"]["corpo"], v["verifica_live"]["corpo"]
    pe = v["prop_eval"]["corpo"]["programmi"]
    gm = vp["gate_marginale"]
    libri = impostazioni.libri(conn)
    cb = impostazioni.ultima(conn, "commissioni_base")
    f = pl["finestre"]
    a, o = vp["via_a"], vp["gate_oos"]
    righe = ["# Le regole in vigore nel Lab", "",
             "Versioni: " + ", ".join(f"{t} v{x['versione']}" for t, x in v.items()) + ".", "",
             "## Regole fisse (il codice del Lab)", ""] + [f"- {r}" for r in REGOLE_FISSE]
    righe += ["", f"## La costruzione (pipeline v{v['pipeline']['versione']})", "",
              f"- Finestre: S1 gli ultimi {f['s1_giorni']} giorni · IS {f['is_dal']} → {f['is_al']} · "
              f"OOS dal {f['oos_dal']}."]
    righe += [f"- **{s['id']}. {s['nome']}**: {s['gate']}" for s in pl["stage"]]
    righe += ["", "## I book delle prop", "",
              "Ogni prop di prop_eval può avere il suo book, una catena di versioni per prop: " +
              (", ".join(f"`{k}` v{b['versione']}" for k, b in libri.items()) or "nessuno per ora") + ". "
              "Le altre prop non hanno un book. Per le strategie fuori da un book (seed del Paperlab, panchina, in avanti "
              "fuori dal book, live) i costi del micro sono `commissioni_base`"
              + (f" v{cb['versione']} (MNQ ${cb['corpo']['comm_micro_rt']:g} andata e ritorno)" if cb else "")
              + ".", "",
              f"## Le soglie della verifica prop (verifica_prop v{v['verifica_prop']['versione']})", "",
              "Non c'è più la prova d'ingresso nel book (17/12/2026): le soglie restano scritte e le userà la pagina della "
              "strategia. Passano in uno dei due modi.", "",
              f"1. **Da sola, via A**: IS con t ≥ {a['t_min']}, WR ≥ {a['wr_min']}%, R:R fra {a['rr_min']} e "
              f"{a['rr_max']}; e OOS con t ≥ {o['t_min']}, WR ≥ {o['wr_min']}%, R:R fra {o['rr_min']} e {o['rr_max']}"
              + (f", DD ≤ {o['dd_max_x_is']}× quello dell'IS" if o.get("dd_max_x_is") else "") + ".",
              f"2. **Con il book**: aggiunta al book di una prop ne alza il pass rate fuori campione, con i costi di ogni "
              f"versione dal suo report: Δ pass rate iid ≥ {gm['delta_iid_min_pp']:+} pp, "
              f"Δ contiguo ≥ {gm['delta_contiguo_min_pp']:+} pp"
              + (", giornata peggiore del book entro il DLL" if gm["giornata_peggiore_entro_dll"] else "")
              + f", media OOS della strategia > ${gm['avg_trade_candidata_min']:g}; e il trade peggiore dell'IS ≤ "
              f"${vp['trade_peggiore_per_micro_max']:g} per micro. {gm['n_sim']} simulazioni, seme {gm['seed']}.",
              "", "Anche una strategia senza edge passa con il book, se lo aiuta.", "",
              f"## La prova d'ingresso nel portafoglio live (verifica_live v{v['verifica_live']['versione']})", "",
              "Non ancora attiva" + (" (è una bozza)" if vl.get("bozza") else "") + ": per il live ogni versione è "
              "'da provare'.", "",
              "## I conti e la sentinella", "",
              "La sentinella guarda i conti **aperti** (eval e funded) che hanno il numero del conto; le eval con le "
              "regole della prop alla versione di prop_eval dell'apertura (MLL con trailing e lock, DLL, target, max "
              "micro), funded e live solo per i dati che arrivano.", "",
              f"Avvisi: **attenzione** sotto il {sentinella.AVVISI['soglie'][0]:.0%} del margine (MLL o DLL) rimasto, "
              f"**pericolo** sotto il {sentinella.AVVISI['soglie'][1]:.0%}, **sfondato** a zero; **fermo** dopo "
              f"{sentinella.AVVISI['soglia_fermo_s'] // 60} minuti senza dati a mercato aperto. Uno per conto, giornata, "
              "regola e livello.", "",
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

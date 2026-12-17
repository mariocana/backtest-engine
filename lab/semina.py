"""La prima versione di ogni impostazione, presa da dove vive oggi.

    DATABASE_URL=... python -m lab.semina [--trading-lab ..]

| tipo          | da dove                                                                    |
|---------------|----------------------------------------------------------------------------|
| perimetro     | lab/semi/perimetro_v1_2026-11-30.yaml (seme storico)                       |
| prop_eval     | lab/semi/prop_firms.ini, letto come prop_sim.leggi_prop()                  |
| prop_funded   | lab/semi/prop_funded.ini, letto come funded_sim.regole()                   |
| pipeline_prop | le soglie nel codice dei giudici (SOGLIE_PROP qui sotto, verificate dai test)  |
|               | e gli stage di lab/semi/pipeline_status.json                               |
| pipeline_live | la bozza lab/semi/pipeline_live.md (BOZZA_LIVE qui sotto)                  |

lab/semi/ (30/11/2026): i file da cui sono nate le impostazioni, portati da multicharts/docs quando sono stati
tolti da lì. Servono solo a seminare un DB nuovo (e ai test): le impostazioni vere sono nel Lab, versionate.
| pipeline      | la costruzione (30/11/2026): le finestre dell'ultima pipeline_prop, i passi   |
| verifica_prop | via A, gate OOS, trade peggiore e gate marginale dell'ultima pipeline_prop    |
| verifica_live | l'ultima pipeline_live (la bozza)                                          |

pipeline_prop e pipeline_live sono superate dalla pipeline generale: restano per la storia (versione 1),
e i tre tipi nuovi si ricavano dalla loro ultima versione nel DB.

Semina solo i tipi senza versioni: si può rilanciare. Il file originale, commenti compresi, resta
nella versione 1 (`origine_testo`), con il commit da cui viene (`origine`).
"""
from __future__ import annotations

import argparse
import configparser
import json
import subprocess
from pathlib import Path

import yaml

from lab import db, impostazioni

TRADING_LAB = Path(__file__).resolve().parents[2]
SEMI = Path(__file__).resolve().parent / "semi"

# Le soglie che i giudici applicano oggi, nel codice (non nei documenti):
#   check_report.FASI[2] e [3], lab.VIA_B_MIN_T e VIA_B_PEGGIORE, gate_marginale (SOGLIA_IID, criteri
#   2-4, N_SIM, SEED, prop_sim.PROP_DEFAULT), esegui.IS e OOS_DAL, lab.py (s1 = ultimi 100 giorni).
# lab/tests/test_semina.py le confronta con quei file.
SOGLIE_PROP = {
    "finestre": {"s1_giorni": 100, "is_dal": "2020-01-01", "is_al": "2024-12-31", "oos_dal": "2025-01-01"},
    "gate_is": {"t_min": 2.0, "wr_min": 55.0, "rr_min": 0.5, "rr_max": 1.0},
    "gate_oos": {"t_min": 1.3, "wr_min": 50.0, "rr_min": 0.5, "rr_max": 1.0, "dd_max_x_is": 1.5},
    "via_b": {"t_min": 0.5, "trade_peggiore_per_micro_max": 500.0},
    "gate_marginale": {"prop": "lucidflex_50k", "delta_iid_min_pp": 2.0, "delta_contiguo_min_pp": 0.0,
                       "avg_trade_candidata_min": 0.0, "giornata_peggiore_entro_dll": True,
                       "n_sim": 20000, "seed": 20261029},
}
NOTA_PROP = ("Soglie dal codice dei giudici (check_report.py, lab.py, gate_marginale.py, esegui.py), "
             "stage da pipeline_status.json. ATTENZIONE: la descrizione dello Stage 2 dice R:R 0,475-1,05 "
             "(tolleranza 5%), check_report.py applica 0,5-1,0: qui c'è il valore del codice.")

# pipeline_live.md, bozza del 12/11/2026. I valori segnati `?` nel documento sono in da_confermare.
BOZZA_LIVE = {
    "bozza": True,
    "rischio": {"conto_min": 100000, "dd_stop_programma_pct": 15, "dd_book_p95_12m_max_pct": 7.5,
                "trade_peggiore_max_pct": 0.5, "giorno_peggiore_book_max_pct": 1.5,
                "costi_fissi_max_pct_anno": 2},
    "edge": {"t_min": 2.5, "edge_lordo_min_x_costo": 4, "peggiori_12m_min_frazione_anno_medio": -0.5,
             "anni_negativi_max": 1, "anni_min": 5, "trade_min": 200},
    "fragilita": {"vicinato_pct": 20, "vicinato_t_min": 1.5, "costi_x": 2, "due_meta_positive": True},
    "fuori_campione": {"riserva_dal": "2026-07-01", "t_min": 1.5, "avg_min_frazione_is": 0.5, "dd_max_x_is": 1.5},
    "forward": {"trade_min": 30, "mesi_min": 3, "replica_trade_min_pct": 90, "replica_net_tolleranza_pct": 10},
    "scalini": {"frazioni": [1 / 3, 2 / 3, 1.0], "trade_per_scalino": 30},
    "spegnimento": {"avg_ultimi_n_trade": 50, "avg_min": 0},
    "da_confermare": [
        "rischio.dd_book_p95_12m_max_pct", "rischio.trade_peggiore_max_pct",
        "rischio.giorno_peggiore_book_max_pct", "rischio.costi_fissi_max_pct_anno",
        "edge.t_min", "edge.edge_lordo_min_x_costo", "edge.peggiori_12m_min_frazione_anno_medio",
        "edge.anni_min", "edge.trade_min", "fragilita.vicinato_t_min",
        "fuori_campione.riserva_dal", "fuori_campione.t_min", "forward.trade_min",
        "scalini.trade_per_scalino", "spegnimento.avg_min",
    ],
}


def _num(v: str):
    return None if v.strip().lower() == "none" else float(v)


def _int(v: str):
    n = _num(v)
    return None if n is None else int(n)


def _data(v: str):
    return None if v.strip().lower() in ("none", "") else v.strip()


def leggi_prop_eval(path: Path) -> dict:
    """Come prop_sim.leggi_prop(), senza perdere i none."""
    cp = configparser.ConfigParser(inline_comment_prefixes=("#",), interpolation=None)
    cp.read(path, encoding="utf8")
    out = {}
    for s in cp.sections():
        c = cp[s]
        out[s] = {
            "nome": c["nome"], "conto": _num(c["conto"]), "target": _num(c["target"]), "mll": _num(c["mll"]),
            "trailing": c["trailing"].strip().lower(), "lock_sopra_conto": _num(c["lock_sopra_conto"]),
            "consistency": _num(c["consistency"]), "dll": _num(c["dll"]),
            "dll_tipo": c.get("dll_tipo", "soft").strip().lower(),
            "giorni_max": _int(c["giorni_max"]) or 0, "min_giorni": _int(c.get("min_giorni", "0")) or 0,
            "target_fase2": _num(c.get("target_fase2", "0")) or 0.0,
            "costo_tentativo": _num(c["costo_tentativo"]), "attivazione": _num(c["attivazione"]),
            "comm_micro_rt": _num(c["comm_micro_rt"]),
            "comm_rt": {k[5:-3].upper(): _num(v) for k, v in c.items()
                        if k.startswith("comm_") and k.endswith("_rt") and k != "comm_micro_rt"},
            "automazione": c.get("automazione", "none").strip().lower(), "max_micro": _int(c["max_micro"]),
            "fonte": c.get("fonte", ""), "verificato": _data(c.get("verificato", "none")),
        }
    return {"programmi": out}


def leggi_prop_funded(path: Path) -> dict:
    cp = configparser.ConfigParser(inline_comment_prefixes=None, interpolation=None)
    cp.read(path, encoding="utf8")
    out = {}
    for s in cp.sections():
        c = cp[s]
        r = {k: float(c[k]) for k in ("conto", "mll", "lock_sopra_conto", "lock_oltre", "dll", "giorno_min",
                                      "payout_min", "payout_max", "payout_quota", "split", "consistency")}
        r |= {"giorni_qual": int(float(c["giorni_qual"])), "payout_n": int(float(c["payout_n"])),
              "nome": c["nome"], "scaling": _data(c.get("scaling", "none")), "fonte": c.get("fonte", ""),
              "verificato": _data(c.get("verificato", "none"))}
        out[s] = r
    return {"programmi": out}


def leggi_pipeline_prop(status: Path) -> dict:
    stage = [{"id": s["id"], "nome": s["name"], "breve": s["short"], "gate": s["gate"]}
             for s in json.loads(status.read_text())["stages"]]
    return SOGLIE_PROP | {"stage": stage}


def _commit(path: Path) -> str:
    """Il commit da cui viene il file, e se il file ha modifiche non committate."""
    try:
        sha = subprocess.run(["git", "-C", str(path.parent), "log", "-1", "--format=%h", "--", path.name],
                             capture_output=True, text=True, check=True).stdout.strip()
        sporco = subprocess.run(["git", "-C", str(path.parent), "status", "--porcelain", "--", path.name],
                                capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "fuori da git"
    return (sha or "mai committato") + (" + modifiche non committate" if sporco else "")


def semi(lab: Path) -> list[tuple[str, dict, str, str, str | None]]:
    """(tipo, corpo, nota, origine, testo d'origine) nell'ordine giusto: prop_eval prima di pipeline_prop."""
    rel = lambda p: f"{p.relative_to(lab)} @ {_commit(p)}"
    per = SEMI / "perimetro_v1_2026-11-30.yaml"
    ev, fu, st, li = SEMI / "prop_firms.ini", SEMI / "prop_funded.ini", SEMI / "pipeline_status.json", SEMI / "pipeline_live.md"
    codice = [SEMI.parent / "giudici" / f for f in ("check_report.py", "gate_marginale.py")]
    return [
        ("perimetro", yaml.safe_load(per.read_text()),
         "Prima versione: il perimetro.yaml del 30/11/2026 (oggi lab/semi/perimetro_v1_2026-11-30.yaml, seme storico). Storia nei commenti del file: errori standard prop "
         "da 3,0 a 2,229 il 18/11/2026, minimo $10 al giorno per micro tolto il 28/11/2026.",
         rel(per), per.read_text()),
        ("prop_eval", leggi_prop_eval(ev), "Prima versione: prop_firms.ini di multicharts.", rel(ev), ev.read_text()),
        ("prop_funded", leggi_prop_funded(fu), "Prima versione: prop_funded.ini di multicharts.", rel(fu), fu.read_text()),
        ("pipeline_prop", leggi_pipeline_prop(st), NOTA_PROP,
         "; ".join(rel(p) for p in [*codice, st]), None),
        ("pipeline_live", BOZZA_LIVE, "Prima versione: la bozza di pipeline_live.md di multicharts (12/11/2026).",
         rel(li), li.read_text()),
    ]


PASSI_COSTRUZIONE = [
    {"id": 0, "nome": "Spec", "breve": "Spec",
     "gate": "Ipotesi, regole, finestre e costi in SPEC.md, caricata e bloccata prima di qualsiasi report"},
    {"id": 1, "nome": "Meccanica", "breve": "S1",
     "gate": "1 contratto, 100 giorni: trade dove dice la SPEC, massimo al giorno, flat la sera, x10 identico"},
    {"id": 2, "nome": "In-sample", "breve": "IS",
     "gate": "report valido (simbolo, timeframe, date, costi). Nessuna soglia di edge: la decidono le verifiche"},
    {"id": 3, "nome": "Out-of-sample", "breve": "OOS",
     "gate": "una volta sola, report valido. Nessuna soglia di edge: la decidono le verifiche"},
    {"id": 4, "nome": "Verifica prop", "breve": "Prop",
     "gate": "passa da sola con la via A su IS e OOS, oppure se alza il pass rate del book (verifica_prop)"},
    {"id": 5, "nome": "Verifica live", "breve": "Live", "gate": "verifica_live: bozza, non ancora attiva"},
]


def derivati(pp: dict, pl: dict) -> list[tuple[str, dict, str]]:
    """I tipi della pipeline generale, dall'ultima pipeline_prop e pipeline_live."""
    return [
        ("pipeline", {"finestre": pp["finestre"], "stage": PASSI_COSTRUZIONE},
         "Pipeline generale (30/11/2026): la costruzione, senza destinazione e senza soglie di edge. "
         "Finestre dall'ultima pipeline_prop."),
        ("verifica_prop", {"via_a": pp["gate_is"], "gate_oos": pp["gate_oos"],
                           "trade_peggiore_per_micro_max": pp["via_b"]["trade_peggiore_per_micro_max"],
                           "gate_marginale": pp["gate_marginale"]},
         "Pipeline generale (30/11/2026): passa da sola con la via A (gate IS e OOS di pipeline_prop), oppure se "
         "alza il pass rate del book (gate marginale) con il trade peggiore entro il limite della via B. La soglia "
         "t della via B (k) non c'è più: decide il book."),
        ("verifica_live", pl, "Pipeline generale (30/11/2026): la bozza di pipeline_live. Non ancora attiva."),
    ]


COMMISSIONI_DA = "lucidflex_50k"


def semina(conn, lab: Path = TRADING_LAB) -> list[str]:
    fatte = []
    for tipo, corpo, nota, origine, testo in semi(lab):
        if impostazioni.ultima(conn, tipo) is not None:
            continue
        impostazioni.salva(conn, tipo, corpo, nota, autore="semina", base_versione=0,
                           origine=origine, origine_testo=testo)
        fatte.append(tipo)
    pp, pl = impostazioni.ultima(conn, "pipeline_prop"), impostazioni.ultima(conn, "pipeline_live")
    for tipo, corpo, nota in derivati(pp["corpo"], pl["corpo"]):
        if impostazioni.ultima(conn, tipo) is not None:
            continue
        impostazioni.salva(conn, tipo, corpo, nota, autore="semina", base_versione=0,
                           origine=f"pipeline_prop v{pp['versione']}, pipeline_live v{pl['versione']}")
        fatte.append(tipo)
    # 17/12/2026: i costi di base, finché Mario non li cambia, sono quelli di lucidflex_50k in prop_eval
    pe = impostazioni.ultima(conn, "prop_eval")
    if impostazioni.ultima(conn, "commissioni_base") is None and pe is not None \
            and COMMISSIONI_DA in pe["corpo"]["programmi"]:
        lf = pe["corpo"]["programmi"][COMMISSIONI_DA]
        impostazioni.salva(conn, "commissioni_base", {
            "comm_micro_rt": lf["comm_micro_rt"], "comm_rt": lf.get("comm_rt") or {},
            "fonte": f"i costi di {COMMISSIONI_DA} in prop_eval v{pe['versione']}"},
            f"Prima versione (17/12/2026): i costi del micro di {COMMISSIONI_DA}. Li usano il seed del Paperlab, la "
            "panchina e il modello in avanti, il confronto in avanti fuori dal book e il live; dentro un book "
            "valgono i costi della prop di quel book.", autore="semina", base_versione=0,
            origine=f"prop_eval v{pe['versione']}")
        fatte.append("commissioni_base")
    return fatte


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.semina", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trading-lab", type=Path, default=TRADING_LAB)
    a = ap.parse_args(argv)
    with db.connetti() as c:
        db.migra(c)
        fatte = semina(c, a.trading_lab)
        for tipo in impostazioni.TIPI:
            if tipo in impostazioni.CON_CHIAVE:         # una catena per prop: non si semina, lo decide Mario
                print(f"{tipo:14} {', '.join(f'{k} v{u['versione']}' for k, u in impostazioni.libri(c).items()) or '-'}")
                continue
            u = impostazioni.ultima(c, tipo)
            print(f"{tipo:14} v{u['versione'] if u else '-'}  {'seminata ora' if tipo in fatte else 'già presente'}"
                  f"  {u['origine'] if u else ''}")


if __name__ == "__main__":
    main()

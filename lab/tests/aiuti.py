"""Quello che i cancelli (lab/cancelli.py) vogliono prima di una run o di un report OOS, per i test che provano altro.

Non salta niente: la meccanica passa da run.chiedi e lascia le righe di una run vera; finto è solo il calcolo (molti
test girano su strategie che non potrebbero mai superare il troncamento). I cancelli e la meccanica vera si provano
in test_cancelli.py, e i test di flusso lanciano la meccanica vera.
"""
from __future__ import annotations

from lab import cancelli, run, strategie as st

PASSA = {"esito": "passa", "tagli": 8, "date_tagli": [], "non_coincidono": 0}


def meccanica(conn, slug: str, parametri: dict | None = None, versione: int | None = None,
              esito: str | None = "passa", giorno: str | None = None) -> int:
    """Chiede una meccanica e la chiude con `esito` di troncamento (None: finita senza il test). Ritorna l'id."""
    rid = run.chiedi(conn, slug, "meccanica", "mario", parametri, versione, giorno)["id"]
    # presa subito: il lavoratore del test non deve pescarla al posto della run in prova
    conn.execute("INSERT INTO run_presa (run_id, lavoratore) VALUES (%s, 'aiuto')", (rid,))
    metriche = {"trade": 1} | ({"troncamento": PASSA | {"esito": esito}} if esito else {})
    run._chiudi(conn, rid, {"ok": True, "metriche": metriche}, None, 0.0, [])
    return rid


def revisione(conn, slug: str, errori: int = 0, spec: int | None = None) -> dict:
    """La revisione del codice in vigore. Una strategia senza codice nel Lab riceve prima un EasyLanguage finto."""
    spec = spec or max(st.spec_bloccate(st.eventi(conn, slug)))
    py, el = (cancelli._in_vigore(conn, slug, x) for x in ("python", "easylanguage"))
    if not (py or el):
        st.carica_codice(conn, slug, "easylanguage", "Inputs: x(1);\n", f"{slug}.txt", spec, "agente")
    el = cancelli._in_vigore(conn, slug, "easylanguage")
    return cancelli.registra_revisione(conn, slug, spec, py and py["versione"], errori, 0, "revisione del test", "mario",
                                       el and el["versione"])

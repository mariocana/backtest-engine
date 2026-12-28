"""I due cancelli che il Lab impone prima di una run (le richieste nuove: quello che c'è già resta com'è).

1. Niente misura senza troncamento PASSA. misura, s1, is, griglia, ritardo e oos vogliono, sulla versione di
   codice python richiesta, una meccanica intera (senza --giorno, sul periodo del perimetro in vigore) fatta
   CON GLI STESSI PARAMETRI, e conta l'ultima. La meccanica si lancia sempre.
   - Un FALLISCE, con qualunque parametro, ferma quella versione di codice per sempre: si corregge il codice
     (una versione nuova). Un passa arrivato dopo, o con altri parametri, non lo copre.
   - NON VERIFICABILE si supera solo con la deroga di Mario, legata a quella run (quindi a quella versione e a
     quei parametri), con il motivo, nella catena. Mai se la versione ha già un FALLISCE.
   - Con una meccanica intera in coda o in corso sulla versione si aspetta: il suo esito non deve arrivare dopo
     che la run ha già occupato un posto nel tetto.

2. Niente OOS senza revisione critica. La run OOS vuole: il codice e la SPEC in vigore, una run `is` fatta su
   quel codice con gli stessi parametri (l'IS valido di un codice vecchio non basta) e l'ultima revisione di quel
   codice e di quella SPEC senza errori dimostrati aperti. Il report OOS di MultiCharts vuole la stessa revisione
   (anche sull'EasyLanguage in vigore) quando è lui ad aprire l'OOS; dopo l'OOS del motore è una replica e non
   chiede niente. Lo stesso per il report `book`, che ha solo trade dell'OOS: senza un report OOS già caricato (o
   l'OOS del motore) è lui ad aprirlo. I verdetti non cambiano.
"""
from __future__ import annotations

import json

import psycopg

from lab import catena, impostazioni, strategie
from lab.strategie import Doppione, NonTrovata, Rifiutata

CON_TRONCAMENTO = ("misura", "s1", "is", "griglia", "ritardo", "oos")
CLIENT = "python3 backtest-engine/lab/cliente.py"


def _par(p: dict) -> str:
    return "".join(f" {k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in sorted(p.items()))


def _comando(ruolo: str, resto: str) -> str:
    """Il giudice non lancia meccanica né is: il comando è per chi può."""
    return f"`{CLIENT} --ruolo {'agente' if ruolo == 'agente' else 'mario'} {resto}`"


def _in_vigore(conn: psycopg.Connection, slug: str, linguaggio: str) -> dict | None:
    try:
        return strategie.codice(conn, slug, linguaggio)
    except NonTrovata:
        return None


def _spec_in_vigore(conn: psycopg.Connection, slug: str) -> int | None:
    return max(strategie.spec_bloccate(strategie.eventi(conn, slug)), default=None)


# ---------------------------------------------------------------- 1. il troncamento

def _meccaniche(conn: psycopg.Connection, slug: str, versione: int) -> list[dict]:
    """Le meccaniche intere (senza --giorno) di una versione, dalla più vecchia."""
    out = []
    for rid, par, imp_v, esito, tronc in conn.execute(
            "SELECT r.id, r.parametri, r.impostazione_versione, e.esito, e.metriche -> 'troncamento' FROM run r "
            "LEFT JOIN run_esito e ON e.run_id = r.id WHERE r.slug = %s AND r.tipo = 'meccanica' "
            "AND r.codice_versione = %s ORDER BY r.id", (slug, versione)):
        if "__giorno__" not in par:
            out.append({"id": rid, "parametri": par, "perimetro": imp_v, "esito": esito,
                        "troncamento": (tronc or {}).get("esito") if esito == "fatta" else None})
    return out


def _fallita(mm: list[dict]) -> dict | None:
    return next((m for m in mm if m["troncamento"] == "fallisce"), None)


def _periodo(conn: psycopg.Connection, versione: int):
    return impostazioni.modello(conn, "perimetro", versione).misura.periodo


def _ultima_valida(conn: psycopg.Connection, mm: list[dict], parametri: dict) -> dict | None:
    ora = _periodo(conn, impostazioni.ultima(conn, "perimetro")["versione"])
    return next((m for m in reversed(mm) if m["troncamento"] and m["parametri"] == parametri
                 and _periodo(conn, m["perimetro"]) == ora), None)


def troncamento(conn: psycopg.Connection, slug: str, tipo: str, ruolo: str, k: dict, parametri: dict) -> dict:
    """Solleva Rifiutata se la run non può partire; altrimenti quello che va nella voce `run` della catena."""
    v = k["versione"]
    mm = _meccaniche(conn, slug, v)
    lancia = _comando(ruolo, f"run {slug} meccanica{_par(parametri)} --versione {v} --attendi")
    testa = f"{tipo} rifiutata: "
    if (f := _fallita(mm)) is not None:
        raise Rifiutata(f"{testa}il troncamento del codice python v{v} FALLISCE (run {f['id']}): guarda il futuro, "
                        "e non si scavalca. Si corregge il codice senza cambiare la regola, si ricarica (versione "
                        "nuova) e si lancia la sua meccanica")
    if (attesa := next((m for m in mm if m["esito"] is None), None)) is not None:
        raise Rifiutata(f"{testa}la meccanica del codice python v{v} è ancora in coda o in corso. Aspetta: "
                        + _comando(ruolo, f"run-leggi {attesa['id']} --attendi"))
    m = _ultima_valida(conn, mm, parametri)
    if m is None:
        chiesti = f" con i parametri{_par(parametri)}" if parametri else " senza parametri"
        raise Rifiutata(f"{testa}manca la meccanica intera del codice python v{v}{chiesti}, con il test di "
                        f"troncamento, sul periodo del perimetro in vigore. Lancia: {lancia}")
    if m["troncamento"] == "passa":
        return {"meccanica_run": m["id"]}
    for rid, par in conn.execute("SELECT d.id, r.parametri FROM deroga_troncamento d JOIN run r ON r.id = d.run_id "
                                 "WHERE d.slug = %s AND d.codice_versione = %s", (slug, v)):
        if par == parametri:
            return {"meccanica_run": m["id"], "deroga": rid}
    raise Rifiutata(f"{testa}il troncamento del codice python v{v} è NON VERIFICABILE (run {m['id']}). Serve la "
                    "deroga di Mario, solo dopo il suo sì in chat: "
                    + _comando("mario", f"deroga-troncamento {slug} {m['id']} --motivo \"...\""))


def deroga(conn: psycopg.Connection, slug: str, run_id: int, motivo: str, autore: str) -> dict:
    """La deroga di Mario a un troncamento «non verificabile» (il ruolo lo controlla l'API)."""
    if not motivo.strip():
        raise Rifiutata("serve un motivo")
    with conn.transaction():
        strategie._lock(conn, slug)
        s, _ = strategie._aperta(conn, slug, "una deroga")
        r = conn.execute("SELECT codice_versione, parametri FROM run WHERE id = %s AND slug = %s AND tipo = 'meccanica'",
                         (run_id, slug)).fetchone()
        if r is None:
            raise NonTrovata(f"{slug}: la run {run_id} non è una sua meccanica")
        v, par = r
        mm = _meccaniche(conn, slug, v)
        if (f := _fallita(mm)) is not None:
            raise Rifiutata(f"il troncamento del codice python v{v} FALLISCE (run {f['id']}): non si deroga")
        m = _ultima_valida(conn, mm, par)
        if m is None or m["id"] != run_id or m["troncamento"] != "non verificabile":
            raise Rifiutata(f"la deroga vale solo per l'ultima meccanica intera del codice v{v} con quei parametri, "
                            "quando è NON VERIFICABILE")
        if conn.execute("SELECT 1 FROM deroga_troncamento WHERE run_id = %s", (run_id,)).fetchone():
            raise Doppione(f"la run {run_id} ha già la deroga")
        (did,) = conn.execute("INSERT INTO deroga_troncamento (slug, run_id, codice_versione, motivo, autore) "
                              "VALUES (%s,%s,%s,%s,%s) RETURNING id",
                              (slug, run_id, v, motivo.strip(), autore)).fetchone()
        catena.aggiungi(conn, s["catena"], "deroga_troncamento", {
            "idea": slug, "deroga_id": did, "run_id": run_id, "codice_versione": v, "motivo": motivo.strip()})
    return {"id": did, "slug": slug, "run_id": run_id, "codice_versione": v, "parametri": par}


# ---------------------------------------------------------------- 2. la revisione critica

_COLS = ("id", "slug", "codice_versione", "el_versione", "spec_versione", "errori_aperti", "obiezioni", "testo",
         "sha256", "autore", "creata_il")


def revisioni(conn: psycopg.Connection, slug: str) -> list[dict]:
    strategie.strategia(conn, slug)
    return [dict(zip(_COLS, r), creata_il=r[-1].isoformat()) for r in conn.execute(
        f"SELECT {', '.join(_COLS)} FROM revisione WHERE slug = %s ORDER BY id", (slug,))]


def registra_revisione(conn: psycopg.Connection, slug: str, spec_versione: int, codice_versione: int | None,
                       errori_aperti: int, obiezioni: int, testo: str, autore: str,
                       el_versione: int | None = None) -> dict:
    """La revisione dice quale codice ha letto (lo dichiara chi registra: il codice può essere cambiato intanto).
    Senza el_versione l'EasyLanguage non è stato letto: basta per la run OOS del motore, non per il report OOS di
    MultiCharts. Il ruolo lo controlla l'API."""
    if errori_aperti < 0 or obiezioni < 0:
        raise Rifiutata("errori aperti e obiezioni non sono negativi")
    if not testo.strip():
        raise Rifiutata("serve il testo del revisore")
    with conn.transaction():
        strategie._lock(conn, slug)
        s, ev = strategie._aperta(conn, slug, "una revisione")
        strategie._spec_bloccata(ev, slug, spec_versione)
        if codice_versione is None and _in_vigore(conn, slug, "python"):
            raise Rifiutata("di' quale versione del codice python ha letto il revisore")
        for linguaggio, v in (("python", codice_versione), ("easylanguage", el_versione)):
            if v is None:
                continue
            k = strategie.codice(conn, slug, linguaggio, v)
            if k["spec_versione"] != spec_versione:
                raise Rifiutata(f"il codice {linguaggio} v{v} non è legato alla SPEC v{spec_versione}")
        if codice_versione is None and el_versione is None:
            raise Rifiutata(f"{slug} non ha codice nel Lab: non c'è niente da aver letto")
        h = strategie.sha(testo)
        (rid,) = conn.execute(
            "INSERT INTO revisione (slug, codice_versione, el_versione, spec_versione, errori_aperti, obiezioni, "
            "testo, sha256, autore) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
            (slug, codice_versione, el_versione, spec_versione, errori_aperti, obiezioni, testo, h, autore)).fetchone()
        # nella catena niente testo, e nomi di campo che l'agente non riceve (api.CAMPI_AGENTE)
        catena.aggiungi(conn, s["catena"], "revisione", {
            "idea": slug, "revisione_id": rid, "letto_python": codice_versione, "letto_easylanguage": el_versione,
            "letta_spec": spec_versione, "errori_aperti": errori_aperti, "obiezioni": obiezioni, "testo_sha256": h})
    return next(x for x in revisioni(conn, slug) if x["id"] == rid)


def _revisione_pulita(conn: psycopg.Connection, slug: str, cosa: str, spec: int, py: int | None,
                      el: int | None = None, con_el: bool = False) -> int:
    """L'ultima revisione di quel codice e di quella SPEC (con con_el anche di quell'EasyLanguage), senza errori."""
    r = conn.execute("SELECT id, errori_aperti, el_versione FROM revisione WHERE slug = %s AND spec_versione = %s "
                     "AND codice_versione IS NOT DISTINCT FROM %s::integer ORDER BY id DESC LIMIT 1",
                     (slug, spec, py)).fetchone()
    letto = " e ".join(f"{n} v{v}" for n, v in (("python", py), ("EasyLanguage", el if con_el else None)) if v)
    if r is None or (con_el and r[2] != el):
        registra = (f"revisione-registra {slug} -" + (f" --codice {py}" if py else "") + (f" --el {el}" if con_el and el else "")
                    + f" --spec {spec} --errori <n> --obiezioni <m>")
        raise Rifiutata(f"{cosa}: manca la revisione critica del codice {letto} con la SPEC v{spec}. Il pacchetto: "
                        f"{_comando('mario', f'revisione {slug}')}, il revisore, poi "
                        f"{_comando('mario', registra)}")
    if r[1]:
        raise Rifiutata(f"{cosa}: l'ultima revisione (#{r[0]}) del codice {letto} ha {r[1]} errori dimostrati aperti. "
                        "Si correggono, poi run `is` sul codice corretto e una revisione nuova")
    return r[0]


def _is_sul_codice(conn: psycopg.Connection, slug: str, cosa: str, versione: int, parametri: dict | None) -> None:
    """Una run `is` fatta su quella versione (e, se `parametri` non è None, con gli stessi parametri)."""
    for (par,) in conn.execute("SELECT r.parametri FROM run r JOIN run_esito e ON e.run_id = r.id WHERE r.slug = %s "
                               "AND r.tipo = 'is' AND r.codice_versione = %s AND e.esito = 'fatta'", (slug, versione)):
        if parametri is None or par == parametri:
            return
    raise Rifiutata(f"{cosa}: non c'è una run `is` fatta sul codice python v{versione}"
                    + (" con gli stessi parametri" if parametri is not None else "")
                    + ". L'IS giudicato resta il verdetto, ma sul codice in vigore va rigirato: "
                    + _comando("mario", f"run {slug} is{_par(parametri or {})} --attendi"))


def oos_motore(conn: psycopg.Connection, slug: str, k: dict, parametri: dict) -> dict:
    cosa = "oos rifiutato"
    py = strategie.codice(conn, slug, "python")["versione"]
    spec = _spec_in_vigore(conn, slug)
    if k["versione"] != py:
        raise Rifiutata(f"{cosa}: l'OOS si gira solo sul codice python in vigore (v{py}), non sul v{k['versione']}")
    if k["doc_versione"] != spec:
        raise Rifiutata(f"{cosa}: il codice python v{py} è legato alla SPEC v{k['doc_versione']}, in vigore c'è la "
                        f"v{spec}: va caricato il codice di quella")
    _is_sul_codice(conn, slug, cosa, py, parametri)
    return {"revisione": _revisione_pulita(conn, slug, cosa, spec, py)}


def oos_visto_dal_motore(conn: psycopg.Connection, slug: str) -> bool:
    """L'OOS del motore è già stato guardato: un report del motore, o una run fatta o che ha calcolato."""
    return conn.execute(
        "SELECT 1 FROM report WHERE slug = %s AND fase = 'oos' AND fonte = 'motore' UNION ALL "
        "SELECT 1 FROM run r JOIN run_esito e ON e.run_id = r.id WHERE r.slug = %s AND r.tipo = 'oos' "
        "AND (e.esito = 'fatta' OR e.metriche IS NOT NULL AND e.metriche <> 'null'::jsonb) LIMIT 1",
        (slug, slug)).fetchone() is not None


def oos_caricato(conn: psycopg.Connection, slug: str) -> bool:
    """C'è già un report OOS: l'OOS è aperto."""
    return conn.execute("SELECT 1 FROM report WHERE slug = %s AND fase = 'oos' LIMIT 1", (slug,)).fetchone() is not None


def oos_multicharts(conn: psycopg.Connection, slug: str, spec_versione: int, fase: str = "oos") -> None:
    """Il report OOS (o book: i suoi trade sono tutti nell'OOS) caricato a mano quando è lui che apre l'OOS."""
    from lab import verdetti
    if oos_visto_dal_motore(conn, slug):
        return
    cosa = f"report {fase.upper() if fase == 'oos' else fase} rifiutato"
    spec = _spec_in_vigore(conn, slug)
    if spec_versione != spec:
        raise Rifiutata(f"{cosa}: è sulla SPEC v{spec_versione}, in vigore c'è la v{spec}")
    py, el = (_in_vigore(conn, slug, x) for x in ("python", "easylanguage"))
    if not (py or el):
        raise Rifiutata(f"{cosa}: {slug} non ha codice nel Lab, quindi nessuna revisione critica. Prima si carica "
                        "il codice che ha prodotto il report, poi la revisione")
    py, el = py and py["versione"], el and el["versione"]
    # l'IS giudicato su un report del motore: sul codice in vigore va rigirato. Un IS giudicato su MultiCharts
    # (dati che il motore non ha) non si può rigirare qui
    v = verdetti.finale(conn, slug, "is")
    if py and v and conn.execute(
            "SELECT 1 FROM giudizio g JOIN report r ON r.id = g.report_id WHERE g.id = %s AND r.fonte = 'motore'",
            (v["giudizio_id"],)).fetchone():
        _is_sul_codice(conn, slug, cosa, py, None)
    _revisione_pulita(conn, slug, cosa, spec, py, el, con_el=True)

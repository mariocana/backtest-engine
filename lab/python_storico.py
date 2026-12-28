"""Il Python del motore per una strategia dello storico, solo se replica MultiCharts.

    python -m lab.python_storico <slug> --da <chiave di strategie/__init__.py> [--prova]
    python -m lab.python_storico <slug> --torna-a <versione> [--prova]

Lo storico è un archivio: SPEC, EasyLanguage e report restano come sono e `carica_codice` lo rifiuta.
L'eccezione, stretta, è il Python del motore, che serve al modello in avanti (PIANO-LIVE.md, fase 1). Entra
solo se, girato nel processo separato delle run, ritrova i trade dei report MultiCharts rappresentativi della
strategia, quelli che lab.py aveva giudicato (strategie.rappresentativi): l'IS sempre, l'OOS se c'è. Almeno il
90% dei trade e il netto entro il 10%, come la replica (verdetti.confronta). Dal 15/12/2026 (Mario): una variante
sola, quella dei rappresentativi, e l'IS da solo se la strategia non è arrivata all'OOS; prima servivano tutti i
report MC IS e OOS, che con le varianti (A/B, base/filtrata, mercati diversi) un codice solo non può rifare.
Si lega alla SPEC v1, quella dell'import; la voce "codice" della catena porta l'esito per report e il commit
del motore. Autore: lo storico.

`--torna-a` (28/12/2026) è il passo indietro: la storia non si cancella, quindi il testo di una versione già
entrata torna in vigore come versione nuova, con l'esito della replica com'è, anche "non ok".

`registra_replica` (28/12/2026) registra la replica sul python **che c'è già**, senza versione né modello
nuovi: la chiede Mario o il giudice (`cliente.py replica-python <slug>`), l'esito lo calcola il Lab dai report.
È una voce "replica_python" della catena: non tocca verdetti, passo, `ferma` né giudizi.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

import psycopg

from lab import catena, run, storico, strategie, verdetti
from lab.strategie import NonTrovata, Rifiutata

AUTORE = storico.AUTORE


def _report_mc(conn: psycopg.Connection, slug: str) -> list[dict]:
    """I report rappresentativi IS e OOS (quelli che ci sono), solo se di MultiCharts."""
    rapp = strategie.rappresentativi(conn, slug, strategie.eventi(conn, slug))
    reps = [strategie.report(conn, rapp[f]) for f in ("is", "oos") if rapp.get(f)]
    return [r for r in reps if r.get("fonte", "mc") == "mc"]


def prova(conn: psycopg.Connection, slug: str, testo: str, motore: dict, visto: dict | None = None) -> list[dict]:
    """La replica su ogni report MC IS e OOS: una riga per report, niente scritto. visto: se c'è, ci finiscono
    l'impronta dei dati e gli input usati dal motore."""
    s = strategie.strategia(conn, slug)
    if s["catena"] != "storico":
        raise Rifiutata(f"{slug} non è nello storico: il python si carica con carica_codice, come sempre")
    motore = strategie.controlla_python(testo, motore)
    reps = _report_mc(conn, slug)
    if "is" not in {r["fase"] for r in reps}:
        raise Rifiutata(f"{slug}: serve almeno il report MultiCharts IS rappresentativo per la replica, ci sono "
                        f"{[r['nome_file'] for r in reps]}")
    righe = []
    for r in reps:
        mc = [t for t in r["trade"] if t["t_out"]]
        al = mc[-1]["t_out"][:10]
        if motore.get("notte"):      # chi tiene la notte puo' avere l'ultimo trade aperto oltre la fine del report:
            al = (dt.date.fromisoformat(al) + dt.timedelta(days=10)).isoformat()   # il confronto taglia alla fine
        req = {"tipo": "replica", "codice": testo, "motore": motore, "parametri": {}, "nome": slug,
               "dal": mc[0]["t_in"][:10], "al": al, "s1_giorni": None,
               "memoria_max": run.MEMORIA_MAX}
        ris, impronta, _ = run.in_processo(req, motore["simbolo"], f"storico_{slug}_")
        if not ris.get("ok"):
            raise Rifiutata(f"{r['nome_file']}: il motore non è partito: {ris.get('errore')}")
        if visto is not None:
            visto.update(dati=impronta, parametri=ris.get("parametri"))
        c = verdetti.confronta(ris["trade"], r["trade"])
        # il motore deve arrivare fino in fondo al report: fino al giorno dell'ultimo ingresso di MC (l'uscita
        # puo' cadere dopo: VB8 il 24/12/2024 entra e MC tiene fino al 25, il motore intraday chiude il 24)
        ultimo = max((t["t_in"] for t in ris["trade"]), default="")[:10]
        copre = ultimo >= mc[-1]["t_in"][:10]
        righe.append({"report_id": r["id"], "nome_file": r["nome_file"], "fase": r["fase"], "fine": c["fine"],
                      "trade_mc": len(c["mc"]), "trade_motore": len(c["py"]), "in_comune": len(c["comuni"]),
                      "quota": round(c["quota"], 4), "scarto": None if c["scarto"] is None else round(c["scarto"], 4),
                      "copre_tutto": copre, "ok": c["ok"] and copre})
    return righe


def attacca(conn: psycopg.Connection, slug: str, testo: str, nome_file: str, motore: dict) -> dict:
    _diverso(conn, slug, testo, motore)
    righe = prova(conn, slug, testo, motore)
    male = [r for r in righe if not r["ok"]]
    if male:
        raise Rifiutata(f"{slug}: la replica non torna su " + ", ".join(
            f"{r['nome_file']} (" + ("" if r["copre_tutto"] else "si ferma al " + r["fine"] + ", ")
            + f"{100 * r['quota']:.1f}% dei trade, scarto "
            + (f"{100 * r['scarto']:+.1f}%" if r["scarto"] is not None else "non calcolabile") + ")" for r in male))
    return _nuova_versione(conn, slug, testo, nome_file, motore, righe,
                           "python del motore su una strategia dello storico, con la replica di MultiCharts "
                           "sui report rappresentativi")


def torna_a(conn: psycopg.Connection, slug: str, versione: int) -> dict:
    """Il testo di una versione già entrata torna in vigore come versione nuova, con la replica com'è."""
    k = strategie.codice(conn, slug, "python", versione)
    _diverso(conn, slug, k["testo"], k["motore"])
    righe = prova(conn, slug, k["testo"], k["motore"])
    return _nuova_versione(conn, slug, k["testo"], k["nome_file"], k["motore"], righe,
                           f"ritorno al python v{versione}")


def _diverso(conn: psycopg.Connection, slug: str, testo: str, motore: dict) -> None:
    """Lo stesso codice con gli stessi dati del motore non entra due volte: farebbe solo un modello nuovo."""
    try:
        k = strategie.codice(conn, slug, "python")
    except NonTrovata:
        return
    if k["testo"] == testo and k["motore"] == strategie.controlla_python(testo, motore):
        raise Rifiutata(f"{slug}: è già il python in vigore (v{k['versione']})")


def _nuova_versione(conn: psycopg.Connection, slug: str, testo: str, nome_file: str, motore: dict,
                    righe: list[dict], perche: str) -> dict:
    motore = strategie.controlla_python(testo, motore)
    with conn.transaction():
        strategie._lock(conn, slug)
        s, _ = strategie._aperta(conn, slug, "il python", archivio_ok=True)
        (n,) = conn.execute("SELECT coalesce(max(versione), 0) + 1 FROM codice WHERE slug = %s AND linguaggio = "
                            "'python'", (slug,)).fetchone()
        h = strategie.sha(testo)
        conn.execute("INSERT INTO codice (slug, linguaggio, versione, nome_file, testo, sha256, doc_tipo, doc_versione, "
                     "motore, autore) VALUES (%s,'python',%s,%s,%s,%s,'spec',1,%s,%s)",
                     (slug, n, nome_file, testo, h, json.dumps(motore), AUTORE))
        catena.aggiungi(conn, s["catena"], "codice", {
            "idea": slug, "linguaggio": "python", "versione": n, "sha256": h, "spec_versione": 1,
            "eccezione": perche, "commit_motore": run._commit_motore(), "motore": motore, "replica": righe})
    return strategie.codice(conn, slug, "python", n)


def registra_replica(conn: psycopg.Connection, slug: str, autore: str) -> dict:
    """La replica sul python in vigore, registrata qualunque sia l'esito. Il motore gira fuori da ogni
    transazione; se intanto il python è cambiato, o il motore non parte, non si scrive niente."""
    k = strategie.codice(conn, slug, "python")
    visto: dict = {}
    righe = prova(conn, slug, k["testo"], k["motore"], visto)
    esito = "ok" if all(r["ok"] for r in righe) else "non ok"
    with conn.transaction():
        strategie._lock(conn, slug)
        s = strategie.strategia(conn, slug)
        if strategie.codice(conn, slug, "python")["versione"] != k["versione"]:
            raise Rifiutata(f"{slug}: il python è cambiato mentre girava la replica: va richiesta di nuovo")
        catena.aggiungi(conn, s["catena"], "replica_python", {
            "idea": slug, "versione": k["versione"], "sha256": k["sha256"], "esito": esito, "autore": autore,
            "replica": righe, "commit_motore": run._commit_motore(), **visto})
    return {"slug": slug, "versione": k["versione"], "esito": esito, "report": righe}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.python_storico", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    da = ap.add_mutually_exclusive_group(required=True)
    da.add_argument("--da", help="la chiave della strategia in backtest-engine/strategie/__init__.py")
    da.add_argument("--torna-a", type=int, help="la versione del python da rimettere in vigore (versione nuova)")
    ap.add_argument("--prova", action="store_true", help="fa la replica e non scrive niente")
    a = ap.parse_args(argv)
    from lab import db
    from lab.cliente import motore_da_registro
    with db.connetti() as c:
        try:
            if a.torna_a is not None:
                vecchia = strategie.codice(c, a.slug, "python", a.torna_a)
                motore, testo = vecchia["motore"], vecchia["testo"]
            else:
                motore, py = motore_da_registro(a.da)
                testo = py.read_text(encoding="utf8")
            if a.prova:
                for r in prova(c, a.slug, testo, motore):
                    print(json.dumps(r, ensure_ascii=False))
                return
            k = torna_a(c, a.slug, a.torna_a) if a.torna_a is not None else attacca(c, a.slug, testo, py.name, motore)
        except Rifiutata as e:
            raise SystemExit(f"rifiutato: {e}") from None
    print(f"{a.slug}: python v{k['versione']} ({k['nome_file']}) attaccato")


if __name__ == "__main__":
    sys.exit(main())

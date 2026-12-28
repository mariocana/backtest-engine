"""I due cancelli (lab/cancelli.py): niente misura senza troncamento PASSA, niente OOS senza revisione critica."""
import datetime as dt
import shutil

import psycopg
import pytest

from lab import cancelli, catena, cliente, db, impostazioni, run, strategie as st, verdetti
from lab.semina import TRADING_LAB, semina
from lab.tests import aiuti
from lab.tests.test_cliente import lab as cli
from lab.tests.test_cliente import lab_url  # noqa: F401  (fixture)
from lab.tests.test_run import MOTORE, STRATEGIA, _spec, dati, lab  # noqa: F401  (fixture)
from lab.tests.test_strategie import xlsx

CON_SPEC = [("s1", "agente"), ("is", "mario"), ("griglia", "giudice"), ("ritardo", "giudice")]
GRIGLIA = 'SPEC\n\n```griglia\n{"ExitTime": [1300, 1400]}\n```\n'


def _is_valido(monkeypatch):
    monkeypatch.setattr(verdetti, "finale", lambda c, slug, fase: {"esito": "valido", "giudizio_id": 0}
                        if fase == "is" else None)


def _spec_griglia(conn):
    st.scrivi_documento(conn, "prova_run", "spec", GRIGLIA, "agente")
    v = st.documento(conn, "prova_run", "spec")["versione"]
    st.blocca_spec(conn, "prova_run", v)
    return st.carica_codice(conn, "prova_run", "python", STRATEGIA, "prova.py", v, "agente", MOTORE)


def _quante(conn):
    return (conn.execute("SELECT count(*) FROM run").fetchone()[0], len(catena.voci(conn, "registro")))


def _rifiutata(conn, tipo, ruolo="mario", match="", parametri=None, versione=None, slug="prova_run"):
    """Il rifiuto non lascia niente: né run né voce nella catena."""
    prima = _quante(conn)
    with pytest.raises(st.Rifiutata, match=match) as e:
        run.chiedi(conn, slug, tipo, ruolo, parametri, versione)
    assert _quante(conn) == prima
    return str(e.value)


def _is_fatta(conn, parametri=None):
    """Una run `is` chiusa senza calcolare (finto solo il risultato)."""
    rid = run.chiedi(conn, "prova_run", "is", "mario", parametri)["id"]
    conn.execute("INSERT INTO run_presa (run_id, lavoratore) VALUES (%s, 't')", (rid,))
    run._chiudi(conn, rid, {"ok": True, "metriche": {"trade": 1}}, None, 0.0, [])
    return rid


# ---------------------------------------------------------------- troncamento

def test_misura_rifiutata_e_accettata_senza_toccare_il_tetto(lab):  # noqa: F811
    messaggio = _rifiutata(lab, "misura", "agente", "manca la meccanica intera del codice python v1")
    assert "cliente.py --ruolo agente run prova_run meccanica --versione 1 --attendi" in messaggio
    mese = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    assert run.idee_misurate_nel_mese(lab, "registro", mese) == {}
    aiuti.meccanica(lab, "prova_run")                       # la meccanica si lancia sempre
    assert run.chiedi(lab, "prova_run", "misura", "agente")["stato"] == "in coda"
    assert list(run.idee_misurate_nel_mese(lab, "registro", mese)) == ["prova_run"]
    voce = [v for v in catena.voci(lab, "registro") if v["kind"] == "run"][-1]
    assert voce["meccanica_run"] == 1


@pytest.mark.parametrize("tipo, ruolo", CON_SPEC)
def test_ogni_tipo_con_la_spec(lab, monkeypatch, tipo, ruolo):  # noqa: F811
    _is_valido(monkeypatch)
    _spec_griglia(lab)
    _rifiutata(lab, tipo, ruolo, f"{tipo} rifiutata: manca la meccanica")
    aiuti.meccanica(lab, "prova_run")
    assert run.chiedi(lab, "prova_run", tipo, ruolo)["stato"] == "in coda"


def test_la_meccanica_vera_apre_la_misura(lab):  # noqa: F811
    """Senza aiuti: la meccanica calcolata dal lavoratore, con il suo troncamento."""
    run.chiedi(lab, "prova_run", "meccanica", "agente")
    f = run.esegui_prossima(lab, "test")
    assert f["stato"] == "fatta" and f["metriche"]["troncamento"]["esito"] == "passa", f
    run.chiedi(lab, "prova_run", "misura", "agente")
    assert run.esegui_prossima(lab, "test")["stato"] == "fatta"


def test_una_versione_nuova_vuole_la_sua_meccanica(lab):  # noqa: F811
    aiuti.meccanica(lab, "prova_run")
    st.carica_codice(lab, "prova_run", "python", STRATEGIA + "\n# v2\n", "p.py", None, "agente", MOTORE,
                     ipotesi_versione=1)
    _rifiutata(lab, "misura", match="codice python v2")
    run.chiedi(lab, "prova_run", "misura", "mario", codice_versione=1)          # la v1 ha la sua
    aiuti.meccanica(lab, "prova_run")
    run.chiedi(lab, "prova_run", "misura", "mario")


def test_meccanica_di_un_giorno_in_errore_o_senza_test_non_conta(lab):  # noqa: F811
    aiuti.meccanica(lab, "prova_run", giorno="2024-01-03")
    _rifiutata(lab, "misura", match="manca la meccanica intera")
    aiuti.meccanica(lab, "prova_run", esito=None)                               # girata prima del test
    _rifiutata(lab, "misura", match="manca la meccanica intera")
    aiuti.meccanica(lab, "prova_run")
    rid = run.chiedi(lab, "prova_run", "meccanica", "mario")["id"]
    _rifiutata(lab, "misura", match=f"in coda o in corso.*run-leggi {rid}")      # si aspetta il suo esito
    lab.execute("INSERT INTO run_presa (run_id, lavoratore) VALUES (%s, 't')", (rid,))
    run._chiudi(lab, rid, {"ok": False, "errore": "oltre 1800 s"}, None, 0.0, [])
    run.chiedi(lab, "prova_run", "misura", "mario")                             # conta l'ultima valida
    aiuti.meccanica(lab, "prova_run", esito="non verificabile")                 # e l'ultima valida è questa
    _rifiutata(lab, "misura", match="NON VERIFICABILE")


def test_il_periodo_del_perimetro_cambiato_vuole_una_meccanica_nuova(lab):  # noqa: F811
    aiuti.meccanica(lab, "prova_run")
    per = impostazioni.ultima(lab, "perimetro")
    misura = per["corpo"]["misura"] | {"periodo": ["2021-01-01", "2024-12-31"]}
    impostazioni.salva(lab, "perimetro", per["corpo"] | {"misura": misura}, "periodo", "mario", per["versione"])
    _rifiutata(lab, "misura", match="sul periodo del perimetro in vigore")


def test_i_parametri_sono_quelli_della_meccanica(lab):  # noqa: F811
    aiuti.meccanica(lab, "prova_run")
    messaggio = _rifiutata(lab, "misura", match="con i parametri ExitTime=1200", parametri={"ExitTime": 1200})
    assert "run prova_run meccanica ExitTime=1200 --versione 1" in messaggio
    aiuti.meccanica(lab, "prova_run", {"ExitTime": 1200})
    run.chiedi(lab, "prova_run", "misura", "mario", {"ExitTime": 1200})
    run.chiedi(lab, "prova_run", "misura", "mario")                             # quella senza parametri vale ancora


def test_fallisce_non_si_scavalca(lab):  # noqa: F811
    rotta = aiuti.meccanica(lab, "prova_run", esito="fallisce")
    _rifiutata(lab, "misura", match=f"FALLISCE \\(run {rotta}\\)")
    with pytest.raises(st.Rifiutata, match="non si deroga"):
        cancelli.deroga(lab, "prova_run", rotta, "lenta", "mario")
    # né rilanciando, né con altri parametri
    aiuti.meccanica(lab, "prova_run")
    aiuti.meccanica(lab, "prova_run", {"ExitTime": 1200})
    lenta = aiuti.meccanica(lab, "prova_run", esito="non verificabile")
    for par in (None, {"ExitTime": 1200}):
        _rifiutata(lab, "misura", match="FALLISCE", parametri=par)
    with pytest.raises(st.Rifiutata, match="non si deroga"):
        cancelli.deroga(lab, "prova_run", lenta, "lenta", "mario")
    # il codice corretto è una versione nuova
    st.carica_codice(lab, "prova_run", "python", STRATEGIA + "\n# corretto\n", "p.py", None, "agente", MOTORE,
                     ipotesi_versione=1)
    aiuti.meccanica(lab, "prova_run")
    run.chiedi(lab, "prova_run", "misura", "mario")


def test_non_verificabile_con_e_senza_deroga(lab):  # noqa: F811
    lenta = aiuti.meccanica(lab, "prova_run", esito="non verificabile")
    messaggio = _rifiutata(lab, "misura", "agente", "NON VERIFICABILE")
    assert f"--ruolo mario deroga-troncamento prova_run {lenta}" in messaggio and "sì in chat" in messaggio
    with pytest.raises(st.Rifiutata, match="motivo"):
        cancelli.deroga(lab, "prova_run", lenta, "  ", "mario")
    with pytest.raises(st.NonTrovata):
        cancelli.deroga(lab, "prova_run", 999, "lenta", "mario")
    cancelli.deroga(lab, "prova_run", lenta, "troppo lenta per i tagli", "mario")
    with pytest.raises(st.Doppione):
        cancelli.deroga(lab, "prova_run", lenta, "di nuovo", "mario")
    voce = catena.voci(lab, "registro")[-1]
    assert voce["kind"] == "deroga_troncamento" and voce["codice_versione"] == 1 and voce["motivo"]
    run.chiedi(lab, "prova_run", "misura", "agente")
    assert "deroga" in [v for v in catena.voci(lab, "registro") if v["kind"] == "run"][-1]
    # vale per quella versione e quei parametri
    aiuti.meccanica(lab, "prova_run", {"ExitTime": 1200}, esito="non verificabile")
    _rifiutata(lab, "misura", match="NON VERIFICABILE", parametri={"ExitTime": 1200})
    st.carica_codice(lab, "prova_run", "python", STRATEGIA + "\n# v2\n", "p.py", None, "agente", MOTORE,
                     ipotesi_versione=1)
    aiuti.meccanica(lab, "prova_run", esito="non verificabile")
    _rifiutata(lab, "misura", match="NON VERIFICABILE")
    assert catena.verifica(lab, "registro")["ok"]


# ---------------------------------------------------------------- la revisione

def test_l_oos_vuole_codice_in_vigore_is_rifatto_e_revisione_pulita(lab, monkeypatch):  # noqa: F811
    _is_valido(monkeypatch)
    _spec(lab)
    aiuti.meccanica(lab, "prova_run")
    messaggio = _rifiutata(lab, "oos", "giudice", "non c'è una run `is` fatta sul codice python v2")
    assert "--ruolo mario run prova_run is --attendi" in messaggio
    _is_fatta(lab)
    messaggio = _rifiutata(lab, "oos", "giudice", "manca la revisione critica del codice python v2 con la SPEC v1")
    assert "revisione-registra prova_run - --codice 2 --spec 1" in messaggio
    aiuti.revisione(lab, "prova_run", errori=1)
    _rifiutata(lab, "oos", match="ha 1 errori dimostrati aperti")

    # il codice cambia: l'IS e la revisione del vecchio non bastano
    st.carica_codice(lab, "prova_run", "python", STRATEGIA + "\n# v3\n", "p.py", 1, "agente", MOTORE)
    aiuti.meccanica(lab, "prova_run")
    _rifiutata(lab, "oos", match="solo sul codice python in vigore", versione=2)
    _rifiutata(lab, "oos", match="run `is` fatta sul codice python v3")
    _is_fatta(lab)
    _rifiutata(lab, "oos", match="manca la revisione critica del codice python v3")
    aiuti.revisione(lab, "prova_run")
    # con parametri diversi da quelli dell'IS rigirato l'OOS non si apre
    aiuti.meccanica(lab, "prova_run", {"ExitTime": 1200})
    _rifiutata(lab, "oos", match="con gli stessi parametri", parametri={"ExitTime": 1200})
    aiuti.revisione(lab, "prova_run", errori=2)                                 # conta l'ultima
    _rifiutata(lab, "oos", match="ha 2 errori")
    aiuti.revisione(lab, "prova_run")
    assert run.chiedi(lab, "prova_run", "oos", "giudice")["stato"] == "in coda"
    assert catena.verifica(lab, "registro")["ok"]


def test_una_revisione_dice_cosa_ha_letto(lab):  # noqa: F811
    with pytest.raises(st.Rifiutata, match="non è bloccata"):
        cancelli.registra_revisione(lab, "prova_run", 1, 1, 0, 0, "t", "mario")
    _spec(lab)                                                                  # python v2 sulla SPEC
    for args, match in (((1, 1, 0, 0, "t"), "non è legato alla SPEC"), ((1, None, 0, 0, "t"), "quale versione"),
                        ((1, 2, -1, 0, "t"), "negativi"), ((1, 2, 0, 0, " "), "testo")):
        with pytest.raises(st.Rifiutata, match=match):
            cancelli.registra_revisione(lab, "prova_run", *args, "mario")
    r = cancelli.registra_revisione(lab, "prova_run", 1, 2, 0, 3, "OBIEZIONE-SEGRETA", "mario")
    assert (r["codice_versione"], r["spec_versione"], r["obiezioni"], r["autore"]) == (2, 1, 3, "mario")
    assert "OBIEZIONE-SEGRETA" not in str(catena.voci(lab, "registro"))         # il testo non è nella catena
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        lab.execute("UPDATE revisione SET errori_aperti = 0")


def test_alla_partenza_dalla_coda_l_oos_si_ricontrolla(lab, monkeypatch):  # noqa: F811
    _is_valido(monkeypatch)
    _spec(lab)
    aiuti.meccanica(lab, "prova_run")
    _is_fatta(lab)
    aiuti.revisione(lab, "prova_run")
    rid = run.chiedi(lab, "prova_run", "oos", "mario")["id"]
    aiuti.revisione(lab, "prova_run", errori=1)                                 # arriva mentre è in coda
    f = run.esegui_prossima(lab, "test")
    assert f["id"] == rid and f["stato"] == "errore" and "non partita" in f["errore"] and f["metriche"] is None
    aiuti.revisione(lab, "prova_run")
    run.chiedi(lab, "prova_run", "oos", "mario")                                # non era uno sguardo


def test_report_oos_di_multicharts(lab):  # noqa: F811
    k = _spec(lab)
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    trade = [(dt.datetime(2025, 2, 3, 9, 30), 1.0, dt.datetime(2025, 2, 3, 10, 0), 2.0, 20.0)]
    carica = lambda: st.carica_report(lab, "prova_run", "oos", k["doc_versione"], "oos.xlsx",
                                      xlsx(trade, export=ora), "mario")
    with pytest.raises(st.Rifiutata, match="manca la revisione critica"):
        carica()
    aiuti.revisione(lab, "prova_run", errori=1)
    with pytest.raises(st.Rifiutata, match="errori dimostrati aperti"):
        carica()
    aiuti.revisione(lab, "prova_run")
    st.carica_codice(lab, "prova_run", "easylanguage", "Inputs: x(1);\n", "p.txt", 1, "agente")
    with pytest.raises(st.Rifiutata, match="EasyLanguage v1"):                  # il report nasce da quel codice
        carica()
    assert lab.execute("SELECT count(*) FROM report").fetchone()[0] == 0
    aiuti.revisione(lab, "prova_run")
    assert carica()["fase"] == "oos"


def test_una_revisione_senza_easylanguage_non_copre_multicharts(lab, monkeypatch):  # noqa: F811
    """L'EasyLanguage non dichiarato non è stato letto: il server non lo riempie con quello in vigore."""
    _is_valido(monkeypatch)
    k = _spec(lab)
    st.carica_codice(lab, "prova_run", "easylanguage", "Inputs: x(1);\n", "p.txt", 1, "agente")
    aiuti.meccanica(lab, "prova_run")
    _is_fatta(lab)
    r = cancelli.registra_revisione(lab, "prova_run", 1, k["versione"], 0, 0, "solo il python", "mario")
    assert r["el_versione"] is None
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    trade = [(dt.datetime(2025, 2, 3, 9, 30), 1.0, dt.datetime(2025, 2, 3, 10, 0), 2.0, 20.0)]
    with pytest.raises(st.Rifiutata, match="EasyLanguage v1"):
        st.carica_report(lab, "prova_run", "oos", 1, "oos.xlsx", xlsx(trade, export=ora), "mario")
    assert run.chiedi(lab, "prova_run", "oos", "mario")["stato"] == "in coda"


def test_la_replica_dopo_l_oos_del_motore_non_chiede_revisione(lab):  # noqa: F811
    k = _spec(lab)
    rid = lab.execute("INSERT INTO run (slug, tipo, codice_versione, parametri, impostazione_tipo, impostazione_versione, "
                      "autore) VALUES ('prova_run', 'oos', %s, '{}', 'pipeline', 1, 'mario') RETURNING id",
                      (k["versione"],)).fetchone()[0]
    assert not cancelli.oos_visto_dal_motore(lab, "prova_run")                  # in coda: non ancora visto
    lab.execute("INSERT INTO run_esito (run_id, esito, metriche) VALUES (%s, 'fatta', '{\"trade\": 1}')", (rid,))
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    trade = [(dt.datetime(2025, 2, 3, 9, 30), 1.0, dt.datetime(2025, 2, 3, 10, 0), 2.0, 20.0)]
    st.carica_report(lab, "prova_run", "oos", k["doc_versione"], "replica.xlsx", xlsx(trade, export=ora), "mario")


def test_un_report_book_non_apre_l_oos_senza_revisione(lab):  # noqa: F811
    """Il report book ha solo trade dell'OOS: stesso cancello del report OOS (28/12/2026)."""
    k = _spec(lab)
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    trade = [(dt.datetime(2025, 2, 3, 9, 30), 1.0, dt.datetime(2025, 2, 3, 10, 0), 2.0, 20.0)]
    carica = lambda fase, nome: st.carica_report(lab, "prova_run", fase, k["doc_versione"], nome,
                                                 xlsx(trade, export=ora + dt.timedelta(seconds=len(nome))), "mario")
    with pytest.raises(st.Rifiutata, match="report book rifiutato: manca la revisione critica"):
        carica("book", "book.xlsx")
    aiuti.revisione(lab, "prova_run", errori=1)
    with pytest.raises(st.Rifiutata, match="errori dimostrati aperti"):
        carica("book", "book.xlsx")
    assert lab.execute("SELECT count(*) FROM report").fetchone()[0] == 0
    aiuti.revisione(lab, "prova_run")
    assert carica("book", "book.xlsx")["fase"] == "book"


def test_un_report_book_dopo_l_oos_non_chiede_revisione(lab):  # noqa: F811
    """A OOS già aperto (report OOS caricato) il book non apre niente."""
    k = _spec(lab)
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    trade = [(dt.datetime(2025, 2, 3, 9, 30), 1.0, dt.datetime(2025, 2, 3, 10, 0), 2.0, 20.0)]
    aiuti.revisione(lab, "prova_run")
    st.carica_report(lab, "prova_run", "oos", k["doc_versione"], "oos.xlsx", xlsx(trade, export=ora), "mario")
    aiuti.revisione(lab, "prova_run", errori=1)
    r = st.carica_report(lab, "prova_run", "book", k["doc_versione"], "book.xlsx",
                         xlsx(trade, export=ora + dt.timedelta(seconds=5)), "mario")
    assert r["fase"] == "book"


# ---------------------------------------------------------------- ruoli, API, client

def test_i_ruoli_dal_client(lab_url, tmp_path, monkeypatch):  # noqa: F811
    py, spec = tmp_path / "s.py", tmp_path / "SPEC.md"
    py.write_text(STRATEGIA)
    spec.write_text("REGOLA\n")
    cli("idea", "cancelli", "--titolo", "t", "--porta", "user", "--orizzonte", "intraday", "--mercato", "NQ")
    cli("documento", "cancelli", "spec", str(spec), ruolo="agente")
    cli("blocca", "cancelli", ruolo="agente")
    import json
    cli("codice", "cancelli", "python", str(py), "--spec", "1", "--motore", json.dumps(MOTORE), ruolo="agente")
    rc, out, err = cli("run", "cancelli", "misura", "--attendi", ruolo="agente")
    assert rc == 1 and "422: misura rifiutata: manca la meccanica" in err and not out
    assert cli("run-elenco", "cancelli")[1].strip().endswith("nessuna run")

    registra = ("revisione-registra", "cancelli", "-", "--codice", "1", "--spec", "1", "--errori", "0",
                "--obiezioni", "1")
    for ruolo in ("agente", "giudice"):
        rc, _, err = cli(*registra, ruolo=ruolo, stdin="TESTO-DEL-REVISORE")
        assert rc == 1 and "403" in err
        rc, _, err = cli("deroga-troncamento", "cancelli", "1", "--motivo", "x", ruolo=ruolo)
        assert rc == 1 and "403" in err
    rc, out, err = cli(*registra, stdin="TESTO-DEL-REVISORE")
    assert rc == 0 and "revisione #1 registrata · python v1 · SPEC v1 · errori aperti 0 · obiezioni 1" in out, err
    rc, out, err = cli("revisioni", "cancelli", ruolo="agente")
    assert rc == 1 and "403" in err and "TESTO" not in out
    assert "TESTO-DEL-REVISORE" in cli("revisioni", "cancelli", ruolo="giudice")[1]
    visto = cli("--json", "mostra", "cancelli", ruolo="agente")[1]
    assert "TESTO-DEL-REVISORE" not in visto and "errori_aperti" not in visto and "testo_sha256" not in visto

    rc, out, err = cli("run", "cancelli", "meccanica", "--attendi", ruolo="agente")
    assert rc == 0 and "troncamento: PASSA" in out, out + err
    rc, _, err = cli("deroga-troncamento", "cancelli", "1", "--motivo", "x")
    assert rc == 1 and "NON VERIFICABILE" in err
    rc, out, err = cli("deroga-troncamento", "nessuna", "1", "--motivo", "x")
    assert rc == 1 and "404" in err and "ancora" not in out                     # non è un Lab vecchio
    assert cli("run", "cancelli", "misura", "--attendi", ruolo="agente")[0] == 0


def test_un_lab_senza_i_cancelli_non_ferma_il_desk(lab_url, monkeypatch):  # noqa: F811
    """Il Lab non ancora ricostruito non ha le rotte: il client lo dice ed esce bene."""
    vero = cliente.post
    monkeypatch.setattr(cliente, "post", lambda a, p, c: vero(a, "/rotta-che-non-esiste", c))
    for argv in (("deroga-troncamento", "x", "1", "--motivo", "m"),
                 ("revisione-registra", "x", "-", "--spec", "1", "--codice", "1", "--errori", "0", "--obiezioni", "0")):
        rc, out, err = cli(*argv, stdin="t")
        assert rc == 0 and "questo Lab non ha ancora" in out, out + err


# ---------------------------------------------------------------- la migrazione

def test_la_027_su_un_database_con_dati(db_url, dati, tmp_path, monkeypatch):  # noqa: F811
    vecchie = tmp_path / "fino_alla_026"
    vecchie.mkdir()
    for f in db.MIGRAZIONI.glob("*.sql"):
        if f.name < "027":
            shutil.copy(f, vecchie)
    tutte = db.MIGRAZIONI
    with db.connetti(db_url) as c:
        monkeypatch.setattr(db, "MIGRAZIONI", vecchie)
        assert db.migra(c)[-1] == "026_ritardo"
        semina(c, TRADING_LAB)
        st.crea(c, "prova_run", "Prova", "user", "intraday", "NQ")
        _spec(c)
        c.execute("INSERT INTO run (slug, tipo, codice_versione, parametri, impostazione_tipo, impostazione_versione, "
                  "autore) VALUES ('prova_run', 'is', 1, '{}', 'pipeline', 1, 'mario')")
        catena.aggiungi(c, "registro", "run", {"idea": "prova_run", "run_id": 1, "tipo": "is", "codice_versione": 1})
        prima = (catena.voci(c, "registro"), st.indice(c, "prova_run"), run.elenco(c, "prova_run"))
        monkeypatch.setattr(db, "MIGRAZIONI", tutte)
        assert db.migra(c)[-1] == "027_cancelli"
        assert (catena.voci(c, "registro"), st.indice(c, "prova_run"), run.elenco(c, "prova_run")) == prima
        assert cancelli.revisioni(c, "prova_run") == []
        # una run chiesta prima dei cancelli gira com'era; una richiesta nuova no
        assert run.esegui_prossima(c, "test")["stato"] == "fatta"
        with pytest.raises(st.Rifiutata, match="manca la meccanica"):
            run.chiedi(c, "prova_run", "is", "mario")

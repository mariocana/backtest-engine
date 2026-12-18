"""Un book per ogni prop (17/12/2026): una catena di versioni per prop, la migrazione 023 che non rompe le catene firmate,
la vista con il t IS e OOS contro le soglie del perimetro, i costi di commissioni_base, il modello e il dal vivo per prop."""
import datetime as dt
import json
import shutil
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from lab import book, dal_vivo, db, impostazioni as imp, ingressi, modello, strategie as st
from lab.catena import GENESIS, entry_hash
from lab.semina import TRADING_LAB, semina
from lab.strategie import NonTrovata

M = "m" * 32


def _crea(conn, *slug):
    for s in slug:
        st.crea(conn, s, s.upper(), "user", "intraday", "NQ")


def _libro(prop, voci, giorno="2026-12-01"):
    return {"prop": prop, "deciso_il": giorno, "strategie": [{"slug": s, "micro": m} for s, m in voci]}


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    _crea(conn, "uno", "due", "tre")
    return conn


def test_una_catena_per_prop_ognuna_da_v1(lab):
    a = imp.salva(lab, "book", _libro("lucidflex_50k", [("uno", 1)]), "primo", "mario", 0)
    b = imp.salva(lab, "book", _libro("apex_50k_eod", [("uno", 2), ("due", 1)]), "primo di apex", "mario", 0)
    assert (a["versione"], b["versione"]) == (1, 1)
    c = imp.salva(lab, "book", _libro("apex_50k_eod", [("due", 1)]), "uno fuori", "mario", 1)
    assert c["versione"] == 2 and imp.ultima(lab, "book", "lucidflex_50k")["versione"] == 1
    assert imp.chiavi(lab, "book") == ["apex_50k_eod", "lucidflex_50k"]
    assert {k: v["versione"] for k, v in imp.libri(lab).items()} == {"apex_50k_eod": 2, "lucidflex_50k": 1}
    assert [x["versione"] for x in imp.storia(lab, "book", "apex_50k_eod")] == [1, 2]
    # la catena firmata: ogni prop la sua, e l'insieme
    assert imp.verifica(lab, "book", "apex_50k_eod")["ok"] and imp.verifica(lab, "book")["versioni"] == 3
    assert imp.verifica(lab, "book")["ok"]
    # base_versione è quella della catena della prop
    with pytest.raises(imp.Conflitto):
        imp.salva(lab, "book", _libro("apex_50k_eod", [("uno", 1)]), "vecchia", "mario", 1)
    with pytest.raises(imp.ErroreImpostazioni, match="serve la prop"):
        imp.ultima(lab, "book")
    with pytest.raises(imp.ErroreImpostazioni, match="non ha una chiave"):
        imp.ultima(lab, "perimetro", "lucidflex_50k")
    # nessuna prova d'ingresso né deroga: entra chi vuole Mario
    imp.salva(lab, "book", _libro("lucidflex_50k", [("uno", 1), ("tre", 3)]), "senza prove", "mario", 1)
    with pytest.raises(imp.Invalida, match="deroga"):
        imp.salva(lab, "book", {"prop": "lucidflex_50k", "deciso_il": "2026-12-01",
                                "strategie": [{"slug": "due", "micro": 1, "deroga": "x"}]}, "x", "mario", 2)
    # la prop sta in prop_eval, e prop_eval non può toglierne una che ha un book
    with pytest.raises(imp.RiferimentoMancante, match="non è una prop"):
        imp.salva(lab, "book", _libro("prop_che_non_c_e", [("uno", 1)]), "x", "mario", 0)
    pe = imp.ultima(lab, "prop_eval")
    senza = pe["corpo"] | {"programmi": {k: v for k, v in pe["corpo"]["programmi"].items() if k != "apex_50k_eod"}}
    with pytest.raises(imp.RiferimentoMancante, match="apex_50k_eod"):
        imp.salva(lab, "prop_eval", senza, "toglie apex", "mario", pe["versione"])


def test_api_del_book_con_la_chiave(lab, db_url, monkeypatch):
    for k, v in (("DATABASE_URL", db_url), ("LAB_TOKEN_MARIO", M), ("LAB_TOKEN_AGENTE", "a" * 32), ("LAB_WORKER", "0")):
        monkeypatch.setenv(k, v)
    from lab.api import app
    h = {"Authorization": f"Bearer {M}"}
    with TestClient(app) as c:
        r = c.post("/api/impostazioni/book", json={"corpo": _libro("apex_50k_eod", [("uno", 1)]), "nota": "x",
                                                   "base_versione": 0}, headers=h)
        assert r.status_code == 201 and r.json()["versione"] == 1
        assert c.get("/api/impostazioni/book", headers=h).status_code == 422          # serve la prop
        assert c.get("/api/impostazioni/book?chiave=apex_50k_eod", headers=h).json()["versione"] == 1
        assert c.get("/api/impostazioni/book?chiave=lucidflex_50k", headers=h).status_code == 404
        assert c.get("/api/impostazioni/book/versioni?chiave=apex_50k_eod", headers=h).json()["versioni"][0]["versione"] == 1
        el = {i["tipo"]: i for i in c.get("/api/impostazioni", headers=h).json()["impostazioni"]}
        assert el["book"]["libri"] == {"apex_50k_eod": 1} and el["commissioni_base"]["versione"] == 1
        el = c.get("/api/book", headers=h).json()["prop"]
        assert len(el) == 9 and {x["prop"]: x["book"] for x in el}["apex_50k_eod"] == {"versione": 1, "strategie": 1, "micro": 1.0}
        assert {x["prop"]: x["book"] for x in el}["lucidflex_50k"] is None
        assert c.get("/api/book/lucidflex_50k", headers=h).json()["versione"] is None
        assert c.get("/api/book/nessuna", headers=h).status_code == 404
        assert c.get("/api/book", headers={"Authorization": f"Bearer {'a' * 32}"}).status_code == 403


def test_la_vista_del_book_ha_il_t_is_e_oos_e_le_soglie_del_perimetro(lab, monkeypatch):
    imp.salva(lab, "book", _libro("lucidflex_50k", [("uno", 1), ("due", 2), ("tre", 1)]), "x", "mario", 0)
    p = imp.ultima(lab, "perimetro")
    dest = p["corpo"]["destinazioni"]
    imp.salva(lab, "perimetro", p["corpo"] | {"destinazioni": dest | {"prop": dest["prop"] | {"t_min": 1.65, "oos_t_min": 1.5}}},
              "le soglie t", "mario", p["versione"])
    t_min, oos_t_min = 1.65, 1.5                                              # lette dal perimetro, non dal codice
    fatti = {"uno": (100, 101), "due": (200, 201), "tre": (None, None)}      # (OOS, IS) di ogni voce
    monkeypatch.setattr(ingressi, "_oos_e_is", lambda c, slug: fatti[slug])
    t = {100: 3.2, 101: 2.9, 200: 1.0, 201: 1.4}                            # uno sopra su tutti e due, due sotto su tutti e due
    monkeypatch.setattr(ingressi, "_misura_report", lambda c, rid, tick_di: {"t": t[rid], "trade": 50})
    v = book.vista(lab, "lucidflex_50k")
    assert v["soglie"] == {"t_min": t_min, "oos_t_min": oos_t_min} and v["versione"] == 1
    r = {x["slug"]: x for x in v["strategie"]}
    assert (r["uno"]["t_oos"], r["uno"]["t_is"], r["uno"]["sotto_oos"], r["uno"]["sotto_is"]) == (3.2, 2.9, False, False)
    # due: OOS 1,0 < 1,5 e IS 1,4 < 1,65
    assert r["due"]["sotto_oos"] is True and r["due"]["sotto_is"] is True and r["due"]["micro"] == 2
    # tre: niente OOS né IS: nessun numero, nessuna colpa
    assert r["tre"]["t_is"] is None and r["tre"]["sotto_is"] is None and r["tre"]["nota_is"] == "manca"
    # una prop senza book: nessuna voce
    assert book.vista(lab, "apex_50k_eod")["strategie"] == [] and book.vista(lab, "apex_50k_eod")["versione"] is None
    with pytest.raises(NonTrovata):
        book.vista(lab, "nessuna")


def test_migrazione_023_non_rompe_le_catene_firmate(db_url, monkeypatch, tmp_path):
    """Le versioni 1 e 2 del book (prop nel corpo, `raw` senza chiave) restano valide e diventano la catena di lucidflex_50k;
    gli stati dal vivo dei modelli del book prendono la prop, quelli della panchina no."""
    vecchie = tmp_path / "mig"
    vecchie.mkdir()
    for f in sorted(db.MIGRAZIONI.glob("*.sql")):
        if f.stem < "023":
            shutil.copy(f, vecchie / f.name)
    nuove = db.MIGRAZIONI
    monkeypatch.setattr(db, "MIGRAZIONI", vecchie)
    with db.connetti(db_url) as c:
        db.migra(c)
        prev = GENESIS
        for n, voci in ((1, [("uno", 1)]), (2, [("uno", 1), ("due", 1)])):
            corpo = _libro("lucidflex_50k", voci, "2026-11-04") | {"attivo_dal": "2026-11-16"}
            rec = {"tipo": "book", "versione": n, "corpo": corpo, "nota": f"v{n}", "autore": "mario",
                   "creata_il": datetime.now(timezone.utc).isoformat(), "origine": None, "origine_testo_sha256": None,
                   "prev": prev}
            rec["hash"] = entry_hash(rec)
            c.execute("INSERT INTO impostazione (tipo, versione, corpo, nota, autore, creata_il, origine, origine_testo, "
                      "prev, hash, raw) VALUES (%s,%s,%s,%s,%s,%s,NULL,NULL,%s,%s,%s)",
                      ("book", n, json.dumps(corpo), rec["nota"], "mario", datetime.fromisoformat(rec["creata_il"]),
                       prev, rec["hash"], json.dumps(rec, sort_keys=True)))
            prev = rec["hash"]
        c.execute("SET session_replication_role = replica")                 # una riga di strategia senza la sua catena
        c.execute("INSERT INTO strategia (slug, catena, titolo, nata_il, evento_seq) VALUES ('uno', 'registro', 'UNO', now(), 1)")
        c.execute("SET session_replication_role = DEFAULT")
        for tipo, dal in (("book", dt.date(2026, 11, 16)), ("panchina", dt.date(2026, 12, 1))):
            (mid,) = c.execute("INSERT INTO modello (slug, codice_versione, dal, motore, replica, tipo) "
                               "VALUES ('uno', 1, %s, '{}', '{}', %s) RETURNING id", (dal, tipo)).fetchone()
            (gid,) = c.execute("INSERT INTO modello_giro (modello_id, commit_motore, esito) VALUES (%s, 'x', 'ok') "
                               "RETURNING id", (mid,)).fetchone()
            c.execute("INSERT INTO stato_dal_vivo (destinazione, modello_id, giro_id, perimetro_versione, book_versione, "
                      "trade, dettagli) VALUES ('prop', %s, %s, 8, 2, 0, '{}')", (mid, gid))
    monkeypatch.setattr(db, "MIGRAZIONI", nuove)
    with db.connetti(db_url) as c:
        assert db.migra(c)[-1] == "025_qta_frazionaria"
        semina(c, TRADING_LAB)
        assert imp.verifica(c, "book")["ok"] and imp.verifica(c, "book", "lucidflex_50k")["versioni"] == 2
        assert imp.ultima(c, "book", "lucidflex_50k")["versione"] == 2
        assert all(imp.verifica(c, t)["ok"] for t in imp.TIPI)
        nuova = imp.salva(c, "book", _libro("lucidflex_50k", [("uno", 3)], "2026-11-04"), "dopo la migrazione", "mario", 2)
        assert nuova["versione"] == 3 and imp.verifica(c, "book")["ok"]
        assert dict(c.execute("SELECT m.tipo, s.prop FROM stato_dal_vivo s JOIN modello m ON m.id = s.modello_id")
                    .fetchall()) == {"book": "lucidflex_50k", "panchina": ""}


def test_i_modelli_sono_uno_per_strategia_e_il_dal_vivo_conta_dall_ingresso_nel_book_della_prop(lab):
    imp.salva(lab, "book", _libro("lucidflex_50k", [("uno", 1)], "2026-12-01"), "x", "mario", 0)
    imp.salva(lab, "book", _libro("apex_50k_eod", [("uno", 1), ("due", 1)], "2026-12-10"), "y", "mario", 0)
    per_prop = modello.voci_per_prop(lab)
    assert per_prop["lucidflex_50k"] == [{"slug": "uno", "dal": "2026-12-01", "fino": None}]
    assert per_prop["apex_50k_eod"] == [{"slug": "uno", "dal": "2026-12-10", "fino": None},
                                         {"slug": "due", "dal": "2026-12-10", "fino": None}]
    # il modello è uno per strategia, dal primo ingresso in un book
    assert sorted((v["slug"], v["dal"], v["fino"]) for v in modello.voci(lab)) == [
        ("due", "2026-12-10", None), ("uno", "2026-12-01", None)]
    # lucidflex toglie "uno" il 5/12 e apex lo ha dal 10/12: i periodi non si toccano, due modelli (due ingressi)
    imp.salva(lab, "book", _libro("lucidflex_50k", [("tre", 1)], "2026-12-05"), "uno fuori", "mario", 1)
    assert [(v["slug"], v["dal"], v["fino"]) for v in modello.voci(lab) if v["slug"] == "uno"] == [
        ("uno", "2026-12-01", "2026-12-05"), ("uno", "2026-12-10", None)]


def test_i_costi_dentro_un_book_sono_della_prop_e_fuori_di_commissioni_base(lab):
    cb = imp.ultima(lab, "commissioni_base")
    lf = imp.ultima(lab, "prop_eval")["corpo"]["programmi"]["lucidflex_50k"]
    assert cb["versione"] == 1 and cb["corpo"]["comm_micro_rt"] == lf["comm_micro_rt"] and cb["corpo"]["comm_rt"] == lf["comm_rt"]
    assert dal_vivo._costi_di(lab, "lucidflex_50k")[0]["comm_micro_rt"] == lf["comm_micro_rt"]
    assert dal_vivo._costi_di(lab, "")[0] == cb["corpo"] and dal_vivo._costi_di(lab, "")[1] == "commissioni_base"
    with pytest.raises(dal_vivo.SenzaBase, match="non è in prop_eval"):
        dal_vivo._costi_di(lab, "nessuna")
    # il costo del micro del Paperlab è quello di commissioni_base (più lo slippage del perimetro)
    from lab import paperlab
    base = paperlab.costo_micro(lab, "NQ")
    nuovo = cb["corpo"] | {"comm_micro_rt": cb["corpo"]["comm_micro_rt"] + 1.0}
    imp.salva(lab, "commissioni_base", nuovo, "un dollaro in più", "mario", 1)
    assert paperlab.costo_micro(lab, "NQ") == pytest.approx(base + 1.0)

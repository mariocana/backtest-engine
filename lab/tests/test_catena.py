import json
import threading

import psycopg
import pytest

from lab import catena, db
from lab.importa import leggi


def test_migra_due_volte_non_rifa_niente(conn):
    assert db.migra(conn) == ["001_eventi", "002_impostazioni", "003_strategie", "004_run", "005_verdetti", "006_book_oos_replica", "007_meccanica", "008_storico", "009_pipeline_generale", "010_simulazioni", "011_versioni_book", "012_ingressi", "013_conti", "014_sentinella", "015_sentinella_bridge", "016_sentinella_cursore", "017_modello", "018_dal_vivo", "019_griglia", "020_portafoglio_live", "021_paperlab", "022_modello_panchina", "023_book_per_prop", "024_misure_book", "025_qta_frazionaria", "026_ritardo", "027_cancelli"]
    assert db.migra(conn) == ["001_eventi", "002_impostazioni", "003_strategie", "004_run", "005_verdetti", "006_book_oos_replica", "007_meccanica", "008_storico", "009_pipeline_generale", "010_simulazioni", "011_versioni_book", "012_ingressi", "013_conti", "014_sentinella", "015_sentinella_bridge", "016_sentinella_cursore", "017_modello", "018_dal_vivo", "019_griglia", "020_portafoglio_live", "021_paperlab", "022_modello_panchina", "023_book_per_prop", "024_misure_book", "025_qta_frazionaria", "026_ritardo", "027_cancelli"]


def test_import_delle_due_catene_vere(conn, registro_file, prova_file):
    a = catena.importa(conn, "registro", leggi(registro_file))
    b = catena.importa(conn, "prova", leggi(prova_file))
    assert (a["importate"], b["importate"]) == (10, 14)
    for k, n in (("registro", 10), ("prova", 14)):
        s = catena.verifica(conn, k)
        assert s["ok"] and s["voci"] == n, s
    # stesse voci, stessi hash del file
    assert [v["hash"] for v in catena.voci(conn, "registro")] == [v["hash"] for v in leggi(registro_file)]
    # le idee della catena di prova non stanno nel registro vero
    idee_vere = {r[0] for r in conn.execute("SELECT DISTINCT idea FROM evento WHERE catena='registro'")}
    assert "prova_nq_first5" not in idee_vere and "monday_long" in idee_vere


def test_import_si_puo_rilanciare(conn, registro_file):
    catena.importa(conn, "registro", leggi(registro_file))
    again = catena.importa(conn, "registro", leggi(registro_file))
    assert again == {"catena": "registro", "gia_presenti": 10, "importate": 0}


def test_import_rifiuta_un_file_modificato(conn, registro_file):
    vv = leggi(registro_file)
    vv[4]["metrics"]["t"] = 9.9
    with pytest.raises(catena.CatenaRotta, match="voce 4"):
        catena.importa(conn, "registro", vv)
    assert catena.verifica(conn, "registro")["voci"] == 0          # niente a metà


def test_import_rifiuta_un_file_diverso_dal_db(conn, registro_file):
    """Un file valido ma biforcato dopo la voce 2 (un'altra storia) non entra in un DB che ha l'originale."""
    catena.importa(conn, "registro", leggi(registro_file)[:5])
    altro = leggi(registro_file)[:3]
    for seq in (3, 4):
        v = {"seq": seq, "ts": "2026-11-20T10:00:00+00:00", "kind": "note", "prev": altro[-1]["hash"],
             "idea": None, "text": f"storia diversa {seq}"}
        v["hash"] = catena.entry_hash(v)
        altro.append(v)
    catena.controlla(altro)                                        # il file da solo è valido
    with pytest.raises(catena.CatenaRotta, match="voce 3 del file è diversa"):
        catena.importa(conn, "registro", altro)
    assert catena.verifica(conn, "registro")["voci"] == 5


def test_aggiungi_continua_la_catena_importata(conn, registro_file):
    catena.importa(conn, "registro", leggi(registro_file))
    v = catena.aggiungi(conn, "registro", "note", {"idea": None, "text": "prima voce scritta dal Lab"})
    assert v["seq"] == 10 and v["prev"] == leggi(registro_file)[-1]["hash"]
    assert catena.verifica(conn, "registro")["ok"]


def test_hash_uguale_a_research_engine(conn, registro_file, tmp_path):
    """Una voce scritta dal Lab si verifica anche con ricerca.registry.Registry."""
    import sys
    sys.path.insert(0, str(registro_file.parents[1] / "src"))
    from ricerca.registry import Registry, entry_hash
    catena.aggiungi(conn, "registro", "note", {"idea": None, "text": "x"})
    catena.aggiungi(conn, "registro", "idea", {"idea": "z", "title": "t", "door": "user", "parent": None,
                                               "horizon": "intraday", "market": "NQ"})
    assert catena.entry_hash({"a": 1}) == entry_hash({"a": 1})
    righe = "\n".join(json.dumps(v, sort_keys=True) for v in catena.voci(conn, "registro")) + "\n"
    f = tmp_path / "registro.jsonl"
    f.write_text(righe)
    Registry(f).verify()


def test_corpo_con_campi_riservati_rifiutato(conn):
    with pytest.raises(ValueError, match="riservati"):
        catena.aggiungi(conn, "registro", "note", {"seq": 5, "text": "x"})


@pytest.mark.parametrize("sql", ["UPDATE evento SET kind = 'x'", "DELETE FROM evento", "TRUNCATE evento CASCADE"])
def test_append_only(conn, sql):
    catena.aggiungi(conn, "registro", "note", {"idea": None, "text": "x"})
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        conn.execute(sql)
    assert catena.verifica(conn, "registro")["voci"] == 1


def test_verifica_vede_una_modifica_anche_a_trigger_spenti(conn):
    """Il trigger si può spegnere da superutente: la verifica rifà i conti dal raw e se ne accorge."""
    catena.aggiungi(conn, "registro", "note", {"idea": None, "text": "originale"})
    catena.aggiungi(conn, "registro", "note", {"idea": None, "text": "dopo"})
    conn.execute("ALTER TABLE evento DISABLE TRIGGER USER")
    conn.execute("UPDATE evento SET raw = replace(raw, 'originale', 'cambiato') WHERE seq = 0")
    conn.execute("ALTER TABLE evento ENABLE TRIGGER USER")
    s = catena.verifica(conn, "registro")
    assert not s["ok"] and "voce 0" in s["errore"]
    with pytest.raises(catena.CatenaRotta, match="rotta"):
        catena.aggiungi(conn, "registro", "note", {"idea": None, "text": "su catena rotta"})


def test_scritture_concorrenti_restano_in_fila(db_url):
    def scrivi(i):
        with db.connetti(db_url) as c:
            catena.aggiungi(c, "registro", "note", {"idea": None, "text": f"n{i}"})
    with db.connetti(db_url) as c:
        db.migra(c)
    th = [threading.Thread(target=scrivi, args=(i,)) for i in range(8)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    with db.connetti(db_url) as c:
        s = catena.verifica(c, "registro")
    assert s["ok"] and s["voci"] == 8

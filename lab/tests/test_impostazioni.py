import copy

import psycopg
import pytest

from lab import impostazioni as imp
from lab.semina import TRADING_LAB, semi, semina
from lab.schemi import Perimetro


@pytest.fixture
def lab_dir():
    if not (TRADING_LAB / "research-engine" / "perimetro.yaml").exists():
        pytest.skip("servono research-engine e multicharts accanto a backtest-engine")
    return TRADING_LAB


@pytest.fixture
def seminato(conn, lab_dir):
    semina(conn, lab_dir)
    return conn


def test_semina_crea_v1_di_ogni_tipo_e_si_puo_rilanciare(conn, lab_dir):
    assert semina(conn, lab_dir) == ["perimetro", "prop_eval", "prop_funded", "pipeline_prop", "pipeline_live",
                                     "pipeline", "verifica_prop", "verifica_live"]
    assert semina(conn, lab_dir) == []
    for t in set(imp.TIPI) - {"book", "portafoglio_live"}:   # book e portafoglio li decide Mario, non la semina
        u = imp.ultima(conn, t)
        assert u["versione"] == 1 and u["autore"] == "semina" and imp.verifica(conn, t)["ok"]


def test_semina_tiene_il_file_originale(seminato, lab_dir):
    v = imp.versione(seminato, "prop_eval", 1, con_testo=True)
    assert v["origine"].startswith("backtest-engine/lab/semi/prop_firms.ini @ ")
    assert v["origine_testo"] == (lab_dir / "backtest-engine/lab/semi/prop_firms.ini").read_text()
    assert "screenshot di Mario" in v["origine_testo"]                   # i commenti non si perdono


def test_perimetro_seminato_giudica_come_research_engine(seminato):
    p = imp.modello(seminato, "perimetro")
    assert isinstance(p, Perimetro)
    assert p.check_idea("intraday", "NQ", "prop") == []
    assert p.check_idea("daily", "GC", "prop") != []
    assert p.check_measure({"errori_standard": 2.75}, "prop") == []      # 2,229 dal 18/11
    assert p.check_measure({"errori_standard": 2.75}, "live") != []      # live resta a 3,0


def _nuova(conn, tipo, cambia, nota="prova"):
    u = imp.ultima(conn, tipo)
    corpo = copy.deepcopy(u["corpo"])
    cambia(corpo)
    return imp.salva(conn, tipo, corpo, nota, autore="mario", base_versione=u["versione"])


def test_nuova_versione_e_diff(seminato):
    v2 = _nuova(seminato, "verifica_prop", lambda c: c["via_a"].update(rr_min=0.475, rr_max=1.05),
                "tolleranza del 5% sull'R:R, come la descrizione dello Stage 2")
    assert v2["versione"] == 2 and v2["autore"] == "mario"
    v1 = imp.versione(seminato, "verifica_prop", 1)
    assert imp.diff(v1["corpo"], v2["corpo"]) == [
        {"percorso": "via_a.rr_max", "prima": 1.0, "dopo": 1.05},
        {"percorso": "via_a.rr_min", "prima": 0.5, "dopo": 0.475},
    ]
    assert imp.modello(seminato, "verifica_prop", 1).via_a.rr_min == 0.5   # la vecchia resta com'era
    assert imp.verifica(seminato, "verifica_prop")["ok"]


def test_la_pipeline_generale_viene_da_pipeline_prop(seminato):
    """pipeline e verifica_prop sono pipeline_prop v1 divisa in due; le superate non prendono versioni nuove."""
    pp = imp.ultima(seminato, "pipeline_prop")["corpo"]
    assert imp.ultima(seminato, "pipeline")["corpo"]["finestre"] == pp["finestre"]
    vp = imp.ultima(seminato, "verifica_prop")["corpo"]
    assert (vp["via_a"], vp["gate_oos"], vp["gate_marginale"]) == (pp["gate_is"], pp["gate_oos"], pp["gate_marginale"])
    assert vp["trade_peggiore_per_micro_max"] == pp["via_b"]["trade_peggiore_per_micro_max"]
    assert imp.ultima(seminato, "verifica_live")["corpo"] == imp.ultima(seminato, "pipeline_live")["corpo"]
    for t in ("pipeline_prop", "pipeline_live"):
        with pytest.raises(imp.RiferimentoMancante, match="superata"):
            imp.salva(seminato, t, imp.ultima(seminato, t)["corpo"], "prova", autore="mario", base_versione=1)


def test_conflitto_se_la_base_non_e_l_ultima(seminato):
    _nuova(seminato, "perimetro", lambda c: c["misura"].update(idee_al_mese_max=9))
    corpo = imp.versione(seminato, "perimetro", 1)["corpo"]
    corpo["misura"]["idee_al_mese_max"] = 10
    with pytest.raises(imp.Conflitto, match="ultima è la v2"):
        imp.salva(seminato, "perimetro", corpo, "su una base vecchia", autore="mario", base_versione=1)


def test_nessun_cambiamento_rifiutato(seminato):
    u = imp.ultima(seminato, "prop_funded")
    with pytest.raises(imp.NessunCambiamento):
        imp.salva(seminato, "prop_funded", u["corpo"], "niente", autore="mario", base_versione=1)


def test_nota_obbligatoria(seminato):
    with pytest.raises(imp.Invalida, match="nota"):
        _nuova(seminato, "perimetro", lambda c: c["misura"].update(idee_al_mese_max=9), nota="  ")


@pytest.mark.parametrize("tipo, cambia, errore", [
    ("perimetro", lambda c: c["destinazioni"]["prop"].update(errori_standard_min=0), "errori_standard_min"),
    ("perimetro", lambda c: c.update(extra=1), "extra"),
    ("perimetro", lambda c: c["destinazioni"].pop("prop"), "prop"),
    ("prop_eval", lambda c: c["programmi"]["lucidflex_50k"].update(trailing="mensile"), "trailing"),
    ("prop_eval", lambda c: c["programmi"]["lucidflex_50k"].update(consistency=1.4), "consistency"),
    ("prop_eval", lambda c: c["programmi"].update({"Lucid 50k": c["programmi"]["lucidflex_50k"]}), "chiavi"),
    ("verifica_prop", lambda c: c["via_a"].update(rr_min=2), "rr_min > rr_max"),
    ("pipeline", lambda c: c["finestre"].update(oos_dal="2024-06-01"), "is_al < oos_dal"),
    ("verifica_live", lambda c: c["da_confermare"].append("edge.inventato"), "edge.inventato"),
])
def test_schema_rifiuta(seminato, tipo, cambia, errore):
    with pytest.raises(imp.Invalida, match=errore):
        _nuova(seminato, tipo, cambia)
    assert imp.ultima(seminato, tipo)["versione"] == 1


def test_riferimento_alla_prop_del_gate_marginale(seminato):
    with pytest.raises(imp.RiferimentoMancante, match="non è in prop_eval"):
        _nuova(seminato, "verifica_prop", lambda c: c["gate_marginale"].update(prop="inesistente"))
    with pytest.raises(imp.RiferimentoMancante, match="cambia prima verifica_prop"):
        _nuova(seminato, "prop_eval", lambda c: c["programmi"].pop("lucidflex_50k"))
    _nuova(seminato, "prop_eval", lambda c: c["programmi"].pop("ftmo_2step_100k"))   # una non usata si toglie


def test_append_only(seminato):
    for sql in ("UPDATE impostazione SET nota = 'x'", "DELETE FROM impostazione", "TRUNCATE impostazione CASCADE"):
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            seminato.execute(sql)


def test_verifica_vede_una_modifica_a_trigger_spenti(seminato):
    seminato.execute("ALTER TABLE impostazione DISABLE TRIGGER USER")
    seminato.execute("""UPDATE impostazione SET corpo = jsonb_set(corpo, '{gate_is,t_min}', '1.5')
                        WHERE tipo = 'verifica_prop'""".replace("gate_is", "via_a"))
    seminato.execute("ALTER TABLE impostazione ENABLE TRIGGER USER")
    s = imp.verifica(seminato, "verifica_prop")
    assert not s["ok"] and "colonne" in s["errore"]
    with pytest.raises(imp.CatenaRotta):
        _nuova(seminato, "verifica_prop", lambda c: c["via_a"].update(t_min=2.1))


def test_semi_validi_senza_db(lab_dir):
    for tipo, corpo, *_ in semi(lab_dir):
        imp.normalizza(tipo, corpo)

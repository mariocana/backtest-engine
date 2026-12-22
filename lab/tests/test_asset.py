"""Schede per asset, generatore e controllo simbolo = mercato (22/12/2026)."""
import copy
import datetime as dt
from pathlib import Path

import pytest

import asset
import genera
import report
from lab import cliente, impostazioni, report_mc, robustezza, slippage
from lab import strategie as st
from lab.semina import semina
from motore import Trade

TRADING_LAB = Path(__file__).resolve().parents[3]
ASSET = ["ES", "NQ", "CL", "GC", "BTCUSDT"]
MODELLO = '''"""Prova: long all'inizio della finestra, fuori al flat."""
import datetime as dt

MOTORE = dict(tf=(1, 15), riscaldamento=5)
DEFAULT = dict(StopATR=2.0, EntryStart=None, EntryEnd=None, FlatTime=None, TickSize=None, OrologioUTC=None)


class MODELLO:
    def __init__(self, *barre_altre_serie, **inp):
        self.p = dict(DEFAULT, **inp)

    def su_barra(self, ctx):
        ora, giorno = orologio(ctx.b().t, self.p['OrologioUTC'])
        if ctx.market_position == 0 and ora == self.p['EntryStart']:
            ctx.buy('X.L', 1)
        elif ctx.market_position and ora >= self.p['FlatTime']:
            ctx.sell('X.L.Flat')
'''


@pytest.fixture
def modello(tmp_path):
    p = tmp_path / "prova.py"
    p.write_text(MODELLO)
    return p


@pytest.fixture
def fatte(modello, tmp_path):
    dest = tmp_path / "strategie"
    dest.mkdir()
    return dest, genera.genera(modello, "prova", dest)


def test_schede_complete_e_costi_da_un_posto_solo():
    assert list(asset.SCHEDE) == ASSET
    for sim in ASSET:
        s = asset.scheda(sim)
        assert s["tick"] == slippage.TICK[sim] and "slippage" not in s
        assert s["comm_lato"] == slippage.COMMISSIONE_IDEE_NUOVE_LATO.get(sim, 0.0)
        assert s["comm_pct"] == slippage.COMMISSIONE_IDEE_NUOVE_PCT.get(sim, 0.0)
    assert asset.SCHEDE["CL"]["comm_lato"] == 2.0 and "CL" not in slippage.COMMISSIONE_VERA_LATO
    assert asset.SCHEDE["ES"]["flat"] == asset.SCHEDE["NQ"]["flat"] == 1455


@pytest.mark.parametrize("campo", ["tick", "punto", "comm_lato", "flat"])
def test_scheda_incompleta_rifiutata_e_niente_scritto(campo, modello, tmp_path):
    schede = copy.deepcopy(asset.SCHEDE)
    schede["GC"][campo] = None
    with pytest.raises(asset.SchedaIncompleta, match=f"GC non ha: {campo}"):
        genera.genera(modello, "prova", tmp_path, schede=schede)
    assert list(tmp_path.glob("prova_*.py")) == []


@pytest.mark.parametrize("da, a, errore", [
    ("TickSize=None", "TickSize=0.25", "viene dalla scheda"),
    ("riscaldamento=5", "riscaldamento=5, punto=20.0", "non si scrivono nel modello"),
    ("TickSize=None, ", "", "mancano"),
    ("StopATR=2.0", "StopATR=2 * 1", "scritto"),
    ("class MODELLO", "class Altro", "manca class MODELLO"),
])
def test_modello_sbagliato_rifiutato(da, a, errore, modello, tmp_path):
    modello.write_text(MODELLO.replace(da, a))
    with pytest.raises(genera.ModelloNonValido, match=errore):
        genera.genera(modello, "prova", tmp_path)


def test_file_generati_autosufficienti_con_default_fissi(fatte):
    dest, motori = fatte
    assert list(motori) == [f"prova_{s.lower()}" for s in ASSET]
    for slug, m in motori.items():
        testo = (dest / f"{slug}.py").read_text()
        st.controlla_python(testo, m)
        d = robustezza.default_di(testo)
        s = asset.SCHEDE[m["simbolo"]]
        assert (d["EntryStart"], d["FlatTime"], d["TickSize"], d["OrologioUTC"]) == \
            (s["inizio"], s["flat"], s["tick"], m["simbolo"] == "BTCUSDT")
        assert (m["punto"], m["tick"], m["comm_lato"], m.get("comm_pct", 0.0)) == \
            (s["punto"], s["tick"], s["comm_lato"], s["comm_pct"])


def test_orologio_utc_nei_giorni_di_cambio(fatte):
    dest, _ = fatte
    mod = {}
    exec((dest / "prova_btcusdt.py").read_text(), mod)
    o = mod["orologio"]
    assert o(dt.datetime(2024, 3, 9, 17, 55), True) == (2355, dt.date(2024, 3, 9))       # inverno: CT + 6
    assert o(dt.datetime(2024, 3, 10, 18, 55), True) == (2355, dt.date(2024, 3, 10))     # estate: CT + 5
    assert o(dt.datetime(2024, 11, 3, 17, 55), True) == (2355, dt.date(2024, 11, 3))
    assert o(dt.datetime(2024, 11, 2, 18, 55), True) == (2355, dt.date(2024, 11, 2))
    assert o(dt.datetime(2024, 11, 2, 18, 55), False) == (1855, dt.date(2024, 11, 2))


@pytest.mark.parametrize("sim", ASSET)
def test_costo_di_ogni_asset(sim, fatte, tmp_path):
    """Il report di un motore generato: commissione della scheda, e lo slippage del perimetro contato una volta."""
    m = fatte[1][f"prova_{sim.lower()}"]
    ticks, p_in = 2.0, 100.0
    t = Trade(1, 1, dt.datetime(2024, 1, 8, 9, 0), p_in, "X.L")
    t.t_out, t.p_out, t.nome_out = dt.datetime(2024, 1, 8, 10, 0), 130.0, "X.L.Flat"
    lordo = 30 * m["punto"]
    comm = 2 * m["comm_lato"] + m.get("comm_pct", 0.0) / 100 * (p_in + t.p_out) * m["punto"]
    slip = 2 * ticks * m["tick"] * m["punto"]
    for nel_report in (None, ticks):
        f = tmp_path / f"{sim}_{nel_report}.xlsx"
        report.scrivi(str(f), [t], m, {}, "x", "1 Minutes", dt.date(2024, 1, 8), dt.date(2024, 1, 8),
                      slippage_tick=nel_report)
        r = report_mc.leggi(f.read_bytes())
        aggiunto, avviso = slippage.da_aggiungere(r.settings, ticks)
        assert r.trade[0].profitto - aggiunto == pytest.approx(lordo - comm - slip)
        assert avviso is None


def test_registro(modello, tmp_path, monkeypatch):
    dest = tmp_path / "motore" / "strategie"
    dest.mkdir(parents=True)
    (dest / "__init__.py").write_text('"""Registro."""\nfrom .a import A\n\nSTRATEGIE = {\n'
                                      "    'a': dict(classe=A, simbolo='NQ'),\n}\n")
    motori = genera.genera(modello, "prova", dest, registra=True)
    una_volta = (dest / "__init__.py").read_text()
    genera.genera(modello, "prova", dest, registra=True)                 # rigenerare non raddoppia le righe
    assert (dest / "__init__.py").read_text() == una_volta
    monkeypatch.setattr(cliente, "ENGINE", tmp_path / "motore")
    for slug, m in motori.items():
        letto, f = cliente.motore_da_registro(slug)
        assert letto == m and f == dest / f"{slug}.py"
    modello.write_text(MODELLO.replace("riscaldamento=5", "riscaldamento=9"))   # rigenerato con un dato diverso
    genera.genera(modello, "prova", dest, registra=True)
    assert cliente.motore_da_registro("prova_cl")[0]["riscaldamento"] == 9
    assert (dest / "__init__.py").read_text().count("'prova_cl'") == 1
    (dest / "prova_es.py").write_text("# scritto a mano\n")
    with pytest.raises(genera.ModelloNonValido, match="non è generato"):
        genera.genera(modello, "prova", dest)


def test_il_lab_accetta_i_generati_sul_loro_mercato_e_rifiuta_gli_altri(conn, fatte):
    dest, motori = fatte
    semina(conn, TRADING_LAB)
    per = impostazioni.ultima(conn, "perimetro")["corpo"]
    mercati = {a: per["mercati"].get(a, {}) | {"dati": True} for a in ASSET}       # il seme non ha i dati di tutti
    impostazioni.salva(conn, "perimetro", per | {"mercati": mercati}, "i cinque mercati", "mario", 1)
    for slug, m in motori.items():
        st.crea(conn, slug, slug, "user", "intraday", m["simbolo"])
        st.scrivi_documento(conn, slug, "ipotesi", "## Regola eseguibile\nprova", "agente")
        testo = (dest / f"{slug}.py").read_text()
        k = st.carica_codice(conn, slug, "python", testo, f"{slug}.py", None, "agente", m, ipotesi_versione=1)
        assert k["motore"]["simbolo"] == m["simbolo"]
    altro = motori["prova_nq"]
    with pytest.raises(st.Rifiutata, match="gira su NQ ma l'idea prova_es è su ES"):
        st.carica_codice(conn, "prova_es", "python", (dest / "prova_nq.py").read_text(), "prova_nq.py", None,
                         "agente", altro, ipotesi_versione=1)
    assert st.codice(conn, "prova_es", "python")["versione"] == 1


def test_tetto_dal_client(db_url, monkeypatch, capsys):
    """Il conto del tetto che il desk legge prima di un'idea su cinque asset: niente numeri, solo i posti."""
    from fastapi.testclient import TestClient

    from lab import catena, db
    for k, v in {"DATABASE_URL": db_url, "LAB_WORKER": "0", "LAB_TOKEN_MARIO": "m" * 40,
                 "LAB_TOKEN_AGENTE": "a" * 40, "LAB_TOKEN_GIUDICE": "g" * 40}.items():
        monkeypatch.setenv(k, v)
    from lab.api import app
    with TestClient(app) as c:
        with db.connetti(db_url) as conn:
            semina(conn, TRADING_LAB)
            prima = c.get("/api/tetto?catena=prova", headers={"Authorization": "Bearer " + "a" * 40}).json()
            with conn.transaction():
                catena.aggiungi(conn, "prova", "measure", {"idea": "gia_misurata"})
        dopo = c.get("/api/tetto?catena=prova", headers={"Authorization": "Bearer " + "a" * 40}).json()
    assert prima["misurate"] == [] and prima["liberi"] == prima["massimo"]
    assert dopo["misurate"] == ["gia_misurata"] and dopo["liberi"] == dopo["massimo"] - 1
    monkeypatch.setattr(cliente, "get", lambda a, p: dopo)
    assert cliente.main(["--ruolo", "mario", "tetto", "--catena", "prova"]) == 0
    assert f"{dopo['liberi']} posti liberi su {dopo['massimo']}" in capsys.readouterr().out

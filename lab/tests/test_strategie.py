import datetime as dt
import io
from pathlib import Path

import openpyxl
import psycopg
import pytest

from lab import catena, report_mc, strategie as st
from lab.importa import leggi
from lab.semina import TRADING_LAB, semina

ENGINE = Path(__file__).resolve().parents[2]
MOTORE_ML = dict(classe="MondayLong", simbolo="ES", tf=[1], punto=50.0, comm_lato=15.0, riscaldamento=3)
INTESTAZIONE = ["Trade #", "Order #", "Type", "Signal", "Date", "Time", "Price", "Contracts", "Profit ($)",
                "Profit (%)", "Cum. Profit ($)", "Cum. Profit (%)", "Run-up ($)", "Run-up (%)", "Drawdown ($)",
                "Drawdown (%)"]


def xlsx(trade, export=None, fonte=None, seriale=False) -> bytes:
    """Un report con la forma di quello di MultiCharts. trade: [(t_in, p_in, t_out, p_out, profitto)]."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "List of Trades"
    ws.append(["List of Trades"])
    ws.append([])
    ws.append(INTESTAZIONE)
    for i, (ti, pi, to, po, pr) in enumerate(trade, 1):
        ws.append([i, 2 * i - 1, "EntryLong", "X-L", ti, ti, pi, 1, pr, None, None, None, 120.0, None, -60.0, None])
        ws.append([None, 2 * i, "ExitLong", "X-XL", to, to, po, 1])
    s = wb.create_sheet("Settings")
    s.append(["Settings"])
    s.append(["StopPts", "90"])
    if export is not None:
        s.append(["Export Time", (export - dt.datetime(1899, 12, 30)).total_seconds() / 86400 if seriale else export])
    if fonte:
        s.append(["Fonte", fonte])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


ORA = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
DUE = [(dt.datetime(2024, 3, 4, 9, 30), 18000.0, dt.datetime(2024, 3, 4, 15, 0), 18050.0, 1000.0),
       (dt.datetime(2024, 3, 11, 9, 30), 18100.0, dt.datetime(2024, 3, 11, 12, 0), 18080.0, -400.0)]
NEL_OOS = [(dt.datetime(2025, 2, 3, 9, 30), 21000.0, dt.datetime(2025, 2, 3, 15, 0), 21040.0, 800.0),
           (dt.datetime(2025, 2, 10, 9, 30), 21100.0, dt.datetime(2025, 2, 10, 12, 0), 21070.0, -600.0)]


@pytest.fixture
def lab_dir():
    if not (TRADING_LAB / "research-engine" / "perimetro.yaml").exists():
        pytest.skip("serve research-engine accanto a backtest-engine")
    return TRADING_LAB


@pytest.fixture
def db(conn, lab_dir):
    semina(conn, lab_dir)
    return conn


@pytest.fixture
def con_spec(db):
    st.crea(db, "fine_mese", "Flussi di fine mese", "user", "intraday", "NQ")
    st.scrivi_documento(db, "fine_mese", "spec", "# SPEC\nregole...", "agente")
    st.blocca_spec(db, "fine_mese", 1)
    return db


def test_nascita_dentro_il_perimetro(db):
    s = st.crea(db, "fine_mese", "Flussi di fine mese", "user", "intraday", "NQ")
    assert s["perimetro_versione"] == 1 and s["catena"] == "registro"
    idea = catena.voci(db, "registro")[-1]
    assert {k: idea[k] for k in ("kind", "idea", "door", "horizon", "market", "destination", "parent")} == {
        "kind": "idea", "idea": "fine_mese", "door": "user", "horizon": "intraday", "market": "NQ",
        "destination": "prop", "parent": None}
    assert st.stato(db, "fine_mese") == {"stato": "IDEA", "passo": "nata", "uccisa": None, "verdetti": {}, "cimitero": None,
                                          "repliche": {}, "ferma": [], "storico": None,
                                          "verifiche": {"prop": None, "prop_via": None, "live": None}}
    with pytest.raises(st.Rifiutata, match="orizzonte 'daily' spento"):
        st.crea(db, "giornaliera", "t", "user", "daily", "NQ")
    with pytest.raises(st.Rifiutata, match="mancano i dati"):
        st.crea(db, "oro", "t", "user", "intraday", "GC")
    with pytest.raises(st.Doppione, match="esiste già"):
        st.crea(db, "fine_mese", "di nuovo", "researcher", "intraday", "NQ")
    with pytest.raises(st.Rifiutata, match="slug"):
        st.crea(db, "Fine-Mese", "t", "user", "intraday", "NQ")
    with pytest.raises(st.Rifiutata, match="madre"):
        st.crea(db, "fine_mese_v2", "variante", "user", "intraday", "NQ", madre="inesistente")
    assert st.crea(db, "fine_mese_v2", "variante", "user", "intraday", "NQ", madre="fine_mese")["madre"] == "fine_mese"
    assert catena.verifica(db, "registro")["ok"]


def test_idee_importate_diventano_strategie(db, registro_file, prova_file):
    catena.importa(db, "registro", leggi(registro_file))
    catena.importa(db, "prova", leggi(prova_file))
    assert st.allinea(db) == 10 and st.allinea(db) == 0
    tutte = {s["slug"]: s for s in st.elenco(db)}
    assert tutte["monday_long"]["stato"] == "DEBUNKED" and tutte["monday_long"]["passo"] == "misurata"
    assert tutte["monday_long"]["uccisa"]["passo"] == "measure"
    assert tutte["prova_nq_first5"]["catena"] == "prova" and tutte["prova_nq_first5"]["stato"] == "IDEA"
    assert {s["slug"] for s in st.elenco(db, "registro")} == {"monday_long", "alta_frequenza_sharpe",
                                                              "regime_hmm_last_half_hour"}
    with pytest.raises(st.Rifiutata, match="uccisa"):
        st.scrivi_documento(db, "monday_long", "spec", "ci riprovo", "mario")
    st.scrivi_documento(db, "monday_long", "nota", "dopo l'uccisione si annota", "mario")


def test_documenti_versionati(db):
    st.crea(db, "fine_mese", "t", "user", "intraday", "NQ")
    st.scrivi_documento(db, "fine_mese", "ipotesi", "v1", "agente")
    d = st.scrivi_documento(db, "fine_mese", "ipotesi", "v2", "agente")
    assert d["versione"] == 2 and st.documento(db, "fine_mese", "ipotesi", 1)["testo"] == "v1"
    assert st.stato(db, "fine_mese")["passo"] == "ipotesi"
    with pytest.raises(st.Rifiutata, match="tipo"):
        st.scrivi_documento(db, "fine_mese", "romanzo", "x", "agente")


def test_spec_bloccata_prima_del_codice(db):
    st.crea(db, "fine_mese", "t", "user", "intraday", "NQ")
    st.scrivi_documento(db, "fine_mese", "spec", "regole", "agente")
    with pytest.raises(st.Rifiutata, match="non è bloccata"):
        st.carica_codice(db, "fine_mese", "easylanguage", "Inputs: x(1);", "FineMese.txt", 1, "agente")
    b = st.blocca_spec(db, "fine_mese", 1)
    assert b["bloccata_il"] is not None
    with pytest.raises(st.Doppione):
        st.blocca_spec(db, "fine_mese", 1)
    with pytest.raises(st.NonTrovata):
        st.blocca_spec(db, "fine_mese", 2)
    k = st.carica_codice(db, "fine_mese", "easylanguage", "Inputs: x(1);", "FineMese.txt", 1, "agente")
    assert (k["versione"], k["spec_versione"], k["motore"]) == (1, 1, None)
    assert st.stato(db, "fine_mese") == {"stato": "TESTING", "passo": "codice", "uccisa": None, "verdetti": {}, "cimitero": None,
                                          "repliche": {}, "ferma": [], "storico": None,
                                          "verifiche": {"prop": None, "prop_via": None, "live": None}}


def test_codice_python_controllato_senza_eseguirlo(con_spec):
    vero = (ENGINE / "strategie" / "monday_long.py")
    if not vero.exists():
        pytest.skip("backtest-engine/strategie non c'è")
    k = st.carica_codice(con_spec, "fine_mese", "python", vero.read_text(), "monday_long.py", 1, "agente", MOTORE_ML)
    assert k["motore"]["classe"] == "MondayLong" and k["motore"]["tick"] == 0.25
    base = vero.read_text()
    casi = [
        (base.replace("import datetime as dt", "import datetime as dt\nimport os"), MOTORE_ML, "import non permesso"),
        (base + "\nx = open('/etc/passwd')\n", MOTORE_ML, "nome non permesso: open"),
        (base + "\nx = ().__class__.__bases__\n", MOTORE_ML, "attributo non permesso"),
        (base, MOTORE_ML | {"classe": "Altra"}, "manca la classe Altra"),
        (base.replace("DEFAULT = dict", "PREDEFINITI = dict"), MOTORE_ML, "manca DEFAULT"),
        ("def x(:\n", MOTORE_ML, "python non valido"),
        (base, MOTORE_ML | {"punto": 0}, "motore"),
        (base, None, "dati del motore"),
    ]
    for testo, motore, errore in casi:
        with pytest.raises(st.Rifiutata, match=errore):
            st.carica_codice(con_spec, "fine_mese", "python", testo, "x.py", 1, "agente", motore)


def test_report_letto_e_salvato(con_spec):
    r = st.carica_report(con_spec, "fine_mese", "is", 1, "FM_IS.xlsx", xlsx(DUE, export=ORA, seriale=True), "mario")
    assert (r["fonte"], r["n_trade"], r["netto"], r["fase"]) == ("mc", 2, 600.0, "is")
    full = st.report(con_spec, r["id"])
    assert full["settings"]["StopPts"] == "90"
    t = full["trade"][0]
    assert (t["lato"], t["p_in"], t["p_out"], t["profitto"], t["run_up"], t["drawdown"]) == (1, 18000.0, 18050.0, 1000.0, 120.0, -60.0)
    assert t["t_in"] == "2024-03-04T09:30:00" and t["segnale_out"] == "X-XL"
    assert st.xlsx(con_spec, r["id"])[0] == "FM_IS.xlsx"
    assert st.stato(con_spec, "fine_mese")["passo"] == "is"
    with pytest.raises(st.Doppione, match="già caricato"):
        st.carica_report(con_spec, "fine_mese", "is", 1, "copia.xlsx", xlsx(DUE, export=ORA, seriale=True), "mario")


def test_report_esportato_prima_del_blocco_rifiutato(con_spec):
    vecchio = ORA - dt.timedelta(days=2)
    with pytest.raises(st.Rifiutata, match="prima del blocco della SPEC"):
        st.carica_report(con_spec, "fine_mese", "is", 1, "vecchio.xlsx", xlsx(DUE, export=vecchio), "mario")
    poco_prima = ORA - dt.timedelta(hours=10)                       # dentro il margine del fuso
    st.carica_report(con_spec, "fine_mese", "is", 1, "ok.xlsx", xlsx(DUE, export=poco_prima), "mario")


def test_oos_una_volta_sola_per_fonte(con_spec):
    st.carica_report(con_spec, "fine_mese", "oos", 1, "oos_motore.xlsx", xlsx(NEL_OOS, export=ORA, fonte="motore, commit abc"), "mario")
    st.carica_report(con_spec, "fine_mese", "oos", 1, "oos_mc.xlsx", xlsx(NEL_OOS[:1], export=ORA), "mario")   # MC replica
    with pytest.raises(st.Doppione, match="una volta sola"):
        st.carica_report(con_spec, "fine_mese", "oos", 1, "oos_mc_2.xlsx", xlsx(NEL_OOS[1:], export=ORA), "mario")


def test_la_fase_si_controlla_sulle_date(con_spec):
    """Un OOS dichiarato IS scavalcherebbe "una volta sola": le date dei trade lo smascherano."""
    with pytest.raises(st.Rifiutata, match="non è un IS"):
        st.carica_report(con_spec, "fine_mese", "is", 1, "travestito.xlsx", xlsx(DUE + NEL_OOS, export=ORA), "mario")
    with pytest.raises(st.Rifiutata, match="prima dell'OOS"):
        st.carica_report(con_spec, "fine_mese", "oos", 1, "oos_sbagliato.xlsx", xlsx(DUE, export=ORA), "mario")
    with pytest.raises(st.Rifiutata, match="prima dell'OOS"):
        st.carica_report(con_spec, "fine_mese", "book", 1, "book_sbagliato.xlsx", xlsx(DUE, export=ORA), "mario")
    lungo = [DUE[0], (dt.datetime(2024, 11, 4, 9, 30), 1.0, dt.datetime(2024, 11, 4, 10, 0), 1.0, 0.0)]   # 245 giorni
    with pytest.raises(st.Rifiutata, match="lo S1 ne copre 100"):
        st.carica_report(con_spec, "fine_mese", "s1", 1, "s1_lungo.xlsx", xlsx(lungo, export=ORA), "mario")
    r = st.carica_report(con_spec, "fine_mese", "s1", 1, "s1.xlsx", xlsx(NEL_OOS, export=ORA), "mario")   # S1 nell'OOS va bene
    assert r["pipeline_versione"] == 1
    assert catena.voci(con_spec, "registro")[-1]["pipeline_versione"] == 1


def test_report_senza_export_time_rifiutato(con_spec):
    with pytest.raises(st.Rifiutata, match="senza Export Time"):
        st.carica_report(con_spec, "fine_mese", "is", 1, "x.xlsx", xlsx(DUE), "mario")


def test_report_invalidi(con_spec):
    with pytest.raises(st.Rifiutata, match="non è un file .xlsx"):
        st.carica_report(con_spec, "fine_mese", "is", 1, "x.xlsx", b"non sono un xlsx", "mario")
    with pytest.raises(st.Rifiutata, match="fase"):
        st.carica_report(con_spec, "fine_mese", "forse", 1, "x.xlsx", xlsx(DUE, export=ORA), "mario")
    with pytest.raises(st.Rifiutata, match="non è bloccata"):
        st.carica_report(con_spec, "fine_mese", "is", 2, "x.xlsx", xlsx(DUE, export=ORA), "mario")


def test_report_vero_di_multicharts():
    f = TRADING_LAB / "multicharts/strategies/OvernightBiasORB/reports/OBO_S5_OOS_2025-2026.xlsx"
    if not f.exists():
        pytest.skip("report di multicharts non presente")
    import mc_report
    r = report_mc.leggi(f.read_bytes())
    assert len(r.trade) == len(mc_report.trade(str(f))) > 100
    assert r.settings["Symbol Name"] == "@NQ" and r.fonte == "mc" and r.export_time is not None
    assert r.trade[0].profitto == 985 and r.trade[0].segnale_out == "OBO-XL" and r.trade[0].run_up == 1727.5


def test_uccisione(db):
    st.crea(db, "fine_mese", "t", "user", "intraday", "NQ")
    with pytest.raises(st.Vietato, match="critic"):
        st.uccidi(db, "fine_mese", "user", "no", "agente")
    s = st.uccidi(db, "fine_mese", "critic", "nessun meccanismo", "agente")
    assert s["stato"] == "DEBUNKED" and s["uccisa"]["passo"] == "critic"
    with pytest.raises(st.Rifiutata, match="uccisa"):
        st.uccidi(db, "fine_mese", "user", "di nuovo", "mario")
    v = catena.voci(db, "registro")[-1]
    assert (v["kind"], v["step"], v["reason"]) == ("killed", "critic", "nessun meccanismo")


@pytest.mark.parametrize("tabella", ["strategia", "documento", "codice", "report", "trade"])
def test_append_only(con_spec, tabella):
    st.carica_report(con_spec, "fine_mese", "is", 1, "FM.xlsx", xlsx(DUE, export=ORA), "mario")
    st.carica_codice(con_spec, "fine_mese", "easylanguage", "Inputs: x(1);", "FM.txt", 1, "agente")
    for sql in (f"DELETE FROM {tabella}", f"TRUNCATE {tabella} CASCADE"):
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            con_spec.execute(sql)


def test_le_strategie_del_motore_passano_il_controllo():
    """Quelle che l'agente caricherà: tutte devono passare, con i dati di strategie/__init__.py."""
    if not (ENGINE / "strategie" / "__init__.py").exists():
        pytest.skip("backtest-engine/strategie non c'è")
    from strategie import STRATEGIE
    import inspect
    for chiave, m in STRATEGIE.items():
        testo = Path(inspect.getfile(m["classe"])).read_text()
        motore = {k: v for k, v in m.items() if k != "classe"} | {"classe": m["classe"].__name__}
        motore["tf"] = list(motore["tf"])
        assert st.controlla_python(testo, motore)["classe"] == m["classe"].__name__, chiave

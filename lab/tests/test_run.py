import datetime as dt
import http.server
import random
import threading

import pytest

from lab import catena, dati_lake, impostazioni, run, strategie as st
from lab.semina import TRADING_LAB, semina
from lab.tests import aiuti

STRATEGIA = '''
import datetime as dt

DEFAULT = dict(EntryTime=930, ExitTime=1400, NumContracts=1)


class Prova:
    def __init__(self, **inp):
        self.p = dict(DEFAULT, **inp)
        self.oggi = None

    def su_barra(self, ctx):
        p, b = self.p, ctx.b()
        if ctx.market_position == 0 and b.ora == p["EntryTime"] and b.data != self.oggi:
            ctx.buy("P.L", p["NumContracts"])
            self.oggi = b.data
        if ctx.market_position == 1 and b.ora >= p["ExitTime"]:
            ctx.sell("P.X")
'''
ROTTA = STRATEGIA.replace('        p, b = self.p, ctx.b()', '        p, b = self.p, ctx.b()\n        raise RuntimeError("bug voluto")')
MOTORE = dict(classe="Prova", simbolo="NQ", tf=[5], punto=20.0, comm_lato=7.5, riscaldamento=1)


def scrivi_csv(path, giorni=22, seme=7, dal=dt.date(2024, 1, 2), deriva=0.0):
    """Barre da 1 minuto in formato export MultiCharts: data, ora di chiusura HHMM, OHLC, volume."""
    rnd, prezzo = random.Random(seme), 17000.0
    righe = ["Date,Time,Open,High,Low,Close,Vol"]
    d = dal
    while giorni:
        if d.weekday() < 5:
            t = dt.datetime.combine(d, dt.time(8, 31))
            while t.time() <= dt.time(15, 0):
                o = prezzo
                prezzo = round((prezzo + rnd.gauss(deriva, 3)) * 4) / 4
                h, l = max(o, prezzo) + 0.25, min(o, prezzo) - 0.25
                righe.append(f"{t:%Y%m%d},{t:%H%M},{o},{h},{l},{prezzo},10")
                t += dt.timedelta(minutes=1)
            giorni -= 1
        d += dt.timedelta(days=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(righe) + "\n")


@pytest.fixture
def dati(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_DATI", str(tmp_path / "dati"))
    monkeypatch.delenv("DATALAKE_URL", raising=False)
    scrivi_csv(tmp_path / "dati" / "multicharts" / "NQ_1min.csv")
    return tmp_path / "dati"


@pytest.fixture
def lab(conn, dati):
    semina(conn, TRADING_LAB)
    st.crea(conn, "prova_run", "Prova delle run", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "prova_run", "ipotesi", "## Regola eseguibile\nlong alle 9:30, fuori alle 14", "agente")
    st.carica_codice(conn, "prova_run", "python", STRATEGIA, "prova.py", None, "agente", MOTORE, ipotesi_versione=1)
    return conn


def _spec(conn, slug="prova_run", testo=STRATEGIA):
    st.scrivi_documento(conn, slug, "spec", "SPEC", "agente")
    v = st.documento(conn, slug, "spec")["versione"]
    st.blocca_spec(conn, slug, v)
    return st.carica_codice(conn, slug, "python", testo, "prova.py", v, "agente", MOTORE)


def test_misura_dall_ipotesi(lab):
    aiuti.meccanica(lab, "prova_run")
    r = run.chiedi(lab, "prova_run", "misura", "agente")
    assert r["stato"] == "in coda" and r["impostazione"] == {"tipo": "perimetro", "versione": 1}
    f = run.esegui_prossima(lab, "test")
    assert f["stato"] == "fatta", f["errore"]
    assert f["dal"] == "2020-01-01" and f["al"] == "2024-12-31" and f["motore_commit"]
    assert f["dati"][0]["nome"] == "NQ_1min.csv" and len(f["dati"][0]["sha256"]) == 64
    m = f["metriche"]
    assert m["trade"] == 22 and {"wr", "rr", "null", "errori_standard", "t", "dollari_al_giorno_per_micro"} <= m.keys()
    assert f["parametri_usati"] == {"EntryTime": 930, "ExitTime": 1400, "NumContracts": 1}
    assert m["numeri"]["n"] == 22 and {"pf", "netto", "max_dd", "anni"} <= m["numeri"].keys()   # come i report, per il desk
    misura = [v for v in catena.voci(lab, "registro") if v["kind"] == "measure"][-1]
    assert misura["idea"] == "prova_run" and misura["metrics"]["trade"] == 22 and misura["perimetro_versione"] == 1
    assert isinstance(misura["sotto_soglia"], list)
    # senza destinazione: la misura contro i minimi di tutte; sotto soglia solo se le manca tutte
    assert misura["destination"] is None and set(misura["mancati_per_destinazione"]) == {"prop", "live"}
    assert misura["sopra_per"] == [d for d, m in misura["mancati_per_destinazione"].items() if not m]
    assert bool(misura["sotto_soglia"]) == (not misura["sopra_per"])
    assert st.stato(lab, "prova_run")["passo"] == "misurata"
    agente = run.per_ruolo(f, "agente")
    assert agente["metriche"] == {"trade": 22} and agente["dati"] is None
    assert catena.verifica(lab, "registro")["ok"]


def test_parametri(lab):
    with pytest.raises(st.Rifiutata, match="solo numeri"):
        run.chiedi(lab, "prova_run", "misura", "mario", {"EntryTime": "930"})
    aiuti.meccanica(lab, "prova_run", {"Inventato": 1})
    aiuti.meccanica(lab, "prova_run", {"ExitTime": 1200})
    run.chiedi(lab, "prova_run", "misura", "mario", {"Inventato": 1})
    f = run.esegui_prossima(lab)
    assert f["stato"] == "errore" and "parametri che la strategia non ha: ['Inventato']" in f["errore"]
    run.chiedi(lab, "prova_run", "misura", "mario", {"ExitTime": 1200})
    assert run.esegui_prossima(lab)["parametri_usati"]["ExitTime"] == 1200


def test_tetto_mensile(lab):
    per = impostazioni.ultima(lab, "perimetro")
    corpo = per["corpo"] | {"misura": per["corpo"]["misura"] | {"idee_al_mese_max": 1}}
    impostazioni.salva(lab, "perimetro", corpo, "una sola idea al mese", "mario", 1)
    st.crea(lab, "seconda", "Seconda", "user", "intraday", "NQ")
    st.scrivi_documento(lab, "seconda", "ipotesi", "regola", "agente")
    st.carica_codice(lab, "seconda", "python", STRATEGIA, "p.py", None, "agente", MOTORE, ipotesi_versione=1)
    aiuti.meccanica(lab, "prova_run")
    aiuti.meccanica(lab, "seconda")
    run.chiedi(lab, "prova_run", "misura", "agente")
    with pytest.raises(st.Rifiutata, match="tetto mensile raggiunto: 1 idee"):
        run.chiedi(lab, "seconda", "misura", "agente")
    run.chiedi(lab, "prova_run", "misura", "agente")               # rimisurare non è uno sguardo nuovo
    st.crea(lab, "di_prova", "Nella catena di prova", "user", "intraday", "NQ", catena_="prova")
    st.scrivi_documento(lab, "di_prova", "ipotesi", "regola", "agente")
    st.carica_codice(lab, "di_prova", "python", STRATEGIA, "p.py", None, "agente", MOTORE, ipotesi_versione=1)
    aiuti.meccanica(lab, "di_prova")
    run.chiedi(lab, "di_prova", "misura", "agente")                # la catena di prova ha il suo conto


def test_s1_e_is_solo_su_spec(lab):
    with pytest.raises(st.Rifiutata, match="legato all'ipotesi"):
        run.chiedi(lab, "prova_run", "s1", "agente")
    _spec(lab)
    aiuti.meccanica(lab, "prova_run")
    r = run.chiedi(lab, "prova_run", "s1", "agente")
    f = run.esegui_prossima(lab)
    assert f["stato"] == "fatta", f["errore"]
    assert len(f["report_ids"]) == 2 and f["al"] == "2024-01-30"      # l'ultimo giorno può essere parziale
    reps = [st.report(lab, i, con_trade=False) for i in f["report_ids"]]
    assert [(x["fase"], x["fonte"]) for x in reps] == [("s1", "motore"), ("s1", "motore")]
    assert reps[1]["nome_file"].endswith("_x10.xlsx") and abs(reps[1]["netto"]) > abs(reps[0]["netto"])
    with pytest.raises(st.Vietato):
        run.chiedi(lab, "prova_run", "is", "agente")
    run.chiedi(lab, "prova_run", "is", "mario")
    f = run.esegui_prossima(lab)
    assert f["stato"] == "fatta" and f["dal"] == "2020-01-01" and f["al"] == "2024-12-31"
    assert st.report(lab, f["report_ids"][0], con_trade=False)["fase"] == "is"
    assert st.stato(lab, "prova_run")["passo"] == "is"
    with pytest.raises(st.Rifiutata, match="l'OOS si gira solo dopo l'IS giudicato valido"):     # il passo di pipeline
        run.chiedi(lab, "prova_run", "oos", "mario")
    assert r["id"] < f["id"]


def test_strategia_che_si_rompe(lab):
    _spec(lab, testo=ROTTA)
    aiuti.meccanica(lab, "prova_run")
    run.chiedi(lab, "prova_run", "s1", "agente")
    f = run.esegui_prossima(lab)
    assert f["stato"] == "errore" and "RuntimeError: bug voluto" in f["errore"] and f["report_ids"] == []
    assert [v for v in catena.voci(lab, "registro") if v["kind"] == "run_esito"][-1]["esito"] == "errore"


def test_dati_mancanti(lab, dati):
    aiuti.meccanica(lab, "prova_run")
    (dati / "multicharts" / "NQ_1min.csv").unlink()
    run.chiedi(lab, "prova_run", "misura", "mario")
    f = run.esegui_prossima(lab)
    assert f["stato"] == "errore" and "mancano i dati di NQ" in f["errore"]


def test_idea_uccisa_non_si_rigira(lab):
    st.uccidi(lab, "prova_run", "user", "basta", "mario")
    with pytest.raises(st.Rifiutata, match="uccisa"):
        run.chiedi(lab, "prova_run", "misura", "mario")


def test_run_interrotta(lab):
    aiuti.meccanica(lab, "prova_run")
    r = run.chiedi(lab, "prova_run", "misura", "mario")
    lab.execute("INSERT INTO run_presa (run_id, lavoratore, presa_il) VALUES (%s, 'morto', now() - interval '3 days')",
                (r["id"],))
    assert run.esegui_prossima(lab) is None                          # già presa
    assert run.recupera_interrotte(lab) == 1
    f = run.leggi(lab, r["id"])
    assert f["stato"] == "errore" and "interrotta" in f["errore"]


def test_il_processo_della_strategia_non_ha_segreti(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://segreto")
    monkeypatch.setenv("LAB_TOKEN_MARIO", "x" * 40)
    env = run.ambiente(tmp_path)
    assert set(env) == {"PATH", "PYTHONPATH", "DATALAKE_DATA", "LANG", "PYTHONDONTWRITEBYTECODE"}
    assert env["DATALAKE_DATA"] == str(tmp_path)


def test_il_tetto_della_cache_arriva_al_processo(monkeypatch, tmp_path):
    monkeypatch.setenv("DATI_CACHE_MAX_GB", "3")
    assert run.ambiente(tmp_path)["DATI_CACHE_MAX_GB"] == "3"


def test_datalake_via_http(tmp_path, monkeypatch):
    """HEAD per l'ETag, GET solo se cambia; un file che sparisce su datalake sparisce dalla cache."""
    sorgente = tmp_path / "sorgente"
    scrivi_csv(sorgente / "NQ_1min.csv", giorni=2)
    scaricati = []

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(sorgente), **k)

        def translate_path(self, path):
            return str(sorgente / path.rsplit("/", 1)[-1])

        def end_headers(self):
            p = sorgente / self.path.rsplit("/", 1)[-1]
            if p.exists():
                self.send_header("ETag", f'"{p.stat().st_size}-{p.stat().st_mtime_ns}"')
            super().end_headers()

        def do_GET(self):
            scaricati.append(self.path)
            super().do_GET()

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("DATALAKE_URL", f"http://127.0.0.1:{srv.server_port}")
        monkeypatch.setenv("LAB_DATI", str(tmp_path / "cache"))
        a = dati_lake.prepara("NQ")
        assert [x["nome"] for x in a] == ["NQ_1min.csv"] and len(scaricati) == 1
        assert dati_lake.prepara("NQ") == a and len(scaricati) == 1          # stesso ETag: niente download
        scrivi_csv(sorgente / "NQ_1min.csv", giorni=3)
        b = dati_lake.prepara("NQ")
        assert len(scaricati) == 2 and b[0]["sha256"] != a[0]["sha256"]
        (sorgente / "NQ_1min.csv").unlink()
        with pytest.raises(dati_lake.ErroreDati, match="mancano i dati di NQ"):
            dati_lake.prepara("NQ")
        assert not (tmp_path / "cache" / "multicharts" / "NQ_1min.csv").exists()
    finally:
        srv.shutdown()


def test_datalake_irraggiungibile(monkeypatch, tmp_path):
    monkeypatch.setenv("DATALAKE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LAB_DATI", str(tmp_path))
    with pytest.raises(dati_lake.ErroreDati, match="non raggiungibile"):
        dati_lake.prepara("NQ")


@pytest.mark.parametrize("fuga", [
    "import statistics\nx = statistics.sys.modules\n",
    "from statistics import sys\n",
    "import collections\nx = collections._sys\n",
    "from collections import _sys\n",
    "from math import *\n",
    "import datetime\nx = datetime.sys\n",
    "x = __builtins__\n",
    "import functools\nx = functools.reduce.__globals__\n",
    "class A:\n    pass\nx = A()._segreto\n",
    "import collections.abc\n",
    "x = (lambda: 0).__code__\n",
])
def test_vie_di_fuga_dal_controllo(fuga):
    with pytest.raises(st.Rifiutata, match="non permess"):
        st.controlla_python(STRATEGIA + "\n" + fuga, MOTORE)


def test_self_con_underscore_resta_permesso():
    st.controlla_python(STRATEGIA.replace("self.oggi", "self._oggi"), MOTORE)


def test_s1_non_si_tara_e_l_agente_vede_solo_i_trade(lab):
    _spec(lab)
    aiuti.meccanica(lab, "prova_run")
    with pytest.raises(st.Rifiutata, match="non si tara"):
        run.chiedi(lab, "prova_run", "s1", "mario", {"ExitTime": 1200})
    run.chiedi(lab, "prova_run", "s1", "agente")
    f = run.esegui_prossima(lab)
    assert f["metriche"]["netto"] is not None
    assert run.per_ruolo(f, "agente")["metriche"] == {"trade": f["metriche"]["trade"]}


def test_da_root_la_strategia_gira_come_utente_senza_privilegi(lab, monkeypatch):
    import pwd
    import subprocess
    import types
    monkeypatch.setattr(run.os, "geteuid", lambda: 0)
    monkeypatch.setattr(pwd, "getpwnam", lambda n: (_ for _ in ()).throw(KeyError(n)))
    with pytest.raises(RuntimeError, match="non eseguo codice di strategie come root"):
        run.utente_strategia()
    monkeypatch.setattr(pwd, "getpwnam", lambda n: types.SimpleNamespace(pw_uid=999, pw_gid=999))
    monkeypatch.setattr(run.os, "chown", lambda *a: None)
    visto = {}
    aiuti.meccanica(lab, "prova_run")

    def finto(cmd, **kw):
        visto.update(kw)
        return subprocess.CompletedProcess(cmd, -9, b"", b"MemoryError")
    monkeypatch.setattr(run.subprocess, "run", finto)
    run.chiedi(lab, "prova_run", "misura", "mario")
    f = run.esegui_prossima(lab)
    assert visto["user"] == "strategia" and visto["group"] == "strategia" and "preexec_fn" not in visto
    assert "DATABASE_URL" not in visto["env"]
    assert f["stato"] == "errore" and "codice -9" in f["errore"] and "MemoryError" in f["errore"]



def test_l_oos_del_motore_non_e_un_secondo_sguardo(lab, monkeypatch):
    """Un OOS di MC già caricato, o una run OOS che ha calcolato prima di fallire, contano come lo sguardo."""
    from lab import verdetti
    k = _spec(lab)
    monkeypatch.setattr(verdetti, "finale", lambda c, slug, fase: {"esito": "passa"} if fase == "is" else None)
    monkeypatch.setattr(verdetti, "chiusa", lambda c, slug: None)
    run._oos_permesso(lab, "prova_run")                               # niente ancora: si può

    # una run OOS finita in errore DOPO il calcolo (metriche salvate) conta
    rid = lab.execute("INSERT INTO run (slug, tipo, codice_versione, parametri, impostazione_tipo, impostazione_versione, "
                      "autore) VALUES ('prova_run', 'oos', %s, '{}', 'pipeline_prop', 1, 'mario') RETURNING id",
                      (k["versione"],)).fetchone()[0]
    lab.execute("INSERT INTO run_esito (run_id, esito, metriche, errore) VALUES (%s, 'errore', 'null', 'dati: giù')", (rid,))
    run._oos_permesso(lab, "prova_run")                               # errore prima del calcolo: si può rifare
    rid2 = lab.execute("INSERT INTO run (slug, tipo, codice_versione, parametri, impostazione_tipo, impostazione_versione, "
                       "autore) VALUES ('prova_run', 'oos', %s, '{}', 'pipeline_prop', 1, 'mario') RETURNING id",
                       (k["versione"],)).fetchone()[0]
    lab.execute("INSERT INTO run_esito (run_id, esito, metriche, errore) VALUES (%s, 'errore', %s, 'report non salvato')",
                (rid2, '{"trade": 12, "netto": 340.0}'))
    with pytest.raises(st.Doppione, match=f"run {rid2}"):
        run._oos_permesso(lab, "prova_run")


def test_un_oos_di_multicharts_blocca_il_motore(lab, monkeypatch):
    from lab import verdetti
    from lab.tests.test_strategie import xlsx
    k = _spec(lab)
    monkeypatch.setattr(verdetti, "finale", lambda c, slug, fase: {"esito": "passa", "giudizio_id": 0}
                        if fase == "is" else None)
    monkeypatch.setattr(verdetti, "chiusa", lambda c, slug: None)
    aiuti.revisione(lab, "prova_run")
    ora = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    tr = [(dt.datetime(2025, 2, 3, 9, 30), 1.0, dt.datetime(2025, 2, 3, 10, 0), 2.0, 20.0)]
    st.carica_report(lab, "prova_run", "oos", k["doc_versione"], "oos_mc.xlsx", xlsx(tr, export=ora), "mario")
    with pytest.raises(st.Doppione, match="c'è già un report OOS di prova_run \\(mc\\)"):
        run._oos_permesso(lab, "prova_run")


def test_orizzonte_e_notte_del_motore_devono_andare_insieme(lab):
    """Un'idea daily misurata da un motore che chiude a fine sessione darebbe i numeri di un'altra strategia."""
    per = impostazioni.ultima(lab, "perimetro")
    orizzonti = per["corpo"]["orizzonti"] | {"daily": per["corpo"]["orizzonti"]["daily"] | {"attivo": True,
                                                                                               "misura": "motore"}}
    impostazioni.salva(lab, "perimetro", per["corpo"] | {"orizzonti": orizzonti}, "daily acceso", "mario", 1)
    st.crea(lab, "di_notte", "Tiene la notte", "user", "daily", "NQ")
    st.scrivi_documento(lab, "di_notte", "ipotesi", "regola", "agente")
    st.carica_codice(lab, "di_notte", "python", STRATEGIA, "p.py", None, "agente", MOTORE, ipotesi_versione=1)
    with pytest.raises(st.Rifiutata, match="chiuderebbe le posizioni a fine sessione"):
        run.chiedi(lab, "di_notte", "misura", "agente")
    st.carica_codice(lab, "di_notte", "python", STRATEGIA, "p.py", None, "agente", MOTORE | {"notte": True},
                     ipotesi_versione=1)
    aiuti.meccanica(lab, "di_notte")
    assert run.chiedi(lab, "di_notte", "misura", "agente")["stato"] == "in coda"
    st.carica_codice(lab, "prova_run", "python", STRATEGIA, "p.py", None, "agente", MOTORE | {"notte": True},
                     ipotesi_versione=1)
    with pytest.raises(st.Rifiutata, match="terrebbe le posizioni oltre la sessione"):
        run.chiedi(lab, "prova_run", "meccanica", "agente")         # intraday: flat a fine giornata


def _minuti(*tratti):
    """Barre da 1 minuto finte, dalla chiusura del primo minuto alla chiusura dell'ultimo di ogni tratto."""
    out = []
    for da, a in tratti:
        t = da
        while t <= a:
            out.append((t, 100.0, 100.5, 99.5, 100.0, 1))
            t += dt.timedelta(minutes=1)
    return out


class _CompraSubito:
    def __init__(self):
        self.p = {}

    def su_barra(self, ctx):
        if ctx.market_position == 0 and not ctx.chiusi:
            ctx.buy("L", 1)


@pytest.mark.parametrize("tf, sessione", [(5, False), (60, False), (240, False), (240, True)])
def test_motore_chiude_a_fine_sessione_se_non_tiene_la_notte(tf, sessione):
    """Con barre da 60 o 240 minuti il trade non chiude sulla barra in cui entra: chiude alle 16:00."""
    import motore
    from dati import aggrega
    mins = _minuti((dt.datetime(2024, 1, 7, 17, 1), dt.datetime(2024, 1, 8, 16, 0)),
                   (dt.datetime(2024, 1, 8, 17, 1), dt.datetime(2024, 1, 9, 9, 0)))
    for notte, uscita, ora in ((False, "EOD", dt.datetime(2024, 1, 8, 16, 0)), (True, "FINE", None)):
        tr = motore.Motore(aggrega(mins, tf, sessione), _CompraSubito(), esci_a_chiusura=not notte).gira()
        assert [x.nome_out for x in tr] == [uscita]
        assert tr[0].t_in <= dt.datetime(2024, 1, 8, 1, 0)       # entra di notte, non sulla barra delle 16
        if ora:
            assert tr[0].t_out == ora


def test_barre_dall_apertura_della_sessione():
    from dati import aggrega
    mins, t = [], dt.datetime(2024, 1, 7, 17, 1)
    for fine, dopo in ((dt.datetime(2024, 1, 8, 16, 0), dt.datetime(2024, 1, 8, 17, 1)),
                       (dt.datetime(2024, 1, 9, 0, 30), None)):
        while t <= fine:
            mins.append((t, 1.0, 2.0, 0.5, 1.5, 1))
            t += dt.timedelta(minutes=1)
        t = dopo
    b = aggrega(mins, 240, sessione=True)
    assert [x.t.strftime("%d %H:%M") for x in b] == ["07 21:00", "08 01:00", "08 05:00", "08 09:00", "08 13:00",
                                                     "08 16:00", "08 21:00", "09 01:00"]
    assert [len(x.sub) for x in b] == [240] * 5 + [180, 240, 210]
    assert aggrega(mins, 240)[0].t.strftime("%H:%M") == "20:00"     # senza sessione: l'orologio
    spostati = [(r[0] + dt.timedelta(hours=1),) + r[1:] for r in mins]
    assert [x.t - y.t for x, y in zip(aggrega(spostati, 240, sessione=True), b)] == [dt.timedelta(hours=1)] * len(b)
    assert [(x.t, x.o, x.h, x.l, x.c) for x in aggrega(mins, 5, sessione=True)] == \
        [(x.t, x.o, x.h, x.l, x.c) for x in aggrega(mins, 5)]          # 17:00 cade sull'orologio dei 5 minuti


def test_sessione_che_apre_in_ritardo_conta_dall_ora_intera():
    """Un primo minuto alle 17:03 non sposta le barre a 4 ore: partono comunque dalle 17:00."""
    from dati import aggrega
    mins = _minuti((dt.datetime(2024, 1, 7, 17, 3), dt.datetime(2024, 1, 8, 16, 0)),
                   (dt.datetime(2024, 1, 8, 17, 31), dt.datetime(2024, 1, 9, 2, 0)))
    b = aggrega(mins, 240, sessione=True)
    assert [x.t.strftime("%d %H:%M") for x in b] == ["07 21:00", "08 01:00", "08 05:00", "08 09:00", "08 13:00",
                                                     "08 16:00", "08 21:00", "09 01:00", "09 05:00"]
    assert len(b[0].sub) == 238 and len(b[6].sub) == 210 and b[0].ini == dt.datetime(2024, 1, 7, 17, 3)


def test_misura_con_lo_slippage_del_perimetro(lab):
    """Lo slippage del perimetro si toglie in dollari da ogni trade della misura: 1 tick per lato su NQ = 10 $."""
    aiuti.meccanica(lab, "prova_run")
    run.chiedi(lab, "prova_run", "misura", "agente")
    senza = run.esegui_prossima(lab, "test")["metriche"]
    per = impostazioni.ultima(lab, "perimetro")
    impostazioni.salva(lab, "perimetro", per["corpo"] | {"costi": {"slippage_tick_per_lato": 1}}, "slippage",
                       "mario", per["versione"])
    run.chiedi(lab, "prova_run", "misura", "agente")
    con = run.esegui_prossima(lab, "test")["metriche"]
    assert senza["slippage_tick_per_lato"] == 0 and con["slippage_tick_per_lato"] == 1
    assert con["media_per_trade"] == pytest.approx(senza["media_per_trade"] - 10)
    assert con["numeri"]["netto"] == pytest.approx(senza["numeri"]["netto"] - 10 * con["trade"])
    # la curva: un punto per trade, netta di slippage; nell'elenco solo quanti punti, intera leggendo la run
    assert len(con["curva"]) == con["trade"]
    assert sum(d for _, d in con["curva"]) == pytest.approx(con["numeri"]["netto"], abs=0.05 * con["trade"])
    ultima = run.elenco(lab, "prova_run")[-1]
    assert "curva" not in ultima["metriche"] and ultima["metriche"]["curva_punti"] == con["trade"]
    assert run.leggi(lab, ultima["id"])["metriche"]["curva"] == con["curva"]
    misure = [e for e in st.eventi(lab, "prova_run") if e["kind"] == "measure"]
    assert misure and all("curva" not in e["metrics"] for e in misure)
    assert {e["statistica"] for e in misure} == {"errori_standard"}         # il perimetro dei test non ha t_min
    # con il t nel perimetro (v6) la misura lo dice, e i minimi mancati sono sul t
    per = impostazioni.ultima(lab, "perimetro")
    dest = {d: {k: v for k, v in x.items() if k != "errori_standard_min"} | {"t_min": 50.0}
            for d, x in per["corpo"]["destinazioni"].items()}
    impostazioni.salva(lab, "perimetro", per["corpo"] | {"destinazioni": dest}, "col t", "mario", per["versione"])
    run.chiedi(lab, "prova_run", "misura", "agente")
    run.esegui_prossima(lab, "test")
    e = [e for e in st.eventi(lab, "prova_run") if e["kind"] == "measure"][-1]
    assert e["statistica"] == "t" and e["sopra_per"] == [] and all(
        m[0].startswith("t ") and m[0].endswith("< 50.0") for m in e["mancati_per_destinazione"].values())
    # il mercato vince su costi: NQ a 2 tick per lato
    per = impostazioni.ultima(lab, "perimetro")
    mercati = per["corpo"]["mercati"] | {"NQ": per["corpo"]["mercati"]["NQ"] | {"slippage_tick_per_lato": 2}}
    impostazioni.salva(lab, "perimetro", per["corpo"] | {"mercati": mercati}, "NQ a 2", "mario", per["versione"])
    run.chiedi(lab, "prova_run", "misura", "agente")
    nq2 = run.esegui_prossima(lab, "test")["metriche"]
    assert nq2["slippage_tick_per_lato"] == 2 and nq2["media_per_trade"] == pytest.approx(senza["media_per_trade"] - 20)


CON_SERIE = STRATEGIA.replace("def __init__(self, **inp):", "def __init__(self, extra=None, **inp):")


def _scrivi_serie(dati, ultimo, eta=",14"):
    (dati / "multicharts" / "NQ_cot.csv").write_text(
        "date,time,asof,nc_long" + (",eta_max_giorni" if eta else "") + f"\n{ultimo},1430,{ultimo},7{eta}\n")


def test_serie_in_piu_vecchia_ferma_la_run_e_si_vede(lab, dati):
    _spec(lab, testo=CON_SERIE)
    st.carica_codice(lab, "prova_run", "python", CON_SERIE, "prova.py",
                     st.documento(lab, "prova_run", "spec")["versione"], "agente", MOTORE | {"extra": ["cot"]})
    aiuti.meccanica(lab, "prova_run")
    _scrivi_serie(dati, 20231201)                                 # la run s1 finisce il 30/01/2024
    run.chiedi(lab, "prova_run", "s1", "agente")
    f = run.esegui_prossima(lab)
    assert f["stato"] == "errore" and "serie troppo vecchia" in f["errore"] and "NQ_cot.csv" in f["errore"]
    _scrivi_serie(dati, 20240126)
    run.chiedi(lab, "prova_run", "s1", "agente")
    f = run.esegui_prossima(lab)
    assert f["stato"] == "fatta", f["errore"]
    assert [(x["nome"], x.get("eta_max_giorni")) for x in f["dati"]] == [("NQ_1min.csv", None), ("NQ_cot.csv", 14)]


def test_una_serie_senza_eta_si_vede_nell_impronta(tmp_path, monkeypatch, dati):
    _scrivi_serie(dati, 20200103, eta="")
    assert dati_lake.prepara("NQ", ["cot"])[-1]["eta_max_giorni"] is None

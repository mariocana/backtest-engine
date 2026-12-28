"""Il modello in avanti quando i dati finiscono a metà seduta (28/12/2026): la chiusura di fine sessione all'ultima
barra caricata è un trade chiuso solo se la seduta dell'asset è finita davvero; se no è una posizione aperta."""
import datetime as dt

import dati as barre
from lab import esecutore, impostazioni, modello
from lab.tests.test_run import MOTORE, dati, lab  # noqa: F401  (fixture)

# entra all'ora EntraOra (una volta al giorno) e non esce mai: chiude solo il motore
STRATEGIA = """
DEFAULT = dict(EntraOra=1800)


class Notte:
    def __init__(self, **inp):
        self.p = dict(DEFAULT, **inp)

    def su_barra(self, ctx):
        if ctx.market_position == 0 and ctx.b().ora == self.p["EntraOra"]:
            ctx.buy("N.L", 1)
"""


def minuti(*tratti):
    """Righe da 1 minuto dentro i tratti (da, a], ora di Chicago; il prezzo sale di un tick al minuto."""
    righe, p = [], 17000.0
    for da, a in tratti:
        t = dt.datetime.fromisoformat(da)
        while t < dt.datetime.fromisoformat(a):
            t += dt.timedelta(minutes=1)
            p += 0.25
            righe.append(f"{t:%Y%m%d},{t:%H%M},{p},{p},{p},{p},10")
    return righe


def gira(tmp_path, monkeypatch, tratti, dal, ore=0, entra=1800, tipo="modello", al=None):
    f = tmp_path / "multicharts" / "NQ_1min.csv"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(["Date,Time,Open,High,Low,Close,Vol"] + minuti(*tratti)) + "\n")
    monkeypatch.setattr(barre, "DATI", str(tmp_path))
    monkeypatch.setattr(barre, "CACHE", str(tmp_path / "cache" / str(len(list(tmp_path.glob("cache/*"))))))
    lavoro = tmp_path / "lavoro"
    lavoro.mkdir(exist_ok=True)
    motore = dict(classe="Notte", simbolo="NQ", tf=[15], punto=20.0, comm_lato=7.5, riscaldamento=1, ore=ore)
    return esecutore.esegui({"tipo": tipo, "codice": STRATEGIA, "motore": motore, "parametri": {"EntraOra": entra},
                             "nome": "notte", "dal": dal, "al": al, "s1_giorni": 1}, lavoro)


def uscite(lista):
    return [(t["t_out"], t["nome_out"]) for t in lista]


# mercoledì 23/12/2026 sera: la seduta continua oltre mezzanotte
NOTTE = [("2026-12-23T17:00", "2026-12-24T12:15")]


def test_posizione_notturna_a_meta_seduta_è_aperta(tmp_path, monkeypatch):
    r = gira(tmp_path, monkeypatch, NOTTE, "2026-12-23")
    assert r["al"] == "2026-12-23" and r["trade"] == []
    assert uscite(r["aperti"]) == [("2026-12-24T00:00:00", "FINE")]


def test_con_i_dati_oltre_la_fine_vera_il_trade_è_chiuso(tmp_path, monkeypatch):
    r = gira(tmp_path, monkeypatch, NOTTE + [("2026-12-27T17:00", "2026-12-27T20:00")], "2026-12-23", al="2026-12-24")
    assert uscite(r["trade"]) == [("2026-12-24T12:15:00", "EOD")] and r["aperti"] == []


def test_con_l_orologio_spostato_di_un_ora(tmp_path, monkeypatch):
    """Il caso dell'oro (ore=1, orari di New York): tagliato al 23/12 il trade è aperto."""
    r = gira(tmp_path, monkeypatch, NOTTE, "2026-12-23", ore=1, entra=1900)
    assert r["trade"] == [] and uscite(r["aperti"]) == [("2026-12-24T01:00:00", "FINE")]


def test_venerdi_la_seduta_è_finita(tmp_path, monkeypatch):
    """al = venerdì 18/12: dopo il taglio c'è solo la domenica sera."""
    tratti = [("2026-12-18T08:00", "2026-12-18T16:00"), ("2026-12-20T17:00", "2026-12-20T18:00")]
    r = gira(tmp_path, monkeypatch, tratti, "2026-12-18", entra=900, al="2026-12-18")
    assert uscite(r["trade"]) == [("2026-12-18T16:00:00", "EOD")] and r["aperti"] == []


def test_festa_e_chiusura_anticipata(tmp_path, monkeypatch):
    """24/12 chiuso alle 12:15, il 25 niente, si riapre il 27 alle 17:00: al = 24, 25 o 26 è uguale."""
    tratti = [("2026-12-24T08:00", "2026-12-24T12:15"), ("2026-12-27T17:00", "2026-12-27T18:00")]
    for al in ("2026-12-24", "2026-12-26"):
        r = gira(tmp_path, monkeypatch, tratti, "2026-12-24", entra=900, al=al)
        assert uscite(r["trade"]) == [("2026-12-24T12:15:00", "EOD")] and r["aperti"] == []


def test_pausa_del_giorno(tmp_path, monkeypatch):
    """Chiusa alle 16:00 e riaperta il giorno dopo: un'ora e più di pausa dopo l'ultima barra, il trade è chiuso."""
    tratti = [("2026-12-15T08:00", "2026-12-15T16:00"), ("2026-12-16T00:00", "2026-12-16T02:00")]
    r = gira(tmp_path, monkeypatch, tratti, "2026-12-15", entra=900)
    assert uscite(r["trade"]) == [("2026-12-15T16:00:00", "EOD")] and r["aperti"] == []


def test_backtest_e_repliche_non_cambiano(tmp_path, monkeypatch):
    """Sugli stessi dati tagliati a metà seduta gli altri giri chiudono come prima."""
    r = gira(tmp_path, monkeypatch, NOTTE, "2026-12-23", tipo="replica", al="2026-12-23")
    assert [t["t_out"] for t in r["trade"]] == ["2026-12-24T00:00:00"]


def test_nel_lab_la_posizione_aperta_sta_fuori_da_netto_e_trade(lab, dati):
    """Il giro intero: aperta non conta in trade, punti e panchina; con la seduta finita entra fra i chiusi."""
    f = dati / "multicharts" / "NQ_1min.csv"
    testa = "Date,Time,Open,High,Low,Close,Vol"
    f.write_text("\n".join([testa] + minuti(*NOTTE)) + "\n")
    voce = {"slug": "prova_run", "dal": "2026-12-23", "fino": None}
    from lab import strategie as st
    st.carica_codice(lab, "prova_run", "python", STRATEGIA, "notte.py", None, "agente",
                     MOTORE | {"classe": "Notte", "tf": [15]}, ipotesi_versione=1)
    impostazioni.salva(lab, "book", {"prop": "lucidflex_50k", "deciso_il": "2026-12-23",
                                     "strategie": [{"slug": "prova_run", "micro": 1}]}, "prova", "mario", 0)
    modello._VISTI.clear()
    assert modello.gira(lab, voce)["esito"] == "ok"
    p = modello.panchina(lab, ("book",))[0]
    assert (p["trade"], p["netto"], p["aperti"], p["pf"], p["max_dd"]) == (0, 0, 1, None, 0.0)

    f.write_text("\n".join([testa] + minuti(*NOTTE, ("2026-12-27T17:00", "2026-12-27T17:30"))) + "\n")
    modello._VISTI.clear()
    assert modello.gira(lab, voce, forza=True)["esito"] == "ok"          # niente "cambiato": prima era aperta
    p = modello.panchina(lab, ("book",))[0]
    assert p["trade"] == 1 and p["aperti"] == 0 and p["netto"] != 0
    modello._VISTI.clear()


def test_i_campi_che_la_pagina_legge(lab, dati):
    """I nomi che il desk legge (mario-desk/web/src/lib/lab.ts): con un nome sbagliato la pagina non se ne accorge."""
    from lab import paperlab
    impostazioni.salva(lab, "book", {"prop": "lucidflex_50k", "deciso_il": "2024-01-10",
                                     "strategie": [{"slug": "prova_run", "micro": 1}]}, "prova", "mario", 0)
    modello._VISTI.clear()
    modello.aggiorna(lab)
    p = modello.panchina(lab, ("book",))[0]
    assert p["replica"] == "non registrata" and p["vecchio"] is True and p["al"] == "2024-01-30"
    lab.execute("INSERT INTO paperlab_giro (mercato, al, impronta, commit_motore, esito) "
                "VALUES ('NQ', '2024-01-30', '[]', '?', 'ok')")
    lab.execute("INSERT INTO paperlab_giro (mercato, impronta, commit_motore, esito, errore) "
                "VALUES ('NQ', '[]', '?', 'errore', 'boom')")
    giro, = paperlab.elenco(lab)["giri"]
    assert (giro["al"], giro["dati_al"], giro["vecchio"]) == (None, "2024-01-30", True)
    modello._VISTI.clear()

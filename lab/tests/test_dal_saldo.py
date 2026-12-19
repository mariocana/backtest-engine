"""I numeri di un conto live dalla sentinella (19/12/2026): trade, vinti e P&L dal saldo, senza modello e senza scrivere
niente nel conto. Il diario finto ha le stranezze vere del 14/12: il fill doppio (MNQ e NQ), il saldo chiuso vecchio
alla foto dell'uscita, un deposito senza fill e una posizione ancora aperta."""
import datetime as dt
import json

import pytest

from lab import archivio, conti, storico, trade_reali
from lab.semina import TRADING_LAB, semina
from lab.strategie import Rifiutata

pytestmark = pytest.mark.skipif(not archivio.disponibile(), reason="servono i report di MultiCharts nel Lab")
CID = "2026-12-14_live_prova"
UTC = dt.timezone.utc


def t(ora: str, giorno: str = "2026-12-14") -> dt.datetime:
    return dt.datetime.fromisoformat(f"{giorno}T{ora}").replace(tzinfo=UTC)


class Diario:
    def __init__(self, conn, cid=CID):
        self.conn, self.cid, self.riga = conn, cid, 0

    def scrivi(self, tipo, ts, dati):
        self.riga += 1
        self.conn.execute("INSERT INTO sentinella_riga (file, riga, tipo, ts, account, conto, dati, seq) "
                          "VALUES ('t', %s, %s, %s, 'SIM 001', %s, %s, %s)",
                          (self.riga, tipo, ts, self.cid, json.dumps({"tipo": tipo, **dati}), self.riga))

    def foto(self, ts, equity, aperto=0.0, posizioni=None):
        self.scrivi("foto", ts, {"equity": equity, "pnl_aperto": aperto, "posizioni": posizioni or []})

    def fill(self, ts, simbolo, prima, dopo, prezzo, saldo_prima, saldo_dopo, cambiati=1):
        self.scrivi("fill", ts, {"simbolo": simbolo, "qta_prima": prima, "qta_dopo": dopo, "ts_prima": ts.isoformat(),
                                 "prezzo_medio_prima": prezzo if prima else None, "prezzo_medio_dopo": prezzo if dopo else None,
                                 "saldo_chiuso_prima": saldo_prima, "saldo_chiuso_dopo": saldo_dopo, "simboli_cambiati": cambiati})


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    storico.importa(conn, storico.piano([v for v in storico.MANIFESTO if v.slug in ("drift_pullback",)]))
    return conn


def apri_live(conn, cid=CID, **corpo):
    return conti.apri(conn, cid, "live", {"broker": "TradeStationPaper", "account_id": "SIM 001",
                                          "strategie": [{"slug": "drift_pullback", "micro": 1.0}]} | corpo, "prova", "mario")


def diario_14_12(conn):
    d = Diario(conn)
    d.foto(t("15:24:55"), 1000.0)
    # 1° trade, short: MultiCharts scrive la posizione due volte (MNQH27 e NQH27); all'uscita il saldo chiuso del
    # fill e della foto è ancora quello di prima (equity 709 con P&L aperto -291 e nessuna posizione), poi si aggiorna
    for sim in ("MNQH27", "NQH27"):
        d.fill(t("17:29:44"), sim, 0, -1.0, 26382.0, 1000.0, 1000.0, cambiati=2)
    d.foto(t("17:29:45"), 1000.0)
    for sim in ("MNQH27", "NQH27"):
        d.fill(t("19:03:34"), sim, -1.0, 0, 26382.0, 1000.0, 1000.0, cambiati=2)
    d.foto(t("19:03:34"), 709.0, aperto=-291.0)
    d.foto(t("19:04:37"), 708.5)
    # 2° trade, long, +100: il fill ha già il saldo giusto
    d.fill(t("20:10:00"), "MNQH27", 0, 1.0, 26300.0, 708.5, 708.5)
    d.foto(t("20:10:30"), 708.5, aperto=40.0, posizioni=[{"simbolo": "MNQH27", "qta": 1, "prezzo_medio": 26300.0, "pnl_aperto": 40.0}])
    d.fill(t("20:30:00"), "MNQH27", 1.0, 0, 26300.0, 708.5, 808.5)
    d.foto(t("20:30:05"), 808.5)
    # un deposito di 500 senza nessun fill, il giorno dopo
    d.foto(t("15:00:00", "2026-12-15"), 808.5)
    d.foto(t("15:01:00", "2026-12-15"), 1308.5)
    # una posizione ancora aperta, +30 non realizzati
    d.fill(t("16:00:00", "2026-12-15"), "MNQH27", 0, 1.0, 26400.0, 1308.5, 1308.5)
    d.foto(t("16:00:30", "2026-12-15"), 1338.5, aperto=30.0,
           posizioni=[{"simbolo": "MNQH27", "qta": 1, "prezzo_medio": 26400.0, "pnl_aperto": 30.0}])


def test_trade_vinti_e_pnl_dal_saldo(lab):
    apri_live(lab)
    diario_14_12(lab)
    r = trade_reali.dal_saldo(lab, CID)
    assert r["foto"] and r["trade"] == 2 and r["vinti"] == 1                    # il doppione conta una volta; l'aperta non è un trade
    assert r["saldo_inizio_usd"] == 1000.0 and r["saldo_usd"] == 1308.5          # il saldo chiuso toglie l'aperto (+30)
    assert r["aperto_usd"] == 30.0 and r["equity_usd"] == 1338.5
    assert r["realizzato_usd"] == 308.5                                         # include il deposito: la sentinella non lo distingue
    assert r["pnl_trade_usd"] == -191.5                                         # -291.5 (saldo corretto dopo l'uscita) e +100
    assert [(x["importo_usd"], x["ts"][:16]) for x in r["variazioni_senza_fill"]] == [(500.0, "2026-12-15T15:01")]
    assert r["commissioni_usd"] is None                                         # i fill non le portano


def test_senza_deposito_il_realizzato_torna_con_i_trade(lab):
    apri_live(lab)
    d = Diario(lab)
    d.foto(t("15:00:00"), 5000.0)
    d.fill(t("15:10:00"), "MNQH27", 0, 1.0, 100.0, 5000.0, 5000.0)
    d.fill(t("15:20:00"), "MNQH27", 1.0, 0, 100.0, 5000.0, 5081.0)
    d.foto(t("15:21:00"), 5081.0)
    r = trade_reali.dal_saldo(lab, CID)
    assert (r["trade"], r["vinti"], r["realizzato_usd"], r["pnl_trade_usd"], r["variazioni_senza_fill"]) == (1, 1, 81.0, 81.0, [])


def test_senza_foto_niente_numeri(lab):
    apri_live(lab)
    assert trade_reali.dal_saldo(lab, CID) == {"conto": CID, "foto": False}
    c = conti.leggi(lab, CID)
    assert c["dal_saldo"] == {"conto": CID, "foto": False}
    assert conti.totali([{"destinazione": "live", **conti.elenco(lab)["conti"][0]}])["pnl_netto_usd"] == 0   # nessun numero inventato


def test_il_conto_porta_i_numeri_ma_non_li_scrive(lab):
    apri_live(lab, prova=False)
    diario_14_12(lab)
    c = conti.leggi(lab, CID)
    assert c["dal_saldo"]["trade"] == 2 and c["versione"]["corpo"]["trade"] is None
    assert c["versione"]["corpo"]["pnl_netto_usd"] is None and len(c["versioni"]) == 1
    e = conti.elenco(lab, "live")
    assert e["conti"][0]["dal_saldo"]["realizzato_usd"] == 308.5 and e["totali"]["pnl_netto_usd"] == 308.5
    assert e["totali"]["payout_usd"] == 0
    # a mano vale a mano: non si sovrascrive, e i totali usano quello
    c2 = conti.aggiorna(lab, CID, c["versione"]["corpo"] | {"pnl_netto_usd": 77.0, "trade": 3, "vinti": 2}, "dal report", "mario", 1)
    assert c2["versione"]["corpo"]["pnl_netto_usd"] == 77.0 and c2["dal_saldo"]["realizzato_usd"] == 308.5
    assert conti.elenco(lab, "live")["totali"]["pnl_netto_usd"] == 77.0


def test_il_payout_e_delle_prop(lab):
    with pytest.raises(Rifiutata, match="payout"):
        apri_live(lab, payout_usd=100.0)
    c = apri_live(lab)
    assert c["versione"]["corpo"]["payout_usd"] == 0.0
    with pytest.raises(Rifiutata, match="payout"):
        conti.aggiorna(lab, CID, c["versione"]["corpo"] | {"payout_usd": 5.0}, "no", "mario", 1)
    # un conto prop con payout conta nei totali, e un live accanto non lo cambia
    from lab import impostazioni
    pe = impostazioni.ultima(lab, "prop_eval")
    conti.apri(lab, "p1", "prop", {"prop": "lucidflex_50k", "prop_eval_versione": pe["versione"], "esito": "funded chiuso",
                                   "strategie": [{"slug": "drift_pullback", "micro": 1}], "payout_usd": 1500.0, "costo_usd": 80.0},
               "prop", "mario")
    t_ = conti.elenco(lab)["totali"]
    assert (t_["payout_usd"], t_["guadagno_usd"]) == (1500.0, 1420.0)

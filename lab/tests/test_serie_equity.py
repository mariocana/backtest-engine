"""La serie dell'equity di un conto per il grafico (sentinella.serie, 19/12/2026): ridotta nel server, con gli
estremi di ogni intervallo, i buchi lasciati vuoti, niente prima della prima foto."""
import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient

from lab import sentinella

CID = "2026-12-14_live_serie"
UTC = dt.timezone.utc
ORA = dt.datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
MARIO = "m" * 40


class Diario:
    def __init__(self, conn, cid=CID):
        self.conn, self.cid, self.riga = conn, cid, 0

    def foto(self, ts, equity, aperto=0.0, limite=None, tipo="foto", **altro):
        self.riga += 1
        dati = {"tipo": tipo, "equity": equity, "pnl_aperto": aperto, "limite": limite, **altro}
        self.conn.execute("INSERT INTO sentinella_riga (file, riga, tipo, ts, account, conto, dati, seq) "
                          "VALUES (%s, %s, %s, %s, 'SIM 001', %s, %s, %s)",
                          (self.cid, self.riga, tipo, ts, self.cid, json.dumps(dati), self.riga))

    def minuti(self, da, valori, **kw):
        """Una foto al minuto da `da`, con equity dai valori."""
        for i, v in enumerate(valori):
            self.foto(da + dt.timedelta(minutes=i), v, **kw)


def test_conto_senza_foto(conn):
    s = sentinella.serie(conn, CID, "tutto", ORA)
    assert s["punti"] == [] and s["dal"] is None and s["foto"] == 0 and s["foto_totali"] == 0 and not s["con_limite"]


def test_gli_estremi_sopravvivono_alla_riduzione(conn):
    d = Diario(conn)
    inizio = ORA - dt.timedelta(hours=20)
    v = [100 + (i % 7) for i in range(1200)]               # 20 ore di foto al minuto
    v[301], v[302] = 5000.0, -400.0                        # un picco e una buca isolati
    d.minuti(inizio, v)
    s = sentinella.serie(conn, CID, "giorno", ORA, punti=50)
    eq = [p["equity"] for p in s["punti"]]
    assert len(eq) < 50 * 6 + 1 and len(eq) < 1200 // 3     # ridotta davvero
    assert max(eq) == 5000.0 and min(eq) == -400.0
    assert eq[0] == v[0] and eq[-1] == v[-1]                # primo e ultimo valore
    assert [p["ts"] for p in s["punti"]] == sorted(p["ts"] for p in s["punti"])
    assert not any(p["buco"] for p in s["punti"])           # foto ogni minuto: nessun buco
    assert s["foto"] == 1200 and s["dal"] == inizio.isoformat() and s["ultima"] == (inizio + dt.timedelta(minutes=1199)).isoformat()


def test_il_saldo_chiuso_non_si_perde(conn):
    """Il saldo chiuso (equity meno aperto) ha i suoi estremi: restano anche se l'equity non li ha."""
    d = Diario(conn)
    inizio = ORA - dt.timedelta(hours=10)
    for i in range(600):
        d.foto(inizio + dt.timedelta(minutes=i), 1000.0, aperto=-300.0 if i == 200 else 0.0)  # equity 1000, saldo 1300 una volta
    s = sentinella.serie(conn, CID, "giorno", ORA, punti=20)
    assert max(p["equity"] - p["aperto"] for p in s["punti"]) == 1300.0


def test_un_buco_non_si_unisce(conn):
    d = Diario(conn)
    inizio = ORA - dt.timedelta(hours=5)
    d.minuti(inizio, [100.0] * 30)
    d.minuti(inizio + dt.timedelta(minutes=30 + 79), [200.0] * 30)    # sentinella ferma per 79 minuti
    s = sentinella.serie(conn, CID, "giorno", ORA, punti=10)
    buchi = [p for p in s["punti"] if p["buco"]]
    assert len(buchi) == 1 and buchi[0]["equity"] == 200.0
    dopo = s["punti"].index(buchi[0])
    assert s["punti"][dopo - 1]["equity"] == 100.0           # il punto prima del buco è l'ultimo vecchio


def test_foto_ogni_minuto_nel_weekend_non_e_un_buco(conn):
    d = Diario(conn)
    sabato = dt.datetime(2026, 12, 19, 0, 0, tzinfo=UTC)
    d.minuti(sabato, [100.0 + i for i in range(600)])          # mercato chiuso, ma le foto arrivano
    s = sentinella.serie(conn, CID, "settimana", ORA)
    assert s["punti"] and not any(p["buco"] for p in s["punti"])


def test_il_periodo_e_niente_prima_della_prima_foto(conn):
    d = Diario(conn)
    primo = ORA - dt.timedelta(days=3)
    d.minuti(primo, [10.0 * i for i in range(60)])             # tre giorni fa, un'ora
    d.minuti(ORA - dt.timedelta(hours=2), [500.0, 501.0, 502.0])
    giorno = sentinella.serie(conn, CID, "giorno", ORA)
    sett = sentinella.serie(conn, CID, "settimana", ORA)
    tutto = sentinella.serie(conn, CID, "tutto", ORA)
    assert [p["equity"] for p in giorno["punti"]] == [500.0, 502.0]   # il 501 non è un estremo dell'intervallo
    assert giorno["dal"] == tutto["dal"] == primo.isoformat()  # dal: la prima foto del conto, non del periodo
    assert giorno["foto_totali"] == 63 and sett["foto"] == tutto["foto"] == 63
    assert tutto["punti"][0]["ts"] == primo.isoformat()        # nessun punto inventato prima
    assert min(p["ts"] for p in tutto["punti"]) >= primo.isoformat()
    with pytest.raises(ValueError):
        sentinella.serie(conn, CID, "anno", ORA)


def test_giorno_senza_foto_nel_periodo(conn):
    d = Diario(conn)
    d.minuti(ORA - dt.timedelta(days=4), [1.0, 2.0])
    s = sentinella.serie(conn, CID, "giorno", ORA)
    assert s["punti"] == [] and s["foto"] == 0 and s["foto_totali"] == 2 and s["dal"]


def test_il_limite_solo_se_le_foto_lo_portano(conn):
    d = Diario(conn)
    d.minuti(ORA - dt.timedelta(hours=1), [100.0, 101.0])
    assert sentinella.serie(conn, CID, "giorno", ORA)["con_limite"] is False
    d2 = Diario(conn, "altro")
    d2.minuti(ORA - dt.timedelta(hours=1), [100.0, 101.0], limite=48000)
    s = sentinella.serie(conn, "altro", "giorno", ORA)
    assert s["con_limite"] and {p["limite"] for p in s["punti"]} == {48000.0}


def test_altri_tipi_e_conti_non_entrano(conn):
    d = Diario(conn)
    d.minuti(ORA - dt.timedelta(hours=1), [100.0, 101.0])
    d.foto(ORA - dt.timedelta(minutes=30), 9999.0, tipo="avviso")
    Diario(conn, "altro").foto(ORA - dt.timedelta(minutes=30), 7777.0)
    assert [p["equity"] for p in sentinella.serie(conn, CID, "giorno", ORA)["punti"]] == [100.0, 101.0]


def test_storia_resta_com_era(conn):
    d = Diario(conn)
    d.minuti(ORA - dt.timedelta(hours=1), [100.0, 101.0], limite=5.0)
    f = sentinella.storia(conn, CID)["foto"]
    assert [x["equity"] for x in f] == [100.0, 101.0] and set(f[0]) == {"ts", "equity", "limite", "distanza"}


def test_l_endpoint(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("LAB_TOKEN_MARIO", MARIO)
    monkeypatch.setenv("LAB_TOKEN_AGENTE", "a" * 40)
    monkeypatch.setenv("LAB_TOKEN_GIUDICE", "g" * 40)
    monkeypatch.setenv("LAB_WORKER", "0")
    from lab.api import app
    h = {"Authorization": f"Bearer {MARIO}"}
    with TestClient(app) as c:
        assert c.get("/api/conti/non-esiste/equity", headers=h).status_code == 404
        assert c.get("/api/conti/non-esiste/equity").status_code in (401, 403)

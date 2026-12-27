"""La run `ritardo` nel Lab e dal client: chi può, quando, cosa vede ciascuno, e un Lab che non ce l'ha ancora."""
import json

import pytest

from lab import catena, cliente, robustezza as rb, run, strategie as st, verdetti
from lab.tests import aiuti
from lab.tests.test_cliente import lab as cli
from lab.tests.test_cliente import lab_url  # noqa: F401  (fixture)
from lab.tests.test_run import MOTORE, STRATEGIA, _spec, dati, lab  # noqa: F401  (fixture)


def _is_valido(monkeypatch):
    monkeypatch.setattr(verdetti, "finale", lambda c, slug, fase: {"esito": "valido"} if fase == "is" else None)


def test_run_ritardo(lab, monkeypatch):  # noqa: F811
    with pytest.raises(st.Rifiutata, match="dopo l'IS giudicato valido"):
        run.chiedi(lab, "prova_run", "ritardo", "mario")
    _is_valido(monkeypatch)
    with pytest.raises(st.Rifiutata, match="legato all'ipotesi"):
        run.chiedi(lab, "prova_run", "ritardo", "mario")
    _spec(lab)
    with pytest.raises(st.Vietato):
        run.chiedi(lab, "prova_run", "ritardo", "agente")
    with pytest.raises(st.Rifiutata, match="non prende parametri"):
        run.chiedi(lab, "prova_run", "ritardo", "mario", {"ExitTime": 1300})
    aiuti.meccanica(lab, "prova_run")
    run.chiedi(lab, "prova_run", "ritardo", "giudice")
    f = run.esegui_prossima(lab, "test")
    assert f["stato"] == "fatta", f["errore"]
    assert f["dal"] == "2020-01-01" and f["al"] == "2024-12-31" and f["report_ids"] == []        # solo l'IS
    m = f["metriche"]
    assert m["esito"] == "misurato" and m["normale"]["trade"] == m["ritardato"]["trade"] == 22
    assert "slippage_tick_per_lato" in m and m["ingressi"]["eseguiti"] == 22

    # l'IS normale del ritardo è l'IS della run `is`: stessi trade, stesso netto
    run.chiedi(lab, "prova_run", "is", "mario")
    monkeypatch.setattr(run.strategie, "carica_report", lambda *a: {"id": 1})
    netto = run.esegui_prossima(lab, "test")["metriche"]["netto"]
    assert m["normale"]["netto"] == pytest.approx(netto, abs=0.01)

    agente = run.per_ruolo(f, "agente")
    assert agente["metriche"] is None and agente["dati"] is None
    assert run.per_ruolo(f, "giudice")["metriche"] == m
    assert rb.ultimo_ritardo(lab, "prova_run", f["codice_versione"])["run_id"] == f["id"]
    assert rb.ultimo_ritardo(lab, "prova_run", f["codice_versione"] + 1) is None    # mai di un'altra versione
    assert not [v for v in catena.voci(lab, "registro") if v["kind"] == "measure"]  # non è uno sguardo nel tetto
    assert catena.verifica(lab, "registro")["ok"]


def test_la_strategia_che_si_ferma_solo_col_ritardo_non_da_numeri_ne_il_testo(lab, monkeypatch):  # noqa: F811
    _is_valido(monkeypatch)
    # si ferma quando la posizione arriva una barra dopo l'ordine (entrata alle 9:35 invece che alle 9:30)
    rotta = STRATEGIA.replace('        if ctx.market_position == 1 and b.ora',
                              '        if ctx.market_position == 1 and ctx.trade.t_in.minute == 40:\n'
                              '            raise RuntimeError("prezzo %s" % ctx.entry_price)\n'
                              '        if ctx.market_position == 1 and b.ora')
    _spec(lab, testo=rotta)
    aiuti.meccanica(lab, "prova_run")
    run.chiedi(lab, "prova_run", "ritardo", "mario")
    f = run.esegui_prossima(lab, "test")
    assert f["stato"] == "fatta", f["errore"]
    m = f["metriche"]
    assert m["esito"] == "non verificabile" and m["motivo"] == "con il ritardo la strategia si ferma (RuntimeError)"
    assert "ritardato" not in m and "prezzo " not in json.dumps(m)


def test_un_lab_senza_il_controllo_non_ferma_il_desk(lab_url, monkeypatch):  # noqa: F811
    """Il Lab non ancora ricostruito risponde come per un tipo che non conosce: il client lo dice ed esce bene."""
    monkeypatch.setattr(run, "TIPI", ("misura", "meccanica", "s1", "is", "oos", "griglia"))
    rc, out, err = cli("run", "qualunque", "ritardo", "--attendi")
    assert rc == 0 and out.strip() == cliente.RITARDO_ASSENTE, out + err

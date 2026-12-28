"""I dati vecchi del Paperlab (lab/freschezza.py): weekend e feste non sono un ritardo."""
import datetime as dt

from lab import modello
from lab.freschezza import CT, atteso, vecchi


def alle(testo):
    return dt.datetime.fromisoformat(testo).replace(tzinfo=CT)


def test_lunedi_mattina_basta_la_domenica():
    for ora in ("2026-12-21T01:00", "2026-12-21T09:00"):
        assert not vecchi("NQ", "2026-12-20", alle(ora))
    # nel weekend il venerdì non è ancora arrivato come `al`: arriva con la riapertura di domenica
    for ora in ("2026-12-19T12:00", "2026-12-20T12:00", "2026-12-20T20:00"):
        assert not vecchi("NQ", "2026-12-17", alle(ora))
    assert vecchi("NQ", "2026-12-17", alle("2026-12-21T09:00"))          # fermo da venerdì: vecchio


def test_dopo_natale():
    """Natale di venerdì: al = 23 è giusto fino alla domenica notte."""
    for ora in ("2026-12-25T10:00", "2026-12-26T10:00", "2026-12-27T22:00"):
        assert not vecchi("GC", "2026-12-23", alle(ora)), ora
    assert vecchi("GC", "2026-12-23", alle("2026-12-28T09:00"))
    assert not vecchi("GC", "2026-12-27", alle("2026-12-28T09:00"))


def test_venerdi_santo_capodanno_e_festa_con_globex_aperto():
    assert not vecchi("ES", "2027-03-24", alle("2027-03-28T12:00"))     # Venerdì Santo 26/03/2027
    assert not vecchi("ES", "2026-12-30", alle("2027-01-02T12:00"))                      # Capodanno di venerdì
    assert vecchi("ES", "2026-11-24", alle("2026-11-27T09:00"))                          # Thanksgiving: si scambia


def test_a_metà_settimana_un_dato_fermo_si_vede():
    assert not vecchi("CL", "2026-12-15", alle("2026-12-17T05:00"))       # entro il margine
    assert vecchi("CL", "2026-12-15", alle("2026-12-17T09:00"))


def test_crypto_tutti_i_giorni_e_modello_uscito_dal_book():
    assert atteso("BTCUSDT", alle("2026-12-27T09:00")) == dt.date(2026, 12, 26)
    assert vecchi("BTCUSDT", "2026-12-14", alle("2026-12-28T09:00"))
    assert not vecchi("NQ", "2026-12-01", alle("2026-12-28T09:00"), fino="2026-12-02")
    assert not vecchi("NQ", None, alle("2026-12-28T09:00"))


def test_stato_della_replica():
    assert modello.stato_replica({"registrata": False}) == "non registrata"
    assert modello.stato_replica({"registrata": True, "report": [{"ok": True}]}) == "ok"
    assert modello.stato_replica({"registrata": True, "report": [{"ok": True}, {"ok": False}]}) == "non superata"
    assert modello.stato_replica({"registrata": True, "report": []}) == "non superata"

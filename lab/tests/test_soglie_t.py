"""Il t nel perimetro (08/12/2026): soglie sul t della media per trade, trade minimi, le code (il t senza il miglior
1% dei trade) e la quota della media dell'IS nell'OOS. Le versioni con gli errori standard restano valide."""
import math

import pytest
from pydantic import ValidationError

import misura
from lab import numeri, schemi

BASE = {"orizzonti": {"intraday": {"attivo": True, "cosa": "x", "flat_a_fine_giornata": True, "misura": "motore"}},
        "mercati": {"NQ": {"dati": True}},
        "misura": {"periodo": ["2020-01-01", "2024-12-31"], "idee_al_mese_max": 100}}
V6 = {"cosa": "x", "t_min": 1.65, "trade_min": 100, "t_senza_migliori_min": 0,
      "oos_t_min": 1.5, "oos_quota_media_is_min": 0.5, "oos_trade_min": 50}


def per(**dest):
    return schemi.Perimetro.model_validate(BASE | {"destinazioni": {"prop": dest}})


def m(t, trade=500, media=20.0, senza=1.0, es=None):
    return {"t": t, "trade": trade, "media_per_trade": media, "t_senza_migliori": senza, "migliori_tolti": 5,
            "errori_standard": es if es is not None else t, "eccesso_pp": 3.0}


def test_serve_una_statistica_e_il_v5_resta_valido():
    with pytest.raises(ValidationError, match="errori_standard_min o t_min"):
        per(cosa="x")
    v5 = per(cosa="x", errori_standard_min=2.0, oos_errori_standard_min=1.5, oos_quota_eccesso_is_min=0.5)
    assert v5.check_measure(m(1.0, es=2.1), "prop") == []                  # col v5 decidono gli errori standard
    assert v5.check_measure(m(3.0, es=1.9), "prop") == ["errori standard 1.90 < 2.0"]


def test_la_misura_col_t():
    p = per(**V6)
    assert p.check_measure(m(1.70), "prop") == []
    assert p.check_measure(m(1.60), "prop") == ["t 1.60 < 1.65"]
    assert p.check_measure(m(2.0, trade=80), "prop") == ["80 trade < 100"]
    assert p.check_measure(m(2.0, senza=0.0), "prop") == ["t senza i 5 trade migliori 0.00, non sopra 0"]
    assert p.check_measure(m(float("nan")), "prop") == ["t nan < 1.65"]


def test_l_ingresso_col_t_controlla_is_e_oos():
    p = per(**V6)
    assert p.check_oos(m(1.6), m(1.7, media=20), "prop") == []
    assert p.check_oos(m(1.6), m(1.59), "prop") == ["IS: t 1.59 < 1.65"]
    assert p.check_oos(m(1.4), m(2.0), "prop") == ["OOS: t 1.40 < 1.5"]
    assert p.check_oos(m(1.6, trade=40), m(2.0), "prop") == ["OOS: 40 trade < 50"]
    assert p.check_oos(m(1.6, senza=-0.3), m(2.0), "prop") == ["OOS: t senza i 5 trade migliori -0.30, non sopra 0"]
    assert p.check_oos(m(1.6, media=9.0), m(2.0, media=20.0), "prop") == \
        ["media dell'OOS 9.00 $ a trade < 0.5 x quella dell'IS (20.00 $)"]
    assert "l'IS non guadagna" in p.check_oos(m(1.6), m(2.0, media=-1.0), "prop")[0]
    assert p.destinazioni["prop"].soglie_ingresso()


def test_le_code():
    # 200 trade da +1 e due enormi: il t regge solo grazie ai due migliori (1% di 200 = 2)
    d = [1.0, -1.2] * 100 + [400.0, 300.0]
    c = misura.senza_migliori(d)
    assert c["migliori_tolti"] == 3                   # 1% di 202, arrotondato per eccesso
    assert c["t_senza_migliori"] < 0 < misura.misura(d, 100)["t"]
    assert c["quota_netto_migliori"] > 1              # i migliori fanno più del netto: il resto perde
    assert misura.senza_migliori([5.0, 5.0])["t_senza_migliori"] is None
    assert misura.senza_migliori([-1.0, -2.0, -3.0])["quota_netto_migliori"] is None


def test_i_numeri_dei_pannelli_hanno_le_code():
    import datetime as dt
    t0 = dt.datetime(2024, 1, 2, 10)
    n = numeri.calcola([(t0 + dt.timedelta(days=i), t0 + dt.timedelta(days=i, hours=1), x)
                        for i, x in enumerate([10.0, -5.0] * 60 + [500.0])])
    assert n["migliori_tolti"] == 2 and n["t_senza_migliori"] is not None and 0 < n["quota_netto_migliori"] < 1
    assert not math.isnan(n["t_senza_migliori"])

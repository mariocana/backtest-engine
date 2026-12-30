"""Le serie in più (<SIMBOLO>_<nome>.csv): l'età massima dichiarata ferma le run con dati vecchi."""
import datetime as dt

import pytest

import dati

ST = dict(simbolo='GC', extra=('cot',))


@pytest.fixture
def scrivi(tmp_path, monkeypatch):
    monkeypatch.setattr(dati, 'DATI', str(tmp_path))
    (tmp_path / 'multicharts').mkdir()

    def _scrivi(righe, eta=True, nome='cot'):
        testa = 'date,time,asof,nc_long' + (',eta_max_giorni' if eta else '')
        (tmp_path / 'multicharts' / ('GC_%s.csv' % nome)).write_text(
            '\n'.join([testa] + ['%s,1430,%s,7%s' % (d, d, ',14' if eta else '') for d in righe]) + '\n')

    return _scrivi


def test_la_colonna_dell_eta_non_arriva_alla_strategia(scrivi):
    scrivi([20241227])
    serie = dati.argomenti_extra(ST, dt.date(2024, 12, 31))['extra']['cot']
    assert serie == {dt.datetime(2024, 12, 27, 14, 30): {'asof': 20241227.0, 'nc_long': 7.0}}


def test_serie_vecchia_ferma_la_run(scrivi):
    scrivi([20241220, 20241227])
    dati.argomenti_extra(ST, dt.date(2025, 1, 10))                      # 14 giorni: al limite
    with pytest.raises(SystemExit, match=r'troppo vecchia.*GC_cot\.csv.*2024-12-27.*2025-01-11.*14 giorni'):
        dati.argomenti_extra(ST, dt.date(2025, 1, 11))


def test_un_periodo_storico_dentro_un_buco_vero_passa(scrivi):
    scrivi([20230127, 20230224])                                        # ION: 4 settimane senza rilasci
    dati.argomenti_extra(ST, dt.date(2023, 2, 20))


def test_senza_colonna_non_si_controlla_e_lo_si_dice(scrivi, capsys):
    scrivi([20200103], eta=False, nome='flip')
    assert dati.argomenti_extra(dict(simbolo='GC', extra=('flip',)), dt.date(2026, 1, 1))['extra']['flip']
    assert 'non controllata' in capsys.readouterr().err


def test_al_e_obbligatorio_e_senza_extra_non_serve(scrivi):
    with pytest.raises(TypeError):
        dati.argomenti_extra(ST)
    assert dati.argomenti_extra(dict(simbolo='GC'), dt.date(2030, 1, 1)) == {}

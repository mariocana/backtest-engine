"""La cache dei minuti dello storico (dati.py): barre identiche, tetto, CSV cambiato, file spariti o rovinati, piu'
processi insieme, disco pieno."""
import datetime as dt, errno, multiprocessing, os, pickle

import pytest

import dati

D = dt.date
CAMPI = dati.Barra.__slots__


def scrivi(p, inizio, fine, passo=1, base=100.0, ticks=True):
    """Barre da 1 minuto dalle 17:01 alle 16:00 (con la pausa), tre giorni ogni mese da inizio a fine."""
    righe = ['date,time,open,high,low,close,volume' + (',upticks,downticks' if ticks else '')]
    g, n = inizio, 0
    while g <= fine:
        if g.day in (1, 2, 28, 29, 30, 31):
            for m in range(0, 24 * 60, passo):
                if 16 * 60 < m <= 17 * 60:
                    continue
                n += 1
                x = base + n % 17 * 0.25
                righe.append('%s,%d,%.2f,%.2f,%.2f,%.2f,%d' % (g.strftime('%Y%m%d'), m // 60 * 100 + m % 60,
                             x, x + 1, x - 1, x + 0.25, n % 9 + 1) + (',%d,%d' % (n % 5, n % 3) if ticks else ''))
        g += dt.timedelta(days=1)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(righe) + '\n')


@pytest.fixture
def mondo(tmp_path, monkeypatch):
    dati_dir, cache = tmp_path / 'dati', tmp_path / 'cache'
    monkeypatch.setattr(dati, 'DATI', str(dati_dir))
    monkeypatch.setattr(dati, 'CACHE', str(cache))
    monkeypatch.delenv('DATI_CACHE_MAX_GB', raising=False)
    csv = dati_dir / 'multicharts' / 'ES_1min.csv'
    scrivi(csv, D(2020, 11, 1), D(2022, 2, 28), passo=7)
    return type('M', (), {'csv': csv, 'cache': cache})


def righe(b):
    return [tuple((type(getattr(x, c)), getattr(x, c)) for c in CAMPI) for x in b]


def senza_cache(tf, dal, al, ore=0, sessione=False):
    mins = dati._leggi(dati.file_1min('ES'), int(dal.strftime('%Y%m%d')), int(al.strftime('%Y%m%d')))
    mins = [(r[0] + dt.timedelta(hours=ore),) + r[1:] for r in mins]
    return righe(dati.aggrega(mins, tf, sessione))


def blocchi(mondo):
    return sorted(p.name for p in mondo.cache.glob('m4_*.pkl'))


ARGOMENTI = (60, D(2020, 12, 29), D(2022, 1, 2))


@pytest.mark.parametrize('tf', [1, 15, 240, 1440])
@pytest.mark.parametrize('ore,sessione', [(0, False), (1, False), (0, True), (1, True)])
def test_barre_identiche_a_cache_vuota_e_piena(mondo, tf, ore, sessione):
    for dal, al in ((D(2020, 12, 31), D(2021, 1, 1)), (D(2020, 11, 2), D(2022, 2, 28)), (D(2021, 1, 28), D(2021, 1, 28)),
                    (D(2019, 1, 1), D(2023, 12, 31))):
        attese = senza_cache(tf, dal, al, ore, sessione)
        assert attese
        for _ in range(2):
            assert righe(dati.barre('ES', tf, dal, al, ore, sessione)) == attese


def test_una_cache_per_tutte_le_richieste(mondo, monkeypatch):
    dati.barre('ES', 5, D(2021, 3, 1), D(2021, 4, 1))
    prima = blocchi(mondo)
    assert [n[-8:-4] for n in prima] == ['2020', '2021', '2022']
    letture = []
    vera = dati._righe
    monkeypatch.setattr(dati, '_righe', lambda p, *a: letture.append(p) or vera(p, *a))
    for tf, giorno in ((1, D(2020, 11, 2)), (60, D(2021, 6, 1)), (1440, D(2022, 1, 1))):
        dati.barre('ES', tf, giorno, D(2022, 2, 28), sessione=True)
    assert not letture and blocchi(mondo) == prima


def test_anni_senza_dati(mondo, monkeypatch):
    assert dati.barre('ES', 60, D(2015, 1, 1), D(2016, 12, 31)) == []
    monkeypatch.setattr(dati, '_righe', None)                    # anche gli anni vuoti sono in cache
    assert dati.barre('ES', 60, D(2015, 1, 1), D(2016, 12, 31)) == []


def test_csv_cambiato(mondo):
    dati.barre('ES', *ARGOMENTI)
    vecchi = blocchi(mondo)
    scrivi(mondo.csv, D(2020, 11, 1), D(2022, 2, 28), passo=7, base=200.0)
    assert righe(dati.barre('ES', *ARGOMENTI)) == senza_cache(*ARGOMENTI)
    assert len(blocchi(mondo)) == 3 and not set(blocchi(mondo)) & set(vecchi)


def test_pulizia_tocca_solo_i_suoi_file(mondo, monkeypatch):
    (mondo.cache / 'lab-dati').mkdir(parents=True)
    restano = ['lab-dati/NQ_1min.csv', 'altro.pkl', 'm4_ES_00000000_1_2_2021.pkl', 'm4_nuovo.parziale']
    via = ['b3_NQ_5_2019-12-31_2024-12-31_1798463572_437614.pkl', 'b2_ES_1_2024-01-09_2024-01-30_1_2_h1_s.pkl',
           'NQ_5_2023-10-21_2024-01-30_1796661803_437614.pkl', 'm4_morto.parziale']
    for n in restano + via:
        (mondo.cache / n).write_bytes(b'x')
    os.utime(mondo.cache / 'm4_morto.parziale', (0, 0))
    dati.barre('ES', *ARGOMENTI)
    assert all((mondo.cache / n).exists() for n in restano)
    assert not any((mondo.cache / n).exists() for n in via)


def test_tetto_via_i_meno_usati(mondo, monkeypatch):
    dati.barre('ES', *ARGOMENTI)
    a, b, c = (mondo.cache / n for n in blocchi(mondo))
    for i, p in enumerate((a, b, c)):
        os.utime(p, (1000 + i, 1000 + i))
    dati.barre('ES', 60, D(2020, 11, 1), D(2020, 12, 31))          # usa il 2020: diventa il piu' recente
    assert a.stat().st_mtime > 2000
    monkeypatch.setenv('DATI_CACHE_MAX_GB', repr((a.stat().st_size + c.stat().st_size) / 1e9))
    dati.pulisci()
    assert a.exists() and c.exists() and not b.exists()


@pytest.mark.parametrize('tetto', ['0', '0.000001'])
def test_tetto_piccolo_non_ferma_la_run(mondo, monkeypatch, tetto):
    monkeypatch.setenv('DATI_CACHE_MAX_GB', tetto)
    for _ in range(2):
        assert righe(dati.barre('ES', *ARGOMENTI)) == senza_cache(*ARGOMENTI)
    assert sum(p.stat().st_size for p in mondo.cache.iterdir()) <= float(tetto) * 1e9


def test_tetto_scritto_male(mondo, monkeypatch):
    monkeypatch.setenv('DATI_CACHE_MAX_GB', 'dieci')
    dati.barre('ES', *ARGOMENTI)
    assert len(blocchi(mondo)) == 3


@pytest.mark.parametrize('guasto', [b'', b'non e\' un pickle', None, pickle.dumps({'x': 1})])
def test_file_rovinato_si_rifa(mondo, guasto):
    dati.barre('ES', *ARGOMENTI)
    p = mondo.cache / blocchi(mondo)[1]
    buono = p.read_bytes()
    p.write_bytes(buono[:len(buono) // 2] if guasto is None else guasto)
    assert righe(dati.barre('ES', *ARGOMENTI)) == senza_cache(*ARGOMENTI)
    assert p.read_bytes() == buono


def test_file_sparito_si_rifa(mondo):
    dati.barre('ES', *ARGOMENTI)
    nomi = blocchi(mondo)
    (mondo.cache / nomi[1]).unlink()
    assert righe(dati.barre('ES', *ARGOMENTI)) == senza_cache(*ARGOMENTI)
    assert blocchi(mondo) == nomi


def _pieno(*a, **k):
    raise OSError(errno.ENOSPC, 'No space left on device')


@pytest.mark.parametrize('dove', ['dump', 'replace', 'makedirs'])
def test_disco_pieno(mondo, monkeypatch, dove):
    monkeypatch.setattr(*{'dump': (dati.pickle, 'dump'), 'replace': (dati.os, 'replace'),
                          'makedirs': (dati.os, 'makedirs')}[dove], _pieno)
    assert righe(dati.barre('ES', *ARGOMENTI)) == senza_cache(*ARGOMENTI)
    assert not mondo.cache.exists() or not list(mondo.cache.iterdir())      # niente file a meta'


def test_csv_cambiato_mentre_si_legge(mondo, monkeypatch):
    vera = dati._righe

    def righe_e_cambia(p, *a):
        yield from vera(p, *a)
        os.utime(p, (5, 5))
    monkeypatch.setattr(dati, '_righe', righe_e_cambia)
    dati.barre('ES', *ARGOMENTI)
    assert blocchi(mondo) == []                  # ne' l'anno chiuso dopo il cambio ne' quelli di prima restano


def test_anni_fuori_ordine_niente_blocchi(mondo):
    t = mondo.csv.read_text().splitlines()
    mondo.csv.write_text('\n'.join([t[0]] + t[len(t) // 2:] + t[1:len(t) // 2]) + '\n')
    for _ in range(2):
        assert righe(dati.barre('ES', *ARGOMENTI)) == senza_cache(*ARGOMENTI)


def _processo(dati_dir, cache, tetto, giri, coda):
    dati.DATI, dati.CACHE = dati_dir, cache
    if tetto:
        os.environ['DATI_CACHE_MAX_GB'] = tetto
    try:
        coda.put([len(dati.barre('ES', *ARGOMENTI)) for _ in range(giri)])
    except BaseException as e:                                       # noqa: BLE001
        coda.put(repr(e))


@pytest.mark.parametrize('tetto', [None, '0.0003'])
def test_processi_insieme(mondo, tetto):
    attese = len(senza_cache(*ARGOMENTI))
    ctx = multiprocessing.get_context('spawn')
    coda = ctx.Queue()
    pp = [ctx.Process(target=_processo, args=(dati.DATI, dati.CACHE, tetto, 15, coda)) for _ in range(6)]
    for p in pp:
        p.start()
    esiti = [coda.get(timeout=120) for _ in pp]
    for p in pp:
        p.join()
    assert esiti == [[attese] * 15] * 6
    assert not list(mondo.cache.glob('*.parziale'))

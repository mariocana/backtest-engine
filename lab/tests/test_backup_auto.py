"""Il backup automatico (lab/esporta_db.py, automatico): scadenza, fallimenti, rotazione, file a mano, cartella
assente, due richieste insieme. pg_dump e pg_restore sono finti, come in test_esporta_db.py: il dump vero e il
ripristino si provano sul container (lab/README.md, "L'export del database")."""
import datetime as dt
import threading

import pytest

from lab import esporta_db, run
from lab.tests.test_api import MARIO, h
from lab.tests.test_api import client  # noqa: F401  (la fixture del client)
from lab.tests.test_esporta_db import DSN, finti  # noqa: F401  (la fixture)

T0 = dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.timezone.utc)
ORA = dt.timedelta(hours=1)
GIORNO = dt.timedelta(days=1)
MANUALI = ("lab_2026-01-01_000000Z.dump", "lab-prima-x.dump", "lab_auto_2026-01-01_000000Z.dump",
           "lab-auto_2026-01-01_000000Z.dump.bak", "lab-auto_a-mano.dump", "note.txt", "altro.tmp")


@pytest.fixture
def auto(finti, tmp_path, monkeypatch):  # noqa: F811
    d = tmp_path / "icloud con spazi~"
    d.mkdir()
    monkeypatch.setenv("LAB_BACKUP_AUTO_DIR", str(d))
    monkeypatch.setenv("LAB_BACKUP_STATO", str(tmp_path / "stato.json"))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    return finti | {"d": d}


def nomi(d):
    return sorted(p.name for p in d.iterdir())


def fai(quando):
    return esporta_db.automatico(DSN, quando)


def test_scadenza_di_24_ore(auto):
    assert fai(T0)["ok"]
    assert nomi(auto["d"]) == ["lab-auto_2026-03-02_090000Z.dump"]
    assert fai(T0 + 23 * ORA) is None and fai(T0 + 24 * ORA - dt.timedelta(seconds=1)) is None
    assert fai(T0 + 24 * ORA)["ok"] and len(nomi(auto["d"])) == 2
    # il Mac spento per giorni: appena può, uno solo
    assert fai(T0 + 10 * GIORNO)["ok"] and fai(T0 + 10 * GIORNO + ORA) is None


def test_cartella_svuotata_si_rifa(auto):
    fai(T0)
    next(auto["d"].iterdir()).unlink()
    assert fai(T0 + ORA)["ok"]


@pytest.mark.parametrize("guasto", [{"dump_esce": 'echo "disco pieno" >&2; exit 1'},
                                    {"restore_righe": 'case "$1" in --list) echo "2; 0 0 TABLE DATA public evento lab";; '
                                                      '*) echo "disco pieno" >&2; exit 1;; esac'}])
def test_un_fallimento_non_cancella_i_vecchi(auto, guasto):
    for i in range(20):
        (auto["d"] / f"lab-auto_2026-01-{i + 1:02d}_090000Z.dump").write_text("vecchio")
    prima = nomi(auto["d"])
    auto["scrivi"](**guasto)                       # anche un dump che si elenca ma non si legge fino in fondo
    r = fai(T0)
    assert not r["ok"] and "disco pieno" in r["motivo"] and nomi(auto["d"]) == prima
    st = esporta_db.stato_automatico(T0)
    assert st["ultimo"]["nome"] == "lab-auto_2026-01-20_090000Z.dump"
    assert any("fallito" in a and "disco pieno" in a for a in st["avvisi"])
    assert fai(T0 + ORA / 2) is None               # non riprova subito
    auto["scrivi"]()
    assert fai(T0 + ORA)["ok"] and len(nomi(auto["d"])) < len(prima)
    assert esporta_db.stato_automatico(T0 + ORA)["avvisi"] == []


def test_rotazione_nel_tempo(auto):
    """60 giorni, un backup al giorno tranne quando il Mac è spento: restano 7 giorni e 4 settimane."""
    fatti = []
    for i in range(60):
        if i % 11 in (3, 4) or 30 <= i < 36:
            continue
        assert fai(T0 + i * GIORNO)["ok"]
        fatti.append(T0 + i * GIORNO)
        restano = sorted((q for q, _, _ in esporta_db.elenco_automatici(auto["d"])), reverse=True)
        assert restano[:7] == fatti[::-1][:7] and len(restano) <= 11
    vecchi = restano[7:]
    assert len(vecchi) == 4
    settimane = [q.isocalendar()[:2] for q in vecchi]
    assert len(set(settimane)) == 4 and not set(settimane) & {q.isocalendar()[:2] for q in restano[:7]}
    for q in vecchi:                                # di ogni settimana è rimasto l'ultimo
        assert q == max(x for x in fatti if x.isocalendar()[:2] == q.isocalendar()[:2])


def test_i_file_a_mano_non_si_toccano(auto):
    for n in MANUALI:
        (auto["d"] / n).write_text("mio")
    for i in range(20):
        assert fai(T0 + i * GIORNO)["ok"]
    assert all((auto["d"] / n).read_text() == "mio" for n in MANUALI)


def test_resti_di_un_backup_ucciso(auto):
    resto = auto["d"] / "lab-auto_2026-01-01_000000Z.dump.tmp"
    resto.write_text("a metà")
    (auto["d"] / "altro.tmp").write_text("mio")
    fai(T0)
    assert not resto.exists() and (auto["d"] / "altro.tmp").exists()


def test_file_tolti_dal_disco_da_icloud(auto):
    """macOS più vecchi: il file diventa `.<nome>.icloud`. Conta per elenco e rotazione, senza aprirlo."""
    for i in range(20):
        (auto["d"] / f".lab-auto_2026-02-{i + 1:02d}_090000Z.dump.icloud").write_text("segnaposto")
    st = esporta_db.stato_automatico(T0)
    assert st["ultimo"] == {"nome": "lab-auto_2026-02-20_090000Z.dump", "byte": None,
                            "il": "2026-02-20T09:00:00+00:00"}
    assert esporta_db.automatico(DSN, dt.datetime(2026, 2, 20, 10, tzinfo=dt.timezone.utc)) is None
    assert fai(T0)["ok"] and len(nomi(auto["d"])) <= 11


def test_cartella_assente(auto, monkeypatch, tmp_path):
    fai(T0)
    monkeypatch.setenv("LAB_BACKUP_AUTO_DIR", str(tmp_path / "non-c-e"))
    r = fai(T0 + 3 * GIORNO)
    assert not r["ok"] and "non c'è" in r["motivo"] and not (tmp_path / "non-c-e").exists()
    st = esporta_db.stato_automatico(T0 + 3 * GIORNO)
    assert not st["montata"] and st["ultimo"]["il"] == T0.isoformat(timespec="seconds")
    assert len(st["avvisi"]) == 3                   # cartella, tentativo fallito, più di 2 giorni


def test_avviso_oltre_due_giorni_e_mai(auto):
    assert esporta_db.stato_automatico(T0)["avvisi"] == ["Nessun backup automatico riuscito."]
    fai(T0)
    assert esporta_db.stato_automatico(T0 + 2 * GIORNO)["avvisi"] == []
    assert "più di 2 giorni" in esporta_db.stato_automatico(T0 + 2 * GIORNO + ORA)["avvisi"][0]


def test_due_richieste_insieme(auto, monkeypatch):
    dentro, via, vero = threading.Event(), threading.Event(), esporta_db._dump

    def lento(tmp, env):
        dentro.set()
        assert via.wait(10)
        return vero(tmp, env)
    monkeypatch.setattr(esporta_db, "_dump", lento)
    esiti = []
    t = threading.Thread(target=lambda: esiti.append(fai(T0)))
    t.start()
    assert dentro.wait(10)
    with pytest.raises(esporta_db.Occupato):        # il bottone durante l'automatico
        esporta_db.scrivi(auto["out"], DSN)
    assert fai(T0) is None                          # un secondo automatico
    via.set()
    t.join(10)
    assert esiti[0]["ok"] and len(nomi(auto["d"])) == 1


def test_durante_il_bottone_non_e_un_errore(auto):
    with esporta_db._uno_alla_volta():
        assert fai(T0) is None
    assert "tentativo" not in esporta_db._leggi_stato() and fai(T0)["ok"]


def test_lucchetto_fra_processi(auto, tmp_path):
    import fcntl
    with open(tmp_path / "lab-export.lock", "a") as f:     # un altro processo (python -m lab.esporta_db)
        fcntl.flock(f, fcntl.LOCK_EX)
        assert fai(T0) is None
        with pytest.raises(esporta_db.Occupato):
            esporta_db.scrivi(auto["out"], DSN)


def test_il_lavoratore_lo_fa_fra_un_lavoro_e_l_altro(monkeypatch):
    fatti, ferma = [], threading.Event()

    class Pool:
        def connection(self):
            fatti.append("lavoro")
            ferma.set()
            raise RuntimeError("basta un giro")
    monkeypatch.setattr(esporta_db, "se_serve", lambda: fatti.append("backup"))
    run.ciclo(Pool(), ferma, pausa_s=0)
    assert fatti == ["backup", "lavoro"]


def test_api(client, auto):  # noqa: F811
    a = client.get("/api/db/export", headers=h(MARIO)).json()["automatico"]
    assert a["montata"] and a["ultimo"] is None and a["avvisi"]

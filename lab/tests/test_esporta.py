"""L'export delle strategie del Lab in un repo: SPEC, codice, checklist e stato, mai i numeri."""
import io
import zipfile

import pytest

from lab import esporta
from lab import strategie as st
from lab.semina import TRADING_LAB, semina
from lab.tests.test_run import MOTORE, STRATEGIA

pytestmark = pytest.mark.skipif(not (TRADING_LAB / "research-engine" / "perimetro.yaml").exists(),
                                reason="serve research-engine accanto a backtest-engine")


@pytest.fixture
def lab(conn):
    semina(conn, TRADING_LAB)
    st.crea(conn, "fine_mese", "Flussi di fine mese", "user", "intraday", "NQ")
    st.scrivi_documento(conn, "fine_mese", "spec", "# SPEC\nregole\n", "agente")
    st.blocca_spec(conn, "fine_mese", 1)
    st.carica_codice(conn, "fine_mese", "easylanguage", "Inputs: x(1);\n", "FineMese.txt", 1, "agente")
    st.carica_codice(conn, "fine_mese", "easylanguage", "Inputs: x(2);\n", "FineMese.txt", 1, "agente")
    st.carica_codice(conn, "fine_mese", "python", STRATEGIA, "fine_mese.py", 1, "agente", MOTORE)
    st.scrivi_documento(conn, "fine_mese", "nota", "# Checklist\n", "agente")
    st.crea(conn, "solo_idea", "Un'idea", "researcher", "intraday", "NQ")            # un'idea: non si esporta
    return conn


def test_i_file_dell_export(lab):
    ff = esporta.file(lab)
    assert set(ff) == {"README.md", "fine_mese/SPEC.md", "fine_mese/FineMese.txt", "fine_mese/fine_mese.py",
                       "fine_mese/CHECKLIST_Stage1.md", "fine_mese/stato.md"}
    assert ff["fine_mese/FineMese.txt"] == "Inputs: x(2);\n"                         # l'ultima versione, intatta
    s = ff["fine_mese/stato.md"]
    assert "**passo più avanti**: codice" in s and "SPEC v1, bloccata il" in s and "easylanguage v2: `FineMese.txt`" in s
    assert "verifica" not in s and "**stato**" not in s               # dal 02/12/2026 niente stato né verifiche
    assert "non si modifica qui" in ff["README.md"]


def test_scrive_nel_repo_e_poi_niente(lab, tmp_path, monkeypatch):
    with pytest.raises(st.Rifiutata, match="LAB_EXPORT_DIR"):
        esporta.scrivi(lab)
    monkeypatch.setenv("LAB_EXPORT_DIR", str(tmp_path))
    (tmp_path / "mio.md").write_text("di Mario")
    r = esporta.scrivi(lab)
    assert len(r["nuovi"]) == 6 and r["cambiati"] == [] and r["estranei"] == ["mio.md"]
    assert (tmp_path / "fine_mese" / "SPEC.md").read_text() == "# SPEC\nregole\n"
    r = esporta.scrivi(lab)                         # niente di nuovo: niente si riscrive, neanche la data del README
    assert r["nuovi"] == [] and r["cambiati"] == [] and r["uguali"] == 6
    st.carica_codice(lab, "fine_mese", "easylanguage", "Inputs: x(3);\n", "FineMese.txt", 1, "agente")
    r = esporta.scrivi(lab)
    assert set(r["cambiati"]) == {"fine_mese/FineMese.txt", "fine_mese/stato.md"}
    assert (tmp_path / "mio.md").read_text() == "di Mario"                       # i file degli altri non si toccano


def test_lo_zip(lab):
    z = zipfile.ZipFile(io.BytesIO(esporta.zip_(lab)))
    assert "lab/fine_mese/SPEC.md" in z.namelist() and "lab/README.md" in z.namelist()

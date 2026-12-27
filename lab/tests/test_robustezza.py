"""La robustezza (fase 6, 09/12/2026): i controlli senza griglia sui trade dell'IS, gli intervalli dalla SPEC, la
run griglia (solo Mario e il giudice, solo l'IS) e i controlli che ne vengono (vicini, walk-forward, PBO)."""
import random

import pytest

from lab import catena, robustezza as rb, run, strategie as st
from lab.tests import aiuti
from lab.tests.test_run import MOTORE, STRATEGIA, dati, lab  # noqa: F401  (le fixture delle run)


# ---------------------------------------------------------------- i conti

def test_costi_code_permutazione_anni():
    d = [100.0, -50.0, 80.0, -40.0, 120.0, -60.0] * 20
    c = rb.costi(d, 10.0)
    assert [x["k"] for x in c] == [1, 2, 4]
    assert c[1]["netto"] == pytest.approx(sum(d) - 10 * len(d)) and c[2]["netto"] == pytest.approx(sum(d) - 30 * len(d))
    sm = rb.senza_migliori(d)
    assert sm["tolti"] == 5 and sm["netto"] == pytest.approx(sum(d) - 5 * 120)
    assert rb.permutazione_segno(d, 500)["p"] < 0.01                 # sempre dalla parte giusta
    rnd = random.Random(1)
    caso = [rnd.choice([-1, 1]) * rnd.uniform(10, 100) for _ in range(300)]
    assert rb.permutazione_segno(caso, 500)["p"] > 0.01
    a = rb.anni([("2020-03-01T10:00", 5.0), ("2020-04-01T10:00", -2.0), ("2021-01-02T10:00", 4.0)])
    assert [(x["anno"], x["trade"], x["netto"]) for x in a] == [("2020", 2, 3.0), ("2021", 1, 4.0)]


def test_dsr_scende_con_le_prove():
    rnd = random.Random(3)
    d = [rnd.gauss(5, 100) for _ in range(800)]
    uno, cento = rb.dsr(d, 1), rb.dsr(d, 100)
    assert uno["sharpe_caso"] == 0 and cento["sharpe_caso"] > 0
    assert 0 < cento["dsr"] < uno["dsr"] < 1
    assert rb._phi_inv(0.975) == pytest.approx(1.959964, abs=1e-5)


def test_esiti_solo_con_le_soglie():
    datati = [(f"202{i % 5}-01-0{1 + i % 9}T10:00", v) for i, v in enumerate([100.0, -50.0] * 100)]
    assert rb.controlli(datati, 5.0, 1)["esiti"] is None                # senza soglie: solo i numeri
    s = dict(pf_senza_migliori_min=1.2, permutazione_p_max=0.05, anni_in_guadagno_quota_min=0.6, dsr_min=0.9,
             vicini_in_guadagno_quota_min=0.5, griglia_in_guadagno_quota_min=0.5, wf_anni_in_guadagno_quota_min=0.5,
             pbo_max=0.5)
    e = rb.controlli(datati, 5.0, 1, s)["esiti"]
    assert e["costi_x2"] and e["costi_x4"] and e["anni"] and e["permutazione"]


# ---------------------------------------------------------------- gli intervalli della SPEC

def test_intervalli_e_punti():
    spec = "testo\n```griglia\n{\"ExitTime\": [1400, 1300, 1500], \"EntryTime\": [930, 945]}\n```\nfine"
    g = rb.intervalli(spec)
    assert g == {"ExitTime": [1300, 1400, 1500], "EntryTime": [930, 945]}
    assert rb.intervalli("senza blocco") is None
    default = rb.default_di(STRATEGIA)
    assert default == {"EntryTime": 930, "ExitTime": 1400, "NumContracts": 1}
    pts = rb.punti(g, default)
    assert len(pts) == 6 and {"EntryTime": 930, "ExitTime": 1400} in pts
    with pytest.raises(rb.GrigliaNonValida, match="manca il valore della SPEC"):
        rb.punti({"ExitTime": [1300, 1500]}, default)
    with pytest.raises(rb.GrigliaNonValida, match="input che il Python non ha"):
        rb.punti({"Inventato": [1, 2]}, default)
    with pytest.raises(rb.GrigliaNonValida, match="il massimo è"):
        rb.punti({"ExitTime": [1400] + list(range(1, rb.MAX_PUNTI + 1))}, default)
    with pytest.raises(rb.GrigliaNonValida, match="valori fissi"):
        rb.default_di("BASE = dict(A=1)\nDEFAULT = dict(**BASE, B=2)\n")
    with pytest.raises(rb.GrigliaNonValida, match="almeno due numeri"):
        rb.intervalli("```griglia\n{\"ExitTime\": [1400]}\n```")


# ---------------------------------------------------------------- vicini, walk-forward, PBO

def _punto(p, per_anno, per_mese=None):
    anni = {a: [10, s, s * s / 10 + 1000] for a, s in per_anno.items()}
    return {"p": p, "trade": 10 * len(per_anno), "netto": sum(per_anno.values()), "t": None, "anni": anni,
            "mesi": per_mese or {}}


def test_vicini_e_walk_forward():
    interv = {"A": [1, 2, 3, 4]}
    pts = [_punto({"A": a}, {"2020": 100 * a, "2021": -50 + 10 * a, "2022": 30}) for a in interv["A"]]
    v = rb.vicini(pts, interv, {"A": 2})
    assert sorted(p["p"]["A"] for p in v) == [1, 3]
    wf = rb.walk_forward(pts)
    assert [s["anno"] for s in wf["anni"]] == ["2021", "2022"]
    assert wf["anni"][0]["scelti"] == {"A": 4} and wf["anni"][0]["netto"] == -10     # il migliore del 2020
    assert wf["netto"] == -10 + 30 and wf["quota_anni"] == 0.5


def test_pbo():
    mesi = [f"{2020 + i // 12}-{1 + i % 12:02d}" for i in range(60)]
    rnd = random.Random(7)
    rumore = [_punto({"A": i}, {"2020": 0}, {m: rnd.gauss(0, 100) for m in mesi}) for i in range(30)]
    assert 0.2 < rb.pbo(rumore) < 0.8                                 # il migliore a caso: metà delle volte sotto
    buono = rumore + [_punto({"A": 99}, {"2020": 0}, {m: 500.0 for m in mesi})]
    assert rb.pbo(buono) == 0                                          # sempre il migliore anche fuori
    assert rb.pbo(rumore[:1]) is None


# ---------------------------------------------------------------- la run griglia

SPEC_GRIGLIA = "SPEC\n\n```griglia\n{\"ExitTime\": [1300, 1400, 1500]}\n```\n"


def test_run_griglia(lab):  # noqa: F811
    st.scrivi_documento(lab, "prova_run", "spec", "SPEC senza griglia", "agente")
    st.blocca_spec(lab, "prova_run", 1)
    st.carica_codice(lab, "prova_run", "python", STRATEGIA, "prova.py", 1, "agente", MOTORE)
    with pytest.raises(st.Vietato):                                    # mai a chi scrive le idee
        run.chiedi(lab, "prova_run", "griglia", "agente")
    with pytest.raises(st.Rifiutata, match="non ha il blocco griglia"):
        run.chiedi(lab, "prova_run", "griglia", "mario")
    st.scrivi_documento(lab, "prova_run", "spec", SPEC_GRIGLIA, "agente")
    st.blocca_spec(lab, "prova_run", 2)
    st.carica_codice(lab, "prova_run", "python", STRATEGIA, "prova.py", 2, "agente", MOTORE)
    with pytest.raises(st.Rifiutata, match="dalla SPEC bloccata"):
        run.chiedi(lab, "prova_run", "griglia", "mario", {"ExitTime": 1300})
    aiuti.meccanica(lab, "prova_run")
    r = run.chiedi(lab, "prova_run", "griglia", "giudice")
    voce = [v for v in catena.voci(lab, "registro") if v["kind"] == "run"][-1]
    assert voce["griglia_punti"] == 3 and voce["spec_versione"] == 2 and len(voce["griglia_sha256"]) == 64
    f = run.esegui_prossima(lab, "test")
    assert f["stato"] == "fatta", f["errore"]
    assert f["dal"] == "2020-01-01" and f["al"] == "2024-12-31"        # solo l'IS
    m = f["metriche"]
    assert [p["p"] for p in m["punti"]] == [{"ExitTime": 1300}, {"ExitTime": 1400}, {"ExitTime": 1500}]
    assert all(p["trade"] == 22 for p in m["punti"]) and m["spec"] == {"ExitTime": 1400}
    assert m["punti"][0]["netto"] != m["punti"][2]["netto"]            # l'uscita cambia davvero i trade
    assert run.per_ruolo(f, "agente")["metriche"] == {"trade": 66}
    assert run.elenco(lab, "prova_run")[-1]["metriche"]["punti_n"] == 3
    g = rb.esiti_griglia(m, None)
    assert g["punti"] == 3 and g["vicini"]["n"] == 2 and g["esiti_griglia"] is None
    assert g["wf"] is None and g["pbo"] is None                        # un mese solo di dati: niente da dire
    assert rb.ultima_griglia(lab, "prova_run")["id"] == r["id"]
    assert rb.ultima_griglia(lab, "prova_run", 2)["id"] == r["id"] and rb.ultima_griglia(lab, "prova_run", 1)["id"] == r["id"]
    assert catena.verifica(lab, "registro")["ok"]

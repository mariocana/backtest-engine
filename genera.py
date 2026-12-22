"""Da un modello di regola a cinque strategie del motore, una per asset (asset.py). 22/12/2026.

    python3 backtest-engine/genera.py backtest-engine/strategie/modelli/<id>.py <id> --registra

Scrive strategie/<id>_es.py, _nq, _cl, _gc, _btcusdt: file autosufficienti (il Lab non accetta import dal progetto),
con DEFAULT a valori fissi; con --registra aggiunge le righe in strategie/__init__.py e `cliente.py codice ...
--motore-da <id>_<asset>` funziona come sempre. Il modello è la regola scritta una volta:

    \"\"\"La regola.\"\"\"
    import datetime as dt

    MOTORE = dict(tf=(1, 15), riscaldamento=5)      # della regola: tf, riscaldamento, notte, sessione, ore, extra
    DEFAULT = dict(Lunghezza=50, StopATR=2.0,       # i parametri comuni, in ATR: numeri scritti
                   EntryStart=None, EntryEnd=None, FlatTime=None, TickSize=None, OrologioUTC=None)   # dalla scheda

    class MODELLO:
        def __init__(self, *barre_altre_serie, **inp):
            self.p = dict(DEFAULT, **inp)
        def su_barra(self, ctx):
            ora, giorno = orologio(ctx.b().t, self.p['OrologioUTC'])     # orologio() la aggiunge il generatore
            ...

Le chiavi della scheda restano None nel modello: EntryStart, EntryEnd, FlatTime, TickSize, OrologioUTC, PointValue.
TickSize serve sempre; FlatTime e OrologioUTC sempre quando la regola non tiene la notte. Ora e finestra si leggono
con orologio(), non con `b.ora` (che è Chicago anche su BTCUSDT). Su BTCUSDT non ci sono buchi di sessione che
chiudano la posizione: il flat lo fa la regola, all'orario e anche al cambio di data.
"""
from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path

import asset

MARCA = "# Generato da genera.py"
CHIAVI_SCHEDA = {
    "EntryStart": lambda s: s["inizio"], "EntryEnd": lambda s: s["fine"], "FlatTime": lambda s: s["flat"],
    "TickSize": lambda s: s["tick"], "OrologioUTC": lambda s: s["orologio"] == "UTC",
    "PointValue": lambda s: s["punto"],
}
MOTORE_DEL_MODELLO = ("tf", "riscaldamento", "notte", "sessione", "ore", "extra")
CLASSE = "MODELLO"

OROLOGIO = '''def orologio(t, utc):
    """(HHMM, data) di t nell'orologio della scheda. t è l'ora di Chicago dei dati; con utc=True si passa in UTC con
    il cambio dell'ora USA (seconda domenica di marzo e prima domenica di novembre, alle 02:00)."""
    if utc:
        marzo = dt.datetime(t.year, 3, 8 + (6 - dt.date(t.year, 3, 1).weekday()) % 7, 2)
        novembre = dt.datetime(t.year, 11, 1 + (6 - dt.date(t.year, 11, 1).weekday()) % 7, 2)
        t = t + dt.timedelta(hours=5 if marzo <= t < novembre else 6)
    return t.hour * 100 + t.minute, t.date()


'''


class ModelloNonValido(Exception):
    pass


def _assegnazione(albero: ast.Module, nome: str) -> ast.expr:
    trovate = [n.value for n in albero.body if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == nome for t in n.targets)]
    if len(trovate) != 1:
        raise ModelloNonValido(f"il modello vuole un solo {nome} = dict(...) al primo livello")
    v = trovate[0]
    if not (isinstance(v, ast.Call) and getattr(v.func, "id", None) == "dict" and not v.args
            and all(k.arg for k in v.keywords)):
        raise ModelloNonValido(f"{nome} si scrive dict(nome=valore, ...)")
    return v


def leggi_modello(testo: str) -> tuple[dict, dict]:
    """(MOTORE del modello, {chiave della scheda: nodo del suo None in DEFAULT})."""
    albero = ast.parse(testo)
    classi = [n for n in albero.body if isinstance(n, ast.ClassDef) and n.name == CLASSE]
    if not classi:
        raise ModelloNonValido(f"manca class {CLASSE}")
    if not any(isinstance(n, ast.Import) and any(a.name == "datetime" and a.asname == "dt" for a in n.names)
               for n in albero.body):
        raise ModelloNonValido("il modello deve avere `import datetime as dt`")
    if any(isinstance(n, ast.FunctionDef) and n.name == "orologio" for n in albero.body):
        raise ModelloNonValido("orologio() la aggiunge il generatore: toglila dal modello")
    try:
        motore = {k.arg: ast.literal_eval(k.value) for k in _assegnazione(albero, "MOTORE").keywords}
    except ValueError:
        raise ModelloNonValido("MOTORE vuole valori scritti") from None
    ignoti = sorted(set(motore) - set(MOTORE_DEL_MODELLO))
    if ignoti:
        raise ModelloNonValido(f"MOTORE: {ignoti} non si scrivono nel modello (mercato, punto, tick e costi vengono "
                               "dalla scheda)")
    for k in ("tf", "riscaldamento"):
        if k not in motore:
            raise ModelloNonValido(f"MOTORE: manca {k}")
    buchi = {}
    for k in _assegnazione(albero, "DEFAULT").keywords:
        if k.arg in CHIAVI_SCHEDA:
            if not (isinstance(k.value, ast.Constant) and k.value.value is None):
                raise ModelloNonValido(f"DEFAULT: {k.arg} viene dalla scheda, nel modello è None")
            buchi[k.arg] = k.value
        else:
            try:
                v = ast.literal_eval(k.value)
            except ValueError:
                v = None
            if not isinstance(v, (int, float, bool)):
                raise ModelloNonValido(f"DEFAULT: {k.arg} vuole un numero o True/False scritto")
    servono = ["TickSize"] + ([] if motore.get("notte") else ["FlatTime", "OrologioUTC"])
    mancano = [k for k in servono if k not in buchi]
    if mancano:
        raise ModelloNonValido(f"DEFAULT: mancano {mancano} (a None: li mette la scheda)")
    return motore, buchi


def _riempi(testo: str, buchi: dict, scheda: dict) -> str:
    righe = [r.encode() for r in testo.splitlines(keepends=True)]     # le colonne di ast sono in byte
    for chiave, n in sorted(buchi.items(), key=lambda x: (x[1].lineno, x[1].col_offset), reverse=True):
        r = righe[n.lineno - 1]
        righe[n.lineno - 1] = r[:n.col_offset] + repr(CHIAVI_SCHEDA[chiave](scheda)).encode() + r[n.end_col_offset:]
    return b"".join(righe).decode()


def una(testo: str, base: str, sim: str, schede: dict | None = None) -> tuple[str, str, dict]:
    """(slug, sorgente, motore) della strategia di un asset."""
    motore, buchi = leggi_modello(testo)
    s = asset.scheda(sim, schede)
    slug = f"{base}_{sim.lower()}"
    classe = slug.upper()
    out = _riempi(testo, buchi, s)
    i = next(n for n in ast.parse(out).body if isinstance(n, ast.ClassDef) and n.name == CLASSE)
    riga = min([i.lineno] + [d.lineno for d in i.decorator_list]) - 1
    righe = out.splitlines(keepends=True)
    out = "".join(righe[:riga]) + OROLOGIO + "".join(righe[riga:])
    out = re.sub(rf"\b{CLASSE}\b", classe, out)
    out = (f"{MARCA} dal modello {base}, scheda {sim}: non modificare, si cambia il modello e si rigenera.\n" + out)
    m = {"classe": classe, "simbolo": sim, "tf": list(motore["tf"]), "punto": s["punto"], "comm_lato": s["comm_lato"],
         "tick": s["tick"], "riscaldamento": motore["riscaldamento"]}
    if s["comm_pct"]:
        m["comm_pct"] = s["comm_pct"]
    m.update({k: motore[k] for k in ("notte", "sessione", "ore", "extra") if motore.get(k)})
    return slug, out, m


def riga_registro(slug: str, m: dict) -> str:
    valori = [f"classe={m['classe']}"] + [f"{k}={tuple(v) if k == 'tf' else v!r}" for k, v in m.items() if k != "classe"]
    return f"    {slug!r}: dict({', '.join(valori)}),\n"


def _registro(testo: str, strategie: list[tuple[str, dict]]) -> str:
    """strategie/__init__.py con gli import e le righe nuove. Una riga scritta da qui (il suo import è quello del file
    generato) si aggiorna quando il modello si rigenera; qualunque altra con lo stesso nome ferma tutto."""
    imports, righe = "", ""
    for slug, m in strategie:
        riga = riga_registro(slug, m)
        c_e = re.search(rf"^    '{slug}': dict\(.*\n", testo, re.M)
        if c_e or re.search(rf"^\s*'{slug}':", testo, re.M):
            nostra = c_e and c_e.group(0).endswith("),\n") and f"\nfrom .{slug} import {m['classe']}\n" in testo
            if not nostra:
                raise ModelloNonValido(f"{slug} è già nel registro e non l'ha scritta il generatore: non la sovrascrivo")
            testo = testo.replace(c_e.group(0), riga)
            continue
        imports += f"from .{slug} import {m['classe']}\n"
        righe += riga
    if not righe:
        return testo
    inizio = re.search(r"^STRATEGIE\s*=\s*\{", testo, re.M)
    if not inizio or not testo.rstrip().endswith("}"):
        raise ModelloNonValido("strategie/__init__.py non ha la forma attesa: STRATEGIE = {...} in fondo")
    testa, coda = testo[:inizio.start()], testo[inizio.start():].rstrip()
    return testa.rstrip("\n") + "\n" + imports + "\n" + coda[:-1] + righe + "}\n"


def genera(modello: Path, base: str, dest: Path, registra: bool = False, schede: dict | None = None) -> dict:
    """Scrive i file dei cinque asset in `dest`: tutti o nessuno. Ritorna {slug: motore}."""
    if not re.match(r"^[a-z][a-z0-9_]*$", base):
        raise ModelloNonValido(f"id {base!r} non valido: minuscole, cifre e _")
    testo = Path(modello).read_text(encoding="utf8")
    fatte = [una(testo, base, sim, schede) for sim in asset.SCHEDE]
    for slug, _, _ in fatte:
        f = dest / f"{slug}.py"
        if f.exists() and not f.read_text(encoding="utf8").startswith(MARCA):
            raise ModelloNonValido(f"{f} esiste e non è generato: non lo sovrascrivo")
    init = dest / "__init__.py"
    nuovo = _registro(init.read_text(encoding="utf8"), [(s, m) for s, _, m in fatte]) if registra else None
    for slug, sorgente, _ in fatte:
        (dest / f"{slug}.py").write_text(sorgente, encoding="utf8")
    if nuovo is not None:
        init.write_text(nuovo, encoding="utf8")
    return {slug: m for slug, _, m in fatte}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("modello", type=Path)
    ap.add_argument("id")
    ap.add_argument("--dest", type=Path, default=Path(__file__).resolve().parent / "strategie")
    ap.add_argument("--registra", action="store_true", help="aggiunge le righe in <dest>/__init__.py")
    a = ap.parse_args()
    try:
        fatte = genera(a.modello, a.id, a.dest, a.registra)
    except (ModelloNonValido, asset.SchedaIncompleta, SyntaxError, OSError) as e:
        raise SystemExit(f"genera: {e}") from None
    for slug, m in fatte.items():
        print(f"{a.dest / (slug + '.py')}  ({m['simbolo']}, punto {m['punto']:g}, tick {m['tick']:g})")


if __name__ == "__main__":
    main()

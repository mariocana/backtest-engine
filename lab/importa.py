"""Porta nel DB una catena del registro di research-engine. Decisione (a) del 29/11/2026.

    DATABASE_URL=... python -m lab.importa registro ../research-engine/registro/trials.jsonl
    DATABASE_URL=... python -m lab.importa prova    ../research-engine/registro/prova_impianto.jsonl

Il file si ricontrolla prima (stessa regola di Registry.verify); si può rilanciare: le voci già
nel DB devono essere identiche, entrano solo quelle in più. Il file non si tocca.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from lab import catena, db, strategie


def leggi(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lab.importa", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("catena", choices=("registro", "prova"))
    ap.add_argument("file", type=Path)
    a = ap.parse_args(argv)
    with db.connetti() as c:
        db.migra(c)
        try:
            esito = catena.importa(c, a.catena, leggi(a.file))
        except catena.CatenaRotta as e:
            sys.exit(f"import rifiutato: {e}")
        stato = catena.verifica(c, a.catena)
        nuove = strategie.allinea(c)
    print(f"{a.catena}: {esito['importate']} voci importate, {esito['gia_presenti']} già presenti; "
          f"verifica {'ok' if stato['ok'] else 'ROTTA: ' + stato['errore']} ({stato['voci']} voci); "
          f"{nuove} strategie nuove dalle idee importate")


if __name__ == "__main__":
    main()

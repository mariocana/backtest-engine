"""L'export delle strategie del Lab in un repo git (30/11/2026): una copia generata, solo dal DB verso git.

Per ogni strategia nata nel Lab (catena registro, dalla SPEC in poi: le idee no, lo storico di lab.py no, perché
sta già in multicharts/strategies) una cartella <slug>/ con:
- SPEC.md, l'ultima versione;
- il codice: l'ultimo EasyLanguage e l'ultimo Python, con il loro nome di file, senza toccarli (si incollano così
  in MultiCharts);
- CHECKLIST_Stage1.md, se c'è (il documento `nota`);
- stato.md: stato, costruzione, verifiche, versioni e date. Gli esiti sì, i numeri no: coder e ricercatore leggono
  i file del repo, e chi scrive non vede i numeri.
In cima alla cartella un README.md dice che è generata. I report .xlsx no: pesano, e la loro copia è il backup del DB.

Due modi, dal bottone della scheda Lab:
- LAB_EXPORT_DIR impostata (in locale, la cartella del repo montata nel container): il Lab scrive lì, e il commit
  lo fa Mario;
- sempre: lo zip, da scaricare (su Railway il repo non c'è).
"""
from __future__ import annotations

import datetime as dt
import io
import os
import zipfile
from pathlib import Path

import psycopg

from lab import strategie

LEGGIMI = """# Le strategie del Lab (copia generata)

Questa cartella la scrive il Lab (backtest-engine/lab, bottone ESPORTA della scheda Lab): **non si modifica qui**.
La fonte è il DB del Lab; una modifica fatta qui non arriva al Lab e la prossima esportazione la sovrascrive.

Per ogni strategia: la SPEC, il codice EasyLanguage e Python (l'ultima versione), la checklist dello Stage 1 e
`stato.md` (stato, costruzione, verifiche, versioni). I report e i numeri restano nel Lab.

Esportata il {quando}.
"""


def _stato_md(s: dict, ind: dict, spec: dict | None) -> str:
    """`s` è una riga di strategie.elenco: la strategia e il suo stato."""
    st = s
    v = st["verdetti"]
    ver = st["verifiche"]
    cod = ind["codice"]
    righe = [f"# {s['slug']}: {s['titolo']}", "",
             f"- **stato**: {st['stato']} (passo più avanti: {st['passo']})",
             f"- **mercato**: {s.get('mercato') or '—'} · orizzonte {s.get('orizzonte') or '—'}"
             + (f" · variante di `{s['madre']}`" if s.get("madre") else ""),
             f"- **costruzione**: s1 {v.get('s1', '—')} · IS {v.get('is', '—')} · OOS {v.get('oos', '—')}",
             f"- **verifica prop**: {ver.get('prop') or 'da fare'}"
             + (f" ({'con il book' if ver.get('prop_via') == 'book' else 'da sola, via A'})" if ver.get("prop_via") else ""),
             "- **verifica live**: non ancora attiva"]
    if st.get("uccisa"):
        righe.append(f"- **uccisa** al passo {st['uccisa']['passo']} il {st['uccisa']['ts'][:10]}")
    righe += ["", "## Versioni", ""]
    if spec:
        righe.append(f"- SPEC v{spec['versione']}" + (f", bloccata il {spec['bloccata_il'][:16].replace('T', ' ')} UTC"
                                                    if spec.get("bloccata_il") else ", non bloccata"))
    for ling, vv in cod.items():
        u = vv[-1]
        righe.append(f"- {ling} v{u['versione']}: `{u['nome_file']}` (legato a {u['doc_tipo']} v{u['doc_versione']})")
    righe += ["", f"Nata il {s['nata_il'][:10]} · catena {s['catena']} · esportata dal Lab: non si modifica qui.", ""]
    return "\n".join(righe)


def file(conn: psycopg.Connection) -> dict[str, str]:
    """{percorso relativo: testo} di tutto l'export."""
    out = {"README.md": LEGGIMI.format(quando=dt.datetime.now(dt.timezone.utc).strftime("%d/%m/%Y %H:%M UTC"))}
    for s in strategie.elenco(conn, "registro"):
        if s["passo"] in ("nata", "ipotesi", "critica", "misurata"):          # idee, non strategie
            continue
        slug = s["slug"]
        ind = strategie.indice(conn, slug)
        try:
            spec = strategie.documento(conn, slug, "spec")
        except strategie.NonTrovata:
            spec = None
        if spec:
            out[f"{slug}/SPEC.md"] = spec["testo"]
        for ling in ind["codice"]:
            k = strategie.codice(conn, slug, ling)
            out[f"{slug}/{Path(k['nome_file']).name}"] = k["testo"]
        if "nota" in ind["documenti"]:
            out[f"{slug}/CHECKLIST_Stage1.md"] = strategie.documento(conn, slug, "nota")["testo"]
        out[f"{slug}/stato.md"] = _stato_md(s, ind, spec)
    return out


def zip_(conn: psycopg.Connection) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for p, t in sorted(file(conn).items()):
            z.writestr(f"lab/{p}", t)
    return b.getvalue()


def cartella() -> Path | None:
    d = os.environ.get("LAB_EXPORT_DIR")
    return Path(d) if d else None


def scrivi(conn: psycopg.Connection) -> dict:
    """Scrive l'export in LAB_EXPORT_DIR. Dice cosa è nuovo, cambiato, uguale; i file che c'erano e l'export non
    ha più li elenca e non li tocca (potrebbero essere di Mario)."""
    d = cartella()
    if d is None:
        raise strategie.Rifiutata("LAB_EXPORT_DIR non è impostata: qui c'è solo lo zip")
    if not d.is_dir():
        raise strategie.Rifiutata(f"la cartella dell'export ({d}) non esiste: è montata?")
    ff = file(conn)
    nuovi, cambiati, uguali = [], [], []
    for p, t in sorted(ff.items()):
        f = d / p
        prima = f.read_text(encoding="utf8") if f.exists() else None
        if p == "README.md" and prima is not None and prima.split("Esportata il")[0] == t.split("Esportata il")[0]:
            uguali.append(p)                      # solo la data: non si riscrive, così git non vede un cambio
            continue
        if prima == t:
            uguali.append(p)
            continue
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(t, encoding="utf8")
        (cambiati if prima is not None else nuovi).append(p)
    estranei = sorted(str(x.relative_to(d)) for x in d.rglob("*") if x.is_file() and not x.name.startswith(".")
                      and str(x.relative_to(d)) not in ff)
    return {"cartella": str(d), "nuovi": nuovi, "cambiati": cambiati, "uguali": len(uguali), "estranei": estranei}

"""Il giudizio di un report, senza DB: quello che faceva `lab.py giudica` (multicharts, tolto il 30/11/2026), sui byte del report.

- Le MISURE le fanno le copie identiche dei giudici in lab/giudici/ (check_report.leggi, misura,
  preliminari, rapporto).
- Le SOGLIE vengono dalla versione di pipeline_prop passata (gate_is, gate_oos, via_b): con i valori
  seminati coincidono con check_report.FASI e lab.VIA_B_* (lo dicono i test).
- La logica che in multicharts sta dentro lab.py è portata qui con modifiche minime (fail -> eccezione,
  rel -> nome del file): leggi_spec, soglia_k, trade_s1, controlli_s1, le vie A, B e A|B di cmd_giudica.

Le regole sul DB (ordine delle fasi, OOS una volta, k della famiglia, SPEC cambiata dopo un verdetto)
stanno in lab/verdetti.py.

Pipeline generale (30/11/2026): `giudica_costruzione` per la costruzione (s1 la meccanica come prima; IS e OOS
solo la validità, senza soglie di edge) e `giudica_prop` per la prova d'ingresso prop
(lab/ingressi.py: via A su IS e OOS, oppure il gate marginale contro il book in vigore). `giudica_report` resta: è la catena di lab.py, quella che i test confrontano.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import importlib.util
import io
import math
import os
import re
import tempfile
import threading
from pathlib import Path

GIUDICI = Path(__file__).resolve().parent / "giudici"
FILE_GIUDICI = ("check_report.py", "prop_sim.py", "gate_marginale.py")
_LOCK = threading.Lock()            # check_report.rapporto stampa: redirect_stdout vale per tutto il processo
_MODULI: dict = {}


class ErroreGiudizio(Exception):
    pass


def _modulo(nome: str):
    if nome not in _MODULI:
        spec = importlib.util.spec_from_file_location(f"lab_giudici_{nome}", GIUDICI / f"{nome}.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _MODULI[nome] = m
    return _MODULI[nome]


def sha_giudici() -> dict[str, str]:
    """Lo sha delle copie dei giudici: finisce in ogni verdetto."""
    return {f: hashlib.sha256((GIUDICI / f).read_bytes()).hexdigest()[:16] for f in FILE_GIUDICI}


# ---------------------------------------------------------------- da lab.py

def leggi_spec(testo: str) -> dict:
    """via e k-varianti dal testo della SPEC (righe 'chiave: valore'), come lab.leggi_spec."""
    via = re.search(r'^\s*[-*]?\s*via:\s*(A\s*\|\s*B|[AB])\b', testo, re.M | re.I)
    k = re.search(r'^\s*[-*]?\s*k-varianti:\s*(\d+)', testo, re.M | re.I)
    v = re.sub(r'\s', '', via.group(1).upper()) if via else 'A'
    return {'via': 'A|B' if v == 'A|B' else v, 'k': int(k.group(1)) if k else 1,
            'blocco': bool(re.search(r'^##\s*Pre-registrazione', testo, re.M | re.I))}


def soglia_k(k: int) -> float:
    """t atteso del massimo di k strategie a edge zero: E[max di k normali standard] (lab.soglia_k)."""
    if k <= 1:
        return 0.0
    phi = lambda x: math.exp(-x * x / 2) / math.sqrt(2 * math.pi)
    Phi = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    passo, x, tot = 0.001, -8.0, 0.0
    while x < 8.0:
        tot += x * k * phi(x) * Phi(x) ** (k - 1) * passo
        x += passo
    return tot


def trade_s1(report: str) -> list[dict]:
    """I trade della List of Trades (lab.trade_s1)."""
    import zipfile
    cr = _modulo("check_report")
    z = zipfile.ZipFile(report)
    righe = cr._sheet(z, cr._find(z, 'List of Trades'))
    h = next(i for i, r in enumerate(righe[:10]) if any(c.strip() == 'Profit ($)' for c in r))
    col = {c.strip(): j for j, c in enumerate(righe[h])}
    cella = lambda r, k: r[col[k]].strip() if col.get(k) is not None and col[k] < len(r) else ''
    quando = lambda r: (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(cella(r, 'Date')))
                        + dt.timedelta(seconds=30)).replace(second=0, microsecond=0)
    out, corpo = [], righe[h + 1:]
    for i, r in enumerate(corpo):
        if not cella(r, 'Trade #') or i + 1 >= len(corpo):
            continue
        x = corpo[i + 1]
        lato = 1 if 'long' in cella(r, 'Type').lower() else -1
        ep, xp = float(cella(r, 'Price')), float(cella(x, 'Price'))
        out.append({'in': quando(r), 'out': quando(x), 'lato': lato, 'uscita': cella(x, 'Signal'),
                    'punti': round((xp - ep) * lato, 2), 'pl': float(cella(r, 'Profit ($)')),
                    'cts': cella(r, 'Contracts')})
    return out


def controlli_s1(report: str, x10: str | None, entrata: str | None, max_giorno: int | None, flat: bool,
                 nome_x10: str | None = None):
    """Controlli meccanici dello Stage 1 (lab.controlli_s1). Ritorna (testo, esito, metriche)."""
    T = trade_s1(report)
    if not T:
        raise ErroreGiudizio('s1: nessun trade nella List of Trades')
    righe, bug = ['', 'STAGE 1 — controlli meccanici sulla List of Trades (%d trade, %s -> %s)'
                  % (len(T), T[0]['in'].date(), T[-1]['in'].date())], []

    def riga(ok, testo):
        righe.append('  %s %s' % ({True: 'OK  ', False: 'NO  ', None: '?   '}[ok], testo))
        if ok is False:
            bug.append(testo)

    giorni = (T[-1]['in'].date() - T[0]['in'].date()).days
    # dal 09/12/2026 (approvato da Mario) il periodo fra primo e ultimo trade è un bug solo per le intraday
    # (flat): una daily o swing con pochi trade può lasciare vuote le code della finestra, lì è informativo
    if flat:
        riga(None if giorni >= 90 else False,
             'periodo: %d giorni di calendario fra il primo e l\'ultimo trade (checklist: ~100)' % giorni)
    else:
        riga(None, 'periodo: %d giorni di calendario fra il primo e l\'ultimo trade (checklist: ~100; tiene di '
                   'notte: con pochi trade le code della finestra possono restare vuote)' % giorni)
    cts = sorted({t['cts'] for t in T})
    variabile = os.path.exists(report) and _modulo("check_report").leggi(report)[0].get(
        'Taglia', '').strip().lower().startswith('variabile')
    if variabile:
        riga(None, 'contratti per trade: variabile per costruzione (%d valori distinti, dichiarata nel report)' % len(cts))
    else:
        riga(len(cts) == 1, 'contratti per trade: %s' % ', '.join(cts))

    righe.append('  uscite, con i punti realizzati (confrontali con stop e target della SPEC):')
    per = {}
    for t in T:
        per.setdefault(t['uscita'], []).append(t['punti'])
    for nome, pts in sorted(per.items(), key=lambda kv: -len(kv[1])):
        distinti = sorted(set(pts))
        valori = ', '.join('%g' % p for p in distinti) if len(distinti) <= 6 else \
            'da %g a %g (%d valori)' % (distinti[0], distinti[-1], len(distinti))
        righe.append('       %-16s %4d trade   punti: %s' % (nome, len(pts), valori))
    righe.append('    (uno stop o un target fisso deve avere un solo valore; con slippage negli stop '
                 'il valore e\' lo stop piu\' lo slippage)')

    orari = {}
    for t in T:
        orari[t['in'].strftime('%H:%M')] = orari.get(t['in'].strftime('%H:%M'), 0) + 1
    righe.append('  orari d\'ingresso (come li scrive MC: chiusura della barra del fill): '
                 + ' '.join('%s×%d' % kv for kv in sorted(orari.items())))
    if entrata:
        da, a_ = [int(x) for x in entrata.split('-')]
        fuori = [t for t in T if not (da <= int(t['in'].strftime('%H%M')) <= a_)]
        riga(not fuori, 'ingressi dentro %04d-%04d: %d fuori%s' % (
            da, a_, len(fuori), (' (' + ', '.join(str(t['in']) for t in fuori[:5]) + ')') if fuori else ''))
    else:
        riga(None, 'finestra d\'ingresso non passata (--entrata HHMM-HHMM): controllala sugli orari sopra')

    per_giorno = {}
    for t in T:
        per_giorno[t['in'].date()] = per_giorno.get(t['in'].date(), 0) + 1
    mx = max(per_giorno.values())
    if max_giorno:
        riga(mx <= max_giorno, 'trade al giorno: massimo %d (SPEC: %d), %d giorni con trade' % (mx, max_giorno, len(per_giorno)))
    else:
        riga(None, 'trade al giorno: massimo %d, %d giorni con trade (--max-giorno per controllarlo)' % (mx, len(per_giorno)))

    notte = [t for t in T if t['out'].date() != t['in'].date()]
    if flat:
        riga(not notte, 'flat la sera: %d trade a cavallo di due date%s' % (
            len(notte), (' (' + ', '.join('%s -> %s %s' % (t['in'], t['out'], t['uscita']) for t in notte[:5]) + ')') if notte else ''))
    elif notte:
        riga(None, '%d trade a cavallo di due date (se la SPEC dice flat la sera, passa --flat)' % len(notte))

    if x10:
        X = trade_s1(x10)
        uguali = len(X) == len(T) and all(a['in'] == b['in'] and a['out'] == b['out'] and a['uscita'] == b['uscita']
                                         for a, b in zip(T, X))
        n = sum(1 for a, b in zip(T, X) if abs(a['pl'] * 10 - b['pl']) > 0.01)
        riga(uguali and not n, 'scaling x10 (%s): %d trade contro %d, stessi ingressi e uscite %s, P&L x10 '
             'diverso su %d trade' % (nome_x10 or os.path.basename(x10), len(X), len(T), 'si' if uguali else 'NO', n))
    else:
        riga(None, 'scaling x10 non controllato (--x10 report_x10.xlsx)')

    righe += ['', '  ESITO DEI CONTROLLI: %s' % ('BUG — ' + '; '.join(bug) if bug else
              'passa (le uscite in punti vanno confrontate a mano con la SPEC)'), '']
    pl = [t['pl'] for t in T]
    metr = {'n': len(T), 'peggiore': min(pl)}
    return '\n'.join(righe), ('bug' if bug else 'passa'), metr


# ---------------------------------------------------------------- misure e soglie

def misura_report(path: str) -> tuple[str, dict, list]:
    """Testo, metriche e preliminari di check_report, senza soglie (lab.gira_check_report con fase None)."""
    cr = _modulo("check_report")
    buf = io.StringIO()
    with _LOCK, contextlib.redirect_stdout(buf):
        try:
            m = cr.rapporto(path, None, None)
        except SystemExit as e:
            raise ErroreGiudizio(f"check_report: {e}") from None
    _, pl, _, _, _ = cr.leggi(path)
    testo = buf.getvalue()
    sezione = testo.split('CONTROLLI PRELIMINARI', 1)[-1].split('MISURE', 1)[0]
    prelim = [list(p) for p in re.findall(r'^\s{2}(NO|\?)\s+(.*)$', sezione, re.M)]
    metr = {k: m[k] for k in ('n', 'avg', 't', 'wr', 'rr', 'pf', 'dd', 'net') if k in m}
    metr['peggiore'] = min(pl) if pl else 0.0
    return testo, metr, prelim


def _n(x: float) -> str:
    return ('%g' % x).replace('.', ',')


def criteri_gate(m: dict, g, fase: str, dd_is: float | None = None) -> list[dict]:
    """I criteri del gate IS o OOS, uno per riga: nome (con la soglia), ok, valore misurato e come si mostra."""
    criteri = [{'id': 't', 'nome': 't >= %s' % _n(g.t_min), 'ok': m['t'] >= g.t_min, 'valore': m['t'],
                'mostra': 't = %.2f' % m['t']},
               {'id': 'wr', 'nome': 'WR >= %s%%' % _n(g.wr_min), 'ok': m['wr'] >= g.wr_min, 'valore': m['wr'],
                'mostra': 'WR = %.1f%%' % m['wr']},
               {'id': 'rr', 'nome': 'R:R %s-%s' % (_n(g.rr_min), _n(g.rr_max)), 'ok': g.rr_min <= m['rr'] <= g.rr_max,
                'valore': m['rr'], 'mostra': 'R:R = %.2f' % m['rr']}]
    if fase == 'oos' and g.dd_max_x_is is not None:
        criteri.append({'id': 'dd', 'nome': 'DD <= %sx IS' % _n(g.dd_max_x_is),
                        'ok': dd_is is None or m['dd'] <= g.dd_max_x_is * dd_is, 'valore': m['dd'],
                        'mostra': 'DD = $%s' % f"{m['dd']:,.0f}"})
    return criteri


def gate(m: dict, g, fase: str, dd_is: float | None = None, cimitero: bool = True) -> tuple[str, bool]:
    """Il gate IS (fase 2) o OOS (fase 3) di check_report.FASI, con le soglie della versione di pipeline_prop."""
    criteri = [(c['nome'], c['ok'], c['mostra']) for c in criteri_gate(m, g, fase, dd_is)]
    titolo = {'is': "Gate 2 - IS (fase 2): l'edge esiste?", 'oos': "Gate 3 - OOS (fase 3): l'edge regge fuori campione?"}[fase]
    righe = ['', titolo]
    tutti = all(ok for _, ok, _ in criteri)
    righe += ['  %s %-16s %s' % ('OK  ' if ok else 'NO  ', nome, mostra) for nome, ok, mostra in criteri]
    righe += ['', '  VERDETTO: %s' % ('PASSA' if tutti else 'NON PASSA -> cimitero' if cimitero else 'NON PASSA')]
    if fase == 'oos' and dd_is is None:
        righe.append("  (DD non confrontato: manca il DD dell'IS)")
    return '\n'.join(righe) + '\n', tutti


# ---------------------------------------------------------------- il giudizio

def giudica_report(fase: str, report: bytes, spec_testo: str, pipeline, *, k_famiglia: int = 1,
                   dd_is: float | None = None, via_is: str | None = None, x10: bytes | None = None,
                   entrata: str | None = None, max_giorno: int | None = None, flat: bool = False,
                   nome: str = "report.xlsx", nome_x10: str = "report_x10.xlsx") -> dict:
    """Come lab.cmd_giudica, per s1, is e oos: esito dello script, metriche, preliminari, avvisi, testo.
    `pipeline` è un PipelineProp; `k_famiglia` il numero di varianti IS della famiglia (lab/verdetti.py)."""
    if fase not in ('s1', 'is', 'oos'):
        raise ErroreGiudizio(f"fase {fase!r}: qui si giudicano s1, is e oos (il book è il gate marginale)")
    info = leggi_spec(spec_testo)
    avvisi: list[str] = []
    dati: dict = {'fase': fase, 'via': info['via'], 'spec_via': info['via'], 'spec_k': info['k']}
    with tempfile.TemporaryDirectory(prefix="giudizio_") as tmp:
        path = os.path.join(tmp, os.path.basename(nome) or "report.xlsx")
        Path(path).write_bytes(report)
        px10 = None
        if x10 is not None:
            px10 = os.path.join(tmp, "x10_" + (os.path.basename(nome_x10) or "report_x10.xlsx"))
            Path(px10).write_bytes(x10)
        testo, metr, prelim = misura_report(path)
        esito = None
        via_oos = info['via'] if info['via'] != 'A|B' else (via_is or 'A')
        if fase == 'oos' and via_oos == 'A' and dd_is is None:
            raise ErroreGiudizio("oos: manca il DD dell'IS (nessun verdetto IS con dd)")
        if fase == 'is' and info['via'] in ('A', 'A|B'):
            t, esito = gate(metr, pipeline.gate_is, 'is')
            testo += t
            esito = 'passa' if esito else 'non passa'
        if fase == 'oos' and via_oos == 'A':
            t, esito = gate(metr, pipeline.gate_oos, 'oos', dd_is)
            testo += t
            esito = 'passa' if esito else 'non passa'
        if fase == 'oos' and via_oos == 'B':
            testo += ('\nVia B: l\'OOS non ha soglie proprie, qui si registrano le misure. Il giudizio '
                      'e\' il gate marginale (book); se fallisce, cimitero definitivo.\n')
            esito = 'passa'
            dati['via'] = 'B'
        if fase == 's1':
            t1, esito, m1 = controlli_s1(path, px10, entrata, max_giorno, flat, nome_x10)
            testo += t1
            metr.update(m1)
        if fase == 'is' and info['via'] == 'A|B' and esito == 'passa':
            testo += '\nVia A|B: passa la via A, la via B non serve.\n'
            dati['via'] = 'A'
        elif fase == 'is' and info['via'] in ('B', 'A|B'):
            if info['via'] == 'A|B':
                testo += '\nVia A|B: la via A non passa, si giudica con la via B.\n'
                dati['via'] = 'B'
            k = max(info['k'], k_famiglia)
            if k > info['k']:
                avvisi.append('k-varianti dichiarato %d, usato k = %d (varianti IS della famiglia nel Lab: %d)'
                              % (info['k'], k, k_famiglia))
            vb = pipeline.via_b
            soglia = max(vb.t_min, soglia_k(k))
            pegg_micro = -metr['peggiore'] / 10.0
            ok_t, ok_p = metr['t'] > soglia, pegg_micro <= vb.trade_peggiore_per_micro_max
            testo += ('\nVia B (pipeline_semplice.md, fase 2):\n'
                      '  %s t > %.2f  (max(%s, edge zero con k = %d))   t = %.2f\n'
                      '  %s trade peggiore <= $%.0f per micro (report / 10)   $%.0f\n'
                      '  (meccanica corretta: la dice il verdetto s1)\n\n  VERDETTO: %s\n'
                      % ('OK  ' if ok_t else 'NO  ', soglia, _n(vb.t_min), k, metr['t'],
                         'OK  ' if ok_p else 'NO  ', vb.trade_peggiore_per_micro_max, pegg_micro,
                         'PASSA' if ok_t and ok_p else 'NON PASSA -> cimitero'))
            esito = 'passa' if ok_t and ok_p else 'non passa'
            dati['soglia_t'], dati['k'] = round(soglia, 2), k
    if any(p[0] == 'NO' for p in prelim):
        avvisi.append('un controllo preliminare e\' NO: il report e\' invalido, va rigirato con le '
                      'impostazioni giuste (esito obbligato: invalido)')
    dati.update({'esito_script': esito, 'metriche': metr, 'prelim': prelim, 'dd_is': dd_is, 'avvisi': avvisi,
                 'output': testo})
    return dati


ESITI = ('passa', 'non passa', 'invalido', 'sospeso', 'bug', 'valido')


def giudica_costruzione(fase: str, report: bytes, *, x10: bytes | None = None, entrata: str | None = None,
                        max_giorno: int | None = None, flat: bool = False, nome: str = "report.xlsx",
                        nome_x10: str = "report_x10.xlsx") -> dict:
    """La costruzione: s1 con i controlli meccanici (passa o bug, come prima); IS e OOS solo validi o no
    (i preliminari: simbolo, timeframe, date, costi). Nessuna soglia di edge: la decidono le verifiche."""
    if fase not in ('s1', 'is', 'oos'):
        raise ErroreGiudizio(f"fase {fase!r}: la costruzione è s1, is, oos (le verifiche sono prop e live)")
    with tempfile.TemporaryDirectory(prefix="giudizio_") as tmp:
        path = os.path.join(tmp, os.path.basename(nome) or "report.xlsx")
        Path(path).write_bytes(report)
        testo, metr, prelim = misura_report(path)
        if fase == 's1':
            px10 = None
            if x10 is not None:
                px10 = os.path.join(tmp, "x10_" + (os.path.basename(nome_x10) or "report_x10.xlsx"))
                Path(px10).write_bytes(x10)
            t1, esito, m1 = controlli_s1(path, px10, entrata, max_giorno, flat, nome_x10)
            testo += t1
            metr.update(m1)
        else:
            esito = 'valido'
            testo += ('\nCOSTRUZIONE (%s): il report vale se i preliminari tornano. Nessuna soglia di edge: '
                      'se ha un edge, e per chi, lo dicono le verifiche (prop, live).\n' % fase.upper())
    avvisi = []
    if any(p[0] == 'NO' for p in prelim):
        avvisi.append('un controllo preliminare e\' NO: il report e\' invalido, va rigirato con le '
                      'impostazioni giuste (esito obbligato: invalido)')
    return {'fase': fase, 'via': None, 'esito_script': esito, 'metriche': metr, 'prelim': prelim, 'avvisi': avvisi,
            'output': testo}


def giudica_prop(is_rep: tuple[str, bytes], oos_rep: tuple,
                 book: list[tuple[str, bytes, float, float | None, float | None]], vp, prop_eval: dict,
                 dal: str | None = None, al: str | None = None) -> dict:
    """La verifica prop: passa da sola con la via A (il profilo prop del corso: gate IS e gate OOS), oppure se
    alza il pass rate del book fuori campione (gate marginale) con il trade peggiore dell'IS entro il limite
    per micro. `vp` è una VerificaProp; book vuoto = solo la via A."""
    with tempfile.TemporaryDirectory(prefix="prop_") as tmp:
        pi, po = os.path.join(tmp, os.path.basename(is_rep[0])), os.path.join(tmp, "oos_" + os.path.basename(oos_rep[0]))
        Path(pi).write_bytes(is_rep[1])
        Path(po).write_bytes(oos_rep[1])
        _, m_is, _ = misura_report(pi)
        _, m_oos, _ = misura_report(po)
    t_is, ok_is = gate(m_is, vp.via_a, 'is', cimitero=False)
    t_oos, ok_oos = gate(m_oos, vp.gate_oos, 'oos', m_is['dd'], cimitero=False)
    via_a = ok_is and ok_oos
    pegg = -m_is['peggiore'] / 10.0
    ok_pegg = pegg <= vp.trade_peggiore_per_micro_max
    testo = ("VERIFICA PROP\n\n1. VIA A: passa da sola se IS e OOS hanno il profilo prop (verifica_prop.via_a, gate_oos)\n"
             + t_is + t_oos + "\n  VIA A: %s\n" % ('PASSA' if via_a else 'NON PASSA'))
    rb = None
    if book:
        rb = giudica_book(oos_rep, book, vp, prop_eval, dal, al, contesto="verifica_prop")
        testo += ("\n2. BOOK: alza il pass rate del book fuori campione?\n" + rb["output"]
                  + "\n  %s trade peggiore dell'IS <= $%.0f per micro (report / 10)   $%.0f\n"
                  % ('OK  ' if ok_pegg else 'NO  ', vp.trade_peggiore_per_micro_max, pegg))
    else:
        testo += "\n2. BOOK: nessun book di riferimento, si guarda solo la via A.\n"
    via_book = rb is not None and rb["esito_script"] == "passa" and ok_pegg
    passa = via_a or via_book
    via = "book" if via_book else "A" if via_a else None
    testo += "\n  VERIFICA PROP: %s\n" % (
        "PASSA (%s)" % ("alza il pass rate del book" if via == "book" else "da sola, via A") if passa
        else "NON PASSA (la strategia resta: la uccide solo Mario)")
    riassunto = lambda m: {k: m.get(k) for k in ("n", "t", "wr", "rr", "dd", "peggiore")}
    return {"fase": "prop", "via": via, "esito_script": "passa" if passa else "non passa",
            "script_dice": rb["script_dice"] if rb else None,
            "metriche": {"via": via, "via_a": via_a, "is": riassunto(m_is), "oos": riassunto(m_oos),
                         "trade_peggiore_per_micro": round(pegg, 2), "trade_peggiore_ok": ok_pegg,
                         "book": rb["metriche"] if rb else None,
                         "book_criteri": rb["criteri"] if rb else None, "book_esito": rb["esito_script"] if rb else None,
                         "book_passa": via_book},
            "prelim": [], "avvisi": [], "output": testo}


def esito_verbale(fase: str, script: str | None, prelim: list, esito: str | None, nota: str | None) -> str:
    """Le regole di lab.cmd_verbale: l'esito è quello dello script; si può solo dichiarare il report
    invalido o sospendere con una domanda (e bug, per lo s1)."""
    bloccato = any(p[0] == 'NO' for p in prelim)
    if esito is None:
        if bloccato:
            raise ErroreGiudizio("un preliminare e' NO: l'esito è invalido")
        esito = script
    elif esito not in ESITI:
        raise ErroreGiudizio(f"esito {esito!r}: uno di {ESITI}")
    elif esito in ('passa', 'non passa') and fase != 's1' and esito != script:
        raise ErroreGiudizio(f"l'esito è quello dello script ({script}), non si cambia. Alternative: invalido, sospeso")
    elif fase == 's1' and esito == 'passa' and script == 'bug':
        raise ErroreGiudizio("s1: i controlli dicono bug. Se un'opzione era sbagliata (finestra, max al giorno, flat), "
                             "rigiudica con quella giusta; altrimenti esito bug")
    elif esito == 'passa' and bloccato:
        raise ErroreGiudizio("un preliminare e' NO: l'esito è invalido")
    elif esito == 'bug' and fase != 's1':
        raise ErroreGiudizio("bug vale solo per s1")
    elif esito == 'valido' and script != 'valido':
        raise ErroreGiudizio("valido vale per IS e OOS della costruzione")
    elif esito == 'valido' and bloccato:
        raise ErroreGiudizio("un preliminare e' NO: l'esito è invalido")
    if esito in ('invalido', 'sospeso', 'bug') and not (nota or '').strip():
        raise ErroreGiudizio(f"{esito} richiede una nota con il motivo")
    return esito


# ---------------------------------------------------------------- il book (fase 5b): gate_marginale

CAMPI_INI = ("nome", "conto", "target", "mll", "trailing", "lock_sopra_conto", "consistency", "dll", "dll_tipo",
             "giorni_max", "min_giorni", "target_fase2", "costo_tentativo", "attivazione", "comm_micro_rt",
             "automazione", "max_micro", "fonte", "verificato")


def ini_da_prop_eval(corpo: dict) -> str:
    """prop_firms.ini dalla versione di prop_eval: letto da prop_sim.leggi_prop() dà le stesse regole
    dell'originale (null -> none, comm_rt -> comm_<simbolo>_rt)."""
    v = lambda x: "none" if x is None else str(x)
    righe = ["# generato dal Lab da prop_eval: non si modifica a mano", ""]
    for chiave, p in corpo["programmi"].items():
        righe.append(f"[{chiave}]")
        righe += [f"{k:<17}= {v(p.get(k))}" for k in CAMPI_INI]
        righe += [f"comm_{s.lower()}_rt{'':<{max(0, 8 - len(s))}}= {v(x)}" for s, x in sorted(p.get("comm_rt", {}).items())]
        righe.append("")
    return "\n".join(righe)


_WRAPPER = """
import json, sys
sys.path.insert(0, sys.argv[1])
a = json.loads(open(sys.argv[2]).read())
import prop_sim as ps
import gate_marginale as gm
gm.SOGLIA_IID, gm.N_SIM, gm.SEED = a["soglia_iid"], a["n_sim"], a["seed"]
ps.PROP_DEFAULT = a["prop"]
sys.argv = ["gate_marginale.py"] + a["argv"]
gm.main()
"""


def giudica_book(candidata: tuple[str, bytes, float], book: list[tuple[str, bytes, float, float | None, float | None]],
                 pipeline, prop_eval: dict, dal: str | None = None, al: str | None = None,
                 timeout_s: int = 600, contesto: str = "pipeline_prop",
                 solo_giorni_con_trade: bool = False) -> dict:
    """Il gate marginale (fase 3b) come lab.py giudica book: la copia di gate_marginale.py in un processo a
    parte, con prop_firms.ini generato da prop_eval e soglie, simulazioni, seme e prop da pipeline_prop.
    candidata: (nome, xlsx, micro) o (nome, xlsx, micro, costo_report, costo_micro); book: [(nome, xlsx, micro,
    costo_report, costo_micro)]. Senza costi il giudice usa quelli di NQ/MNQ.
    L'esito è dato dalle soglie di pipeline_prop sui numeri che stampa il giudice.
    solo_giorni_con_trade rifà i conti di prima dell'8/12/2026 (calendario senza i feriali vuoti): per i verdetti
    vecchi, non per darne di nuovi."""
    import json as _json
    import subprocess
    import sys
    gm = pipeline.gate_marginale
    prop = prop_eval["programmi"].get(gm.prop)
    if prop is None:
        raise ErroreGiudizio(f"la prop del gate marginale ({gm.prop}) non è in prop_eval")
    if not book:
        raise ErroreGiudizio("book: serve almeno una strategia del book (il book di riferimento)")
    with tempfile.TemporaryDirectory(prefix="book_") as tmp:
        for f in FILE_GIUDICI:                         # prop_sim importa check_report
            Path(tmp, f).write_bytes((GIUDICI / f).read_bytes())
        Path(tmp, "prop_firms.ini").write_text(ini_da_prop_eval(prop_eval), encoding="utf8")

        def file(i, nome, dati):
            p = Path(tmp, f"{i}_{os.path.basename(nome)}")
            p.write_bytes(dati)
            return str(p)

        argv = []
        for i, (nome, dati, micro, c_rep, c_mic) in enumerate(book):
            spec = f"{file(i, nome, dati)}:{micro:g}"
            if c_rep is not None or c_mic is not None:
                if c_rep is None or c_mic is None:
                    raise ErroreGiudizio("book: costo_report e costo_micro vanno insieme")
                spec += f":{c_rep:g}:{c_mic:g}"
            argv += ["--book", spec]
        spec = f"{file('cand', candidata[0], candidata[1])}:{candidata[2]:g}"
        if len(candidata) == 5 and candidata[3] is not None and candidata[4] is not None:
            spec += f":{candidata[3]:g}:{candidata[4]:g}"
        argv += ["--cand", spec]
        if dal:
            argv += ["--dal", dal]
        if al:
            argv += ["--al", al]
        if solo_giorni_con_trade:
            argv += ["--solo-giorni-con-trade"]
        Path(tmp, "args.json").write_text(_json.dumps({"soglia_iid": gm.delta_iid_min_pp, "n_sim": gm.n_sim,
                                                       "seed": gm.seed, "prop": gm.prop, "argv": argv}))
        try:
            r = subprocess.run([sys.executable, "-c", _WRAPPER, tmp, str(Path(tmp, "args.json"))], cwd=tmp,
                               capture_output=True, text=True, timeout=timeout_s,
                               env={"PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8"})
        except subprocess.TimeoutExpired:
            raise ErroreGiudizio(f"gate_marginale oltre {timeout_s} s") from None
        testo = (r.stdout + r.stderr).replace(tmp + os.sep, "")
        if r.returncode:
            raise ErroreGiudizio("gate_marginale è uscito con errore:\n" + testo[-3000:])
    diff = re.search(r'differenza \(pp\)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)', testo)
    pegg = re.search(r'giornata peggiore del book con la candidata: \$(-?[\d.]+)', testo)
    cand = re.search(r'avg \$(-?[\d.]+) per micro', testo)
    tc = re.search(r'per micro, t (-?[\d.]+)', testo)
    if not (diff and pegg and cand):
        raise ErroreGiudizio("non trovo i numeri nell'uscita di gate_marginale:\n" + testo[-2000:])
    iid, cont, peggiore, avg = float(diff.group(1)), float(diff.group(2)), float(pegg.group(1)), float(cand.group(1))
    dll = prop.get("dll") or 0.0
    criteri = [(f"Δ iid >= {gm.delta_iid_min_pp:+.1f} pp", iid >= gm.delta_iid_min_pp),
               (f"Δ contiguo >= {gm.delta_contiguo_min_pp:+.1f} pp", cont >= gm.delta_contiguo_min_pp),
               (f"avg trade OOS della candidata > ${gm.avg_trade_candidata_min:g}", avg > gm.avg_trade_candidata_min)]
    if gm.giornata_peggiore_entro_dll:
        criteri.insert(2, (f"giornata peggiore del book >= -DLL (${dll:.0f})", peggiore >= -dll))
    passa = all(ok for _, ok in criteri)
    fine = ('PASSA: entra nel book' if passa else 'NON PASSA -> cimitero (gate marginale)') if contesto == "pipeline_prop" \
        else ('PASSA: alza il pass rate del book' if passa else 'NON PASSA')
    testo += (f"\nSOGLIE DI {contesto} (il verdetto del Lab):\n"
              + "".join(f"  {'OK  ' if ok else 'NO  '} {n}\n" for n, ok in criteri)
              + f"\n  VERDETTO: {fine}\n")
    return {"fase": "book", "via": None, "esito_script": "passa" if passa else "non passa",
            "criteri": [{"nome": n, "ok": ok} for n, ok in criteri],
            "script_dice": "passa" if "VERDETTO: ENTRA NEL BOOK" in testo else "non passa",
            "metriche": {"delta_iid_pp": iid, "delta_contiguo_pp": cont, "giornata_peggiore": peggiore,
                         "avg_candidata_per_micro": avg, "t_candidata": float(tc.group(1)) if tc else None},
            "prelim": [], "avvisi": [], "output": testo}

"""Il rischio di rovina di un conto personale (09/12/2026, fase 5 del piano del live).

Il book giorno per giorno (audit_stress.giorni: per micro, con i costi già dentro, su tutti i feriali) ricampionato
in percorsi di ORIZZONTE feriali a blocchi di BLOCCO sessioni, come funded_sim: le giornate calme e quelle agitate
restano insieme. Tutte le size girano sugli stessi percorsi: size ×k vuol dire ogni strategia a k volte i suoi micro.

- **La rovina** è un drawdown di `rovina` dollari, misurato dal saldo iniziale o dal massimo raggiunto, nel punto
  peggiore dentro la giornata (i trade nello stesso ordine di prop_sim). Un conto in rovina smette di operare e
  chiude al livello di stop (inizio − rovina, o massimo − rovina).
- **Linearità:** con i costi per micro dentro il P&L, il percorso a ×k è k volte quello a ×1. Il drawdown dentro il
  giorno a ×k è quindi k volte quello a ×1: la rovina a ×k vuol dire drawdown a ×1 >= rovina / k. Il rischio non
  scende mai al crescere della size, e il conto minimo per ×1 è un quantile del drawdown a ×1.

Uso dal simulatore del Lab (lab/simulatore.py): misura(gg, conto, rovina_pct, rischio_pct, dal_massimo, n, size).
"""
import random
import statistics as st

SEED, BLOCCO, ORIZZONTE = 20261209, 5, 252        # feriali: blocchi di una settimana, un anno


def giorno(tr):
    """(P&L del giorno, punto più basso dentro il giorno dall'inizio, drawdown dentro il giorno dal suo massimo,
    massimo dei saldi a trade chiuso) a ×1, rispetto al saldo d'inizio giornata."""
    cum = basso = alto = dd = 0.0
    for t, giu in tr:
        basso = min(basso, cum + giu)
        dd = max(dd, alto - (cum + giu))
        cum += t
        alto = max(alto, cum)
    return cum, basso, dd, alto


def percorsi(n_giorni, n, orizzonte=ORIZZONTE, blocco=BLOCCO, seed=SEED):
    rng, out = random.Random(seed), []
    for _ in range(n):
        idx = []
        while len(idx) < orizzonte:
            i = rng.randrange(n_giorni)
            idx += [(i + j) % n_giorni for j in range(blocco)]
        out.append(idx[:orizzonte])
    return out


def percorso_x1(idx, G, dal_massimo):
    """Il percorso a ×1: [(saldo a fine giorno, drawdown peggiore fino a quel giorno, massimo del saldo)], con il
    drawdown nel punto peggiore del giorno (dal saldo iniziale o dal massimo)."""
    bal = picco = peggiore = 0.0
    out = []
    for i in idx:
        pnl, basso, dd_dentro, alto = G[i]
        if dal_massimo:
            peggiore = max(peggiore, picco - (bal + basso), dd_dentro)
            picco = max(picco, bal + alto)
        else:
            peggiore = max(peggiore, -(bal + basso))
        bal += pnl
        out.append((bal, peggiore, picco))
    return out


def misura(gg, conto, rovina_pct, rischio_pct, dal_massimo=True, n=2000, size=range(1, 21), micro_base=1,
           margine_micro=100.0, orizzonte=ORIZZONTE, blocco=BLOCCO):
    """gg: il book a ×1 giorno per giorno, liste di (P&L, minimo dentro il trade). Ritorna le righe per size e i
    riassunti (la size più grande sicura, il conto minimo per ×1)."""
    G = [giorno(tr) for tr in gg]
    L = conto * rovina_pct / 100.0
    P = [percorso_x1(idx, G, dal_massimo) for idx in percorsi(len(G), n, orizzonte, blocco)]
    dd1 = sorted(p[-1][1] for p in P)                    # il drawdown peggiore dell'anno a ×1
    righe = []
    for k in size:
        fine, peggiori, rovinati = [], [], 0
        for p in P:
            g = next((j for j, (_, d, _) in enumerate(p) if k * d >= L), None)
            if g is None:
                fine.append(k * p[-1][0])
                peggiori.append(k * p[-1][1])
            else:                                         # si ferma al livello di stop
                rovinati += 1
                fine.append((k * p[g][2] if dal_massimo else 0.0) - L)   # il massimo prima della rovina, a ×k
                peggiori.append(L)
        fine.sort()
        q = lambda f: fine[min(len(fine) - 1, int(round(f * (len(fine) - 1))))]
        righe.append(dict(size=k, micro=micro_base * k, rischio=100.0 * rovinati / n, tipico=st.median(fine),
                          cattivo=q(0.05), buono=q(0.95), giu=100.0 * sum(x < 0 for x in fine) / n,
                          dd_tipico=st.median(peggiori), margine=margine_micro * micro_base * k))
    sicure = [r["size"] for r in righe if r["rischio"] <= rischio_pct]
    piu_grande = None
    for r in righe:                                       # la prima size oltre il limite ferma la scala
        if r["rischio"] > rischio_pct:
            break
        piu_grande = r["size"]
    soglia = dd1[min(len(dd1) - 1, int(round((1 - rischio_pct / 100.0) * (len(dd1) - 1))))]
    return dict(righe=righe, size_sicura=piu_grande, sicure=sicure, rovina=L,
                conto_min_x1=soglia / (rovina_pct / 100.0) if rovina_pct else None,
                dd_x1_p95=dd1[int(round(0.95 * (len(dd1) - 1)))], percorsi=n, orizzonte=orizzonte, blocco=blocco)

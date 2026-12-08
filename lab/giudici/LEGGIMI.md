# I giudici e i simulatori del Lab

`check_report.py`, `prop_sim.py`, `gate_marginale.py`, `book_sim.py`, `audit_stress.py` e `funded_sim.py` sono
nati in `multicharts/docs/`. Dal 30/11/2026 gli originali sono **questi**: multicharts/docs è stato tolto e il Lab
comanda. Si cambiano qui, con un commit; ogni verdetto e ogni simulazione salvano lo sha della copia usata.

- **Le misure** le fanno questi file, sempre.
- **Le soglie e le regole delle prop** vengono dalle impostazioni versionate del Lab (`lab/giudice.py`,
  `lab/simulatore.py` generano prop_firms.ini e prop_funded.ini), così una soglia cambiata vale davvero.
- I test d'oro (`lab/tests/test_giudice.py`) rifanno i verdetti di lab.py sui report di multicharts/strategies.

## Il calendario: feriali, non giorni con trade (8/12/2026)

I simulatori (`prop_sim`, `book_sim`, `gate_marginale`, `funded_sim`, `audit_stress` e il simulatore del Lab)
pescano i giorni fra **tutti i feriali** fra il primo e l'ultimo trade: un feriale senza trade è un giorno che
passa, vuoto (`prop_sim.feriali`). Le scadenze delle prop sono di calendario: Apex dà 30 giorni consecutivi
dall'acquisto, weekend e festività compresi (help center Apex, *Evaluation plan fees and access explained*),
circa 21 feriali. Prima si pescava solo fra i giorni con trade, e una strategia che opera un giorno su tre aveva
tre volte il tempo vero: su Apex VaultBreak v8 a 4 micro passava il 46% invece del 19%. Anche la guardia dei
60 giorni senza scadenza, le finestre contigue e l'orizzonte del funded (252) ora sono feriali.

`gate_marginale.py --solo-giorni-con-trade` (e `giudice.giudica_book(..., solo_giorni_con_trade=True)`) rifà i
conti di prima: serve solo ai test d'oro, per rifare i verdetti `*_book.md` scritti prima di questa data.

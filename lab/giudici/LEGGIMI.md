# I giudici e i simulatori del Lab

`check_report.py`, `prop_sim.py`, `gate_marginale.py`, `book_sim.py`, `audit_stress.py` e `funded_sim.py` sono
nati in `multicharts/docs/`. Dal 30/11/2026 gli originali sono **questi**: multicharts/docs è stato tolto e il Lab
comanda. Si cambiano qui, con un commit; ogni verdetto e ogni simulazione salvano lo sha della copia usata.

- **Le misure** le fanno questi file, sempre.
- **Le soglie e le regole delle prop** vengono dalle impostazioni versionate del Lab (`lab/giudice.py`,
  `lab/simulatore.py` generano prop_firms.ini e prop_funded.ini), così una soglia cambiata vale davvero.
- I test d'oro (`lab/tests/test_giudice.py`) rifanno i verdetti di lab.py sui report di multicharts/strategies.

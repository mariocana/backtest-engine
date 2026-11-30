# I giudici di multicharts, copiati senza modifiche

`check_report.py`, `prop_sim.py` e `gate_marginale.py` sono copie identiche, byte per byte, di
`multicharts/docs/` (commit a0ffde5). Dal 30/11/2026 anche i simulatori `book_sim.py`, `audit_stress.py` e
`funded_sim.py`, che usa il simulatore del Lab (`lab/simulatore.py`).
Il servizio su Railway non ha il repo multicharts, quindi li porta con sé.

**Non si modificano qui.** Si cambiano in multicharts e si ricopiano: `lab/tests/test_giudice.py` e
`lab/tests/test_simulatore.py` falliscono se le copie non sono più identiche agli originali.

- **Le misure** le fanno queste copie, sempre.
- **Le soglie** vengono dalla versione di `pipeline_prop` del giudizio (`lab/giudice.py`), che le applica alle
  misure, così una soglia cambiata nelle impostazioni vale davvero.

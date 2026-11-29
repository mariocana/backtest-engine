# I giudici di multicharts, copiati senza modifiche

`check_report.py`, `prop_sim.py` e `gate_marginale.py` sono copie identiche, byte per byte, di
`multicharts/docs/` (commit a0ffde5).
Il servizio su Railway non ha il repo multicharts, quindi li porta con sé.

**Non si modificano qui.** Si cambiano in multicharts e si ricopiano: `lab/tests/test_giudice.py` fallisce se
le copie non sono più identiche agli originali.

- **Le misure** le fanno queste copie, sempre.
- **Le soglie** vengono dalla versione di `pipeline_prop` del giudizio (`lab/giudice.py`), che le applica alle
  misure, così una soglia cambiata nelle impostazioni vale davvero.

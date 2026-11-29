# lab: il Lab su Postgres

Registro di ricerca, pipeline e run del motore in un servizio solo, accanto al motore. Il progetto completo è in
`PROGETTO.md` (radice di backtest-engine). I file del motore (`motore.py`, `dati.py`, …) non si toccano.

## Fase 1 (29/11/2026): la catena degli eventi

- **`evento`**:
  - è il registro di `research-engine` su Postgres, con la stessa regola di hash di `ricerca.registry`;
  - è append-only: i trigger bloccano UPDATE, DELETE e TRUNCATE;
  - ha due catene, `registro` (le idee vere, contano nel k) e `prova` (le prove a secco dell'impianto).
- **`catena.verifica`** rifà i conti dal `raw` di ogni voce, quindi vede una modifica anche a trigger spenti.
  Una catena rotta non si allunga.
- **Una voce scritta dal Lab** si verifica anche con `ricerca.registry.Registry` (c'è un test).

| Endpoint | Accesso | Cosa |
|---|---|---|
| `GET /health` | pubblico | servizio e DB, migrazioni applicate |
| `GET /api/io` | token | il ruolo del token |
| `GET /api/verifica` | token | ogni catena ricontrollata |
| `GET /api/eventi?catena=&idea=&dopo=&limite=` | token | eventi; il ruolo `agente` li vede senza metriche, motivi e testi |

## Variabili

| Variabile | Cosa |
|---|---|
| `DATABASE_URL` | Postgres (su Railway la dà il plugin Postgres) |
| `LAB_TOKEN_MARIO` | token di Mario, almeno 32 caratteri |
| `LAB_TOKEN_AGENTE` | token degli agenti, diverso da quello di Mario |
| `PORT` | la dà Railway (default 8080) |

Per generare un token: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.

## In locale

```bash
cd backtest-engine
uv sync
DATABASE_URL=... LAB_TOKEN_MARIO=... uv run uvicorn lab.api:app --port 8010
```

Import delle due catene del registro, decisione (a). Si può rilanciare e il file non viene toccato:

```bash
DATABASE_URL=... uv run python -m lab.importa registro ../research-engine/registro/trials.jsonl
DATABASE_URL=... uv run python -m lab.importa prova    ../research-engine/registro/prova_impianto.jsonl
```

## Test

Servono un Postgres vero e uno di questi tre:
- `TEST_DATABASE_URL`, un server acceso;
- `LAB_PG_BIN`, la cartella con `initdb` e `pg_ctl`; i test accendono un server temporaneo;
- `initdb` e `pg_ctl` nel PATH.

Senza Postgres sul Mac, i binari si prendono da `pgserver`, in un ambiente a parte con Python 3.12
(pgserver non ha build per il 3.13):

```bash
uv venv --python 3.12 ~/.pgtools
VIRTUAL_ENV=~/.pgtools uv pip install pgserver
LAB_PG_BIN=~/.pgtools/lib/python3.12/site-packages/pgserver/pginstall/bin uv run pytest
```

`uv run pytest` lancia anche i test del motore (`test_meccanica.py`, `test_misura.py`) se li si nomina.

## Railway

- **Servizio**: Root Directory `backtest-engine`, builder Dockerfile, healthcheck `/health`.
- **Postgres**: si aggiunge allo stesso progetto e si collega con `DATABASE_URL`. Le migrazioni partono all'avvio.
- **Import**: si fa una volta, dalla macchina locale, con il `DATABASE_URL` pubblico di Postgres (TCP proxy di Railway).

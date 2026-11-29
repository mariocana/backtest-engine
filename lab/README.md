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

## Fase 2 (29/11/2026): le impostazioni versionate

Sono cinque tipi, ognuno validato dal suo schema in `lab/schemi.py`:

| Tipo | Cosa | Prima versione da |
|---|---|---|
| `perimetro` | orizzonti, mercati, destinazioni, misura (con `check_idea` e `check_measure`) | `research-engine/perimetro.yaml` |
| `pipeline_prop` | finestre, gate IS e OOS, via B, gate marginale, descrizione degli stage | il codice dei giudici e `pipeline_status.json` |
| `pipeline_live` | la bozza: rischio, edge, fragilità, riserva, forward, scalini, spegnimento; `da_confermare` = i `?` | `multicharts/docs/pipeline_live.md` |
| `prop_eval` | le regole delle eval, una voce per programma | `multicharts/docs/prop_firms.ini` |
| `prop_funded` | le regole dei conti funded | `multicharts/docs/prop_funded.ini` |

- **Una versione non si modifica.** Per cambiarla se ne salva un'altra, con una nota obbligatoria e la `base_versione`
  che si aveva davanti: se nel frattempo ne è arrivata una nuova, la richiesta viene rifiutata (409).
- **I controlli tra tipi.** `pipeline_prop.gate_marginale.prop` deve esistere in `prop_eval`, e da `prop_eval`
  non si toglie la prop usata dal gate marginale.
- **Catena di hash per ogni tipo**, verificata da `/api/verifica`. Le impostazioni non scrivono nella catena `registro`.
- **I giudici useranno `impostazioni.modello(conn, tipo, versione)`** e salveranno il numero di versione usato.

| Endpoint | Accesso | Cosa |
|---|---|---|
| `GET /api/impostazioni` | token | l'ultima versione di ogni tipo |
| `GET /api/impostazioni/{tipo}` | token | ultima, oppure `?versione=N`; `?testo=1` aggiunge il file d'origine |
| `GET /api/impostazioni/{tipo}/versioni` | token | la storia |
| `GET /api/impostazioni/{tipo}/diff?da=&a=` | token | i valori cambiati |
| `POST /api/impostazioni/{tipo}` | solo Mario | `{corpo, nota, base_versione}`, poi la versione successiva |

La semina si può rilanciare e crea solo i tipi che non hanno ancora versioni. Il file originale, commenti compresi,
resta nella versione 1:

```bash
DATABASE_URL=... uv run python -m lab.semina
```

`lab/tests/test_semina.py` confronta i valori seminati con il codice di oggi:
- `check_report.FASI`, `lab.py`, `gate_marginale.py`, `esegui.py`;
- `prop_sim.leggi_prop()` e `funded_sim.regole()`.

## Fase 3 (29/11/2026): strategie, documenti, codice, report

Tutto è append-only: una correzione è una versione nuova. Ogni scrittura aggiunge anche una voce nella catena
dell'idea (`registro` o `prova`), nella stessa transazione.

| Tabella | Cosa |
|---|---|
| `strategia` | la nascita: slug, titolo, porta, orizzonte, mercato, destinazione, madre, versione del perimetro |
| `documento` | ipotesi, critica, spec, dossier, nota; versionati |
| `codice` | EasyLanguage e Python, versionati e legati a una SPEC bloccata; per il Python, i dati del motore |
| `report` | il `.xlsx` di MultiCharts (o del motore), Settings, numero di trade, netto |
| `trade` | la List of Trades: ingresso, uscita, profitto, run-up, drawdown |

**Regole** (da `registry.py`, `cli.py` e `lab.py`):
- **Nascita**: un'idea nasce dentro il perimetro in vigore, che viene salvato con lei, e una volta sola.
  Una variante è un'idea nuova con `madre`.
- **SPEC**: il blocco della SPEC è la pre-registrazione, e sostituisce il commit git. Codice e report si
  legano solo a una SPEC bloccata.
- **Report**:
  - un report esportato prima del blocco della SPEC non entra (margine di 14 ore sul fuso dell'Export Time);
    senza Export Time non entra;
  - la fase si controlla sulle date dei trade, con le finestre di `pipeline_prop`, la cui versione viene salvata nel
    report: un IS non ha trade dall'inizio dell'OOS, un OOS o un book non ne hanno prima, uno S1 copre al massimo
    `s1_giorni` più 10 giorni. Così un OOS caricato come "is" non scavalca la regola sotto;
  - l'OOS si carica una volta sola per strategia e per fonte (motore, poi MultiCharts che lo replica);
  - lo stesso file non entra due volte.
- **Idea uccisa**: non si riapre. Dopo si scrivono solo note e dossier.
- **Codice Python**: controllato senza eseguirlo. Servono la sintassi, la classe con `__init__` e `su_barra`,
  `DEFAULT`, e import solo di `datetime math statistics collections itertools functools bisect`; niente
  `open`, `eval`, `exec`, dunder. Non è una sandbox: l'isolamento vero è il processo separato della fase 4.
- **Stato**: si calcola dagli eventi. IDEA, TESTING o DEBUNKED, più il passo più avanti raggiunto.
  VALIDATED e LIVE arrivano con i verdetti della fase 5.

**Cosa può fare il ruolo agente**:
- crea idee;
- scrive ipotesi, critica, spec, dossier e note;
- blocca la SPEC;
- carica codice;
- uccide solo al passo `critic`;
- legge solo ipotesi, critica e spec;
- non vede report, trade, dossier e note, né `sha256` e `reason` nella cronologia.

Report e trade li carica e li legge solo Mario.

| Endpoint | Accesso |
|---|---|
| `GET /api/strategie`, `POST /api/strategie` | token |
| `GET /api/strategie/{slug}` (cronologia filtrata per ruolo) | token |
| `POST /api/strategie/{slug}/uccidi` | token (agente: solo `critic`) |
| `POST/GET /api/strategie/{slug}/documenti/{tipo}` | token (agente in lettura: ipotesi, critica, spec) |
| `POST /api/strategie/{slug}/spec/{versione}/blocca` | token |
| `POST/GET /api/strategie/{slug}/codice/{linguaggio}`, `.../esporta` | token |
| `POST /api/strategie/{slug}/report?fase=&spec_versione=&nome_file=` (corpo = il `.xlsx`) | solo Mario |
| `GET /api/report/{id}`, `GET /api/report/{id}/xlsx` | solo Mario |

Esempio di caricamento di un report:

```bash
curl -H "Authorization: Bearer $LAB_TOKEN_MARIO" -H "Content-Type: application/octet-stream" \
     --data-binary @OBO_S5_OOS.xlsx "$LAB_URL/api/strategie/obo/report?fase=oos&spec_versione=1&nome_file=OBO_S5_OOS.xlsx"
```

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
DATABASE_URL=... uv run python -m lab.semina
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

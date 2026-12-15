# lab-terminal: il Lab su database

Il registro di ricerca e il backtester del laboratorio diventano **un servizio solo su Railway, con Postgres**.
È `backtest-engine` esteso con API, worker e DB: motore e Lab vivono nello stesso processo e nello stesso repo,
come nello schema di Mario del 29/11/2026 (`desk2.0/Senza titolo-2026-11-29-1414.png`).

```
mario-desk (fe) ──▶ lab (= backtest-engine + API) ──▶ Postgres
                        │  ▲
          get data      ▼  │        agente locale (/ricerca, /lab) ──▶ lab, diretto, con token
                    datalake (be + volume)
```
Prendono il posto dei documenti e dei file di stato: registro delle idee, `pipeline_status.json`,
SPEC, verdetti, report, impostazioni prop.

**Le regole che oggi stanno in git e nei file passano al server**:
- catena di hash;
- SPEC registrata prima del report;
- OOS una volta sola;
- conteggio k;
- tetto mensile.

I comandi locali (`ricerca`, `lab.py`) e le skill diventano client HTTP, quindi **ogni regola è applicata
dall'API, mai dal client**.

## Decisioni prese (29/11/2026)

| Tema | Scelta |
|---|---|
| Dove | servizio `lab` su Railway = repo `backtest-engine` esteso (API, worker, migrazioni), più Postgres. mario-desk lo raggiunge sulla rete privata (`/lab/`) |
| Skill e agenti | restano in locale e chiamano **direttamente** l'API del lab sul suo dominio pubblico (`LAB_URL` e `LAB_TOKEN` dalle variabili d'ambiente, mai nel repo) |
| File MultiCharts | codice EasyLanguage nel DB, versionato, con "esporta"; report `.xlsx` caricati dalla UI o dalla CLI e salvati nel DB |
| Storico | per ora non si importa, tranne le due catene del registro (decisione (a), vedi in fondo) |
| Strategie del motore (Python) | restano codice in `backtest-engine/strategie/` (testato e calibrato); il DB le referenzia per chiave e commit del servizio |

## research-engine dopo il passaggio

Il repo si divide in due.

**Va nel lab** (stato e regole):
- `registro/trials.jsonl`, che diventa la tabella `event`; le due catene si importano intatte, decisione (a) del 29/11;
- `perimetro.yaml` (30/11/2026, tolto da research-engine il 15/12/2026), che è diventato `settings_version` di tipo perimetro: oggi il perimetro che comanda è solo quello del Lab, il file resta come seme storico in `lab/semi/perimetro_v1_2026-11-30.yaml`;
- `idee/<id>/` (hypothesis, critique, dossier, KILLED), che diventano `doc_version` ed eventi;
- `misura.json`: la misura gira nel worker del lab, dove stanno i dati;
- `registry.py` e `perimetro.py`, portati lato server così come sono.

**Resta sul PC** (lavoro):
- il comando `ricerca`, che diventa client HTTP con gli stessi comandi;
- la skill `/ricerca` e gli agenti `ricerca-*`;
- le cartelle `fonti/` con paper e note;
- `fonti.py`, il setaccio che pulisce le fonti prima che un agente le legga.

Le fonti non vanno sul server: sono materiale di lavoro (anche PDF protetti). Nel DB entrano solo l'ipotesi
e le citazioni con la pagina.

`ricerca pagina` viene sostituita dalla scheda Lab di mario-desk.

## Identità: un nome solo

Ogni strategia ha uno `slug` (es. `overnight-bias-orb`). Gli altri nomi sono attributi della stessa riga:
- `engine_key` (`obo`)
- `mc_name` (`OvernightBiasORB`)
- `el_name`

Non serve nessun file di alias.

## Schema (bozza)

```
settings_version   id, kind, version, body jsonb, note, created_at, created_by
                   kind ∈ perimetro | pipeline_prop | pipeline_live | prop_eval | prop_funded
                   immutabile; la versione "attiva" è l'ultima per kind
prop_program       id, settings_version_id, key (lucidflex_50k), nome, conto, target, mll, trailing,
                   lock_sopra_conto, consistency, dll, dll_tipo, giorni_max, min_giorni, target_fase2,
                   costo_tentativo, attivazione, comm_micro_rt, automazione, max_micro,
                   fonte, verificato (null = "none, non si stima")
prop_funded        come sopra, con i campi del funded (lock_oltre, giorni_qual, payout_*, split…)

strategy           id, slug, title, door (user|researcher), horizon, market, destination (prop|live),
                   pipeline (prop|live), family, instrument, parent_id, engine_key, mc_name,
                   created_at, perimetro_version_id
                   stato derivato dagli eventi, non scritto a mano
doc_version        id, strategy_id, kind (hypothesis|critique|spec|dossier|note), body text,
                   sha256, locked_at, settings_version_id
                   immutabile; una SPEC "registrata" = doc_version spec con locked_at
el_code_version    id, strategy_id, filename, body, sha256, created_at
report             id, strategy_id, phase (s1|is|oos|book|…), source (mc|motore), xlsx bytea,
                   sha256, export_time, settings (jsonb dal foglio Settings), uploaded_at
trade              report_id|run_id, n, side, qty, t_in, p_in, t_out, p_out, net, mae, mfe, signal_in, signal_out
run                id, strategy_id, engine_key, engine_sha, phase, kind (manual|pipeline),
                   window_from, window_to, params jsonb, data_fingerprint jsonb,
                   settings_version_id, status (queued|running|done|error), metrics jsonb,
                   report_id, log, created_at, finished_at
verdict            id, strategy_id, phase, esito, via, spec_version_id, report_id,
                   script, script_output, judge_note, settings_version_id, created_at
event              seq, ts, kind, strategy_id, actor, body jsonb, prev, hash
                   append-only: il ruolo dell'app NON ha UPDATE/DELETE (grant + trigger)
                   kind ∈ idea | measure | killed | note | spec_locked | run | verdict | stage |
                          settings_changed | report_uploaded
```

Lo **stato** di una strategia (IDEA, TESTING, VALIDATED, LIVE, RETIRED, DEBUNKED) e lo **stage**
(0–9 della pipeline prop, 2–7 della live) si calcolano dagli eventi. La UI li mostra, ma nessuno li scrive a mano.

## Le regole, sul server

Si portano da `research-engine/src/ricerca/` e `multicharts/docs/lab.py` così come sono, senza reinventarle:
- **Catena di hash** degli eventi, come `registry.py`, con `GET /verify` e una spia nella UI.
- **Perimetro**: un'idea fuori perimetro viene rifiutata. Il tetto mensile delle misure si conta sulla
  *prima* misura di ogni idea.
- **SPEC registrata prima dei numeri**:
  - un report o una run si giudica solo contro una SPEC con `locked_at` precedente;
  - una SPEC già giudicata non si modifica: una nuova versione è una variante che conta nel k.
- **OOS una volta sola** per strategia e variante, imposto da un vincolo di unicità.
- **k**: conta le varianti con IS giudicato, come `lab.py`; la soglia t si alza con k.
- **Versioni delle impostazioni**: ogni misura, run e verdetto salva la versione usata. Una soglia
  cambiata vale per le idee nuove, quelle vecchie restano giudicate con la versione del loro giorno.
  Esempi già successi: soglia degli errori standard da 3,0 a 2,229, minimo in dollari tolto.

## Il motore a mano

- **Run asincrone** (`queued → running → done`): la UI o la CLI le avviano, un worker del servizio le esegue.
- **Ogni run viene registrata e contata**, anche quelle esplorative. Per default è permessa **solo la
  finestra S1 o IS**: l'OOS si raggiunge solo dal passo di pipeline che applica "una volta sola".
  Il README del motore lo dice già ("l'OOS in Python è l'unico sguardo").
- **Riproducibilità**: ogni run salva il commit del motore, l'impronta dei dati (file, mtime, size di
  `_1min` e `_recent`), i parametri, la finestra e la versione delle impostazioni.
- **Dati**:
  - un nuovo `GET` in datalake su rete privata espone `multicharts/<SIM>_{1min,recent}.csv`;
  - lab li tiene in cache sul proprio volume, indicizzati per mtime;
  - la logica di unione e lo stop al rollover di `dati.py` restano invariati.
- **Stesso servizio**: il worker importa `motore`, `dati` e `strategie` del repo stesso, senza nessun
  pacchetto da installare. Il commit del motore di una run è il commit del deploy (`RAILWAY_GIT_COMMIT_SHA`).
- **Nessuna logica toccata**: `motore.py`, `dati.py`, `misura.py`, `calibra.py` e i test restano come sono,
  e la calibrazione su MultiCharts continua a valere. Il nuovo codice sta in un pacchetto `lab/` accanto
  (api, db, worker, giudici).

## I giudici

`check_report`, `gate_marginale`, `prop_sim`, `book_sim` e `funded_sim` oggi leggono file `.xlsx` e `.ini`.
Un adattatore passa loro il report salvato nel DB e le righe delle impostazioni. La loro logica non si tocca.

## Accesso

- **mario-desk → lab** sulla rete privata di Railway, dietro la password di mario-desk, come datalake e cboe-gex.
- **Agente locale → lab** sul dominio pubblico del lab, con `Authorization: Bearer <LAB_TOKEN>`.
  Senza token ogni richiesta viene rifiutata, `/health` escluso.
- **Token separati**: uno per Mario (UI e CLI) e uno per gli agenti. Si revocano senza toccare l'altro.
- **lab → datalake** sulla rete privata, con il nuovo `GET` dei CSV.
- **Opzionale**: un token "agente" i cui endpoint non restituiscono mai metriche. Così la regola
  "chi scrive non vede i numeri" diventa un muro e non resta un'abitudine.

## Passaggio dai file al DB

Finché `/lab` e `/ricerca` non chiamano l'API, ogni strategia vive in un posto solo:
- **le nuove vanno nel DB**;
- **le vecchie restano congelate nei file**.

Non si lavora mai sulla stessa strategia in tutti e due.

**Fase 8 (29/11/2026)**: anche le vecchie entrano nel DB (`lab.storico`), come archivio; i file restano in
multicharts e `pipeline_status.json` si congela.

**Risolto il 29/11/2026 con la (a)**: `trials.jsonl` e `prova_impianto.jsonl` sono congelati, e il registro vive
solo nel Lab. Fino alla fase 7 `/ricerca` non registra idee: si usano l'API o la UI.

~~Il registro ha due scrittori, finché `/ricerca` scrive su `trials.jsonl`.~~
- Fino alla fase 2 il DB è una copia del file: `lab.importa` aggiunge le voci nuove del file e si può rilanciare.
- Dalla prima voce che il Lab scrive nella catena `registro` (fasi 2-3) le due storie si biforcano, e da lì
  l'import rifiuta ("il DB è avanti" oppure "diversa").
- **Prima di quel momento** bisogna scegliere una delle due strade:
  - (1) `/ricerca` smette di scrivere sul file;
  - (2) si anticipa dalla fase 7 il comando `ricerca` come client dell'API.

## Fasi

1. **Schema ed eventi**: in `backtest-engine` nascono `lab/` (FastAPI), Dockerfile e `railway.json`; Postgres, migrazioni, catena di hash, `verify`, ruolo senza UPDATE/DELETE, health, token, import delle due catene del registro.
   **Fatta in locale il 29/11/2026**: `backtest-engine/lab/` con 23 test verdi. Manca il deploy su Railway.
   - L'append-only usa trigger invece di grant: Railway dà un utente proprietario della tabella.
   - **Per la fase 4**: `strategie/` è nel `.gitignore` di backtest-engine, quindi le strategie Python non
     arrivano nell'immagine Railway. Va deciso se versionarle o come portarle.
2. **Impostazioni versionate**: perimetro, pipeline prop, pipeline live, prop eval e prop funded, con API e UI di modifica.
   **Fatta in locale il 29/11/2026**:
   - API di lettura, storia, diff e scrittura (solo Mario);
   - semina dai file di oggi, con i valori verificati contro il codice dei giudici.

   La UI di modifica arriva con la scheda Lab (fase 6).

   **Incoerenza trovata**: per l'R:R dello Stage 2, `pipeline_status.json` dice 0,475-1,05 (tolleranza del 5%),
   mentre `check_report.py` applica 0,5-1,0. È seminato il valore del codice: da decidere quale vale.
3. **Strategie, documenti, codice EasyLanguage, report**: creazione, SPEC con blocco, caricamento `.xlsx` con lettura della List of Trades, esporta EL.
   **Fatta in locale il 29/11/2026**:
   - strategie, documenti, codice EasyLanguage e Python (caricato anche dall'agente, controllato senza eseguirlo),
     report con trade (run-up e drawdown compresi);
   - stato calcolato dagli eventi;
   - permessi per ruolo.

   Il registro su file è congelato (decisione (a): `research-engine/registro/*.congelato`, commit `2a43312`).
   - **Da sapere**: con la regola "report esportato dopo il blocco della SPEC", i report storici di oggi non entrano.
     Un futuro import dello storico avrà bisogno di una strada sua, marcata come import.
   - **Da decidere nella fase 5**: il judge (`lab-judge`) deve leggere i report, ma ha lo stesso token degli
     agenti che non li devono vedere. Serve un terzo ruolo, `giudice`.
4. **Run**: endpoint di datalake per i CSV, worker dentro `backtest-engine`, run a mano su S1 e IS.
   **Fatta in locale il 29/11/2026**:
   - `GET` dei CSV in datalake (branch `multicharts-csv-get`);
   - cache con ETag;
   - lavoratore con processo separato senza segreti;
   - run `misura` (con tetto mensile e voce `measure`), `s1` e `is`; il codice Python della misura si lega all'ipotesi.

   **Non provata sui dati veri**: i CSV di NQ ed ES stanno solo sul volume di datalake. Le prove sono su barre
   sintetiche e su `obo.py` reale. Memoria e tempi sullo storico completo sono da verificare dopo il deploy.
5. **Giudici**: adattatori e verdetti dal server (IS, OOS una volta, gate marginale).
   **5a fatta in locale il 29/11/2026**:
   - giudici copiati identici;
   - giudizi e verdetti per s1, is e oos, con le regole di `lab.py`;
   - ruolo giudice;
   - VALIDATED e cimitero.

   Gli 11 verdetti reali rifatti danno lo stesso esito e gli stessi numeri.

   Corretto anche il limite dello S1 della fase 3 (ora il doppio di `s1_giorni`): gli S1 veri vanno da 104 a 186 giorni.

   **5b fatta in locale il 29/11/2026:**
   - run OOS dal motore (dopo l'IS passato, una volta sola, Mario e giudice);
   - gate marginale del book in un sottoprocesso, con `prop_firms.ini` generato da `prop_eval`; i tre book reali
     danno gli stessi numeri;
   - `replica`, con la strategia ferma se non regge;
   - LIVE.
6. **Scheda Lab in mario-desk**: elenco con filtri di stato, pagina strategia (cronologia, verdetti, equity), impostazioni, run.
   **Fatta il 29/11/2026** (mario-desk, branch `scheda-lab`). Quattro viste:
   - **Strategie:** elenco con filtri di stato e catena, e i verdetti per fase;
   - **pagina della strategia:** documenti con le versioni, codice con "esporta", report con curva equity e
     drawdown, run (anche da chiedere), giudizi con verbale, cronologia;
   - **Impostazioni:** versioni, confronto, modifica con nota;
   - **Integrità.**

   Il proxy `/lab/*` aggiunge il token di Mario (Caddyfile su Railway e in locale, vite in sviluppo). Verificata
   chiamata per chiamata attraverso il proxy; non vista in un browser (qui il browser headless non parte).
7. **Skill e agenti**: `ricerca` e `lab.py` diventano client dell'API; si aggiornano le skill `/lab` e `/ricerca`.
   **Fatta il 29/11/2026:**
   - client `lab/cliente.py` (solo libreria standard, Python 3.9);
   - run `meccanica`, `cerca`, `annota` e il controllo della pre-registrazione al blocco;
   - `/ricerca`, `/lab` e i cinque agenti riscritti sul client, con un ruolo per ciascuno: desk `mario`,
     ricercatore, critico e coder `agente`, judge `giudice`.

   Le versioni di prima sono in `trading-lab/.claude/archivio-prima-del-lab/` (`.claude` non è in git).

   **Aperti:** risolti dalla fase 8 (il book di riferimento e le strategie vecchie).
8. **Lo storico di lab.py** (deciso il 29/11/2026, rivedendo la decisione di non importarlo: servono il book di
   riferimento, il cimitero completo e il k delle famiglie). `lab/storico.py`, migrazione 008:
   - le 22 voci di `pipeline_status.json` con una cartella entrano nella catena **`storico`**, in sola lettura;
     Monday Long, viva, entra nel registro come `monday_long_mc` (madre `monday_long`, uccisa alla misura);
   - lo stato e i verdetti sono quelli di lab.py, nella voce `importata`, con i commit: non sono verdetti del Lab;
   - dello storico entrano **i numeri, non i log**: SPEC, codice e i report `.xlsx` (report del Lab segnati
     `importato`: equity, k della famiglia, book); log, csv, README, verbali di lab.py e run non validi restano
     in multicharts (decisione di Mario del 30/11/2026, dopo un primo import con gli allegati, tornato indietro
     dal backup);
   - **i numeri come nel Lab Terminal** (`lab/numeri.py`): per ogni report N, trade al giorno, PF, win rate,
     R:R, t, netto, max DD, giorno peggiore, anno per anno; l'elenco mostra quelli del report rappresentativo
     (IS e OOS: per lo storico quello che lab.py aveva giudicato). Solo per mario e giudice.

   Dopo l'import: `pipeline_status.json` si congela e `/lab` lavora solo sul Lab.

9. **Pipeline generale** (30/11/2026, decisione di Mario): costruzione unica senza destinazione e senza soglie
   di edge (SPEC → s1 meccanica → IS valido → OOS valido una volta), poi le verifiche: prop (via A da sola, o con
   il book: anche senza edge, se alza il pass rate del book) e live (dopo). Nessun verdetto manda al cimitero:
   le strategie le uccide Mario. Impostazioni nuove `pipeline`, `verifica_prop`, `verifica_live`; `pipeline_prop`
   e `pipeline_live` restano per la storia. Il k non è più una soglia: il blocco della SPEC lo stampa come
   informazione. `/ricerca` non è toccata.

10. **Il simulatore delle prop** (30/11/2026): scegli strategie (un report ciascuna), micro, prop e finestra; il
    Lab fa girare in background le copie di book_sim e funded_sim con le regole di prop_eval e prop_funded e salva il
    risultato. Non è un verdetto. La pagina Simulatore nella scheda Lab, `simula` nel client.

11. **Il Lab comanda** (30/11/2026): l'export nel repo (bottone ESPORTA, `multicharts/lab/`), le regole in vigore
    da `GET /api/regole` al posto dei documenti, multicharts/docs tolto (i quattro documenti di
    `/ricerca` sono nella skill, `.claude/skills/ricerca/`), gli originali dei giudici in `lab/giudici/`, i semi delle impostazioni in `lab/semi/`.

## Decisioni sul k

- **Deciso (a), 29/11/2026**: si importano solo le due catene del registro (`trials.jsonl` e
  `prova_impianto.jsonl`, 24 righe con la catena intatta).
- Le idee di prova restano marcate come tali e non contano nel k vero.
- Motivo: partire vuoti azzererebbe il conteggio delle idee provate e abbasserebbe la soglia t, che con il k deve salire.

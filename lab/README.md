# lab: il Lab su Postgres

Registro di ricerca, pipeline e run del motore in un servizio solo, accanto al motore. Il progetto completo è in
`PROGETTO.md` (radice di backtest-engine). I file del motore (`motore.py`, `dati.py`, …) non si toccano.

## Il Lab oggi (02/12/2026)

Le sezioni dopo questa sono in ordine di data e raccontano come ci si è arrivati: dove una cosa è cambiata c'è
scritto *superato*. Oggi il Lab è così:
- **La costruzione** (una volta, senza destinazione): idea → SPEC bloccata → s1 (passa o bug) → IS → OOS (validi
  se i preliminari tornano, nessuna soglia di edge; l'OOS si guarda una volta). Le versioni di una strategia sono le
  righe della stessa famiglia. Una strategia non ha uno stato di giudizio: restano il passo, i verdetti s1/IS/OOS,
  i numeri; la uccide solo Mario.
- **I book delle prop** (tab Prop del desk, dal 17/12/2026): ogni prop di `prop_eval` può avere il suo book,
  l'impostazione `book` con una catena di versioni per prop; si cambia senza prove né deroghe («Un book per ogni
  prop»). **Le destinazioni** per il live (tab Live): per ogni versione uno stato calcolato (esclusa, attiva,
  pronta, non entra, da riprovare, da provare) dalla **prova d'ingresso** contro il portafoglio e dalle esclusioni.
- **Il simulatore** delle prop: combinazioni di versioni, micro e prop; non decide niente, si conta.
- **I conti** (eval, funded, live): nel Lab, versionati, con i file; catena `conti`, solo Mario.
- **La sentinella** (`live-sentinel`, sul VPS): il Lab le manda le regole dei conti aperti e ne importa il diario;
  i conti mostrano il dato dal vivo.
- **Le regole** in vigore le dice il Lab (`GET /api/regole`, `cliente.py regole`); le soglie sono impostazioni
  versionate. Lo storico di lab.py è nella catena `storico`, in sola lettura.
- **L'export del database** (05/12/2026): un `.dump` da `pg_restore`, a mano dal bottone in Settings del desk e, dal
  28/12/2026, in automatico ogni 24 ore in iCloud Drive.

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
| `perimetro` | orizzonti, mercati, destinazioni, misura, costi (con `check_idea`, `check_measure` e `check_oos`) | `lab/semi/perimetro_v1_2026-11-30.yaml` (seme storico) |
| `pipeline_prop` | finestre, gate IS e OOS, via B, gate marginale, descrizione degli stage | il codice dei giudici e `pipeline_status.json` |
| `pipeline_live` | la bozza: rischio, edge, fragilità, riserva, forward, scalini, spegnimento; `da_confermare` = i `?` | `lab/semi/pipeline_live.md` (era in multicharts/docs) |
| `prop_eval` | le regole delle eval, una voce per programma | `lab/semi/prop_firms.ini` (era in multicharts/docs) |
| `prop_funded` | le regole dei conti funded | `lab/semi/prop_funded.ini` (era in multicharts/docs) |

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
| `strategia` | la nascita: slug, titolo, porta, orizzonte, mercato, destinazione (vuota per le idee nate dal 07/12/2026), madre, versione del perimetro |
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
    il doppio di `s1_giorni` (il grafico parte prima per il riscaldamento: gli S1 veri vanno da 104 a 186 giorni). Così un OOS caricato come "is" non scavalca la regola sotto;
  - l'OOS si carica una volta sola per strategia e per fonte (motore, poi MultiCharts che lo replica);
  - lo stesso file non entra due volte.
- **Idea uccisa**: non si riapre. Dopo si scrivono solo note e dossier.
- **Codice Python**: controllato senza eseguirlo. Servono la sintassi, la classe con `__init__` e `su_barra`,
  `DEFAULT`, e import solo di `datetime math statistics collections itertools functools bisect`; niente
  `open`, `eval`, `exec`, dunder. Non è una sandbox: l'isolamento vero è il processo separato della fase 4.
- **Stato**: si calcola dagli eventi. IDEA, TESTING o DEBUNKED, più il passo più avanti raggiunto.
  VALIDATED e LIVE arrivano con i verdetti della fase 5. *(Superato il 02/12/2026: vedi «Niente stato di giudizio».)*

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

## Fase 4 (29/11/2026): le run del motore

| Tipo | Finestra | Codice Python | Chi |
|---|---|---|---|
| `misura` | `perimetro.misura.periodo` (2020-2024) | legato all'ipotesi o alla SPEC | Mario, agente |
| `s1` | gli ultimi `s1_giorni` di dati, fino al giorno prima dell'ultimo (come `esegui.py`) | legato a una SPEC bloccata | Mario, agente |
| `is` | `pipeline_prop.finestre` is_dal → is_al | legato a una SPEC bloccata | Mario |

L'OOS non si gira da qui: si guarda una volta sola, dal passo di pipeline (fase 5).

**Il codice Python della misura si lega all'ipotesi.** La misura preliminare gira sulla "Regola eseguibile"
dell'ipotesi, prima che esista una SPEC. Il codice si carica con `ipotesi_versione` invece di `spec_versione`
(migrazione 004).

**Una run sono tre righe, mai modificate:** la richiesta (`run`), la presa in carico (`run_presa`) e l'esito
(`run_esito`). La catena ha una voce `run` alla richiesta e una `run_esito` alla fine. Per la misura c'è anche la
voce `measure`, come nel registro, con:
- le metriche di `misura.misura()`;
- la versione del perimetro;
- `sotto_soglia` (dal 07/12/2026 la misura si legge contro i minimi di ogni destinazione del perimetro: è sotto
  soglia solo se le manca tutte; `sopra_per` e `mancati_per_destinazione` dicono il resto; si dice, non si uccide);
- `da_guardare`.

**Tetto mensile della misura:** conta le idee la cui prima misura cade nel mese, per catena. Rimisurare
un'idea non è uno sguardo nuovo.

**Il lavoratore** è un thread nel servizio (`LAB_WORKER=0` lo spegne) e prende una run alla volta. Per ogni run:
1. prepara i CSV (`lab/dati_lake.py`);
2. lancia `python -m lab.esecutore` in un processo con un ambiente ridotto: niente `DATABASE_URL`, niente token,
   memoria limitata da `LAB_RUN_MEMORIA_MB` (6144), tempo da `LAB_RUN_TIMEOUT` (1800 s);
3. salva l'esito con il commit del motore, l'impronta dei dati (nome, dimensione, sha256), i parametri usati
   e le metriche.

I report `.xlsx` di S1 (x1 e x10) e IS entrano come report del motore, con le regole della fase 3.

Una run presa e mai finita diventa "interrotta" dopo il timeout.

**Sicurezza del codice caricato.** L'agente carica Python che il servizio esegue, quindi ci sono due difese.
1. **Controllo prima di eseguirlo** (`strategie.controlla_python`):
   - import solo di moduli di calcolo;
   - nessun nome o attributo in `NOMI_VIETATI` (`sys`, `os`, `io`, `modules`, `environ`, `open`, `eval`…),
     nemmeno dentro `from … import`;
   - niente attributi che iniziano con `_`, tranne `self._x`, e niente dunder.

   Chiude le fughe come `statistics.sys.modules` o `collections._sys`, che hanno un test ciascuna.
2. **Esecuzione come utente `strategia`, senza privilegi**, quando il servizio gira come root (il container).
   - L'utente nasce nel Dockerfile. Senza quell'utente, da root, il codice non si esegue.
   - Il processo non legge l'ambiente del servizio (`/proc/1/environ`: `DATABASE_URL`, token), non ha i segreti
     nel suo ambiente e ha memoria limitata (`RLIMIT_AS`, impostato dall'esecutore prima di caricare la strategia).

**Resta aperto:** la rete. Il processo della strategia può raggiungere datalake sulla rete privata, e il `PUT` dei
CSV di datalake non ha autenticazione: un codice malevolo potrebbe riscrivere `NQ_1min.csv`. Il controllo del
codice rende la cosa difficile, ma non è una sandbox completa.

**Lo S1 non si tara.** Guarda gli ultimi giorni di dati, che sono OOS: i parametri modificati vengono rifiutati
per tutti, e l'agente vede di ogni run solo quanti trade.

L'esecutore fa quello che fanno `esegui.gira()` e `misura.misura_strategia()`, con la strategia caricata
dal testo nel DB. Il motore (`motore.py`, `dati.py`, `report.py`, `misura.py`) è lo stesso e non si tocca.

**Dati:**
- su Railway, `DATALAKE_URL=http://datalake.railway.internal:8080`: `HEAD` per l'ETag, `GET` solo se è cambiato
  (endpoint aggiunto in datalake);
- in locale, i CSV si mettono in `LAB_DATI/multicharts/`;
- `LAB_DATI` va su un volume (es. `/data/lab-dati`), altrimenti si riscarica tutto a ogni deploy.

| Endpoint | Accesso |
|---|---|
| `POST /api/strategie/{slug}/run` `{tipo, parametri?, codice_versione?}` | token (agente: misura e s1) |
| `GET /api/strategie/{slug}/run`, `GET /api/run/{id}` | token; all'agente niente metriche di misura e IS, niente report e dati |

## Fase 5a (29/11/2026): giudizi e verdetti

**Gli stessi giudici di `lab.py`.**
- `check_report.py`, `prop_sim.py` e `gate_marginale.py` sono copiati identici in `lab/giudici/`; un test fallisce
  se cambiano in multicharts e non si ricopiano.
- La logica che stava dentro `lab.py` è portata in `lab/giudice.py`: lettura della SPEC (via, k), soglia t
  per il k, controlli dello Stage 1, vie A, B e A|B, regole del verbale.
- Le misure le fanno le copie; le soglie vengono dalla versione di `pipeline_prop`.

**Test d'oro:** gli 11 verdetti s1, is e oos scritti in `multicharts/strategies/*/verdicts/` (OBO,
First5PreOpen, VaultBreak v8, VWAP_Pullback ADX), rifatti sugli stessi report, danno lo stesso esito dello
script, la stessa via e gli stessi n, t e DD.

**Due passi, come in `lab.py`:**
1. `giudica` salva il **giudizio**: report, SPEC, opzioni, versioni, sha dei giudici, esito dello script,
   metriche, preliminari, avvisi, testo;
2. `verbale` salva il **verdetto**: l'esito dello script, oppure invalido o sospeso con una nota, e bug per lo s1.

**Regole:**
- **Ordine delle fasi:** is dopo s1 passato, oos dopo is passato.
- **Un verdetto per fase:** un solo passa o non passa (invalido e bug lasciano rigiudicare).
- **OOS una volta sola.** Un OOS invalido già visto, o l'OOS di una sorella, danno l'avviso di verdetto asimmetrico.
- **SPEC:** tutti i verdetti stanno sulla stessa versione della SPEC, e `blocca_spec` rifiuta una SPEC nuova dopo
  un verdetto, perché è una variante.
- **k della famiglia:** radice e discendenti via `madre`; una variante è un insieme distinto di input della
  strategia nei report IS (chiavi di piattaforma e di finestra escluse).
- **DD dell'IS:** l'OOS via A lo prende dal giudizio IS.
- **Preliminari:** un preliminare NO obbliga a invalido.
- **Cimitero:** una fase non passata manda la strategia al cimitero, cioè DEBUNKED e niente nuovi giudizi, senza
  un'uccisione inventata. Riaprirla è un'ipotesi nuova con `madre`.
- **Stato:** l'OOS passato fa VALIDATED; LIVE arriva con il book (fase 5b). *(Superato il 02/12/2026: vedi «Niente stato di giudizio».)*

**Il ruolo giudice** (`LAB_TOKEN_GIUDICE`):
- vede report, trade, metriche, dossier e note;
- giudica e scrive il verbale;
- non crea idee, non scrive SPEC o codice, non carica report, non chiede run e non cambia impostazioni.

Chi vede i numeri lo decide un solo predicato, `auth.vede_numeri`. L'agente vede dei giudizi solo fase ed esito.

| Endpoint | Accesso |
|---|---|
| `POST /api/strategie/{slug}/giudizi` `{fase, report_id, report_x10_id?, entrata?, max_giorno?, flat?}` | mario, giudice |
| `POST /api/giudizi/{id}/verbale` `{esito?, nota?}` | mario, giudice |
| `GET /api/strategie/{slug}/giudizi`, `GET /api/giudizi/{id}` | token (agente: solo fase ed esito) |

## Fase 5b (29/11/2026): book, OOS dal motore, replica, LIVE

*(Superato il 02/12/2026: il gate marginale non è più un giudizio. Lo calcola la prova d'ingresso contro il book
in vigore, vedi «Le destinazioni»; la fase `book` dei giudizi è stata tolta.)*

**Il gate marginale (fase 3b).** `POST /api/strategie/{slug}/giudizi` con `fase: "book"`, l'OOS della candidata
(`report_id`, `micro`) e il book di riferimento (`book: [{report_id, micro, costo_report?, costo_micro?}]`), come
`lab.py giudica book --book ... --cand ...`.
- **Esecuzione:** la copia di `gate_marginale.py` gira in un processo a parte, con `prop_firms.ini` generato
  dalla versione di `prop_eval` (riletto da `prop_sim.leggi_prop()` dà le stesse regole dell'originale: test)
  e con soglia Δ iid, simulazioni, seme e prop presi da `pipeline_prop`. Il codice del giudice non si tocca.
  Circa 5 secondi.
- **Verdetto:** l'esito lo danno le soglie di `pipeline_prop` sui numeri che stampa il giudice. Se differiscono
  da quelle del codice, il giudizio lo segnala.
- **Test d'oro:** i tre book reali (OBO, First5PreOpen, VaultBreak v8) danno gli stessi Δ iid, Δ contiguo,
  giornata peggiore ed esito dei verdetti di multicharts.
- **Stato:** il book passato porta a LIVE. *(Superato il 02/12/2026: vedi «Niente stato di giudizio».)*

**I due cancelli** (`lab/cancelli.py`, migrazione 027; valgono per le richieste nuove):
- **Troncamento.** misura, s1, is, griglia, ritardo e oos partono solo se l'ultima meccanica intera (senza
  `--giorno`, sul periodo del perimetro in vigore) di quella versione di codice python, **chiesta con gli stessi
  parametri**, ha il troncamento «passa». La meccanica si lancia sempre. Un «fallisce», con qualunque parametro,
  ferma la versione: si corregge il codice. Il «non verificabile» si supera solo con la deroga di Mario
  (`deroga-troncamento`), legata a quella run, con il motivo, nella catena. Con una meccanica in coda si aspetta.
- **Revisione critica.** La run OOS vuole il codice e la SPEC in vigore, una run `is` fatta su quel codice con gli
  stessi parametri, e l'ultima revisione registrata (`revisione-registra`) senza errori dimostrati aperti; si
  ricontrolla quando la run parte dalla coda. Il report OOS di MultiCharts la vuole (anche sull'EasyLanguage) se è
  lui ad aprire l'OOS, non quando replica quello del motore. Il report `book` (solo trade
  dell'OOS) passa dallo stesso cancello quando non c'è ancora un report OOS né l'OOS del motore.
- Un rifiuto non lascia righe, non occupa posti nel tetto e non è uno sguardo.

**Quante idee provate** (28/12/2026). Accanto a «sopra i minimi» (scheda della strategia nel desk; `mostra`,
`run --attendi` e `run-leggi` nel client) ci sono, per il mese di quella misura, le idee misurate e quante sono
passate. Misurate: le idee della stessa catena con almeno una misura finita (voce `measure`) nel mese (UTC); ogni
slug conta una volta anche se rimisurato, una variante è un'idea a sé, una run di misura in errore non conta (il
tetto mensile invece conta le richieste). Passate: fra quelle, chi ha almeno una misura del mese sopra i minimi di
almeno una destinazione, con il perimetro di quel giorno. È solo informazione (con tanti tentativi qualcuna passa
per caso): nessuna soglia cambia. Il conto si fa in lettura, `lab/run.misurate_e_passate`; lo vede chi vede i numeri.

**L'OOS dal motore** (`run` di tipo `oos`):
- è il passo di pipeline: solo dopo l'IS passato, una volta sola. Il server rifiuta la run se:
  - c'è già un OOS giudicato;
  - c'è già un report OOS, anche di MultiCharts (la replica va dal motore a MC, non al contrario);
  - c'è già una run OOS in coda, riuscita, o finita in errore dopo aver calcolato le metriche (l'OOS è stato
    visto). Un errore prima del calcolo, come i dati o un'eccezione della strategia, si può rifare;
- lo chiedono solo Mario e il giudice;
- finestra: da `oos_dal` all'ultimo giorno completo dei dati.

**La replica** (`POST /api/giudizi/{id}/replica {report_mc_id}`, `lab.py replica`):
- confronta il report MultiCharts con quello del motore di un giudizio già verbalizzato: almeno il 90% dei
  trade di MC ritrovati (ora d'ingresso e lato) e il netto in punti entro il 10%, sui giorni coperti da tutti e due;
- una replica "non ok" ferma la strategia: lo stato riporta `ferma`.

## Fase 7 (29/11/2026): le skill e gli agenti sul Lab

**Il client** `lab/cliente.py` sostituisce `ricerca` e `multicharts/docs/lab.py` per le strategie del Lab.
- Usa solo la libreria standard, quindi le skill lo lanciano con il `python3` del Mac:
  `python3 backtest-engine/lab/cliente.py --ruolo mario|agente|giudice <comando>`. Il ruolo è obbligatorio:
  senza un default, un agente che lo dimentica riceve un errore invece della vista di Mario.
- I comandi sono nel suo docstring (`--help`): `stato`, `cerca`, `idea`, `mostra`, `documento`, `leggi`,
  `blocca`, `codice`, `esporta`, `run`, `report`, `giudica`, `verbale`, `giudizi`, `replica`, `uccidi`,
  `annota`, `impostazione`, `verifica`.

**Chi usa quale ruolo:**
- `/ricerca` e `/lab` (il desk): `mario`;
- ricercatore, critico e coder: `agente`. Il Lab non mostra loro misure, report, dossier, note e motivi;
- `lab-judge`: `giudice`.

È una regola che gli agenti seguono (`--ruolo`), non una sandbox: tutti i token stanno nello stesso ambiente.

**Cosa cambia nel flusso:**
- **L'ordine lo prova la catena.** L'ipotesi caricata prima della critica, la SPEC bloccata prima del codice e
  dei report: non serve più committare.
- **La cartella di lavoro** di un'idea è `research-engine/idee/<slug>/` (fuori da git).
- **Il dossier** si carica dallo stdin (`documento <slug> dossier -`) e non sta in un file che gli agenti leggono.
- **La meccanica** (come `meccanica.py`: conteggi, giorni e orari) è una run del Lab, perché i dati stanno lì;
  non conta nel tetto mensile.
- **Nuovi endpoint:**
  - `GET /api/cerca?q=` (al posto di `lab.py cerca`; all'agente niente dossier e note);
  - `POST /api/note` (il diario, al posto di `lab.py annota`);
  - il controllo della pre-registrazione al blocco della SPEC (via, k, varianti della famiglia, soglia t:
    al posto di `lab.py prereg`).
- **Le strategie vecchie** di `pipeline_status.json` restano su `lab.py` finché non si importa lo storico:
  una strategia vive in un posto solo.

**L'ambiente delle skill.** Si imposta nelle variabili di Claude Code, in `trading-lab/.claude/settings.local.json`,
che non è in nessun repo:

```json
{ "env": { "LAB_URL": "http://127.0.0.1:8010", "LAB_TOKEN_MARIO": "...", "LAB_TOKEN_AGENTE": "...",
           "LAB_TOKEN_GIUDICE": "..." } }
```

I token sono gli stessi del Lab (`mario-desk/locale/.env` in locale, le Variables su Railway). Se il Lab è su
Railway, `LAB_URL` è il suo dominio pubblico.

## Fase 8 (30/11/2026): lo storico di lab.py, e i numeri

**Dal 07/12/2026 i report .xlsx non sono più in `multicharts/strategies/`** (pesavano 800 MB tra cartella e storia git):
stanno nel Lab (`report.xlsx`). Resta `multicharts/strategies/report_nel_lab.tsv` (percorso, sha256, nel Lab sì/no), e
chi li leggeva (questo import, i test d'oro dei verdetti, prova d'ingresso e simulatore nei test) passa da
`lab/archivio.py`: il file sul disco se c'è, se no il database del Lab per sha256, in sola lettura (`LAB_ARCHIVIO_URL`, o
il Postgres del compose locale con `PG_PASSWORD` di `mario-desk/locale/.env`). Sei file dell'elenco (run non validi) non
sono nel Lab: si elencano, non si leggono. La storia completa con gli .xlsx è in `~/Documents/trading-lab-backup/`.

```bash
DATABASE_URL=... uv run python -m lab.storico --prova     # il piano: cosa entra, file per file, e da dove vengono i numeri
DATABASE_URL=... uv run python -m lab.storico             # l'import (rilanciabile: salta le strategie già dentro)
```

**Il manifesto.** `MANIFESTO` in `lab/storico.py` dice a mano, per ogni voce di `pipeline_status.json`:
- slug e madre (le famiglie, che il k della via B conta);
- cartella, SPEC, EasyLanguage, Python del motore, checklist;
- lo stato: DriftPullback e Overnight Bias ORB LIVE (il book), VaultBreak v8 VALIDATED (fuori dal book), le
  altre DEBUNKED. È una decisione di Mario e non si ricava dagli stadi *(dal 02/12/2026 conta solo DEBUNKED,
  cioè uccisa: il resto lo dicono il book e le prove d'ingresso storiche)*;
- `rapp`: il report IS e OOS che lab.py aveva giudicato, quello di cui l'elenco mostra i numeri.

**Entrano i numeri, non i log.**
- La catena `storico`, in sola lettura: niente documenti, codice, report, run o giudizi nuovi, solo note e
  uccisione; un nuovo tentativo è un'idea nuova con `madre=`. Un'eccezione sola (09/12/2026): il Python del
  motore, che serve al modello in avanti, entra con `python -m lab.python_storico <slug> --da <chiave>` (`--prova`
  per vedere la replica senza scrivere) solo se ritrova i trade dei report MultiCharts rappresentativi (l'IS sempre, l'OOS
  se c'è: una variante sola, dal 15/12/2026), fino in
  fondo: 90% dei trade e netto entro il 10%. La voce `codice` porta l'esito per report. La voce `importata` porta stato, stadi e verdetti
  di lab.py, i rappresentativi, il commit di `pipeline_status.json` e il primo commit della SPEC. Le ore delle
  voci sono quelle dell'import: non si retrodata.
- I report `.xlsx` diventano report del Lab con i trade, segnati `importato`. La fase viene dal nome del file e
  si ricontrolla sulle date dei trade (un "IS" con i trade nel 2026 è uno S1). Quelli che il nome dice non
  validi (`BUG`, `non-valido`, `RANGE-CORTO`, `OOS_visto`, `NOcosti`) e le copie identiche restano fuori; gli
  IS fuori pre-registrazione entrano, perché il k li deve contare. L'OOS una volta sola vale solo per i report
  del Lab: lo storico ne ha due per strategia (base e variante).
- Log, csv, `.MCReport`, README, studi e verbali di lab.py restano in multicharts. `pipeline_status.json` è
  congelato: `lab.py` rifiuta i comandi che scrivono.
- Monday Long, viva, entra nel registro come `monday_long_mc`, figlia di `monday_long` (uccisa alla misura,
  quindi il suo IS è già stato visto sul motore): SPEC bloccata all'import (via B, k = 4), codice, checklist.

**I numeri** (`lab/numeri.py`), come il "representative run" del Lab Terminal del video: per ogni report N,
trade al giorno, PF, win rate, R:R, t della media, netto, media, max drawdown sulle chiusure, giorno peggiore,
periodo e netto anno per anno; 1 contratto, i costi sono quelli del report. Si calcolano dai trade una volta
(un report non cambia) e li vedono solo mario e giudice.
- `GET /api/strategie`: per ogni strategia `numeri` dei report rappresentativi (`s1`, `is`, `oos`): per lo
  storico quelli del manifesto, per il Lab quello dell'ultimo giudizio della fase o l'ultimo caricato (mai un
  ×10).
- `GET /api/strategie/{slug}`: `numeri`, e i numeri di ogni report.
- Client: `stato` mostra N, trade al giorno, PF, WIN e t dell'IS e dell'OOS; `mostra` i numeri di ogni report.
- Controllati contro lab.py: DPB IS 3.499 trade, WR 63,5%, t 3,01; OOS 1.439, WR 64,5%, t 1,86, DD $38.125.

**Il k di Trend Following.** Il Lab dà 6, perché gli 8 report IS hanno 6 combinazioni di input diverse
(`Symbol Name` non è un input). lab.py usava k = 4, la migliore di 4 strumenti.

## Pipeline generale (30/11/2026): costruzione e verifiche

*(Superato in parte il 02/12/2026: la costruzione resta com'è; la verifica prop è diventata la prova
d'ingresso contro il book in vigore («Le destinazioni»), e VALIDATED, LIVE e la messa in live sono stati tolti
(«Niente stato di giudizio»).)*

Decisione di Mario: una strategia si **costruisce** una volta sola, senza destinazione, e poi si **verifica**
per ciascuna destinazione. Dal 07/12/2026 neanche le idee di `/ricerca` hanno una destinazione: la ricerca si fa a
prescindere dal conto, e la misura dice per quali destinazioni passa i minimi.

**La costruzione** (impostazione `pipeline`: le finestre e i passi):
- SPEC bloccata → **s1**, la meccanica (passa o bug, i controlli dello Stage 1) → **IS** → **OOS**, una volta sola;
- IS e OOS sono `valido` se i preliminari tornano (simbolo, timeframe, date, costi), `invalido` se no. **Nessuna
  soglia di edge**: t, WR e il resto si stampano ma non si giudicano. Conseguenza: ogni strategia che passa lo
  s1 arriva a guardare il suo OOS (una volta sola, come prima).

**La verifica prop** (`verdetti.giudica_prop`, impostazione `verifica_prop`), dopo l'OOS valido. Passa:
- **da sola, via A**: il gate IS (`via_a`: t, WR, R:R) e il gate OOS (`gate_oos`, DD contro l'IS), i criteri
  di prima, oppure
- **con il book**: il gate marginale (Δ pass rate iid e contiguo, giornata peggiore entro il DLL, media OOS)
  contro gli OOS del book di riferimento, con il trade peggiore dell'IS entro `trade_peggiore_per_micro_max`.
  Anche una strategia senza edge passa, se alza il pass rate del book. La soglia t della via B (il k) non c'è più.

Passata (da sola o con il book) è **VALIDATED**. In **LIVE** la mette Mario (`POST /api/strategie/{slug}/live`,
client `live <slug> --nota`, `--esce` per toglierla): voce `live` nella catena, mai un verdetto. Una verifica si fa
una volta per strategia.

**La verifica live** (`verifica_live`): la bozza di pipeline_live, non ancora attiva. Le strategie risultano
"non verificate" per il live.

**Nessun verdetto manda al cimitero.** Una verifica che non passa scrive `prop: non passa` e la strategia resta
dov'è: le strategie le uccide solo Mario (`uccidi --passo user`). Il cimitero dei verdetti resta quello di lab.py,
per lo storico.

**Le impostazioni.** `pipeline`, `verifica_prop` e `verifica_live` nascono (migrazione 009, `lab.semina`)
dall'ultima `pipeline_prop` e `pipeline_live`, che restano per la storia e non prendono versioni nuove: i report,
le run e i giudizi di prima puntano lì (colonna `pipeline_tipo`).

**Cosa vede chi:**
- API e client: `giudica <slug> prop <oos> --micro M [--book ID:MICRO ...]` (`book` vale come `prop`);
  `stato` mostra `prop:` e `live:`;
- la scheda Lab: i badge S1 IS OOS │ PROP LIVE, e l'avviso "costruita: manca la verifica prop".

**I golden.** La catena di lab.py (`giudice.giudica_report`) resta e i test la confrontano come prima. Il book di
OBO contro l'OOS di DPB dà gli stessi numeri, ora come verifica prop: passa con Δ iid 2,9, Δ contiguo 6,5,
giornata peggiore −$1.104.

## Il simulatore delle prop (30/11/2026)

Mario sceglie le strategie, i micro, le prop e una finestra; il Lab gli dice come andrebbe il book e, se lo chiede,
quanto rende il conto funded. `lab/simulatore.py`, migrazione 010.

- **Le strategie**: una per riga, ciascuna con un report IS o OOS (di default il rappresentativo: l'OOS se c'è).
- **I micro**: le combinazioni esplicite (`2/1/1`) o la griglia dei micro di ciascuna (di default 0, 1, 2, almeno
  una accesa; al massimo 200 combinazioni).
- **Le prop**: le chiavi di `prop_eval` (di default quella di `verifica_prop`). `prop_firms.ini` e
  `prop_funded.ini` si generano dalla versione in vigore: la fonte delle regole è una sola, il Lab.
- **I costi**: la commissione del contratto intero si legge dal foglio Settings del report e si toglie; quella del
  micro viene dalla prop (`comm_rt`, per esempio MGC per l'oro; se il micro non c'è, `comm_micro_rt` con un avviso).
- **Il conto**: le copie identiche di `book_sim.py` (pass rate iid con l'intervallo al 95%, contiguo, edge zero,
  giorni al pass, $ per funded, netto, t, max DD, giornata peggiore, correlazioni) e, con `funded`, di
  `funded_sim.py` sulle combinazioni con il pass rate più alto (EV dei payout per conto, con la soglia di prelievo
  migliore, e l'EV a tentativo).
- **In background**, lo stesso lavoratore delle run (dopo le run), in un processo a parte; il risultato resta salvato
  con la richiesta (append-only: richiesta, presa, esito), si riapre e si confronta.
- **Non è un verdetto**: non cambia lo stato di nessuna strategia. Solo mario e giudice.

API `POST /api/simulazioni`, `GET /api/simulazioni[/{id}]`; client `simula --strat SLUG[:REPORT][=0,1,2] ...
[--micro 2/1] [--prop a,b] [--dal] [--al] [--sim N] [--funded [SEZIONE]] --attendi`, `simulazione <id>`,
`simulazioni`; nella scheda Lab la pagina **Simulatore**. Il test confronta il risultato con `book_sim.py`
lanciato a mano in multicharts sugli stessi report: stessi pass rate, stesso netto.

## L'export nel repo (30/11/2026)

Il bottone **ESPORTA NEL REPO** della scheda Lab (`lab/esporta.py`) scrive in `multicharts/lab/<slug>/`, per ogni
strategia nata nel Lab (dalla SPEC in poi): `SPEC.md`, l'ultimo EasyLanguage e l'ultimo Python con il loro nome,
`CHECKLIST_Stage1.md` e `stato.md` (stato, costruzione, verifiche, versioni: gli esiti, mai i numeri). È una copia
generata, solo dal DB verso git: si sovrascrive, non si modifica a mano. Scrive solo i file cambiati, e non tocca
quelli che non sono suoi. Il commit lo fa Mario. In locale la cartella è montata nel container (`LAB_EXPORT_DIR`,
`mario-desk/locale/docker-compose.yml`); dove non c'è, il bottone **ZIP** scarica lo stesso export.
API `GET/POST /api/export`, `GET /api/export.zip`, solo mario. Lo storico di lab.py non si esporta: è già in
`multicharts/strategies/`. I report no: la loro copia è il backup del DB.

## Le regole le dice il Lab (30/11/2026)

`GET /api/regole` (client `regole`, tutti i ruoli; `lab/regole.py`): le versioni in vigore delle impostazioni, le
regole fisse del codice (costruzione, OOS una volta, nessun cimitero automatico, dove gira lo decide Mario per
destinazione, blocco morbido sul book, conti e sentinella...), le soglie della costruzione e della prova
d'ingresso, lo stato della prova live, gli avvisi della sentinella e la tabella delle prop. Prende il posto
dei documenti di multicharts/docs (pipeline_semplice.md, prop_vs_live.md, factory_trading.md), tolti il 30/11/2026:
skill e agenti leggono qui, e una regola cambia solo con una versione nuova delle impostazioni.

Con loro sono stati tolti da multicharts/docs anche lab.py e gli originali dei giudici e dei simulatori: gli
originali ora sono `lab/giudici/` (LEGGIMI.md lì), e i file da cui sono nate le impostazioni (prop_firms.ini,
prop_funded.ini, pipeline_live.md, pipeline_status.json) stanno in `lab/semi/`, solo per seminare un DB nuovo e per i
test. I quattro documenti di `/ricerca` (desk_ricerca.md, come_scegliere_un_paper.md, cosa_uccide_le_strategie.md,
prompt_ricerca_strategie.md) sono nella skill, `.claude/skills/ricerca/`, fuori da git: multicharts/docs non c'è più.

## Strategie e versioni, e il book (01/12/2026)

Una **strategia** è il codice e l'idea (VaultBreak, Gold Asian Range); le sue **versioni** sono le righe del Lab
della stessa famiglia (la radice della catena di `madre` e le sue varianti): ognuna con la sua SPEC, i suoi input e
il suo grafico, i suoi report e verdetti. Le regole (SPEC bloccata, OOS una volta, un verdetto per fase)
restano sulla versione; le versioni sorelle si contano come prove sulla stessa idea (k), come prima.

- **Input**: dai settings del report rappresentativo (OOS, altrimenti IS, altrimenti S1): MultiCharts li scrive lì.
  Nel file EasyLanguage i default possono essere quelli di un'altra versione (VaultBreak base e v8 sono lo stesso
  `VaultBreak.txt`): gli input giusti sono quelli della versione.
- **Nome, sessione e fuso del grafico**: non stanno nei report. Li scrive Mario (`PUT /api/strategie/{slug}/versione`,
  tabella `scheda_versione`, append-only); senza scheda il nome è "base" per la radice e lo slug senza quello della
  radice per le altre (`vaultbreak_v8` → v8).
- **Il book** di una prop è l'impostazione `book`, versionata come le altre: prop, `deciso_il`, `attivo_dal` e
  `strategie: [{slug, micro}]`; le versioni e la prop devono esistere. La v1 è il book del 04/11/2026 (DPB 1 + Gold
  pct1 1 + Overnight Bias ORB 1 micro su LucidFlex 50k), scritta da `python -m lab.storico` insieme alle schede.
- **Gold pct1** è una versione a sé (`gold_asian_range_pct1`, madre `gold_asian_range`, nel book): la prima import
  l'aveva lasciata dentro la variante A, morta al gate marginale. Il suo OOS è visto (girato dopo quello della A).

Nel desk: la scheda Strategie raggruppa le versioni sotto la strategia; la pagina di una versione mostra le sorelle,
il grafico e gli input; il book in vigore sta nel tab **Prop** (prima nella scheda Book), che lo manda al
simulatore.

## Niente stato di giudizio (02/12/2026, decisione di Mario)

La costruzione non ha soglie di edge, quindi "VALIDATED" voleva dire solo "OOS fatto" e l'avrebbero preso quasi
tutte: **una strategia non ha più uno stato** (niente IDEA/TESTING/VALIDATED/LIVE, niente `verifiche`, niente messa
in live: tolti `strategie.metti_live`, `POST /api/strategie/{slug}/live` e `cliente.py live`). Restano i fatti:
- `passo`: fin dove è arrivata la costruzione (nata … spec bloccata, codice, s1, is, oos);
- `uccisa`: `{passo, ts, da}`, da Mario nel Lab (`da: "Lab"`) o al cimitero di lab.py (`da: "lab.py"`, le
  DEBUNKED dello storico); `ferma` (replica in MultiCharts non ok); i `verdetti` scritti; i numeri.

**Dove gira** una versione lo decidono i tab **Prop** (il book di una prop) e **Live** (il portafoglio) del desk,
ognuno con il suo stato per versione e la sua prova d'ingresso («Le destinazioni»). Le voci `live` già scritte restano
nella catena e non decidono più niente; nello storico `importata.stato` resta com'era scritto, e conta solo
DEBUNKED (uccisa).

## Le destinazioni: prova d'ingresso, esclusioni, blocco morbido (02/12/2026)

> **Dal 17/12/2026 questa sezione vale solo per il live.** La prop non ha più prove d'ingresso, stati delle
> versioni, esclusioni né blocco morbido: ogni prop ha il suo book (sezione «Un book per ogni prop», in fondo). Le
> prove prop già scritte restano nella tabella `ingresso` come storia (`GET .../prove` le legge ancora); le altre
> API della prop rispondono 422. Il calcolo di via A e gate marginale è in `lab/verifica_book.py`, senza scrivere
> niente, per la fase 2.

`lab/ingressi.py`, migrazione 012. Ogni destinazione (`prop`: il book di una prop; `live`: il portafoglio) dà a
ogni versione viva con un OOS uno **stato suo, calcolato** (mai scritto a mano), in quest'ordine:
- `esclusa`: Mario l'ha esclusa per quella destinazione, con una nota (tabella `esclusione`, vale l'ultima riga;
  si riammette con una riga nuova);
- `attiva`: è nel book in vigore (per il live: nel portafoglio, quando ci sarà);
- `pronta` / `non entra`: l'ultima prova d'ingresso, **contro il book in vigore**, passa / non passa;
- `da riprovare`: l'ultima prova è contro un book vecchio, o viene da lab.py (`storico`);
- `da provare`: nessuna prova.

**La prova d'ingresso** (tabella `ingresso`) è il calcolo della verifica prop, ma contro il book in vigore: passa
da sola con la via A, oppure se aggiunta al book ne alza il pass rate fuori campione (gate marginale) con il trade
peggiore dell'IS entro il limite. Soglie di `verifica_prop`, prop del book, costi di ogni versione (anche della
candidata) dal suo report e dalla prop, come nel simulatore. **Una per versione e per versione del book**: se il
book cambia si riprova. Accanto, `simulazioni_prima`: quante simulazioni avevano già incluso la versione (il
contatore; le simulazioni restano libere). Il live ha lo stesso schema, ma finché `verifica_live` è una bozza la
prova non si fa.

**Slippage e soglia OOS (07/12/2026), nel perimetro.** `mercati.<SIMBOLO>.slippage_tick_per_lato` per ogni mercato
(0 = spento per quel mercato), se no `costi.slippage_tick_per_lato` (0 = niente, come prima; vale anche per i simboli
fuori dal perimetro, come YM o EC dello storico): N tick per lato su ogni trade, uguale per ogni tipo di ordine (i trade dei report non dicono l'ordine; è lo Slippage
di MultiCharts). Si toglie in dollari quando il Lab valuta, i report restano come sono (`lab/slippage.py`): nella
misura della ricerca (`slippage_tick_per_lato` fra le metriche), nella soglia OOS e nel costo del micro della prova
d'ingresso e del simulatore (un decimo di quello del contratto intero), meno quello che il report ha già nel foglio
Settings. Per destinazione, `oos_errori_standard_min` e `oos_quota_eccesso_is_min` (null = nessuna soglia): la prova
d'ingresso misura l'OOS e l'IS della versione con lo slippage e rifiuta se l'OOS ha meno errori standard del minimo
o un eccesso sotto quella quota dell'eccesso dell'IS. La costruzione resta senza soglie (l'OOS è `valido`); la
soglia sta all'ingresso, e vale anche per le versioni dello storico. Per il live la soglia si scrive ma non si
applica finché non c'è la prova d'ingresso live. In `opzioni`: `costi` (con lo slippage e la versione del
perimetro) e `soglia_oos`. La via A di `verifica_prop` legge i report com'erano (senza lo slippage): lo slippage
pesa sul book e sul costo del micro.

**Il t al posto degli errori standard (08/12/2026), nel perimetro.** Gli errori standard dell'eccesso tengono fissi
vinto e perso medi: escono più alti del t della media per trade (in 75 report su 94, in mediana +17%; Gold Asian Range
OOS 4,04 contro 2,57). Per destinazione, accanto a `errori_standard_min` (ora facoltativo; almeno uno dei due):
`t_min` e `trade_min` (la misura, e l'IS nella prova d'ingresso: lo storico non passa dalla misura), `oos_t_min`,
`oos_trade_min`, `oos_quota_media_is_min` (la media per trade dell'OOS almeno quella quota della media dell'IS) e
`t_senza_migliori_min` (le code: il t senza il miglior 1% dei trade, almeno uno, deve stare sopra, in IS e OOS;
`misura.senza_migliori`). Le soglie presenti valgono tutte; quelle null no, quindi il v5 resta com'era. I pannelli
IS, OOS e MISURA mostrano il t senza i migliori e quanto del netto fanno.

**Blocco morbido sul book**: salvando un book, una versione che non c'era nella versione precedente vuole una prova
d'ingresso passata contro quella versione, oppure una `deroga` scritta sulla voce (`{slug, micro, deroga}`), che
resta come segno di "entrata senza criterio". Il primo book non ha un book di partenza ed è libero. L'errore è
`impostazioni.SenzaProva` (422, `errore: senza_prova`).

API (solo Mario): `GET /api/destinazioni/{prop|live}`, `GET .../prove[?slug=]`, `GET .../prove/{id}`,
`POST .../{slug}/prova {micro?, dal?, al?}`, `POST .../{slug}/esclusione {esclusa, nota}`. Client:
`destinazione`, `prova`, `prove`, `escludi`.

**Punto 3 (02/12/2026): lo storico e la vecchia verifica prop.** Il gate marginale di lab.py (stadio 8, il verdetto
`book` dello storico) è una prova d'ingresso `storico` (`lab.storico.prove_storiche`, rilanciabile; una riga per
versione, senza book del Lab, con gli stadi e l'origine): VaultBreak v8 risulta "da riprovare", DPB, Gold pct1 e
Overnight Bias ORB "attiva". `stato()` non mette più `book` tra i verdetti (restano s1, is, oos; il cimitero di
lab.py lo conta ancora). La verifica prop come giudizio non c'è più: tolti `verdetti.giudica_prop`, la fase
`prop`/`book` di `POST /api/strategie/{slug}/giudizi` e `giudica <slug> prop` del client; i giudizi `prop` già
scritti restano. I golden del gate (OBO contro DPB: Δ iid 2,9, Δ contiguo 6,5, giornata peggiore −1104) ora
passano dalla prova d'ingresso, con i costi dai report: stessi numeri.

## I conti (02/12/2026)

`lab/conti.py`, migrazione 013: i conti prop e live stanno nel Lab e prendono il posto di
`multicharts/live/conti.csv` e delle sue cartelle (importate il 02/12, cartella eliminata l'08/12/2026: resta nella
storia git di multicharts). Tabelle append-only:
- `conto` (id come le cartelle di prima, `AAAA-MM-GG_prop_book`; destinazione prop o live);
- `conto_versione`: il corpo versionato, l'ultima versione vale. Il corpo ha la prop (chiave di prop_eval,
  controllata) e la versione di prop_eval all'apertura, oppure il broker per il live; il numero del conto
  (Rithmic, per il collegamento a MultiCharts); il book con cui è stato aperto; le versioni e i micro; le date;
  l'esito (aperto, pass, fail, fail da confermare, funded, funded chiuso); trade, vinti, P&L, costo,
  attivazione, payout, nota. Aprire, aggiornare i numeri e chiudere sono versioni nuove, con la nota;
- `conto_file`: dashboard, ordini e log di MultiCharts, report del grafico, note, nel DB.
Ogni scrittura è una voce della catena `conti` (quarta catena, verificata con le altre; solo Mario la legge).

I totali: un conto conta come pass se l'eval è passata, anche se poi il funded è morto (pass rate sui conti
decisi); il P&L di un'eval non sono soldi, quelli guadagnati sono **payout − costo − attivazione**.

L'import da `multicharts/live` (`python -m lab.conti`) non c'è più: è servito una volta, il 02/12. API solo Mario: `GET /api/conti[?destinazione=]`,
`GET /api/conti/{id}`, `GET /api/conti/{id}/file/{file_id}`, `POST /api/conti`, `POST /api/conti/{id}
{corpo, nota, base_n}`, `POST /api/conti/{id}/file?nome=`. Client: `conti`, `conto`, `conto-file`. Desk: la
sezione Conti dei tab Prop e Live. Il saldo dal vivo viene dalla sentinella (sotto).

## La sentinella dei conti (02/12/2026)

La sentinella è un progetto a parte, `live-sentinel/` (gira sul VPS: il connettore MultiCharts, le regole, gli avvisi
Telegram, il diario). Qui c'è la parte del Lab (`lab/sentinella.py`, migrazioni 014, 015 e 016), che comanda. Dal
05/12/2026 i dati passano dal **bridge VPS-Mac su Railway** (`live-sentinel/bridge`, PIANO-LIVE fase 0a), non più da
cartelle Syncthing:
- **le regole verso il VPS:** `regole.json`, caricato sul bridge (`PUT /regole`), generato dai conti aperti (eval o funded) che hanno il numero
  del conto: le eval con le regole della prop alla versione di prop_eval dell'apertura (MLL, trailing, lock, DLL,
  target, max micro) e il picco del trailing (`picco_usd` del conto, se corretto a mano); funded e live senza
  regole di prop (solo dati e file fermo); e le soglie degli avvisi (`sentinella.AVVISI`: attenzione sotto il 50%
  del margine rimasto, pericolo sotto il 25%, fermo dopo 120 secondi senza dati), che sul VPS vincono sulla
  config. Si carica solo quando il contenuto cambia (`generato_il` a parte; anche dopo un riavvio del Lab);
- **il diario dal VPS:** le righe che la sentinella ha mandato al bridge → `sentinella_riga` (una riga del diario,
  una riga, con la stessa chiave di prima: il file `AAAA-MM-GG/diario_...jsonl` e il numero della riga). Il Lab chiede
  quelle dopo l'ultimo `seq` preso da quell'archivio del bridge (`sentinella_cursore`, migrazione 016; il `seq` di
  ogni riga in `sentinella_riga`, 015); così il bridge sa cosa può cancellare (dopo 30 giorni). Se il volume del
  bridge si perde, l'archivio ha un nome nuovo: il Lab riprende da capo (le righe che ha già non rientrano) e
  ricarica le regole;
- **il dal vivo:** l'elenco dei conti ha `dal_vivo` (ultima foto: equity, limite, distanza dal MLL, picco), `GET
  /api/sentinella` l'ultimo battito e gli avvisi, `GET /api/conti/{id}/sentinella` foto e avvisi del conto;
- **la spia BRIDGE del desk:** `GET /api/bridge` (solo mario) chiede `/stato` al bridge e dice cosa non va: il
  bridge non risponde, il VPS non manda righe da 5 minuti (il battito è ogni minuto), un `_recent.csv` non arriva da
  3 ore a Globex aperto, il thread del Lab non riesce a prendere il diario.

Con `LAB_BRIDGE_URL` e `LAB_BRIDGE_TOKEN` (il token del Mac) il Lab lo fa ogni 15 secondi in un thread suo; se il
bridge è giù riprova, senza fermare niente. A mano: `python -m lab.sentinella`. I test usano il bridge vero, servito
da uvicorn su una porta locale; quello di fondo fa il giro intero con la sentinella vera di `../live-sentinel` e il
suo trasporto: regole Lab → bridge → VPS, connettore finto di MultiCharts, diario VPS → bridge → Lab.

## L'export del database (05/12/2026)

Una copia di tutto Postgres. A mano: il bottone ESPORTA in **Settings** del desk (l'ingranaggio in alto a destra), o
`python -m lab.esporta_db --cartella DIR` (`lab/esporta_db.py`, solo Mario):
- `pg_dump --format=custom` (compresso); il file si tiene solo se `pg_restore --list` lo legge e ha dei dati, prima è
  un `.tmp` che sparisce se qualcosa va storto; uno alla volta;
- in locale va in `LAB_BACKUP_DIR` (nel compose la cartella del Mac `~/Documents/trading-lab-backup`, o
  `LAB_BACKUP_HOST_DIR`), con nome `lab_AAAA-MM-GG_HHMMSSZ.dump` (ora UTC); senza cartella (Railway) si scarica;
- la password passa a pg_dump nell'ambiente, non sulla riga di comando (che l'utente `strategia` potrebbe leggere);
- fuori resta solo la cache delle barre (`LAB_DATI`), che il Lab riscarica dal datalake.

API: `GET /api/db/export` (cartella, montata, gli export fatti), `POST /api/db/export`, `GET /api/db/export.dump`
(senza cartella), `GET /api/db/export/{nome}` (un export della cartella, da scaricare). L'immagine del Lab ha il
client di Postgres (Debian trixie: 17): un pg_dump più vecchio del server non esporta.

### Il backup automatico (28/12/2026)

- **Dove**: `LAB_BACKUP_AUTO_DIR`; nel compose la cartella `trading-lab-backup` di iCloud Drive
  (`~/Library/Mobile Documents/com~apple~CloudDocs/trading-lab-backup`, o `LAB_BACKUP_AUTO_HOST_DIR`). Se manca
  quando il contenitore parte, la crea Docker; se la si cancella a Lab acceso il backup fallisce, e anche ricreata la si
  ritrova solo dopo `docker compose restart lab`. Il caricamento nel cloud lo fa macOS, e dal
  Lab non si sa se è avvenuto.
- **Quando**: se l'ultimo automatico nella cartella ha più di 24 ore, appena il Lab è acceso. Lo fa il lavoratore
  delle run (`lab/run.py`), fra un lavoro e l'altro: mai insieme a una run o a una simulazione, e una coda lunga lo
  rimanda al più fino alla fine del lavoro in corso. Intanto le run nuove aspettano in coda (circa un minuto). Con
  `LAB_WORKER=0` non parte.
- **Come**: dump in locale, riletto per intero, copiato e confrontato; poi il nome finale
  `lab-auto_AAAA-MM-GG_HHMMSSZ.dump`. Uno alla volta, anche con il bottone (che intanto risponde «già in corso»).
  Dopo un fallimento riprova dopo un'ora.
- **Rotazione**: 7 giornalieri (gli ultimi 7 giorni che hanno un backup) e 4 settimanali; solo i file `lab-auto_…`,
  e solo dopo un backup riuscito. Fino a 11 file, circa 420 MB l'uno il 28/12/2026. I file che iCloud ha tolto dal
  disco contano lo stesso e non si riscaricano.
- **Esiti**: `LAB_BACKUP_STATO` (nel compose `/data/backup-auto.json`). Settings del desk avvisa se l'ultimo
  tentativo è fallito, con il motivo, o se l'ultimo riuscito ha più di 2 giorni. Il desk non avvisa fuori da lì.

**Ripristino**, in un database nuovo (prima di toccare `lab`, si prova su un altro nome):

Un automatico: nel Finder, se ha l'icona della nuvola, «Scarica ora» (da terminale `brctl download <file>`); poi gli
stessi comandi, con il suo percorso.

```bash
docker cp ~/Documents/trading-lab-backup/lab_<data>.dump trading-lab-postgres-1:/tmp/r.dump
docker exec trading-lab-postgres-1 sh -c 'createdb -U lab lab_ripristino && \
  pg_restore -U lab -d lab_ripristino --no-owner --exit-on-error /tmp/r.dump'
```

Il formato custom crea i trigger append-only dopo aver caricato i dati, quindi non bloccano il ripristino. Per
rimetterlo al posto di `lab`: fermare il Lab (`docker compose stop lab`), `dropdb -U lab lab`, `createdb -U lab
lab`, lo stesso `pg_restore` su `lab`, poi `docker compose start lab`. Provato il 05/12/2026 sul primo export (391
MB, 36 secondi): le 24 tabelle con gli stessi conteggi e le quattro catene valide, con lo stesso ultimo hash.
Riprovato il 28/12/2026 (422 MB, 25 secondi, Postgres 17.12): 37 tabelle con gli stessi conteggi, cinque catene e le
impostazioni valide. Dopo il ripristino si controlla con `GET /api/verifica`.

## Il modello in avanti (09/12/2026, fase 1 del piano del live)

`lab/modello.py`, tabelle in `migrazioni/017_modello.sql`. Ogni strategia del book rifatta dal motore sui dati
nuovi, dal giorno in cui è entrata nel book: i suoi trade sono il modello contro cui le fasi 2 e 3 confrontano i
conti.

- **Le voci** vengono dalla storia del book: un modello per strategia, versione del python e ingresso nel book
  (`attivo_dal`, o `deciso_il`, della prima versione che la contiene). Se una versione del book la toglie, il
  modello si ferma il giorno prima. Il Lab legge il book, non lo scrive.
- **Un giro** rifà tutto da `dal` all'ultimo giorno completo dei dati, nel processo separato delle run (tipo
  `modello` dell'esecutore), con i parametri di default del codice. Il thread `lab-modello` controlla ogni 10
  minuti l'impronta dei dati di ogni strategia e rifà il giro solo se è cambiata (o se è cambiato il book). A mano:
  `python -m lab.modello [--forza]`.
- **Il passato non cambia in silenzio:** un trade chiuso nel giro prima che ora manca, è nuovo o ha uscita, quantità
  o punti diversi fa l'esito `cambiato`, con la lista. Il confronto è sui punti: a ogni rollover i contratti continui
  aggiustati spostano i prezzi, non i punti. La finestra finisce alla mezzanotte di Chicago (nell'orologio della
  strategia). Il desk (Paperlab, Strategie) rifà il confronto in lettura su tutti i giri segnati, così il cambiamento
  resta visibile dopo i giri `ok`. Le chiusure provvisorie del vecchio calcolo (posizione notturna chiusa `EOD`
  all'ultima barra, prima del 28/12/2026) sono elencate a parte e non fanno `cambiato`; i giri salvati non si toccano.
- **Crudo:** prezzi e punti, senza costi né slippage (li mettono le fasi che confrontano, con il perimetro). La
  posizione ancora aperta all'ultima barra sta nel giro (`aperti`), non tra i trade.
- **La replica:** il modello dice se il python ha una replica di MultiCharts registrata nel Lab (VaultBreak v8 sì,
  con `lab.python_storico`). Sul python che c'è già si registra dopo con `cliente.py replica-python <slug>` (ruolo
  mario o giudice): il Lab gira il motore contro i report MC IS e OOS rappresentativi e scrive una voce
  `replica_python` con esito, autore e ora, senza versione né modello nuovi e senza toccare verdetti o passi.
- **Tornare indietro col python dello storico:** `python -m lab.python_storico <slug> --torna-a <versione>` rimette
  in vigore il testo di una versione già entrata (come versione nuova: la storia non si cancella).
- **VaultBreak v8:** nel Lab è intraday e il motore chiude a fine sessione; in MultiCharts tiene la posizione nei
  festivi a sessione corta (circa 8 trade su 1.607 nel backtest). Nelle fasi 2 e 3 sono differenze note.
- API: `GET /api/modello` (ogni modello con l'ultimo giro), `GET /api/modello/giro/{id}/trade`. Sola aggiunta.

## Il dal vivo contro il backtest (09/12/2026, fase 3 del piano del live)

`lab/dal_vivo.py`, tabella in `migrazioni/018_dal_vivo.sql`, API `GET /api/dal-vivo/prop`, sezione "Dal vivo" del
tab Prop. Per ogni strategia del book in vigore, i trade del modello in avanti contro i percorsi ricampionati del suo
OOS (lo stesso della prova d'ingresso), in dollari per 1 micro con i costi della prop del book e lo slippage del
perimetro, come il simulatore.

- **Ultimi N trade** (10, 20, 30, 50, 100): somma dal vivo, 5°, mediana, 95° e percentile; percorsi a blocchi di
  trade consecutivi.
- **Drawdown:** quello attuale dall'ultimo massimo contro il drawdown massimo dei percorsi lunghi quanto il dal vivo
  (si rientra quando recupera); linee d'avviso e critica.
- **Una sana:** sugli stessi percorsi, la quota dei passi che finirebbero in avviso o in critica.
- **Ventaglio:** percorsi a blocchi di sessioni su tutti i feriali (anche senza trade), 5°-95°, 25°-75°, mediana.
- **Stato:** rodaggio, buona, avviso, critica, con `destinazioni.prop.stati` del perimetro (`schemi.StatiDalVivo`,
  senza default: si scrivono prima di partire). Senza soglie, numeri e nessuno stato.
- Una riga per (giro, perimetro, book), in sola aggiunta, con un seme fisso: si calcola nel thread del modello dopo
  ogni giro e quando cambiano perimetro o book.

## Il simulatore: conto personale e prop più leggibile (09/12/2026, fasi 5 e 5b del piano del live)

- **Conto personale** (`modo: "personale"`, tab Live): `lab/giudici/rovina_sim.py`. Il book a ×1 (una sola
  combinazione di micro) ricampionato in percorsi di 12 mesi di feriali a blocchi di 5; size da ×1 a `size_max` sugli
  stessi percorsi. La rovina è un drawdown di `rovina_pct` del conto, dal saldo più alto o iniziale, nel punto peggiore
  dentro la giornata; il conto in rovina chiude allo stop. Per size: rischio di rovina, 12 mesi tipici, caso brutto e
  buono (1 su 20), quota in perdita, drawdown peggiore tipico, margine; la size più grande sicura e il conto minimo per
  ×1. Le commissioni sono quelle scritte nella richiesta (`commissione_micro_rt`), più lo slippage del perimetro.
- **Prop:** per ogni combinazione gli scenari della giornata (`book_sim.scenari`) e la proposta (`book_sim.proposta`);
  il funded con le regole, la proposta e i payout passo per passo (`funded_sim.misura`).
- Il contatore delle simulazioni accanto alla prova d'ingresso è per destinazione: prop le simulazioni delle prop,
  live quelle del conto personale (`ingressi.simulazioni_con`).

## La robustezza (09/12/2026, fase 6 del piano del live)

`lab/robustezza.py`, `GET /api/strategie/{slug}/robustezza` (Mario e giudice), il pannello ROBUSTEZZA nella
pagina della versione. Solo l'IS. Informativa: non ferma la prova d'ingresso.

- **Controlli 1-6, senza griglia**, sui trade dell'IS di riferimento (per 1 contratto, con lo slippage del
  perimetro): costi ×2 e ×4 (commissione del report + slippage), profit factor senza i 5 trade migliori,
  permutazione del segno (5.000, seme fisso), anni dell'IS, DSR (Bailey e López de Prado) con le prove = versioni
  della famiglia × punti della griglia.
- **Controlli 7-11, con la run `griglia`** (migrazione 019): gli intervalli nel blocco
  ```` ```griglia {"Input": [v1, v2, ...]} ``` ```` della SPEC bloccata, al massimo 200 punti, sull'IS. Parametri
  vicini (a un passo in ogni input), quota della griglia in guadagno, walk-forward a finestra crescente anno per
  anno (pseudo-OOS dentro l'IS), i suoi segmenti in fila, PBO con la CSCV su 10 blocchi di mesi.
- **Le soglie** nel blocco opzionale `robustezza` del perimetro; senza, i numeri senza esito.

## Il ritardo di una barra

La run `ritardo` (`ritardo.py`, migrazione 026): l'IS rigirato con gli ingressi una barra dopo, accanto all'IS
com'è, sulle stesse barre e con gli stessi costi e slippage. Mario e giudice (all'agente niente, neanche il numero
di trade), solo dopo l'IS valido, senza parametri. Informativa: nessun report, nessun posto nel tetto, non è uno
sguardo nuovo, non è fra i controlli contati. Si legge con `run-leggi` e in fondo a `robustezza` (l'ultima fatta sul
codice in vigore).

- **Cosa si ritarda**: un ingresso che scatterebbe nella barra X lavora, con lo stesso tipo e prezzo, nella barra
  X+1 (mercato: apertura; this bar on close: chiusura; stop e limite: scatta se il prezzo è ancora lì o ci torna,
  altrimenti è perso). Conta da quando l'ordine scatta, non da quando è piazzato: vale anche per gli ordini ripetuti.
- **Cosa no**: uscite, SetStopLoss / SetProfitTarget, protezioni messe insieme all'ingresso; in un'inversione la
  chiusura è subito.
- **Ingressi persi**: sessione finita, o la strategia che intanto chiede a mercato di uscire o girarsi. Per gli
  ingressi a mercato in attesa la strategia vede la posizione come in orario (contatori della regola invariati), e
  gli stop e i limite che decide in quel momento si scartano: la barra d'ingresso vera ha solo le protezioni che
  aveva in orario.
- **Non verificabile** (nessun numero): posizioni per nome, scaling-in, gambe parziali, nessun trade, oltre un terzo
  degli ingressi perso per sessione o uscita già chiesta, errore della strategia.
- **Limiti**: una strategia che congela il prezzo d'ingresso alla prima barra tiene quello in orario; due ingressi
  scattati nella stessa barra diventano uno.

## Revisione critica e controllo negativo (solo client)

Due comandi di `lab/cliente.py`, senza niente di nuovo nel server:

- `revisione <slug> [--togli]` (mario, giudice): il pacchetto di `lab-revisore` prima dell'OOS, in
  `.lab-revisione/<slug>/` nella radice di `trading-lab` (SPEC, codice in vigore, numeri del solo IS, robustezza,
  ritardo). Mai OOS, giudizi o diario; rifiuta un report con date nell'OOS. `--togli` la cancella.
- `controllo <run misura> --anni|--mesi|--giorni|--uscita|--date` (mario): il controllo negativo di /ricerca sui
  trade della misura già fatta, dentro il filtro contro il resto (data e ora di uscita). Non lancia run.

## Variabili

| Variabile | Cosa |
|---|---|
| `DATABASE_URL` | Postgres (su Railway la dà il plugin Postgres) |
| `LAB_TOKEN_MARIO` | token di Mario, almeno 32 caratteri |
| `LAB_TOKEN_AGENTE` | token degli agenti, diverso da quello di Mario |
| `LAB_TOKEN_GIUDICE` | token del judge di /lab (fase 5a), diverso dagli altri |
| `PORT` | la dà Railway (default 8080) |
| `DATALAKE_URL` | dove prendere i CSV a 1 minuto (`http://datalake.railway.internal:8080`); senza, solo `LAB_DATI` |
| `LAB_DATI` | cache dei CSV, su un volume (`/data/lab-dati`) |
| `LAB_WORKER` | `0` spegne il lavoratore delle run |
| `LAB_RUN_TIMEOUT`, `LAB_RUN_MEMORIA_MB` | limiti del processo di una run (1800 s, 6144 MB) |
| `LAB_BRIDGE_URL`, `LAB_BRIDGE_TOKEN` | il bridge VPS-Mac su Railway e il token del Mac: regole e diario della sentinella; senza, niente sentinella |
| `LAB_BACKUP_DIR` | la cartella degli export del database; senza, l'export si scarica |
| `LAB_BACKUP_AUTO_DIR` | la cartella del backup automatico; senza, non si fa |
| `LAB_BACKUP_AUTO_DOVE`, `LAB_BACKUP_STATO` | come il desk chiama quella cartella; il file con gli esiti |
| `LAB_PG_CLIENT` | la cartella di `pg_dump` e `pg_restore`, se non sono nel PATH (i test la usano per quelli finti) |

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

## Il portafoglio live e la prova d'ingresso live (09/12/2026, fase 7 del piano del live)

- **`verifica_live` non bozza** (schema `VerificaLive`): rischio, edge (solo lo spessore: il t e i trade sono quelli
  del perimetro per il live), `dal_vivo` (stati ammessi della fase 3), forward e scalini. `fragilita`,
  `fuori_campione` e `spegnimento` restano facoltativi, solo per leggere la bozza v1. Una verifica non bozza non ha
  valori da confermare.
- **`portafoglio_live`** (migrazione 020): conto, deciso_il, attivo_dal, strategie [slug, micro = size piena, scalino,
  deroga]. Il blocco morbido vale anche per la prima versione: una versione nuova vuole una prova d'ingresso live
  passata contro il portafoglio di partenza (v0 se non c'è) o una deroga scritta; lo scalino non supera quelli di
  verifica_live.
- **La prova d'ingresso live** (`lab/live.py`, `POST /api/destinazioni/live/{slug}/prova`): guardie come la prop, poi
  le soglie live del perimetro su IS e OOS, lo spessore dell'edge sull'IS (costo = commissione del report + slippage
  del perimetro), l'ultimo stato dal vivo, il bilancio di rischio sugli OOS del portafoglio a size piena più la
  candidata (percorsi a blocchi di 5 feriali, `rovina_sim`; P&L per micro con il costo della prop del book), la
  robustezza della fase 6 (informativa). Forward e costi fissi sono avvisi. Una prova per versione del portafoglio.

## Il Paperlab (10/12/2026, fase 8 del piano del live)

- **`lab/paperlab_genoma.py`:** la strategia del motore fatta di pezzi (vedi il docstring), caricata come testo
  dall'esecutore (tipo `paperlab`: un processo per mercato, le barre caricate una volta, ogni genoma dal suo giorno di
  nascita). Niente import del Lab.
- **`lab/paperlab.py`:** genomi (impronta dei geni normalizzati), giri, metriche per 1 micro con la commissione del
  micro della prop del book e lo slippage del perimetro, test sequenziale e stati, evoluzione, pin, ritiri, proposte e
  collegamento all'idea. Il thread del Lab fa i giri ogni 10 minuti quando cambiano i dati e una generazione per
  giorno di dati nuovo; `python -m lab.paperlab [--forza]` a mano.
- **Tabelle** (migrazione 021, sola aggiunta): `paperlab_genoma`, `paperlab_generazione`, `paperlab_giro`,
  `paperlab_risultato`, `paperlab_segno`; la catena `paperlab` (generazioni e proposte, senza P&L, solo Mario).
- **API (solo Mario):** `GET /api/paperlab[?ritirati=true]`, `GET /api/paperlab/{id}`, `POST /api/paperlab/evolvi`,
  `POST /api/paperlab/{id}/segno` (pin, unpin, ritiro), `POST /api/paperlab/{id}/proponi`,
  `POST /api/paperlab/proposte/{id}/collega`.
- **Il k della famiglia:** `verdetti.k_famiglia` aggiunge i genomi provati di una proposta collegata all'idea.

**Tre regole del 28/12/2026.**
- Modello in avanti: se i dati finiscono a metà seduta, la chiusura di fine sessione all'ultima barra non è un trade
  chiuso ma una posizione aperta (`esecutore._aperti_a_fine_dati`: la seduta è finita se il primo minuto dopo il
  taglio arriva più di 30 minuti dopo). Backtest, misure, repliche e Paperlab non cambiano. I giri salvati restano.
- Paperlab: i dati sono «vecchi» secondo `lab/freschezza.py` (weekend, Capodanno, Venerdì Santo, Natale, 6 ore di
  margine).
- Strategie: la riga dice se la replica di MultiCharts manca o non torna; giudizio e conti non cambiano.

## I trade reali (10/12/2026, fase 2 del piano del live)

- **`lab/trade_reali.py`:** i fill della sentinella (righe `fill` e `posizioni_iniziali` in `sentinella_riga`)
  attribuiti alle strategie del conto con l'ultimo giro di ogni modello in avanti. Si calcola alla lettura: nessuna
  tabella. Esiti, stati e limiti nel docstring.
- **API (solo Mario):** `GET /api/conti/{id}/trade`.
- **Conti di prova:** `prova: true` nel corpo del conto (un demo): guardato dalla sentinella, fuori da `totali`.

## Un book per ogni prop (17/12/2026)

Decisione di Mario: oggi un book solo valeva per tutte le prop; ora **ogni prop ha il suo book**, creato solo per le
prop che sceglie (le altre: «nessun book»). Ogni chiave di `prop_eval` è una prop, varianti comprese; una strategia può
stare in più book.

- **`impostazione.chiave`** (migrazione `023_book_per_prop.sql`): colonna *generata* dal corpo (per `book` è
  `corpo.prop`, per gli altri tipi `''`), nella chiave primaria e nei vincoli di hash e prev. Una catena firmata per
  prop, ognuna da v1, con il suo `base_versione`. Nessun UPDATE: il `raw` firmato delle versioni 1 e 2 (lucidflex_50k)
  non cambia e `verifica()` passa su tutte le catene (`verifica(conn, "book")` senza chiave le controlla tutte).
  `run` punta alla versione con la chiave (`impostazione_chiave`, sempre `''`). API: `GET /api/impostazioni/book?chiave=<prop>`
  (anche `/versioni` e `/diff`), `POST` la prende da `corpo.prop`; `GET /api/impostazioni` elenca `libri`.
- **Niente prove, stati, esclusioni, blocco morbido né deroga per la prop:** `VoceBook` è `{slug, micro}`; le funzioni
  e le API della prop rispondono 422 (`ingressi.PROP_SENZA_PROVE`). Restano le tabelle `ingresso` ed `esclusione`.
- **`lab/book.py`:** `GET /api/book` (le prop di `prop_eval` con il loro book) e `GET /api/book/{prop}`: le voci con
  il **t dell'IS e dell'OOS** (`misura.misura` sui trade del report, per 1 contratto, con lo slippage del perimetro) e
  le soglie del perimetro in vigore per la destinazione prop (`t_min`, `oos_t_min`): rosso nel desk se sotto. Client:
  `book [PROP]`.
- **`commissioni_base`** (nuova impostazione versionata, seme: i costi di `lucidflex_50k`, `lab.semina`): i costi del
  micro per chi non sta in un book: seed del Paperlab, panchina e modello in avanti, in avanti contro il backtest fuori
  dal book, live. Dentro un book valgono i costi della prop di quel book.
- **Modello e dal vivo:** il modello in avanti resta uno per strategia (i trade in punti non dipendono dalla prop) e
  copre i periodi in cui sta in almeno un book (`modello.voci`; `voci_per_prop` per ogni prop). `stato_dal_vivo.prop`
  (`''` = fuori dai book, con in `book_versione` la versione di `commissioni_base`): il dal vivo di ogni prop conta i
  trade dal giorno in cui la strategia è entrata nel *suo* book, con i costi della *sua* prop; il seme dei percorsi
  non ha la prop.
- **Conti:** un conto prop ricorda la versione del book della *sua* prop (`book_versione` nel corpo).


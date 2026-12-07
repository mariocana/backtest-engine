# Piano: il live e tutto quello che c'era nei video

Scritto il 02/12/2026. **Si parte quando Mario compra la prop**: la fase 0b ha bisogno di un conto vero (o demo)
Rithmic. La fase 0a (lo scambio dei dati, aggiunta il 05/12/2026) no: le serve solo il VPS con MultiCharts. Fonte
delle funzioni da ricostruire: `~/Desktop/desk2.0/ANALISI-PROGRAMMI.md` (Lab Terminal, BSS Desk, FABLE, hub), con i
fotogrammi in `riferimenti/`.

Già fatto (fino al punto 8, 02/12/2026): Lab con catena, versioni, verdetti s1/IS/OOS e storico; simulatore delle
prop; book, prova d'ingresso e gate marginale; conti nel Lab; `live-sentinel` (connettore MultiCharts, sentinella,
avvisi Telegram) con il dato dal vivo nei conti. Scelto di non farli: hub segnali, esecuzione, regole di sicurezza e
kill switch del Desk (le strategie girano ed eseguono in MultiCharts, la sentinella guarda e basta).

## Fase 0a. Lo scambio dei dati fra VPS e Mac (05/12/2026)
Sta sotto quasi tutte le altre fasi: i conti (0b, 2, 3, 4) e le barre (1, 3, 8) arrivano da qui.

- **Oggi:**

  | Dato | Da → a | Come | Stato |
  |---|---|---|---|
  | Regole dei conti (`regole.json`) | Mac → VPS | cartella `dal_lab/`, pensata per Syncthing | costruito, mai provato sul VPS |
  | Conti: foto, avvisi, battiti (poi i trade, fase 2) | VPS → Mac | diario della sentinella, cartella `verso_mac/`, il Lab lo importa ogni 15 s | costruito, mai provato sul VPS |
  | Barre a 1 minuto di MultiCharts | VPS → Mac | `ExportBars` scrive in `C:\Dati`, poi caricamento a mano nella scheda Raccolta | **manca** |

  Dal Mac in poi le barre vanno già da sole: datalake (bronze, silver, gold) e il Lab che le chiede al datalake
  (`lab/dati_lake.py`). Il datalake accetta solo `ES_1min`, `ES_recent`, `NQ_1min`, `NQ_recent`
  (`symbols.MC_FILES`): **manca il GC**, che serve a `gold_asian_range_pct1`.
- **Scelta (05/12/2026): un bridge piccolo su Railway.** Railway si paga già, e il bridge ci sta nel piano da $5.
  Scartati:
  - Syncthing: un programma in più su Mac e VPS e una porta aperta sul VPS;
  - SSH dal Mac: la porta aperta sul VPS e il codice del prelievo, senza vantaggi in più;
  - il datalake su Railway: sarebbero due datalake;
  - tutto su Railway: più cresce, meno basta il piano da $5.

  Il bridge è una cassetta postale, non un datalake: tiene solo quello che è in viaggio e non elabora niente. Il
  datalake e il Lab restano uno solo, sul Mac.
- **Il flusso:**

  ```
  VPS (sempre acceso)                    Railway: bridge (sempre acceso)     Mac (quando è acceso)
  MultiCharts
   ├─ ExportBars → C:\Dati\*.csv ─┐
   └─ live_monitoring → ingresso ─┤
  Sentinella (servizio Python)    │
   ├─ avvisi → Telegram (diretto) │
   ├─ diario su disco ────────────┼──► righe del diario ◄───────────── Lab: righe nuove ogni 15 s
   ├─ CSV cambiati, compressi ────┼──► CSV grezzi ◄─────────────────── datalake locale: scarica se
   │                              │                                     cambiano, poi bronze/silver/gold
   └─ legge regole.json ◄─────────┴─── regole.json ◄─────────────────── Lab: lo carica quando cambia
  ```
- **Cosa:**
  1. **Il bridge** (servizio Railway nuovo, un file Python, un volume piccolo):
     - CSV di MultiCharts: il VPS li carica compressi (`PUT`), il Mac li scarica con l'ETag (`GET`, `HEAD`); di
       ogni file resta solo l'ultima versione;
     - diario della sentinella: il VPS manda le righe numerate, il Mac prende quelle dopo l'ultima che ha; si
       tengono 30 giorni (la copia vera è nel Lab);
     - `regole.json`: lo carica il Mac, lo legge il VPS;
     - lo stato: quando è arrivata l'ultima riga e l'ultimo file, per la spia del desk;
     - due token: il VPS (scrive barre e diario, legge le regole) e il Mac (il contrario). La password del desk non
       va sul VPS.
  2. **La sentinella fa tutto il trasporto del VPS** (niente da installare oltre a Python, che le serve già):
     - ogni pochi secondi le righe nuove del diario, con il segno dell'ultima arrivata: se il bridge non risponde
       riprende da lì;
     - ogni ora i CSV di `C:\Dati` cambiati (di solito il recente; lo storico dopo un rollover);
     - ogni pochi minuti `regole.json`, se è cambiato; senza bridge continua con l'ultima copia.

     Le cartelle su disco (`ingresso`, `uscita`) restano: sono l'appoggio se il bridge non risponde.
  3. **Il Lab** (`lab/sentinella.py`): le stesse cose di oggi, dal bridge invece che da una cartella: carica
     `regole.json` quando cambia, importa in `sentinella_riga` le righe dopo l'ultima.
  4. **Il datalake locale** scarica dal bridge i CSV cambiati in `DATA_ROOT/multicharts` e fa partire il lavoro
     "multicharts". Parte all'arrivo dei dati, non dal pianificatore a orari, che in locale resta spento.
  5. **GC (e CL se serve) nei file di MultiCharts del datalake**, con il loro workspace di export sul VPS (sessione,
     fuso e controlli di `datalake/applications/MULTICHARTS_EXPORT.md`).
  6. **Quando qualcosa è spento:**
     - **il Mac spento:** non si perde niente, barre e diario aspettano sul bridge;
     - **il bridge giù:** gli avvisi Telegram vanno lo stesso, e la sentinella tiene il diario su disco e lo manda
       dopo;
     - **il VPS giù:** la spia lo dice, e a mercato aperto i conti risultano fermi;
     - **il file recente** si tiene con Data Range "From date", non "5 days back".
  7. **Il controllo nel desk:** per ogni simbolo l'ultima barra arrivata e per la sentinella l'ultimo battito, con
     una spia rossa se sono vecchi (accanto a GEX e RACCOLTA in alto).
  8. **`ExportBars` e `MULTICHARTS_EXPORT.md`:** via la cartella condivisa SMB dal Mac; il percorso è `C:\Dati` e il
     trasporto è il bridge.
- **Dove:** il bridge (codice in `live-sentinel/bridge/`, accanto alla sentinella con cui ha il contratto; il repo
  `live-sentinel` deve andare su GitHub perché Railway lo pubblichi), la sentinella, il Lab, il datalake locale,
  il desk, il compose del locale.
- **Chi:** Mario sul VPS con una guida passo per passo (Python, la sentinella come servizio, i workspace di export,
  il token) e su Railway (il servizio e il volume); il resto dal Mac.
- **Si può fare subito**, senza la prop: sblocca la fase 1.
- **Stato (05/12/2026): il codice è fatto e provato sul Mac**, manca la messa in opera.
  - bridge: `live-sentinel/bridge/` (FastAPI + SQLite su un volume, Dockerfile e `railway.json`, README con i passi
    per Railway), 8 prove; l'immagine Docker parte;
  - sentinella: `sentinella/trasporto.py` (diario, regole, barre in un thread suo; `dati`, `barre_ogni_s`,
    `storico_fermo_s` in config; `BRIDGE_URL`, `BRIDGE_TOKEN` nel `.env`), 5 prove nuove;
  - Lab: `lab/sentinella.py` sul bridge (`LAB_BRIDGE_URL`, `LAB_BRIDGE_TOKEN`), migrazioni 015 (`seq`) e 016 (il
    cursore per archivio: un bridge rifatto si riprende da capo), `GET /api/bridge` per la spia; la prova di fondo
    fa il giro intero con il bridge vero e la sentinella vera;
  - datalake: `datalake/bridge.py` (ogni 10 minuti, sha controllato, «Barre MultiCharts» da solo per il recente,
    «sostituisci» segnalato per uno storico riesportato), GC_1min e GC_recent in `MC_FILES`;
  - desk: la spia BRIDGE, l'avviso «sostituisci» nella scheda Raccolta; compose senza la cartella Syncthing;
  - ExportBars e `MULTICHARTS_EXPORT.md`: `C:\Dati` e il bridge, GC in ora di Chicago (Local), recente "From date".
- **Stato (07/12/2026): in opera.** Bridge su Railway, sentinella sul VPS (Python 3.15 e `tzdata`), export di
  MultiCharts in `C:\Dati` per ES, NQ, GC e **CL** (aggiunto il 07/12), recente giornaliero in un workspace sempre
  aperto. Storici dal 2016 e recenti arrivati al datalake del Mac, controllati (sessione, fuso, venerdì alle 16:00);
  il battito arriva al Lab ogni minuto, spia BRIDGE verde. Restano: la sentinella come attività di Windows e una
  prova di riavvio del VPS (MultiCharts riapre "Export" e si collega da solo?); il primo rollover con «sostituisci»;
  i prezzi negativi di CL aggiustato (2016-2021), che la regola silver del datalake svuota.

## Fase 0b. La prova dal vivo (il vecchio punto 9)
- **Cosa:**
  - il bridge della fase 0a, provato con i conti;
  - la sentinella come servizio sul VPS (`C:\live-sentinel\app`, `config.toml`, `.env` con il token Telegram);
  - l'indicatore `live_monitoring` in MultiCharts con `Prova=true`: controllare i conti, l'equity contro la
    dashboard della prop, il segno delle posizioni short, il conto a 0 senza automazione
    (`live-sentinel/connectors/mc/LEGGIMI.md`);
  - il conto nel Lab con il suo numero Rithmic; foto e avvisi che arrivano nel desk e su Telegram.
- **Prima di aprire il conto:** confrontare le regole della prop con `prop_eval` (seminato il 30/11 da
  `prop_firms.ini`); se sono cambiate, una versione nuova di `prop_eval`.
- **Chi:** Mario sul VPS con una guida passo per passo; il controllo dal Mac.
- **Insieme alla fase 2:** la registrazione dei trade si prova nella stessa uscita sul VPS.

## Fase 1. Il modello in avanti
- **Cosa:** ogni giorno il motore fa girare ogni versione del book (e poi del portafoglio live) sui dati nuovi, dal
  giorno in cui è entrata. I suoi trade si salvano: sono "il modello" contro cui si confronta tutto.
- **Dove:** Lab (una tabella nuova e un lavoro giornaliero); le barre di ogni giorno arrivano dalla fase 0a.
- **Da verificare:** quali versioni hanno il Python nel motore. DPB e OBO sì; Gold pct1 e VaultBreak v8 da
  controllare. Senza Python il modello non c'è.

## Fase 2. I trade reali
- **Cosa:** i trade veri per strategia e per conto, non solo l'equity a intervalli fissi.
- **Come** (decisione a): ogni strategia in MultiCharts scrive i suoi trade in un file; il contratto dei connettori
  passa a v2 con un nuovo tipo di riga "trade"; la sentinella li passa nel diario; il Lab li importa legati a conto e
  versione.
- **Dove:** connettore MultiCharts, sentinella, Lab.

## Fase 3. Il forward test contro il backtest (Desk → Strategies)
- **Cosa:**
  - per ogni versione attiva, 2.000 percorsi del backtest fatti con blocchi di 5 sessioni, presi dalla storia
    prima dell'ingresso e lunghi quanto le sessioni dal vivo;
  - il percentile del modello e quello dei conti (il conto mediano del giorno);
  - lo stato: Holding, oppure Watch sotto il 25°, Review sotto il 10°, Bench sotto il 5°;
  - il grafico a ventaglio (banda del 90%, metà centrale, mediana, modello, conti), la tabella giorno per giorno
    (modello, conti, differenza) e il riepilogo di tutte le strategie.
- **Dove:** Lab (calcolo e stato); tab Prop e Live.
- **Un calcolo comune, mostrato in ciascun tab** (niente tab comune): un solo modulo del Lab, per versione e per
  destinazione. Il confronto modello contro backtest è lo stesso per prop e live; cambiano le versioni (book in
  vigore o portafoglio live), la data da cui si conta (l'ingresso nel book o nel portafoglio) e i conti:
  - **prop:** tanti conti a vita breve (eval bocciate, conti nuovi), quindi il conto mediano del giorno con il
    P&L diviso per i micro;
  - **live:** di solito un conto che dura.

  Bench vuol dire cose diverse: nel prop Mario può togliere la versione dal book; nel live si lega a scalini e
  spegnimento di `verifica_live` (decisione b). Il Paperlab (fase 8) è un'altra cosa: lì "paper" sono i genomi
  senza soldi, con stati propri, fuori da tutti e due i tab.
- **Regola:** il Lab calcola lo stato e decide Mario. La sentinella manda su Telegram un avviso quando una strategia
  scende di stato.

## Fase 4. Il rendimento del book e lo scarto dal backtest (FABLE)
- **Cosa:**
  - lo scarto live contro backtest, diviso in "il mercato" (il modello contro la mediana del backtest) e
    "l'esecuzione, i trade persi, gli eventi" (i conti contro il modello);
  - l'equity del book con il drawdown sotto, filtri 1W/1M/3M/All, per trade o per giorno;
  - il calendario del P&L con i totali per settimana;
  - gli ultimi trade;
  - la tabella delle strategie con la mini-curva e il percentile;
  - schede conto con quanto manca al target, il giorno migliore e la regola di consistenza.
- **Dove:** tab Prop e Live, sezioni Book e Conti.
- **Dipende da:** fasi 1, 2 e 3.

## Fase 5. Il simulatore per il conto personale (Desk → Portfolio)
- **Cosa:** un modo "personale" del simulatore, accanto a quello prop:
  - il rischio di rovina per size da ×1 a ×20, tutte sugli stessi percorsi (blocchi di 5 sessioni, 12 mesi), con
    la rovina misurata nel punto peggiore della giornata;
  - la size più grande che resta sicura e il conto minimo per ×1;
  - i 12 mesi tipici, il caso brutto 1 su 20, il drawdown peggiore tipico.
- **Dove:** il simulatore del Lab e la sua pagina. Le simulazioni restano libere e contate.
- **Dipende da:** niente, si può anticipare.

## Fase 6. La robustezza e il gate (Lab Terminal)
- **Cosa:** griglia dei parametri con la heatmap; walk-forward anno per anno; PBO e DSR; test a permutazione (quando
  si entra, il segno del trade); parametri vicini; costi ×1, ×2, ×4; PF senza i 5 trade migliori; OOS dei segmenti
  messi in fila; la vista Gate con i controlli passati su 11.
- **Dove:** Lab (run del motore, tabelle, pagina della versione). Solo per le versioni con il Python.
- **Il nodo:** griglia e walk-forward sull'OOS vorrebbero dire guardarlo tante volte, contro "OOS una volta"
  (decisione c).

## Fase 7. La prova d'ingresso live e il portafoglio live
- **Cosa:**
  - le 15 soglie "da confermare" di `verifica_live`, una per una, con quello che danno sulle versioni di oggi;
  - la prova d'ingresso live (edge, fragilità dalla fase 6, rischio sul portafoglio dalla fase 5);
  - il portafoglio live come impostazione versionata, come il book, con lo stesso blocco morbido;
  - scalini e spegnimento seguiti con i dati della fase 3.
- **Dove:** Lab e tab Live.
- **Dipende da:** fasi 3, 5 e 6.

## Fase 8. Il Paperlab
- **Cosa:**
  - un algoritmo genetico che combina pezzi delle strategie (ingressi, filtri, stop, uscite, sessioni) in genomi;
  - i genomi girano in paper sui giorni nuovi;
  - stati SEED, CANDIDATE, WATCH, RETIRED, PINNED; una generazione al giorno e il bottone EVOLVE;
  - un test sequenziale per dire quando un genoma è buono (al posto della colonna "LLR" del video, di cui non
    sappiamo il significato).
- **Dove:** un modulo separato del Lab, con una sua catena, fuori dalla costruzione delle strategie.
- **La protezione:** il Paperlab non promuove niente da solo. Un genoma che vuole entrare diventa una variante con
  una SPEC pre-registrata e riparte da s1; i suoi trade in paper non contano come prova; il numero di genomi provati
  entra nel k della famiglia.
- **Dipende da:** fase 1.

## Ordine
1. Fase 0a, anche prima della prop: lo scambio dei dati.
2. Fasi 0b e 2 insieme (una sola uscita sul VPS, con la prop).
3. Fasi 1 e 3: il cuore del live (la 1 può partire appena finita la 0a).
4. Fase 4.
5. Fase 5 (si può anticipare).
6. Fase 6, poi 7: il tab Live è completo.
7. Fase 8.

Ogni fase si chiude con test, suite completa, ricostruzione del locale e commit.

## Decisioni di Mario, prima di partire
- **a. Da dove arrivano i trade reali.** Consigliata la 1:
  1. ogni strategia li scrive da MultiCharts: dato esatto e per strategia, ma è una versione nuova del codice di
     ogni strategia, con la logica invariata;
  2. si ricavano dalle posizioni della sentinella: non distingue due strategie sullo stesso simbolo nello stesso
     conto (DPB e OBO);
  3. import a mano dei report di MultiCharts nei conti: niente dal vivo.
- **b. Gli stati del forward contro scalini e spegnimento** di `verifica_live`: tutti e due, o gli stati del video
  al posto dello spegnimento?
- **c. La robustezza** solo sulla finestra IS (consigliato), o anche dopo l'OOS, accettando che si guardi più volte?
- **d. Gli intervalli della griglia:** dichiarati nella SPEC prima delle run (consigliato), o scelti dal Lab intorno
  ai valori della versione?
- **e. Il Paperlab:** quali pezzi può combinare (solo quelli delle strategie con il Python, o anche pezzi nuovi) e
  su quali mercati (NQ, ES, GC).

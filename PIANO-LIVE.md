# Piano: il live e tutto quello che c'era nei video

Scritto il 02/12/2026. **Si parte quando Mario compra la prop**: la fase 0b ha bisogno di un conto vero (o demo)
Rithmic. La fase 0a (lo scambio dei dati, aggiunta il 05/12/2026) no: le serve solo il VPS con MultiCharts. Fonte
delle funzioni da ricostruire: `~/Desktop/desk2.0/ANALISI-PROGRAMMI.md` (Lab Terminal, BSS Desk, FABLE, hub), con i
fotogrammi in `riferimenti/`. Aggiunto l'08/12/2026 quello che serviva dal video "How to scale a $500k Funded"
(il Prop Desk del corso, trascrizione in `riferimenti/trascrizioni/scale_500k_funded.txt`): nelle fasi 3 e 5b.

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
  - il Signal `live_monitoring` in MultiCharts (senza ordini) con `Prova=true`: controllare i conti, l'equity contro la
    dashboard della prop, il segno delle posizioni short, il conto a 0 senza automazione
    (`live-sentinel/connectors/mc/LEGGIMI.md`);
  - il conto nel Lab con il suo numero Rithmic; foto e avvisi che arrivano nel desk e su Telegram.
- **Prima di aprire il conto:** confrontare le regole della prop con `prop_eval` (seminato il 30/11 da
  `prop_firms.ini`); se sono cambiate, una versione nuova di `prop_eval`.
- **Chi:** Mario sul VPS con una guida passo per passo; il controllo dal Mac.
- **Insieme alla fase 2:** la registrazione dei trade si prova nella stessa uscita sul VPS.
- **Con un demo Rithmic** (10/12/2026): si prova tutto prima della prop, aprendo il conto nel Lab come conto di
  prova; alla prop resta il controllo dell'equity contro la sua dashboard e il nome del sottoconto.

## Fase 1. Il modello in avanti
- **Cosa:** ogni giorno il motore fa girare ogni versione del book (e poi del portafoglio live) sui dati nuovi, dal
  giorno in cui è entrata. I suoi trade si salvano: sono "il modello" contro cui si confronta tutto.
- **Dove:** Lab (una tabella nuova e un lavoro giornaliero); le barre di ogni giorno arrivano dalla fase 0a.
- **Stato (09/12/2026): fatta.** `lab/modello.py` e la migrazione 017: un modello per strategia, versione del python
  e ingresso nel book; il giro si rifà quando cambiano i dati, il passato cambiato si segna ("cambiato"), la
  posizione aperta resta a parte; `GET /api/modello`. Niente schermata: la mostra la fase 3.
- **Il Python nel motore (09/12/2026):** ce l'hanno tutte e quattro le strategie del book. DPB, OBO e Gold pct1
  dall'import dello storico; VaultBreak v8 attaccato il 09/12 con `lab.python_storico`, dopo la replica sui report
  MultiCharts (IS 1.124/1.124 trade, netto +0,8%; OOS 482/482, +0,3%).

## Fase 2. I trade reali
- **Stato (10/12/2026): fatta lato codice**, da provare dal vivo con la 0b (GUIDA di live-sentinel, sezione 8).
- **Cosa:** i trade veri per strategia e per conto, non solo l'equity a intervalli fissi.
- **Come** (decisione a, 09/12, rivista il 10/12):
  - il connettore `live_monitoring` (contratto v2) scrive la riga di un conto **subito** quando cambia una posizione
    (simbolo o quantità), oltre a quella ogni 5 secondi; il codice delle strategie in produzione non si tocca;
  - **i fill li ricava la sentinella** (`sentinella/fill.py`) da due righe valide una dopo l'altra, invece che il
    connettore: in EasyLanguage resta solo un confronto di stringhe, e la logica è in Python con i test. La prima
    riga di un conto è il riferimento (`posizioni_iniziali`), e un riavvio non inventa fill;
  - **il Lab li attribuisce** alle strategie con il modello in avanti (`lab/trade_reali.py`, alla lettura): stessa
    quantità in micro, finestra della barra; attribuito (anche a più strategie insieme), da verificare, non
    attribuito, in attesa del modello, senza modello; gli eventi del modello senza fill sono annullati (netting),
    non visti (sentinella ferma) o mancati. Il confronto con il modello è sui punti del trade.
  - un conto di prova (demo) ha `prova: true`: la sentinella lo guarda, ma è fuori da totali e pass rate.
- **Dove:** connettore MultiCharts, sentinella, Lab (`GET /api/conti/{id}/trade`), desk (dettaglio del conto,
  TRADE REALI).

## Fase 3. Il forward test contro il backtest (Desk → Strategies)
- **Cosa:**
  - per ogni versione attiva, 2.000 percorsi del backtest fatti con blocchi di 5 sessioni, presi dalla storia
    prima dell'ingresso e lunghi quanto le sessioni dal vivo;
  - il percentile del modello e quello dei conti (il conto mediano del giorno);
  - lo stato: buona, avviso o critica, con le soglie della decisione f; "in rodaggio" fino ai primi 20 trade;
  - il grafico a ventaglio (banda del 90%, metà centrale, mediana, modello, conti), la tabella giorno per giorno
    (modello, conti, differenza) e il riepilogo di tutte le strategie.
  - dal video dell'08/12 (il "Live against the Monte Carlo" del Prop Desk), per trade oltre che per giorno:
    - **il drawdown dall'ultimo massimo** contro due linee, avviso e critico, prese da 10.000 estrazioni dei trade
      OOS (per esempio il 95° e il 99° percentile), con quanto tempo il backtest passa in ciascuna zona;
    - **la matrice degli ultimi 10, 20, 30, 50 e 100 trade:** il P&L dal vivo, il 5°, la mediana e il 95° delle
      estrazioni, e il percentile, con la barra colorata;
    - **lo stato attuale e il confronto con il backtest** (trade, % vinti, media per trade, profit factor, drawdown
      peggiore) in un riquadro solo.
- **Dove:** Lab (calcolo e stato); tab Prop e Live.
- **Un calcolo comune, mostrato in ciascun tab** (niente tab comune): un solo modulo del Lab, per versione e per
  destinazione. Il confronto modello contro backtest è lo stesso per prop e live; cambiano le versioni (book in
  vigore o portafoglio live), la data da cui si conta (l'ingresso nel book o nel portafoglio) e i conti:
  - **prop:** tanti conti a vita breve (eval bocciate, conti nuovi), quindi il conto mediano del giorno con il
    P&L diviso per i micro;
  - **live:** di solito un conto che dura.

  Critica vuol dire cose diverse: nel prop Mario può togliere la versione dal book; nel live si lega a scalini e
  spegnimento di `verifica_live` (decisione b). Il Paperlab (fase 8) è un'altra cosa: lì "paper" sono i genomi
  senza soldi, con stati propri, fuori da tutti e due i tab.
- **Regola:** il Lab calcola lo stato e decide Mario. La sentinella manda su Telegram un avviso quando una strategia
  scende di stato.
- **È il criterio di stop che manca:** le soglie degli stati (percentili, finestre di trade, linee del drawdown) si
  scrivono nel perimetro prima di partire, per prop e live, e non si cambiano guardando una strategia in difficoltà.
  Nel video la regola è: le strategie critiche e in avviso non girano, e rientrano quando tornano buone. Da noi
  resta a Mario (togliere o rimettere la versione nel book), con la proposta del Lab.
- **Soglie, ricampionamento e da quando si conta:** decisione f (09/12).
- **Stato (09/12/2026): fatta per la prop, senza i conti.** `lab/dal_vivo.py` e la migrazione 018: per ogni strategia
  del book il modello in avanti contro l'OOS della prova d'ingresso, in $ per 1 micro con i costi della prop e lo
  slippage del perimetro; le finestre degli ultimi N trade, il drawdown attuale contro le linee, quanto spesso una
  strategia sana sta in avviso o in critica, il ventaglio sui feriali, il riquadro e lo stato. Le soglie in
  `destinazioni.prop.stati` del perimetro (senza: numeri e niente stato). Sezione "Dal vivo" nel tab Prop.
  Restano: la colonna dei conti (con la fase 2), l'avviso su Telegram quando una strategia scende di stato (la
  storia degli stati è già salvata), il tab Live (quando c'è il portafoglio live).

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
- **Pronta da fare (disegno del 09/12/2026), quando ci sono i conti:**
  - **la serie del book dalla sua storia, non dal book di oggi:** per ogni versione del book quali strategie e quanti
    micro, dalla sua data alla successiva. Una strategia che esce dal book (Gold pct1, con il prossimo book) tiene il
    suo contributo fino a quel giorno; un cambio di micro pesa da quel giorno. `dal_vivo._attuali` salta i modelli
    chiusi: qui non va usato;
  - **la stessa base della fase 3:** `dal_vivo.base` per costi e OOS, per i micro del book in quel periodo: le due
    fasi non devono dare dollari diversi;
  - **una sola funzione per il giorno di trading** (da scrivere prima del calendario): oggi tutto raggruppa per la
    data di calendario dell'uscita (`t_out[:10]`, ora di Chicago). Da controllare sui trade di Gold pct1 (range
    asiatico, la sera di Chicago) e contro come `prop_sim` divide i giorni: le prop contano la sessione, che comincia
    la sera prima. Serve al calendario, al giorno migliore e alla regola di consistenza;
  - **lo scarto "il mercato" sul book, con il ricampionamento congiunto:** gli stessi blocchi di date dell'OOS per
    tutte le strategie (sull'intersezione dei loro OOS), così resta la correlazione; ogni giorno solo le strategie
    nel book quel giorno, con i loro micro. Non la somma delle mediane;
  - **la tabella delle strategie:** mini-curva e percentile da `/api/dal-vivo/prop`, non ricalcolati;
  - **equity con drawdown, filtri 1W/1M/3M/All, per trade o per giorno, calendario con i totali della settimana,
    ultimi trade:** un solo payload, i filtri nel desk; per giorno su tutti i feriali;
  - **dove:** la sezione Book del tab Prop; nel tab Live quando c'è il portafoglio;
  - **con i conti (fase 2):** l'altra metà dello scarto (esecuzione, trade persi, eventi) e le schede dei conti
    (quanto manca al target, giorno migliore, regola di consistenza).

## Fase 5. Il simulatore per il conto personale (Desk → Portfolio)
- **Cosa:** un modo "personale" del simulatore, accanto a quello prop:
  - il rischio di rovina per size da ×1 a ×20, tutte sugli stessi percorsi (blocchi di 5 sessioni, 12 mesi), con
    la rovina misurata nel punto peggiore della giornata;
  - la size più grande che resta sicura e il conto minimo per ×1;
  - i 12 mesi tipici, il caso brutto 1 su 20, il drawdown peggiore tipico.
- **Dove:** il simulatore del Lab e la sua pagina. Le simulazioni restano libere e contate.
- **Dipende da:** niente, si può anticipare.
- **Stato (09/12/2026): fatta.** `lab/giudici/rovina_sim.py` e il modo `personale` del simulatore (`lab/simulatore.py`),
  nel tab Live: conto, rovina (% del conto, dal saldo più alto o iniziale), rischio accettato, mesi, margine per micro,
  commissione del proprio broker (il Lab non la conosce; lo slippage è quello del perimetro). Percorsi a blocchi di 5
  feriali, tutte le size sugli stessi; la rovina nel punto peggiore dentro la giornata, il conto in rovina chiude allo
  stop. Le simulazioni personali si contano per il live, quelle delle prop per la prop.

## Fase 5b. Il simulatore prop più leggibile (dal video dell'08/12)
- **Cosa:**
  - **gli scenari della giornata** per la size scelta: il giorno peggiore, quello atteso e il migliore, dalla
    distribuzione dei giorni del book (nel video: "il giorno peggiore che dobbiamo aspettarci è −20.000, il migliore
    55.000, l'atteso 2.000");
  - **il funded passo per passo:** attivazione, MLL, ciclo dei payout e, per ogni payout, la probabilità di
    arrivarci e il giorno mediano; la probabilità di bruciare il conto prima del primo payout. Il calcolo c'è già nel
    simulatore del funded (oggi mostra il valore atteso dei payout e i bruciati);
  - **la size per strategia** proposta dal simulatore per prop, piano e fase (eval o funded), come l'"Optimise" del
    video, accanto alla tabella delle size che c'è già.
- **Dove:** il simulatore del Lab e la sua pagina, nel tab Prop.
- **Dipende da:** niente, si può anticipare.
- **Stato (09/12/2026): fatta.** `book_sim.scenari` (peggiore dentro il giorno, 5°, atteso, 95°, migliore, su tutti i
  feriali), `book_sim.proposta` (eval: il costo per funded più basso senza le righe oltre il DLL o i micro della prop;
  senza prezzo, il pass rate più alto), `funded_sim.misura` con i payout passo per passo (quanti ci arrivano, giorno e
  incasso mediani, bruciati prima del primo) e la proposta del funded (l'EV a tentativo più alto).

## Fase 6. La robustezza e il gate (Lab Terminal)
- **Cosa:** griglia dei parametri con la heatmap; walk-forward anno per anno; PBO e DSR; test a permutazione (quando
  si entra, il segno del trade); parametri vicini; costi ×1, ×2, ×4; PF senza i 5 trade migliori; OOS dei segmenti
  messi in fila; la vista Gate con i controlli passati su 11.
- **Dove:** Lab (run del motore, tabelle, pagina della versione). Solo per le versioni con il Python.
- **Il nodo:** griglia e walk-forward sull'OOS vorrebbero dire guardarlo tante volte, contro "OOS una volta"
  (decisione c).
- **Stato (09/12/2026): fatta, informativa.** Decisioni di Mario: il gate non ferma la prova d'ingresso; sul book
  (storico) solo i controlli senza griglia; gli 11 controlli sono questi.
  - **Senza griglia** (`lab/robustezza.py`, dai trade dell'IS che il Lab ha già, anche per lo storico): 1 costi ×2,
    2 costi ×4, 3 profit factor senza i 5 trade migliori, 4 permutazione del segno dei trade, 5 anni dell'IS in
    guadagno, 6 DSR (le prove sono le versioni della famiglia, per i punti della griglia quando c'è).
  - **Con la griglia** (run `griglia`): 7 parametri vicini, 8 quota della griglia in guadagno (heatmap),
    9 walk-forward anno per anno dentro l'IS, 10 i suoi segmenti in fila (pseudo-OOS, non l'OOS vero), 11 PBO (CSCV
    sui mesi, 10 blocchi).
  - **La griglia:** intervalli nel blocco ` ```griglia ` della SPEC bloccata (JSON input → valori, compreso quello
    della SPEC); al massimo 200 punti; solo l'IS; barre caricate una volta; la chiedono solo Mario e il giudice, la
    richiesta non accetta parametri; nella catena lo sha della SPEC e degli intervalli. I risultati in
    `run_esito.metriche` (per punto: netto, t, per anno trade/somma/quadrati, per mese la somma).
  - **Le soglie:** blocco opzionale `robustezza` del perimetro (`SoglieRobustezza`, nessun default). Senza, il Lab
    dà i numeri e nessun esito; con, «X su 11».
  - **Da fare:** la permutazione dell'ora d'ingresso (chiede di rifare le run); /ricerca non sa ancora del blocco
    griglia nella SPEC (si cambia solo se Mario lo chiede).

## Fase 7. La prova d'ingresso live e il portafoglio live
- **Stato (09/12/2026): fatta** (`lab/live.py`, migrazione 020, tab Live). Le decisioni di Mario del 09/12:
  - **il fuori campione** è l'OOS 2025-2026 con le soglie live del perimetro, più il dal vivo della fase 3: l'ultimo
    stato della versione deve essere "buona" (quindi dopo il rodaggio). La riserva dal 01/07/2026 era già vista;
  - **il t e i trade** sono quelli del perimetro (live 2,0 / 2,0, 100 e 50 trade): verifica_live non ne ha uno suo;
  - **lo spessore dell'edge** come la bozza: lordo per trade >= 4 volte il costo, peggiori 12 mesi >= -1/2 dell'anno
    medio, almeno 5 anni, al massimo 1 negativo;
  - **il rischio** come la bozza, sul conto del portafoglio (100.000 $): drawdown al 95° percentile in 12 mesi <= 7,5%,
    giorno peggiore <= 1,5%, trade peggiore <= 0,5% (500 $), con il portafoglio a size piena più la candidata;
  - **la fragilità** è la robustezza della fase 6 (informativa); **lo spegnimento** sono gli stati della fase 3
    (decisione b); **forward e scalini** si misurano con i conti (fase 2): oggi un avviso.
- **Il portafoglio live** è l'impostazione `portafoglio_live` (conto, versioni con size piena, scalino ed eventuale
  deroga), con il blocco morbido anche sulla prima versione: contro il portafoglio v0 (vuoto) se non c'è.
- **Cosa resta a Mario:** salvare verifica_live v2 (non bozza) dal desk. Con le soglie di oggi (prova a secco, niente
  scritto) l'unica candidata è overnight_bias_orb, e non passa ancora: è in rodaggio (3 trade dal vivo) e il trade
  peggiore a 1 micro è -544 $, oltre i 500 $. VB8 e DPB si fermano all'OOS t (1,84 e 1,54 < 2,0), Gold pct1 all'IS t.
- **Dove:** Lab e tab Live.
- **Dipende da:** fasi 3, 5 e 6.

## Fase 8. Il Paperlab
- **Stato (10/12/2026): fatta** (`lab/paperlab.py`, `lab/paperlab_genoma.py`, migrazione 021, tab Paperlab).
- **I pezzi** (decisione e): solo dalle strategie con il Python nel motore. Ingressi da OBO (range d'apertura), VB8
  (rumore sull'apertura ± k x ATR), Gold (stop sul range notturno), DPB (drift e VWAP, poi la barra contro); filtri
  bias notturno, ADX, lato del VWAP, barra troppo lunga; stop ATR o range, target in R, uscita sul VWAP e a tempo.
  Tutto relativo, su NQ, ES, GC e CL, a 15 o 30 minuti.
- **Solo giorni nuovi:** un genoma nasce il giorno dopo l'ultimo giorno completo dei dati e gira da lì. Nessun genoma
  gira sulla storia (i test usano barre sintetiche).
- **Il test sequenziale** (colonna LLR): Wald su media 0 contro 0,25 deviazioni standard, alfa 0,05, beta 0,20:
  CANDIDATE sopra 2,77, RETIRED sotto -1,56, SEED sotto 10 trade. Il tab mostra quanti CANDIDATE ci si aspettano
  per caso (alfa x genomi provati).
- **Una generazione al giorno** con il giorno di dati nuovo, e EVOLVE: 40 genomi, ritiri per test, età (250 feriali) e
  posto; nascite con torneo, incrocio e mutazione più il 30% a caso; seme per generazione; un genoma nasce una volta
  sola. La generazione 0 sono quattro semi (le strategie del book tradotte nei pezzi, approssimate) e 36 a caso.
- **La protezione:** PROPONI (solo un CANDIDATE) scrive le regole a parole, i genomi provati e la finestra del paper;
  l'idea la crea Mario o /lab e riparte da s1; COLLEGA mette i genomi provati nel k della famiglia
  (`verdetti.prove_paperlab`, nel DSR della robustezza). Lo s1 dell'idea si sovrappone ai giorni del paper: il tab
  lo dice. Tutto il Paperlab è solo di Mario (API, catena `paperlab` senza P&L).
- **Dove:** Lab e tab Paperlab.
- **Dipende da:** fase 1.

## Ordine
1. Fase 0a, anche prima della prop: lo scambio dei dati.
2. Fasi 0b e 2 insieme (una sola uscita sul VPS, con la prop).
3. Fasi 1 e 3: il cuore del live (la 1 può partire appena finita la 0a).
4. Fase 4.
5. Fasi 5 e 5b (si possono anticipare).
6. Fase 6, poi 7: il tab Live è completo.
7. Fase 8.

Ogni fase si chiude con test, suite completa, ricostruzione del locale e commit.

## Decisioni di Mario, prima di partire

Decise il 09/12/2026:
- **c. La robustezza:** solo sulla finestra IS; l'OOS resta guardato una volta sola.
- **d. Gli intervalli della griglia:** scritti nella SPEC prima delle run.
- **f. Gli stati della fase 3:** avviso con gli ultimi 20 trade sotto il 5° percentile o il drawdown oltre il 95°;
  critico sotto l'1° o oltre il 99°. Le soglie vanno nel perimetro. I trade "dal vivo" si contano dall'ingresso nel
  book; fino ai primi 20 la versione è "in rodaggio", senza stato. Il confronto è con i trade OOS, con lo slippage
  del perimetro. I percorsi si rifanno a blocchi: 5 trade consecutivi per il drawdown e la matrice degli ultimi N
  trade, 5 sessioni per il ventaglio giorno per giorno (pescare i trade uno a uno rompe le serie di perdite e
  stringe le linee).
- **VaultBreak v8 senza Python:** si scrive `strategie/vb8.py` dal suo EasyLanguage, con la replica sui report
  MultiCharts come prova (`calibra.py`: 90% dei trade, net entro il 10%). Serve per la fase 1. Il coder di `/lab` non
  può: VaultBreak v8 è nello storico, che il Lab tiene in sola lettura. Fatto il 09/12: `lab.python_storico` attacca
  il Python a una strategia dello storico solo se la replica passa su tutti i report MC IS e OOS.
- **a. I trade reali:** un expert in MultiCharts dedicato solo al monitoraggio (si estende `live_monitoring`), così
  il codice delle strategie in produzione non si tocca. Scrive ogni cambio di posizione per conto e simbolo (ora,
  quantità, prezzo); il Lab attribuisce i fill alle strategie confrontandoli con i trade del modello in avanti
  (fase 1). Misurato il 09/12 sui report MultiCharts di DPB, OBO e VaultBreak v8 (tutte su NQ, 1 micro, orari al
  minuto): nell'OOS 2025-2026, su 4.174 cambi di posizione, 33 si annullano del tutto nello stesso minuto e 33 in
  parte (circa 3 al mese); nell'IS 2020-2024 121 e 70 su 10.158. Quei casi il Lab li segna "da verificare" e li
  risolve con il modello; con size diverse fra le strategie e i fill al secondo saranno meno.
- **b. Stati della fase 3 e `verifica_live`:** un solo sistema. Gli stati della fase 3 fanno lo spegnimento, per prop
  e live; di `verifica_live` restano gli scalini (quando aumentare la size se il live va come previsto).
- **e. Il Paperlab:** solo pezzi delle strategie con il Python nel motore, su tutti i simboli.

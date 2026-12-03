# Piano: il live e tutto quello che c'era nei video

Scritto il 02/12/2026. **Si parte quando Mario compra la prop**: la fase 0 ha bisogno di un conto vero (o demo)
Rithmic. Fonte delle funzioni da ricostruire: `~/Desktop/desk2.0/ANALISI-PROGRAMMI.md` (Lab Terminal, BSS Desk,
FABLE, hub), con i fotogrammi in `riferimenti/`.

Già fatto (fino al punto 8, 02/12/2026): Lab con catena, versioni, verdetti s1/IS/OOS e storico; simulatore delle
prop; book, prova d'ingresso e gate marginale; conti nel Lab; `live-sentinel` (connettore MultiCharts, sentinella,
avvisi Telegram) con il dato dal vivo nei conti. Scelto di non farli: hub segnali, esecuzione, regole di sicurezza e
kill switch del Desk (le strategie girano ed eseguono in MultiCharts, la sentinella guarda e basta).

## Fase 0. La prova dal vivo (il vecchio punto 9)
- **Cosa:**
  - Syncthing con le due cartelle: `dal_lab` dal Mac al VPS, `verso_mac` dal VPS al Mac;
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
- **Dove:** Lab (una tabella nuova e un lavoro giornaliero); datalake (la raccolta giornaliera deve essere
  automatica).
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
1. Fasi 0 e 2 insieme (una sola uscita sul VPS).
2. Fasi 1 e 3: il cuore del live.
3. Fase 4.
4. Fase 5 (si può anticipare).
5. Fase 6, poi 7: il tab Live è completo.
6. Fase 8.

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

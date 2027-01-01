# Ricostruzione delle licenze con un risolutore a vincoli (CP-SAT)

Proposta del 2027-01-01. **Costruiti in parte** lo stesso giorno: `tools/licence_proofs.py`
(grado «certo» o niente). Lo strumento a regole qui descritto è stato **tolto** (maintainer:
«servono associazioni certe»). Esiti e ciò che non si è potuto fare:
`DECISIONS.md`, «2027-01-01 — Licences: what the totals prove». Il 2023 è rimandato.

## Problema

`tools/licence_countries.py` applica regole in sequenza: gruppi di al massimo 4 licenze che
danno il totale di un paese, poi abbinamenti per importo, poi controlli che tolgono i
collegamenti che non reggono. Le prove non sono valutate insieme. Oggi restano non determinate
1919 licenze del 2024 e 2164 del 2025 (su 2576).

## Idea

Scrivere tutto ciò che le tabelle stampano come vincoli di un solo modello, e chiedere al
risolutore non "una soluzione", ma **che cosa è vero in tutte le soluzioni ammissibili**.
Nessun LLM nel calcolo.

## Entità e incognite

| Entità | Fonte | Chiave tra gli anni | Incognita |
|---|---|---|---|
| Licenza | MAE A1 (A4 per i programmi) | nessuna (non stampa un numero) | paese; numero MEF |
| Numero di autorizzazione | MEF II | il numero | licenza (paese e impresa sono stampati) |
| Contratto doganale | Dogane M | impresa, valuta, importo (ambigua) | licenza |
| Riga doganale | Dogane M | | paese di destinazione |

## Vincoli

Rigidi: una soluzione che li viola non esiste. Indizi: pesano, ma non bastano per dire "certo".

| Vincolo | Tipo | Riscontro sui dati 2024-2025 |
|---|---|---|
| B7 (B6 per i programmi): per anno e paese, numero di licenze, somma, categorie | rigido | A1 e B6+B7 tornano (lo strumento si ferma se no) |
| M2: per anno e paese, somma dello stato di avanzamento delle righe M | rigido sulle righe doganali | M2 somma come M al centesimo |
| Una licenza ha un solo numero MEF, un numero una sola licenza | rigido | 10 licenze avevano due numeri |
| Pagato al netto dei rimborsi non oltre il valore della licenza | rigido | |
| Riga con utilizzo di anni precedenti: non è di una licenza di quell'anno | rigido | |
| Un pagamento di un anno non è di una licenza di un anno successivo | rigido | |
| Avanzamento e utilizzo si conservano da un anno all'altro per contratto | indizio | esatto in 602 contratti su 810 (chiave ambigua) |
| Primo numero di autorizzazione di ogni anno | indizio | soglia calcolata, non stampata |
| Importo pagato uguale al valore della licenza | indizio | a volte è una coincidenza |
| Testo e importo tra M e A1 (`collega`) | indizio | |
| Paese della licenza = utilizzatore MEF | rigido | deciso dal maintainer, 2027-01-01; il collegamento licenza-pagamento resta per importo |
| Paese della licenza = destinazione doganale | indizio | non provato che coincidano |

L'ultima riga resta delicata: M2 vincola il paese **delle righe doganali**. Il passaggio al
paese della licenza è un'ipotesi, e va tenuta come indizio.

Non usato: il "numero di operazioni" di M2 conta operazioni, non righe di M. L'utilizzo per
paese di M2 è un possibile vincolo in più, ma in M è ripetuto su ogni riga del contratto: prima
va verificato come si somma.

## Modello

- Variabili booleane: licenza × paese (solo i paesi che hanno le sue categorie e un totale
  che la può contenere); licenza × numero MEF; riga M × paese; riga M × licenza.
- Importi in centesimi interi; tolleranze come nello strumento attuale.
- Le righe M e i pagamenti di licenze di anni non importati restano liberi: sono vincolati
  solo dai totali.
- Si scompone dove i totali sono indipendenti (anno, con o senza programma di cooperazione).
  La macchina ha un core: i tempi vanno misurati prima di promettere qualcosa.

## Risultati e gradi

- **Certo**: con i soli vincoli rigidi, imporre un altro paese rende il modello impossibile.
- **Probabile**: lo stesso paese in tutte le soluzioni con il punteggio migliore sugli indizi.
- **Non determinato**: altrimenti, con l'elenco dei paesi ancora possibili.
- Un tempo scaduto è "non determinato", mai "certo".
- Per spiegare un "certo": vincoli attivati da variabili di assunzione; il risolutore
  restituisce un insieme sufficiente (non per forza minimo), da tradurre in righe con pagina.

"Certo" vale rispetto ai vincoli e alle tabelle importate, non è un fatto stampato. Un vincolo
sbagliato produce certezze sbagliate: ognuno si misura prima di diventare rigido. Se il modello
intero non ha soluzione, si cercano e si elencano i vincoli che si contraddicono: nessuno viene
allentato in silenzio.

## Misura

1. `make eval-licences`: ricostruzioni fatte da persone. Oggi quasi tutti i casi sono di anni
   non importati.
2. Pagamenti MEF nascosti: il resto ritrova lo stesso paese? Oggi i totali da soli concordano
   con MEF 40 volte su 42.

Il risolutore sostituisce lo strumento solo se determina più licenze, non concorda peggio e non
dà alcun numero a una licenza diversa da quella che le persone danno per certa.

## Passi

1. Importare il 2023 (più dati per entrambi i metodi, e più casi di prova).
2. Chiedere il sì per `ortools`. Prototipo: solo licenze e totali B6/B7 di un anno. Misurare
   tempi e quante risultano certe. Fermarsi qui se non c'è guadagno.
3. Aggiungere i numeri MEF e i rimborsi.
4. Accoppiare licenze e righe doganali con M2 (maintainer, 2027-01-01: "è una buona idea").
5. Confrontare con lo strumento attuale e decidere.

## Limiti

Molte licenze resteranno indeterminabili: piccole, verso paesi con molte licenze, mai pagate.
Nel 2025 circa 500 delle non determinate hanno solo il valore ai fini doganali. Il guadagno non
è stato misurato.

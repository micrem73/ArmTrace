---
name: ricostruisci_licenza
description: Ricostruisce le licenze di esportazione di MAE A1 con il paese di destinazione dedotto, incrociando B7/B6, MEF II e Dogane, con un grado di affidabilità. Si può limitare a un paese, a un numero di autorizzazione, a un materiale o a un'azienda. Use when the user asks to reconstruct a licence or authorisation, or where a company or material was exported ("ricostruisci la licenza", "dove esporta", "quali licenze verso X").
---

# Ricostruisci licenza

Nessuna tabella stampa il paese accanto alla licenza: **ogni paese qui è una deduzione**.
Il metodo sta in `tools/licence_countries.py` (vedi `DECISIONS.md`, 2026-12-31). Non rifare
l'incrocio a mano e non cambiare i gradi. Copre tutti gli anni del database: pagamenti e Dogane
si incrociano tra gli anni (una licenza del 2024 può essere pagata o esportata nel 2025). Se la
richiesta non nomina un anno, chiedili tutti: `SELECT DISTINCT year FROM mae_a1`.

## 1. Filtri dalla richiesta

| La richiesta nomina | Opzione |
|---|---|
| un paese | `--paese "regno unito"` (nome intero, come stampato) |
| un numero di autorizzazione | `--numero 102270` (il numero MEF) |
| un materiale | `--materiale miscelator` (parte del testo; usa la radice) |
| un'azienda | `--azienda pravisani` (parte del nome) |

Si combinano. Senza filtri: il riepilogo di tutte le licenze. Se non sai come è scritto un
paese o un nome, usa `cerca` del server armtrace.

Dopo ogni modifica a `tools/licence_countries.py`: `make eval-licences` (confronto con le
ricostruzioni fatte da persone) e riporta i conteggi.

## 2. Esegui

```bash
python3 tools/build_site.py                      # solo se manca site/armtrace.sqlite
python3 tools/licence_countries.py 2024 2025 [filtri] # gli anni voluti; circa un minuto per due
```

Scrive sempre il file completo `Out/<anno>/autorizzazioni-paese.tsv` e stampa le licenze scelte
(le prime 20; `--tutte` per le altre). Se il comando si ferma perché i totali non tornano,
riportalo: non aggirare il controllo.

Il primo numero di autorizzazione di ogni anno sta in `lib/data/licence-numbers.tsv`. Per un anno
nuovo lo strumento lo calcola dai pagamenti esatti (scartati quelli che coincidono anche con una licenza di un anno precedente), lo salva lì e lo stampa: riporta il numero
all'utente, che lo può correggere (la regola è tarata su 2024 e 2025). Se lo strumento si ferma perché
i pagamenti sono troppo pochi o i numeri non crescono, chiedi il valore: non inventarlo.

## 3. Verifica le cifre prima di scriverle

Ogni importo che scrivi deve venire da `interroga`: ripesca le righe di `mae_a1`, `mae_b7`
(o `mae_b6`), `mef_ii` e `dog_a1c2_m` delle licenze che riporti, con `source_file` e
`pdf_page`. Se una riga non corrisponde a quella dello script, dillo.

In Dogane M `ammontare_in_valuta` è il valore dell'intero contratto, ripetuto su ogni riga: serve
solo a collegarlo alla licenza. L'esportato dell'anno è la **somma** di
`stato_avanzamento_annuale_euro` di tutte le righe del contratto, fatta con una query; una riga
sola ne è una parte. Riportali distinti (contratto, esportato nell'anno) e non dedurre che la
differenza uscirà in futuro: può riguardare anche anni precedenti (`utilizzo_anni_precedenti_euro`).

## 4. Rispondi

- Prima il risultato: paese e **grado**, poi la prova in parole.
- Ogni totale che viene da più righe (esportato in Dogana, più pagamenti, gruppo di licenze) va
  con la tabella delle righe che lo compongono, con il collegamento di ciascuna.
- Per ogni licenza: impresa, data, materiali, categorie, autorizzato (MAE), pagato (MEF),
  esportato (Dogane), ciascuno nella sua tabella o colonna, col collegamento alla pagina.
- "non determinato": elenca i paesi possibili senza sceglierne uno; se sono più di 5, di' quanti.
- Con `--paese`, tieni distinte le licenze attribuite da quelle in cui il paese è solo
  possibile, e riporta quante restano fuori perché hanno più di 5 paesi possibili (il comando
  lo dice; se non lo dice, nessuna).
- Limiti da dire: il paese è dedotto; "forte" non è certo; l'utilizzatore finale del MEF non
  è provato che sia il paese di destinazione; MEF e Dogane si legano per importo o
  descrizione, non per un numero stampato in A1; mancano le licenze degli anni non importati.
- `quantita`: autorizzate (MAE, sole voci materiale) ed esportate (righe Dogane collegate) per
  materiale, col grado Dogane. `quantita_non_attribuita` sono le altre unità degli stessi contratti:
  se c'è, dillo, l'uguaglianza non è tutto il contratto. Le quantità non cambiano il grado del paese.
- Lo strumento ritira i collegamenti che non reggono: un solo numero MEF per licenza; una riga
  Dogane con utilizzo di anni precedenti non è di una licenza di quell'anno; l'esportato verso un
  paese non supera Dogane M2. Se `prova` dice «Dogane ritirate», dillo: manca il collegamento, non
  è provato che la licenza non sia stata esportata.
- `anni_mef` e `anni_dogane` dicono in quale relazione stanno pagamenti ed esportazioni: dillo.

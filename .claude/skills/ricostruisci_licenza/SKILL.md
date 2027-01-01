---
name: ricostruisci_licenza
description: Ricostruisce le licenze di esportazione di MAE A1 di cui il paese di destinazione è dimostrabile, dai totali B7/B6, dai numeri MEF II e dalle Dogane. Si può limitare a un paese, a un numero di autorizzazione, a un materiale o a un'azienda. Use when the user asks to reconstruct a licence or authorisation, or where a company or material was exported ("ricostruisci la licenza", "dove esporta", "quali licenze verso X").
---

# Ricostruisci licenza

Nessuna tabella stampa il paese accanto alla licenza. Il risolutore (`tools/licence_proofs.py`,
vedi `DECISIONS.md`, 2027-01-01) dà un paese solo se **nessun altro è possibile** con i suoi
vincoli: grado `certo`, altrimenti `non determinato`. Nessuna ipotesi: non rifare l'incrocio a
mano e non collegare un pagamento a una licenza perché l'importo è uguale. Copre tutti gli anni
del database: se la richiesta non nomina un anno, chiedili tutti
(`SELECT DISTINCT year FROM mae_a1`).

## 1. Filtri dalla richiesta

| La richiesta nomina | Opzione |
|---|---|
| un paese | `--paese "regno unito"` (nome intero, come stampato) |
| un numero di autorizzazione | `--numero 102270` (il numero MEF) |
| un materiale | `--materiale miscelator` (parte del testo; usa la radice) |
| un'azienda | `--azienda pravisani` (parte del nome) |

Si combinano. Se non sai come è scritto un paese o un nome, usa `cerca` del server armtrace.

Dopo ogni modifica a `tools/licence_proofs.py` o `tools/licence_data.py`: `make eval-licences`
(confronto con le ricostruzioni fatte da persone) e riporta i conteggi.

## 2. Esegui

```bash
python3 tools/build_site.py                            # solo se manca site/armtrace.sqlite
python3 tools/licence_proofs.py 2024 2025 [filtri]     # molti minuti: avvialo in background
```

Se `Out/<anno>/autorizzazioni-certe.tsv` è più recente del database e del codice, leggi quello.
Il primo numero di autorizzazione di ogni anno sta in `lib/data/licence-numbers.tsv`. Per un anno
nuovo è calcolato dai pagamenti, salvato lì e stampato: riportalo all'utente, che lo può
correggere. Se lo script si ferma, riportalo: non aggirare il controllo.

## 3. Verifica le cifre prima di scriverle

Ogni importo che scrivi deve venire da `interroga`: ripesca le righe di `mae_a1`, `mae_b7`
(o `mae_b6`) e `mef_ii` delle licenze che riporti, con `source_file` e `pdf_page`. Se una riga
non corrisponde a quella dello script, dillo.

## 4. Rispondi

- Prima il risultato: paese e **grado** (`certo` o `non determinato`), poi la `prova` in parole.
- «Certo» vale rispetto ai vincoli, non è un dato stampato. Dillo, e di' se la prova usa i numeri
  MEF e le Dogane o i soli totali.
- Per ogni licenza: impresa, data, materiali, categorie, autorizzato (MAE) e, se c'è
  `numero_mef`, pagato (MEF), ciascuno nella sua colonna col collegamento alla pagina.
- "non determinato": elenca i paesi possibili senza sceglierne uno; se sono più di 5, di' quanti.
- Con `--paese`, tieni distinte le licenze certe da quelle in cui il paese è solo possibile.
- Senza `numero_mef` non si sa quale pagamento sia della licenza: non indicarne uno.
- I numeri MEF in `autorizzazioni-certe-scartati.txt` non stanno con le tabelle: se riguardano
  la richiesta, dillo.
- Mancano le licenze degli anni non importati.

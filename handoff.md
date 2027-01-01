# Passaggio di consegne: risolutore delle licenze (2027-01-01)

Branch `risolutore`. Decisioni: `DECISIONS.md`, le voci del 2027-01-01 sulle licenze (l'ultima
vale sulle precedenti). Piano di partenza: `plan-risolutore.md`.

## Che cosa c'è

Il vecchio strumento (`tools/licence_countries.py`) è **tolto** (maintainer: «servono
associazioni certe»); resta in git fino a `591e4cb`.

- `tools/licence_proofs.py`: il risolutore. Gradi `certo` o `non determinato`. Filtri
  `--paese`, `--numero`, `--materiale`, `--azienda`.
- `tools/licence_data.py`: lettura delle tabelle (funzioni riprese dal vecchio strumento).
- Skill `ricostruisci_licenza`, `tools/eval_licences.py`, il controllo automatico sui gradi
  (`.claude/hooks/guard.py`) e `tests/test_licence_proofs.py` seguono il risolutore.

```
python3 tools/build_site.py                          # se manca site/armtrace.sqlite
python3 tools/licence_proofs.py 2024 2025            # in background
```

`--senza-numeri`, `--senza-dogane`, `--senza-risolutore` tolgono un vincolo o CP-SAT.

## Vincoli

| vincolo | fonte |
|---|---|
| per anno e paese: numero, somma e categorie delle licenze | B7, B6 |
| ogni numero MEF è una e una sola licenza, della stessa impresa, di valore non inferiore al pagato, e va al suo utilizzatore finale (maintainer) | MEF II |
| l'esportato verso un paese non supera M2; il paese delle Dogane è quello della licenza | Dogane M, M2 |

**Nessun pagamento è collegato a una licenza per importo uguale** (può essere una rata).

## Stato: NON verificato sui dati

- Passano il lint e i test che non leggono il database.
- I test sul database (5), `make eval-licences` e l'esecuzione completa **non sono stati
  eseguiti fino in fondo** sul codice nuovo. Non si sa quante licenze risultino certe.
- La ricerca dei gruppi era troppo lenta (test fermi dopo 10 minuti); dopo la modifica che
  riusa le ricerche, il B7 2025 richiede 33 s. Il tempo totale non è misurato.

## Da fare

1. Eseguire `tests/test_licence_proofs.py` per intero, il risolutore su 2024 e 2025 e
   `make eval-licences`; riportare certe, numeri MEF assegnati e scartati.
2. Se è ancora lento: la ricerca dei gruppi (`by_groups`) e il ciclo sui numeri MEF in
   `prove_years`. Con 4 core le dimostrazioni CP-SAT si possono fare in parallelo.

## Da sapere

- Misure di prima (col collegamento per importo, ora tolto): soli totali 278 certe.
- Dei 1997 numeri MEF degli anni importati, 100 non possono essere nessuna licenza di A1.
- Sul B7 CP-SAT non trova nessuna soluzione.
- Il risolutore non mostra più esportato e quantità: quali righe Dogane siano di una licenza
  non è dimostrato.
- `make check` non è verde in questo worktree: mancano i PDF in `In/`.
- Il 2023 non è importato. Quando lo sarà, i primi numeri 2024 e 2025 in
  `lib/data/licence-numbers.tsv` non vengono ricalcolati: cancellare le righe.

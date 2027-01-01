# Passaggio di consegne: risolutore delle licenze (2027-01-01)

Branch `risolutore`. Piano: `plan-risolutore.md`. Decisioni: `DECISIONS.md`, «2027-01-01 — Licences:
what the totals prove».

## Che cosa c'è

- `tools/licence_proofs.py`: percorso a sé, grado «certo» o niente. Legge le tabelle con le
  funzioni di `licence_countries.py`.
- `tools/licence_countries.py`: ingresso facoltativo `proofs`; senza, le righe sono identiche a
  prima (controllato riga per riga). Grado nuovo `certo`.
- `tests/test_licence_proofs.py`: 12 test. `ortools` in `requirements.txt`.

```
python3 tools/build_site.py                              # se manca site/armtrace.sqlite
python3 tools/licence_proofs.py 2024 2025 --confronto    # molti minuti
```

Opzioni per togliere un vincolo: `--senza-mef`, `--senza-dogane`, `--senza-numeri`,
`--senza-risolutore` (solo limiti, senza `ortools`). Uscite in `Out/<anno>/`, non in git:
`autorizzazioni-certe.tsv` e `autorizzazioni-certe-scartati.txt` (numeri MEF non usati).

## Vincoli del risolutore

| vincolo | fonte |
|---|---|
| per anno e paese: numero, somma e categorie delle licenze | B7, B6 |
| destinazione = utilizzatore finale (maintainer) | MEF II, collegamenti `forte` |
| ogni numero MEF è una e una sola licenza (maintainer) | MEF II |
| l'esportato verso un paese non supera M2; il paese delle Dogane è quello della licenza | Dogane M, M2 |

## Misure (2024 e 2025, 5145 licenze)

| | determinate | certe |
|---|---|---|
| strumento attuale | 1062 | 0 |
| con le prove dei soli totali | 1193 | 278 |
| con le prove, più il vincolo MEF | 1215 | 917 |

**Non ancora misurati**: il vincolo Dogane e il vincolo sui numeri MEF. I test passano, ma sui
dati veri non c'è nessun risultato: i confronti erano ancora in corso al momento del commit.

Prima di scrivere il vincolo sui numeri: dei 1997 numeri MEF degli anni importati, 100 non
possono essere nessuna licenza di A1 (impresa assente 29, importo troppo grande 36, categorie
mancanti nel paese 35), 92 ne hanno una sola, 1803 più di una.

## Problemi aperti

- **Collegamento `forte` fissato come rigido**: «importo identico, dunque quella licenza» è
  un'ipotesi. In Ucraina 2024 i 7 collegamenti fanno 20.798.000 € contro 222.107.976,60 € di B7:
  il maintainer osserva che la licenza si paga in più anni, quindi un pagamento può essere la rata
  di una licenza più grande. Con il vincolo sui numeri MEF si può togliere il collegamento per
  importo; **da decidere**.
- Un «certo» che si appoggia al MEF vale quanto quel collegamento. I totali ne scoprono uno
  sbagliato solo quando ci vanno contro.
- Sul B7 CP-SAT non trova nessuna soluzione: lì lavorano solo i limiti e i numeri MEF con un
  candidato. Nessun grado «probabile».
- Il risolutore non usa la prova del «gruppo unico» dello strumento (almeno 85 licenze, misurate
  senza i vincoli MEF).
- `make check` non è verde in questo worktree: mancano i PDF in `In/`.
- Il 2023 non è importato (maintainer: per ora no).

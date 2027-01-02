# Passaggio di consegne: risolutore delle licenze (2027-01-02)

Branch `risolutore`. Decisioni: `DECISIONS.md`, le voci del 2027-01-01 sulle licenze (l'ultima
vale sulle precedenti). Piano di partenza: `plan-risolutore.md`.

## Che cosa c'è

- `tools/licence_proofs.py`: il risolutore, gradi `certo` o `non determinato`. Il vecchio
  `tools/licence_countries.py` è tolto (in git fino a `591e4cb`).
- `tools/licence_data.py`, `tools/eval_licences.py`, skill `ricostruisci_licenza`,
  `tests/test_licence_proofs.py`.
- `main` è unito nel branch (`a973e57`): il 2023 è nel database. `main` locale è avanti su
  `origin/main` e non è stato inviato.

```
python3 tools/build_site.py                                # se manca site/armtrace.sqlite
python3 tools/licence_proofs.py 2023 2024 2025             # in background, 1 h 13 min
```

## Vincoli

| vincolo | fonte |
|---|---|
| per anno e paese: numero, somma e categorie delle licenze | B7, B6 |
| ogni numero MEF è una e una sola licenza (e una licenza ha un solo numero), della stessa impresa, dell'anno della fascia del numero, di valore non inferiore al pagato in tutti gli anni, e va all'utilizzatore finale (maintainer) | MEF II |
| l'esportato verso un paese non supera M2 | Dogane M, M2 |

## Risultati (run del 2027-01-01 su 2023-2025)

| anno | licenze | certe | certe con numero MEF | aperte al limite di tempo (B6) |
|---|---|---|---|---|
| 2023 | 2101 | 198 | 127 | 74 |
| 2024 | 2569 | 269 | 108 | 85 |
| 2025 | 2576 | 223 | 60 | 164 |

- 377 numeri MEF non usati (376 senza licenza libera, 1 con due paesi):
  `Out/2025/autorizzazioni-certe-scartati.txt` (`Out/*/autorizzazioni-certe*` non è in git).
- 2023: SLOVENIA (numeri 2039, 5452) non sta con B7; per ISRAELE B7 non sta con M2 2024.
- Primi numeri (`lib/data/licence-numbers.tsv`) ricalcolati con il 2023 senza salvare:
  invariati, niente da cancellare.

## Battaggion contro le ricerche umane (`tests/evals/licences-human.tsv`)

- Licenze 2023-2024: 1 su 4 confermata (05/06/2023, India, n. 91241); le altre `non determinato`.
- MEF e Dogane coincidono, salvo il pagamento 2023 del n. 69855.
- La licenza del 05/06/2023 ha nel file un importo diverso da quello del database:
  `eval_licences.py` richiede l'importo identico, quindi non la abbina. PDF non controllato.
- Il 2025 storna sul n. 90789 tutto il pagato 2023 e 2024.

## Problemi aperti sulle regole (da portare al maintainer)

1. **Uzbekistan**: non è nel B7 2023, ma il MEF lo dà come utilizzatore finale del n. 91254,
   pagato dal 2023. La licenza del 13/07/2023 (l'attribuzione umana) non può andarci.
2. **Quattro numeri nella fascia 2023** (90789, 91241, 91254, 92214) e **due licenze**
   Battaggion nel 2023: 91254 e 92214 scartati. Una delle ipotesi non regge.
3. **Indizio dai contratti doganali** (percentuali esatte, non un legame stampato):
   - 91254: 30% (2023) e 60% (2024) del contratto 959.140, dentro la licenza del 13/07/2023;
   - 91241: 15% e 30% del contratto 4.029.360, **più grande** della licenza del 05/06/2023 e di
     ogni licenza Battaggion 2023-2025. Se è giusto, il `certo` su quella licenza è sbagliato
     e il 91241 può essere di una licenza precedente al 2023;
   - 92214: nessuna percentuale netta.

Idea non provata: confrontare i pagamenti MEF con i contratti delle Dogane per percentuali
esatte, su tutte le imprese, per vedere quanti `certo` contraddice.

## Esempio controllato

Milano Systems, n. 91832 (Turchia): `certo` per la licenza del 30/06/2023 da 12.800.000, pagata
in tre anni. Le Dogane non mostrano export con il suo nome; mostrano uscita per intero nel 2025
l'altra licenza della stessa data (video tracking, 4.200.000).

## Da fare, non verificato

- `make eval-licences`: **non eseguito** sul codice nuovo.
- `make check`: **non eseguito** dopo l'unione (interrotto dal maintainer); in questo worktree
  può fallire perché mancano i PDF in `In/`.
- `tests/test_licence_proofs.py`: i test sul database non sono stati eseguiti per intero.
- Le 323 licenze aperte al limite di tempo (B6) potrebbero dare altri `certo` con un limite più
  alto; con 3 core le dimostrazioni CP-SAT si possono fare in parallelo.
- 2022 non importato: servirebbe per le licenze precedenti al 2023.

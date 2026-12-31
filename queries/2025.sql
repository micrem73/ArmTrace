-- ArmTrace: dieci domande alla Relazione 2025 (legge 185/1990)
--
-- Ogni query è anche tra le domande della scheda SQL dell'esploratore
-- (https://micrem73.github.io/ArmTrace/, tools/build_site.py la carica nella tabella
-- esempio) e gira in Out/2025/armtrace-2025.sqlite. Le righe che portano source_file e
-- pdf_page rimandano alla pagina della relazione da cui il valore è letto.
--
-- Forma: `-- N. Titolo` su una riga, il testo nelle righe di commento sotto, poi la query.
--
-- Le tabelle della relazione vengono da tre amministrazioni che non si parlano:
-- il Ministero degli Esteri autorizza (MAE), le Dogane registrano ciò che esce
-- davvero (DOG), le banche segnalano i pagamenti al Tesoro (MEF). ArmTrace dà a
-- ogni impresa un identificativo unico (id_ditta), così le tre fonti si confrontano.


-- 1. Dove vanno le autorizzazioni del 2025
--    Il valore autorizzato per paese e la sua quota dell'anno. Un solo paese, con tre
--    licenze, vale un terzo del totale.
--    Ricalca la tabella MAE B1 della relazione: valori, incidenza e ordine sono stampati.
SELECT paese_di_destinazione AS paese, autorizzazioni, valore_euro,
       round(100.0 * valore_euro / (SELECT sum(valore_euro) FROM mae_b1 WHERE year = 2025), 1) AS quota_pct,
       source_file, pdf_page
FROM mae_b1
WHERE year = 2025
ORDER BY valore_euro DESC
LIMIT 15;


-- 2. Compensi di intermediazione: per quale paese, a quale impresa
--    Le righe delle banche (MEF II) con causale "Compensi intermediazione", per paese
--    utilizzatore e impresa. Nessuna tabella della relazione le riassume così: i
--    riepiloghi le mettono insieme agli altri importi accessori.
SELECT coalesce(t.utilizzatore_finale, a.utilizzatore_finale) AS paese,
       c.name AS impresa, count(*) AS segnalazioni,
       count(DISTINCT coalesce(t.numero_autorizzazione, a.numero_autorizzazione)) AS autorizzazioni,
       round(sum(t.totale)) AS importo_euro,
       min(t.source_file) AS source_file, min(t.pdf_page) AS pdf_page
FROM mef_ii t
LEFT JOIN mef_ii a ON a.year = t.year AND a.row_ord = t.riga_autorizzazione
LEFT JOIN company c ON c.id = t.id_ditta
WHERE t.year = 2025 AND t.causale = 'Compensi intermediazione'
GROUP BY 1, t.id_ditta
ORDER BY importo_euro DESC
LIMIT 20;


-- 3. Autorizzato non è esportato
--    Per paese, le esportazioni definitive svolte nel 2025 (Dogane, su licenze di
--    qualsiasi anno) accanto alle licenze rilasciate nel 2025 (MAE). Indonesia: 189
--    milioni autorizzati, 1,16 miliardi usciti.
SELECT d.paese,
       d.numero_operazioni_svolte AS operazioni_doganali,
       round(d.stato_avanzamento_annuale_euro) AS esportato_2025_euro,
       round(b.valore_euro) AS autorizzato_2025_euro,
       d.source_file, d.pdf_page
FROM dog_a1c2_m2 d
LEFT JOIN mae_b1 b ON b.year = d.year AND b.id_nazione = d.id_nazione
WHERE d.year = 2025
ORDER BY d.stato_avanzamento_annuale_euro DESC
LIMIT 15;


-- 4. La stessa impresa nelle tre fonti
--    Licenze (MAE A2), esportazioni svolte (Dogane M1) e pagamenti segnalati dalle
--    banche (MEF II). I nomi cambiano da ministero a ministero ("LEONARDO S.p.A.",
--    "LEONARDO S.P.A."): id_ditta li unisce.
WITH lic AS (SELECT id_ditta, sum(autorizzazioni) AS n, sum(valore_euro) AS v
             FROM mae_a2 WHERE year = 2025 GROUP BY id_ditta),
     dog AS (SELECT id_ditta, sum(numero_operazioni_svolte) AS n, sum(stato_avanzamento_annuale_euro) AS v
             FROM dog_a1c2_m1 WHERE year = 2025 GROUP BY id_ditta),
     ban AS (SELECT id_ditta, count(*) AS n, sum(totale) AS v
             FROM mef_ii WHERE year = 2025 AND causale = 'Importo Transazione' GROUP BY id_ditta)
SELECT c.name AS impresa,
       lic.n AS licenze_2025, round(lic.v) AS autorizzato_euro,
       dog.n AS operazioni_dogana, round(dog.v) AS esportato_euro,
       ban.n AS transazioni_bancarie, round(ban.v) AS incassato_euro
FROM company c
LEFT JOIN lic ON lic.id_ditta = c.id
LEFT JOIN dog ON dog.id_ditta = c.id
LEFT JOIN ban ON ban.id_ditta = c.id
WHERE coalesce(lic.v, 0) + coalesce(dog.v, 0) + coalesce(ban.v, 0) > 0
ORDER BY coalesce(lic.v, 0) + coalesce(dog.v, 0) DESC
LIMIT 20;


-- 5. Quanto è concentrato il settore
--    Le prime dieci imprese per valore autorizzato e la quota cumulata. La prima vale
--    più della metà dell'anno.
WITH tot AS (SELECT sum(valore_euro) AS t FROM mae_a2 WHERE year = 2025),
     r AS (SELECT operatore, valore_euro, source_file, pdf_page,
                  row_number() OVER (ORDER BY valore_euro DESC) AS pos
           FROM mae_a2 WHERE year = 2025)
SELECT pos, operatore, round(valore_euro) AS valore_euro,
       round(100.0 * valore_euro / t, 1) AS quota_pct,
       round(100.0 * sum(valore_euro) OVER (ORDER BY pos) / t, 1) AS cumulata_pct,
       source_file, pdf_page
FROM r, tot
WHERE pos <= 10;


-- 6. Armi, munizioni, bombe e missili fuori da UE e NATO
--    I paesi le cui licenze 2025 comprendono le categorie 001-004 della Lista militare
--    (MAE B7, che non comprende le licenze dei programmi di cooperazione, elencate in
--    B6), escluse l'Europa UE/NATO della tabella B4 e i due membri NATO del Nord
--    America.
WITH paese AS (SELECT row_ord, paese_di_destinazione, id_nazione, n_aut, valore_euro,
                      source_file, pdf_page
               FROM mae_b7 WHERE year = 2025 AND paese_di_destinazione IS NOT NULL),
     area AS (SELECT id_nazione, area_geografica FROM mae_b4 WHERE year = 2025)
SELECT p.paese_di_destinazione AS paese, area.area_geografica AS area,
       p.n_aut AS autorizzazioni, round(p.valore_euro) AS valore_euro,
       group_concat(c.cat || ' ' || c.descrizione_categoria_materiali, '; ') AS categorie,
       p.source_file, p.pdf_page
FROM mae_b7 c
JOIN paese p ON p.row_ord = c.riga_paese
LEFT JOIN area ON area.id_nazione = p.id_nazione
WHERE c.year = 2025 AND c.cat IN ('001', '002', '003', '004')
  AND area.area_geografica NOT LIKE 'EUROPA  (MEMBRI%'
  AND p.id_nazione NOT IN (SELECT id FROM country_name
                           WHERE name IN ('STATI UNITI D''AMERICA', 'CANADA'))
GROUP BY p.row_ord
ORDER BY p.valore_euro DESC;


-- 7. Le banche dell'export di armi
--    Gli importi segnalati al Tesoro sulle esportazioni definitive (MEF AA), per banca,
--    con la quota del totale.
--    Ricalca la tabella MEF AA della relazione, che ha una riga per sportello; qui le righe
--    di una banca sono sommate e la quota è calcolata.
SELECT b.name AS banca, count(*) AS sportelli,
       round(sum(a.importi_segnalati)) AS importi_segnalati,
       round(100.0 * sum(a.importi_segnalati) / (SELECT sum(importi_segnalati) FROM mef_aa WHERE year = 2025), 1) AS quota_pct,
       min(a.source_file) AS source_file, min(a.pdf_page) AS pdf_page
FROM mef_aa a
JOIN bank b ON b.id = a.id_banca
WHERE a.year = 2025
GROUP BY b.id
ORDER BY importi_segnalati DESC
LIMIT 15;


-- 8. Chi incassa da quale paese
--    Somma per impresa e paese le transazioni sulle esportazioni definitive (MEF II). La
--    relazione dà i totali per paese (MEF AA1) e per impresa (MEF AA2), ma non dice quale
--    impresa ha incassato da quale paese. Il paese è stampato solo sulla riga che apre
--    l'autorizzazione: riga_autorizzazione lo porta alle righe che seguono.
SELECT c.name AS impresa,
       coalesce(t.utilizzatore_finale, a.utilizzatore_finale) AS paese,
       count(*) AS transazioni, round(sum(t.totale)) AS incassato_euro,
       min(t.source_file) AS source_file, min(t.pdf_page) AS pdf_page
FROM mef_ii t
LEFT JOIN mef_ii a ON a.year = t.year AND a.row_ord = t.riga_autorizzazione
LEFT JOIN company c ON c.id = t.id_ditta
WHERE t.year = 2025 AND t.causale = 'Importo Transazione'
GROUP BY t.id_ditta, 2
ORDER BY incassato_euro DESC
LIMIT 20;


-- 9. Scheda paese: Israele in tutte le fonti
--    Le righe dei riepiloghi per paese di MAE e Dogane e i pagamenti segnalati al Tesoro.
--    Una tabella senza righe per il paese non compare (Israele: nessuna licenza di
--    esportazione definitiva nel 2025). Le righe non vanno sommate: misurano cose diverse
--    e possono sovrapporsi; i pagamenti al Tesoro sono distinti per causale. Per un altro paese, cambiare il nome nella prima riga: vale
--    una qualsiasi delle grafie stampate (tabella country_name).
WITH p(id) AS (SELECT id FROM country_name WHERE name = 'ISRAELE')
SELECT 'MAE B1: autorizzazioni all''esportazione definitiva' AS dato,
       autorizzazioni AS numero, valore_euro AS euro, source_file, pdf_page
  FROM mae_b1, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MAE D: autorizzazioni all''esportazione temporanea', autorizzazioni, valore_euro, source_file, pdf_page
  FROM mae_d, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MAE G1: autorizzazioni all''importazione definitiva', autorizzazioni, valore_euro, source_file, pdf_page
  FROM mae_g1, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MAE I: autorizzazioni all''importazione temporanea', autorizzazioni, valore_euro, source_file, pdf_page
  FROM mae_i, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MAE M2: intermediazioni', num, valore_in_euro, source_file, pdf_page
  FROM mae_m2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MAE N2: licenze globali di progetto, ' || movimentazioni, spedizioni_nr, valore_in_euro, source_file, pdf_page
  FROM mae_n2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MAE O2: licenze globali di trasferimento, ' || movimentazioni, spedizioni_nr, valore_in_euro, source_file, pdf_page
  FROM mae_o2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MAE P2: autorizzazioni generali ' || tipologia || ', ' || movimentazioni, spedizioni_nr, valore_in_euro, source_file, pdf_page
  FROM mae_p2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane M2: esportazioni definitive', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c2_m2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane M2 appendice: riesportazioni', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c2_m2appendice, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane N2: esportazioni temporanee', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c2_n2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane O2: importazioni definitive', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c2_o2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane O2 appendice: reimportazioni', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c2_o2appendice, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane P2: importazioni temporanee', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c2_p2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane N2: esportazioni temporanee, programmi intergovernativi', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c89_n2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane O2: importazioni definitive, programmi intergovernativi', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c89_o2, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane O2 appendice: reimportazioni, programmi intergovernativi', numero_operazioni_svolte, stato_avanzamento_annuale_euro, source_file, pdf_page
  FROM dog_a1c89_o2appendice, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane MG13: licenze globali di progetto, esportazioni definitive', numero_operazioni_svolte, valore_euro, source_file, pdf_page
  FROM dog_a11c5bis_mg13, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane MG14: licenze globali di progetto, esportazioni temporanee', numero_operazioni_svolte, valore_euro, source_file, pdf_page
  FROM dog_a11c5bis_mg14, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane MG15: licenze globali di progetto, riesportazioni', numero_operazioni_svolte, valore_euro, source_file, pdf_page
  FROM dog_a11c5bis_mg15, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane MG16: licenze globali di progetto, importazioni definitive', numero_operazioni_svolte, valore_euro, source_file, pdf_page
  FROM dog_a11c5bis_mg16, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane MG17: licenze globali di progetto, importazioni temporanee', numero_operazioni_svolte, valore_euro, source_file, pdf_page
  FROM dog_a11c5bis_mg17, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane MG18: licenze globali di progetto, reimportazioni', numero_operazioni_svolte, valore_euro, source_file, pdf_page
  FROM dog_a11c5bis_mg18, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'Dogane MT13: trasferimenti nell''UE con autorizzazioni globali', numero_operazioni_svolte, valore_euro, source_file, pdf_page
  FROM dog_a10quater_mt13, p WHERE year = 2025 AND id_nazione = p.id
UNION ALL
SELECT 'MEF GG: pagamenti su esportazioni definitive (autorizzazioni), ' || coalesce(causale, 'senza causale'),
       count(DISTINCT numero_autorizzazione), sum(totale), min(source_file), min(pdf_page)
  FROM mef_gg, p WHERE year = 2025 AND id_nazione = p.id
  GROUP BY causale
UNION ALL
SELECT 'MEF GG1: pagamenti su esportazioni temporanee (autorizzazioni), ' || coalesce(causale, 'senza causale'),
       count(DISTINCT numero_autorizzazione), sum(totale), min(source_file), min(pdf_page)
  FROM mef_gg1, p WHERE year = 2025 AND id_nazione = p.id
  GROUP BY causale
UNION ALL
SELECT 'MEF HH: pagamenti su importazioni definitive (autorizzazioni), ' || coalesce(causale, 'senza causale'),
       count(DISTINCT numero_autorizzazione), sum(totale), min(source_file), min(pdf_page)
  FROM mef_hh, p WHERE year = 2025 AND id_nazione = p.id
  GROUP BY causale
UNION ALL
SELECT 'MEF HH1: pagamenti su importazioni temporanee (autorizzazioni), ' || coalesce(causale, 'senza causale'),
       count(DISTINCT numero_autorizzazione), sum(totale), min(source_file), min(pdf_page)
  FROM mef_hh1, p WHERE year = 2025 AND id_nazione = p.id
  GROUP BY causale
UNION ALL
SELECT 'MEF UE: importazioni intracomunitarie (segnalazioni), ' || coalesce(causale, 'senza causale'), count(*), sum(totale), min(source_file), min(pdf_page)
  FROM mef_ue, p WHERE year = 2025 AND id_nazione = p.id
  GROUP BY causale
UNION ALL
SELECT 'MEF LGP: licenze globali di programma (segnalazioni)', count(*), sum(importi), min(source_file), min(pdf_page)
  FROM mef_lgp, p WHERE year = 2025 AND id_nazione = p.id
  GROUP BY id_nazione;


-- 10. I programmi intergovernativi della Difesa
--    Chi li costruisce e con quali paesi (Difesa, annesso 4).
--    Ricalca la tabella dell'annesso 4 della relazione, riga per riga.
SELECT nr, programma, tipologia, paesi_partecipanti, ditte_italiane_partecipanti,
       source_file, pdf_page
FROM difesa_4
WHERE year = 2025
ORDER BY CAST(nr AS INTEGER);

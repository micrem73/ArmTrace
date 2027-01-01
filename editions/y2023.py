"""2023 edition: Doc. LXVII n. 2 (leg. XIX), three volumes.

What is true of this edition only. Everything else is lib/engine.py, shared by
every year; a function named in engine.OVERRIDES may be redefined here when this
layout needs its own version.

  * vol. I: Presidenza, MAE (tables from printed 77), Difesa (875), Interno (941).
  * vol. II: MEF relation (943) and tables (952).
  * vol. III: Agenzia delle dogane relation (1519) and tables (1532).

The Difesa section of vol. I (pdf p879-944) and the Interno page (p945) are
scanned images with no text layer, so no detector can see them. The Difesa
annexes are declared below by page range, read off the scans (decided
2026-10-19, DECISIONS.md); the Interno summary is not a table, as in 2025.
"""

# Three volumes in one run: the folios run on across all three (INDICE, vol. I p3).
VOLUME = "all"

# Reading rules this edition's layout asks for (lib/rules.py): each is off for
# every other year. A year that prints the same may name it too.
RULES = (
    "join_split_words", "loose_full_stops", "space_under_glyph", "one_word_line_is_prose",
    "long_decimals", "group_name_spaces", "bare_year_labels", "year_left_of_header",
    "header_without_top_rule", "closed_grid", "value_centred_between_lines",
    "wrapped_category", "year_beside_first_row", "total_label_in_first_column",
    "two_columns_per_year", "unnumbered_ranking", "legend_outside_cut", "sections_in_boxes",
    "total_of_all_rows", "category_total_rows", "ocr_record_over_pages",
    "ocr_doubtful_half_turn", "ocr_euro_sign", "mln_unit",
)

# (authority, article, code, first pdf page, last pdf page). The article is the
# one each annex prints (3A-3C: "art. 2 comma 6 L. 185/90"), filed as in 2025:
# Annesso 2 is the Registro Nazionale delle Imprese (art. 5), Annesso 4 cites none.
_DIFESA_SCANNED = (
    ("DIFESA", "A5", "2", 926, 930),       # printed 922-926, company register
    ("DIFESA", "A2C6", "3A", 931, 932),    # printed 927-928, nulla osta 2023
    ("DIFESA", "A2C6", "3B", 933, 938),    # printed 929-934, nulla osta 2020-2023
    ("DIFESA", "A2C6", "3C", 939, 940),    # printed 935-936, two charts
    ("DIFESA", None, "4", 941, 944),       # printed 937-940, co-production programmes
)


def declared_tables(report):
    """The scanned Difesa annexes of vol. I; nothing elsewhere."""
    if report != "2023_LXVII_n2_VOLUME_I.pdf":
        return []
    return [{"authority": a, "article": art, "code": c, "start": s, "end": e}
            for a, art, c, s, e in _DIFESA_SCANNED]


# Header words only this edition prints (maintainer, 2027-01-01), added to the
# agreed labels of `lib/data/columns.tsv` for 2023 alone.
_VAR = "Var. Y/Y-1|Var. Y/Y-2|Var. Y/Y-3"
COLUMN_LABELS = {
    ("MAE/T1", "variaz_valore"): _VAR,
    ("MAE/T1", "variaz_numero"): _VAR,
    ("MAE/T2", "voce"): "Valori",
    ("MAE/T2", "valore"): "Y-8|Y-7|Y-6|Y-5",
    ("MAE/T4", "fascia"): "Fasce di valori",
    ("MAE/T13", "ripartizione"): "Tipologia",
    ("MAE/T13", "voce"): "ML",
    ("MAE/T23", "ripartizione"): "Tipologia",
    ("MAE/T23", "voce"): "Military List",
    ("MAE/T9", "valore_mio_euro"): "milioni di €",
    ("MAE/T9", "numero_licenze"): "autorizzazioni",
    ("MAE/T21", "valore"): "Valore in €",
}
# T5's value block, named in mln: its total line and N. licenze's.
COLUMN_AGAINST = {("MAE/T5", "misura"): {"Valore in mln €": "Valore in mln €",
                                         "N. licenze": "N. licenze"}}
# T21 prints its years side by side here, not one block per year.
READERS = {"MAE/T21": "read_year_pairs"}
# F1 prints one record's amount half a line over its item (p791).
HALVES = ("MAE/F1",)
# The scanned 3B (OCR reads the grid only): its header's labels, and what is
# boxed under the grid on p938, both read on the page images.
# 3A prints the request and the country, and no company (maintainer, 2027-01-01):
# two columns of its own; `DATA` is the release date.
EXTRA_COLUMNS = {"DIFESA/A2C6/3A": [
    # (column, type, labels, column it follows, column it is of)
    ("istanza", "code", "ISTANZA n.", "n", None),
    ("paese", "text", "PAESE", "data_rilascio_aut", None),
    ("id_nazione", "country", "", None, "paese")]}
SCAN_COLUMNS = {"DIFESA/A2C6/3A": [
    "n", "istanza", "data_rilascio_aut", "paese", "volume_autorizzato",
    "scadenza_autorizz", "incassi", "note"]}
SCAN_LABELS = {"DIFESA/A2C6/3A": [
    "N.", "ISTANZA n.", "DATA", "PAESE", "Volume autorizzato", "Scadenza Autorizz.",
    "Incassi dal 01/01/23 al 31/12/2023", "NOTE"],
    "DIFESA/A2C6/3B": [
    "N° ORD.", "Istanza n.", "Importo autorizzato", "2020", "2021", "2022", "2023",
    "Incasso Totale del quadriennio (2020-2024)",
    "Residuo eventuale da incassare (diff. tra autorizzato ed incassato)"]}
SCAN_TOTALS = {("DIFESA/A2C6/3B", 938): [
    "Totale", "", "", "15.193.716,79 €", "4.916.990,09 €", "19.804.651,00 €",
    "45.080.735,57 €", "84.996.093,45 €", ""]}
SCAN_SUMMARY = {("DIFESA/A2C6/3A", 932): [
    ("TOTALE AUTORIZZATO NEL 2023", "680.821.692,88 €"),
    ("TOTALE INCASSATO DALL'INDUSTRIA NEL 2023", "8.768.674,39 €")],
    ("DIFESA/A2C6/3B", 938): [
    ("INCASSI 2023 DI OPERAZIONI AUTORIZZATE 2023", "8.768.674,39 €"),
    ("INCASSI 2023 DI OPERAZIONI AUTORIZZATE ANNI PRECEDENTI", "36.312.061,18 €")]}
TOTALS = (("MAE/T15", "^Totali per anno$", "sum rows"),
          ("MAE/T1", r"^TOTALE EXP \+ IMP$", "sum rows"),
          # T23's types after the materials print no rows of their own; its
          # grand total adds up the four type totals.
          ("MAE/T23", "^(TECNOLOGIE|SERVIZI|RICAMBI)$", "-"),
          ("MAE/T23", "^TOTALE$", "sum over total"))

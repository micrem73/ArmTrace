"""2022 edition: Doc. LXVII n. 1 (leg. XIX), two volumes.

What is true of this edition only. Everything else is lib/engine.py, shared by
every year; a function named in engine.OVERRIDES may be redefined here when this
layout needs its own version.

  * vol. I: Presidenza, MAE (tables from printed 77), Difesa (947), Interno (1014).
  * vol. II: MEF relation (1015) and tables (1024), Agenzia delle dogane
    relation (1589) and tables (1602).

The Difesa section of vol. I is scanned images with no text layer (pdf
p952-957, p999-1017), around the Gazzetta Ufficiale's Elenco Materiali
(Annesso 1, p958-998, pasted in, no table). The other annexes are declared below
by page range, read off the scans, as in 2023. The Interno section is a cover
and a blank page.
"""

VOLUME = "both"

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
    # This edition's own: Identity-H fonts read by glyph number.
    "cid_glyphs",
    # ... and faux bold printed in partial copies (MAE E, I, L).
    "faux_bold_pieces",
    # ... and grids drawn as a picture under the text (MAE N1-P2).
    "image_rules",
    # ... and T6 (position after the 2022 value, `mdi`).
    "position_after_first_year",
    # ... and P1's `nessuna movimentazione` begun in the country column.
    "no_movement_from_text_column",
    # ... and E's second currency box under one record.
    "currency_printed_twice",
    # ... and the pale rules of the scanned 3A and 3B.
    "ocr_faint_rules",
    "list_reason_over_pages",
    "heading_among_blanks",
    "join_past_blanks",
    "company_heading_is_no_note",
    # ... and N1's amounts set low, P2's movement centred in unruled blocks.
    "amounts_set_low",
    "label_centred_in_block",
)

# (authority, article, code, first pdf page, last pdf page), filed as in 2023.
_DIFESA_SCANNED = (
    ("DIFESA", "A5", "2", 999, 1003),      # printed 995-999, company register
    ("DIFESA", "A2C6", "3A", 1004, 1005),  # printed 1000-1001, nulla osta 2022
    ("DIFESA", "A2C6", "3B", 1006, 1011),  # printed 1002-1007, nulla osta 2019-2022
    ("DIFESA", "A2C6", "3C", 1012, 1013),  # printed 1008-1009, two charts
    ("DIFESA", None, "4", 1014, 1017),     # printed 1010-1013, co-production programmes
)


# Header words only this edition prints added to the agreed labels of
# `lib/data/columns.tsv` for 2022 alone; the MAE ones as 2023 prints them.
_VAR = "Var. Y/Y-1|Var. Y/Y-2|Var. Y/Y-3"
COLUMN_LABELS = {
    ("MAE/T6", "valore"): "Y-5",
    ("MAE/T6", "unita"): "Y-5",
    ("MAE/T6", "posizione"): "Y-5",
    ("MEF/REL/KK1", "intermediari"): "Istituti di credito",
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

# The Dogane headers print "Quantit": their font has no "à" glyph there.
COLUMN_LABELS.update({(key, "quantita"): "Quantit" for key in (
    *(f"DOG/A1C2/{c}" for c in ("M", "MAPPENDICE", "N", "O", "OAPPENDICE", "P")),
    *(f"DOG/A11C5BIS/MG{i}" for i in range(1, 13)),
    *(f"DOG/A10QUATER/MT{i}" for i in (1, 7)))})
# T5's value block, named in mln: its total line and N. licenze's.
COLUMN_AGAINST = {("MAE/T5", "misura"): {"Valore in mln €": "Valore in mln €",
                                         "N. licenze": "N. licenze"}}
# T21 prints its years side by side here, not one block per year.
READERS = {"MAE/T21": "read_year_pairs"}
# F1 prints one record's amount half a line over its item (p791).
HALVES = ("MAE/F1",)
# F1's later headers lose walls, A4's last page prints none: the first header's
# columns, moved to where the page draws them.
SAME_COLUMNS = ("MAE/F1", "MAE/A4")
# T4's band label wraps over its values' and percentages' lines.
WRAPPED_STUBS = ("MAE/T4",)
TOTALS = (
          ("MAE/T15", "^Totali per anno$", "sum rows"),
          ("MAE/T1", r"^TOTALE EXP \+ IMP$", "sum rows"),
          # T23's types after the materials print no rows of their own; its
          # grand total adds up the four type totals.
          ("MAE/T23", "^(TECNOLOGIE|SERVIZI|RICAMBI)$", "-"),
          ("MAE/T23", "^TOTALE$", "sum over total"))

# The scanned 3A and 3B (OCR reads the grid only): header labels and the totals
# boxed under the grids (p1005, p1011), read on the page images. 3A prints the
# request and the country, no company, as 2023 does: two columns of its own.
EXTRA_COLUMNS = {"DIFESA/A2C6/3A": [
    ("istanza", "code", "ISTANZA n.", "n", None),
    ("paese", "text", "PAESE", "data_rilascio_aut", None),
    ("id_nazione", "country", "", None, "paese")]}
SCAN_COLUMNS = {"DIFESA/A2C6/3A": [
    "n", "istanza", "data_rilascio_aut", "paese", "volume_autorizzato",
    "scadenza_autorizz", "incassi", "note"]}
SCAN_LABELS = {"DIFESA/A2C6/3A": [
    "N.", "ISTANZA n.", "DATA", "PAESE", "Volume autorizzato", "Scadenza Autorizz.",
    "Incassi dal 01/01/22 al 31/12/2022", "NOTE"],
    "DIFESA/A2C6/3B": [
    "N° ORD.", "Istanza n.", "Importo autorizzato", "2019", "2020", "2021", "2022",
    "Incasso Totale del quadriennio (2019-2022)",
    "Residuo eventuale da incassare (diff. tra autorizzato ed incassato)"]}
SCAN_TOTALS = {("DIFESA/A2C6/3A", 1005): [
    "TOTALE", "", "", "", "1.884.067.625,00 €", "", "1.021.238,32 €", ""],
    ("DIFESA/A2C6/3B", 1011): [
    "Totale", "", "", "42.844.087,48 €", "15.193.716,79 €", "4.916.990,09 €",
    "19.804.651,00 €", "82.759.445,36 €", ""]}


def declared_tables(report):
    """The scanned Difesa annexes of vol. I; nothing elsewhere."""
    if report != "2022_LXVII_n1_VOLUME_I.pdf":
        return []
    return [{"authority": a, "article": art, "code": c, "start": s, "end": e}
            for a, art, c, s, e in _DIFESA_SCANNED]

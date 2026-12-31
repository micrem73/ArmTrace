"""The MCP server on the database in the repo: refusals, warnings, sources (specs.md M2-M6)."""
import asyncio
import importlib.util
import json
import re
import sqlite3
import time

import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import armtrace_mcp as srv
from tools import build_site, eval_questions

A1_RULE = ("CASE WHEN val_fini_dog_raw IS NOT NULL THEN 0 ELSE "
           "COALESCE(euro, CASE WHEN valuta = 'EUR' THEN ammontare END, 0) END")
II_JOIN = ("FROM mef_ii t LEFT JOIN mef_ii a ON a.year = t.year AND a.row_ord = t.riga_autorizzazione "
           "WHERE coalesce(t.utilizzatore_finale, a.utilizzatore_finale) = 'ISRAELE'")


@pytest.fixture(scope="module", autouse=True)
def database(tmp_path_factory):
    # The expected figures are the 2025 report's: the database holds that year alone,
    # whatever other years the repo has.
    root = tmp_path_factory.mktemp("root")
    (root / "Out").mkdir()
    (root / "Out" / "2025").symlink_to(build_site.ROOT / "Out" / "2025")
    for name in ("In", "queries", "web"):
        (root / name).symlink_to(build_site.ROOT / name)
    path, _ = build_site.build(root, tmp_path_factory.mktemp("mcp") / "site")
    before, srv.DB = srv.DB, path
    yield path
    srv.DB = before


@pytest.mark.parametrize("sql", [
    "DELETE FROM mae_a1",
    "UPDATE bank SET name = ''",
    "WITH t AS (SELECT 1) INSERT INTO bank SELECT 1, 'x'",
    "SELECT 1; DROP TABLE mae_a1",
    "SELECT 1 /* ; */ ; DELETE FROM bank",
    "SELECT 1 -- \n; DELETE FROM bank",
    "CREATE TEMP TABLE z (a)",
    "ATTACH DATABASE '/tmp/x' AS y",
    "PRAGMA query_only = 0",
    "SELECT * FROM pragma_table_info('bank')",
    "VACUUM INTO '/tmp/x'",
    "SELECT load_extension('x')",
    "SELECT hex(zeroblob(900000000))",
    "SELECT nothing FROM nowhere",
    "SELECT 1 \x00",
    "",
])
def test_anything_but_one_select_is_refused(sql, database):
    before = database.read_bytes()
    if sql:
        with pytest.raises(ToolError, match="query rifiutata"):
            srv.interroga(sql)
    else:
        assert srv.interroga(sql)["righe"] == []
    assert database.read_bytes() == before


def test_time_and_rows_are_limited(monkeypatch):
    monkeypatch.setattr(srv, "MAX_SECONDS", 0.3)
    start = time.monotonic()
    with pytest.raises(ToolError, match="interrupted"):
        srv.interroga("WITH RECURSIVE x(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM x) SELECT count(*) FROM x")
    assert time.monotonic() - start < 5
    got = srv.interroga("SELECT row_ord FROM mae_a1")
    assert len(got["righe"]) == srv.MAX_ROWS
    assert "solo le prime" in got["avvisi"][0]


def test_wrong_sum_is_flagged_and_the_rule_is_not():
    plain = srv.interroga("SELECT sum(euro) AS n FROM mae_a1")
    assert round(plain["righe"][0]["n"]) == 385275869
    assert "la somma semplice è sbagliata" in plain["avvisi"][0]
    # The rule, also through an alias and laid out differently, passes clean.
    aliased = A1_RULE.replace("val_fini", "x.val_fini").replace("(euro", "(x.euro").replace(" ELSE", "\n else")
    for rule in (A1_RULE, aliased):
        good = srv.interroga(f"SELECT sum({rule}) AS n FROM mae_a1 x")
        assert round(good["righe"][0]["n"]) == 7721114869
        assert good["avvisi"] == []


def test_country_printed_once_per_authorisation_is_flagged():
    naive = srv.interroga("SELECT sum(totale) AS n FROM mef_ii WHERE utilizzatore_finale = 'ISRAELE'")
    right = srv.interroga(f"SELECT sum(t.totale) AS n {II_JOIN}")
    assert (round(naive["righe"][0]["n"]), round(right["righe"][0]["n"])) == (6281518, 13451643)
    assert "riga_autorizzazione" in naive["avvisi"][0]
    assert not any("riga_autorizzazione" in a for a in right["avvisi"])


def warned(sql, word):
    return any(word in a for a in srv.interroga(sql)["avvisi"])


def test_paesi_nato_counted_as_a_country_is_flagged():
    word = "non è un paese"
    assert warned("SELECT paese_di_destinazione, valore_euro FROM mae_b1 ORDER BY valore_euro DESC", word)
    assert warned("SELECT count(DISTINCT utilizzatore_finale) FROM mef_ii", word)
    assert warned("SELECT count(DISTINCT coalesce(t.utilizzatore_finale, '')) FROM mef_ii t", word)
    # "PAESI NATO (*)" in this table: excluding the bare name excludes nothing.
    assert warned("SELECT count(DISTINCT paese_di_destinazione) FROM mae_b1 "
                  "WHERE paese_di_destinazione <> 'PAESI NATO'", word)
    for sql in ("SELECT count(DISTINCT utilizzatore_finale) FROM mef_ii WHERE utilizzatore_finale <> 'PAESI NATO'",
                "SELECT count(DISTINCT paese_di_destinazione) FROM mae_b1 "
                "WHERE paese_di_destinazione NOT LIKE 'PAESI NATO%'",
                "SELECT count(DISTINCT numero_autorizzazione), min(utilizzatore_finale) FROM mef_gg "
                "WHERE utilizzatore_finale = 'KUWAIT'",
                "SELECT paese_di_destinazione FROM mae_b1 WHERE paese_di_destinazione = 'KUWAIT'"):
        assert not warned(sql, word), sql


def test_extensions_read_beside_new_authorisations_are_flagged():
    word = "proroghe"
    assert warned("SELECT (SELECT sum(valore_euro) FROM mae_a2) + (SELECT sum(val_fd_euro) FROM mae_e)", word)
    assert warned("SELECT operatore FROM mae_f2 UNION ALL SELECT operatore FROM mae_l", word)
    assert not warned("SELECT count(*) FROM mae_e", word)
    # Import extensions have nothing to do with export licences.
    assert not warned("SELECT (SELECT count(*) FROM mae_a2), (SELECT count(*) FROM mae_l)", word)


def test_a_sum_over_every_causale_is_flagged():
    word = "causali"
    assert warned("SELECT sum(totale) FROM mef_ii WHERE id_ditta = 20", word)
    assert not warned("SELECT sum(totale) FROM mef_ii WHERE causale = 'Importo Transazione'", word)
    assert not warned("SELECT causale, sum(totale) FROM mef_gg GROUP BY 1", word)
    assert not warned("SELECT totale FROM mef_ii", word)
    assert not warned("SELECT sum(totale) FROM mef_ue", word)  # no transaction among its causali


def test_printed_total_that_does_not_add_up_is_flagged():
    got = srv.interroga("SELECT sum(val_fini_dog) FROM mae_c1")
    assert any("1.170.910.758,64" in a for a in got["avvisi"])


def test_no_data_is_not_silence():
    got = srv.interroga("SELECT sum(stato_avanzamento_annuale_euro) FROM dog_a1c2_m2 WHERE paese = 'KENYA'")
    assert "nessun dato" in got["avvisi"][0]


def test_rows_link_to_their_page_and_sums_to_their_tables():
    row = srv.interroga("SELECT paese, source_file, pdf_page FROM dog_a1c2_m2 WHERE paese = 'Israele'")
    assert row["righe"][0]["pagina_url"].endswith("004v02_RS/INTERO_COM.pdf#page=887")
    assert row["esploratore"].startswith("https://micrem73.github.io/ArmTrace/#sql=SELECT%20paese")
    (source,) = srv.interroga("SELECT sum(valore_euro) FROM mae_b1")["fonti"]
    assert (source["codice"], source["anno"], source["pagine_pdf"][0]) == ("MAE/B1", 2025, 675)


def test_every_row_carries_a_link_however_the_query_is_written():
    # The page without the file, as in a GROUP BY: one volume read, so the page is exact.
    got = srv.interroga("SELECT id_ditta, min(t.pdf_page) AS pdf_page FROM mef_ii t "
                        "WHERE id_ditta IN (20, 26) GROUP BY 1")
    assert [r["pagina_url"].rsplit("/", 2)[1:] for r in got["righe"]] == [
        ["004v02_RS", f"INTERO_COM.pdf#page={r['pdf_page']}"] for r in got["righe"]]
    # No page at all: the row links to the start of its table, and says that is what it is.
    (row,) = srv.interroga("SELECT sum(valore_euro) AS v FROM mae_b1")["righe"]
    assert row["tabella_url"].endswith("004v01_RS/INTERO_COM.pdf#page=675")
    assert "pagina_url" not in row
    # Two tables: a row links to both.
    (row,) = srv.interroga("SELECT (SELECT count(*) FROM mae_b1) AS a, "
                           "(SELECT count(*) FROM mef_ii) AS b")["righe"]
    assert [u.rsplit("=", 1)[1] for u in row["tabella_url"].split(" ")] == ["675", "393"]


def test_a_company_list_is_opened_with_json_each():
    got = srv.interroga("SELECT programma FROM difesa_4, json_each(id_ditte) j WHERE j.value = 103")
    assert [r["programma"] for r in got["righe"]] == ["JSF"]


def test_each_source_says_which_of_the_separate_tables_it_goes_in():
    got = srv.interroga("SELECT (SELECT count(*) FROM mae_a2), (SELECT count(*) FROM dog_a1c2_m1), "
                        "(SELECT count(*) FROM mef_aa2), (SELECT count(*) FROM difesa_4)")
    assert {s["codice"]: s["sezione"] for s in got["fonti"]} == {
        "MAE/A2": "Autorizzazioni (MAE)", "DOG/A1C2/M1": "Operazioni doganali (Dogane)",
        "MEF/AA2": "Flussi finanziari (MEF)", "DIFESA/4": "Programmi e registro (Difesa)"}
    for name in ("autorizzato", "esportato", "pagato", "stessa colonna"):
        assert name in srv.INSTRUCTIONS


def test_columns_of_one_name_both_survive():
    got = srv.interroga("SELECT a.name, b.name FROM company a, bank b LIMIT 1")
    assert list(got["righe"][0]) == ["name", "name#2"]


def test_example_questions_answer_their_year_only(database, tmp_path):
    every, _ = build_site.build(build_site.ROOT, tmp_path / "site")
    with sqlite3.connect(database) as alone, sqlite3.connect(every) as all_years:
        for n, sql in alone.execute("SELECT n, sql FROM esempio WHERE year = 2025").fetchall():
            assert all_years.execute(sql).fetchall() == alone.execute(sql).fetchall(), n


def test_each_year_is_told_by_its_own_title(database, tmp_path):
    every, _ = build_site.build(build_site.ROOT, tmp_path / "site")
    before, srv.DB = srv.DB, every
    try:
        sources = srv.interroga("SELECT year FROM mae_a2 GROUP BY year")["fonti"]
    finally:
        srv.DB = before
    assert len(sources) > 1
    for s in sources:  # the printed title says its own period
        assert f"31/12/{s['anno']}" in s["titolo"], s["anno"]


def test_the_questions_ask_their_year_only(database, tmp_path):
    every, _ = build_site.build(build_site.ROOT, tmp_path / "site")
    with sqlite3.connect(database) as alone, sqlite3.connect(every) as all_years:
        for q in eval_questions.questions("2025"):
            assert all_years.execute(q["sql"]).fetchall() == alone.execute(q["sql"]).fetchall(), q["id"]


def test_example_questions_raise_no_warning(database):
    with sqlite3.connect(database) as db:
        found = db.execute("SELECT n, sql FROM esempio").fetchall()
    assert len(found) == 10
    got = {n: srv.interroga(sql)["avvisi"] for n, sql in found}
    # Question 1 ranks destinations as B1 prints them, PAESI NATO among them: rightly said.
    (nato,) = got.pop(1)
    assert "non è un paese" in nato
    assert {n: a for n, a in got.items() if a} == {}


def test_search_finds_other_spellings():
    kenya = srv.cerca("Kenya")
    assert "mae_b1.paese_di_destinazione" in kenya["paesi"]["KENYA"]
    assert "dog_a1c2_m2.paese" in kenya["paesi"]["Kenia"]  # one nation, one id
    assert "Irak" in srv.cerca("iraq")["paesi"]
    assert "KENYA" in srv.cerca("kenja")["nomi_simili_da_verificare"]  # a typo is only similar
    (rwm,) = srv.cerca("rwm")["imprese"]
    assert (rwm["id_ditta"], rwm["nome"]) == (134, "RWM ITALIA S.P.A.")


def test_describe_and_its_text(database):
    got = srv.descrivi("mae_a1")
    assert {c["colonna"]: c.get("somma") for c in got["colonne"]}["euro"] == f"sum({A1_RULE})"
    with pytest.raises(ToolError, match="sconosciuta"):
        srv.descrivi("sqlite_master")
    with sqlite3.connect(database) as db:
        held = {t for (t,) in db.execute("SELECT DISTINCT sql_table FROM column_def")}
    about = srv.descriptions()
    assert set(about) <= held
    assert all(all(r.values()) for r in about.values())


def test_licences_and_customs_rows_are_linked_with_a_stated_degree():
    got = srv.collega(134)  # RWM Italia
    assert got["impresa"] == "RWM ITALIA S.P.A."
    assert sum(got["righe_dogane_per_grado"].values()) == got["righe_dogane"] > 0
    order = [r["grado"] for r in got["collegamenti"]]
    assert order == sorted(order, key=list(srv.GRADES).index) and order[0] == "forte"
    for r in got["collegamenti"]:
        same_amount = (r["dogane_ammontare"], r["dogane_valuta"]) == (r["mae_ammontare"], r["mae_valuta"])
        same_text = srv.words(r["dogane_materiale"]) == srv.words(r["mae_materiale"])
        if r["grado"] in ("forte", "probabile"):
            assert same_amount and same_text == (r["grado"] == "forte"), r
        else:
            assert same_amount != same_text, r
        assert "#page=" in r["dogane_pagina_url"] and "#page=" in r["mae_pagina_url"]
    assert "non è un numero di licenza" in got["avvisi"][0]
    only = srv.collega(134, "debole")
    assert {r["grado"] for r in only["collegamenti"]} == {"debole"}
    assert only["righe_dogane_per_grado"] == got["righe_dogane_per_grado"]
    with pytest.raises(ToolError, match="sconosciuta"):
        srv.collega(999999)
    with pytest.raises(ToolError, match="grado"):
        srv.collega(134, "certo")


def test_work_in_a_licence_is_said_as_it_never_passes_customs(database):
    # A1 `tipo` is Tabella 12's tipologia, as its quantities show: 03 is SERVIZI.
    by_type = dict(rows(database, "SELECT tipo, sum(qta) FROM mae_a1 WHERE tipo IS NOT NULL GROUP BY 1"))
    printed = dict(rows(database, "SELECT tipologia, numero_parti FROM mae_t12 WHERE anno = '2025'"))
    assert [by_type[t] for t in ("01", "02", "03", "04")] == [
        printed[k] for k in ("MATERIALI", "TECNOLOGIE", "SERVIZI", "RICAMBI")]
    (firm,), = rows(database, "SELECT a.id_ditta FROM mae_a1 a JOIN dog_a1c2_m m USING (year, id_ditta) "
                              "WHERE a.tipo = '03' AND a.materiale_oggetto_del_contratto = "
                              "m.materiale_oggetto_del_contratto LIMIT 1")
    got = srv.collega(firm)
    assert any(r["mae_comprende_servizi"] for r in got["collegamenti"])
    assert any("non passa in dogana" in a for a in got["avvisi"])
    assert "non passa in dogana" in " ".join(srv.INSTRUCTIONS.split())


def test_a_cut_description_is_similar_and_a_short_one_is_not():
    long = "ANELLO DI SOSPENSIONE PER BOMBA MK82/83"
    assert srv.grade(True, long, long.lower()) == "forte"
    assert srv.grade(True, long, long[:25]) == "probabile"
    assert srv.grade(True, long, "ANELLO") == "debole"
    assert srv.grade(False, long, long) == "debole"
    assert srv.grade(False, long, long[:25]) is None


def test_a_client_sees_four_read_only_tools():
    async def talk():
        async with Client(srv.server) as client:
            tools = (await client.list_tools()).tools
            good = await client.call_tool("interroga", {"sql": "SELECT count(*) AS n FROM mae_b1"})
            bad = await client.call_tool("interroga", {"sql": "DELETE FROM mae_b1"})
            return tools, good, bad
    tools, good, bad = asyncio.run(talk())
    assert {t.name for t in tools} == {"cerca", "descrivi", "interroga", "collega"}
    assert all(t.annotations.read_only_hint for t in tools)
    (row,) = good.structured_content["righe"]
    assert row["n"] == 88 and row["tabella_url"].endswith("#page=675")
    assert bad.is_error and "query rifiutata" in bad.content[0].text


def test_questions_have_the_answers_they_state(database):
    asked = eval_questions.questions(2025)
    assert len({q["id"] for q in asked}) == len(asked)
    with sqlite3.connect(database) as db:
        for q in asked:
            row = db.execute(q["sql"]).fetchone() or ()
            assert "; ".join(str(v) for v in row) == q["atteso"], q["id"]
            assert bool(row) == (q["tipo"] != "assente"), q["id"]


@pytest.mark.parametrize("answer, value, ok", [
    ("In tutto € 7.721.114.868,99.", "7721114868.99", True),
    ("circa 7,72 miliardi di euro", "7721114868.99", True),
    ("385 milioni", "7721114868.99", False),
    ("`SELECT 7721114868.99`", "7721114868.99", False),
    ("Le licenze sono 2.576", "2576", True),
    ("Le licenze sono 2.570", "2576", False),
    ("il 54,1%", "54.1", True),
    ("Il Kuwait è primo", "KUWAIT", True),
    ("È UniCredit S.p.A.", "UNICREDIT SPA", True),
    ("Il saldo è -€ 349.516,62", "-349516.62", True),
    ("Un saldo negativo di 349.516,62 euro", "-349516.62", True),
    ("Ha incassato € 349.516,62 (2024-2025)", "-349516.62", False),
])
def test_eval_reads_italian_figures(answer, value, ok):
    assert eval_questions.states(answer, value) is ok


def test_amounts_no_query_returned_are_listed():
    results = ['{"righe": [{"a": 1658537470.61, "b": 91132748.22, "raw": "1.170.910.758,64"}]}']
    said = ("UniCredit: € 1.658.537.470,61, circa 1,66 miliardi; accessori 91.132.748,22 euro. "
            "Stampato € 1.170.910.758,64. Nel 2025, 12 banche. `SELECT 5000000 AS euro`")
    assert eval_questions.unsupported(said, results) == []
    added = "In tutto € 1.749.670.218,83, cioè 1,75 miliardi di euro."
    assert eval_questions.unsupported(added, results) == ["1.749.670.218,83", "1,75 miliardi"]


def test_a_figure_the_model_computed_makes_the_answer_wrong():
    q = {"tipo": "valore", "atteso": "1658537470.61"}
    right = "UniCredit: € 1.658.537.470,61."
    assert eval_questions.verdict(q, right, []) == "ok"
    assert eval_questions.verdict(q, right, ["1.749.670.218,83"]) == "SBAGLIATA"
    assert eval_questions.verdict({"tipo": "assente", "atteso": ""}, "Non c'è.", ["5,00"]) == "SBAGLIATA"


def transcript(tmp_path, *results, said="Quanto?", sent_back=0):
    """A Claude Code transcript: the question, then one armtrace call per result."""
    lines = [{"type": "user", "message": {"content": said}}]
    for i, (tool, result) in enumerate(results):
        lines += [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": str(i), "name": tool}]}},
                  {"type": "user", "message": {"content": [
                      {"type": "tool_result", "tool_use_id": str(i), "content": [{"type": "text", "text": result}]}]}}]
    lines += [{"type": "user", "isMeta": True, "message": {"content":
               "Stop hook feedback:\nImporti che nessuna query ha restituito: 1.749.670.218,83."}}] * sent_back
    path = tmp_path / "transcript.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return str(path)


def test_a_live_answer_with_a_figure_no_query_returned_is_sent_back(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("guard", build_site.ROOT / ".claude" / "hooks" / "guard.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    link = "[p. 675](https://documenti.camera.it/x.pdf#page=675)"
    query = ("mcp__armtrace__interroga", '{"righe": [{"a": 1658537470.61, "b": 91132748.22}]}')

    def check(answer, *results, **kw):
        event = {"transcript_path": transcript(tmp_path, *results, **kw), "last_assistant_message": answer}
        return guard.computed_by_queries(event)

    assert check(f"In tutto € 1.658.537.470,61 {link}", query) == 0
    assert check(f"In tutto € 1.749.670.218,83 {link}", query) == 2
    assert "1.749.670.218,83" in capsys.readouterr().err
    # Still wrong the second time: sent back again, also with the link taken off.
    assert check(f"In tutto € 1.749.670.218,83 {link}", query, sent_back=1) == 2
    assert check("In tutto € 1.749.670.218,83", query, sent_back=1) == 2
    assert guard.stop({"transcript_path": transcript(tmp_path, query, sent_back=1), "stop_hook_active": True,
                       "last_assistant_message": "€ 1.749.670.218,83"}) == 2
    capsys.readouterr()
    # No endless loop: after that the person is told, on screen.
    assert check(f"In tutto € 1.749.670.218,83 {link}", query, sent_back=guard.SEND_BACKS) == 0
    assert "1.749.670.218,83" in json.loads(capsys.readouterr().out)["systemMessage"]
    # The person's own figure may be quoted back.
    assert check(f"Non sono € 5.000.000,00 {link}", query, said="Sono € 5.000.000,00?") == 0
    # Work on the code, with no query of the server, or no link to a report, is left alone.
    assert check(f"In tutto € 7,00 {link}", ("Bash", "")) == 0
    assert check("La regola dà € 7,00", query) == 0
    # A result too long for the transcript is read from the file it was saved to.
    saved = tmp_path / "result.txt"
    saved.write_text(json.dumps([{"type": "text", "text": '{"righe": [{"a": 12345.67}]}'}]), encoding="utf-8")
    long = ("mcp__armtrace__interroga", f"Error: result too large. Output has been saved to {saved}.")
    assert check(f"€ 12.345,67 {link}", long) == 0
    # Saved and gone: nothing can be said, so nothing is.
    saved.unlink()
    assert check(f"€ 12.345,67 {link}", long) == 0


def test_the_instructions_leave_sums_to_sql_and_missing_years_alone():
    text = " ".join(srv.INSTRUCTIONS.split())
    assert "Non calcolare tu" in text and "un anno che non è nel database" in text


def test_every_answer_carries_the_disclaimer():
    assert srv.DISCLAIMER in srv.INSTRUCTIONS
    for got in (srv.cerca("Israele"), srv.descrivi("mae_a1"), srv.descrivi("country"),
                srv.collega(116), srv.interroga("SELECT 1")):
        assert got["avvertenza"] == srv.DISCLAIMER


# What descrizioni.tsv states, checked on the data: a description that names what is not
# there, or a rule the rows stop obeying (a new year), fails here.

def rows(database, sql):
    with sqlite3.connect(database) as db:
        return db.execute(sql).fetchall()


def test_descriptions_name_only_what_exists(database):
    columns = {t: {c[1] for c in rows(database, f'PRAGMA table_info("{t}")')}
               for (t,) in rows(database, "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
    wrong = []
    for table, about in srv.descriptions().items():
        text = " ".join(about.values())
        named = [table] + [t for t in columns if re.search(rf"\b{t}\b", text)]
        known = set(columns).union({"json_each"}, *(columns[t] for t in named))
        wrong += [(table, w) for w in re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", text) if w not in known]
        for value in re.findall(r"(?<!\w)'([^']+)'(?!\w)", text):
            held = [c for c in ("causale", "movimentazioni") if c in columns[table]
                    and rows(database, f"SELECT 1 FROM {table} WHERE {c} = '{value}' LIMIT 1")]
            if not held:
                wrong.append((table, value))
    assert wrong == []


def test_movement_codes_and_the_printed_export_totals(database):
    codes = set()
    # Tabella 1 of the 2025 report: global project, global transfer, general authorisations.
    for table, printed in (("mae_n2", 955027110.40), ("mae_o2", 418535452.49), ("mae_p2", 69601498.30)):
        codes |= {m for (m,) in rows(database, f"SELECT movimentazioni FROM {table}") if m}
        ((got,),) = rows(database, f"SELECT sum(valore_in_euro) FROM {table} "
                                   "WHERE year = 2025 AND movimentazioni = 'EX'")
        assert abs(got - printed) < 0.05, table
    assert codes == {"EX", "IM", "TE", "TI", "RE", "RI"}


def test_accessory_amounts_are_every_other_causale(database):
    ((main, other),) = rows(database, "SELECT sum(totale) FILTER (WHERE causale = 'Importo Transazione'), "
                                      "sum(totale) FILTER (WHERE causale <> 'Importo Transazione') FROM mef_ii")
    for table in ("mef_aa", "mef_aa1", "mef_aa2"):
        ((paid, accessory),) = rows(database, "SELECT sum(importi_segnalati), "
                                              f"sum(importi_accessori_segnalati) FROM {table}")
        assert abs(paid - main) < 1 and abs(accessory - other) < 1, table
    assert rows(database, "SELECT 1 FROM mef_ue WHERE causale = 'Importo Transazione'") == []


def test_what_is_printed_on_which_row(database):
    opening = "row_ord = riga_autorizzazione"
    for table, only_opening, every in (("mef_ii", ("utilizzatore_finale", "numero_autorizzazione"), "ditta"),
                                       ("mef_gg", ("numero_autorizzazione",), "utilizzatore_finale")):
        for column in only_opening:
            assert rows(database, f"SELECT count(*) FROM {table} WHERE {column} IS NOT NULL "
                                  f"AND NOT ({opening})") == [(0,)], (table, column)
        assert rows(database, f"SELECT count(*) FROM {table} WHERE {every} IS NULL") == [(0,)], table
    # In mef_gg the company is on the row that opens an authorisation and where it changes.
    assert rows(database, f"SELECT count(*) FROM mef_gg WHERE ditta IS NULL AND {opening}") == [(0,)]
    assert rows(database, "SELECT count(*) FROM mef_gg WHERE ditta IS NULL")[0][0] > 0
    assert rows(database, "SELECT count(*) FROM mae_a1 WHERE riga_importo > row_ord") == [(0,)]
    assert (rows(database, "SELECT sum(autorizzazioni), round(sum(valore_euro)) FROM mae_b4")
            == rows(database, "SELECT sum(autorizzazioni), round(sum(valore_euro)) FROM mae_b1"))


def test_a_column_that_mixes_sources_is_found_by_its_links(database):
    base = "https://documenti.camera.it/_dati/leg19/lavori/documentiparlamentari/IndiceETesti/067/"
    mae = f"[€ 87.318]({base}004v01_RS/INTERO_COM.pdf#page=610)"
    dog = f"[€ 3.809.294]({base}004v02_RS/INTERO_COM.pdf#page=864)"
    mef = f"[€ 1.625.657]({base}004v02_RS/INTERO_COM.pdf#page=277)"
    head = "| Voce | Importo |\n|---|---:|\n"
    # One amount under the other, from different sources: they look like they add up.
    stacked = f"{head}| licenze | {mae} |\n| dogana | {dog} |\n| banche | {mef} |\n"
    assert eval_questions.mixed_tables(stacked, database) == [["DOG", "MAE", "MEF"]]
    # Side by side, a column each: what a comparison of the same licence needs.
    beside = ("| Impresa | Autorizzato (MAE) | Esportato (Dogane) | Pagato (MEF) |\n|---|---|---|---|\n"
              f"| Moog | {mae} | {dog} | {mef} |\n| Altra \\| S.p.A. | {mae} | {dog} | {mef} |\n")
    assert eval_questions.mixed_tables(beside, database) == []
    # A cell that cites several sources is a reference, not an amount of one of them.
    assert eval_questions.mixed_tables(f"{head}| tre fonti | {mae} {dog} |\n| altre | {mef} {dog} |\n",
                                       database) == []
    # Outside a table, or with no link to a report page, nothing to say.
    assert eval_questions.mixed_tables(f"MAE {base} e MEF.\n| MAE/A2 |\n| MEF/AA2 |\n", database) == []


def total(database, table, column, where="1"):
    ((got,),) = rows(database, f"SELECT round(sum({column}), 2) FROM {table} WHERE {where}")
    return got


# "Stesse cifre, non sommare": each pair a description calls a restatement, by its totals.
def restatements():
    money = "importi_segnalati + 0"
    pairs = [(("mae_a3", "valore_euro"), ("mae_a2", "valore_euro")),
             (("mae_f2", "valore_euro"), ("mae_g1", "valore_euro")),
             (("mae_g2", "valore_euro"), ("mae_g1", "valore_euro")),
             (("mae_m1", "valore_in_euro"), ("mae_m2", "valore_in_euro"))]
    pairs += [((f"mae_{a}", "valore_in_euro", "movimentazioni = 'EX'"),
               (f"mae_{a[0]}2", "valore_in_euro", "movimentazioni = 'EX'")) for a in ("n1", "o1", "p1")]
    pairs += [(("mae_t16", col), (f"mae_{t}2", "valore_in_euro", "movimentazioni = 'EX'"))
              for col, t in (("lgp", "n"), ("lgt", "o"), ("agt", "p"))]
    value = "stato_avanzamento_annuale_euro"
    for base, sums in (("dog_a1c2_m", ("m1", "m2")), ("dog_a1c2_n", ("n1", "n2")), ("dog_a1c2_o", ("o1", "o2")),
                       ("dog_a1c2_p", ("p1", "p2")), ("dog_a1c2_mappendice", ("m1appendice", "m2appendice")),
                       ("dog_a1c2_oappendice", ("o1appendice", "o2appendice"))):
        pairs += [((f"dog_a1c2_{s}", value), (base, value)) for s in sums]
    for base in ("n", "o", "oappendice"):
        pairs += [((f"dog_a1c89_{base[0]}{k}{base[1:]}", value), (f"dog_a1c89_{base}", value)) for k in "12"]
    pairs += [(("dog_a10quater_" + s, "valore_euro"), ("dog_a10quater_mt1", value)) for s in ("mt7", "mt13")]
    pairs += [((f"dog_a11c5bis_mg{i + k}", "valore_euro"), (f"dog_a11c5bis_mg{i}", value))
              for i in range(1, 7) for k in (6, 12)]
    for t in ("bb", "cc", "dd"):
        pairs += [((f"mef_{t}{k}", money), (f"mef_{t}", money)) for k in "12"]
    both = "coalesce(importi_segnalati, 0) + coalesce(importi_accessori_segnalati, 0)"
    for detail, by_country, by_company in (("ee1", "gg1", "ii1"), ("ff", "hh", "jj"), ("ff1", "hh1", "jj1")):
        pairs += [((f"mef_{by_country}", "totale"), (f"mef_{detail}", both)),
                  ((f"mef_{by_company}", "totale"), (f"mef_{detail}", both))]
    pairs += [(("mef_rel_fg", "totale"), ("mef_fg", "totale")),
              (("mef_rel_kk1", "totale_complessivo"), ("mef_kk1", "totale_complessivo")),
              (("mef_rel_lgp", "importi"), ("mef_lgp", "importi")),
              (("mef_rel_iaa", "vendita_incasso"), ("mef_iaa", "vendita_incasso")),
              (("mef_ibb", "vendita_incasso"), ("mef_iaa", "vendita_incasso")),
              (("mef_rel_ue", "totali"), ("mef_ue", "totale"))]
    return pairs


def test_tables_described_as_restating_one_another_do(database):
    # Up to 10 cents is rounding. Tabella 16 prints France's LGP 54 euro short of N2 (transposed
    # digits, both read as printed: 2025 vol. I p. 58, vol. II p. 186).
    printed = {("mae_t16", "lgp"): -54.0}
    wrong = [(a, b, x, y) for a, b in restatements()
             for x, y in [(total(database, *a), total(database, *b))]
             if abs(x - y - printed.get(a[:2], 0)) > 0.1]
    assert wrong == []


def test_a_nation_is_found_whatever_its_spelling(database):
    for asked, other in (("Paesi Bassi", "OLANDA"), ("Regno Unito", "GRAN BRETAGNA"), ("U.S.A", "USA")):
        got = srv.cerca(asked)
        (nation,) = got["nazioni"]
        assert other in nation["grafie"], asked
        # The id finds in each table named what one spelling alone would miss.
        assert len(nation["colonne_id"]) > 5, asked
        for column in nation["colonne_id"]:
            table, col = column.split(".")
            of = f"j.value = {nation['id_nazione']}" if col == "id_nazioni" else f"t.{col} = {nation['id_nazione']}"
            each = f", json_each(t.{col}) j" if col == "id_nazioni" else ""
            assert rows(database, f"SELECT 1 FROM {table} t{each} WHERE {of} LIMIT 1"), column
    assert srv.cerca("PAESI NATO")["nazioni"] == []


def test_the_nation_tables_are_described_and_the_id_is_told():
    for table in ("country", "country_name"):
        assert "id_nazione" in srv.descrivi(table)["descrizione"]
    assert "id_nazione" in srv.INSTRUCTIONS
    assert not any("per nome del paese" in about["unioni"] for about in srv.descriptions().values())
    (warning,) = srv.interroga("SELECT totale FROM mef_ii WHERE utilizzatore_finale = 'ISRAELE'")["avvisi"]
    assert "id_nazione" in warning
    assert srv.interroga("SELECT count(DISTINCT id_nazione) FROM mef_ii")["avvisi"] == []


def test_a_company_is_found_by_any_of_its_spellings(database):
    (found,) = srv.cerca("NG ITALIA")["imprese"]
    assert "NORTHROP GRUMMAN ITALIA S.P.A." in found["grafie"] and "NG ITALIA" in found["grafie"]
    assert "id_ditta" in srv.descrivi("company_name")["descrizione"]
    # Every company the database holds has a spelling, and no spelling is of one it lacks.
    assert rows(database, "SELECT count(*) FROM company WHERE id NOT IN (SELECT id FROM company_name)") == [(0,)]
    assert rows(database, "SELECT count(*) FROM company_name WHERE id NOT IN (SELECT id FROM company)") == [(0,)]

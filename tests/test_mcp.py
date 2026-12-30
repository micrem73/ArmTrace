"""The MCP server on the database in the repo: refusals, warnings, sources (specs.md M2-M6)."""
import asyncio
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
    path, _ = build_site.build(build_site.ROOT, tmp_path_factory.mktemp("mcp") / "site")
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
    assert right["avvisi"] == []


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


def test_columns_of_one_name_both_survive():
    got = srv.interroga("SELECT a.name, b.name FROM company a, bank b LIMIT 1")
    assert list(got["righe"][0]) == ["name", "name#2"]


def test_example_questions_raise_no_warning(database):
    with sqlite3.connect(database) as db:
        found = db.execute("SELECT n, sql FROM esempio").fetchall()
    assert len(found) == 10
    assert {n: srv.interroga(sql)["avvisi"] for n, sql in found if srv.interroga(sql)["avvisi"]} == {}


def test_search_finds_other_spellings():
    kenya = srv.cerca("Kenya")
    assert "mae_b1.paese_di_destinazione" in kenya["paesi"]["KENYA"]
    assert "dog_a1c2_m2.paese" in kenya["nomi_simili_da_verificare"]["Kenia"]
    assert "Irak" in srv.cerca("iraq")["nomi_simili_da_verificare"]
    assert srv.cerca("rwm")["imprese"] == [{"id_ditta": 134, "nome": "RWM ITALIA S.P.A."}]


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


def test_a_client_sees_three_read_only_tools():
    async def talk():
        async with Client(srv.server) as client:
            tools = (await client.list_tools()).tools
            good = await client.call_tool("interroga", {"sql": "SELECT count(*) AS n FROM mae_b1"})
            bad = await client.call_tool("interroga", {"sql": "DELETE FROM mae_b1"})
            return tools, good, bad
    tools, good, bad = asyncio.run(talk())
    assert {t.name for t in tools} == {"cerca", "descrivi", "interroga"}
    assert all(t.annotations.read_only_hint for t in tools)
    assert good.structured_content["righe"] == [{"n": 88}]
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
])
def test_eval_reads_italian_figures(answer, value, ok):
    assert eval_questions.states(answer, value) is ok

#!/usr/bin/env python3
"""ArmTrace MCP server: lets a Claude session question the database, read-only.

    python3 tools/build_site.py                  # makes site/armtrace.sqlite
    claude mcp add armtrace -- python3 "$PWD/mcp_server/armtrace_mcp.py"

Reads the explorer's database (rows, `fonte`, `esempio`; tools/build_site.py), or the
one given as the first argument, and descrizioni.tsv beside this file. Local (stdio).

Four tools: `collega` (Customs rows against licence rows, with a degree), `cerca` (which tables, which spellings), `descrivi` (what a table's rows and
amounts mean), `interroga` (one SELECT, with its sources and warnings). A warning says
what the database itself knows about the columns a query read: an amount whose plain sum
is wrong (`column_def.sum_sql`), a country printed only on an authorisation's first row
(`riga_autorizzazione`), a printed total that does not add up (`check_result`), the label
PAESI NATO standing among countries, extensions (PROROGHE in the printed title) read beside
new authorisations, a sum over every causale. It cannot tell that a query answers another
question than the one asked. Queries are not logged.
"""
import csv
import difflib
import functools
import re
import sqlite3
import sys
import time
import unicodedata
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import quote

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

HERE = Path(__file__).resolve().parent
DB = HERE.parent / "site" / "armtrace.sqlite"
DESCRIPTIONS = HERE / "descrizioni.tsv"
EXPLORER = "https://micrem73.github.io/ArmTrace/#sql="

MAX_ROWS, MAX_SECONDS, MAX_BYTES = 200, 5.0, 1_000_000
ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
           sqlite3.SQLITE_RECURSIVE}
REFUSED_FUNCTIONS = {"load_extension", "zeroblob", "randomblob"}
SUMS = {"sum", "total", "avg"}
# Who reports the figures, so which of an answer's separate tables they go in.
SECTIONS = {"MAE": "Autorizzazioni (MAE)", "DOG": "Operazioni doganali (Dogane)",
            "MEF": "Flussi finanziari (MEF)", "DIFESA": "Programmi e registro (Difesa)"}
COUNTRY = re.compile(r"paese|nazione|utilizzatore_finale")
NOT_A_COUNTRY = "PAESI NATO"  # printed where a country would be, at times with "(*)"
TRANSACTION = "Importo Transazione"  # the causale of the sale itself
SIMILAR = 0.74  # irak / iraq is 0.75
# How surely a Customs row and a licence row are one contract (maintainer, 2026-12-30).
GRADES = ("forte", "probabile", "debole", "nessuno")
NAME_TABLES = {"company_name": "ogni grafia stampata (name) con l'id dell'impresa (company.id, "
                              "id_ditta nelle tabelle, che hanno già quello)",
               "country": "una riga per nazione (id, name): name è il nome da mostrare per un "
                      "id_nazione",
               "country_name": "ogni grafia stampata (name) con l'id della nazione: id 0 non nomina "
                               "un paese; `a+b` sono due, stampati come un nome solo. Nelle altre "
                               "tabelle non serve: hanno già id_nazione (Difesa 4: id_nazioni)"}
MAX_LINKS = 50  # a link is two descriptions and two addresses: more would not be read
SERVICES = "03"  # mae_a1.tipo: Tabella 12's SERVIZI, by its quantities
CUT = 20  # characters: a description that long, and the start of the other, is it cut short

# Closes every answer (maintainer, 2026-12-31): in each result, and asked of the model below.
DISCLAIMER = ("Queste risposte sono frutto di elaborazione automatica, e in quanto tali possono "
              "contenere errori anche significativi. Verifica sempre sulle Relazioni ufficiali; non si assume alcuna responsabilità "
              "per l'uso di queste informazioni.")

INSTRUCTIONS = """\
ArmTrace: le tabelle delle Relazioni ex legge 185/1990 sull'export italiano di armamenti.
- Rispondi solo con ciò che restituisce `interroga`. Se i dati non bastano, dillo.
- Prima di scrivere SQL usa `cerca`, poi `descrivi` sulle tabelle scelte.
- Un paese è scritto in modi diversi da una tabella all'altra: filtra, raggruppa e unisci
  per `id_nazione` (Difesa 4: la lista `id_nazioni`), non per il nome stampato. `cerca` dà
  l'id e le grafie; il nome è in `country` (country.id = id_nazione). Senza id la voce non
  è un paese (PAESI NATO).
- Per collegare autorizzazioni ed esportazioni di un'impresa usa `collega`, e di' il grado.
- Il lavoro compreso in un'autorizzazione (servizi, `tipo` 03 in mae_a1) non passa in dogana:
  un esportato inferiore all'autorizzato non dice che la licenza sia ancora aperta.
- Autorizzato (MAE), esportato (Dogane) e pagato (MEF) sono misure diverse: non sommarle,
  e di' quale hai usato. Se la domanda è ambigua, chiedi o mostra le misure separate.
- "Quanto si è esportato" (in un paese, da un'impresa) è ambiguo: mostra le esportazioni
  delle Dogane e anche i pagamenti del MEF, ciascuno nella sua colonna o tabella.
- In ogni risposta mostra: anno, tabella, SQL, collegamento alla pagina, avvisi ricevuti.
- In una tabella di risultati ogni riga ha il suo collegamento (pagina_url), non il solo
  numero di pagina. Se le righe hanno solo tabella_url, riesegui con source_file e pdf_page.
- Mai importi di fonti diverse (`sezione` in fonti) nella stessa colonna: autorizzato
  (MAE), esportato (Dogane) e pagato (MEF) uno sotto l'altro sembrano sommabili e ingannano.
  Per confrontare la stessa licenza, impresa o paese affiancali: una riga, una colonna per
  fonte, con la fonte nell'intestazione e il collegamento nella cella dell'importo. Se non
  c'è un confronto, fai tabelle distinte. Le importazioni sono dette tali.
- Non calcolare tu: ogni cifra che scrivi (totali, differenze, saldi, percentuali,
  conteggi) deve venire da un risultato di `interroga`. Se serve una somma o una differenza,
  scrivi la query che la fa (sum, UNION ALL, sottoquery). Puoi solo arrotondare.
- Se la domanda riguarda un anno che non è nel database, dillo. Non andare di tua iniziativa
  a cercare il dato nei PDF delle relazioni, in altri file o nel web. Un anno passato si cita
  solo se lo contiene una tabella del database, dicendo da quale relazione viene.
- Non usare quello che sai di tuo per scegliere o descrivere le imprese (sede, gruppo,
  attività, prodotti): se le tabelle non lo dicono, di' che il dato manca.
- Non aggiungere giudizi, cause o interpretazioni.
- Chiudi ogni risposta, come ultima riga, con questa avvertenza (campo `avvertenza`), così
  com'è: """ + DISCLAIMER

server = MCPServer("armtrace", instructions=INSTRUCTIONS)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def connect():
    db = sqlite3.connect(f"{DB.resolve().as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def rows(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def plain(text):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return " ".join(text.lower().split())


def similar(want, name):
    name = plain(name)
    return max(difflib.SequenceMatcher(None, want, part).ratio()
               for part in [name, *re.findall(r"\w{4,}", name)]) >= SIMILAR


def descriptions():
    with open(DESCRIPTIONS, encoding="utf-8", newline="") as f:
        lines = [line for line in f if not line.startswith("#")]
    return {r.pop("tabella"): r for r in csv.DictReader(lines, delimiter="\t")}


def tables(db):
    return {r["tabella"]: r for r in rows(db, """
        SELECT DISTINCT d.sql_table AS tabella, d.table_key AS codice, d.year AS anno,
               v.caption AS titolo
        FROM column_def d LEFT JOIN view_def v ON v.year = d.year AND v.table_key = d.table_key
        ORDER BY d.sql_table, d.year""")}


def captions(db):
    """Each year's printed title of each table: `tables` keeps the latest year's alone."""
    return {(r["sql_table"], r["year"]): r["caption"] for r in rows(db, """
        SELECT DISTINCT d.sql_table, d.year, v.caption
        FROM column_def d JOIN view_def v USING (year, table_key)""")}


def columns(db, table):
    return [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]


def letters(text):
    return re.sub(r"[^a-z0-9]", "", plain(text))


def nations(db, want):
    """The nations one of whose spellings holds `want` (`U.S.A` is `USA`), each with every
    spelling and the id columns that carry it."""
    held = {}
    for r in rows(db, "SELECT c.id, c.name AS nome, n.name AS grafia FROM country c "
                      "JOIN country_name n ON n.id = c.id ORDER BY c.name, n.name"):
        held.setdefault((r["id"], r["nome"]), []).append(r["grafia"])
    ids = [(t, col) for t in tables(db) for col in columns(db, t)
           if col in ("id_nazione", "id_nazioni")]  # not in column_def, which is what is printed
    out = []
    for (number, name), spellings in held.items():
        if not any(want in plain(s) or letters(want) == letters(s) for s in (name, *spellings)):
            continue
        where = []
        for t, col in ids:
            source = (f'"{t}" t, json_each(t."{col}") j WHERE j.value' if col == "id_nazioni"
                      else f'"{t}" t WHERE t."{col}"')
            if db.execute(f"SELECT 1 FROM {source} = ? LIMIT 1", (number,)).fetchone():
                where.append(f"{t}.{col}")
        out.append({"id_nazione": number, "nome": name, "grafie": spellings, "colonne_id": where})
    return out


def firms(db, want):
    """The companies one of whose spellings holds `want`, each with every spelling."""
    held = {}
    for r in rows(db, "SELECT c.id, c.name AS nome, n.name AS grafia FROM company c "
                      "JOIN company_name n ON n.id = c.id ORDER BY c.id, n.name"):
        held.setdefault((r["id"], r["nome"]), []).append(r["grafia"])
    return [{"id_ditta": number, "nome": name, "grafie": spellings}
            for (number, name), spellings in held.items()
            if any(want in plain(s) or letters(want) == letters(s) for s in (name, *spellings))]


@server.tool(annotations=READ_ONLY)
def cerca(testo: str) -> dict[str, Any]:
    """Trova le tabelle per titolo o contenuto; di un paese l'id_nazione, le grafie e le
    tabelle che lo hanno; di un'impresa l'id_ditta e le grafie, di una banca il suo id. Una sola parola o un solo
    nome per volta."""
    want = plain(testo)
    if len(want) < 2:
        raise ToolError("scrivi almeno due lettere")
    about = descriptions()
    with connect() as db:
        same, near = {}, {}
        found_nations = nations(db, want)
        spelt = {s for n in found_nations for s in n["grafie"]}
        for d in rows(db, "SELECT DISTINCT sql_table, col FROM column_def "
                          "WHERE type IN ('text', 'carry') ORDER BY 1, 2"):
            table, col = d["sql_table"], d["col"]
            if not COUNTRY.search(col):
                continue
            for (name,) in db.execute(f'SELECT DISTINCT "{col}" FROM "{table}" '
                                      f'WHERE "{col}" IS NOT NULL ORDER BY 1').fetchall():
                if want in plain(name) or name in spelt:
                    same.setdefault(name, []).append(f"{table}.{col}")
                elif len(name) < 60 and similar(want, name):
                    near.setdefault(name, []).append(f"{table}.{col}")
        found = [{"tabella": t, "codice": r["codice"], "titolo": r["titolo"],
                  "misura": about.get(t, {}).get("misura")} for t, r in tables(db).items()
                 if want in plain(" ".join([r["titolo"] or "", *about.get(t, {}).values()]))]
        return {
            "avvertenza": DISCLAIMER,
            "tabelle": sorted(found, key=lambda r: r["misura"] is None)[:40],
            "nazioni": found_nations,
            "paesi": same,
            "nomi_simili_da_verificare": near,
            "imprese": firms(db, want),
            "banche": [r for r in rows(db, "SELECT id AS id_banca, name AS nome FROM bank")
                       if want in plain(r["nome"])],
        }


@server.tool(annotations=READ_ONLY)
def descrivi(tabella: str) -> dict[str, Any]:
    """Che cosa contiene una tabella: titolo stampato, che cosa misura, colonne, quali importi
    si possono sommare e come, esito dei controlli sui totali stampati, note, una riga e le
    domande d'esempio che la usano."""
    with connect() as db:
        if tabella in NAME_TABLES:
            return {"avvertenza": DISCLAIMER,
                    "tabella": tabella, "descrizione": NAME_TABLES[tabella],
                    "tutte_le_colonne": columns(db, tabella),
                    "riga_esempio": rows(db, f'SELECT * FROM "{tabella}" LIMIT 1')}
        info = tables(db).get(tabella)
        if not info:
            raise ToolError(f"tabella sconosciuta: {tabella}; usa `cerca`")
        key = (info["anno"], info["codice"])
        cols = rows(db, "SELECT col AS colonna, type AS tipo, label_it AS etichetta, sum_sql "
                        "FROM column_def WHERE sql_table = ? AND year = ? ORDER BY ordinal",
                    tabella, info["anno"])
        for c in cols:
            rule = c.pop("sum_sql")
            if c["tipo"] == "amount":
                c["somma"] = f"sum({rule})" if rule else "nessuna regola di somma verificata"
        return {
            "avvertenza": DISCLAIMER,
            **info,
            "descrizione": descriptions().get(tabella, "non ancora scritta: basati sul titolo"),
            "colonne": cols, "tutte_le_colonne": columns(db, tabella),
            "controlli": rows(db, "SELECT status AS esito, count(*) AS n FROM check_result "
                                  "WHERE year = ? AND table_key = ? GROUP BY 1", *key),
            "note": [r["text"] for r in rows(
                db, "SELECT text FROM table_note WHERE year = ? AND table_key = ?", *key)],
            "riga_esempio": rows(db, f'SELECT * FROM "{tabella}" LIMIT 1'),
            "domande_esempio": [e for e in rows(db, "SELECT titolo, sql FROM esempio ORDER BY year, n")
                                if re.search(rf"\b{tabella}\b", e["sql"]) and len(e["sql"]) < 1500],
        }


def nato_warning(db, asked, read, functions, got):
    """PAESI NATO taken for a country: returned as one, or counted among them."""
    hit = any(str(v).startswith(NOT_A_COUNTRY) for r in got for v in r.values())
    if "count" in functions and re.search(r"count ?\( ?distinct (?:\w+ ?\( ?)*\w*(paese|nazione|utilizzatore)", asked):
        whole = f"like '{NOT_A_COUNTRY.lower()}%'"
        for table, col in read:
            if COUNTRY.search(col) and whole not in asked:
                labels = db.execute(f'SELECT DISTINCT "{col}" FROM "{table}" WHERE "{col}" LIKE ?',
                                    (NOT_A_COUNTRY + "%",))
                hit |= any(f"'{label.lower()}'" not in asked for (label,) in labels)
    if not hit:
        return []
    return [f"{NOT_A_COUNTRY} non è un paese: non contarlo né metterlo in classifica tra i paesi "
            f"(per escluderlo: NOT LIKE '{NOT_A_COUNTRY}%')"]


def extension_warning(db, read):
    """Extensions read with new authorisations of the same direction, by the printed titles."""
    titles = {r["sql_table"]: (r["caption"] or "").split("\n", 1)[-1] for r in rows(
        db, "SELECT DISTINCT d.sql_table, v.caption FROM column_def d "
            "JOIN view_def v USING (year, table_key) WHERE d.table_key LIKE 'MAE/%'")}
    used = {t for t, _ in read} & set(titles)
    out = []
    for table in sorted(t for t in used if "PROROGHE" in titles[t]):
        direction = titles[table].split()[0][:11]  # ESPORTAZION, IMPORTAZION
        new = sorted(t for t in used
                     if titles[t].startswith(direction) and "PROROGHE" not in titles[t])
        if new:
            out.append(f"{table} sono proroghe, non nuove autorizzazioni: non sommarle a "
                       f"{', '.join(new)}; tienile in una colonna o tabella a parte")
    return out


def causale_warning(db, read, functions):
    """An amount summed over a table whose causali mix the sale with everything else."""
    out = []
    for table in sorted({t for t, _ in read}):
        amounts = [r["col"] for r in rows(
            db, "SELECT DISTINCT col FROM column_def WHERE sql_table = ? AND type = 'amount'", table)
            if (table, r["col"]) in read]
        if (functions & SUMS and amounts and (table, "causale") not in read
                and "causale" in columns(db, table)
                and db.execute(f'SELECT 1 FROM "{table}" WHERE causale = ?', (TRANSACTION,)).fetchone()):
            out.append(f"{table}: la somma mescola causali diverse (transazioni, compensi, penali...); "
                       f"per le sole transazioni filtra causale = '{TRANSACTION}', oppure raggruppa per causale")
    return out


def warnings(db, sql, read, functions, got):
    """What the database knows can go wrong with the columns this query read."""
    def flat(text):  # one spelling: no aliases, no layout, no case
        return re.sub(r"\b[a-z_]\w*\.", "", " ".join(text.split()).lower())

    asked, out = flat(sql), []
    defs = rows(db, "SELECT DISTINCT sql_table, col, type, sum_sql FROM column_def")
    # A rule the query follows also reads other amounts (A1 `euro` reads `ammontare`).
    applied = {(d["sql_table"], word) for d in defs
               if d["sum_sql"] and d["sum_sql"] != d["col"] and flat(d["sum_sql"]) in asked
               for word in re.findall(r"\w+", d["sum_sql"])}
    for d in defs:
        table, col, rule = d["sql_table"], d["col"], d["sum_sql"]
        if (table, col) not in read:
            continue
        if d["type"] == "amount" and functions & SUMS and rule != col \
                and (table, col) not in applied:
            if not rule:
                out.append(f"{table}.{col}: nessuna regola di somma verificata per questa colonna")
            else:
                out.append(f"{table}.{col}: la somma semplice è sbagliata; usa sum({rule})")
        if (COUNTRY.search(col) and "riga_autorizzazione" not in asked
                and "riga_autorizzazione" in columns(db, table)):
            (n,) = db.execute(
                f'SELECT count(*) FROM "{table}" t JOIN "{table}" a ON a.year = t.year '
                f'AND a.row_ord = t.riga_autorizzazione '
                f'WHERE t."{col}" IS NULL AND a."{col}" IS NOT NULL').fetchone()
            if n:
                out.append(f"{table}.{col}: vuota in {n} righe, è stampata solo sulla riga che apre "
                           "l'autorizzazione; filtrarla da sola perde righe. Unisci la tabella a sé "
                           "stessa (a.year = t.year AND a.row_ord = t.riga_autorizzazione) e usa "
                           f"coalesce(t.{col}, a.{col})"
                           + ("; oppure filtra per id_nazione, che è su tutte le righe"
                              if "id_nazione" in columns(db, table) else ""))
    for table in sorted({t for t, _ in read}):
        for r in rows(db, "SELECT DISTINCT c.table_key, c.check_name, c.printed, c.computed "
                          "FROM check_result c JOIN column_def d USING (year, table_key) "
                          "WHERE d.sql_table = ? AND c.status IN ('FAIL', 'PRINT')", table):
            out.append(f"{r['table_key']}: un totale stampato non torna ({r['check_name']}: "
                       f"stampato {r['printed']}, somma delle righe {r['computed']})")
    return (out + nato_warning(db, asked, read, functions, got) + extension_warning(db, read)
            + causale_warning(db, read, functions))


def run(sql):
    """(rows, truncated, columns read, functions used) of one SELECT, or a refusal."""
    read, functions = set(), set()

    def authorize(action, a, b, *_):
        if action not in ALLOWED:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            read.add((a, b))
        if action == sqlite3.SQLITE_FUNCTION:
            functions.add(b.lower())
            if b.lower() in REFUSED_FUNCTIONS:
                return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    with connect() as db:
        if hasattr(db, "setlimit"):  # Python 3.11
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_BYTES)
        stop = time.monotonic() + MAX_SECONDS
        db.set_progress_handler(lambda: time.monotonic() > stop, 10_000)
        # json_each declares its virtual table the first time a connection uses it, which
        # the authorizer would refuse as a write to the schema: do it before.
        db.execute("SELECT 1 FROM json_each('[]'), json_tree('[]')")
        db.set_authorizer(authorize)
        try:
            cursor = db.execute(sql)
            got = cursor.fetchmany(MAX_ROWS + 1)
        except (sqlite3.Error, sqlite3.Warning, ValueError) as e:
            raise ToolError(f"query rifiutata: {e}") from None
        names = []  # two columns of one name (a join) must both reach the reader
        for (name, *_) in cursor.description or ():
            n = sum(x == name or x.startswith(f"{name}#") for x in names)
            names.append(f"{name}#{n + 1}" if n else name)
        return ([dict(zip(names, r)) for r in got[:MAX_ROWS]], len(got) > MAX_ROWS,
                read, functions)


@functools.lru_cache(maxsize=20_000)  # one description is compared with every other
def words(text):
    return " ".join(re.findall(r"[a-z0-9]+", plain(text or "")))


def grade(same_amount, a, b):
    """forte: amount and description; probabile: amount and a description cut short;
    debole: only the amount or only the description; None: neither."""
    a, b = words(a), words(b)
    same = bool(a) and a == b
    if same_amount and same:
        return "forte"
    if same_amount and min(len(a), len(b)) >= CUT and (a.startswith(b) or b.startswith(a)):
        return "probabile"
    return "debole" if same_amount or same else None


@server.tool(annotations=READ_ONLY)
def collega(id_ditta: int, grado: str | None = None) -> dict[str, Any]:
    """Collega le esportazioni delle Dogane di un'impresa (tabella M) alle voci delle sue
    autorizzazioni (MAE A1), per importo del contratto e descrizione del materiale, con un
    grado: forte, probabile, debole. È un indizio, non un legame stampato. `id_ditta` viene
    da `cerca`."""
    if grado and grado not in GRADES[:3]:
        raise ToolError(f"grado sconosciuto: {grado}; usa {', '.join(GRADES[:3])}")
    with connect() as db:
        name = rows(db, "SELECT name FROM company WHERE id = ?", id_ditta)
        if not name:
            raise ToolError(f"impresa sconosciuta: {id_ditta}; usa `cerca`")
        url = {r["file"]: r["url"] for r in rows(db, "SELECT file, url FROM fonte")}
        # A1 prints an amount once, on the first item of the group it covers (riga_importo).
        licences = rows(db, "SELECT a.year, a.source_file, a.pdf_page, coalesce(a.data, h.data) AS data, "
                            "EXISTS (SELECT 1 FROM mae_a1 s WHERE s.year = a.year "
                            f"AND s.riga_importo = a.riga_importo AND s.tipo = '{SERVICES}') AS servizi, "
                            "a.materiale_oggetto_del_contratto AS materiale, h.ammontare, h.valuta "
                            "FROM mae_a1 a LEFT JOIN mae_a1 h ON h.year = a.year AND h.row_ord = a.riga_importo "
                            "WHERE a.id_ditta = ? ORDER BY a.year, a.row_ord", id_ditta)
        customs = rows(db, "SELECT year, source_file, pdf_page, materiale_oggetto_del_contratto AS materiale, "
                           "ammontare_in_valuta AS ammontare, codice_valuta AS valuta, "
                           "stato_avanzamento_annuale_euro AS esportato "
                           "FROM dog_a1c2_m WHERE id_ditta = ? ORDER BY year, row_ord", id_ditta)

    def page(r):
        return f"{url[r['source_file']]}#page={r['pdf_page']}"

    count, found = dict.fromkeys(GRADES, 0), []
    for c in customs:
        graded = [(grade(c["ammontare"] is not None
                         and (c["ammontare"], c["valuta"]) == (a["ammontare"], a["valuta"]),
                         c["materiale"], a["materiale"]), a) for a in licences]
        best = min((g for g, _ in graded if g), key=GRADES.index, default="nessuno")
        count[best] += 1
        same = [a for g, a in graded if g == best]
        if same and grado in (None, best):
            a = same[0]
            found.append({
                "grado": best, "candidati": len(same),
                "dogane_materiale": c["materiale"], "dogane_ammontare": c["ammontare"],
                "dogane_valuta": c["valuta"], "dogane_esportato_euro": c["esportato"],
                "dogane_anno": c["year"], "dogane_pagina_url": page(c),
                "mae_materiale": a["materiale"], "mae_ammontare": a["ammontare"],
                "mae_valuta": a["valuta"], "mae_data": a["data"], "mae_anno": a["year"],
                "mae_comprende_servizi": bool(a["servizi"]), "mae_pagina_url": page(a)})
    found.sort(key=lambda r: GRADES.index(r["grado"]))
    notes = ["Collegamento per indizi: in comune non è un numero di licenza ma importo e descrizione. "
             "Di' sempre il grado; non sommare importi MAE e Dogane.",
             "Il lavoro compreso in una licenza (servizi) non passa in dogana: con "
             "`mae_comprende_servizi` la licenza può essere esaurita anche se le Dogane segnano meno.",
             "Con più candidati (`candidati` > 1) è mostrato il primo. Senza collegamento può essere "
             "una licenza di un anno che il database non ha."]
    if len(found) > MAX_LINKS:
        notes.append(f"solo i primi {MAX_LINKS} di {len(found)} collegamenti: filtra per grado")
    return {"avvertenza": DISCLAIMER, "impresa": name[0]["name"], "righe_dogane": len(customs),
            "righe_dogane_per_grado": count, "collegamenti": found[:MAX_LINKS], "avvisi": notes}


def link(got, sources, url):
    """A link on every row that comes from a report table: `pagina_url`, its own page, when
    the row tells the page (and the volume, or only one volume was read); otherwise
    `tabella_url`, where each table read begins."""
    volumes = {s["url"].split("#")[0] for s in sources}
    for r in got:
        volume = url.get(r.get("source_file")) or (min(volumes) if len(volumes) == 1 else None)
        if volume and r.get("pdf_page"):
            r["pagina_url"] = f"{volume}#page={r['pdf_page']}"
        elif sources:
            r["tabella_url"] = " ".join(s["url"] for s in sources)


@server.tool(annotations=READ_ONLY)
def interroga(sql: str) -> dict[str, Any]:
    """Esegue una sola SELECT (SQLite). Restituisce righe, SQL eseguito, fonti, avvisi e il
    collegamento per rieseguirla nell'esploratore. Includi sempre source_file e pdf_page
    (nelle righe aggregate: min(...)), per avere il collegamento alla pagina di ogni riga."""
    got, truncated, read, functions = run(sql)
    with connect() as db:
        url = {r["file"]: r["url"] for r in rows(db, "SELECT file, url FROM fonte")}
        known, titles, sources = tables(db), captions(db), []
        for table in sorted({t for t, _ in read} & set(known)):
            for r in rows(db, f'SELECT year, source_file, min(pdf_page) AS da, max(pdf_page) AS a '
                              f'FROM "{table}" GROUP BY 1, 2'):
                sources.append({"tabella": table, "codice": known[table]["codice"],
                                "sezione": SECTIONS[known[table]["codice"].split("/")[0]],
                                "anno": r["year"], "titolo": titles.get((table, r["year"])),
                                "pagine_pdf": [r["da"], r["a"]],
                                "url": f"{url[r['source_file']]}#page={r['da']}"})
        notes = warnings(db, sql, read, functions, got)
    empty = all(v is None for r in got for v in r.values())  # before the links are added
    link(got, sources, url)
    if empty:
        notes.insert(0, "nessun dato: il nome può essere scritto in altro modo; controlla con "
                        "`cerca` prima di dire che non c'è")
    if truncated:
        notes.insert(0, f"solo le prime {MAX_ROWS} righe: aggrega o filtra")
    return {"righe": got, "sql": sql, "fonti": sources, "avvisi": notes,
            "esploratore": EXPLORER + quote(sql, safe=""), "avvertenza": DISCLAIMER}


if __name__ == "__main__":
    if len(sys.argv) > 1:
        DB = Path(sys.argv[1])
    if not DB.exists():
        sys.exit(f"{DB}: manca; esegui python3 tools/build_site.py")
    server.run("stdio")

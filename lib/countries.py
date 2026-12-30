"""Nations: ArmTrace's own id for each nation the reports name (maintainer,
2026-12-30): tables spell the same nation differently (`STATI UNITI D'AMERICA`,
`Stati Uniti d'America`, `USA`).

`lib/data/countries.tsv` (`id`, `name`) lists each nation once, with an id never
reused; `lib/data/country-names.tsv` (`printed`, `id`) maps every printed
spelling to it, exactly as printed. Id 0 is a word that names no nation (`PAESI
NATO`, a group; N1's `(vuoto)`): no id is stored. `a+b` is two nations printed as
one name, a comma left out (Difesa 4 `GERMANIA ITALIA`). A printed name with no
line is stored NULL, with an issue: nothing is guessed, the line is added by hand.
"""
from lib import companies

LIST = companies.DATA / "countries.tsv"
NAMES = companies.DATA / "country-names.tsv"


def load():
    """({id: name}, {printed: id, or a tuple of ids})."""
    return ({int(r["id"]): r["name"] for r in companies._read(LIST)},
            {r["printed"]: companies._ids(r["id"]) for r in companies._read(NAMES)})


def split_list(text):
    """The names a cell lists (Difesa 4's `PAESI PARTECIPANTI`), in printed order."""
    return [p for p in (x.strip().rstrip(".").strip() for x in (text or "").split(",")) if p]

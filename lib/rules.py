"""Reading rules one edition asks for: `RULES` in `editions/y<year>.py`, a set
of names. A rule written for one year's layout is off for every other, so it
cannot change what was read and checked there (maintainer, 2027-01-01).

`use(year)` switches on that year's rules, at the start of anything that reads
or rebuilds its tables; `on(name)` asks."""
import importlib

_active = frozenset()


def of(year):
    """The rules of one edition (none for a year with no edition)."""
    if year is None:
        return frozenset()
    try:
        edition = importlib.import_module(f"editions.y{year}")
    except ModuleNotFoundError as exc:
        if exc.name != f"editions.y{year}":
            raise
        return frozenset()
    return frozenset(getattr(edition, "RULES", ()))


def use(year):
    global _active
    _active = of(year)


def on(name):
    return name in _active

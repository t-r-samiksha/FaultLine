"""Compare what two runs gave for each record. A record is (ID, priority, result) and, if the company has one, a value."""
from math import isclose


def same_number(one: float | None, other: float | None) -> bool:
    return one == other or None not in (one, other) and isclose(one, other, rel_tol=1e-6, abs_tol=1e-6)


def values_of(rows: list[tuple]) -> dict[str, float]:
    """The value of each record, if the connector gives one as the fourth column."""
    return {row[0]: float(row[3]) for row in rows if len(row) > 3 and row[3] is not None}


def same_records(one: list[tuple], other: list[tuple]) -> bool:
    """The same records with the same results. The order of the rows says nothing."""
    first, second = (sorted(rows, key=lambda row: (str(row[0]), str(row[2]))) for rows in (one, other))
    return len(first) == len(second) and all(a[0] == b[0] and a[2] == b[2] and same_number(*(None if len(r) < 4 or r[3] is None else float(r[3]) for r in (a, b)))
                                             for a, b in zip(first, second))

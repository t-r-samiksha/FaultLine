"""The limits for each kind of number, and how to write it. The connector says the kind. Without that, it is a percentage."""
import re
from datetime import date

from faultline.formats import ChangedDay, Measure

MONTHS = "January February March April May June July August September October November December".split()
PERCENT = Measure()
# For a count, an amount or a duration the limits are a share of what is normal, because 10 can be a lot or nothing.
SHARES = {"min_change": 0.02, "min_spread": 0.005, "past_change": 0.001, "gap": 0.005}
KINDS = {"percent", "rate", "count", "amount", "duration"}


def measure_of(connector, metric: str, normal: float | None) -> Measure:
    """normal is the usual value of this metric."""
    number = (getattr(connector, "numbers", None) or {}).get(metric)
    if number is None:
        return Measure()
    about = {"kind": number.kind, "unit": number.unit, "bad_when": number.bad_when}
    if number.kind == "percent":
        return Measure(**about)
    if number.kind == "rate":       # the same limits as a percentage, a hundred times smaller
        return Measure(**about, digits=4, **{name: getattr(PERCENT, name) / 100 for name in SHARES})
    base = abs(normal) if normal else 1.0
    limits = {name: share * base for name, share in SHARES.items()}
    if number.kind == "count":      # one or two more or fewer is chance, however small the count is
        limits["min_change"], limits["min_spread"] = max(limits["min_change"], 2.0), max(limits["min_spread"], 0.5)
    return Measure(**about, **limits)


def plain(value: float, digits: int = 2) -> str:
    """1800000.0 becomes 1,800,000."""
    text = f"{round(value, digits):,.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


DECIMALS = {"percent": 1, "rate": 3, "duration": 2}        # always so many, so that 97.0% stands beside 97.1%


def written(value: float, measure: Measure) -> str:
    """The same number of decimals everywhere. Money keeps both digits: 30,212.40, not 30,212.4."""
    if measure.kind in DECIMALS:
        return f"{value:,.{DECIMALS[measure.kind]}f}"
    text = plain(value, measure.digits)
    return text + "0" if measure.kind == "amount" and re.search(r"\.\d$", text) else text


def show(value: float | None, measure: Measure) -> str:
    if value is None:
        return "missing"
    return written(value, measure) + ("%" if measure.kind == "percent" else f" {measure.unit}" if measure.unit and measure.kind != "rate" else "")


def day_text(day: date) -> str:
    """12 January 2027"""
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def moved_by(change: float, measure: Measure) -> str:
    if measure.kind == "percent":
        return f"{change:+.1f} points"
    text = ("+" if change >= 0 else "") + written(change, measure)
    return text + (f" {measure.unit}" if measure.unit else "")


def how_far(days: list[ChangedDay], measure: Measure) -> str:
    """By how much past days moved since they were first published."""
    moves = sorted(round(d.now - d.first, measure.digits) for d in days if d.now is not None)
    if not moves:
        return "Their numbers are gone"
    write = lambda v: ("+" if v >= 0 else "") + written(v, measure)        # noqa: E731
    unit = " points" if measure.kind == "percent" else f" {measure.unit}" if measure.unit else ""
    return f"They moved by {write(moves[0])}" + (f" to {write(moves[-1])}" if moves[0] != moves[-1] else "") + unit

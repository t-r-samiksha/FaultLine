"""One record as an example: how it is today, how it is with a change, and how it should be. Its ID was replaced, so it is not shown."""
from collections import Counter

from pydantic import BaseModel

from faultline.engine.impact import values_of, wrong_records
from faultline.engine.measure import show
from faultline.formats import Measure


class Example(BaseModel):
    priority: str | None
    today: str                      # good, bad or missing. The connector has the words for them
    now: str
    right: str
    today_value: str | None = None
    now_value: str | None = None


def example_of(today: list[tuple] | None, now: list[tuple] | None, right: list[tuple] | None, measure: Measure) -> Example | None:
    """Always the same record: one that is wrong today, if possible with the rarest priority, because that is the one people ask about."""
    if None in (today, now, right) or not (wrong := wrong_records(today, right)):
        return None
    count, rows = Counter(row[1] for row in today), [{row[0]: row for row in some} for some in (today, now, right)]
    chosen = min(wrong, key=lambda record: (count[rows[0][record][1]], str(record)))
    words = [some[chosen][2] if chosen in some else "missing" for some in rows]
    values = [values_of(some).get(chosen) for some in (today, now)]
    written = [None if value is None else show(round(value, measure.digits), measure) for value in values]
    return Example(priority=rows[0][chosen][1], today=words[0], now=words[1], right=words[2], today_value=written[0], now_value=written[1])

"""The number of each day as FAULTLINE first saw it.

Some companies keep no record of what they published earlier. When their pipeline builds every day again, a wrong change moves all days together, and
today looks normal beside its own past. So FAULTLINE keeps the numbers itself, in its own folder: numbers/<company>.json. The company is not asked for anything.
A number is kept only when nothing is known to be wrong, and it is never overwritten."""
import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

from faultline.connectors.base import Fact

KEEP = 400          # days of one number


class FirstSeen:
    def __init__(self, folder: Path | None = None, platform: str = "", earlier: list[dict] = ()):
        """earlier: what the saved reports say about their day (newest.earlier_reports). Without a folder nothing is read or kept."""
        self.file = folder and folder / "numbers" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', platform) or 'platform'}.json"
        self.numbers, self.now, self.good, self.earlier = self.read(), {}, {}, list(earlier)     # now: every day. good: without the days of incidents
        self.about: dict[str, date] = {}        # an incident about an older day: that day is judged, and not the newest one
        self.one_day = False                    # True for a check of a fix: it never turns to another day
        self.reported: dict[tuple, float | None] = {}     # past days that moved, as an earlier incident already showed them
        for number in [n for report in self.earlier for n in report["numbers"] if n.get("status") == "incident"]:
            self.reported |= {(number["metric"], date.fromisoformat(day["day"])): day["now"] for day in number.get("changed_days") or []}

    @classmethod
    def of(cls, report) -> "FirstSeen":
        """What an investigation knew. A check of its fix must judge the number in the same way."""
        seen = cls()
        seen.one_day = True         # past days that moved are an incident of their own
        for number in [report.detection, *report.watched]:
            seen.numbers[number.metric] = dict(number.past)
            if number.moved_from is not None:
                seen.numbers[number.metric][number.day], seen.about[number.metric] = number.moved_from, number.day
        return seen

    def read(self) -> dict[str, dict[date, float]]:
        """A file that cannot be read only means that FAULTLINE starts to collect again."""
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8")) if self.file else {}
            return {metric: {date.fromisoformat(day): float(row["value"]) for day, row in days.items()} for metric, days in saved.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def look(self, metric: str, history: dict[date, float], wrong_days) -> dict[date, float]:
        """The first numbers of these days. Days with an incident of their own do not count, because their first number was wrong."""
        self.now[metric] = history
        self.good[metric] = {day: value for day, value in history.items() if day not in wrong_days}
        return {day: value for day, value in self.numbers.get(metric, {}).items() if day in history and day not in wrong_days}

    def fact(self, metric: str, first: dict[date, float], history: dict[date, float]) -> Fact:
        return Fact("FAULTLINE", f"Read the numbers of {metric} as FAULTLINE first saw them",
                    [{"day": day.isoformat(), "first": value, "now": history[day]} for day, value in sorted(first.items())])

    def half_repaired(self) -> bool:
        """After the main cause is repaired the number can be normal while a smaller mistake is still there. Such numbers are not kept."""
        for report in self.earlier:
            right = ((report.get("healed") or {}).get("without_small") or {}).get("numbers") or {}
            for number in report["numbers"]:
                now = self.now.get(number["metric"], {}).get(date.fromisoformat(number["day"]))
                if number["metric"] in right and now is not None and abs(now - right[number["metric"]]) > number["measure"]["gap"]:
                    return True
        return False

    def keep(self) -> None:
        """Called only when no number is wrong."""
        if self.file is None or self.half_repaired():
            return
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            saved = saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            saved = {}
        at, before = datetime.now(timezone.utc).isoformat(timespec="seconds"), json.dumps(saved, sort_keys=True)
        for metric, history in self.good.items():
            days = {day.isoformat(): {"value": value, "seen_at": at} for day, value in history.items()} | (saved.get(metric) or {})
            saved[metric] = dict(sorted(days.items())[-KEEP:])
        if json.dumps(saved, sort_keys=True) == before:
            return
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            new = self.file.with_suffix(".new")
            new.write_text(json.dumps(saved, indent=1), encoding="utf-8")
            os.replace(new, self.file)
        except OSError:
            pass            # the next run is a new chance

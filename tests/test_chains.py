"""Several changes of the same thing, one after another, and several causes at once. A pretend pipeline, so no database is needed.

Every state that is tested must be one that the company had, or could have had. A mistake that was corrected must not come back to life."""
from datetime import date, datetime, timedelta, timezone

import pytest

from faultline.connectors.base import Undo
from faultline.engine import replay as replay_module
from faultline.engine.chains import link_changes, with_later
from faultline.engine.detect import same_weekdays
from faultline.engine.evidence import EvidenceLog
from faultline.engine.replay import replay
from faultline.engine.verdict import decide_verdict
from faultline.formats import Detection, Suspect
from faultline.sandbox import pipeline_with

DAY, NORMAL = date(2030, 1, 8), 97.0
START = datetime(2030, 1, 6, tzinfo=timezone.utc)


class Company:
    """Things that have a value, and the changes to them in the order in which they were made."""

    def __init__(self, *changes: tuple[str, str, str, str], damage, layer="config", older=()):
        """changes are (ID, thing, value before, value after). damage gives the points that a state loses."""
        self.changes, self.damage, self.layer, self.states = changes, damage, layer, []
        self.suspects, self.undos = [], {}
        for number, (name, thing, before, after) in enumerate(changes):
            self.suspects.append(Suspect(
                suspect_id=name, change_ref=name, summary=name, layer=layer, target=thing, before_ref=before, after_ref=after,
                effective_at=START + timedelta(hours=number), feeds_metric=True, replayable=True, older=name in older, evidence_ids=["EV-0001"]))
            self.undos[name] = Undo("", thing, before, version=number + 2) if layer == "code" else Undo("", thing, "", params=(after, before))
        self.undos = link_changes(self.suspects, self.undos)
        self.now = {thing: after for _, thing, _, after in changes}

    def state(self, on: set[str]) -> dict[str, str]:
        """As the real sandbox makes it: SQL by version, everything else by one undo statement after another."""
        steps, repairs = pipeline_with(list(self.now), self.now, self.undos, on)
        found = dict(steps)
        for undo in repairs:
            after, before = undo.params
            if found[undo.name] == after:
                found[undo.name] = before
        return found

    def run(self, on: set[str]) -> dict:
        self.states.append(self.state(on))
        return dict.fromkeys(same_weekdays(DAY), NORMAL) | {DAY: NORMAL - self.damage(self.states[-1])}

    def search(self, folder):
        live = NORMAL - self.damage(self.now)
        found = Detection(status="incident", metric="m", day=DAY, actual=live, expected=NORMAL, change=live - NORMAL, score=9, evidence_ids=["EV-0001"])
        return replay(self.suspects, self.run, found, EvidenceLog(folder))


def verdict(outcome) -> str:
    return decide_verdict(outcome, [])[0]


def status(company) -> dict:
    return {s.suspect_id: s.status.value for s in company.suspects}


# The incident from the outside test: a merge and an SQL change broke the number, the SQL was put back, and then two values were wrong.
@pytest.mark.parametrize("layer", ["code", "config"])
def test_a_repaired_incident_never_comes_back(layer, tmp_path):
    company = Company(("merge", "places", "two", "one"), ("simpler", "rule", "v1", "v2"), ("back", "rule", "v2", "v1"),
                      ("wrong1", "a", "14", "4"), ("wrong2", "b", "14", "5"), layer=layer,
                      damage=lambda s: 10.1 * (s["places"] == "one" and s["rule"] == "v2") + 3.6 * (s["a"] == "4") + 2.1 * (s["b"] == "5"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.confirmed_separately
    assert outcome.cause_sets == [["wrong2"], ["wrong1"]] or outcome.cause_sets == [["wrong1"], ["wrong2"]]
    assert all(s["rule"] == "v1" for s in company.states)
    assert status(company) == {"merge": "cleared", "simpler": "cleared", "back": "cleared", "wrong1": "cause", "wrong2": "cause"}


@pytest.mark.parametrize("layer", ["code", "config", "source"])
def test_wrong_then_corrected_then_wrong_again(layer, tmp_path):
    company = Company(("wrong", "limit", "14", "4"), ("corrected", "limit", "4", "14"), ("wrong again", "limit", "14", "5"), layer=layer,
                      damage=lambda s: 9 * (s["limit"] != "14"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_ids == ["wrong again"]
    assert all(s["limit"] != "4" for s in company.states)
    assert len(outcome.runs) <= 4


@pytest.mark.parametrize("layer", ["code", "config"])
def test_a_wrong_value_corrected_and_another_thing_wrong(layer, tmp_path):
    company = Company(("wrong", "x", "14", "4"), ("corrected", "x", "4", "14"), ("other", "y", "14", "4"), layer=layer,
                      damage=lambda s: 5 * (s["x"] == "4") + 5 * (s["y"] == "4"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_ids == ["other"] and outcome.confirmed_both_ways


@pytest.mark.parametrize("layer", ["code", "config"])
def test_three_versions_and_the_first_one_broke_it(layer, tmp_path):
    """The later ones kept the mistake. They are not blamed, and the reason says what they did."""
    company = Company(("broke it", "rule", "good", "bad"), ("new words", "rule", "bad", "bad, new words"), ("more words", "rule", "bad, new words", "bad, more words"),
                      layer=layer, damage=lambda s: 9 * s["rule"].startswith("bad"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_ids == ["broke it"] and outcome.confirmed_both_ways
    assert status(company) == {"broke it": "cause", "new words": "cleared", "more words": "cleared"}
    assert "did not repair it" in company.suspects[2].reason


def test_three_versions_and_the_middle_one_broke_it(tmp_path):
    company = Company(("harmless", "rule", "good", "good, new words"), ("broke it", "rule", "good, new words", "bad"), ("more words", "rule", "bad", "bad, more words"),
                      layer="code", damage=lambda s: 9 * s["rule"].startswith("bad"))
    assert company.search(tmp_path).cause_ids == ["broke it"]


def test_two_separate_causes_and_one_pair(tmp_path):
    company = Company(("p", "p", "0", "1"), ("one", "one", "0", "1"), ("q", "q", "0", "1"), ("two", "two", "0", "1"), ("fine", "fine", "0", "1"),
                      damage=lambda s: 6 * (s["p"] == s["q"] == "1") + 4 * (s["one"] == "1") + 5 * (s["two"] == "1"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and sorted(map(sorted, outcome.cause_sets)) == [["one"], ["p", "q"], ["two"]]
    assert status(company)["fine"] == "cleared"


def test_a_pair_where_one_half_was_changed_twice(tmp_path):
    company = Company(("merge", "places", "two", "one"), ("simpler", "rule", "v1", "v2"), ("comment", "rule", "v2", "v2, comment"), layer="code",
                      damage=lambda s: 9 * (s["places"] == "one" and s["rule"].startswith("v2")))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_sets == [["merge", "simpler"]]


def test_a_change_that_does_less_damage_than_the_limit_is_still_named(tmp_path):
    """Without the first cause the number is normal again, but it is not what it was."""
    company = Company(("big", "x", "0", "1"), ("small", "y", "0", "1"), ("fine", "z", "0", "1"),
                      damage=lambda s: 8 * (s["x"] == "1") + 1.5 * (s["y"] == "1"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_ids == ["big"]
    assert [(m.suspect_ids, m.before, m.after) for m in outcome.also_moved] == [(["small"], 95.5, 97.0)]
    assert "still moves the number" in next(s for s in company.suspects if s.suspect_id == "small").reason


def test_an_older_change_in_the_chain(tmp_path):
    """It was made more than a week ago and was harmless. The newer change of the same thing broke the number."""
    company = Company(("old", "limit", "14", "15"), ("new", "limit", "15", "4"), older={"old"}, damage=lambda s: 9 * (s["limit"] == "4"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_ids == ["new"] and outcome.older_not_tested == []


def test_the_limit_is_said_and_nothing_is_guessed(tmp_path, monkeypatch):
    monkeypatch.setattr(replay_module, "MAX_RUNS", 4)
    company = Company(*((f"c{n}", f"t{n}", "0", "1") for n in range(8)), damage=lambda s: 9 * (s["t0"] == s["t7"] == "1"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "INSUFFICIENT_EVIDENCE" and outcome.cause_ids == []
    assert any("Stopped after 4" in text for text in outcome.missing)


def test_what_is_linked():
    """Only when the later change says that it started from what the earlier one left. Two changes of one column can be about different records."""
    company = Company(("a", "t", "1", "2"), ("b", "t", "2", "3"), ("c", "t", "7", "8"), ("d", "other", "3", "4"), damage=lambda s: 0)
    assert {s.suspect_id: s.replaced_by for s in company.suspects} == {"a": "b", "b": None, "c": None, "d": None}
    assert with_later(company.suspects, ["a"]) == ["a", "b"] and with_later(company.suspects, ["d"]) == ["d"]
    assert list(company.undos) == ["d", "c", "b", "a"]      # the newest is undone first


def undone_together(company, outcome, ids) -> bool:
    """Is there a run in which exactly these changes, and what was built on them, are undone?"""
    on = {s.suspect_id for s in company.suspects} - set(with_later(company.suspects, ids))
    return any(set(run.changes_on) == on for run in outcome.runs)


@pytest.mark.parametrize("layer", ["code", "config"])
def test_every_count_of_separate_causes_has_its_run_when_a_thing_was_repaired_before(layer, tmp_path):
    """A setting was wrong, was put back and is wrong again, and one pair is harmful together. The counts and the recovery check need these states."""
    company = Company(("wrong", "limit", "14", "4"), ("corrected", "limit", "4", "14"), ("again", "limit", "14", "5"),
                      ("merge", "places", "two", "one"), ("simpler", "rule", "v1", "v2"), layer=layer,
                      damage=lambda s: 5 * (s["limit"] != "14") + 6 * (s["places"] == "one" and s["rule"] == "v2"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and sorted(map(sorted, outcome.cause_sets)) == [["again"], ["merge", "simpler"]]
    for undone in (["again", "merge", "simpler"], ["again"], ["merge", "simpler"], ["again", "merge"], ["again", "simpler"]):
        assert undone_together(company, outcome, undone), undone
    assert all(s["limit"] != "4" for s in company.states)


def test_a_pair_with_a_thing_that_was_repaired_before_can_be_counted(tmp_path):
    company = Company(("wrong", "rule", "v1", "v2"), ("back", "rule", "v2", "v1"), ("again", "rule", "v1", "v3"), ("merge", "places", "two", "one"), layer="config",
                      damage=lambda s: 9 * (s["places"] == "one" and s["rule"] == "v3"))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_ids == ["again", "merge"]
    assert undone_together(company, outcome, ["again", "merge"])

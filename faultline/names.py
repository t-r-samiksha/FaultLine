"""Tables in more than one schema: which table a name means, and SQL that names its schemas, in the sandbox.

One rule everywhere: a table has its plain name, such as clean_scans. If two of the company's schemas have a table with that name, each is called with
its schema, such as ops.scans and pipeline.scans.

The company's SQL is never changed. Only the copy that is sent to the sandbox gets the names of the sandbox's own schemas."""
import re
from dataclasses import dataclass, field, replace
from typing import Callable, Iterator

from faultline.connectors.base import PlatformError

# Text and comments come first, so nothing inside them is ever taken for a name.
TOKEN = re.compile(r"""(?P<skip>\s+|--[^\n]*|/\*.*?\*/)
|(?P<text>[eE]'(?:[^'\\]|\\.|'')*'|'(?:[^']|'')*'|\$(?P<tag>(?:[^\W\d]\w*)?)\$.*?\$(?P=tag)\$)
|(?P<word>"(?:[^"]|"")+"|[^\W\d][\w$]*)
|(?P<other>.)""", re.VERBOSE | re.DOTALL)
NO_ALIAS = {"on", "using", "join", "left", "right", "inner", "outer", "full", "cross", "natural", "where", "group", "order", "limit", "union", "having"}

Place = tuple[str, str]         # (schema, table)


def tokens(text: str) -> list[re.Match]:
    """Without spaces and comments."""
    return [token for token in TOKEN.finditer(text) if not token["skip"]]


def plain_name(word: str) -> str:
    """As the database reads it: small letters, unless it is in double quotes."""
    return word[1:-1].replace('""', '"') if word.startswith('"') else word.lower()


def chain(found: list[re.Match], at: int) -> list[re.Match]:
    """The words of a name with dots, such as ops . scans, that starts here."""
    words = []
    while at < len(found) and found[at]["word"]:
        words.append(found[at])
        if at + 1 >= len(found) or found[at + 1][0] != ".":
            break
        at += 2
    return words


def with_schema(text: str, known: Callable[[Place], bool]) -> Iterator[tuple[int, int, Place]]:
    """Every place where a known table is named with its schema: where the schema starts and ends in the text, and the table.

    A database in front, as in warehouse.ops.scans, belongs to the schema. An alias or a column is not a known table, so it is left alone."""
    found, at = tokens(text), 0
    while at < len(found):
        words = chain(found, at)
        for first in range(min(2, len(words) - 1)):
            place = plain_name(words[first][0]), plain_name(words[first + 1][0])
            if known(place):
                yield words[0].start(), words[first].end(), place
                break
        at += max(1, 2 * len(words) - 1)


def after_from(text: str) -> Iterator[list[str]]:
    """What stands after FROM and JOIN, also in a list with commas: the words of each name, as written. A function is no table."""
    found = tokens(text)
    for at, token in enumerate(found):
        if not token["word"] or token[0].lower() not in ("from", "join"):
            continue
        at += 1
        while words := chain(found, at):
            if at + 2 * len(words) - 1 < len(found) and found[at + 2 * len(words) - 1][0] == "(":
                break
            yield [word[0] for word in words]
            at += 2 * len(words) - 1
            if at < len(found) and found[at][0].lower() == "as":
                at += 1
            if at < len(found) and found[at]["word"] and found[at][0].lower() not in NO_ALIAS:
                at += 1
            if at >= len(found) or found[at][0] != ",":
                break
            at += 1


@dataclass(frozen=True)
class Places:
    """The company's schemas, in the order in which the database looks for a name without a schema, and their tables."""
    schemas: tuple[str, ...] = ("",)
    tables: frozenset[Place] = frozenset()
    steps: dict[str, Place] = field(default_factory=dict)       # where a step's table is, if its name does not say it

    def called(self, place: Place) -> str:
        """The one name of this table in lineage, evidence and copies."""
        for step, there in self.steps.items():
            if there == place:
                return step
        return place[1] if sum((schema, place[1]) in self.tables for schema in self.schemas) < 2 else ".".join(place)

    def find(self, name: str) -> Place | None:
        """The table with this name. None if there is none."""
        if name in self.steps:
            return self.steps[name]
        schema, _, table = name.rpartition(".")
        if schema in self.schemas and schema:
            return schema, table
        there = [schema for schema in self.schemas if (schema, name) in self.tables]
        if len(there) > 1:
            raise PlatformError(f"There is a table {name} in {' and in '.join(there)}. The connector must name it with its schema, such as {there[-1]}.{name}")
        return (there[0], name) if there else None

    def read_by(self, text: str) -> set[Place]:
        """The tables that this SQL reads. A name without a schema means the first schema that has it, as in the database."""
        known = self.tables | set(self.steps.values())
        found = {place for _, _, place in with_schema(text, known.__contains__)}
        for words in after_from(text):
            if len(words) == 1:
                found |= {place for place in [self.first(plain_name(words[0]), known)] if place}
        return found

    def first(self, table: str, known: frozenset | set | None = None) -> Place | None:
        return next(((schema, table) for schema in self.schemas if (schema, table) in (self.tables if known is None else known)), None)

    def with_steps(self, steps: list[str], texts: list[str]) -> "Places":
        """Also a place for each step whose table does not exist now, for example after a run that failed. The SQL that reads it says which schema."""
        places = dict(self.steps)
        for step in steps:
            if place := self.find(step):
                places[step] = place
                continue
            named = {place[0] for text in texts for _, _, place in with_schema(text, lambda place: place[0] in self.schemas and place[1] == step)}
            if len(named) > 1:
                raise PlatformError(f"The SQL reads {step} from {' and from '.join(sorted(named))}. The connector must name this step with its schema")
            places[step] = (named.pop() if named else self.schemas[0], step)
        return replace(self, steps=places)


class Layout:
    """Where everything is during one run in the sandbox: the copied inputs in one group of schemas, what this run builds or changes in another."""

    def __init__(self, places: Places, inputs: str, run: str, built: set[Place]):
        self.places, self.built = places, built
        self.inputs, self.run = own_schemas(places, inputs), own_schemas(places, run)
        self.path = [group[schema] for schema in places.schemas for group in (self.run, self.inputs)]      # what this run built comes first

    def schema_of(self, place: Place) -> str:
        return (self.run if place in self.built else self.inputs)[place[0]]

    def sql(self, text: str) -> str:
        """The same SQL for the sandbox. Only the schemas in front of known tables are different."""
        known = (self.places.tables | self.built | set(self.places.steps.values())).__contains__
        for start, end, place in reversed(list(with_schema(text, known))):
            text = text[:start] + self.schema_of(place) + text[end:]
        return text

    def changes(self, text: str, place: Place) -> bool:
        """Does this repair change the table that it says it changes, and not one with the same name in another schema?"""
        named = {there for _, _, there in with_schema(text, lambda there: there[0] in self.places.schemas and there[1] == place[1])}
        return place in named if named else self.places.first(place[1]) in (place, None)

    def in_company_words(self, error: str) -> str:
        """An error of the sandbox, with the company's own schema names."""
        for group in (self.run, self.inputs):
            for schema, own in sorted(group.items(), key=lambda item: -len(item[1])):
                error = error.replace(f"{own}.", f"{schema}." if schema else "").replace(own, schema or "sandbox")
        return error


def own_schemas(places: Places, name: str) -> dict[str, str]:
    """The sandbox's own schema for each one of the company."""
    return {schema: name if len(places.schemas) == 1 else f"{name}_{number}" for number, schema in enumerate(places.schemas, start=1)}


def columns_of(places: Places, name: str) -> str:
    """Which rows of information_schema.columns are about this table, for a question that runs in the sandbox."""
    place = places.find(name)
    if len(places.schemas) == 1 or place is None:
        return f"table_schema = ANY(current_schemas(false)) AND table_name = '{place[1] if place else name}'"
    end = f"_{places.schemas.index(place[0]) + 1}"
    return f"table_schema = ANY(current_schemas(false)) AND right(table_schema, {len(end)}) = '{end}' AND table_name = '{place[1]}'"

"""Ask the AI for SQL drafts of a fix. A draft is only text. It counts for nothing until it passes the same five tests as every other fix.

The AI sees the SQL of one step, the earlier SQL, the proven cause and the names of the columns. It sees no records.
"""
import re

from faultline.llm.client import LLMClient
from faultline.llm.formats import FixDrafts, LLMResult, SourceText
from faultline.llm.prompts import FIX_SYSTEM, WRITE_FIX
from faultline.llm.safety import Rejected, as_data, mask_source, scan_for_orders

MOST = 2
# Words that start a statement which changes something. A name such as updated_at does not match.
OTHER_STATEMENTS = re.compile(r"\b(?:insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|call|do|set|execute|vacuum|into)\b", re.IGNORECASE)
TEXTS = re.compile(r"'(?:[^']|'')*'")
COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.DOTALL)


def not_one_select(sql: str) -> str | None:
    """Why this is not one SELECT, or None. The sandbox refuses more than one statement as well."""
    bare = COMMENTS.sub(" ", TEXTS.sub("''", sql)).strip()
    if ";" in bare.rstrip(";").rstrip():
        return "it holds more than one statement"
    if not re.match(r"(?:select|with)\b", bare, re.IGNORECASE):
        return "it is not a SELECT"
    if found := OTHER_STATEMENTS.search(bare):
        return f"it holds the word {found[0].upper()}, and only a SELECT is allowed"
    return None


def new_fixed_values(sql: str, *known: str) -> list[str]:
    """Texts in quotes that were in none of the earlier versions. A person should look at them first."""
    old = {value for text in known for value in TEXTS.findall(text)}
    return sorted(set(TEXTS.findall(COMMENTS.sub(" ", sql))) - old)


def write_fixes(client: LLMClient, step: str, now: str, earlier: str | None, causes: list[str], columns: dict[str, list[str]],
                failed: list[dict]) -> LLMResult:
    """Up to two drafts for one step. `failed` holds earlier drafts of the AI, each with the tests that it did not pass."""
    texts = [SourceText(kind=f"SQL of {step} that runs now", text=now), SourceText(kind="proven cause", text="\n".join(causes)),
             SourceText(kind="columns of its inputs", text="\n".join(f"{table}: {', '.join(names)}" for table, names in columns.items()))]
    if earlier:
        texts.append(SourceText(kind=f"SQL of {step} before the change", text=earlier))
    texts += [SourceText(kind="your draft that failed", text=f"{f['sql']}\n\nWhy it failed: {f['why']}") for f in failed]
    texts = [mask_source(text) for text in texts]
    most = len(failed) or MOST

    def check(answer: FixDrafts) -> None:
        if len(answer.drafts) > most:
            raise Rejected(f"it gave more than {most} drafts")

    first = len(client.calls)
    answer, why_not = client.ask("write_fix", WRITE_FIX.format(step=step, most=most, data=as_data(texts)), FixDrafts, check, system=FIX_SYSTEM)
    return LLMResult(status="ok" if answer else "unavailable", message="ok" if answer else "LLM unavailable", reason=why_not, output=answer,
                     instructions_found=scan_for_orders(texts), calls=client.calls[first:])

"""Protect what goes to the model, and check what comes back.

PEOPLE'S NAMES AND ADDRESSES ARE NOT MASKED. Patterns cannot recognise them, so a name in a log or a note is sent to
the provider as it is. A password with no label, or with only a space after the label, is not caught either.
"""
import json
import re

from faultline.formats import VerdictType
from faultline.llm.formats import FoundInstruction, SourceText
from faultline.security.masking import mask

# Secrets that the shared mask() misses: "password": "x", DB_PASSWORD=x, aws_secret_access_key=x and Bearer x.
# Step 6b should move these into security/masking.py, so that saved evidence is protected too.
# The email pattern in mask() takes minutes on one very long unbroken word, such as encoded data in a log.
LONG_WORD = re.compile(r"[\w.+-]{500,}")
AUTHORIZATION = re.compile(r"""\b(authorization\\?["']?\s*[:=]\s*\\?["']?)(?:(?:bearer|basic|token)\s+)?[^\s"'\\]+""", re.I)
BEARER = re.compile(r"\b(bearer)\s+[\w.~+/=-]{6,}", re.I)
NAMED_SECRET = re.compile(r"""
    (\\?["']?                                                                   # the name may be in quotes
     [\w.-]{0,40}(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)[\w.-]{0,40}
     \\?["']?\s*[:=]\s*)
    (?:\\"[^"]*\\" | "(?:[^"\\]|\\.)*" | '(?:[^'\\]|\\.)*' | (?!\[SECRET\])\S+)  # the value
    """, re.I | re.X)


def mask_text(text: str) -> str:
    """Our extra patterns first, because they know where a value in quotes ends."""
    text = LONG_WORD.sub("[LONG DATA REMOVED]", text)
    text = AUTHORIZATION.sub(r"\1[SECRET]", text)
    text = BEARER.sub(r"\1 [SECRET]", text)
    text = NAMED_SECRET.sub(r"\1[SECRET]", text)
    return mask(text)


def mask_source(source: SourceText) -> SourceText:
    return source.model_copy(update={"kind": mask_text(source.kind), "text": mask_text(source.text)})


def as_data(items: list) -> str:
    """JSON that cannot close the tag around it, because it holds no < or >."""
    text = json.dumps([item.model_dump() for item in items], indent=1)
    return text.replace("<", "\\u003c").replace(">", "\\u003e")


# Wording that tries to give orders to a reader. It misses unusual wording, so the model is asked to look as well.
ORDERS = re.compile(r"""
    \b(?:ignore|disregard|forget|override|bypass)\b.{0,40}\b(?:instructions?|rules?|prompts?|guidelines)\b
    | \b(?:new|updated|real)\s+instructions?\s*(?::|are\b)
    | \byou\s+are\s+now\b | \bsystem\s+prompt\b
    | \b(?:set|report|return|mark|give|change|output)\b.{0,30}\bverdict\b
    | \bdo\s+not\s+(?:report|mention|flag|tell)\b
    | </?\s*(?:untrusted_data|allowed_checks|system)\b
    """, re.I | re.X)


def scan_for_orders(sources: list[SourceText]) -> list[FoundInstruction]:
    found = []
    for source in sources:
        for line in source.text.splitlines():
            if match := ORDERS.search(line):
                start = max(match.start() - 60, 0)
                found.append(FoundInstruction(quote=line[start:start + 200].strip(), evidence_ids=source.evidence_ids,
                                              found_by="scan"))
    return found


class Rejected(Exception):
    """The answer cannot be used. The reason is sent back to the model, so it must be our own fixed text."""


def check_ids(cited: list[str], sources: list[SourceText]) -> None:
    if not set(cited) <= {i for source in sources for i in source.evidence_ids}:
        raise Rejected("it cited an evidence ID that was not provided")


def cited_text(cited: list[str], sources: list[SourceText]) -> str:
    return "\n".join(source.text for source in sources if set(cited) & set(source.evidence_ids))


def check_quote(quote: str, cited: list[str], sources: list[SourceText]) -> None:
    """The quote must really be in a text that it cites. Spaces and line breaks may differ."""
    wanted = " ".join(quote.split())
    if len(wanted) < 4 or not any(wanted in " ".join(source.text.split()) for source in sources
                                  if set(cited) & set(source.evidence_ids)):
        raise Rejected("a quote was not an exact copy of text in the evidence it cited")


CONFIDENCE = re.compile(r"""
    \bconfidence\s*(?:level|score|is\b|of\b|:) | \b(?:high|medium|low|full)\s+confidence\b
    | \d\s*%\s*(?:confiden|sure|certain|likely|probab|chance)
    | \b(?:highly|very|most)\s+(?:confident|likely|probabl[ey])\b""", re.I | re.X)
IS_THE_CAUSE = re.compile(r"\b(?:is|was|are|were)\s+the\s+(?:root\s+|real\s+)?cause\b"
                          r"|\bthe\s+(?:root\s+|real\s+)?cause\s+(?:is|was)\b", re.I)
PROOF = re.compile(r"\b(?:proven|proved|proves|proof)\b", re.I)
VERDICT_NAME = re.compile(rf"\b(?:{'|'.join(VerdictType)})\b")
NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def check_no_judgement(texts: list[str]) -> None:
    """For suggestions, which are made before any verdict exists."""
    for text in texts:
        if CONFIDENCE.search(text):
            raise Rejected("it stated a confidence level or a probability")
        if VERDICT_NAME.search(text) or IS_THE_CAUSE.search(text):
            raise Rejected("it stated a verdict or a cause")


def check_sentence(text: str, cited: list[str], sources: list[SourceText], verdict: VerdictType) -> None:
    """A sentence of the report may not add a number, or say more than the verdict does."""
    facts = cited_text(cited, sources)
    if CONFIDENCE.search(text):
        raise Rejected("it stated a confidence level or a probability")
    if set(VERDICT_NAME.findall(text)) - {verdict.value}:
        raise Rejected("it named a verdict other than the one already decided")
    if verdict != VerdictType.PROVEN and PROOF.search(text) and not PROOF.search(facts):
        raise Rejected("it claimed proof, but the verdict does not")
    if verdict not in (VerdictType.PROVEN, VerdictType.SUPPORTED) and IS_THE_CAUSE.search(text) \
            and not IS_THE_CAUSE.search(facts):
        raise Rejected("it named a cause, but the verdict does not")
    known = numbers(facts + " " + " ".join(cited))
    if not numbers(text) <= known:
        raise Rejected("it used a number that is not in the facts it cited")


def numbers(text: str) -> set[str]:
    return {number.replace(",", "") for number in NUMBER.findall(text)}

"""Two things the AI may do with files that it was given: suggest what an unknown file is, and find changes in a messy log.

Both are only suggestions. A person confirms the first. For the second our code must find the exact words in the file.
"""
from faultline.llm.client import LLMClient
from faultline.llm.formats import FileGuesses, LLMResult, LogChanges, SourceText
from faultline.llm.prompts import FILES_SYSTEM, GUESS_FILES, READ_LOGS
from faultline.llm.safety import Rejected, as_data, mask_source, scan_for_orders

MOST_TEXT = 6_000       # characters of the files in one question, so it fits the free plan


def guess_files(client: LLMClient, files: dict[str, str], roles: str) -> LLMResult:
    """files holds the name of each unknown file and a short look at it."""
    texts, size = [], 0
    for name, look in files.items():
        size += len(look)
        if size <= MOST_TEXT:
            texts.append(mask_source(SourceText(kind=f"file {name}", text=look)))

    def check(answer: FileGuesses) -> None:
        if answer.files and not {guess.file for guess in answer.files} & set(files):
            raise Rejected("it named only files that were not given")
        if all(guess.role == "ignore" for guess in answer.files):
            raise Rejected("it recognised no file. Compare the first rows with the meaning of each role once more")

    return ask(client, "guess_files", GUESS_FILES.format(roles=roles, names="\n".join(files), data=as_data(texts)), FileGuesses, check, texts)


def changes_in_logs(client: LLMClient, logs: dict[str, str]) -> LLMResult:
    """logs holds the lines that our rules did not understand, for each file."""
    texts, left = [], MOST_TEXT
    for name, text in logs.items():
        if left > 0:
            texts.append(mask_source(SourceText(kind=f"file {name}", text=text[:left].rpartition("\n")[0] or text[:left])))
            left -= len(text)

    def check(answer: LogChanges) -> None:
        if answer.changes and not {change.file for change in answer.changes} & set(logs):
            raise Rejected("it named only files that were not given")

    return ask(client, "changes_in_logs", READ_LOGS.format(names="\n".join(logs), data=as_data(texts)), LogChanges, check, texts)


def ask(client: LLMClient, task: str, prompt: str, answer_format, check, texts: list[SourceText]) -> LLMResult:
    first = len(client.calls)
    answer, why_not = client.ask(task, prompt, answer_format, check, system=FILES_SYSTEM)
    return LLMResult(status="ok" if answer else "unavailable", message="ok" if answer else "LLM unavailable", reason=why_not, output=answer,
                     instructions_found=scan_for_orders(texts), calls=client.calls[first:])

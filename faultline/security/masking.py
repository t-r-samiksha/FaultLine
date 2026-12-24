"""Remove secrets and personal data before anything is saved. Step 4 adds more patterns."""
import re

PATTERNS = [
    (re.compile(r"\b\w+://[^\s:@/]+:[^\s@]+@\S+"), "[SECRET]"),                      # login inside a URL
    (re.compile(r"\b(password|passwd|pwd|secret|token|api[ _-]?key)(\s*[:=]\s*|\s+is\s+)\S+",
                re.IGNORECASE), r"\1\2[SECRET]"),
    (re.compile(r"\b(?:sk-|ghp_|AKIA)[\w-]{12,}"), "[SECRET]"),                      # common key formats
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[EMAIL]"),
]
PHONE = re.compile(r"(?<![\w-])\+?\(?\d[\d ().-]{7,}\d(?![\w-])")


def _phone(match: re.Match) -> str:
    """Dates have 8 digits; phone numbers have 10 to 15."""
    return "[PHONE]" if 10 <= sum(c.isdigit() for c in match[0]) <= 15 else match[0]


def mask(value):
    """Mask every piece of text inside a JSON value."""
    if isinstance(value, str):
        for pattern, replacement in PATTERNS:
            value = pattern.sub(replacement, value)
        return PHONE.sub(_phone, value)
    if isinstance(value, list):
        return [mask(item) for item in value]
    if isinstance(value, dict):
        return {key: mask(item) for key, item in value.items()}
    return value

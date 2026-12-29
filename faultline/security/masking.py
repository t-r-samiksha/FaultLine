"""Remove secrets and personal data before anything is saved or sent to a model. This is the only copy of the patterns.

PEOPLE'S NAMES AND ADDRESSES ARE NOT MASKED. Patterns cannot recognise them. A password with no label is not caught
either. Every pattern has a length limit, so that very long text cannot make it slow.
"""
import re

LABEL = r"(?:password|passwd|pwd|secret|token(?!s)|api[ _-]?key|access[_-]?key|private[_-]?key)"
DONE = r"(?!\[SECRET\])"            # already hidden, so masking twice changes nothing
QUOTED = r"""\\"[^"]{0,2000}\\" | "(?:[^"\\]|\\.){0,2000}" | '(?:[^'\\]|\\.){0,2000}'"""

PATTERNS = [(re.compile(pattern, re.IGNORECASE | re.VERBOSE), replacement) for pattern, replacement in (
    # A private key, over several lines
    (r"-----BEGIN[ ]([A-Z ]{0,30})PRIVATE[ ]KEY-----[\s\S]*?(?:-----END[ ]\1PRIVATE[ ]KEY-----|\Z)", "[SECRET]"),
    # A login inside a URL, such as a connection string
    (r"\b\w{1,30}://[^\s:@/]{0,200}:[^\s@]{1,500}@\S+", "[SECRET]"),
    # Authorization: Bearer abc, also in JSON
    (rf"""\b(authorization\\?["']?\s{{0,20}}[:=]\s{{0,20}}\\?["']?)(?:(?:bearer|basic|token)\s{{1,20}})?{DONE}[^\s"'\\]+""",
     r"\1[SECRET]"),
    (r"\b(bearer)\s{1,20}[\w.~+/=-]{6,}", r"\1 [SECRET]"),
    # "password": "x", DB_PASSWORD=x, aws_secret_access_key = x. Only the label has to match, not what is before it.
    (rf"""({LABEL}[\w.-]{{0,40}}\\?["']?\s{{0,20}}[:=]\s{{0,20}})(?:{QUOTED}|{DONE}\S+)""", r"\1[SECRET]"),
    (rf"\b({LABEL}\s{{1,20}}is\s{{1,20}}){DONE}\S+", r"\1[SECRET]"),
    # PASSWORD 'x', and PASSWORD x when x has a digit and is not a date or an ID such as INC-0001
    (rf"""((?<![a-z]){LABEL}\s{{1,20}})(?:{QUOTED}
          |(?!\d{{4}}-\d\d-\d\d|[a-z]{{2,8}}-\d+\b)(?=[^\s\d]{{0,200}}\d)(?=\S{{0,200}}[^\s\d.,:]){DONE}\S{{5,}})""", r"\1[SECRET]"),
    # Common key formats, whatever stands in front of them
    (r"\b(?:sk-|gsk_|ghp_|github_pat_|xox[a-z]-|AKIA|AIza|eyJ)[\w.-]{12,}", "[SECRET]"),
    (r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}", "[EMAIL]"),
)]
SECRET_NAME = re.compile(rf"(?:^|[_.\s-]){LABEL}$|^authorization$", re.IGNORECASE)
# A date and time first, so that its digits are never read as a phone number.
TIME_OR_PHONE = re.compile(r"(\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?)?)|(?<![\w-])\+?\(?\d[\d ().-]{7,}")


# 13 to 19 digits in one piece, or in the groups that are printed on a card. Never a part of a longer number or of an ID.
CARD = re.compile(r"(?<![\w.-])(?:\d{13,19}|\d{4}([ -])\d{4}\1\d{4}\1\d{4}(?:\1\d{1,3})?|\d{4}([ -])\d{6}\2\d{4,5})(?!\w|[.-]\w)")
# How the numbers of cards begin. The digits of a time or of an ordinary record number mostly do not.
ISSUER = re.compile(r"4|5|6|3[04-9]|222[1-9]|22[3-9]|2[3-6]|27[01]|2720")


def _card(match: re.Match) -> str:
    """The last digit of a card number is a check digit (Luhn). One in ten other numbers fits it by chance, so the beginning must fit too."""
    digits = [int(c) for c in match[0] if c.isdigit()]
    doubled = [d if n % 2 == 0 else sum(divmod(2 * d, 10)) for n, d in enumerate(reversed(digits))]
    return "[CARD]" if ISSUER.match("".join(map(str, digits))) and sum(doubled) % 10 == 0 else match[0]


def _phone(match: re.Match) -> str:
    """Phone numbers have 10 to 15 digits. The match can run on too far, so end it at the last whole number."""
    if match[1]:
        return match[0]
    text, after = match[0], match.string[match.end():match.end() + 1]
    end = len(text)
    while end and not (text[end - 1].isdigit() and not re.match(r"[\w-]", text[end:end + 1] or after)):
        end -= 1
    return "[PHONE]" + text[end:] if 10 <= sum(c.isdigit() for c in text[:end]) <= 15 else text


def mask(value):
    """Mask every piece of text inside a JSON value."""
    if isinstance(value, str):
        for pattern, replacement in PATTERNS:
            value = pattern.sub(replacement, value)
        return TIME_OR_PHONE.sub(_phone, CARD.sub(_card, value))
    if isinstance(value, (list, tuple)):
        return [mask(item) for item in value]
    if isinstance(value, dict):         # {"password": "x"} is a secret because of its name
        return {key: "[SECRET]" if isinstance(item, str) and item and SECRET_NAME.search(str(key)) else mask(item)
                for key, item in value.items()}
    return value

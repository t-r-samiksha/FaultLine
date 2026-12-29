"""Secrets and personal data are hidden before anything is saved or sent. No database is needed."""
import json
import time
from pathlib import Path

import pytest

import ferry
import fleet
from faultline.connectors.base import Fact
from faultline.engine.evidence import EvidenceLog
from faultline.llm import safety
from faultline.security import masking
from faultline.security.masking import mask

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize("text, hidden", [
    ('{"password": "hunter2"}', '{"password": [SECRET]}'),
    ("DB_PASSWORD=hunter2", "DB_PASSWORD=[SECRET]"),
    ("aws_secret_access_key=abcd", "aws_secret_access_key=[SECRET]"),
    ("Authorization: Bearer abc.def.ghi", "Authorization: [SECRET]"),
    ("PASSWORD hunter2", "PASSWORD [SECRET]"),
    ('{"db": "{\\"password\\": \\"hunter2\\"}"}', '{"db": "{\\"password\\": [SECRET]}"}'),
    ("export API_KEY='hunter2'", "export API_KEY=[SECRET]"),
    ("client_secret: hunter2", "client_secret: [SECRET]"),
    ("the password is hunter2", "the password is [SECRET]"),
    ("CREATE ROLE x LOGIN PASSWORD 'reader';", "CREATE ROLE x LOGIN PASSWORD [SECRET];"),
    ("Server=db;User Id=sa;Password=hunter2;", "Server=db;User Id=sa;Password=[SECRET]"),
    ("postgresql://me:hunter2@host/db", "[SECRET]"),
    ("redis://:hunter2@host:6379/0", "[SECRET]"),
    ("curl -H 'Authorization: Basic aHVudGVyMg=='", "curl -H 'Authorization: [SECRET]'"),
    ("key gsk_abcdefghijklmnop1234 was used", "key [SECRET] was used"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIB\n-----END RSA PRIVATE KEY-----", "[SECRET]"),
    ("ask jo.doe@example.com or +1 901-555-0134 today", "ask [EMAIL] or [PHONE] today"),
])
def test_every_format_is_hidden_and_stays_hidden(text, hidden):
    assert mask(text) == hidden
    assert mask(hidden) == hidden       # masking twice changes nothing


def test_a_secret_is_known_by_its_name_in_the_data():
    assert mask({"password": "hunter2", "MONITOR_TOKEN": "x1", "tokens_in": 5, "key": "S05", "rows": [{"api_key": "x2"}]}) == {
        "password": "[SECRET]", "MONITOR_TOKEN": "[SECRET]", "tokens_in": 5, "key": "S05", "rows": [{"api_key": "[SECRET]"}]}


@pytest.mark.parametrize("text", [
    "2027-01-12T01:10:00+00:00", "2027-01-12 23:00:01", "2027-01-12 23:00:01.123456+00", "from 2027-01-12 to 2027-01-13",
    "S07,S08", "S05/PRIORITY_OVERNIGHT", "20270112-S70", "CHG-104", "REL-1234", "EV-0012", "v14",
    "Service account key rotated", "password rotated in CHG-104", "password changed on 2027-01-12", "token INC-0001",
    "tokens_in: 500", "tokens were counted", "96.4 96.4 87.7 96.4 96.4 96.4",
])
def test_ordinary_values_stay_unchanged(text):
    assert mask(text) == text


def test_the_sql_of_every_pipeline_stays_unchanged():
    texts = [*fleet.STEPS.values(), *ferry.STEPS.values(), *(file.read_text(encoding="utf-8") for file in (ROOT / "incident_files").rglob("*.sql"))]
    assert len(texts) >= 10
    for text in texts:
        assert mask(text) == text


@pytest.mark.parametrize("piece", ["a", "1", "1 ", "1- ", "a.", "a@", "a@b.", "a://b:", "password", 'password "', "token.",
                                   "bearer ", '="', "'", '\\"', "-----BEGIN PRIVATE KEY-----", "eyJ", "2027-01-12 ", "- "])
def test_100_000_characters_take_under_a_second(piece):
    text, began = (piece * 100_000)[:100_000], time.perf_counter()
    mask(text)
    assert time.perf_counter() - began < 1


def test_saved_evidence_is_protected_too(tmp_path):
    log = EvidenceLog(tmp_path)
    log.record(Fact("db", "SELECT 1 -- DB_PASSWORD=hunter2", [{"note": '{"password": "hunter2"}', "password": "hunter2"}]))
    text = log.path.read_text(encoding="utf-8")
    assert "hunter2" not in text and json.loads(text)["evidence"][0]["result"][0]["password"] == "[SECRET]"


def test_there_is_only_one_copy_of_the_patterns():
    assert not [name for name in vars(safety) if name in ("AUTHORIZATION", "BEARER", "NAMED_SECRET")]
    assert safety.mask is masking.mask


CARDS = ["4111111111111111", "4111 1111 1111 1111", "5500-0000-0000-0004", "340000000000009", "3714 496353 98431", "6011000000000004", "4222222222222", "6304000000000000018"]


@pytest.mark.parametrize("card", CARDS)
def test_card_numbers_are_hidden(card):
    assert mask(f"paid with {card}.") == "paid with [CARD]."
    assert mask({"note": f"card={card}, then left"}) == {"note": "card=[CARD], then left"}


@pytest.mark.parametrize("text", [
    "4111111111111112",                 # the check digit is wrong
    "order 1000000000000008",           # no card starts with 1
    "20270112163100", "1798502400000",  # times
    "TDM4111111111111111", "PK-4111111111111111", "4111111111111111-A", "0.4111111111111111", "id_4111111111111111",      # part of a record number
    "41111111111111111111"])            # 20 digits
def test_record_numbers_are_not_cards(text):
    assert "[CARD]" not in mask(text)

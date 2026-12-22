"""Arabic normalisation and Egyptian phone parsing."""

from __future__ import annotations

import pytest

from app.core.arabic import ar_normalize, like_pattern, normalize_digits
from app.core.phone import InvalidPhone, is_egyptian_mobile, normalize_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("أحمد", "احمد"),
        ("إسلام", "اسلام"),
        ("آمنة", "امنه"),
        ("مُحَمَّد", "محمد"),  # tashkeel
        ("مـحـمـد", "محمد"),  # tatweel
        ("مصطفى", "مصطفي"),
        ("فاطمة", "فاطمه"),
        ("مؤمن", "مومن"),
        ("هيئة", "هييه"),
        ("شقة ٣٠٤", "شقه 304"),
        ("Unit A-0304", "unit a-0304"),
    ],
)
def test_ar_normalize(raw: str, expected: str) -> None:
    assert ar_normalize(raw) == expected


def test_spelling_variants_meet() -> None:
    assert ar_normalize("أحمد مصطفى") == ar_normalize("احمد مصطفي")


def test_digits_only() -> None:
    assert normalize_digits("٠١٠۱۲۳") == "010123"
    assert normalize_digits("أحمد") == "أحمد"


def test_like_pattern_escapes_wildcards() -> None:
    assert like_pattern("50%_off") == "%50\\%\\_off%"


@pytest.mark.parametrize(
    "raw",
    [
        "01012345678",
        "010 1234 5678",
        "010-1234-5678",
        "+20 10 1234 5678",
        "201012345678",
        "00201012345678",
        "٠١٠١٢٣٤٥٦٧٨",
        "(010) 1234-5678",
        "\u200e01012345678\u200f",  # LRM/RLM marks pasted from RTL apps
    ],
)
def test_egyptian_mobile_formats(raw: str) -> None:
    assert normalize_phone(raw) == "+201012345678"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("01112345678", "+201112345678"),
        ("01212345678", "+201212345678"),
        ("01512345678", "+201512345678"),
        ("0482123456", "+20482123456"),  # landline (Menoufia, Sadat City area code 048)
        ("+971 50 123 4567", "+971501234567"),  # UAE expat buyer
        ("00966501234567", "+966501234567"),  # KSA
    ],
)
def test_other_valid_numbers(raw: str, expected: str) -> None:
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("bad", ["", "abc", "0101234", "0191234567890", "+20 99"])
def test_invalid_numbers(bad: str) -> None:
    with pytest.raises(InvalidPhone):
        normalize_phone(bad)


def test_is_egyptian_mobile() -> None:
    assert is_egyptian_mobile("+201012345678")
    assert not is_egyptian_mobile("+20482123456")
    assert not is_egyptian_mobile("+971501234567")

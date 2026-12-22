"""Egyptian phone normalisation to E.164 (+20…).

Accepts what people actually type: ``010 1234 5678``, ``01012345678``, ``201012345678``,
``00201012345678``, ``+20 10 1234 5678``, Arabic-Indic digits ``٠١٠١٢٣٤٥٦٧٨``, and
international numbers with an explicit ``+`` / ``00`` prefix (expat buyers).
"""

from __future__ import annotations

import re

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat

from app.core.arabic import normalize_digits

DEFAULT_REGION = "EG"
_SEPARATORS = re.compile("[\\s\\-().\u200e\u200f]")  # spaces, dashes, brackets, LRM/RLM


class InvalidPhone(ValueError):
    pass


def normalize_phone(raw: str, region: str = DEFAULT_REGION) -> str:
    """Return the E.164 form or raise :class:`InvalidPhone`."""
    value = _SEPARATORS.sub("", normalize_digits(raw.strip()))
    if value.startswith("00"):
        value = "+" + value[2:]
    elif value.startswith("20") and len(value) == 12 and region == "EG":
        # 201012345678: country code typed without '+'
        value = "+" + value
    try:
        parsed = phonenumbers.parse(value, region)
    except NumberParseException as exc:
        raise InvalidPhone(raw) from exc
    if not phonenumbers.is_valid_number(parsed):
        raise InvalidPhone(raw)
    return phonenumbers.format_number(parsed, PhoneNumberFormat.E164)


def is_egyptian_mobile(e164: str) -> bool:
    return re.fullmatch(r"\+201[0125]\d{8}", e164) is not None

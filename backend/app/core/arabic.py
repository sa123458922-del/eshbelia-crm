"""Arabic text normalisation for search.

Mirrors the SQL function ``ar_normalize()`` (migration 0002) exactly, so a query string
normalised here matches column values normalised in PostgreSQL. An integration test
asserts both produce identical output.

Rules:
  - strip diacritics (tashkeel U+064B-U+065F, superscript alef U+0670) and tatweel (U+0640)
  - unify alef forms  أ إ آ ٱ -> ا
  - ى -> ي, ة -> ه, ؤ -> و, ئ -> ي
  - Arabic-Indic ٠-٩ and Persian ۰-۹ digits -> 0-9
  - lower-case (Latin)
"""

from __future__ import annotations

import re

_STRIP = re.compile("[ً-ٰٟـ]")

FROM_CHARS = "أإآٱىةؤئ" + "٠١٢٣٤٥٦٧٨٩" + "۰۱۲۳۴۵۶۷۸۹"
TO_CHARS = "اااايهوي" + "0123456789" + "0123456789"
_TABLE = str.maketrans(FROM_CHARS, TO_CHARS)


def ar_normalize(value: str) -> str:
    return _STRIP.sub("", value).translate(_TABLE).lower()


def normalize_digits(value: str) -> str:
    """Only the digit mapping (for phone numbers, receipt numbers, codes)."""
    return value.translate(str.maketrans(FROM_CHARS[8:], TO_CHARS[8:]))


def like_pattern(term: str) -> str:
    """``%term%`` for LIKE with wildcards in user input escaped (use ``escape='\\\\'``)."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"

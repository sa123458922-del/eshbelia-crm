"""Floor naming and unit-code building."""

from __future__ import annotations

_AR_ORDINALS = (
    "الأول",
    "الثاني",
    "الثالث",
    "الرابع",
    "الخامس",
    "السادس",
    "السابع",
    "الثامن",
    "التاسع",
    "العاشر",
    "الحادي عشر",
    "الثاني عشر",
)


def floor_labels(level: int, *, is_roof: bool = False) -> tuple[str, str]:
    """Default (Arabic, English) label, as Egyptian buildings name their floors."""
    if is_roof:
        return "الروف", "Roof"
    if level == 0:
        return "الدور الأرضي", "Ground floor"
    if level < 0:
        n = -level
        return ("البدروم", "Basement") if n == 1 else (f"البدروم {n}", f"Basement {n}")
    ar = f"الدور {_AR_ORDINALS[level - 1]}" if level <= len(_AR_ORDINALS) else f"الدور {level}"
    return ar, f"Floor {level}"


def floor_token(level: int, *, is_roof: bool = False) -> str:
    """Short floor marker inside unit codes: G, B1, R, 1, 2…"""
    if is_roof:
        return "R"
    if level == 0:
        return "G"
    if level < 0:
        return f"B{-level}"
    return str(level)


def desired_levels(floors_above: int, floors_below: int) -> list[int]:
    """Regular (non-roof) levels of a building, basements first."""
    return list(range(-floors_below, floors_above + 1))


def unit_code(pattern: str, *, building: str, level: int, is_roof: bool, suffix: str) -> str:
    return (
        pattern.replace("{building}", building)
        .replace("{floor}", floor_token(level, is_roof=is_roof))
        .replace("{unit}", suffix)
        .upper()
    )

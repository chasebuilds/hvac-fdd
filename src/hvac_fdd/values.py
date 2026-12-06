"""Number formatting: money in whole cents rounded half up once, and never a negative zero."""

from __future__ import annotations

import math


def round_half_up(x: float) -> int:
    """Round to the nearest integer, halves away from zero. Float noise below 1e-6 is cleared
    first so 2.675 dollars of energy is 268 cents on every platform."""
    x = round(x, 6)
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))


def to_cents(dollars: float) -> int:
    return round_half_up(dollars * 100)


def money(cents: int) -> str:
    """$1,234.56 from whole cents; a zero is never signed."""
    sign = "-" if cents < 0 else ""
    c = abs(cents)
    return f"{sign}${c // 100:,}.{c % 100:02d}"


def dollars(cents: int) -> float:
    return cents / 100


def plain(cents: int) -> str:
    """1234.56 for CSV."""
    sign = "-" if cents < 0 else ""
    c = abs(cents)
    return f"{sign}{c // 100}.{c % 100:02d}"


def num(x: float, digits: int = 1) -> str:
    """Fixed decimals with thousands commas; -0.0 prints as 0.0."""
    s = f"{x:,.{digits}f}"
    if s.startswith("-") and not any(ch in "123456789" for ch in s):
        s = s[1:]
    return s


def fixed(x: float, digits: int = 1) -> float:
    """A float rounded for JSON, with -0.0 turned into 0.0."""
    v = round(x, digits)
    return 0.0 if v == 0 else v


def pct(part: float, whole: float) -> float:
    return 0.0 if not whole else 100 * part / whole


def hours(intervals: int) -> float:
    """Hours from a count of 15-minute intervals."""
    return intervals / 4

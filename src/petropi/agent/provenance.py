"""Where a number came from: the checks that keep the agent from authoring numbers.

The calculation tools do not see the question, so on their own they cannot tell a value the user
stated from one the model made up. The agent does see the conversation, and these functions let it
check two things without a model:

- an input the model passes to a calculation is a number the user wrote, or the result of an
  earlier calculation (`is_stated`, `is_result`);
- a number in the model's prose is a number of the question or of a tool result, possibly rounded
  (`unsupported_numbers`).

The check is by value, not by meaning. It cannot tell that a number the user wrote for one quantity
was passed for another, and it does not read values written as words ("no skin", "zero").
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass

# A number as written: optional thousands separators, optional fraction, optional exponent. It must
# not continue an identifier or another number (the 3 of m3, the 2 of CO2, the 19 of 2.19).
_NUMBER = re.compile(r"""
    (?<![A-Za-z_\d.])
    (?P<mantissa> (?:\d{1,3}(?:,\d{3})+ | \d+) (?:\.\d+)? | \.\d+ )
    (?P<exponent> [eE][+-]?\d+ )?
    (?![\d])
""", re.X)
_LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:\d{1,2}[.)]|[-*•])[ \t]+")


@dataclass(frozen=True)
class Written:
    """A number as it stands in a text. `value` is its magnitude: signs are not compared."""

    text: str
    value: float
    decimals: int  # digits after the decimal point, with any exponent applied
    digits: int  # significant digits as written


def numbers_in(text: str) -> list[Written]:
    """Every number written in `text`, in order. List markers at the start of a line are skipped."""
    out = []
    for m in _NUMBER.finditer(_LIST_MARKER.sub("", text or "")):
        mantissa = m.group("mantissa").replace(",", "")
        exponent = int(m.group("exponent")[1:]) if m.group("exponent") else 0
        value = float(mantissa) * 10.0 ** exponent
        if not math.isfinite(value):
            continue
        whole, _, fraction = mantissa.partition(".")
        digits = len((whole + fraction).lstrip("0")) or 1
        out.append(Written(m.group(0), value, len(fraction) - exponent, digits))
    return out


def _same(a: float, b: float) -> bool:
    return math.isclose(abs(a), abs(b), rel_tol=1e-9, abs_tol=1e-300)


def is_stated(value: float, stated: Iterable[Written]) -> bool:
    """`value` is one of the numbers written in the conversation (same magnitude)."""
    return any(_same(value, w.value) for w in stated)


def is_result(value: float, results: Iterable[float]) -> bool:
    """`value` is an earlier calculation result, copied exactly (sign included)."""
    return any(math.isclose(value, r, rel_tol=1e-9, abs_tol=1e-300) for r in results)


def is_supported(number: Written, pool: Iterable[Written]) -> bool:
    """A number of the prose is a number of the pool, or a rounding of one. A rounding counts only
    when at least two significant digits are written: a lone digit has to match exactly."""
    half_unit = 0.5 * 10.0 ** (-number.decimals) * (1 + 1e-9)
    for p in pool:
        if _same(number.value, p.value):
            return True
        if number.digits >= 2 and abs(p.value - number.value) <= half_unit:
            return True
    return False


def unsupported_numbers(prose: str, pool: Iterable[Written]) -> list[str]:
    """The numbers written in `prose` that are neither in the pool nor a rounding of a pool number."""
    pool = list(pool)
    return [w.text for w in numbers_in(prose) if not is_supported(w, pool)]

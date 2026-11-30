"""Check that the English and Korean versions of a question carry the same numbers and units.

Each item is written in two languages from the same inputs (docs/ANALYSIS_PLAN.md, section 4.4).
A number that differs between the two versions would make the language comparison meaningless, so
the check is automatic: every number in the text, with the unit that follows it, must appear the
same number of times in both versions. Imports nothing from `petropi`.

  python scripts/language_parity.py benchmark/pilot_v0.jsonl
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

# A number, then optionally the token that follows it. "640에이커" and "640 acres" both parse.
_NUMBER_UNIT = re.compile(r"(?<![A-Za-z0-9.])(-?\d+(?:\.\d+)?)(%?)\s*([A-Za-zμ·/³가-힣]*)")
# Unit words differ by language; unit symbols (md, ft, psi, ...) do not.
_UNIT_WORDS = {
    "에이커": "acre", "acre": "acre", "acres": "acre", "acre-ft": "acre",
    "년": "year", "year": "year", "years": "year",
    "개월": "month", "month": "month", "months": "month",
}
_UNIT_SYMBOLS = {
    "md", "mD", "D", "cp", "cP", "Pa·s", "mPa·s", "ft", "m", "psi", "psia", "psig", "MPa", "bar",
    "STB/day", "STB/day/psi", "RB/STB", "bbl/day", "STB/d", "scf/STB", "°F", "°API",
}


def tokens(text: str) -> Counter:
    """Multiset of (number, unit) pairs in a question. A following word that is not a unit is dropped."""
    out: Counter = Counter()
    for number, percent, word in _NUMBER_UNIT.findall(text):
        word = word.rstrip(".,;:")
        unit = "%" if percent else _UNIT_WORDS.get(word, word if word in _UNIT_SYMBOLS else "")
        out[(float(number), unit)] += 1
    return out


def difference(question_en: str, question_ko: str) -> dict:
    """Empty when the two versions agree; otherwise what each has that the other lacks."""
    en, ko = tokens(question_en), tokens(question_ko)
    only_en, only_ko = en - ko, ko - en
    return {} if not (only_en or only_ko) else {
        "only_en": sorted(only_en.elements()), "only_ko": sorted(only_ko.elements())}


def main(path: str) -> int:
    bad = 0
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        diff = difference(item["question_en"], item["question_ko"])
        if diff:
            bad += 1
            print(item["qid"], diff)
    print(f"{path}: {bad} item(s) differ" if bad else f"{path}: numbers and units agree in both versions")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

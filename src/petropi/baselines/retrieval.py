"""Lexical retriever (BM25) over the formula cards, for arms B1-B3.

Two corpus views, so the effect of applicability text can be measured on its own:
- "formulas": each card with its Applicability row and Notes removed (formula, inputs, outputs)
- "cards":    full cards, including the applicability conditions as text (RAG-EQ style): the card's
              own applicability row and notes, and the list of conditions that arm P checks for that
              equation, rendered from the table the validator runs (petropi.physics.conditions)

BM25 instead of embeddings keeps the baseline dependency-free and deterministic; with six short
cards the retriever almost always returns the right one, so the arms differ in reasoning, not recall.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

CARDS_DIR = Path(__file__).resolve().parents[3] / "cards"
_TOK = re.compile(r"[a-z0-9]+|[가-힣]+")


def _tokens(text: str) -> list[str]:
    return _TOK.findall(text.lower())


def _strip_applicability(md: str) -> str:
    keep = []
    for line in md.splitlines():
        if line.startswith("| Applicability"):
            continue
        if line.startswith("**Notes.**") or line.startswith("**Status.**"):
            break
        keep.append(line)
    return "\n".join(keep).strip()


def load_corpus(view: str) -> list[tuple[str, str]]:
    docs = []
    for p in sorted(CARDS_DIR.glob("EQ_*.md")):
        text = p.read_text(encoding="utf-8")
        if view == "formulas":
            text = _strip_applicability(text)
        elif view == "cards":
            from petropi.physics.catalog import CATALOG  # loads the ontology: only this view needs it
            from petropi.physics.conditions import card_block
            text = f"{text.rstrip()}\n\n{card_block(CATALOG[p.stem])}"
        else:
            raise ValueError(view)
        docs.append((p.stem, text))
    return docs


class BM25:
    def __init__(self, docs: list[tuple[str, str]], k1: float = 1.5, b: float = 0.75):
        self.ids = [d for d, _ in docs]
        self.texts = [t for _, t in docs]
        self.toks = [_tokens(t) for t in self.texts]
        self.avg = sum(map(len, self.toks)) / len(self.toks)
        df = Counter(w for t in self.toks for w in set(t))
        n = len(self.toks)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}
        self.tf = [Counter(t) for t in self.toks]
        self.k1, self.b = k1, b

    def search(self, query: str, k: int = 3) -> list[tuple[str, str, float]]:
        q = _tokens(query)
        scores = []
        for i, tf in enumerate(self.tf):
            s = 0.0
            for w in q:
                if w in tf:
                    f = tf[w]
                    s += self.idf[w] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * len(self.toks[i]) / self.avg))
            scores.append((self.ids[i], self.texts[i], s))
        return sorted(scores, key=lambda x: -x[2])[:k]

"""
A small Okapi BM25 implementation (≈40 lines, no dependency).

Written by hand on purpose: it is short enough to explain line by line at the
defence, and it lets us build the keyword index over ONLY the chunks in force
on the requested date (so document frequencies are computed on the correct
version of the rulebook, not on a mix of eras).

score(q, d) = Σ_t  IDF(t) · tf(t,d)·(k1+1) / ( tf(t,d) + k1·(1 − b + b·|d|/avgdl) )
IDF(t)     = ln( 1 + (N − df(t) + 0.5) / (df(t) + 0.5) )
"""
from __future__ import annotations

import math
import re
from collections import Counter

# Keeps citations such as "1026.18" as ONE token so "§ 1026.18" matches exactly.
_TOKEN_RE = re.compile(r"\d+(?:\.\d+[a-z]?)+|[a-z0-9]+")
_STOP = frozenset(
    "a an and are as at be by for from has have if in into is it its of on or such that the their then there "
    "these this to was were will with which who whom shall may must any all not no".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOP]


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tfs = [Counter(d) for d in docs]
        self.lens = [len(d) for d in docs]
        self.n = len(docs)
        self.avgdl = (sum(self.lens) / self.n) if self.n else 0.0
        df: Counter[str] = Counter()
        for tf in self.tfs:
            df.update(tf.keys())
        self.idf = {t: math.log(1 + (self.n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query_tokens: list[str]) -> list[float]:
        out = [0.0] * self.n
        if not self.n:
            return out
        q = [t for t in set(query_tokens) if t in self.idf]
        for i, tf in enumerate(self.tfs):
            norm = self.k1 * (1 - self.b + self.b * self.lens[i] / (self.avgdl or 1))
            s = 0.0
            for t in q:
                f = tf.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + norm)
            out[i] = s
        return out

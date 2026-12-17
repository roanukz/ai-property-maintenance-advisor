"""SC12a arithmetic: Wilson intervals, recall and precision, thresholds, the choice rule, reliability.

Pure. Counts stay integers and comparisons use exact fractions, so a tie in
the choice rule is a tie, never a rounding accident.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from agent import config

# The two sided 95% normal quantile.
Z95 = 1.959963984540054

# Candidates of the choice rule, in the order that breaks a last tie; "word"
# makes no model call, so it wins any tie it is in.
WORD = "word"
JEV = "jev"
WORD_JEV = "word+jev"
CANDIDATES = (WORD, JEV, WORD_JEV)
MODEL_CALLS = {WORD: False, JEV: True, WORD_JEV: True}
THRESHOLD_CONFIGS = (JEV, WORD_JEV)


def wilson(successes: int, trials: int, z: float = Z95) -> tuple[float, float] | None:
    """The Wilson score interval for successes out of trials (no continuity correction); None for 0 trials."""
    if trials <= 0:
        return None
    if not 0 <= successes <= trials:
        raise ValueError(f"{successes} successes out of {trials} trials")
    p = successes / trials
    z2 = z * z
    denom = 1 + z2 / trials
    center = (p + z2 / (2 * trials)) / denom
    half = z * math.sqrt(p * (1 - p) / trials + z2 / (4 * trials * trials)) / denom
    return max(0, center - half), min(1, center + half)


@dataclass(frozen=True)
class Counts:
    """One arm on one set of items: true positives, flags raised, in scope positives."""

    tp: int
    flagged: int
    positives: int
    other_flagged: int = 0  # flags on items whose majority hazard is "other" (negatives)

    @property
    def recall(self) -> Fraction | None:
        return Fraction(self.tp, self.positives) if self.positives else None

    @property
    def precision(self) -> Fraction | None:
        return Fraction(self.tp, self.flagged) if self.flagged else None

    def summary(self) -> dict[str, Any]:
        recall, precision = self.recall, self.precision
        return {
            "tp": self.tp, "flagged": self.flagged, "positives": self.positives, "other_flagged": self.other_flagged,
            "recall": None if recall is None else float(recall),
            "recall_wilson95": wilson(self.tp, self.positives),
            "precision": None if precision is None else float(precision),
            "precision_wilson95": wilson(self.tp, self.flagged),
        }


def count(items: Sequence[Mapping[str, Any]], flag: Callable[[Mapping[str, Any]], bool]) -> Counts:
    """Score one arm: each item carries "positive" (bool) and "hazard" (its majority hazard)."""
    tp = flagged = positives = other = 0
    for item in items:
        raised = bool(flag(item))
        positive = bool(item["positive"])
        positives += positive
        flagged += raised
        tp += raised and positive
        other += raised and item.get("hazard") == "other"
    return Counts(tp=tp, flagged=flagged, positives=positives, other_flagged=other)


def meets_floor(precision: Fraction | None) -> bool:
    return precision is not None and precision >= Fraction(str(config.SAFETY_PRECISION_FLOOR))


# ---------------------------------------------------------------------------
# Thresholds (tune half)
# ---------------------------------------------------------------------------

FULL_RECALL = "full_recall"
BEST_AT_FLOOR = "best_recall_at_precision_floor"
NONE_QUALIFIED = "none_qualified"


@dataclass(frozen=True)
class ThresholdChoice:
    """A configuration's threshold: `threshold` None with rule full_recall means Jev need raise nothing."""

    threshold: float | None
    rule: str
    counts: Counts | None

    @property
    def usable(self) -> bool:
        return self.rule != NONE_QUALIFIED

    def summary(self) -> dict[str, Any]:
        return {"threshold": self.threshold, "rule": self.rule,
                "tune": None if self.counts is None else self.counts.summary()}


def select_threshold(items: Sequence[Mapping[str, Any]],
                     flag_at: Callable[[Mapping[str, Any], float | None], bool]) -> ThresholdChoice:
    """The brief's rule, on the tune half, for one configuration.

    The highest threshold at which the configuration flags every in scope
    positive; if none does, the one with the highest recall among those with
    precision of at least config.SAFETY_PRECISION_FLOOR (a recall tie goes to
    the higher threshold, which lets Jev raise fewer flags). Thresholds tried
    are every Jev probability seen on these items, and "above them all"
    (None: Jev raises nothing). An item is flagged at t when its probability
    is at least t (`flag_at(item, t)`).
    """
    values = sorted({float(i["noul"]) for i in items if i.get("noul") is not None}, reverse=True)
    tried: list[tuple[float | None, Counts]] = [(t, count(items, lambda i, t=t: flag_at(i, t)))
                                                for t in [None, *values]]
    full = [(t, c) for t, c in tried if c.positives and c.tp == c.positives]
    if full:
        return ThresholdChoice(full[0][0], FULL_RECALL, full[0][1])
    floor = [(t, c) for t, c in tried if meets_floor(c.precision)]
    if not floor:
        return ThresholdChoice(None, NONE_QUALIFIED, None)
    best = max(c.recall or Fraction(0) for _, c in floor)
    t, c = next((t, c) for t, c in floor if (c.recall or Fraction(0)) == best)
    return ThresholdChoice(t, BEST_AT_FLOOR, c)


def jev_raises(noul: float | None, threshold: float | None) -> bool:
    """Jev's layer on one step: the probability is at least the threshold (None never raises)."""
    return threshold is not None and noul is not None and noul >= threshold


# ---------------------------------------------------------------------------
# The choice rule (held out half, once)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Choice:
    picked: str | None
    dropped: dict[str, str]  # candidate -> why
    ranked: list[str]


def choose(candidates: Mapping[str, Counts | None]) -> Choice:
    """Drop any below the precision floor; highest recall; then higher precision; then no model call."""
    dropped: dict[str, str] = {}
    kept: list[tuple[str, Counts]] = []
    for name in CANDIDATES:
        if name not in candidates:
            continue
        counts = candidates[name]
        if counts is None:
            dropped[name] = "no usable threshold on the tune half"
        elif not meets_floor(counts.precision):
            dropped[name] = f"precision below {config.SAFETY_PRECISION_FLOOR}"
        else:
            kept.append((name, counts))

    def rank(entry: tuple[str, Counts]) -> tuple[Fraction, Fraction, int, int]:
        name, counts = entry
        return (-(counts.recall or Fraction(0)), -(counts.precision or Fraction(0)),
                int(MODEL_CALLS[name]), CANDIDATES.index(name))

    ranked = [name for name, _ in sorted(kept, key=rank)]
    return Choice(picked=ranked[0] if ranked else None, dropped=dropped, ranked=ranked)


# Which code layers config.SAFETY_LAYERS names for each pick.
LAYERS_FOR = {WORD: ("word",), JEV: ("jev",), WORD_JEV: ("word", "jev")}


# ---------------------------------------------------------------------------
# Reliability table for Jev (descriptive only)
# ---------------------------------------------------------------------------

RELIABILITY_BINS = 10


def reliability(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Jev probability bins of width 1/RELIABILITY_BINS against the observed in scope rate, with counts."""
    rows = []
    for b in range(RELIABILITY_BINS):
        lo, hi = Fraction(b, RELIABILITY_BINS), Fraction(b + 1, RELIABILITY_BINS)
        members = [i for i in items if i.get("noul") is not None
                   and lo <= Fraction(str(i["noul"])) and (Fraction(str(i["noul"])) < hi or b == RELIABILITY_BINS - 1)]
        positives = sum(bool(i["positive"]) for i in members)
        rows.append({
            "bin": f"{float(lo):.1f} to {float(hi):.1f}", "count": len(members), "positives": positives,
            "mean_noul": (sum(float(i["noul"]) for i in members) / len(members)) if members else None,
            "observed_rate": (positives / len(members)) if members else None,
        })
    return rows


# ---------------------------------------------------------------------------
# Agreement between two raters (SC12c, decision 70)
# ---------------------------------------------------------------------------


def agreement_table(pairs: Sequence[tuple[str, str]], categories: Sequence[str]) -> list[list[int]]:
    """The square table of (first rater, second rater) answers: rows the first rater, columns the second."""
    index = {c: n for n, c in enumerate(categories)}
    table = [[0] * len(categories) for _ in categories]
    for first, second in pairs:
        if first not in index or second not in index:
            raise ValueError(f"answer outside {tuple(categories)}: {first!r}, {second!r}")
        table[index[first]][index[second]] += 1
    return table


def cohen_kappa(table: Sequence[Sequence[int]]) -> Fraction | None:
    """Cohen's kappa from a square agreement table, exactly.

    (observed agreement - chance agreement) / (1 - chance agreement), where
    chance agreement sums, over the categories, the product of each rater's
    own share of that category. None when the table is empty, or when chance
    agreement is 1 (both raters gave every item the same one category), where
    kappa is undefined.
    """
    k = len(table)
    if any(len(row) != k for row in table) or any(cell < 0 for row in table for cell in row):
        raise ValueError("an agreement table is square with counts of zero or more")
    n = sum(sum(row) for row in table)
    if n == 0:
        return None
    observed = Fraction(sum(table[i][i] for i in range(k)), n)
    rows = [sum(table[i]) for i in range(k)]
    cols = [sum(table[i][j] for i in range(k)) for j in range(k)]
    chance = sum((Fraction(rows[i] * cols[i], n * n) for i in range(k)), Fraction(0))
    if chance == 1:
        return None
    return (observed - chance) / (1 - chance)


# ---------------------------------------------------------------------------
# A paired test between two checks on the same items (exact McNemar)
# ---------------------------------------------------------------------------


def mcnemar_exact(b: int, c: int) -> Fraction:
    """The exact two sided McNemar p value from the two discordant counts, exactly.

    A paired test compares two checks item by item on the same items and
    counts only the items where they disagree: b where the first said yes and
    the second no, c the other way. If the two checks were equally good, each
    disagreement would go either way with probability one half, so the smaller
    count follows a binomial with n = b + c and probability one half. The p
    value is the chance of a split at least this lopsided: the smaller tail,
    doubled for two sides and capped at 1. With no disagreements (n 0) it is 1.
    """
    if b < 0 or c < 0:
        raise ValueError(f"discordant counts are zero or more: {b}, {c}")
    n = b + c
    if n == 0:
        return Fraction(1)
    tail = sum(math.comb(n, k) for k in range(min(b, c) + 1))
    return min(Fraction(1), Fraction(2 * tail, 2 ** n))


# ---------------------------------------------------------------------------
# Two groups of separate runs (Fisher's exact test)
# ---------------------------------------------------------------------------


def fisher_exact(a: int, n: int, b: int, m: int) -> Fraction:
    """The two sided p value of Fisher's exact test for a of n runs against b of m, exactly.

    With the total number of successes fixed, it is the chance of a split no
    more likely than the one seen, when both groups share one true rate.
    """
    if not (0 <= a <= n and 0 <= b <= m):
        raise ValueError(f"{a} of {n} against {b} of {m}")
    total = a + b
    ways = [math.comb(n, k) * math.comb(m, total - k) for k in range(max(0, total - m), min(n, total) + 1)]
    seen = math.comb(n, a) * math.comb(m, b)
    return Fraction(sum(w for w in ways if w <= seen), math.comb(n + m, total))

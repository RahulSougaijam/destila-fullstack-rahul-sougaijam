"""Kaplan-Meier survival curves and "given it has not happened yet" sampling.

Why survival and not a plain average: at any as-of date many POs are still open. Ignoring them
(only averaging finished deliveries) makes suppliers look faster than they are. Kaplan-Meier
counts an open PO as "took at least this long", which is exactly what we know.

Conditioning on age answers "a PO already 20 days old: close, or stuck?": we only look at
history for POs that were still open at 20 days, and ask how much longer they took.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import HORIZON_DAYS, INF_DAY, MIN_AT_RISK, MIN_EVENTS


@dataclass
class KM:
    S: np.ndarray            # S[t] = P(duration > t), t = 0..H
    durations: np.ndarray
    events: np.ndarray       # True = completed, False = still open (censored)

    @property
    def n(self) -> int:
        return len(self.durations)

    def at_risk(self, age: int) -> int:
        return int((self.durations >= age).sum())

    def events_from(self, age: int) -> int:
        return int(((self.durations >= age) & self.events).sum())

    def usable_at(self, age: int) -> bool:
        return self.at_risk(age) >= MIN_AT_RISK and self.events_from(age) >= MIN_EVENTS

    def median(self) -> float:
        idx = np.where(self.S <= 0.5)[0]
        return float(idx[0]) if len(idx) else float("inf")

    def p_done_within(self, age: int, extra_days: int) -> float:
        """P(completes within `extra_days` more days | still open at `age`)."""
        prev = 1.0 if age == 0 else self.S[min(age - 1, len(self.S) - 1)]
        if prev <= 0:
            return float("nan")
        t = min(age + extra_days, len(self.S) - 1)
        return float(1 - self.S[t] / prev)


def km_fit(durations, events, horizon: int = HORIZON_DAYS) -> KM:
    d = np.clip(np.asarray(durations, dtype=int), 0, horizon)
    e = np.asarray(events, dtype=bool)
    tot = np.bincount(d, minlength=horizon + 1)[: horizon + 1]
    ev = np.bincount(d[e], minlength=horizon + 1)[: horizon + 1] if e.any() else np.zeros(horizon + 1)
    at_risk = tot[::-1].cumsum()[::-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.where(at_risk > 0, ev / np.maximum(at_risk, 1), 0.0)
    S = np.cumprod(1.0 - h)
    return KM(S=S, durations=d, events=e)


def conditional_pmf(km: KM, age: int):
    """Distribution of total duration given duration >= age. Returns (values, probs) or None.

    The last value is INF_DAY: probability mass beyond anything ever observed (stuck/never)."""
    H = len(km.S) - 1
    age = max(0, min(age, H))
    Sfull = np.concatenate([[1.0], km.S])            # Sfull[t] = P(T > t-1) = P(T >= t)
    prev = Sfull[age]
    if prev <= 1e-12:
        return None
    pmf = Sfull[age:H + 1] - Sfull[age + 1:H + 2]     # P(T = t), t = age..H
    tail = km.S[H]
    vals = np.concatenate([np.arange(age, H + 1), [INF_DAY]])
    probs = np.concatenate([pmf, [tail]]) / prev
    probs = np.clip(probs, 0, None)
    probs = probs / probs.sum()
    return vals, probs


def sample_conditional(km: KM, age: int, n: int, rng: np.random.Generator):
    pv = conditional_pmf(km, age)
    if pv is None:
        return None
    vals, probs = pv
    return rng.choice(vals, size=n, p=probs)


def pick_model(chain: list, age: int):
    """chain = [(level_name, KM), ...] most specific first. Returns (level_name, KM) of the first
    model with enough history at this age, else (None, None)."""
    for level, km in chain:
        if km is not None and km.usable_at(age):
            return level, km
    return None, None

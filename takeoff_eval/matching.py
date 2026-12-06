"""Field comparison rules and the association of predicted rows with reference rows.

Association is one optimal one-to-one matching per run. A predicted unit and a reference unit can be
paired when the prediction lies near the reference's plan anchor; among plausible pairings the
matching prefers the ones whose mark, width and room agree. Field correctness is judged afterwards,
on the matched pairs, so a unit that is found but mis-sized still counts as found.
"""
from __future__ import annotations

import math
import re
from typing import Iterable, Sequence

from .assignment import match_with_unmatched_cost
from .config import EvalConfig
from .data import Row

_MARK_SEPARATORS = re.compile(r"[\s\-_.]+")
_ROOM_PUNCTUATION = re.compile(r"[^0-9a-z]+")

# Category vocabularies, in the order they are reported.
MARK_CATEGORIES = ("ok", "wrong", "omitted", "invented")
ROOM_CATEGORIES = ("ok", "wrong", "omitted", "invented")
WIDTH_CATEGORIES = ("exact", "close", "assembly", "wrong", "omitted", "invented", "invalid")
WIDTH_OK = frozenset({"exact", "close"})


def normalize_mark(value: str | None) -> str | None:
    """Marks are compared case-insensitively, ignoring spaces, hyphens, underscores and dots."""
    if value is None:
        return None
    text = _MARK_SEPARATORS.sub("", str(value)).upper()
    return text or None


def normalize_room(value: str | None) -> str | None:
    """Room labels are compared case-insensitively with punctuation reduced to single spaces."""
    if value is None:
        return None
    text = _ROOM_PUNCTUATION.sub(" ", str(value).lower()).strip()
    return text or None


def _compare_labels(pred: str | None, ref: str | None) -> str:
    if ref is None:
        return "ok" if pred is None else "invented"
    if pred is None:
        return "omitted"
    return "ok" if pred == ref else "wrong"


def compare_mark(pred: str | None, ref: str | None) -> str:
    """'ok', 'wrong', 'omitted' (no mark predicted) or 'invented' (mark where none is printed)."""
    return _compare_labels(normalize_mark(pred), normalize_mark(ref))


def compare_room(pred: str | None, ref: str | None) -> str:
    return _compare_labels(normalize_room(pred), normalize_room(ref))


def width_tolerance(ref: float, cfg: EvalConfig) -> float:
    return max(cfg.width_abs_tol_in, cfg.width_rel_tol * abs(ref))


def compare_width(pred: float | None, ref: float | None, cfg: EvalConfig,
                  assembly_widths: Iterable[float] = (), pred_invalid: bool = False) -> str:
    """Categorize a predicted unit width against the reference unit width.

    'exact'    within 1/8 in (or both unknown);
    'close'    within max(1 in, 2%): right product size, fraction rounded or approximate;
    'assembly' the overall width of a joined assembly (k x unit width, or a known assembly total)
               reported as the width of one of its units;
    'wrong'    any other value; 'omitted' / 'invented' / 'invalid' for null or unreadable values.
    """
    if ref is None:
        if pred is None and not pred_invalid:
            return "exact"
        return "invalid" if pred_invalid else "invented"
    if pred is None:
        return "invalid" if pred_invalid else "omitted"
    diff = abs(pred - ref)
    if diff <= cfg.width_exact_tol_in:
        return "exact"
    if diff <= width_tolerance(ref, cfg):
        return "close"
    candidates = [k * ref for k in range(2, cfg.max_assembly_multiple + 1)]
    candidates.extend(w for w in assembly_widths if w is not None and w > ref)
    if any(abs(pred - w) <= width_tolerance(w, cfg) for w in candidates):
        return "assembly"
    return "wrong"


def attribute_disagreements(pred: Row, ref: Row, cfg: EvalConfig) -> int:
    """Number of disagreeing fields among mark, width and room (used only to break near-ties)."""
    mark = compare_mark(pred.mark, ref.mark) != "ok"
    width = compare_width(pred.width_in, ref.width_in, cfg, pred_invalid=pred.width_invalid) not in WIDTH_OK
    room = compare_room(pred.room, ref.room) != "ok"
    return int(mark) + int(width) + int(room)


def distance(a: Row, b: Row) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def pair_cost(pred: Row, ref: Row, radius: float, cfg: EvalConfig) -> float | None:
    """distance / radius + attr_penalty per disagreeing field; None outside the location gate."""
    d = distance(pred, ref)
    if d > radius:
        return None
    cost = d / radius + cfg.attr_penalty * attribute_disagreements(pred, ref, cfg)
    if cfg.attr_penalty > 0 and compare_width(pred.width_in, ref.width_in, cfg, pred_invalid=pred.width_invalid) == "close":
        # A tiny cost on every close (not exact) width: it only decides between otherwise equal pairings,
        # in practice units sharing an anchor, in favor of the exact width.
        cost += 0.01 * cfg.attr_penalty
    return cost


def associate(preds: Sequence[Row], refs: Sequence[Row], radius: float, cfg: EvalConfig
              ) -> list[tuple[int, int]]:
    """Optimal one-to-one (prediction index, reference index) pairs for one run.

    Minimizes the total pair cost plus `unmatched_cost` for each unmatched prediction or reference,
    so a pair is accepted only when its cost is below 2 x unmatched_cost (1.0 by default).
    """
    costs = [[pair_cost(p, r, radius, cfg) for r in refs] for p in preds]
    return match_with_unmatched_cost(costs, cfg.unmatched_cost)

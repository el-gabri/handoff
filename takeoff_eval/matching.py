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


def field_errors(pred: Row, ref: Row, cfg: EvalConfig) -> dict[str, bool]:
    """Which of mark, width and room disagree between a predicted and a reference row."""
    return {
        "mark": compare_mark(pred.mark, ref.mark) != "ok",
        "width": compare_width(pred.width_in, ref.width_in, cfg, pred_invalid=pred.width_invalid) not in WIDTH_OK,
        "room": compare_room(pred.room, ref.room) != "ok",
    }


def distance(a: Row, b: Row) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


# Tie-breaks, as fractions of attr_penalty. They only decide between otherwise equal pairings, in practice
# units sharing an anchor, and each is far below the one before it.
_CLOSE_WIDTH_TIEBREAK = 0.01    # prefer the exact width to a close (rounded) one
_IMPERFECT_ROW_TIEBREAK = 1e-4  # then prefer the pairing that keeps more fully correct rows


def pair_cost(pred: Row, ref: Row, radius: float, cfg: EvalConfig) -> float | None:
    """distance / radius + attr_penalty per disagreeing field; None outside the location gate."""
    d = distance(pred, ref)
    if d > radius:
        return None
    errors = field_errors(pred, ref, cfg)
    cost = d / radius + cfg.attr_penalty * sum(errors.values())
    if cfg.attr_penalty > 0 and compare_width(pred.width_in, ref.width_in, cfg, pred_invalid=pred.width_invalid) == "close":
        cost += _CLOSE_WIDTH_TIEBREAK * cfg.attr_penalty
    if cfg.attr_penalty > 0 and any(errors[f] for f in cfg.strict_fields):
        # Two wrong fields on one row and none on the other cost the same as one wrong field on each;
        # the first pairing keeps a fully correct row, so it is the one to report.
        cost += _IMPERFECT_ROW_TIEBREAK * cfg.attr_penalty
    return cost


def _canonical_key(row: Row) -> tuple:
    """Sort key over everything a row says, leaving out only its place in the file (a missing value sorts as empty)."""
    return (row.x, row.y, row.kind, row.mark or "", row.width_in or 0.0, row.width_invalid, row.room or "")


def associate(preds: Sequence[Row], refs: Sequence[Row], radius: float, cfg: EvalConfig
              ) -> list[tuple[int, int]]:
    """Optimal one-to-one (prediction index, reference index) pairs for one run.

    Minimizes the total pair cost plus `unmatched_cost` for each unmatched prediction or reference,
    so a pair is accepted only when its cost is below 2 x unmatched_cost (1.0 by default).

    Rows are solved in a canonical order, so pairings that still cost the same after the tie-breaks
    resolve the same way whatever order the rows arrive in. With `attr_penalty` 0 the association is by
    distance alone: units sharing an anchor are then interchangeable and are paired in input order,
    since ordering them by what they say would bring the attributes back in.
    """
    if cfg.attr_penalty > 0:
        pred_order = sorted(range(len(preds)), key=lambda i: _canonical_key(preds[i]))
        ref_order = sorted(range(len(refs)), key=lambda j: _canonical_key(refs[j]))
    else:
        pred_order, ref_order = list(range(len(preds))), list(range(len(refs)))
    costs = [[pair_cost(preds[i], refs[j], radius, cfg) for j in ref_order] for i in pred_order]
    pairs = match_with_unmatched_cost(costs, cfg.unmatched_cost)
    return sorted((pred_order[a], ref_order[b]) for a, b in pairs)

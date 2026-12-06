"""Every scoring parameter lives here, so a comparison can be reproduced from `config.json` alone."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class EvalConfig:
    # --- Association (which prediction is which reference unit) -----------------------------
    # Radius of the location gate as a fraction of the plan's diagonal. Plans are rasterized at
    # different resolutions and drawing scales (1274x2181 to 5275x3460 px), so a fixed pixel radius
    # would mean different physical distances. 2% is 51-128 px here: about one window width,
    # below the usual spacing between separate openings.
    gate_frac: float = 0.02
    # Cost added per disagreeing field (mark, width, room) when choosing between candidate pairs.
    # It only decides near-ties in distance, such as several units sharing one opening anchor.
    attr_penalty: float = 0.1
    # Cost of leaving one row unmatched. A pair is matched only if its cost (distance / radius +
    # penalties) is below two unmatched rows, i.e. below 1.0: being matched must be cheaper than
    # declaring one false positive and one miss.
    unmatched_cost: float = 0.5
    # Unmatched rows within this many radii of an unmatched counterpart are called "mislocated".
    near_radius_mult: float = 3.0
    # Rows of other kinds (doors) are declared out of scope by the system and are not scored.
    window_kinds: tuple[str, ...] = ("window",)

    # --- Field comparison ------------------------------------------------------------------
    width_abs_tol_in: float = 1.0      # width counts as correct within max(1 in, 2% of reference)
    width_rel_tol: float = 0.02
    width_exact_tol_in: float = 0.125  # "exact" width: scheduled fractions retained (1/8 in)
    max_assembly_multiple: int = 8     # k x unit width (k = 2..8) is flagged as an assembly width
    # Fields that must be correct for a matched unit to count as a fully correct takeoff row.
    strict_fields: tuple[str, ...] = ("mark", "width", "room")

    # --- Reporting -------------------------------------------------------------------------
    # Placement within this fraction of the diagonal (25 px on a 5000 px plan) counts as "tight".
    tight_frac: float = 0.005
    # A run whose strict F1 falls below this is counted as a poor run (tail risk).
    poor_run_f1: float = 0.8
    expected_runs: tuple[int, ...] = (1, 2)
    bootstrap_samples: int = 5000
    bootstrap_seed: int = 20261204
    # Gate fractions for the sensitivity sweep.
    gate_sweep: tuple[float, ...] = field(default=(0.0025, 0.005, 0.01, 0.015, 0.02, 0.03, 0.05))

    def to_dict(self) -> dict:
        return asdict(self)

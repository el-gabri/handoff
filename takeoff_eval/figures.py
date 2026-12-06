"""Static report figures: association outcomes drawn on crops of the floor plans.

Optional: needs Pillow (`uv sync --extra figures`). The evaluator itself does not.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .data import Issue
from .matching import WIDTH_OK
from .scoring import RunScore

GREEN, BLUE, PURPLE, RED, ORANGE, GREY = "#1a7f37", "#1f6feb", "#8957e5", "#d1242f", "#e16f24", "#6e7781"


@dataclass(frozen=True)
class FigureSpec:
    name: str
    model: str
    case: str
    run_id: int
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 in plan pixels
    title: str
    width: int = 1100
    labels: bool = True


# Curated after inspecting the results (see REPORT.md, "Successes and failures on the drawings").
FIGURE_SPECS: tuple[FigureSpec, ...] = (
    FigureSpec("fig1_success_system4", "4", "example_01", 1, (380, 60, 1900, 830),
               "System 4, example_01, run 1: every unit found with mark, width and room right"),
    FigureSpec("fig2_type_list_system2", "2", "example_01", 1, (0, 0, 4179, 3446),
               "System 2, example_01, run 1: one row per window type (12 rows for 31 units)", width=1400),
    FigureSpec("fig3_assembly_width_system7", "7", "example_05", 1, (1800, 1650, 2800, 2480),
               "System 7, example_05, run 1: units found, but several given their assembly's overall width"),
    FigureSpec("fig4_duplicates_system5", "5", "example_03", 1, (300, 400, 1750, 1350),
               "System 5, example_03, run 1: duplicate rows, invented marks, room and width errors"),
    FigureSpec("fig5_door_tags_system5", "5", "example_08", 2, (2550, 850, 3250, 1650),
               "System 5, example_08, run 2: door tags SD2 and D6 taken for windows", width=700),
    FigureSpec("fig6_missed_units_system2", "2", "example_06", 1, (2200, 520, 3700, 1200),
               "System 2, example_06, run 1: 15 of 35 units missed, most of them in this living-room bay"),
    FigureSpec("fig7_transoms_system4", "4", "example_08", 2, (1120, 2200, 2280, 2420),
               "System 4, example_08, run 2: transoms stacked over the W5 bank missed", width=1400),
    FigureSpec("fig8_storefront_system4", "4", "example_10", 1, (430, 1780, 830, 2060),
               "System 4, example_10, run 1: sidelights of the angled entry missed", width=800),
)


@lru_cache(maxsize=4)
def _plan(path: str) -> Image.Image:
    return Image.open(path).convert("RGB")


@lru_cache(maxsize=8)
def _font(size: int) -> ImageFont.ImageFont:
    for name in ("arial.ttf", "DejaVuSans.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _w(v) -> str:
    return "null" if v is None else f"{v:g}"


def _label(draw: ImageDraw.ImageDraw, xy, text: str, color: str, size: int = 15) -> None:
    font = _font(size)
    x, y = xy
    l, t, r, b = draw.textbbox((x, y), text, font=font)
    overflow = r + 3 - draw.im.size[0]  # keep labels near the right edge inside the image
    if overflow > 0:
        x -= overflow
        l, t, r, b = draw.textbbox((x, y), text, font=font)
    draw.rectangle((l - 2, t - 1, r + 2, b + 1), fill=(255, 255, 255))
    draw.text((x, y), text, fill=color, font=font)


def merge_labels(items, radius: float) -> list[tuple]:
    """Collapse identical labels (same text and colour) that chain within `radius` px into one "text ×n" label.

    Dense window banks put several identical labels on top of each other; one label with a count stays legible.
    `items` are (x, y, text, colour); the merged label keeps the position of the first item of its chain.
    """
    chains: list[list] = []  # x, y, text, colour, last x, last y, count
    for x, y, text, color in items:
        for c in chains:
            if c[2] == text and c[3] == color and math.hypot(x - c[4], y - c[5]) <= radius:
                c[4], c[5], c[6] = x, y, c[6] + 1
                break
        else:
            chains.append([x, y, text, color, x, y, 1])
    return [(c[0], c[1], c[2] if c[6] == 1 else f"{c[2]} ×{c[6]}", c[3]) for c in chains]


def render(score: RunScore, plan_path: Path, box, out_path: Path, title: str, width: int = 1100,
           labels: bool = True, other_rows=()) -> Path:
    """Draw one run's references, matches, false positives and misses inside `box` of the plan."""
    img = _plan(str(plan_path))
    x0, y0, x1, y1 = (max(0, box[0]), max(0, box[1]), min(img.width, box[2]), min(img.height, box[3]))
    k = width / (x1 - x0)
    crop = img.crop((int(x0), int(y0), int(x1), int(y1))).resize((width, int((y1 - y0) * k)), Image.LANCZOS)
    head, foot = 34, 30
    canvas = Image.new("RGB", (crop.width, crop.height + head + foot), "white")
    canvas.paste(crop, (0, head))
    d = ImageDraw.Draw(canvas)

    def P(x, y):
        return (x - x0) * k, (y - y0) * k + head

    def inside(x, y):
        return x0 <= x <= x1 and y0 <= y <= y1

    r = 9
    pending: list[tuple] = []  # labels are drawn last, after merging, so markers never hide text
    anchors: dict[tuple[float, float], int] = {}
    refs = [m.ref for m in score.matches] + [u.row for u in score.false_negatives]
    for ref in refs:
        anchors[(ref.x, ref.y)] = anchors.get((ref.x, ref.y), 0) + 1
    for (ax, ay), n in anchors.items():
        if inside(ax, ay):
            cx, cy = P(ax, ay)
            d.ellipse((cx - r * 1.7, cy - r * 1.7, cx + r * 1.7, cy + r * 1.7), outline=GREEN, width=3)
            if n > 1:
                _label(d, (cx + r * 1.9, cy - r * 2.6), f"x{n}", GREEN, 14)
    for o in other_rows:
        if inside(o.x, o.y):
            cx, cy = P(o.x, o.y)
            d.rectangle((cx - r, cy - r, cx + r, cy + r), fill=GREY)
            if labels:
                pending.append((cx + r + 3, cy - 8, f"{o.kind} {o.mark or ''}".strip(), GREY))
    for i, m in enumerate(score.matches):
        if not inside(m.pred.x, m.pred.y):
            continue
        color = BLUE if m.strict else PURPLE
        (px, py), (rx, ry) = P(m.pred.x, m.pred.y), P(m.ref.x, m.ref.y)
        d.line((px, py, rx, ry), fill=color, width=2)
        d.ellipse((px - r * 0.75, py - r * 0.75, px + r * 0.75, py + r * 0.75), fill=color)
        if labels and not m.strict:
            parts = []
            if m.width not in WIDTH_OK:
                parts.append(f"w {_w(m.pred.width_in)} (ref {_w(m.ref.width_in)})")
            if m.mark != "ok":
                parts.append(f"mark {m.pred.mark} (ref {m.ref.mark})")
            if m.room != "ok":
                parts.append(f"room {m.pred.room} (ref {m.ref.room})")
            pending.append((px + r + 2, py + 4 + 16 * (i % 2), "; ".join(parts), PURPLE))
    for u in score.false_positives:
        if inside(u.row.x, u.row.y):
            cx, cy = P(u.row.x, u.row.y)
            d.line((cx - r, cy - r, cx + r, cy + r), fill=RED, width=4)
            d.line((cx - r, cy + r, cx + r, cy - r), fill=RED, width=4)
            if labels:
                pending.append((cx + r + 3, cy - 8, f"{u.reason}: {u.row.mark or '-'} w{_w(u.row.width_in)}", RED))
    for u in score.false_negatives:
        if inside(u.row.x, u.row.y):
            cx, cy = P(u.row.x, u.row.y)
            rr = r * 2.4
            for a in range(0, 360, 40):
                d.arc((cx - rr, cy - rr, cx + rr, cy + rr), a, a + 24, fill=ORANGE, width=4)
            if labels:
                pending.append((cx - rr, cy + rr + 2, f"missed {u.row.mark or ''} w{_w(u.row.width_in)}".strip(),
                               ORANGE))
    for x, y, text, color in merge_labels(pending, radius=90):
        _label(d, (x, y), text, color, 13)

    d.text((8, 8), title, fill="black", font=_font(17))
    legend = [(GREEN, "reference anchor (xN = units sharing it)"), (BLUE, "correct row"),
              (PURPLE, "found, field error"), (RED, "false positive"), (ORANGE, "missed unit")]
    x = 8
    for color, text in legend:
        d.ellipse((x, canvas.height - 21, x + 12, canvas.height - 9), fill=color)
        d.text((x + 16, canvas.height - 24), text, fill="black", font=_font(13))
        x += 20 + int(d.textlength(text, font=_font(13))) + 14
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, optimize=True)
    return out_path


def render_figures(ev, out_dir: Path, specs=FIGURE_SPECS) -> list[Path]:
    """Render the curated figures and return the files written.

    The curated list names the four supplied systems. A figure whose system, plan or run is not part of
    this evaluation is skipped and recorded as a warning in `ev.issues`.
    """
    paths = []
    kinds = {k.lower() for k in ev.config.window_kinds}
    for spec in specs:
        score = ev.score(spec.model, spec.case, spec.run_id)
        if score is None:
            issue = Issue("warning", "figures", f"figure {spec.name} skipped: no scored output of system "
                          f"{spec.model} for {spec.case} run {spec.run_id}", spec.model, spec.case, spec.run_id)
            if issue not in ev.issues:  # the outputs may be written more than once from one evaluation
                ev.issues.append(issue)
            continue
        others = [r for r in ev.models[spec.model].runs[(spec.case, spec.run_id)].rows if r.kind not in kinds]
        plan = ev.data_root / ev.cases[spec.case].plan_path
        paths.append(render(score, plan, spec.box, Path(out_dir) / f"{spec.name}.png", spec.title, spec.width,
                            spec.labels, others))
    return paths

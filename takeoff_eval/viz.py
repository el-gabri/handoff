"""Interactive HTML viewer: every run's association drawn on its full floor plan.

Plan images are linked by relative path (nothing is copied or embedded), so open the viewer from
inside the repository; when no relative path exists (Windows, output on another drive) they are linked
by absolute file URI, which loads only when the viewer is opened from disk. Standard library only.
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path

from .scoring import RunScore


def _r(v: float | None, nd: int = 1):
    return None if v is None else round(v, nd)


def _run_payload(s: RunScore) -> dict:
    return {
        "m": {"strict_f1": _r(s.strict_f1, 3), "f1": _r(s.f1, 3), "precision": _r(s.precision, 3),
              "recall": _r(s.recall, 3), "tp": s.tp, "fp": s.fp, "fn": s.fn, "strict_tp": s.strict_tp,
              "n_pred": s.n_pred, "n_ref": s.n_ref, "nonwindow": s.n_nonwindow, "invalid": s.n_invalid,
              "time": _r(s.time_sec), "cost": _r(s.cost_usd, 4), "status": s.status, "radius": _r(s.radius)},
        "tp": [[_r(m.pred.x), _r(m.pred.y), _r(m.ref.x), _r(m.ref.y), m.pred.mark, m.pred.width_in, m.pred.room,
                m.ref.mark, m.ref.width_in, m.ref.room, m.mark, m.width, m.room, _r(m.distance), m.strict]
               for m in s.matches],
        "fp": [[_r(u.row.x), _r(u.row.y), u.row.mark, u.row.width_in, u.row.room, u.reason, u.detail]
               for u in s.false_positives],
        "fn": [[_r(u.row.x), _r(u.row.y), u.row.mark, u.row.width_in, u.row.room, u.reason, u.detail]
               for u in s.false_negatives],
    }


def _plan_href(plan: Path, out_dir: Path) -> str:
    try:
        return os.path.relpath(plan, out_dir).replace("\\", "/")
    except ValueError:  # Windows: plan and output folder on different drives
        return Path(plan).resolve().as_uri()


def build_payload(ev, out_dir: Path) -> dict:
    cases = {}
    for name, c in ev.cases.items():
        plan = _plan_href(ev.data_root / c.plan_path, out_dir)
        cases[name] = {"plan": plan, "w": c.plan_size[0], "h": c.plan_size[1], "request": c.request,
                       "refs": [[r.x, r.y, r.mark, r.width_in, r.room] for r in c.rows]}
    runs, other = {}, {}
    for s in ev.scores:
        key = f"{s.model}|{s.case}|{s.run_id}"
        runs[key] = _run_payload(s)
        rows = ev.models[s.model].runs[(s.case, s.run_id)].rows
        kinds = {k.lower() for k in ev.config.window_kinds}
        runs[key]["other"] = [[r.x, r.y, r.kind, r.mark, r.width_in, r.room] for r in rows if r.kind not in kinds]
    heat = {m: {c: _r(ev.summaries[m].by_case[c]["strict_f1"], 3) for c in ev.case_names} for m in ev.summaries}
    return {"models": ev.ranked_models(), "cases": cases, "runs": runs, "heat": heat}


_TEMPLATE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Window takeoff evaluation viewer</title>
<style>
:root{--ok:#1f6feb;--fieldbad:#8957e5;--fp:#d1242f;--fn:#e16f24;--ref:#1a7f37;--other:#6e7781}
body{font:14px system-ui,sans-serif;margin:0;color:#1f2328;background:#f6f8fa}
header{padding:10px 16px;background:#fff;border-bottom:1px solid #d0d7de;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
header h1{font-size:16px;margin:0 12px 0 0}
select,button{font:inherit;padding:2px 6px}
main{display:grid;grid-template-columns:minmax(0,1fr) 430px;gap:12px;padding:12px}
#plan{background:#fff;border:1px solid #d0d7de;height:calc(100vh - 140px);width:100%;cursor:grab;user-select:none}
#side{overflow:auto;height:calc(100vh - 140px)}
.card{background:#fff;border:1px solid #d0d7de;border-radius:6px;padding:10px;margin-bottom:10px}
table{border-collapse:collapse;width:100%;font-size:12px}td,th{border-bottom:1px solid #eaeef2;padding:3px 4px;text-align:left;vertical-align:top}
tr.item:hover{background:#ddf4ff;cursor:pointer}
.legend span{display:inline-block;margin-right:10px}.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:4px;vertical-align:middle}
#heat td{text-align:center;cursor:pointer;color:#000}#heat td.sel{outline:2px solid #000}
.muted{color:#656d76}.req{font-size:12px;color:#656d76;max-height:90px;overflow:auto}
</style></head><body>
<header><h1>Window takeoff evaluation</h1>
<label>System <select id="model"></select></label><label>Plan <select id="case"></select></label>
<label>Run <select id="run"><option>1</option><option>2</option></select></label>
<label><input type="checkbox" id="onlyErr"> errors only</label>
<button id="reset">Reset view</button>
<span class="legend"><span><i class="dot" style="border:2px solid var(--ref)"></i>reference anchor</span>
<span><i class="dot" style="background:var(--ok)"></i>correct row</span><span><i class="dot" style="background:var(--fieldbad)"></i>found, field error</span>
<span><i class="dot" style="background:var(--fp)"></i>false positive (x)</span><span><i class="dot" style="border:2px dashed var(--fn)"></i>missed unit</span>
<span><i class="dot" style="background:var(--other)"></i>door / other kind</span></span></header>
<main><svg id="plan" xmlns="http://www.w3.org/2000/svg"></svg>
<div id="side"><div class="card"><b>Strict F1 by plan</b> (mean of two runs; click a cell)<table id="heat"></table></div>
<div class="card" id="metrics"></div><div class="card"><table id="rows"></table></div></div></main>
<script>
const DATA = __DATA__;
const $ = id => document.getElementById(id), NS = "http://www.w3.org/2000/svg";
const esc = s => String(s ?? "null").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const svg = $("plan"); let view = null, full = null;
DATA.models.forEach(m => $("model").add(new Option("system " + m, m)));
Object.keys(DATA.cases).sort().forEach(c => $("case").add(new Option(c, c)));
function color(v){ if(v==null) return "#eee"; const h = Math.max(0, Math.min(1, v)) * 120; return `hsl(${h},70%,72%)`; }
function heat(){
  const cases = Object.keys(DATA.cases).sort();
  let h = "<tr><th></th>" + cases.map(c => `<th>${c.slice(-2)}</th>`).join("") + "</tr>";
  for (const m of DATA.models) h += `<tr><th>${esc(m)}</th>` + cases.map(c => { const v = DATA.heat[m][c];
    const sel = (m == $("model").value && c == $("case").value) ? "sel" : "";
    return `<td class="${sel}" style="background:${color(v)}" data-m="${esc(m)}" data-c="${c}">${v==null?"":v.toFixed(2)}</td>`; }).join("") + "</tr>";
  $("heat").innerHTML = h;
  $("heat").querySelectorAll("td[data-m]").forEach(td => td.onclick = () => { $("model").value = td.dataset.m; $("case").value = td.dataset.c; draw(true); });
}
function el(tag, attrs, parent){ const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); (parent||svg).appendChild(e); return e; }
function setView(v){ view = v; svg.setAttribute("viewBox", v.join(" ")); }
function tip(e, text){ const t = document.createElementNS(NS, "title"); t.textContent = text; e.appendChild(t); }
function fields(mark, w, room){ return `mark=${mark ?? "null"} width=${w ?? "null"} room=${room ?? "null"}`; }
function draw(resetView){
  const c = DATA.cases[$("case").value], key = `${$("model").value}|${$("case").value}|${$("run").value}`, run = DATA.runs[key];
  svg.innerHTML = ""; full = [0, 0, c.w, c.h]; if (resetView || !view) setView(full.slice());
  el("image", {href: c.plan, x: 0, y: 0, width: c.w, height: c.h});
  const r = Math.hypot(c.w, c.h) * 0.004, sw = r * 0.35, only = $("onlyErr").checked;
  const anchors = {}; c.refs.forEach(f => { const k = f[0] + "," + f[1]; anchors[k] = (anchors[k] || 0) + 1; });
  for (const k in anchors) { const [x, y] = k.split(",").map(Number);
    el("circle", {cx: x, cy: y, r: r * 1.6, fill: "none", stroke: "var(--ref)", "stroke-width": sw});
    if (anchors[k] > 1) { const t = el("text", {x: x + r * 1.8, y: y - r * 1.2, "font-size": r * 2.2, fill: "var(--ref)", "font-weight": 700}); t.textContent = "x" + anchors[k]; } }
  if (!run) return;
  for (const o of run.other) { const e = el("rect", {x: o[0] - r, y: o[1] - r, width: 2 * r, height: 2 * r, fill: "var(--other)", opacity: .7}); tip(e, `${o[2]}: ` + fields(o[3], o[4], o[5])); }
  for (const t of run.tp) { if (only && t[14]) continue; const col = t[14] ? "var(--ok)" : "var(--fieldbad)";
    el("line", {x1: t[0], y1: t[1], x2: t[2], y2: t[3], stroke: col, "stroke-width": sw});
    const e = el("circle", {cx: t[0], cy: t[1], r: r * 0.8, fill: col});
    tip(e, `found (${t[13]} px)\npred: ${fields(t[4], t[5], t[6])}\nref:  ${fields(t[7], t[8], t[9])}\nmark ${t[10]}, width ${t[11]}, room ${t[12]}`); }
  for (const f of run.fp) { const g = el("g", {stroke: "var(--fp)", "stroke-width": sw * 1.4});
    el("line", {x1: f[0] - r, y1: f[1] - r, x2: f[0] + r, y2: f[1] + r}, g); el("line", {x1: f[0] - r, y1: f[1] + r, x2: f[0] + r, y2: f[1] - r}, g);
    tip(g, `false positive: ${f[5]}\n${fields(f[2], f[3], f[4])}\n${f[6]}`); }
  for (const f of run.fn) { const e = el("circle", {cx: f[0], cy: f[1], r: r * 2.3, fill: "none", stroke: "var(--fn)", "stroke-width": sw * 1.4, "stroke-dasharray": `${r} ${r * 0.6}`});
    tip(e, `missed: ${f[5]}\n${fields(f[2], f[3], f[4])}\n${f[6]}`); }
  const m = run.m;
  $("metrics").innerHTML = `<b>System ${esc($("model").value)}, ${$("case").value}, run ${$("run").value}</b> <span class="muted">(${m.status})</span><br>
    strict F1 <b>${m.strict_f1}</b> &middot; detection F1 ${m.f1} &middot; P ${m.precision} &middot; R ${m.recall}<br>
    ${m.n_pred} predicted windows vs ${m.n_ref} reference units &middot; TP ${m.tp} (fully correct ${m.strict_tp}) &middot; FP ${m.fp} &middot; FN ${m.fn}<br>
    ${m.nonwindow} rows of other kinds ignored &middot; ${m.invalid} invalid rows &middot; gate ${m.radius} px &middot; ${m.time ?? "?"} s &middot; $${m.cost ?? "?"}
    <div class="req">${esc(c.request)}</div>`;
  const items = [];
  run.fn.forEach(f => items.push(["missed", f[5], f[0], f[1], fields(f[2], f[3], f[4]), f[6]]));
  run.fp.forEach(f => items.push(["false positive", f[5], f[0], f[1], fields(f[2], f[3], f[4]), f[6]]));
  run.tp.filter(t => !t[14]).forEach(t => items.push(["field error", [t[10] != "ok" ? "mark " + t[10] : "", !["exact", "close"].includes(t[11]) ? "width " + t[11] : "", t[12] != "ok" ? "room " + t[12] : ""].filter(Boolean).join(", "),
    t[0], t[1], "pred " + fields(t[4], t[5], t[6]), "ref " + fields(t[7], t[8], t[9])]));
  if (!only) run.tp.filter(t => t[14]).forEach(t => items.push(["correct", "", t[0], t[1], fields(t[4], t[5], t[6]), t[13] + " px"]));
  $("rows").innerHTML = "<tr><th>outcome</th><th>reason</th><th>row</th><th>detail</th></tr>" + items.map((it, i) =>
    `<tr class="item" data-i="${i}"><td>${it[0]}</td><td>${esc(it[1])}</td><td>${esc(it[4])}</td><td class="muted">${esc(it[5])}</td></tr>`).join("");
  $("rows").querySelectorAll("tr.item").forEach(tr => tr.onclick = () => { const it = items[+tr.dataset.i], s = Math.hypot(c.w, c.h) * 0.08; setView([it[2] - s / 2, it[3] - s / 2, s, s]); });
  heat();
}
svg.addEventListener("wheel", e => { e.preventDefault(); const b = svg.getBoundingClientRect(), k = e.deltaY > 0 ? 1.2 : 1 / 1.2;
  const px = view[0] + (e.clientX - b.left) / b.width * view[2], py = view[1] + (e.clientY - b.top) / b.height * view[3];
  setView([px - (px - view[0]) * k, py - (py - view[1]) * k, view[2] * k, view[3] * k]); }, {passive: false});
let drag = null;
svg.addEventListener("mousedown", e => drag = [e.clientX, e.clientY, view.slice()]);
window.addEventListener("mouseup", () => drag = null);
window.addEventListener("mousemove", e => { if (!drag) return; const b = svg.getBoundingClientRect();
  setView([drag[2][0] - (e.clientX - drag[0]) / b.width * drag[2][2], drag[2][1] - (e.clientY - drag[1]) / b.height * drag[2][3], drag[2][2], drag[2][3]]); });
["model", "case", "run"].forEach(id => $(id).onchange = () => draw(id === "case"));
$("onlyErr").onchange = () => draw(false); $("reset").onclick = () => setView(full.slice());
const params = new URLSearchParams(location.hash.slice(1));
if (params.get("model")) $("model").value = params.get("model");
if (params.get("case")) $("case").value = params.get("case");
if (params.get("run")) $("run").value = params.get("run");
draw(true);
if (params.get("x") && params.get("y")) { const c = DATA.cases[$("case").value], s = Math.hypot(c.w, c.h) * 0.08;
  setView([+params.get("x") - s / 2, +params.get("y") - s / 2, s, s]); }
</script></body></html>"""


def write_viewer(ev, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    payload = json.dumps(build_payload(ev, out_dir.resolve()), separators=(",", ":"))
    path = out_dir / "viewer.html"
    path.write_text(_TEMPLATE.replace("__DATA__", payload.replace("</", "<\\/")), encoding="utf-8")
    return path


def viewer_link(model: str, case: str, run_id: int, x: float | None = None, y: float | None = None) -> str:
    """Relative link into viewer.html for one run; with x and y the viewer opens zoomed on that plan point."""
    link = f"viewer.html#model={html.escape(model)}&case={case}&run={run_id}"
    if x is not None and y is not None:
        link += f"&x={round(x)}&y={round(y)}"
    return link

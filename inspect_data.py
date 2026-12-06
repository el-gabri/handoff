"""Show one primary floor plan and its supporting images. No scoring/matching."""
import argparse
import base64
import html
import json
from pathlib import Path


def load(path):return json.loads(path.read_text())


def image_url(path):return 'data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()


def render(root,case,model,run):
 ref=load(root/'ground_truth'/f'example_{case:02d}.json')
 data=load(root/'model_outputs'/f'{model}.json')
 pred=next(r for r in data['takeoff_preds'] if r['valid_file_name']==f'example_{case:02d}' and r['run_id']==run)
 w,h=ref['floor_plan_size_px'];shapes=[]
 for rows,color in [(ref['rows'],'#168039'),(pred['rows'],'#e37413')]:
  for r in rows:
   x,y=r['location'];label=html.escape(f"{r['kind']} / {r['mark']} / {r['width_in']} in / {r['room']}")
   shapes.append(f'<circle cx="{x}" cy="{y}" r="12" fill="none" stroke="{color}" stroke-width="4"><title>{label}</title></circle>')
 support=''.join('<figure><figcaption>'+html.escape(Path(path).name)+'</figcaption><img src="'+image_url(root/path)+'"></figure>' for path in ref['supporting_rois'])
 return f'''<!doctype html><meta charset="utf-8"><title>example_{case:02d}</title>
<style>body{{font:16px system-ui;max-width:1300px;margin:24px auto;padding:0 16px}}svg,img{{max-width:100%;height:auto}}svg{{width:100%}}pre{{white-space:pre-wrap;background:#f4f6f8;padding:16px}}figure{{margin:24px 0}}figcaption{{font-weight:600;margin:12px 0}}</style>
<h1>example_{case:02d} / model {html.escape(str(model))} / run {run}</h1>
<p>{html.escape(ref['input'])}</p><h2>Floor plan</h2>
<p>Reference items: {len(ref['rows'])}. Predicted items: {len(pred['rows'])}.</p>
<p>Reference: green. Prediction: orange. All points use this complete image. Shared opening anchors may overlap; inspect the rows below for individual units. Hover for details. No scores are calculated.</p>
<p><a href="{image_url(root/ref['floor_plan'])}" target="_blank">Open the complete floor plan at its original resolution</a></p>
<svg viewBox="0 0 {w} {h}"><image width="{w}" height="{h}" href="{image_url(root/ref['floor_plan'])}"/>{''.join(shapes)}</svg>
<h2>Supporting images</h2>{support or '<p>No supplementary image needed for this case.</p>'}
<h2>Reference rows</h2><pre>{html.escape(json.dumps(ref['rows'],indent=2))}</pre>
<h2>Prediction</h2><pre>{html.escape(json.dumps(pred,indent=2))}</pre>'''


def main():
 p=argparse.ArgumentParser();p.add_argument('--case',type=int,default=1)
 p.add_argument('--model',default='2');p.add_argument('--run',type=int,default=1)
 p.add_argument('--output',default='preview.html');a=p.parse_args()
 Path(a.output).write_text(render(Path(__file__).resolve().parent,a.case,a.model,a.run))
 print(f'Wrote {a.output}')


if __name__=='__main__':main()

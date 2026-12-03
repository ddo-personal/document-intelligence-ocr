#!/usr/bin/env python3
"""
Make a one-page HTML report to visually compare OCR results for one scanned form.

Left: the scanned page. Right: every field with the crop the OCR saw, the
correct value, and what Tesseract, Vision and the Hybrid returned (green =
exact, amber = close, red = missed; wrong characters highlighted).

Needs the outputs of zonal_ocr.py and compare_vision_ocr.py.

Usage (from the project folder):
  .venv/bin/python scripts/make_ocr_report.py --form 8

Output (ignored by Git; one self-contained file, images embedded):
  data/processed/ocr/report/intake_08_scanned_ocr_report.html
"""

import argparse
import base64
import csv
import html
import io
import json
from difflib import SequenceMatcher
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
FORMS_DIR = ROOT / "data" / "samples" / "intake_forms"
OCR_DIR = ROOT / "data" / "processed" / "ocr"
ENGINES = [("tesseract", "Tesseract"), ("vision_no_correction", "Vision"), ("hybrid", "Hybrid")]


def data_uri(img, fmt="PNG", **save_args):
    buf = io.BytesIO()
    img.save(buf, fmt, **save_args)
    return f"data:image/{fmt.lower()};base64,{base64.b64encode(buf.getvalue()).decode()}"


def diff_html(expected, got, result):
    """Show `got`, highlighting characters that differ from `expected`."""
    if not got:
        return '<span class="empty">(nothing)</span>'
    if result == "exact":
        return html.escape(got)
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, expected, got).get_opcodes():
        if op == "equal":
            out.append(html.escape(got[j1:j2]))
        elif op in ("replace", "insert"):
            out.append(f"<mark>{html.escape(got[j1:j2])}</mark>")
        else:  # characters missing from the OCR output
            out.append(f'<span class="miss" title="missing: {html.escape(expected[i1:i2])}">&#8248;</span>')
    return "".join(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--form", type=int, default=8, help="form number 6-10 (the scanned ones)")
    args = parser.parse_args()

    key = json.loads((FORMS_DIR / "answer_key.json").read_text())
    form = next(f for f in key["forms"] if f["form_id"] == f"SYN-IF-{args.form:03d}")
    if form["form_type"] != "scanned":
        raise SystemExit("Pick a scanned form (6-10).")
    stem = Path(form["file"]).stem

    vision_csv, zonal_csv = OCR_DIR / "vision" / "results.csv", OCR_DIR / "zonal" / "results.csv"
    if not (vision_csv.exists() and zonal_csv.exists()):
        raise SystemExit("Run scripts/zonal_ocr.py and scripts/compare_vision_ocr.py first.")
    text_results = {}
    for r in csv.DictReader(open(vision_csv)):
        if r["form_id"] == form["form_id"]:
            text_results.setdefault(r["field"], {})[r["engine"]] = r
    checkbox_results = {r["field"]: r for r in csv.DictReader(open(zonal_csv))
                        if r["form_id"] == form["form_id"] and r["variant"] == "checkbox_ink"}

    page = Image.open(OCR_DIR / "zonal" / "pages" / f"{stem}.png").convert("RGB")
    page = page.resize((1275, 1650), Image.LANCZOS)
    page_uri = data_uri(page, "JPEG", quality=82)

    # ---- Summary counts ----
    filled = [f for f, info in form["fields"].items() if info["kind"] == "text" and info["value"]]
    summary = []
    for engine, name in ENGINES:
        counts = {k: sum(text_results[f][engine]["result"] == k for f in filled) for k in ("exact", "close", "missed")}
        summary.append(f"""
        <div class="card"><div class="card-title">{name}</div>
          <div class="big">{counts['exact']}<span>/{len(filled)}</span></div>
          <div class="sub">exact &middot; {counts['close']} close &middot; {counts['missed']} missed</div></div>""")

    # ---- Text field rows ----
    rows = []
    for field, info in form["fields"].items():
        if info["kind"] != "text":
            continue
        crop_path = OCR_DIR / "zonal" / "crops" / stem / f"{field}.png"
        if crop_path.exists():
            crop = Image.open(crop_path)
            crop.thumbnail((520, 80))
            crop_html = f'<img class="crop" src="{data_uri(crop)}" alt="crop of {html.escape(info["label"])}">'
        else:
            crop_html = '<span class="empty">(looked blank)</span>'
        expected = info["value"]
        cells = []
        for engine, _ in ENGINES:
            r = text_results[field][engine]
            cells.append(f'<td class="res {r["result"]}">{diff_html(expected, r["got"], r["result"])}</td>')
        rows.append(f"""
        <tr>
          <th scope="row">{html.escape(info['label'])}<span class="badge {info['style']}">{info['style']}</span></th>
          <td class="crop-cell">{crop_html}</td>
          <td class="expected">{html.escape(expected) if expected else '<span class="empty">(blank)</span>'}</td>
          {''.join(cells)}
        </tr>""")

    box_rows = []
    for field, r in checkbox_results.items():
        fills = json.loads(r["notes"])
        fill_text = ", ".join(f"{k} {v:.0%}" for k, v in fills.items())
        box_rows.append(f"""
        <tr><th scope="row">{html.escape(form['fields'][field]['label'])}</th>
          <td class="expected">{html.escape(r['expected'])}</td>
          <td class="res {r['result']}">{html.escape(r['got']) or '<span class="empty">(none)</span>'}</td>
          <td class="muted">{fill_text}</td></tr>""")

    effects = form["scan_effects"]
    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OCR Comparison {form['form_id']}</title>
<style>
  :root {{
    --bg: #f6f7f9; --panel: #ffffff; --text: #1b1f24; --muted: #5b6470; --line: #e2e5ea;
    --exact-bg: #e3f5e8; --exact-fg: #145c2c; --close-bg: #fff3d6; --close-fg: #7a5200;
    --missed-bg: #fde4e4; --missed-fg: #8f1d1d; --mark: #ffd2d2; --accent: #2f5bd3;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) {{
      --bg: #111418; --panel: #1a1e24; --text: #e6e9ee; --muted: #9aa3af; --line: #2b313a;
      --exact-bg: #163322; --exact-fg: #8fe0a8; --close-bg: #3a2e12; --close-fg: #f3cf7a;
      --missed-bg: #3d1a1a; --missed-fg: #f5a3a3; --mark: #6b2a2a; --accent: #7ea2ff;
    }}
  }}
  :root[data-theme="dark"] {{
    --bg: #111418; --panel: #1a1e24; --text: #e6e9ee; --muted: #9aa3af; --line: #2b313a;
    --exact-bg: #163322; --exact-fg: #8fe0a8; --close-bg: #3a2e12; --close-fg: #f3cf7a;
    --missed-bg: #3d1a1a; --missed-fg: #f5a3a3; --mark: #6b2a2a; --accent: #7ea2ff;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--text);
         font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  header {{ padding: 20px 16px 8px; max-width: 1600px; margin: 0 auto; }}
  h1 {{ font-size: 22px; margin: 0 0 4px; }}
  .note {{ color: var(--muted); margin: 0 0 14px; }}
  .cards {{ display: flex; gap: 12px; flex-wrap: wrap; }}
  .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; min-width: 160px; }}
  .card-title {{ font-weight: 600; color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
  .big {{ font-size: 28px; font-weight: 700; }} .big span {{ font-size: 16px; color: var(--muted); font-weight: 500; }}
  .sub {{ color: var(--muted); font-size: 12px; }}
  .legend {{ display: flex; gap: 14px; flex-wrap: wrap; margin: 14px 0 0; font-size: 12px; color: var(--muted); }}
  .legend span {{ display: inline-flex; align-items: center; gap: 6px; }}
  .sw {{ width: 14px; height: 14px; border-radius: 3px; display: inline-block; }}
  main {{ display: grid; grid-template-columns: minmax(300px, 38%) 1fr; gap: 16px;
         padding: 12px 16px 32px; max-width: 1600px; margin: 0 auto; }}
  .page {{ position: sticky; top: 12px; align-self: start; margin: 0; background: var(--panel);
          border: 1px solid var(--line); border-radius: 10px; padding: 8px; }}
  .page img {{ width: 100%; height: auto; display: block; border-radius: 4px; }}
  .page figcaption {{ color: var(--muted); font-size: 12px; padding: 6px 2px 0; }}
  .tables {{ min-width: 0; }}
  .scroll {{ overflow-x: auto; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ padding: 6px 8px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: middle; }}
  thead th {{ position: sticky; top: 0; background: var(--panel); font-size: 12px; color: var(--muted);
             text-transform: uppercase; letter-spacing: .04em; z-index: 1; }}
  tbody th {{ font-weight: 600; width: 130px; }}
  .badge {{ display: block; font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }}
  .badge.handwritten {{ color: var(--accent); }}
  .crop-cell {{ background: #fff; }}
  .crop {{ max-height: 34px; max-width: 190px; display: block; }}
  .expected, .res {{ font-family: ui-monospace, Menlo, monospace; font-size: 12.5px;
                    overflow-wrap: anywhere; min-width: 96px; }}
  .res.exact {{ background: var(--exact-bg); color: var(--exact-fg); }}
  .res.close {{ background: var(--close-bg); color: var(--close-fg); }}
  .res.missed {{ background: var(--missed-bg); color: var(--missed-fg); }}
  mark {{ background: var(--mark); color: inherit; border-radius: 2px; padding: 0 1px; }}
  .miss {{ color: var(--missed-fg); font-weight: 700; }}
  .empty, .muted {{ color: var(--muted); font-style: italic; font-family: inherit; }}
  h2 {{ font-size: 16px; margin: 20px 0 8px; }}
  @media (max-width: 1280px) {{
    main {{ grid-template-columns: 1fr; }}
    .page {{ position: static; max-width: 640px; }}
  }}
</style>
</head>
<body>
<header>
  <h1>OCR comparison: {form['form_id']} ({html.escape(form['file'])})</h1>
  <p class="note">Synthetic test form, all data fictional. Scanned look: tilted {effects['rotation_degrees']}&deg;,
    {effects['handwriting_font'].replace('Bold', ' Bold')} handwriting in {effects['ink']} ink.
    Scores count the {len(filled)} text fields that have a value; spacing and capitalization are ignored.</p>
  <div class="cards">{''.join(summary)}</div>
  <div class="legend">
    <span><i class="sw" style="background:var(--exact-bg)"></i>exact</span>
    <span><i class="sw" style="background:var(--close-bg)"></i>close (&ge; 80% similar)</span>
    <span><i class="sw" style="background:var(--missed-bg)"></i>missed</span>
    <span><mark>abc</mark> wrong characters</span>
    <span><span class="miss">&#8248;</span> missing characters (hover for which)</span>
    <span>Hybrid = Vision for handwriting (Tesseract if Vision returns nothing), Tesseract for typed</span>
  </div>
</header>
<main>
  <figure class="page">
    <img src="{page_uri}" alt="Scanned synthetic intake form {form['form_id']}">
    <figcaption>The scan as it went into OCR (before clean-up).</figcaption>
  </figure>
  <div class="tables">
    <div class="scroll">
      <table>
        <thead><tr><th>Field</th><th>What OCR saw</th><th>Correct</th>
          {''.join(f'<th>{name}</th>' for _, name in ENGINES)}</tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
    </div>
    <h2>Checkboxes (read by measuring ink inside each box)</h2>
    <div class="scroll">
      <table>
        <thead><tr><th>Field</th><th>Correct</th><th>Read as</th><th>Ink inside each box</th></tr></thead>
        <tbody>{''.join(box_rows)}</tbody>
      </table>
    </div>
  </div>
</main>
</body>
</html>
"""
    out_dir = OCR_DIR / "report"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{stem}_ocr_report.html"
    out.write_text(doc)
    print(f"Wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

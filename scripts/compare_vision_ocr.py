#!/usr/bin/env python3
"""
Compare Apple's built-in Vision OCR with Tesseract on the same field crops.

Uses the crops saved by zonal_ocr.py (run that first), sends each one to
vision_ocr.swift with language correction on and off, and scores every
result against the answer key with the same rules as zonal_ocr.py.

Usage (from the project folder):
  .venv/bin/python scripts/zonal_ocr.py          # makes the crops + Tesseract results
  .venv/bin/python scripts/compare_vision_ocr.py

Output (ignored by Git):
  data/processed/ocr/vision/results.csv
"""

import csv
import json
import subprocess
from pathlib import Path

from zonal_ocr import OUT_DIR as ZONAL_DIR, grade, tidy

ROOT = Path(__file__).resolve().parent.parent
FORMS_DIR = ROOT / "data" / "samples" / "intake_forms"
OUT_DIR = ROOT / "data" / "processed" / "ocr" / "vision"
SWIFT_SCRIPT = ROOT / "scripts" / "vision_ocr.swift"


def run_vision(paths, correction):
    cmd = ["swift", str(SWIFT_SCRIPT)] + ([] if correction else ["--no-correction"]) + [str(p) for p in paths]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    results = {}
    for line in out.splitlines():
        if line.startswith("{"):
            item = json.loads(line)
            results[item["path"]] = item
    return results


def main():
    zonal_csv = ZONAL_DIR / "results.csv"
    if not zonal_csv.exists():
        raise SystemExit("Run scripts/zonal_ocr.py first: it creates the field crops and Tesseract results.")
    key = json.loads((FORMS_DIR / "answer_key.json").read_text())
    stems = {f["form_id"]: Path(f["file"]).stem for f in key["forms"]}

    # Tesseract results (best setting) for the same fields.
    tess = [r for r in csv.DictReader(open(zonal_csv)) if r["variant"] == "zonal_constrained"]
    for r in tess:
        r["crop"] = ZONAL_DIR / "crops" / stems[r["form_id"]] / f"{r['field']}.png"
    crops = [r["crop"] for r in tess if r["crop"].exists()]

    print(f"Running Vision on {len(crops)} field crops (twice: correction on / off)...")
    vision = {"vision": run_vision(crops, correction=True),
              "vision_no_correction": run_vision(crops, correction=False)}

    rows = []
    for r in tess:
        base = {k: r[k] for k in ("form_id", "field", "style", "expected")}
        rows.append({**base, "engine": "tesseract", "got": r["got"], "result": r["result"], "confidence": ""})
        for engine, results in vision.items():
            item = results.get(str(r["crop"]), {"text": "", "confidence": ""})  # no crop = looked blank
            got = tidy(item["text"])
            rows.append({**base, "engine": engine, "got": got, "result": grade(r["expected"], got)[0],
                         "confidence": item["confidence"]})
        # Hybrid rule (decided without looking at answers): Vision for handwriting, but Vision
        # often skips very short text (state codes, initials), so fall back to Tesseract when it
        # returns nothing. Tesseract for typed fields.
        vision_got = rows[-1]["got"]  # vision_no_correction, appended just above
        got = vision_got if (r["style"] == "handwritten" and vision_got) else r["got"]
        rows.append({**base, "engine": "hybrid", "got": got, "result": grade(r["expected"], got)[0], "confidence": ""})

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUT_DIR / "results.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # ---- Summary ----
    engines = ["tesseract", "vision", "vision_no_correction", "hybrid"]

    def pct(subset, ok):
        return f"{sum(r['result'] in ok for r in subset) / len(subset):4.0%}"

    filled = [r for r in rows if r["expected"]]
    print("\nText fields with a value (% exact / exact+close):")
    print(f"  {'engine':<22} {'handwritten':>13} {'typed':>13}")
    for e in engines:
        hw = [r for r in filled if r["engine"] == e and r["style"] == "handwritten"]
        ty = [r for r in filled if r["engine"] == e and r["style"] == "typed"]
        print(f"  {e:<22} {pct(hw, {'exact'})} / {pct(hw, {'exact', 'close'})}   {pct(ty, {'exact'})} / {pct(ty, {'exact', 'close'})}")

    print("\nAll text fields with a value (% exact / exact+close):")
    for e in engines:
        s = [r for r in filled if r["engine"] == e]
        print(f"  {e:<22} {pct(s, {'exact'})} / {pct(s, {'exact', 'close'})}")
    print("\nhybrid = Vision (no correction) for handwriting, Tesseract if Vision returns nothing;")
    print("         Tesseract for typed fields.")
    print(f"\nDetails: {OUT_DIR / 'results.csv'}")


if __name__ == "__main__":
    main()

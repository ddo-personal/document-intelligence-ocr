#!/usr/bin/env python3
"""
Baseline OCR: run Tesseract on the synthetic scanned intake forms and score the
result against the answer key.

Steps for each scanned PDF:
  1. Convert the page to a 300 DPI PNG with macOS's built-in `sips` tool.
  2. Run Tesseract on the PNG and save the text.
  3. For every text field in the answer key, check whether the correct value
     appears in the OCR text: exact, close (>= 80% similar), or missed.

No image clean-up (straightening, de-noising) is done -- this is the "before"
number to improve on later.

Requires: Tesseract (`brew install tesseract`). macOS only (uses `sips`).

Usage (from the project folder):
  .venv/bin/python scripts/ocr_scanned_forms.py

Output (ignored by Git):
  data/processed/ocr/tesseract/<form>.png   page image fed to Tesseract
  data/processed/ocr/tesseract/<form>.txt   raw OCR text
  data/processed/ocr/tesseract/scores.csv   per-field results
"""

import csv
import json
import re
import shutil
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORMS_DIR = ROOT / "data" / "samples" / "intake_forms"
OUT_DIR = ROOT / "data" / "processed" / "ocr" / "tesseract"
CLOSE_THRESHOLD = 0.80
PAGE_HEIGHT_PX = 3300  # 11 inches x 300 DPI


def find_tesseract():
    path = shutil.which("tesseract") or "/opt/homebrew/bin/tesseract"
    if not Path(path).exists():
        raise SystemExit("Tesseract not found. Install it with: brew install tesseract")
    return path


def pdf_to_png(pdf_path, png_path):
    """Render the (single) PDF page to a PNG using macOS's built-in sips."""
    subprocess.run(["sips", "-s", "format", "png", "-Z", str(PAGE_HEIGHT_PX), str(pdf_path), "--out", str(png_path)],
                   check=True, capture_output=True)


def run_tesseract(tesseract, png_path, txt_path):
    """Tesseract writes <base>.txt itself; we pass the path without the extension."""
    subprocess.run([tesseract, str(png_path), str(txt_path.with_suffix("")), "-l", "eng"],
                   check=True, capture_output=True)
    return txt_path.read_text()


def normalize(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def best_match(value, ocr_text):
    """Return (score, best_snippet): how closely `value` appears anywhere in the OCR text."""
    value_n = normalize(value)
    if value_n in normalize(ocr_text):
        return 1.0, value
    best, snippet = 0.0, ""
    n = len(value_n)
    for line in ocr_text.splitlines():
        line_n = normalize(line)
        if not line_n:
            continue
        # Slide a window about the size of the value along the line.
        for size in {max(1, n - 2), n, n + 2}:
            for start in range(0, max(1, len(line_n) - size + 1)):
                window = line_n[start:start + size]
                score = SequenceMatcher(None, value_n, window).ratio()
                if score > best:
                    best, snippet = score, window
    return best, snippet


def main():
    tesseract = find_tesseract()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    key = json.loads((FORMS_DIR / "answer_key.json").read_text())
    scanned = [f for f in key["forms"] if f["form_type"] == "scanned"]

    rows = []
    for form in scanned:
        stem = Path(form["file"]).stem
        png, txt = OUT_DIR / f"{stem}.png", OUT_DIR / f"{stem}.txt"
        pdf_to_png(FORMS_DIR / form["file"], png)
        ocr_text = run_tesseract(tesseract, png, txt)

        for field, info in form["fields"].items():
            if info["kind"] != "text" or not info["value"]:
                continue  # skip checkboxes and blank fields
            score, snippet = best_match(info["value"], ocr_text)
            result = "exact" if score == 1.0 else "close" if score >= CLOSE_THRESHOLD else "missed"
            rows.append({"form_id": form["form_id"], "field": field, "style": info["style"],
                         "expected": info["value"], "ocr_best_match": snippet,
                         "similarity": round(score, 2), "result": result})
        print(f"  OCR done: {form['file']}")

    with open(OUT_DIR / "scores.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # ---- Summary ----
    def summarize(subset):
        n = len(subset)
        exact = sum(r["result"] == "exact" for r in subset)
        close = sum(r["result"] == "close" for r in subset)
        return f"{n:>3} fields | exact {exact:>3} ({exact / n:4.0%}) | exact+close {exact + close:>3} ({(exact + close) / n:4.0%})"

    print("\nBaseline Tesseract results (text fields only):")
    for form in scanned:
        print(f"  {form['form_id']}: {summarize([r for r in rows if r['form_id'] == form['form_id']])}")
    print(f"\n  Typed:       {summarize([r for r in rows if r['style'] == 'typed'])}")
    print(f"  Handwritten: {summarize([r for r in rows if r['style'] == 'handwritten'])}")
    print(f"  All:         {summarize(rows)}")
    print(f"\nDetails: {OUT_DIR / 'scores.csv'}")


if __name__ == "__main__":
    main()

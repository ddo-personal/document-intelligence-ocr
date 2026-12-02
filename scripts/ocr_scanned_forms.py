#!/usr/bin/env python3
"""
OCR the synthetic scanned intake forms with Tesseract, with and without image
clean-up, and score each version against the answer key.

Steps for each scanned PDF:
  1. Convert the page to a 300 DPI PNG with macOS's built-in `sips` tool.
  2. For each VARIANT below, clean the image (see image_cleanup.py) and run Tesseract.
  3. For every text field in the answer key, check whether the correct value
     appears in the OCR text: exact, close (>= 80% similar), or missed.

Requires: Tesseract (`brew install tesseract`). macOS only (uses `sips`).

Usage (from the project folder):
  .venv/bin/python scripts/ocr_scanned_forms.py

Output (ignored by Git):
  data/processed/ocr/pages/<form>.png          page images before clean-up
  data/processed/ocr/<variant>/<form>.png      image fed to Tesseract
  data/processed/ocr/<variant>/<form>.txt      OCR text
  data/processed/ocr/scores.csv                per-field results, all variants
"""

import csv
import json
import re
import shutil
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

from PIL import Image

from image_cleanup import preprocess

ROOT = Path(__file__).resolve().parent.parent
FORMS_DIR = ROOT / "data" / "samples" / "intake_forms"
OUT_DIR = ROOT / "data" / "processed" / "ocr"
CLOSE_THRESHOLD = 0.80
PAGE_HEIGHT_PX = 3300  # 11 inches x 300 DPI

# Each variant adds one more clean-up step, so we can see what each step contributes.
VARIANTS = {
    "raw": [],
    "deskew": ["deskew"],
    "deskew_denoise": ["deskew", "border", "denoise"],
    "deskew_denoise_binarize": ["deskew", "border", "denoise", "binarize"],
}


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


def score_form(form, ocr_text, variant):
    rows = []
    for field, info in form["fields"].items():
        if info["kind"] != "text" or not info["value"]:
            continue  # skip checkboxes and blank fields
        score, snippet = best_match(info["value"], ocr_text)
        result = "exact" if score == 1.0 else "close" if score >= CLOSE_THRESHOLD else "missed"
        rows.append({"variant": variant, "form_id": form["form_id"], "field": field, "style": info["style"],
                     "expected": info["value"], "ocr_best_match": snippet,
                     "similarity": round(score, 2), "result": result})
    return rows


def pct(subset, results):
    return sum(r["result"] in results for r in subset) / len(subset)


def main():
    tesseract = find_tesseract()
    key = json.loads((FORMS_DIR / "answer_key.json").read_text())
    scanned = [f for f in key["forms"] if f["form_type"] == "scanned"]

    pages_dir = OUT_DIR / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    rows, angles = [], {}

    for form in scanned:
        stem = Path(form["file"]).stem
        page_png = pages_dir / f"{stem}.png"
        pdf_to_png(FORMS_DIR / form["file"], page_png)
        page = Image.open(page_png)

        for variant, steps in VARIANTS.items():
            vdir = OUT_DIR / variant
            vdir.mkdir(exist_ok=True)
            cleaned, info = preprocess(page, steps)
            if "deskew_angle" in info:
                angles[form["form_id"]] = info["deskew_angle"]
            png, txt = vdir / f"{stem}.png", vdir / f"{stem}.txt"
            cleaned.save(png)
            rows += score_form(form, run_tesseract(tesseract, png, txt), variant)
        print(f"  done: {form['file']}")

    with open(OUT_DIR / "scores.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # ---- Deskew check: did we find the true tilt? ----
    print("\nDeskew check (the scan rotated the page by 'true'; we should rotate back by the opposite):")
    print(f"  {'form':<11} {'true tilt':>9} {'correction':>10} {'error':>6}")
    for form in scanned:
        true = form["scan_effects"]["rotation_degrees"]
        found = angles[form["form_id"]]
        print(f"  {form['form_id']:<11} {true:>9.2f} {found:>10.2f} {abs(true + found):>6.2f}")

    # ---- Accuracy by variant ----
    print("\nOCR accuracy by variant (% of text fields; exact / exact+close):")
    print(f"  {'variant':<25} {'typed':>13} {'handwritten':>13} {'all':>13}")
    for variant in VARIANTS:
        vr = [r for r in rows if r["variant"] == variant]
        cells = []
        for subset in ([r for r in vr if r["style"] == "typed"], [r for r in vr if r["style"] == "handwritten"], vr):
            cells.append(f"{pct(subset, {'exact'}):4.0%} / {pct(subset, {'exact', 'close'}):4.0%}")
        print(f"  {variant:<25} {cells[0]:>13} {cells[1]:>13} {cells[2]:>13}")
    print(f"\nDetails: {OUT_DIR / 'scores.csv'}")


if __name__ == "__main__":
    main()

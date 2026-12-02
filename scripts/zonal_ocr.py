#!/usr/bin/env python3
"""
Zonal OCR: read each field of the scanned intake forms separately.

Instead of OCR-ing the whole page, we use the form's TEMPLATE (the layout
from generate_intake_forms.py) to know where every field is, then:
  1. Clean the page (deskew, whiten border, denoise, binarize).
  2. Erase the printed field labels ("Phone", "Last Name", ...) and underlines.
  3. Cut out each field, trim it to the handwriting/typing, and OCR it as a single line.
  4. Read checkboxes by measuring how much ink is inside each box.

Two text settings are compared:
  zonal              Tesseract single-line mode
  zonal_constrained  + limit the allowed characters by field FORMAT
                     (e.g. a phone may only contain digits ( ) -)

Scoring is stricter than the full-page test: the correct value must come out
of the CORRECT field. Spaces and capitalization are ignored.

Usage (from the project folder):
  .venv/bin/python scripts/zonal_ocr.py

Output (ignored by Git):
  data/processed/ocr/zonal/crops/<form>/<field>.png   what Tesseract saw
  data/processed/ocr/zonal/results.csv                 per-field results
"""

import csv
import io
import json
import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from generate_intake_forms import FONTS, build_layout
from image_cleanup import binarize, denoise, deskew, whiten_border
from ocr_scanned_forms import FORMS_DIR, find_tesseract, pdf_to_png

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "processed" / "ocr" / "zonal"
S = 300 / 72          # page images are 300 DPI; layout is in points
INK = 140             # gray level below which a pixel counts as ink

DIGITS = "0123456789"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# Allowed characters per field, based only on each field's FORMAT.
FIELD_CHARS = {
    "form_id": "SYNIF-" + DIGITS,
    "date_of_birth": DIGITS + "/",
    "signature_date": DIGITS + "/",
    "phone": DIGITS + "()- ",
    "emergency_contact_phone": DIGITS + "()- ",
    "zip": DIGITS,
    "state": UPPER,
    "middle_initial": UPPER,
    "member_id": UPPER + DIGITS,
    "group_number": "GRP-" + DIGITS,
    "height": DIGITS + "'\" ",
    "weight": DIGITS + "lb ",
}


# --------------------------------------------------------------------------
# Page and field images
# --------------------------------------------------------------------------
def clean_page(png_path):
    page = Image.open(png_path).convert("L")
    assert page.size == (2550, 3300), f"expected a 300 DPI letter page, got {page.size}"
    page, angle = deskew(page)
    # Binarize so the background is pure white: erased labels and lines then
    # blend in instead of leaving white patches on gray paper.
    return binarize(denoise(whiten_border(page))), angle


def erase_template(page, fields):
    """Paint over each printed field label, using its known position and font.

    This is called "template dropout": remove everything that is part of the
    blank form, so only what was filled in is left.
    """
    out = page.copy()
    d = ImageDraw.Draw(out)
    font = ImageFont.truetype(str(FONTS["label"]), round(7.5 * S))
    for f in fields:
        if f["kind"] != "text" or f["key"] == "form_id":
            continue
        left, baseline = f["x"] - 3, f["y"] - 18          # see text_field() in the generator
        width = font.getlength(f["label"]) / S
        d.rectangle([(left - 1) * S, (baseline - 7) * S, (left + width + 1) * S, (baseline + 2.5) * S], fill=255)
    return out  # underlines are removed per field in remove_horizontal_lines()


def remove_horizontal_lines(crop, line_row, min_fill=0.4, band_fill=0.12, band=6):
    """Whiten pixel rows that belong to the field's underline, not the text.

    Anywhere in the crop, a row that is mostly ink (> 40%) is a line. Near the
    underline's known position (line_row +/- band pixels), noise breaks the line
    into dashes, so a lower bar (> 12%) is used there. Letter tails crossing the
    line fill far less of a row, so they survive.
    """
    ink = crop.point(lambda p: 255 if p < INK else 0)
    row_fill = list(ink.resize((1, ink.height), Image.BOX).getdata())  # average of each row
    out = crop.copy()
    d = ImageDraw.Draw(out)
    for y, fill in enumerate(row_fill):
        limit = band_fill if abs(y - line_row) <= band else min_fill
        if fill / 255 > limit:
            d.line([(0, y), (out.width, y)], fill=255)
    return out


def _runs(profile, min_ink, max_gap):
    """Group positions with ink into runs, allowing small gaps. Returns [(start, end, total_ink)]."""
    runs, start, last, total = [], None, None, 0
    for i, v in enumerate(profile):
        if v >= min_ink:
            if start is not None and i - last > max_gap:
                runs.append((start, last, total))
                start, total = None, 0
            if start is None:
                start = i
            last, total = i, total + v
    if start is not None:
        runs.append((start, last, total))
    return runs


def isolate_text(crop, pad=8):
    """Trim the crop to the main block of ink, dropping specks and line fragments around it."""
    ink = crop.point(lambda p: 255 if p < INK else 0)
    rows = [v * ink.width / 255 for v in ink.resize((1, ink.height), Image.BOX).getdata()]
    bands = _runs(rows, min_ink=2, max_gap=6)
    if not bands:
        return None  # nothing written here
    top, bottom, _ = max(bands, key=lambda r: r[2])
    band = ink.crop((0, top, ink.width, bottom + 1))
    cols = [v * band.height / 255 for v in band.resize((band.width, 1), Image.BOX).getdata()]
    groups = _runs(cols, min_ink=1, max_gap=45)  # 45 px ~ wider than a space between words
    left, right, total = max(groups, key=lambda r: r[2])
    if total < 40:
        return None  # only a speck
    return crop.crop((max(0, left - pad), max(0, top - pad), min(crop.width, right + pad), min(crop.height, bottom + pad)))


def crop_field(page, f):
    box = (int((f["x"] - 3) * S), int((f["y"] - 22) * S), int((f["x"] + f["w"] + 8) * S), int((f["y"] + 7) * S))
    line_row = int((f["y"] + 3) * S) - box[1]  # underline sits 3 pt below the value's baseline
    crop = isolate_text(remove_horizontal_lines(page.crop(box), line_row))
    if crop is None:
        return None  # field looks blank
    return ImageOps.expand(crop, border=20, fill=255)  # Tesseract likes a white margin


def ink_fraction(img):
    ink = img.point(lambda p: 255 if p < INK else 0)
    return ink.resize((1, 1), Image.BOX).getpixel((0, 0)) / 255


def read_checkbox(page, f):
    """Return the option whose box has the most ink inside (or '' if none look marked)."""
    fills = {}
    for option, (bx, by) in f["boxes"].items():
        inside = page.crop((int((bx + 2) * S), int((by + 2) * S), int((bx + 7) * S), int((by + 7) * S)))
        fills[option] = round(ink_fraction(inside), 3)
    best = max(fills, key=fills.get)
    return (best if fills[best] > 0.05 else ""), fills


# --------------------------------------------------------------------------
# OCR and scoring
# --------------------------------------------------------------------------
def ocr_line(tesseract, crop, allowed=None):
    buf = io.BytesIO()
    crop.save(buf, "PNG")
    cmd = [tesseract, "stdin", "stdout", "--psm", "7", "--dpi", "300", "-l", "eng"]
    if allowed:
        cmd += ["-c", f"tessedit_char_whitelist={allowed}"]
    result = subprocess.run(cmd, input=buf.getvalue(), capture_output=True, check=True)
    return tidy(result.stdout.decode("utf-8", "replace"))


EDGE_JUNK = " .,;:|_~`—–“”‘’"


def tidy(text):
    """Drop 'words' with no letters or digits (stray | . ;) and junk at the ends."""
    words = [w for w in text.split() if any(c.isalnum() for c in w)]
    return " ".join(words).strip(EDGE_JUNK)


def squash(text):
    return re.sub(r"\s+", "", text).lower()


def grade(expected, got):
    e, g = squash(expected), squash(got)
    if e == g:
        return "exact", 1.0
    similarity = SequenceMatcher(None, e, g).ratio() if (e or g) else 1.0
    return ("close" if similarity >= 0.8 else "missed"), round(similarity, 2)


def main():
    tesseract = find_tesseract()
    key = json.loads((FORMS_DIR / "answer_key.json").read_text())
    scanned = [f for f in key["forms"] if f["form_type"] == "scanned"]
    fields = build_layout()[1]
    (OUT_DIR / "pages").mkdir(parents=True, exist_ok=True)

    rows = []
    for form in scanned:
        stem = Path(form["file"]).stem
        page_png = OUT_DIR / "pages" / f"{stem}.png"
        pdf_to_png(FORMS_DIR / form["file"], page_png)
        page, _ = clean_page(page_png)
        page = erase_template(page, fields)
        crop_dir = OUT_DIR / "crops" / stem
        crop_dir.mkdir(parents=True, exist_ok=True)

        for f in fields:
            truth = form["fields"][f["key"]]
            base = {"form_id": form["form_id"], "field": f["key"], "kind": f["kind"],
                    "style": truth["style"], "expected": truth["value"]}
            if f["kind"] == "checkbox":
                got, fills = read_checkbox(page, f)
                rows.append({**base, "variant": "checkbox_ink", "got": got, "result": grade(truth["value"], got)[0],
                             "similarity": "", "notes": json.dumps(fills)})
                continue
            crop = crop_field(page, f)
            if crop is not None:
                crop.save(crop_dir / f"{f['key']}.png")
            for variant, allowed in (("zonal", None), ("zonal_constrained", FIELD_CHARS.get(f["key"]))):
                got = ocr_line(tesseract, crop, allowed) if crop is not None else ""
                result, sim = grade(truth["value"], got)
                rows.append({**base, "variant": variant, "got": got, "result": result, "similarity": sim, "notes": ""})
        print(f"  done: {form['file']}")

    with open(OUT_DIR / "results.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # ---- Summary ----
    def pct(subset, ok):
        return f"{sum(r['result'] in ok for r in subset) / len(subset):4.0%}" if subset else "  - "

    print("\nText fields with a value (% exact / exact+close):")
    print(f"  {'variant':<20} {'typed':>13} {'handwritten':>13} {'all':>13}")
    for variant in ("zonal", "zonal_constrained"):
        vr = [r for r in rows if r["variant"] == variant and r["expected"]]
        cells = [f"{pct(s, {'exact'})} / {pct(s, {'exact', 'close'})}" for s in
                 ([r for r in vr if r["style"] == "typed"], [r for r in vr if r["style"] == "handwritten"], vr)]
        print(f"  {variant:<20} {cells[0]:>13} {cells[1]:>13} {cells[2]:>13}")

    blanks = [r for r in rows if r["variant"] == "zonal_constrained" and not r["expected"]]
    if blanks:
        print(f"\nBlank fields correctly read as blank: {sum(r['result'] == 'exact' for r in blanks)} of {len(blanks)}")
    boxes = [r for r in rows if r["variant"] == "checkbox_ink"]
    print(f"Checkboxes read correctly:           {sum(r['result'] == 'exact' for r in boxes)} of {len(boxes)}")

    full_page = ROOT / "data" / "processed" / "ocr" / "scores.csv"
    if full_page.exists():
        ref = [r for r in csv.DictReader(open(full_page)) if r["variant"] == "deskew_denoise"]
        print(f"\nFor reference, full-page OCR (deskew_denoise) found {pct(ref, {'exact'})} exactly -- and that test only")
        print("checked the value appeared ANYWHERE on the page, not in the right field.")
    print(f"\nDetails: {OUT_DIR / 'results.csv'}")


if __name__ == "__main__":
    main()

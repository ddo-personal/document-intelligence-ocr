#!/usr/bin/env python3
"""
OCR the synthetic receipts with Tesseract and Apple Vision, then score the text.

For every receipt image in data/samples/receipts/ this script:
  1. runs Tesseract on the whole image;
  2. runs Apple Vision (vision_ocr_page.swift) with language correction on and off,
     then rebuilds rows of text from Vision's pieces, undoing the photo's tilt
     so that a label on the left and its amount on the right land on one row;
  3. checks the text against the answer key: is the vendor's name there, the
     date, the total, and each dollar amount printed on the receipt?

This is "found anywhere in the text" scoring: it measures whether the OCR
captured the facts, not whether anything has been organized yet. That is the
job of the AI layer that comes next.

Usage (from the project folder):
  .venv/bin/python scripts/generate_receipts.py    # once, makes the receipts
  .venv/bin/python scripts/ocr_receipts.py

  # the batch of slips with handwritten tip and total:
  .venv/bin/python scripts/generate_receipts.py --handwritten 20
  .venv/bin/python scripts/ocr_receipts.py --set handwritten

Output (ignored by Git):
  data/processed/receipts_ocr/<engine>/receipt_NN.txt
  data/processed/receipts_ocr/scores.csv
  data/processed/receipts_handwritten_ocr/...      (with --set handwritten)
"""

import argparse
import csv
import json
import math
import re
import statistics
import subprocess
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path

from ocr_scanned_forms import find_tesseract

ROOT = Path(__file__).resolve().parent.parent
SETS = {
    "main": (ROOT / "data" / "samples" / "receipts", ROOT / "data" / "processed" / "receipts_ocr"),
    "handwritten": (ROOT / "data" / "samples" / "receipts_handwritten",
                    ROOT / "data" / "processed" / "receipts_handwritten_ocr"),
}
SWIFT_SCRIPT = ROOT / "scripts" / "vision_ocr_page.swift"
TESSERACT_PSM = "4"     # page mode 4: "one column of text of variable sizes", a common choice for receipts

ENGINES = ["tesseract", "vision", "vision_no_correction"]


# --------------------------------------------------------------------------
# Running the engines
# --------------------------------------------------------------------------
def run_tesseract(tess, path):
    out = subprocess.run([tess, str(path), "stdout", "--psm", TESSERACT_PSM],
                         capture_output=True, text=True, check=True).stdout
    return "\n".join(line for line in out.splitlines() if line.strip())


def run_vision(paths, correction):
    cmd = ["swift", str(SWIFT_SCRIPT)] + ([] if correction else ["--no-correction"]) + [str(p) for p in paths]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    results = {}
    for line in out.splitlines():
        if line.startswith("{"):
            item = json.loads(line)
            results[item["path"]] = item
    return results


def vision_rows(item):
    """Turn Vision's separate text pieces into rows, correcting for tilt.

    Vision returns each piece with its position. On a tilted photo the right end of a
    row sits higher or lower than the left end, so we measure the typical slant of
    the longer pieces and straighten the positions before grouping pieces into rows.
    """
    W, H = item.get("width", 1), item.get("height", 1)
    pieces = []
    for ln in item["lines"]:
        x, y, w, h = ln["box"]
        pieces.append(dict(text=ln["text"], cx=(x + w / 2) * W, cy=(y + h / 2) * H, left=x * W,
                           width=w * W, height=h * H, angle=ln.get("angle", 0.0)))
    if not pieces:
        return ""
    long_ones = [p["angle"] for p in pieces if p["width"] > 0.15 * W] or [p["angle"] for p in pieces]
    tilt = math.tan(math.radians(statistics.median(long_ones)))
    for p in pieces:
        p["y"] = p["cy"] + p["cx"] * tilt          # straighten: undo the slant
    line_h = statistics.median(p["height"] for p in pieces)

    rows = []
    for p in sorted(pieces, key=lambda p: p["y"]):
        if rows and abs(p["y"] - rows[-1]["y"]) < 0.5 * line_h:
            rows[-1]["pieces"].append(p)
        else:
            rows.append(dict(y=p["y"], pieces=[p]))
    return "\n".join("   ".join(p["text"] for p in sorted(r["pieces"], key=lambda p: p["left"])) for r in rows)


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------
def normalize_numbers(text):
    """'1,234 . 56' -> '1234.56' so amounts can be matched reliably."""
    t = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", text)
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)


def amount_found(amount, text):
    a = f"{Decimal(amount):.2f}"
    return re.search(rf"(?<![\d.]){re.escape(a)}(?!\d)", text) is not None


def squash(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def vendor_score(vendor, text):
    """Best fuzzy match of the vendor's name anywhere in the text (1.0 = exact)."""
    v, t = squash(vendor), squash(text)
    if not v:
        return 0.0
    if v in t:
        return 1.0
    best = 0.0
    for i in range(0, max(1, len(t) - len(v) + 1)):
        best = max(best, SequenceMatcher(None, v, t[i:i + len(v)]).ratio())
    return round(best, 2)


DATE_PATTERNS = ["%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%b %d, %Y", "%d-%b-%Y", "%B %d, %Y"]


def date_found(iso, text):
    d = date.fromisoformat(iso)
    t = squash(text)
    return any(squash(d.strftime(p)) in t for p in DATE_PATTERNS)


def printed_amounts(rec):
    """Dollar amounts that are actually printed on the receipt.

    The answer key's subtotal and tax are calculated for every receipt, but some
    receipts never print them (an airline ticket lists each tax separately; a taxi
    has no subtotal line). Only till receipts from restaurants, cafes and stores
    print "Subtotal" and "Tax" lines, so only those are checked.
    """
    amounts = [i["amount"] for i in rec["line_items"]] + [rec["total"]]
    if Decimal(rec["tip"]):
        amounts.append(rec["tip"])
    if rec["format"] == "thermal" and rec["category"] in ("meals", "office_supplies"):
        amounts += [rec[k] for k in ("subtotal", "tax") if Decimal(rec[k])]
    if "total_written" in rec:                    # handwritten slip: tip and total are handwritten,
        amounts = [i["amount"] for i in rec["line_items"]] + [rec["subtotal"], rec["tax"],
                                                                rec["amount_before_tip"]]   # these are printed
    return list(dict.fromkeys(amounts))           # each distinct amount once


def written_found(written, text):
    """Was a handwritten value read correctly? '$34' must appear as 34 (or 34.00); '$59.96' as 59.96."""
    value = written.lstrip("$")
    if "." in value:
        return amount_found(value, text)
    return (re.search(rf"(?<![\d.,]){value}(?![\d,]|\.\d)", text) is not None
            or amount_found(f"{value}.00", text))


def read_after_label(text, label):
    """What the OCR put next to a printed label such as TIP (or on the row below, if nothing)."""
    lines = text.splitlines()
    # OCR sometimes garbles the printed label itself ("T1P", "•TIP"), so allow I/1/l/| and leading specks.
    pattern = label.replace("I", "[I1l|!]")
    for i, line in enumerate(lines):
        m = re.match(rf"[\W_]*{pattern}\b[\s:.]*(.*)", line, re.IGNORECASE)
        if m:
            rest = m.group(1).strip()
            if not rest and i + 1 < len(lines) and not re.match(r"\s*(TIP|TOTAL)\b", lines[i + 1], re.I):
                rest = lines[i + 1].strip()
            return rest
    return ""


def score(rec, text):
    t = normalize_numbers(text)
    amounts = printed_amounts(rec)
    found = sum(amount_found(a, t) for a in amounts)
    vs = vendor_score(rec["vendor"], text)
    result = dict(vendor_match=vs, vendor_found=vs >= 0.85, date_found=date_found(rec["date"], text),
                  total_found=amount_found(rec["total"], t), amounts_found=found, amounts_total=len(amounts))
    if "total_written" in rec:
        result.update(total_found=written_found(rec["total_written"], t),
                      tip_found=written_found(rec["tip_written"], t),
                      tip_read=read_after_label(text, "TIP"), total_read=read_after_label(text, "TOTAL"))
    return result


# --------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="OCR and score the synthetic receipts.")
    parser.add_argument("--set", choices=list(SETS), default="main",
                        help="main = the 34 expense receipts; handwritten = slips with handwritten tip/total")
    args = parser.parse_args()
    receipts_dir, out_dir = SETS[args.set]
    key_path = receipts_dir / "answer_key.json"
    if not key_path.exists():
        hint = " --handwritten 20" if args.set == "handwritten" else ""
        raise SystemExit(f"Run scripts/generate_receipts.py{hint} first: it creates the receipts and answer key.")
    receipts = json.loads(key_path.read_text())["receipts"]
    paths = [receipts_dir / r["file"] for r in receipts]

    tess = find_tesseract()
    texts = {"tesseract": {}, "vision": {}, "vision_no_correction": {}}
    print(f"Tesseract on {len(paths)} receipts...")
    for p in paths:
        texts["tesseract"][p.name] = run_tesseract(tess, p)
    for engine, correction in [("vision", True), ("vision_no_correction", False)]:
        print(f"Apple Vision ({'correction on' if correction else 'correction off'})...")
        for path, item in run_vision(paths, correction).items():
            texts[engine][Path(path).name] = vision_rows(item)

    rows = []
    for engine in ENGINES:
        folder = out_dir / engine
        folder.mkdir(parents=True, exist_ok=True)
        for rec in receipts:
            text = texts[engine].get(rec["file"], "")
            (folder / rec["file"].replace(".jpg", ".txt")).write_text(text + "\n")
            rows.append(dict(receipt_id=rec["receipt_id"], file=rec["file"], style=rec["style"],
                             format=rec["format"], category=rec["category"], engine=engine,
                             **score(rec, text)))
    if args.set == "handwritten":
        handwritten_summary(receipts, rows, out_dir)
        return

    with open(out_dir / "scores.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # ---- Summary ----
    def summary(subset):
        n = len(subset)
        amounts = sum(r["amounts_found"] for r in subset) / sum(r["amounts_total"] for r in subset)
        return (f"{sum(r['vendor_found'] for r in subset) / n:6.0%} {sum(r['date_found'] for r in subset) / n:6.0%} "
                f"{sum(r['total_found'] for r in subset) / n:6.0%} {amounts:8.0%}")

    styles = ["clean", "scan", "photo"]
    print(f"\nWhat the OCR text captured ({len(receipts)} receipts: "
          + ", ".join(f"{sum(r['style'] == s for r in receipts)} {s}" for s in styles) + ")")
    print(f"  {'engine':<22} {'vendor':>6} {'date':>6} {'total':>6} {'amounts':>8}")
    for e in ENGINES:
        print(f"  {e:<22} {summary([r for r in rows if r['engine'] == e])}")
    for s in styles:
        print(f"\n  {s} receipts")
        for e in ENGINES:
            print(f"  {e:<22} {summary([r for r in rows if r['engine'] == e and r['style'] == s])}")
    print(f"\nText files: {out_dir}/<engine>/   Details: {out_dir / 'scores.csv'}")


def handwritten_summary(receipts, rows, out_dir):
    with open(out_dir / "scores.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    n = len(receipts)
    print(f"\nHandwritten tip and total, {n} slips (printed amounts shown for comparison)")
    print(f"  {'engine':<22} {'tip':>6} {'total':>6} {'printed amounts':>16}")
    for e in ENGINES:
        sub = [r for r in rows if r["engine"] == e]
        printed = sum(r["amounts_found"] for r in sub) / sum(r["amounts_total"] for r in sub)
        print(f"  {e:<22} {sum(r['tip_found'] for r in sub) / n:6.0%} {sum(r['total_found'] for r in sub) / n:6.0%}"
              f" {printed:16.0%}")
    by = {(r["file"], r["engine"]): r for r in rows}
    print(f"\n  {'slip':<6} {'look':<6} {'written tip':>11} {'written total':>13} | "
          f"{'Tesseract read':<24} | {'Vision read (no correction)':<24}")
    for rec in receipts:
        t, v = by[(rec["file"], "tesseract")], by[(rec["file"], "vision_no_correction")]
        def show(r):
            mark = ("✓" if r["tip_found"] else "✗") + ("✓" if r["total_found"] else "✗")
            return f"{mark} {r['tip_read'][:9]!r:>11} {r['total_read'][:9]!r:>11}"
        tip = rec["tip_written"] + (f" (was {rec['tip_crossed_out']})" if rec["tip_crossed_out"] else "")
        print(f"  {rec['receipt_id']:<6} {rec['style']:<6} {tip:>11} {rec['total_written']:>13} | {show(t):<24} | {show(v)}")
    print(f"\nText files: {out_dir}/<engine>/   Details: {out_dir / 'scores.csv'}")


if __name__ == "__main__":
    main()

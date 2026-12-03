"""End-to-end check: draw a receipt, OCR it with Tesseract, find the facts.

Slower than the other tests (about a second) and needs Tesseract installed,
so it is skipped automatically on machines without it.
"""

import random
import shutil
from pathlib import Path

import pytest

import generate_receipts as receipts
from ocr_receipts import amount_found, normalize_numbers, run_tesseract, vendor_score

TESSERACT = shutil.which("tesseract") or "/opt/homebrew/bin/tesseract"
needs_tesseract = pytest.mark.skipif(not Path(TESSERACT).exists(), reason="Tesseract is not installed")


@needs_tesseract
def test_tesseract_reads_a_clean_receipt(tmp_path):
    rng = random.Random(7)
    rec = receipts.build_office(rng, receipts.date(2026, 2, 17))
    img = receipts.render_doc(rec["doc"], rng)
    path = tmp_path / "receipt.png"
    img.save(path)

    text = run_tesseract(TESSERACT, path)

    assert vendor_score(rec["vendor"], text) >= 0.85
    assert amount_found(rec["total"], normalize_numbers(text))

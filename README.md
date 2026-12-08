# Document Intelligence Platform

[![tests](https://github.com/ddo-personal/document-intelligence-ocr/actions/workflows/tests.yml/badge.svg)](https://github.com/ddo-personal/document-intelligence-ocr/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An OCR pipeline that extracts structured data from scanned forms and business receipts, including handwriting, measured against an answer key. It covers the full loop: generating realistic test documents with an answer key, running OCR, improving the pipeline step by step, and measuring every change against ground truth.

**Headline results:**
- **Healthcare intake forms** (tilted, grainy scans with handwritten fields): the final pipeline reads **84% of field values exactly right** (91% of typed fields) and **100% of checkboxes**, up from a 69% full-page OCR baseline that was scored more leniently.
- **Expense receipts** (scans and phone photos): Apple Vision OCR captured the **total on 34 of 34 receipts** and 166 of 167 printed amounts, where Tesseract found only 57% of totals on phone photos. On slips with a **handwritten tip and total**, Vision read 19 of 20 tips and 20 of 20 totals.

> All documents are **synthetic**. No real patients and no real personal data. See [Data policy](#data-policy).

---

## Results

### Part 1: Healthcare intake forms

Measured on 5 scanned forms (134 text fields with a value: 47 typed, 87 handwritten) against an automatically generated answer key.

| Step | What changed | Exact match |
|---|---|---|
| 1. Baseline | Tesseract on the whole page | 69%\* |
| 2. Image clean-up | Deskew, denoise, binarize | 68%\* (no gain) |
| 3. Zonal OCR | Read each field separately using the form template, with format constraints | **77%** (typed 91%, handwritten 69%) |
| 4. Vision OCR | Apple's built-in handwriting-capable OCR on the same field crops | **80%** (handwritten 78%) |
| 5. Hybrid | Vision for handwriting (Tesseract fallback), Tesseract for typed | **84%** (typed 91%, handwritten 80%) |

\* Steps 1–2 only checked whether the value appeared *anywhere* on the page. Steps 3–5 require the value to come from the **correct field**, which is the stricter test that real extraction needs.

Also:
- **Checkboxes:** 10/10, read by measuring ink inside each box (OCR engines can't read X marks).
- **Deskew accuracy:** the detected tilt was within **0.02°** of the true tilt on every form.
- **Blank fields:** the one intentionally blank field was correctly returned as blank, with no invented value.

**Visual comparison report:** `scripts/make_ocr_report.py` builds a single HTML page per form. The scan is on one side; on the other, every field shows the crop the OCR saw, the correct value, and each engine's answer, color-coded (exact / close / missed) with wrong or missing characters highlighted.

### Part 2: Business expense receipts

34 synthetic receipts from three fictional business trips plus local expenses: restaurant and café slips, hotel bills, airline e-tickets, car rentals, fuel, parking, tolls, taxis and rideshares, conference fees and office supplies. Each is a clean digital receipt (6), a tilted, grainy scan (14), or a phone photo on a table with a shadow and uneven light (14). The answer key gives every receipt's tax-style expense category, its trip, and a per-category breakdown (a hotel bill with a restaurant dinner is split into lodging and meals).

Each OCR engine read the whole receipt. The score checks whether its text contains the vendor, the date, the total, and each dollar amount printed on the receipt:

| Engine | Vendor | Date | Total | All printed amounts |
|---|---|---|---|---|
| Tesseract | 85% | 85% | 79% | 79% (132/167) |
| Apple Vision | **100%** | **100%** | **100%** | **99%** (166/167) |

How the receipt was captured mattered far more for Tesseract than for Vision:

| Totals found | Clean (6) | Scan (14) | Photo (14) |
|---|---|---|---|
| Tesseract | 100% | 93% | **57%** |
| Apple Vision | 100% | 100% | 100% |

**Handwritten tips.** A second batch of 20 restaurant card slips has the tip and total written in by hand, with varied pens, slants, "$" signs, whole-dollar tips ("34"), totals rounded up to a whole dollar, and one crossed-out tip:

| Engine | Handwritten tip | Handwritten total | Printed amounts |
|---|---|---|---|
| Tesseract | 25% | 50% | 73% |
| Apple Vision | **95%** | **100%** | 99% |

Typical errors: Tesseract read `7.00` as `F.00` and `170.16` as `Pore`. Vision read `$` as the Thai baht sign `฿` on three slips, read the crossed-out tip as `12.00- 10` (both values, with no sign which one was struck out), and missed one tip written in marker.

**AI layer (built, not yet run):** `ai_organize_receipts.py` sends each receipt's OCR text to Claude (Anthropic's LLM) and gets back structured fields: category, a per-category breakdown, tax, tip, total, trip dates and destination, and a "needs review" flag. A second request groups the receipts into trips. Python then checks the arithmetic, files the images into trip and category folders, writes an expense report, and scores it all against the answer key. So far it has only been tested with simulated responses; running it for real needs an Anthropic API key.

---

## How it works

```mermaid
flowchart LR
    A[Generate synthetic forms<br/>+ answer key] --> B[Render scan<br/>300 DPI]
    B --> C[Clean up<br/>deskew · denoise · binarize]
    C --> D[Template dropout<br/>erase labels & lines]
    D --> E[Crop each field]
    E --> F1[Tesseract<br/>typed fields]
    E --> F2[Apple Vision<br/>handwriting]
    E --> F3[Ink measurement<br/>checkboxes]
    F1 & F2 & F3 --> G[Score vs<br/>answer key]
    G --> H[HTML report]
```

1. **Synthetic data generator** (`generate_intake_forms.py`): 10 fake intake forms, 5 clean typed PDFs and 5 made to look scanned (1–2.5° tilt, grain, specks, blur, JPEG artifacts, three handwriting styles). It writes a JSON/CSV answer key at the same time, so every value is known. A fixed random seed makes it fully reproducible.
2. **Image clean-up** (`image_cleanup.py`): deskew by finding the angle where text rows line up most sharply, median-filter denoising, and Otsu binarization. Written with Pillow only.
3. **Zonal OCR** (`zonal_ocr.py`): uses the form layout as a template. It erases printed labels and underlines, crops each field, trims stray specks, and reads each crop as a single line. Character whitelists by field format (e.g. phone = digits and `()-`) cut misreads.
4. **Engine comparison** (`vision_ocr.swift`, `compare_vision_ocr.py`): a small Swift tool calls Apple's Vision framework, and the results are scored next to Tesseract on identical crops.
5. **Reporting** (`make_ocr_report.py`): a self-contained HTML report for visual review.
6. **Receipt generator** (`generate_receipts.py`): 34 expense receipts plus an answer key, drawn as narrow till slips or full-page documents, then turned into scans or perspective-warped phone photos. `--handwritten N` makes N extra slips with a handwritten tip and total.
7. **Receipt OCR** (`ocr_receipts.py`, `vision_ocr_page.swift`): runs Tesseract and Vision on whole receipts. On tilted photos, Vision returns each piece of text separately, so the script measures the slant and straightens positions before rebuilding rows. That keeps each label next to its amount.
8. **AI organizer** (`ai_organize_receipts.py`): Claude turns the OCR text into categorized, grouped expense records, with code-side arithmetic checks and scoring (see above).

---

## What I learned

- **Measure before and after every change.** Image clean-up looked great but didn't improve accuracy: it made 9 fields exactly right and broke 10 others. Without an answer key, I would have assumed it helped.
- **Look at what the model actually sees.** My first zonal OCR run scored 13%. Viewing the crops showed three separate bugs: white patches left on gray paper, dust specks read as punctuation, and broken underline fragments. Fixing them in turn took accuracy to 27%, then 72%, then 77%.
- **"Close" isn't good enough for some data.** OCR read `(608) 555-0152` as `955-0152`, which is 93% similar but a wrong phone number. I score exact matches separately and treat near-misses as needing human review.
- **Confidence scores can't be trusted blindly.** Vision reported 100% confidence on wrong answers, including a Cyrillic `М` in a member ID.
- **Different tools for different inputs.** On the forms, Tesseract was better on typed text and Vision on handwriting, and a simple rule combining them beat both. On receipts, Vision was better at everything, and there is no fixed layout to route fields by, so a hybrid would add complexity without benefit.
- **Check the answer key too.** My first receipt scores penalized OCR for missing subtotals that are never printed on airline tickets or taxi receipts. Scoring only what is actually printed fixed numbers that were wrong for reasons that had nothing to do with OCR.
- **OCR output still needs interpreting.** Vision read a crossed-out tip as `12.00- 10`. Every character is right, but deciding which number counts takes context: the receipt's own arithmetic (amount + tip = total) settles it. That is the job of the AI layer.
- **Tests make changes safe.** 53 automated tests check the scoring rules, the answer keys and deskewing. I confirmed they catch real bugs by breaking the tilt correction on purpose and watching the tests fail.

---

## Limitations

- **Synthetic, template-aligned forms.** The layout is known exactly, and deskewing aligns pages perfectly. Real scans also shift and stretch, so they would need an alignment (registration) step.
- **Small sample.** 5 scanned forms. The hybrid rule was chosen after seeing these results, so the score on new forms may be a little lower. A fresh batch with a different seed would be a fair check.
- **macOS only** for now: page rendering uses `sips`, and handwriting OCR uses Apple's Vision framework.
- **Real handwriting is harder.** On one real handwritten note (not included in this repository), Vision read 72% of words and Tesseract 4%.
- **Receipts are a best case.** They are drawn with crisp computer fonts. Real receipts fade, crumple and curl, so Vision's near-perfect receipt score would likely drop on real ones.
- **The AI layer is untested against the real API.** Its code is covered by tests using simulated responses, but its accuracy hasn't been measured yet.

---

## Tech stack

Python · Tesseract OCR · Apple Vision (Swift) · Pillow · ReportLab · Anthropic Claude API · pytest · Git

**Skills:** OCR, image pre-processing, synthetic test data generation, evaluation against ground truth, error analysis, LLM structured extraction, automated testing, data privacy practices.

---

## Running it

Requires macOS, Python 3.9+, and [Homebrew](https://brew.sh).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
brew install tesseract

.venv/bin/python scripts/generate_intake_forms.py   # 10 synthetic forms + answer key
.venv/bin/python scripts/ocr_scanned_forms.py       # full-page OCR, with/without clean-up
.venv/bin/python scripts/zonal_ocr.py               # field-by-field OCR
.venv/bin/python scripts/compare_vision_ocr.py      # Tesseract vs Vision vs hybrid
.venv/bin/python scripts/make_ocr_report.py --form 8

.venv/bin/python scripts/generate_receipts.py       # 34 expense receipts + answer key
.venv/bin/python scripts/ocr_receipts.py            # Tesseract vs Vision on receipts
.venv/bin/python scripts/generate_receipts.py --handwritten 20
.venv/bin/python scripts/ocr_receipts.py --set handwritten
.venv/bin/python scripts/ai_organize_receipts.py --dry-run   # AI layer (needs an API key in .env to run for real)

.venv/bin/pytest                                     # automated tests (about 1 second)
```

Generated documents and results go to `data/` and are not committed. Every script recreates them.

---

## Project structure

```
doc-platform/
├── scripts/
│   ├── generate_intake_forms.py   # synthetic forms + answer key
│   ├── generate_receipts.py       # synthetic expense receipts + answer key
│   ├── image_cleanup.py           # deskew, denoise, binarize
│   ├── ocr_scanned_forms.py       # full-page OCR experiments
│   ├── zonal_ocr.py               # field-by-field OCR
│   ├── vision_ocr.swift           # Apple Vision OCR tool (field crops)
│   ├── vision_ocr_page.swift      # Apple Vision OCR tool (whole pages, with positions)
│   ├── compare_vision_ocr.py      # engine comparison
│   ├── make_ocr_report.py         # HTML comparison report
│   ├── ocr_receipts.py            # receipt OCR + scoring
│   └── ai_organize_receipts.py    # AI layer: categorize, split and group receipts
├── data/                # generated locally, ignored by Git
├── src/doc_platform/    # application package (in progress)
├── tests/               # automated tests (pytest)
├── notebooks/  docs/
├── requirements.txt
└── CLAUDE.md            # working rules for the AI coding assistant
```

---

## Data policy

This project uses **only synthetic or publicly available data**. The intake forms and receipts are randomly generated:
- invented people, businesses and streets
- phone numbers in the 555-01xx range reserved for fiction
- emails on the reserved `example.com` domain
- no Social Security numbers and no real card numbers (only made-up last four digits)
- every document marked "SYNTHETIC TEST DOCUMENT" or "SYNTHETIC TEST RECEIPT"

Only synthetic receipt text would ever be sent to the Claude API.

Secrets would live in a local `.env` file, which Git ignores; see `.env.example`. Dataset sources are tracked in [data/README.md](data/README.md).

---

## About this project

Built to work through document AI end to end, with every change measured against ground truth. I developed it with an AI coding assistant ([Claude Code](https://claude.com/claude-code)), which is credited in the commit history. I directed the work, made the design decisions, reviewed the results, and kept the [project rules](CLAUDE.md): explain each step, never commit secrets, use only synthetic or public data.

**Next steps:** run the AI layer and measure how accurately it categorizes, splits and groups receipts; extract structured records into a database; add search and question answering over documents; and test on public scanned-document datasets.

---

## License

[MIT](LICENSE). All documents are synthetic; any resemblance to real people or businesses is coincidental.

# Document Intelligence Platform

A learning and portfolio project that extracts structured data from scanned forms, including handwriting. It covers the full loop: generating realistic test documents with an answer key, running OCR, improving the pipeline step by step, and measuring every change against ground truth.

**Headline result:** on tilted, grainy scans of healthcare intake forms with handwritten fields, the final pipeline reads **84% of field values exactly right** (91% of typed fields) and **100% of checkboxes**, up from a 69% full-page OCR baseline that was scored more leniently.

> All documents are **synthetic**. No real patients and no real personal data. See [Data policy](#data-policy).

---

## Results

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

### Visual comparison report

`scripts/make_ocr_report.py` builds a single HTML page per form. The scan is on one side; on the other, every field shows the crop the OCR saw, the correct value, and each engine's answer, color-coded (exact / close / missed) with wrong or missing characters highlighted.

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

---

## What I learned

- **Measure before and after every change.** Image clean-up looked great but didn't improve accuracy: it made 9 fields exactly right and broke 10 others. Without an answer key, I would have assumed it helped.
- **Look at what the model actually sees.** My first zonal OCR run scored 13%. Viewing the crops showed three separate bugs: white patches left on gray paper, dust specks read as punctuation, and broken underline fragments. Fixing them in turn took accuracy to 27%, then 72%, then 77%.
- **"Close" isn't good enough for some data.** OCR read `(608) 555-0152` as `955-0152`, which is 93% similar but a wrong phone number. I score exact matches separately and treat near-misses as needing human review.
- **Confidence scores can't be trusted blindly.** Vision reported 100% confidence on wrong answers, including a Cyrillic `М` in a member ID.
- **Different tools for different inputs.** Tesseract is better on typed text, and Vision on handwriting. A simple rule combining them beat both.

---

## Limitations

- **Synthetic, template-aligned forms.** The layout is known exactly, and deskewing aligns pages perfectly. Real scans also shift and stretch, so they would need an alignment (registration) step.
- **Small sample.** 5 scanned forms. The hybrid rule was chosen after seeing these results, so the score on new forms may be a little lower. A fresh batch with a different seed would be a fair check.
- **macOS only** for now: page rendering uses `sips`, and handwriting OCR uses Apple's Vision framework.
- **Real handwriting is harder.** On one real handwritten note (not included in this repository), Vision read 72% of words and Tesseract 4%.

---

## Tech stack

Python · Tesseract OCR · Apple Vision (Swift) · Pillow · ReportLab · pytest · Git

**Skills:** OCR, image pre-processing, synthetic test data generation, evaluation against ground truth, error analysis, automated testing, data privacy practices.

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
│   ├── vision_ocr.swift           # Apple Vision OCR tool
│   ├── compare_vision_ocr.py      # engine comparison
│   └── make_ocr_report.py         # HTML comparison report
├── data/                # generated locally, ignored by Git
├── src/doc_platform/    # application package (in progress)
├── tests/               # automated tests (pytest)
├── notebooks/  docs/
├── requirements.txt
└── CLAUDE.md            # working rules for the AI coding assistant
```

---

## Data policy

This project uses **only synthetic or publicly available data**. The intake forms are randomly generated:
- invented names and streets
- phone numbers in the 555-01xx range reserved for fiction
- emails on the reserved `example.com` domain
- no Social Security numbers
- every page stamped "SYNTHETIC TEST DOCUMENT"

Secrets would live in a local `.env` file, which Git ignores; see `.env.example`. Dataset sources are tracked in [data/README.md](data/README.md).

---

## About this project

Built as a hands-on way to learn document AI and good engineering habits. I developed it with an AI coding assistant ([Claude Code](https://claude.com/claude-code)), which is credited in the commit history. I directed the work, made the design decisions, reviewed the results, and kept the [project rules](CLAUDE.md): explain each step, never commit secrets, use only synthetic or public data.

**In progress: expense receipts.** `generate_receipts.py` creates 34 synthetic receipts from three fictional business trips plus local expenses. They include restaurant and gas-station slips, a hotel bill, airline e-tickets, car rentals, rideshares, tolls, conference fees and office supplies. Each is rendered as a clean digital receipt, a tilted scan, or a phone photo on a table. The answer key gives each receipt's expense category (airfare, lodging, meals, car rental, ground transport, fuel, parking and tolls, conference, office supplies), its trip, and a per-category breakdown. For example, a hotel bill that includes a restaurant dinner is split into lodging and meals. The next step is an AI layer that reads the OCR text and categorizes, groups and summarizes the receipts, scored against that key.

**Next steps:** extract structured records into a database, add search and question answering over documents, and test on public scanned-document datasets.

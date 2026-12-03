#!/usr/bin/env python3
"""
AI layer: categorize, split and group receipts with Claude, from their OCR text.

Step 1 - read each receipt (one Claude request per receipt):
    The Apple Vision OCR text goes to Claude, which returns a fixed set of fields
    (structured output): document type, vendor, dates, city, travel destination,
    expense category, a per-category breakdown (e.g. a hotel bill split into
    lodging + meals + parking), subtotal / tax / tip / total, and a needs_review
    flag when the text is unclear.
Step 2 - group (one Claude request for all receipts):
    Short summaries of every receipt go to Claude, which groups them into
    business trips and keeps everyday ("local") expenses separate.
Step 3 - check, organize and score (plain Python, no AI):
    breakdown-adds-up-to-total check, a folder per trip/category, an expense
    report CSV, and accuracy against the answer key.

Only OCR text of the synthetic receipts is sent to the API: no images, no real data.
Each Claude response is saved, so running the script again re-uses it instead of
paying again (use --fresh to redo).

Setup:
  1. Create an API key at console.anthropic.com and put it in .env:
       ANTHROPIC_API_KEY=sk-ant-...
  2. Run OCR first: .venv/bin/python scripts/ocr_receipts.py

Usage (from the project folder):
  .venv/bin/python scripts/ai_organize_receipts.py --dry-run     # show what would be sent, no API call
  .venv/bin/python scripts/ai_organize_receipts.py --limit 3     # try 3 receipts first
  .venv/bin/python scripts/ai_organize_receipts.py               # all receipts + grouping

Output (ignored by Git):
  data/processed/ai_receipts/responses/   saved Claude responses (one per receipt + grouping)
  data/processed/ai_receipts/receipts.json, trips.json, expense_report.csv
  data/processed/ai_receipts/organized/<trip>/<category>/receipt_NN.jpg
"""

import argparse
import csv
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECEIPTS_DIR = ROOT / "data" / "samples" / "receipts"
OCR_DIR = ROOT / "data" / "processed" / "receipts_ocr" / "vision_no_correction"
OUT_DIR = ROOT / "data" / "processed" / "ai_receipts"
RESPONSES_DIR = OUT_DIR / "responses"

MODEL = "claude-opus-5-5"
PRICE_IN, PRICE_OUT = 4.00, 20.00          # US$ per million tokens (Claude Opus 5.5)

CATEGORIES = {
    "airfare": "airline tickets, including their taxes, seat and bag fees",
    "lodging": "hotel room charges and lodging/occupancy taxes",
    "meals": "restaurants, cafes, room service and hotel restaurant charges, including tax and tip",
    "car_rental": "car rental charges, fees and taxes",
    "ground_transport": "taxi, rideshare, train, bus, shuttle",
    "fuel": "gasoline / fuel",
    "parking_tolls": "parking (garages, lots, hotel parking) and road/bridge tolls",
    "conference": "conference, event or training registration fees",
    "office_supplies": "office supplies and small equipment",
}
DOC_TYPES = ["restaurant_receipt", "cafe_receipt", "hotel_folio", "airline_ticket", "car_rental_receipt",
             "fuel_receipt", "parking_receipt", "toll_receipt", "rideshare_receipt", "taxi_receipt",
             "transit_ticket", "conference_registration", "retail_receipt", "other"]

# --------------------------------------------------------------------------
# Prompts and output shapes
# --------------------------------------------------------------------------
EXTRACT_SYSTEM = """You turn receipts into entries for a US business expense report.

You receive the OCR text of one receipt. OCR text can contain mistakes: misread
characters, a stray symbol in place of "$", words split across lines, and on
handwritten card slips both a crossed-out value and its correction. Read it the
way an experienced bookkeeper would, and use the receipt's own arithmetic to
settle unclear numbers.

Expense categories:
""" + "\n".join(f"- {k}: {v}" for k, v in CATEGORIES.items()) + """

Guidance:
- primary_category is the category of the main purchase.
- breakdown splits the total by category; its amounts must add up to the total.
  Most receipts have one line. A hotel bill usually has several (room + room tax
  as lodging, restaurant charges as meals, parking as parking_tolls). Taxes, fees
  and tips belong to the category of what they were charged on.
- transaction_date is when the purchase was made or paid: the issue or order date
  for tickets and registrations, the check-out date for a hotel, the return date
  for a car rental. service_start / service_end are the travel, stay, rental or
  event dates when the receipt shows them; otherwise use transaction_date.
- destination_city: for travel bookings (flights, events), the city traveled to.
  Otherwise the city where the purchase happened.
- On a card slip, "Amount" is before the tip; "Suggested tip" lines are only
  suggestions. If a handwritten tip or total is unclear, use tip = total - amount
  when that is consistent, and say so in review_reason.
- Set needs_review to true when you are not confident about the total, date or
  category, and explain why. Otherwise leave review_reason empty.
- Dates as YYYY-MM-DD. Money as numbers with two decimals."""

MONEY = {"type": "number"}
EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "document_type": {"type": "string", "enum": DOC_TYPES},
        "vendor": {"type": "string"},
        "transaction_date": {"type": "string"},
        "service_start": {"type": "string"},
        "service_end": {"type": "string"},
        "city": {"type": "string"},
        "state": {"type": "string"},
        "destination_city": {"type": "string"},
        "primary_category": {"type": "string", "enum": list(CATEGORIES)},
        "breakdown": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"category": {"type": "string", "enum": list(CATEGORIES)},
                               "amount": MONEY, "description": {"type": "string"}},
                "required": ["category", "amount", "description"],
                "additionalProperties": False,
            },
        },
        "subtotal": MONEY, "tax": MONEY, "tip": MONEY, "total": MONEY,
        "payment_method": {"type": "string"},
        "summary": {"type": "string"},
        "needs_review": {"type": "boolean"},
        "review_reason": {"type": "string"},
    },
    "required": ["document_type", "vendor", "transaction_date", "service_start", "service_end", "city", "state",
                 "destination_city", "primary_category", "breakdown", "subtotal", "tax", "tip", "total",
                 "payment_method", "summary", "needs_review", "review_reason"],
    "additionalProperties": False,
}

GROUP_SYSTEM = """You organize one employee's receipts into business trips for expense reports.

You receive a short summary of every receipt. Group them into trips: a trip is
travel to one destination over consecutive days. Some trip expenses are paid
before the trip (flights, conference registrations): assign them by destination
and service dates, not by purchase date. Expenses at the employee's home base
that belong to a trip (e.g. airport parking at home while away) belong to that
trip. Everything that is not part of a trip is "local".

Give each trip a short name like "Denver, Mar 9-12 2026". List every receipt id
exactly once, either in a trip or in local_receipt_ids."""

GROUP_SCHEMA = {
    "type": "object",
    "properties": {
        "home_city": {"type": "string"},
        "trips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "destination_city": {"type": "string"},
                               "start_date": {"type": "string"}, "end_date": {"type": "string"},
                               "receipt_ids": {"type": "array", "items": {"type": "string"}},
                               "reasoning": {"type": "string"}},
                "required": ["name", "destination_city", "start_date", "end_date", "receipt_ids", "reasoning"],
                "additionalProperties": False,
            },
        },
        "local_receipt_ids": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
    "required": ["home_city", "trips", "local_receipt_ids", "notes"],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------
# Talking to Claude
# --------------------------------------------------------------------------
def load_env_file():
    """Read KEY=value lines from .env into the environment (never printed)."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def make_client():
    load_env_file()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("No API key found. Add a line ANTHROPIC_API_KEY=sk-ant-... to the .env file "
                         "in the project folder (it is ignored by Git), then run this again.")
    import anthropic
    return anthropic.Anthropic()


def ask_claude(client, system, user_text, schema, effort, cache_file, fresh):
    """One structured-output request. Saves the response; re-uses a saved one unless --fresh."""
    if cache_file.exists() and not fresh:
        return json.loads(cache_file.read_text())
    import anthropic
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user_text}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            # If the model declines (unlikely here), the API retries on a fallback model automatically.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        raise SystemExit("The API key was rejected. Check the ANTHROPIC_API_KEY line in .env.")
    except anthropic.APIStatusError as e:
        return {"error": f"API error {e.status_code}: {e.message}"}
    except anthropic.APIConnectionError:
        return {"error": "Network error: could not reach the API."}

    usage = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}
    if response.stop_reason != "end_turn":
        result = {"error": f"stopped early: {response.stop_reason}", "usage": usage}
    else:
        text = next(b.text for b in response.content if b.type == "text")
        result = {"output": json.loads(text), "usage": usage, "model": response.model}
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(result, indent=2))
    return result


# --------------------------------------------------------------------------
# Checks, scoring and output
# --------------------------------------------------------------------------
def money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"))


def arithmetic_problems(ext):
    problems = []
    total = money(ext["total"])
    split = sum(money(b["amount"]) for b in ext["breakdown"])
    if split != total:
        problems.append(f"breakdown adds up to {split}, total is {total}")
    if money(ext["subtotal"]) and money(ext["subtotal"]) + money(ext["tax"]) + money(ext["tip"]) != total:
        problems.append("subtotal + tax + tip does not equal total")
    return problems


def score_receipts(key, extracted):
    rows = []
    for rec in key:
        ext = extracted.get(rec["receipt_id"])
        if not ext:
            continue
        true_split = {c: money(v) for c, v in rec["breakdown"].items()}
        ai_split = {}
        for b in ext["breakdown"]:
            ai_split[b["category"]] = ai_split.get(b["category"], Decimal(0)) + money(b["amount"])
        rows.append(dict(
            receipt_id=rec["receipt_id"], style=rec["style"], vendor=rec["vendor"],
            true_category=rec["category"], ai_category=ext["primary_category"],
            category_ok=rec["category"] == ext["primary_category"],
            true_total=str(money(rec["total"])), ai_total=str(money(ext["total"])),
            total_ok=money(rec["total"]) == money(ext["total"]),
            date_ok=rec["date"] == ext["transaction_date"],
            breakdown_ok=true_split == ai_split,
            needs_review=ext["needs_review"], review_reason=ext["review_reason"],
            arithmetic=("; ".join(arithmetic_problems(ext)) or "ok"),
        ))
    return rows


def score_trips(key, grouping):
    """Match each AI trip to the true trip it overlaps most, then count receipts placed correctly."""
    truth = {r["receipt_id"]: r["trip"] for r in key}
    placed = {rid: "local" for rid in grouping["local_receipt_ids"]}
    names = {}
    for i, trip in enumerate(grouping["trips"]):
        overlap = {}
        for rid in trip["receipt_ids"]:
            overlap[truth.get(rid)] = overlap.get(truth.get(rid), 0) + 1
        names[i] = max(overlap, key=overlap.get) if overlap else None
        for rid in trip["receipt_ids"]:
            placed[rid] = names[i]
    correct = sum(placed.get(rid) == t for rid, t in truth.items())
    wrong = [(rid, truth[rid], placed.get(rid, "missing")) for rid in truth if placed.get(rid) != truth[rid]]
    return correct, len(truth), wrong


def safe_name(s):
    return "".join(c if c.isalnum() or c in " -_," else "" for c in s).strip().replace(" ", "_")


def write_outputs(key, extracted, grouping):
    by_id = {r["receipt_id"]: r for r in key}
    trip_of = {rid: "Local expenses" for rid in grouping["local_receipt_ids"]}
    for trip in grouping["trips"]:
        for rid in trip["receipt_ids"]:
            trip_of[rid] = trip["name"]

    organized = OUT_DIR / "organized"
    if organized.exists():
        shutil.rmtree(organized)
    report = []
    for rid, ext in extracted.items():
        trip = trip_of.get(rid, "Unassigned")
        folder = organized / safe_name(trip) / ext["primary_category"]
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(RECEIPTS_DIR / by_id[rid]["file"], folder / by_id[rid]["file"])
        for b in ext["breakdown"]:
            report.append(dict(trip=trip, receipt_id=rid, file=by_id[rid]["file"], date=ext["transaction_date"],
                               vendor=ext["vendor"], category=b["category"], amount=str(money(b["amount"])),
                               description=b["description"], needs_review=ext["needs_review"]))
    report.sort(key=lambda r: (r["trip"], r["date"], r["receipt_id"]))
    with open(OUT_DIR / "expense_report.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(report[0].keys()))
        w.writeheader()
        w.writerows(report)
    (OUT_DIR / "receipts.json").write_text(json.dumps(extracted, indent=2))
    (OUT_DIR / "trips.json").write_text(json.dumps(grouping, indent=2))
    return report


def print_report(report):
    trips = sorted({r["trip"] for r in report})
    cats = [c for c in CATEGORIES if any(r["category"] == c for r in report)]
    print(f"\nExpense report by trip and category (US$):")
    print(f"  {'':<28}" + "".join(f"{c[:11]:>12}" for c in cats) + f"{'TOTAL':>11}")
    for t in trips:
        rows = [r for r in report if r["trip"] == t]
        cells = [sum(money(r["amount"]) for r in rows if r["category"] == c) for c in cats]
        print(f"  {t[:28]:<28}" + "".join(f"{(str(v) if v else '-'):>12}" for v in cells)
              + f"{sum(cells):>11}")


# --------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Categorize and group receipts with Claude.")
    parser.add_argument("--limit", type=int, help="only process the first N receipts (for a test run)")
    parser.add_argument("--dry-run", action="store_true", help="show the first request; do not call the API")
    parser.add_argument("--fresh", action="store_true", help="ignore saved responses and ask Claude again")
    args = parser.parse_args()

    key = json.loads((RECEIPTS_DIR / "answer_key.json").read_text())["receipts"]
    if not OCR_DIR.exists():
        raise SystemExit("Run scripts/ocr_receipts.py first: this step reads its Vision OCR text.")
    if args.limit:
        key = key[:args.limit]
    texts = {r["receipt_id"]: (OCR_DIR / r["file"].replace(".jpg", ".txt")).read_text() for r in key}

    def extract_prompt(rid):
        return f"OCR text of receipt {rid}:\n\n{texts[rid]}"

    if args.dry_run:
        rid = key[0]["receipt_id"]
        print("=== system prompt ===\n" + EXTRACT_SYSTEM + "\n\n=== user message ===\n" + extract_prompt(rid))
        print(f"\n(Would send {len(key)} receipt requests plus 1 grouping request to {MODEL}.)")
        return

    client = make_client()
    print(f"Step 1: reading {len(key)} receipts with {MODEL}...")

    def work(rec):
        rid = rec["receipt_id"]
        return rid, ask_claude(client, EXTRACT_SYSTEM, extract_prompt(rid), EXTRACT_SCHEMA, "medium",
                               RESPONSES_DIR / f"{rid}.json", args.fresh)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(pool.map(work, key))
    errors = {rid: r["error"] for rid, r in results.items() if "error" in r}
    for rid, err in errors.items():
        print(f"  {rid}: {err}")
    extracted = {rid: r["output"] for rid, r in results.items() if "output" in r}
    if not extracted:
        raise SystemExit("No receipts were read; nothing to group.")

    print(f"Step 2: grouping {len(extracted)} receipts into trips...")
    lines = [json.dumps({"id": rid, "type": e["document_type"], "vendor": e["vendor"], "city": e["city"],
                         "state": e["state"], "destination": e["destination_city"], "date": e["transaction_date"],
                         "service": f"{e['service_start']} to {e['service_end']}", "category": e["primary_category"],
                         "total": e["total"], "summary": e["summary"]}) for rid, e in sorted(extracted.items())]
    group_cache = RESPONSES_DIR / f"grouping_{len(extracted)}.json"
    grouped = ask_claude(client, GROUP_SYSTEM, "Receipts:\n" + "\n".join(lines), GROUP_SCHEMA, "high",
                         group_cache, args.fresh)
    if "error" in grouped:
        raise SystemExit(f"Grouping failed: {grouped['error']}")
    grouping = grouped["output"]

    report = write_outputs(key, extracted, grouping)
    print_report(report)

    # ---- Scores against the answer key ----
    rows = score_receipts(key, extracted)
    with open(OUT_DIR / "scores.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    n = len(rows)
    print(f"\nAccuracy against the answer key ({n} receipts):")
    for label, k in [("category", "category_ok"), ("total", "total_ok"), ("date", "date_ok"),
                     ("category breakdown", "breakdown_ok")]:
        print(f"  {label:<20} {sum(r[k] for r in rows)}/{n}")
    correct, total, wrong = score_trips(key, grouping)
    print(f"  {'trip grouping':<20} {correct}/{total}")
    for rid, truth, got in wrong:
        print(f"    {rid}: belongs to {truth}, placed in {got}")
    for r in rows:
        if not (r["category_ok"] and r["total_ok"] and r["date_ok"] and r["breakdown_ok"]):
            print(f"  miss {r['receipt_id']} {r['vendor'][:24]:<24} category {r['ai_category']} (true {r['true_category']})"
                  f" total {r['ai_total']} (true {r['true_total']}) date_ok={r['date_ok']} breakdown_ok={r['breakdown_ok']}")
    flagged = [r for r in rows if r["needs_review"] or r["arithmetic"] != "ok"]
    print(f"\nFlagged for human review: {len(flagged)}")
    for r in flagged:
        print(f"  {r['receipt_id']}: {r['review_reason'] or r['arithmetic']}")

    used = [r["usage"] for r in list(results.values()) + [grouped] if "usage" in r]
    tin, tout = sum(u["input_tokens"] for u in used), sum(u["output_tokens"] for u in used)
    print(f"\nTokens (all saved responses): {tin:,} in, {tout:,} out "
          f"= about ${tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT:.2f}")
    print(f"Outputs: {OUT_DIR}")


if __name__ == "__main__":
    main()

"""Tests for the synthetic data generators.

The answer keys are the ground truth for every score, so they must be
internally consistent, reproducible, and obviously fake.
"""

import random
import re
from decimal import Decimal

import pytest

import generate_intake_forms as forms
import generate_receipts as receipts


# ---- Receipts -----------------------------------------------------------------
@pytest.fixture(scope="module")
def all_receipts():
    return receipts.build_all(random.Random(receipts.SEED))


def all_text(doc):
    """Every piece of printed text in a receipt layout."""
    out = []
    for line in doc.lines:
        out += [line.get(k, "") for k in ("text", "left", "right", "label", "value")]
        out += [p[0] for p in line.get("parts", [])]
    return "\n".join(str(t) for t in out if t)


def test_receipt_count_and_categories(all_receipts):
    assert len(all_receipts) == 34
    assert {r["category"] for r in all_receipts} == set(receipts.CATEGORIES)


def test_breakdowns_add_up_to_totals(all_receipts):
    for r in all_receipts:
        assert sum(Decimal(v) for v in r["breakdown"].values()) == Decimal(r["total"]), r["vendor"]
        assert set(r["breakdown"]) <= set(receipts.CATEGORIES)


def test_hotel_bills_are_split_across_categories(all_receipts):
    hotels = [r for r in all_receipts if r["format"] == "hotel_folio"]
    assert len(hotels) == 3
    for h in hotels:
        assert "lodging" in h["breakdown"] and "meals" in h["breakdown"]


def test_restaurant_totals_are_subtotal_plus_tax_plus_tip(all_receipts):
    for r in all_receipts:
        if r["category"] == "meals" and r["format"] == "thermal":
            assert Decimal(r["subtotal"]) + Decimal(r["tax"]) + Decimal(r["tip"]) == Decimal(r["total"])


def test_receipts_belong_to_known_trips_and_dates(all_receipts):
    trips = {t["id"] for t in receipts.TRIPS} | {"local"}
    for r in all_receipts:
        assert r["trip"] in trips
        assert r["date"].startswith("2026-")


def test_generation_is_reproducible(all_receipts):
    again = receipts.build_all(random.Random(receipts.SEED))
    assert [(r["vendor"], r["total"]) for r in again] == [(r["vendor"], r["total"]) for r in all_receipts]


def test_receipts_are_marked_synthetic_and_use_fictional_numbers(all_receipts):
    for r in all_receipts:
        text = all_text(r["doc"])
        assert receipts.SYNTHETIC_NOTICE in text
        for phone in re.findall(r"\(\d{3}\) \d{3}-\d{4}", text):
            assert re.search(r"555-01\d\d$", phone), phone   # 555-01xx is reserved for fiction


def test_money_rounds_half_up():
    assert receipts.D(2.675) == Decimal("2.68")       # floats would give 2.67
    assert receipts.money(Decimal("1234.5")) == "1,234.50"


def test_handwritten_slip_values_are_consistent():
    rng = random.Random(1)
    for _ in range(25):
        r = receipts.build_handwritten_slip(rng, "Chicago", receipts.date(2026, 5, 1), "Test Grill")
        assert Decimal(r["amount_before_tip"]) + Decimal(r["tip"]) == Decimal(r["total"])
        written_tip = Decimal(r["tip_written"].lstrip("$"))
        assert written_tip == Decimal(r["tip"])
        assert Decimal(r["total_written"].lstrip("$")) == Decimal(r["total"])
        assert r["tip_crossed_out"] != r["tip_written"]


def test_rendered_receipts_have_the_right_paper_width(all_receipts):
    slip = next(r for r in all_receipts if r["format"] == "thermal")
    page = next(r for r in all_receipts if r["format"] == "hotel_folio")
    assert receipts.render_doc(slip["doc"], random.Random(0)).width == 576       # till slip
    folio = receipts.render_doc(page["doc"], random.Random(0))
    assert folio.size == (1275, 1650)                                           # letter page


def test_perspective_maps_corners_back():
    dst = [(100, 120), (900, 90), (950, 1300), (80, 1350)]
    src = [(0, 0), (500, 0), (500, 800), (0, 800)]
    a, b, c, d, e, f, g, h = receipts.perspective_coeffs(dst, src)
    for (x, y), (u, v) in zip(dst, src):
        den = g * x + h * y + 1
        assert (a * x + b * y + c) / den == pytest.approx(u, abs=1e-6)
        assert (d * x + e * y + f) / den == pytest.approx(v, abs=1e-6)


# ---- Intake forms ----------------------------------------------------------------
def test_intake_patients_use_only_fictional_contact_details():
    rng = random.Random(forms.SEED)
    used = set()
    for i, last in enumerate(forms.LAST[:10]):
        p = forms.make_patient(rng, f"F-{i}", last, used)
        assert p["email"].endswith("@example.com")
        assert re.search(r"555-01\d\d$", p["phone"])
        assert re.search(r"555-01\d\d$", p["emergency_contact_phone"])
        assert p["phone"] != p["emergency_contact_phone"]
    assert len(used) == 10                            # no repeated first names


def test_intake_layout_field_keys_are_unique():
    ops, fields = forms.build_layout()
    keys = [f["key"] for f in fields]
    assert len(keys) == len(set(keys))

"""Tests for the scoring rules: how OCR output is compared with the answer key.

If these rules were wrong, every accuracy number in the README would be wrong,
so they are the most important thing to pin down.
"""

from ocr_receipts import (amount_found, date_found, normalize_numbers, printed_amounts, read_after_label,
                          vendor_score, vision_rows, written_found)
from zonal_ocr import grade, tidy


# ---- Intake-form field grading -------------------------------------------
def test_grade_ignores_case_and_spaces():
    assert grade("Jane Doe", "jane  doe")[0] == "exact"


def test_grade_one_wrong_digit_is_close_not_exact():
    # The README's example: a wrong phone number is "close" but must never count as right.
    result, similarity = grade("(608) 555-0152", "(608) 955-0152")
    assert result == "close"
    assert similarity >= 0.8


def test_grade_unrelated_text_is_missed():
    assert grade("Penicillin", "Lisinopril 10 mg")[0] == "missed"


def test_grade_blank_field_read_as_blank_is_exact():
    assert grade("", "")[0] == "exact"


def test_tidy_drops_stray_punctuation():
    assert tidy("| Harper . ;") == "Harper"
    assert tidy("~ 555-0152 _") == "555-0152"


# ---- Money -----------------------------------------------------------------
def test_normalize_numbers_joins_split_amounts_and_drops_thousands_commas():
    assert normalize_numbers("Total 1,234 . 56") == "Total 1234.56"


def test_amount_found_matches_whole_amounts_only():
    assert amount_found("40.00", "TOTAL $40.00")
    assert not amount_found("40.00", "TOTAL 140.00")      # not inside a bigger number
    assert not amount_found("40.00", "TOTAL 40.001")
    assert amount_found("96.13", "TOTAL   96.13\nVISA")


def test_amount_found_accepts_ocr_currency_symbol_mistakes():
    # Vision sometimes reads "$" as the Thai baht sign; the number is still right.
    assert amount_found("33.38", "TOTAL ฿33.38")


# ---- Vendors and dates -----------------------------------------------------
def test_vendor_score_exact_and_fuzzy():
    assert vendor_score("Juniper & Rye", "JUNIPER & RYE\n123 Alder St") == 1.0
    assert vendor_score("Steam Whistle Cafe", "Steam Whist1e Cafe") >= 0.85   # one OCR slip
    assert vendor_score("Cascadia Air", "Receipt and Itinerary") < 0.85


def test_date_found_in_any_printed_format():
    for printed in ["03/12/2026", "03/12/26", "2026-03-12", "Mar 12, 2026", "12-Mar-2026"]:
        assert date_found("2026-03-12", f"Date {printed} 17:19"), printed


def test_date_with_ocr_damage_is_not_found():
    # Real Tesseract output from this project: slashes read as 7s.
    assert not date_found("2026-03-12", "03712726 17:19")


# ---- Which amounts are printed on which receipts -----------------------------
def _receipt(fmt, category, **extra):
    rec = dict(format=fmt, category=category, line_items=[{"description": "Item", "amount": "10.00"}],
               subtotal="10.00", tax="0.80", tip="0.00", total="10.80")
    rec.update(extra)
    return rec


def test_printed_amounts_includes_subtotal_and_tax_on_restaurant_slips():
    assert set(printed_amounts(_receipt("thermal", "meals"))) == {"10.00", "0.80", "10.80"}


def test_printed_amounts_skips_calculated_tax_on_airline_tickets():
    # Airline tickets list each tax as a line item; the key's summed "tax" is never printed.
    amounts = printed_amounts(_receipt("airline", "airfare", tax="99.99"))
    assert "99.99" not in amounts


def test_printed_amounts_on_handwritten_slip_leaves_out_tip_and_total():
    rec = _receipt("thermal", "meals", tip="2.00", total="12.80", amount_before_tip="10.80",
                   total_written="12.80", tip_written="2.00")
    amounts = printed_amounts(rec)
    assert "12.80" not in amounts and "2.00" not in amounts
    assert "10.80" in amounts


# ---- Handwritten values ------------------------------------------------------
def test_written_found_whole_dollar_tip():
    assert written_found("$34", "TIP 34\nTOTAL 170.16")
    assert written_found("34", "TIP 34.00")
    assert not written_found("34", "Table 134")
    assert not written_found("34", "TOTAL 34.50")


def test_written_found_with_cents():
    assert written_found("$59.96", "TOTAL $59.96")
    assert not written_found("59.96", "TOTAL 59.86")


def test_read_after_label_tolerates_garbled_labels():
    assert read_after_label("T1P   5.00\nTOTAL   32.04", "TIP") == "5.00"
    assert read_after_label("•TIP   9.00", "TIP") == "9.00"
    assert read_after_label("TOTAL   $63.00", "TOTAL") == "$63.00"


def test_read_after_label_uses_next_line_when_value_is_below():
    assert read_after_label("TIP\n10\nTOTAL 64.02", "TIP") == "10"


def test_read_after_label_does_not_steal_the_next_label():
    assert read_after_label("TIP\nTOTAL 33.38", "TIP") == ""


# ---- Rebuilding rows from Vision's pieces -------------------------------------
def _piece(text, x, y, w, h=0.02, angle=0.0):
    return {"text": text, "box": [x, y, w, h], "angle": angle}


def test_vision_rows_joins_label_and_amount_on_a_tilted_photo():
    # Page tilted 5 degrees, right side lower. An amount ~550 px right of its label sits
    # 550 * tan(5 deg) = 48 px lower: further down than the next row's label (30 px),
    # so a plain top-to-bottom sort would pair "38.00" with "1 Coffee".
    item = {"width": 1000, "height": 1000, "lines": [
        _piece("1 Ribeye Steak", 0.10, 0.300, 0.30, angle=-5),
        _piece("38.00", 0.75, 0.348, 0.10, angle=-5),
        _piece("1 Coffee", 0.10, 0.330, 0.20, angle=-5),
        _piece("3.50", 0.75, 0.378, 0.10, angle=-5),
    ]}
    assert vision_rows(item).splitlines() == ["1 Ribeye Steak   38.00", "1 Coffee   3.50"]


def test_vision_rows_on_a_straight_page():
    item = {"width": 1000, "height": 1000, "lines": [
        _piece("Subtotal", 0.1, 0.50, 0.2), _piece("75.00", 0.8, 0.50, 0.1),
        _piece("Tax", 0.1, 0.53, 0.1), _piece("4.13", 0.8, 0.53, 0.1),
    ]}
    assert vision_rows(item).splitlines() == ["Subtotal   75.00", "Tax   4.13"]


def test_vision_rows_empty_page():
    assert vision_rows({"width": 10, "height": 10, "lines": []}) == ""

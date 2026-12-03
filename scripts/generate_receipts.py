#!/usr/bin/env python3
"""
Generate synthetic business-expense receipts as images, plus an answer key.

The story: one fictional employee (Alex Morgan, Lakeside Analytics LLC) takes
three business trips and has a few expenses at home. Each receipt belongs to a
tax-style expense category (airfare, lodging, meals, ...). Some receipts span
several categories: a hotel bill can include a restaurant dinner and parking.
The answer key records that split as a "breakdown".

Each receipt is drawn as a clean image, then made to look either:
  clean  - a digital receipt (e-mail / PDF printout)
  scan   - placed on a flatbed scanner: tilted, grainy, specks
  photo  - photographed with a phone on a table: angled, shadow, uneven light

Everything is fictional: vendor names, addresses, 555-01xx phone numbers, card
endings. Every receipt carries a "SYNTHETIC TEST RECEIPT" line.

Usage (from the project folder):
  .venv/bin/python scripts/generate_receipts.py                    # the main set of 34
  .venv/bin/python scripts/generate_receipts.py --handwritten 20   # 20 slips with handwritten tip + total

Output (ignored by Git):
  data/samples/receipts/receipt_01.jpg ... receipt_NN.jpg
  data/samples/receipts/answer_key.json
  data/samples/receipts/answer_key.csv
  data/samples/receipts_handwritten/hw_01.jpg ... + answer_key.json / .csv   (with --handwritten)
"""

import argparse
import csv
import io
import json
import math
import random
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from generate_intake_forms import HAND_FONTS, find_font

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "samples" / "receipts"
SEED = 2026

SYNTHETIC_NOTICE = "SYNTHETIC TEST RECEIPT - not a real transaction"

CATEGORIES = {
    "airfare": "Airfare (tickets, seat and bag fees)",
    "lodging": "Lodging (room and lodging taxes)",
    "meals": "Meals (restaurants, cafes, room service)",
    "car_rental": "Car rental",
    "ground_transport": "Taxi, rideshare and train",
    "fuel": "Fuel",
    "parking_tolls": "Parking and tolls",
    "conference": "Conference and registration fees",
    "office_supplies": "Office supplies",
}

TRAVELER = "Alex Morgan"
COMPANY = "Lakeside Analytics LLC"
COMPANY_CARD = ("VISA", "4417")
PERSONAL_CARD = ("MASTERCARD", "0938")

# Real cities, fictional businesses. Tax rates are rough, for realism only.
LOCATIONS = {
    "Madison": dict(state="WI", area="608", zip3="537", sales=0.055, lodging=0.155, airport="MSN"),
    "Denver": dict(state="CO", area="303", zip3="802", sales=0.0881, lodging=0.1475, airport="DEN"),
    "Chicago": dict(state="IL", area="312", zip3="606", sales=0.1025, lodging=0.174, airport="ORD"),
    "Seattle": dict(state="WA", area="206", zip3="981", sales=0.1035, lodging=0.157, airport="SEA"),
}
HOME = "Madison"

TRIPS = [
    dict(id="T1", city="Denver", start=date(2026, 3, 9), nights=3, rental=True,
         event="Mountain States Health Data Summit"),
    dict(id="T2", city="Chicago", start=date(2026, 5, 18), nights=2, rental=False, event=None),
    dict(id="T3", city="Seattle", start=date(2026, 8, 24), nights=3, rental=True,
         event="Pacific Document AI Forum"),
]

STREETS = ["Alder St", "Juniper Ave", "Harbor Way", "Larch Blvd", "Quarry Rd", "Bramble Ln",
           "Copper St", "Fenwick Ave", "Orchard Pkwy", "Wren St", "Kestrel Dr", "Millbrook Rd"]
RESTAURANTS = ["Harborview Grill", "The Copper Kettle", "Juniper & Rye", "Saffron Table",
               "Old Mill Tavern", "Bluestem Bistro", "Lantern House Noodles", "Granite Peak Steakhouse",
               "Little Fig Trattoria", "Driftwood Fish Co.", "Prairie Smoke BBQ", "The Wren Kitchen"]
CAFES = ["Morning Lark Coffee", "Bean & Barrel", "Crumb Street Bakery", "Steam Whistle Cafe",
         "Daybreak Bagels"]
FUEL_STATIONS = ["QuickFill Fuel #2281", "Ridgeline Gas & Go", "Summit Petro", "Northway Fuel Stop"]
GARAGES = ["Civic Center Garage", "Union Square Parking", "Pine Street Parkade"]
HOTELS = {"Denver": "The Larkspur Hotel", "Chicago": "Lakeshore Crown Hotel", "Seattle": "Harbor & Pine Hotel"}
HOTEL_RESTAURANTS = {"Denver": "Ember Room", "Chicago": "The Crown Bar & Grill", "Seattle": "Tidewater Kitchen"}
AIRLINES = [("Northstar Airways", "NX", (24, 52, 110)), ("Bluewing Air", "QW", (20, 110, 160)),
            ("Cascadia Air", "ZV", (30, 105, 70))]
RENTALS = [("Summit Car Rental", (180, 40, 40)), ("Evergreen Auto Rentals", (30, 110, 60))]
OFFICE_STORES = ["Paper Trail Office Supply", "Inkwell Business Center"]
SERVERS = ["Jamie", "Priya", "Marcus", "Lena", "Tomas", "Keiko", "Dana", "Rafael", "Bea", "Owen"]

DINNER = [("Grilled Salmon", 26, 34), ("Ribeye Steak", 34, 48), ("Chicken Marsala", 22, 28),
          ("Mushroom Risotto", 19, 25), ("Caesar Salad", 11, 15), ("Crab Cakes", 16, 22),
          ("Pork Belly Tacos", 14, 18), ("Margherita Pizza", 15, 19), ("Burger & Fries", 16, 21),
          ("Shrimp Linguine", 23, 29), ("Roast Half Chicken", 21, 26)]
DRINKS = [("Iced Tea", 3, 4.5), ("Sparkling Water", 4, 6), ("Soda", 3, 4), ("Coffee", 3, 4),
          ("House Lemonade", 4, 5.5)]
DESSERTS = [("Chocolate Torte", 9, 12), ("Creme Brulee", 8, 11), ("Apple Crisp", 8, 10)]
CAFE_ITEMS = [("Latte 16oz", 4.75, 5.95), ("Drip Coffee", 2.5, 3.5), ("Blueberry Muffin", 3.25, 4.25),
              ("Breakfast Sandwich", 6.5, 8.95), ("Avocado Toast", 8, 11), ("Cappuccino", 4.25, 5.5),
              ("Bagel w/ Cream Cheese", 3.5, 4.75), ("Oatmeal", 5, 6.5)]
OFFICE_ITEMS = [("Copy Paper 10-Ream Case", 49.99, 59.99), ("Toner Cartridge Black", 79.99, 99.99),
                ("Gel Pens 12pk", 11.99, 15.99), ("File Folders 100ct", 10.99, 14.99),
                ("Sticky Notes 12pk", 8.99, 12.99), ("USB-C Cable 6ft", 14.99, 19.99),
                ("Spiral Notebooks 5pk", 9.99, 13.99), ("Label Tape 2pk", 18.99, 24.99),
                ("Binder Clips Assorted", 5.99, 8.99), ("Desk Organizer", 19.99, 29.99)]

CENT = Decimal("0.01")


def D(x):
    """Money as an exact decimal, rounded to cents."""
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def money(d):
    return f"{d:,.2f}"


def pick_price(rng, lo, hi, step=0.25):
    return D(round(rng.uniform(lo, hi) / step) * step)


def street_address(rng, city):
    loc = LOCATIONS[city]
    return (f"{rng.randint(100, 2999)} {rng.choice(STREETS)}",
            f"{city}, {loc['state']} {loc['zip3']}{rng.randint(1, 40):02d}")


def phone(rng, city):
    return f"({LOCATIONS[city]['area']}) 555-01{rng.randint(0, 99):02d}"


def card_text(card, style):
    brand, last4 = card
    if style == 0:
        return f"{brand} ************{last4}"
    if style == 1:
        return f"{brand} XXXX{last4}"
    return f"{brand} ending in {last4}"


def payment_label(card):
    return "Cash" if card is None else f"{card[0]} ending {card[1]}"


DATE_FORMATS = ["%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%b %d, %Y", "%d-%b-%Y"]


def fmt_dt(rng, dt, with_time=True):
    s = dt.strftime(rng.choice(DATE_FORMATS))
    if with_time:
        s += " " + dt.strftime(rng.choice(["%I:%M %p", "%H:%M", "%I:%M:%S %p"]))
    return s


# --------------------------------------------------------------------------
# A tiny "layout language": a receipt is a list of lines, drawn top to bottom.
# --------------------------------------------------------------------------
class Doc:
    def __init__(self, kind, min_height=0):
        self.kind = kind            # "thermal" (narrow till slip) or "page" (full-width document)
        self.min_height = min_height
        self.lines = []

    def text(self, t, align="l", bold=False, scale=1.0):
        self.lines.append(dict(kind="text", text=t, align=align, bold=bold, scale=scale))

    def center(self, t, bold=False, scale=1.0):
        self.text(t, "c", bold, scale)

    def lr(self, left, right, bold=False, scale=1.0):
        self.lines.append(dict(kind="lr", left=left, right=right, bold=bold, scale=scale))

    def cols(self, parts, bold=False):
        """parts: list of (text, x position 0..1, 'l' or 'r')."""
        self.lines.append(dict(kind="cols", parts=parts, bold=bold, scale=1.0))

    def rule(self, ch="-"):
        self.lines.append(dict(kind="rule", ch=ch))

    def gap(self, n=1.0):
        self.lines.append(dict(kind="gap", n=n))

    def band(self, t, color):
        self.lines.append(dict(kind="band", text=t, color=color))

    def hand(self, label, value, writer=None, crossed_out=None):
        """Printed label with a handwritten value (e.g. tip written in by the customer).

        writer: optional dict describing one person's handwriting (font, pen, size, slant),
                used by the handwritten batch for more varied, messier writing.
        crossed_out: optional earlier value that was struck through, with `value` written beside it.
        """
        self.lines.append(dict(kind="hand", label=label, value=value, writer=writer, crossed_out=crossed_out))


MONO_FONTS = ["Courier New.ttf", "Andale Mono.ttf", "PTMono.ttc", "Menlo.ttc"]
PAGE_FONTS = [("Arial.ttf", "Arial Bold.ttf"), ("Verdana.ttf", "Verdana Bold.ttf"),
              ("Times New Roman.ttf", "Times New Roman Bold.ttf")]


PENS = [("blue ballpoint", (30, 50, 140), 0), ("black ballpoint", (20, 20, 25), 0),
        ("black marker", (15, 15, 15), 1), ("blue gel", (20, 60, 170), 1), ("red pen", (150, 25, 30), 0)]


def make_writer(rng):
    """One customer's handwriting: the same person fills in tip and total."""
    pen, color, stroke = rng.choice(PENS)
    return dict(font=rng.choice(HAND_FONTS), pen=pen, color=color, stroke=stroke,
                scale=rng.uniform(1.3, 2.0), slant=rng.uniform(-8, 8), dollar=rng.random() < 0.4)


def draw_messy_hand(img, rng, line, writer, x0, right, baseline, size):
    """Write a value by hand: drawn on its own little sheet, tilted, then pasted onto the slip."""
    font = ImageFont.truetype(str(find_font(writer["font"])), int(size * writer["scale"]))
    parts = ([line["crossed_out"]] if line["crossed_out"] else []) + [line["value"]]
    text = "   ".join(parts)
    w = int(font.getlength(text)) + 40
    h = int(size * writer["scale"] * 2)
    sheet = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheet)
    # Some handwriting fonts (Bradley Hand) hang digits below the baseline; lift the text by
    # that amount so the ink rests on the printed line instead of being cut through by it.
    hang = max(0, font.getbbox(text, anchor="ls")[3] - 2)
    sd.text((20, h * 0.7 - hang), text, font=font, fill=writer["color"] + (255,), anchor="ls",
            stroke_width=writer["stroke"], stroke_fill=writer["color"] + (255,))
    if line["crossed_out"]:                                   # strike through the first (wrong) value
        cw = font.getlength(line["crossed_out"])
        for k in range(2):
            yy = h * 0.7 - size * writer["scale"] * rng.uniform(0.25, 0.4)
            sd.line([(14, yy + k * 5), (26 + cw, yy - 4 + k * 3)], fill=writer["color"] + (255,), width=3)
    angle = writer["slant"] + rng.uniform(-3, 3)
    sheet = sheet.rotate(angle, resample=Image.BICUBIC, expand=True)
    # Rotation turns around the sheet's centre, so the baseline (0.2*h below the centre)
    # ends up at about sheet.height/2 + 0.2*h*cos(angle) in the rotated sheet.
    rotated_baseline = sheet.height / 2 + 0.2 * h * math.cos(math.radians(angle))
    x = int(x0 + (right - x0) * rng.uniform(0.0, 0.25))
    x = min(x, int(right - sheet.width * 0.8))                # long values can run past the line
    y = int(baseline - rotated_baseline + rng.uniform(-8, 1))  # sit on or just above the line
    img.paste(sheet, (x, y), sheet)


def render_doc(doc, rng):
    """Draw a Doc onto white paper. Returns an RGB image and the fonts used."""
    if doc.kind == "thermal":
        width, margin, top = 576, 26, 50
        regular = bold = find_font(rng.choice(MONO_FONTS))
        probe = ImageFont.truetype(str(regular), 100)
        size = int((width - 2 * margin) / (probe.getlength("M" * 38) / 100))   # 38 characters per line
        ink_level = rng.randint(20, 95)                     # thermal print is often grey
        ink = (ink_level, ink_level, ink_level)
        fake_bold = True
    else:
        width, margin, top = 1275, 96, 80
        regular, bold = (find_font(f) for f in rng.choice(PAGE_FONTS))
        size = 25
        ink = (25, 25, 25)
        fake_bold = False
    hand_font = ImageFont.truetype(str(find_font(rng.choice(HAND_FONTS))), int(size * 1.5))
    hand_ink = rng.choice([(30, 50, 140), (20, 20, 25)])
    cache = {}

    def font(is_bold, scale):
        key = (is_bold and not fake_bold, scale)
        if key not in cache:
            path = bold if key[0] else regular
            cache[key] = ImageFont.truetype(str(path), int(size * scale))
        return cache[key]

    lh = size * 1.45

    def height(line):
        k = line["kind"]
        if k == "gap":
            return lh * 0.6 * line["n"]
        if k == "band":
            return lh * 2.4
        if k == "hand":
            return lh * 1.8
        if k == "rule":
            return lh * 0.8
        return lh * line.get("scale", 1.0)

    total_h = int(top + sum(height(l) for l in doc.lines) + top)
    img = Image.new("RGB", (width, max(total_h, doc.min_height)), "white")
    d = ImageDraw.Draw(img)
    y = top
    right = width - margin

    def put(x, text, f, is_bold, anchor, fill=ink):
        stroke = 1 if (is_bold and fake_bold) else 0
        d.text((x, y + lh * 0.75), text, font=f, fill=fill, anchor=anchor,
               stroke_width=stroke, stroke_fill=fill)

    for line in doc.lines:
        k = line["kind"]
        h = height(line)
        if k == "text":
            f = font(line["bold"], line["scale"])
            x = {"l": margin, "c": width / 2, "r": right}[line["align"]]
            put(x, line["text"], f, line["bold"], {"l": "ls", "c": "ms", "r": "rs"}[line["align"]])
        elif k == "lr":
            f = font(line["bold"], line["scale"])
            put(margin, line["left"], f, line["bold"], "ls")
            put(right, line["right"], f, line["bold"], "rs")
        elif k == "cols":
            f = font(line["bold"], 1.0)
            for text, pos, align in line["parts"]:
                put(margin + pos * (right - margin), text, f, line["bold"], "ls" if align == "l" else "rs")
        elif k == "rule":
            if doc.kind == "thermal":
                f = font(False, 1.0)
                n = int((right - margin) / f.getlength(line["ch"]))
                put(margin, line["ch"] * n, f, False, "ls")
            else:
                d.line([(margin, y + h / 2), (right, y + h / 2)], fill=(120, 120, 120), width=2)
        elif k == "band":
            d.rectangle([0, y, width, y + h - lh * 0.4], fill=line["color"])
            f = ImageFont.truetype(str(bold), int(size * 1.6))
            d.text((margin, y + (h - lh * 0.4) / 2), line["text"], font=f, fill="white", anchor="lm")
        elif k == "hand":
            f = font(True, 1.0)
            put(margin, line["label"], f, True, "ls")
            x0 = margin + (right - margin) * 0.45
            d.line([(x0, y + lh * 1.25), (right, y + lh * 1.25)], fill=ink, width=2)
            if line["writer"]:
                draw_messy_hand(img, rng, line, line["writer"], x0, right, y + lh * 1.15, size)
            else:
                jitter = rng.uniform(-6, 6)
                d.text((x0 + (right - x0) * rng.uniform(0.15, 0.35), y + lh * 1.15 + jitter), line["value"],
                       font=hand_font, fill=hand_ink, anchor="ls")
        y += h
    return img


# --------------------------------------------------------------------------
# Receipt builders. Each returns a dict with the receipt's facts and its Doc.
# --------------------------------------------------------------------------
def record(category, fmt, vendor, when, city, trip, items, subtotal, tax, tip, total, card, breakdown, doc,
           note=""):
    assert sum(breakdown.values()) == total, (vendor, breakdown, total)
    doc.gap(1.2)
    doc.center(SYNTHETIC_NOTICE, scale=0.75 if doc.kind == "thermal" else 0.8)
    return dict(category=category, format=fmt, vendor=vendor, date=when.date().isoformat(), city=city, trip=trip,
                line_items=[{"description": a, "amount": str(b)} for a, b in items],
                subtotal=str(subtotal), tax=str(tax), tip=str(tip), total=str(total),
                payment=payment_label(card), breakdown={k: str(v) for k, v in breakdown.items()},
                note=note, doc=doc)


def thermal_header(doc, rng, vendor, city, extra=None):
    a1, a2 = street_address(rng, city)
    doc.center(vendor, bold=True, scale=1.25)
    if extra:
        doc.center(extra)
    doc.center(a1)
    doc.center(a2)
    doc.center(phone(rng, city))
    doc.gap()


def build_restaurant(rng, city, trip, day, vendor):
    when = datetime.combine(day, time(rng.choice([12, 13, 18, 19, 20]), rng.randint(0, 59)))
    guests = rng.choice([1, 1, 2, 3])
    items = []
    for _ in range(guests):
        name, lo, hi = rng.choice(DINNER)
        items.append((name, pick_price(rng, lo, hi, 1.0)))
        name, lo, hi = rng.choice(DRINKS)
        items.append((name, pick_price(rng, lo, hi, 0.5)))
    if rng.random() < 0.4:
        name, lo, hi = rng.choice(DESSERTS)
        items.append((name, pick_price(rng, lo, hi, 1.0)))
    subtotal = sum(p for _, p in items)
    tax = D(subtotal * Decimal(str(LOCATIONS[city]["sales"])))
    amount = subtotal + tax
    tip = D(amount * Decimal(str(rng.choice([0.18, 0.2, 0.22]))))
    tip = D(round(float(tip)))                              # people round tips to whole dollars
    total = amount + tip
    card = COMPANY_CARD if rng.random() < 0.8 else PERSONAL_CARD

    doc = Doc("thermal")
    thermal_header(doc, rng, vendor, city)
    doc.text(f"Server: {rng.choice(SERVERS)}   Table {rng.randint(1, 40)}")
    doc.text(f"Check #{rng.randint(1000, 9999)}   Guests: {guests}")
    doc.text(fmt_dt(rng, when))
    doc.rule()
    for name, price in items:
        doc.lr(f"1 {name}", money(price))
    doc.rule()
    doc.lr("Subtotal", money(subtotal))
    doc.lr("Tax", money(tax))
    handwritten = rng.random() < 0.6
    if handwritten:                                         # signed card slip: tip written in by hand
        doc.lr("Amount", money(amount), bold=True)
        doc.gap()
        doc.text(card_text(card, rng.randint(0, 2)))
        doc.text(f"Auth code: {rng.randint(100000, 999999)}")
        doc.gap()
        doc.hand("TIP", money(tip))
        doc.hand("TOTAL", money(total))
        doc.gap()
        doc.text("X______________________________")
        doc.center("CUSTOMER COPY")
    else:
        doc.lr("Tip", money(tip))
        doc.lr("TOTAL", money(total), bold=True, scale=1.15)
        doc.gap()
        doc.text(card_text(card, rng.randint(0, 2)))
        doc.center("Thank you for dining with us!")
    note = "tip handwritten" if handwritten else ""
    return record("meals", "thermal", vendor, when, city, trip, items, subtotal, tax, tip, total, card,
                  {"meals": total}, doc, note)


def build_handwritten_slip(rng, city, day, vendor):
    """A signed restaurant card slip where the customer writes the tip and total by hand."""
    when = datetime.combine(day, time(rng.choice([12, 13, 18, 19, 20, 21]), rng.randint(0, 59)))
    guests = rng.choice([1, 1, 2, 2, 3, 4])
    items = []
    for _ in range(guests):
        name, lo, hi = rng.choice(DINNER)
        items.append((name, pick_price(rng, lo, hi, 1.0)))
        name, lo, hi = rng.choice(DRINKS)
        items.append((name, pick_price(rng, lo, hi, 0.5)))
    subtotal = sum(p for _, p in items)
    tax = D(subtotal * Decimal(str(LOCATIONS[city]["sales"])))
    amount = subtotal + tax
    habit = rng.choice(["percent", "percent", "round_total"])
    if habit == "round_total":                                # tip so the total is a whole dollar amount
        total = D(int(amount * Decimal("1.2")) + 1)
        tip = total - amount
    else:
        tip = D(round(float(amount) * rng.choice([0.15, 0.18, 0.2, 0.22, 0.25])))
        total = amount + tip
    card = COMPANY_CARD if rng.random() < 0.8 else PERSONAL_CARD
    writer = make_writer(rng)

    def written(value, allow_whole):
        if allow_whole and value == int(value) and rng.random() < 0.4:
            s = str(int(value))                               # "8" instead of "8.00"
        else:
            s = money(value)
        return ("$" + s) if writer["dollar"] else s

    tip_written = written(tip, allow_whole=True)
    total_written = written(total, allow_whole=False)
    crossed = None
    if rng.random() < 0.15:                                   # changed their mind about the tip
        crossed = written(tip + D(rng.choice([-3, -2, 2, 3])), allow_whole=True)

    doc = Doc("thermal")
    thermal_header(doc, rng, vendor, city)
    doc.text(f"Server: {rng.choice(SERVERS)}   Table {rng.randint(1, 40)}")
    doc.text(f"Check #{rng.randint(1000, 9999)}   Guests: {guests}")
    doc.text(fmt_dt(rng, when))
    doc.rule()
    for name, price in items:
        doc.lr(f"1 {name}", money(price))
    doc.rule()
    doc.lr("Subtotal", money(subtotal))
    doc.lr("Tax", money(tax))
    doc.lr("Amount", money(amount), bold=True)
    doc.gap()
    doc.text(card_text(card, rng.randint(0, 2)))
    doc.text(f"Auth code: {rng.randint(100000, 999999)}")
    if rng.random() < 0.5:
        doc.text("Suggested tip:")                       # printed amounts that are NOT the tip
        doc.text("  " + "  ".join(f"{p}%={money(D(amount * Decimal(p) / 100))}" for p in (18, 20, 22)))
    doc.gap()
    doc.hand("TIP", tip_written, writer, crossed_out=crossed)
    doc.hand("TOTAL", total_written, writer)
    doc.gap()
    doc.text("X______________________________")
    doc.center("MERCHANT COPY" if rng.random() < 0.5 else "CUSTOMER COPY")
    rec = record("meals", "thermal", vendor, when, city, "none", items, subtotal, tax, tip, total, card,
                 {"meals": total}, doc, note="tip and total handwritten" + ("; tip corrected" if crossed else ""))
    rec.update(amount_before_tip=str(amount), tip_written=tip_written, total_written=total_written,
               tip_crossed_out=crossed or "", tip_habit=habit,
               handwriting=dict(font=writer["font"], pen=writer["pen"], slant=round(writer["slant"], 1)))
    return rec


def build_cafe(rng, city, trip, day, vendor):
    when = datetime.combine(day, time(rng.randint(6, 9), rng.randint(0, 59)))
    items = []
    for name, lo, hi in rng.sample(CAFE_ITEMS, rng.randint(1, 3)):
        items.append((name, pick_price(rng, lo, hi, 0.05)))
    subtotal = sum(p for _, p in items)
    tax = D(subtotal * Decimal(str(LOCATIONS[city]["sales"])))
    tip = D(rng.choice([0, 1, 1.5, 2])) if rng.random() < 0.5 else D(0)
    total = subtotal + tax + tip
    card = None if rng.random() < 0.3 else COMPANY_CARD

    doc = Doc("thermal")
    thermal_header(doc, rng, vendor, city)
    doc.text(f"Order #{rng.randint(10, 999)}   Register 1")
    doc.text(fmt_dt(rng, when))
    doc.rule()
    for name, price in items:
        doc.lr(name, money(price))
    doc.rule()
    doc.lr("Subtotal", money(subtotal))
    doc.lr("Sales Tax", money(tax))
    if tip:
        doc.lr("Tip", money(tip))
    doc.lr("TOTAL", money(total), bold=True, scale=1.15)
    doc.gap()
    if card:
        doc.text(card_text(card, rng.randint(0, 2)))
        doc.text("CONTACTLESS  APPROVED")
    else:
        cash = D(int(total) + rng.choice([1, 5, 10]))
        doc.lr("Cash", money(cash))
        doc.lr("Change", money(cash - total))
    doc.center("Have a great day!")
    return record("meals", "thermal", vendor, when, city, trip, items, subtotal, tax, tip, total, card,
                  {"meals": total}, doc)


def build_fuel(rng, city, trip, day):
    vendor = rng.choice(FUEL_STATIONS)
    when = datetime.combine(day, time(rng.randint(7, 17), rng.randint(0, 59)))
    gallons = Decimal(str(round(rng.uniform(8, 14), 3)))
    per_gal = Decimal(str(round(rng.uniform(3.19, 4.29), 3)))
    total = D(gallons * per_gal)
    card = COMPANY_CARD

    doc = Doc("thermal")
    thermal_header(doc, rng, vendor, city)
    doc.text(fmt_dt(rng, when))
    doc.text(f"Pump: {rng.randint(1, 12):02d}   Trans #{rng.randint(100000, 999999)}")
    doc.rule()
    doc.lr("Product", "REGULAR UNL")
    doc.lr("Gallons", f"{gallons}")
    doc.lr("Price/Gal", f"${per_gal}")
    doc.rule()
    doc.lr("FUEL TOTAL", f"${money(total)}", bold=True, scale=1.15)
    doc.text("Fuel taxes included in price")
    doc.gap()
    doc.text(card_text(card, rng.randint(0, 2)))
    doc.text("APPROVED - THANK YOU")
    items = [(f"Regular unleaded {gallons} gal @ {per_gal}", total)]
    return record("fuel", "thermal", vendor, when, city, trip, items, total, D(0), D(0), total, card,
                  {"fuel": total}, doc)


def build_garage(rng, city, trip, day):
    vendor = rng.choice(GARAGES)
    entry = datetime.combine(day, time(rng.randint(8, 11), rng.randint(0, 59)))
    hours = rng.randint(2, 9)
    leave = entry + timedelta(hours=hours, minutes=rng.randint(0, 50))
    rate = D(rng.choice([4, 5, 6]))
    cap = D(rng.choice([28, 32, 36]))
    base = min(rate * (hours + 1), cap)
    tax_rate = rng.choice([0.0, 0.1, 0.12])
    tax = D(base * Decimal(str(tax_rate)))
    total = base + tax
    card = COMPANY_CARD

    doc = Doc("thermal")
    thermal_header(doc, rng, vendor, city, extra="PAY ON FOOT STATION 2")
    doc.text(f"Ticket #{rng.randint(100000, 999999)}")
    doc.lr("Entry", fmt_dt(rng, entry))
    doc.lr("Exit", leave.strftime("%I:%M %p"))
    mins = int((leave - entry).total_seconds() // 60)
    doc.lr("Duration", f"{mins // 60}h {mins % 60:02d}m")
    doc.rule()
    doc.lr(f"Parking @ ${rate}/hr", money(base))
    if tax:
        doc.lr("Parking tax", money(tax))
    doc.lr("TOTAL PAID", money(total), bold=True, scale=1.15)
    doc.gap()
    doc.text(card_text(card, rng.randint(0, 2)))
    doc.center("Exit within 15 minutes")
    items = [(f"Parking {hours}h", base)]
    return record("parking_tolls", "thermal", vendor, entry, city, trip, items, base, tax, D(0), total, card,
                  {"parking_tolls": total}, doc)


def build_airport_parking(rng, trip):
    city = HOME
    vendor = "Airport Economy Parking - Lot C"
    entry = datetime.combine(trip["start"], time(rng.randint(5, 7), rng.randint(0, 59)))
    days = trip["nights"] + 1
    leave = datetime.combine(trip["start"] + timedelta(days=trip["nights"]), time(rng.randint(17, 22), rng.randint(0, 59)))
    rate = D(rng.choice([9, 10, 12]))
    total = rate * days
    card = COMPANY_CARD

    doc = Doc("thermal")
    thermal_header(doc, rng, vendor, city)
    doc.text(f"Lane 3   Ticket #{rng.randint(1000000, 9999999)}")
    doc.lr("In", fmt_dt(rng, entry))
    doc.lr("Out", fmt_dt(rng, leave))
    doc.rule()
    doc.lr(f"{days} day(s) @ {money(rate)}", money(total))
    doc.lr("TOTAL", money(total), bold=True, scale=1.15)
    doc.gap()
    doc.text(card_text(card, rng.randint(0, 2)))
    doc.center("Thank you - drive safely")
    items = [(f"Economy parking {days} days", total)]
    return record("parking_tolls", "thermal", vendor, leave, city, trip["id"], items, total, D(0), D(0), total,
                  card, {"parking_tolls": total}, doc)


def build_office(rng, day):
    city = HOME
    vendor = rng.choice(OFFICE_STORES)
    when = datetime.combine(day, time(rng.randint(10, 18), rng.randint(0, 59)))
    items = []
    for name, lo, hi in rng.sample(OFFICE_ITEMS, rng.randint(2, 5)):
        qty = rng.choice([1, 1, 1, 2])
        price = D(round(rng.uniform(lo, hi)) - 0.01)
        items.append((f"{qty} x {name}" if qty > 1 else name, price * qty))
    subtotal = sum(p for _, p in items)
    tax = D(subtotal * Decimal(str(LOCATIONS[city]["sales"])))
    total = subtotal + tax
    card = COMPANY_CARD

    doc = Doc("thermal")
    thermal_header(doc, rng, vendor, city, extra=f"Store #{rng.randint(100, 999)}")
    doc.text(fmt_dt(rng, when))
    doc.text(f"Cashier: {rng.choice(SERVERS)}   Reg 02")
    doc.rule()
    for name, price in items:
        doc.text(name[:38])
        doc.lr(f"  SKU {rng.randint(100000, 999999)}", money(price))
    doc.rule()
    doc.lr("SUBTOTAL", money(subtotal))
    doc.lr(f"SALES TAX {LOCATIONS[city]['sales'] * 100:.1f}%", money(tax))
    doc.lr("TOTAL", money(total), bold=True, scale=1.15)
    doc.gap()
    doc.text(card_text(card, rng.randint(0, 2)))
    doc.text(f"ITEMS SOLD: {len(items)}")
    doc.center("Returns within 30 days with receipt")
    return record("office_supplies", "thermal", vendor, when, city, "local", items, subtotal, tax, D(0), total,
                  card, {"office_supplies": total}, doc)


def build_taxi(rng, city, trip, day, from_airport):
    vendor = "Lakeshore Cab Co."
    start = datetime.combine(day, time(rng.randint(9, 20), rng.randint(0, 59)))
    minutes = rng.randint(18, 45)
    fare = pick_price(rng, 28, 52, 0.25)
    extras = D(4) if from_airport else D(0)
    tip = D(round(float(fare) * 0.18))
    total = fare + extras + tip
    card = COMPANY_CARD

    doc = Doc("thermal")
    doc.center(vendor, bold=True, scale=1.25)
    doc.center(phone(rng, city))
    doc.gap()
    doc.lr("Cab #", str(rng.randint(100, 999)))
    doc.lr("Driver ID", str(rng.randint(10000, 99999)))
    doc.lr("Date", fmt_dt(rng, start, with_time=False))
    doc.lr("Start", start.strftime("%H:%M"))
    doc.lr("End", (start + timedelta(minutes=minutes)).strftime("%H:%M"))
    doc.lr("Miles", f"{rng.uniform(6, 19):.1f}")
    doc.rule()
    doc.lr("Fare", money(fare))
    if extras:
        doc.lr("Airport departure fee", money(extras))
    doc.lr("Tip", money(tip))
    doc.lr("TOTAL", money(total), bold=True, scale=1.15)
    doc.gap()
    doc.text(card_text(card, rng.randint(0, 2)))
    doc.center("Thank you for riding")
    items = [("Fare", fare)] + ([("Airport fee", extras)] if extras else [])
    return record("ground_transport", "thermal", vendor, start, city, trip, items, fare + extras, D(0), tip, total,
                  card, {"ground_transport": total}, doc)


def build_train(rng, city, trip, day):
    vendor = "Lakefront Transit"
    when = datetime.combine(day, time(rng.randint(13, 17), rng.randint(0, 59)))
    fare = D(5)
    card = COMPANY_CARD

    doc = Doc("thermal")
    doc.center(vendor, bold=True, scale=1.25)
    doc.center("TICKET VENDING MACHINE 14")
    doc.gap()
    doc.text(fmt_dt(rng, when))
    doc.rule()
    doc.lr("1 One-way: Downtown > Airport", "")
    doc.lr("Fare", money(fare))
    doc.lr("TOTAL", money(fare), bold=True, scale=1.15)
    doc.gap()
    doc.text(card_text(card, rng.randint(0, 2)))
    doc.center("Valid 2 hours from purchase")
    return record("ground_transport", "thermal", vendor, when, city, trip, [("One-way fare", fare)], fare, D(0),
                  D(0), fare, card, {"ground_transport": fare}, doc)


def build_rideshare(rng, city, trip, day):
    vendor = "RideLoop"
    when = datetime.combine(day, time(rng.randint(8, 21), rng.randint(0, 59)))
    miles = round(rng.uniform(2, 9), 1)
    fare = pick_price(rng, 9, 26, 0.01)
    booking = D(rng.choice([2.45, 2.95, 3.25]))
    tip = D(rng.choice([2, 3, 4, 5]))
    total = fare + booking + tip
    card = COMPANY_CARD
    a1, a2 = street_address(rng, city)
    b1, b2 = street_address(rng, city)

    doc = Doc("page")
    doc.band(vendor, (40, 40, 40))
    doc.text("Thanks for riding, Alex", bold=True, scale=1.4)
    doc.text(f"Here's your receipt for your ride on {when.strftime('%A, %B %d, %Y')}.")
    doc.gap()
    doc.text(f"Pickup   {when.strftime('%I:%M %p')}   {a1}, {a2}")
    doc.text(f"Dropoff  {(when + timedelta(minutes=rng.randint(9, 30))).strftime('%I:%M %p')}   {b1}, {b2}")
    doc.text(f"{miles} mi")
    doc.gap()
    doc.rule()
    doc.lr("Trip fare", f"${money(fare)}")
    doc.lr("Booking fee", f"${money(booking)}")
    doc.lr("Tip", f"${money(tip)}")
    doc.rule()
    doc.lr("Total", f"${money(total)}", bold=True, scale=1.3)
    doc.gap()
    doc.lr("Payment", card_text(card, 2))
    doc.gap()
    doc.text("Questions? Visit help.rideloop.example", scale=0.85)
    items = [("Trip fare", fare), ("Booking fee", booking)]
    return record("ground_transport", "rideshare", vendor, when, city, trip, items, fare + booking, D(0), tip,
                  total, card, {"ground_transport": total}, doc)


def build_airfare(rng, trip):
    city = trip["city"]
    airline, code, color = rng.choice(AIRLINES)
    bought = datetime.combine(trip["start"] - timedelta(days=rng.randint(14, 40)),
                              time(rng.randint(8, 22), rng.randint(0, 59)))
    ret = trip["start"] + timedelta(days=trip["nights"])
    base = pick_price(rng, 260, 480, 1.0) - D("0.07")
    transport_tax = D(base * Decimal("0.075"))
    segment_tax = D("5.30") * 2
    security = D("11.20")
    pfc = D("9.00")
    seat = D(rng.choice([0, 0, 29, 39]))
    items = [("Base fare", base), ("U.S. Transportation Tax", transport_tax),
             ("U.S. Flight Segment Tax (2)", segment_tax), ("September 11th Security Fee", security),
             ("Passenger Facility Charges", pfc)]
    if seat:
        items.append(("Seat selection - extra legroom", seat))
    total = sum(a for _, a in items)
    card = COMPANY_CARD
    home, dest = LOCATIONS[HOME]["airport"], LOCATIONS[city]["airport"]

    doc = Doc("page", min_height=1650)
    doc.band(airline, color)
    doc.text("Receipt and Itinerary", bold=True, scale=1.4)
    doc.gap()
    doc.cols([("Passenger:", 0, "l"), (TRAVELER.upper(), 0.3, "l")])
    doc.cols([("Confirmation code:", 0, "l"), ("".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(6)), 0.3, "l")])
    doc.cols([("Ticket number:", 0, "l"), (f"{rng.randint(100, 999)}{rng.randint(1000000000, 9999999999)}", 0.3, "l")])
    doc.cols([("Issue date:", 0, "l"), (fmt_dt(rng, bought, with_time=False), 0.3, "l")])
    doc.gap()
    doc.text("Flights", bold=True, scale=1.15)
    doc.cols([("Date", 0, "l"), ("Flight", 0.2, "l"), ("From", 0.38, "l"), ("To", 0.58, "l"), ("Class", 0.8, "l")],
             bold=True)
    doc.rule()
    for when, a, b in [(trip["start"], home, dest), (ret, dest, home)]:
        dep = time(rng.randint(6, 18), rng.choice([0, 15, 30, 45]))
        doc.cols([(when.strftime("%a %d %b"), 0, "l"), (f"{code} {rng.randint(100, 2999)}", 0.2, "l"),
                  (f"{a} {dep.strftime('%I:%M %p')}", 0.38, "l"), (b, 0.58, "l"), ("Economy", 0.8, "l")])
    doc.gap()
    doc.text("Fare breakdown", bold=True, scale=1.15)
    doc.rule()
    for desc, amt in items:
        doc.lr(desc, f"${money(amt)}")
    doc.rule()
    doc.lr("Total (USD)", f"${money(total)}", bold=True, scale=1.2)
    doc.gap()
    doc.lr("Form of payment", card_text(card, rng.randint(0, 2)))
    doc.gap()
    doc.text("This ticket is non-refundable. Changes may incur a fee plus any fare difference.", scale=0.85)
    return record("airfare", "airline", airline, bought, city, trip["id"], items, base, total - base - seat, D(0),
                  total, card, {"airfare": total}, doc, note="purchased before the trip")


def build_hotel(rng, trip):
    city = trip["city"]
    vendor = HOTELS[city]
    restaurant = HOTEL_RESTAURANTS[city]
    rate = pick_price(rng, 159, 259, 1.0)
    tax_rate = Decimal(str(LOCATIONS[city]["lodging"]))
    a1, a2 = street_address(rng, city)
    arrive, depart = trip["start"], trip["start"] + timedelta(days=trip["nights"])
    rows, lodging, meals, parking = [], D(0), D(0), D(0)
    dinner_night = rng.randrange(trip["nights"])
    for n in range(trip["nights"]):
        day = arrive + timedelta(days=n)
        tax = D(rate * tax_rate)
        rows += [(day, "Room charge", rate), (day, "Occupancy & tourism tax", tax)]
        lodging += rate + tax
        if n == dinner_night:
            amt = pick_price(rng, 38, 72, 0.01)
            rows.append((day, f"{restaurant} - charged to room", amt))
            meals += amt
        if trip["rental"]:
            amt = D(rng.choice([28, 32, 38]))
            rows.append((day, "Self parking", amt))
            parking += amt
    total = lodging + meals + parking
    card = COMPANY_CARD
    checkout = datetime.combine(depart, time(rng.randint(6, 11), rng.randint(0, 59)))

    doc = Doc("page", min_height=1650)
    doc.band(vendor, rng.choice([(90, 60, 110), (25, 60, 90), (120, 85, 40)]))
    doc.text(f"{a1}, {a2}   {phone(rng, city)}", scale=0.9)
    doc.gap()
    doc.text("GUEST FOLIO", bold=True, scale=1.4)
    doc.cols([(f"Guest: {TRAVELER}", 0, "l"), (f"Room: {rng.randint(2, 18)}{rng.randint(1, 40):02d}", 0.55, "l")])
    doc.cols([(f"Company: {COMPANY}", 0, "l"), (f"Rate: {money(rate)}", 0.55, "l")])
    doc.cols([(f"Arrival: {arrive.strftime('%m/%d/%y')}", 0, "l"),
              (f"Departure: {depart.strftime('%m/%d/%y')}", 0.55, "l")])
    doc.cols([(f"Folio No: {rng.randint(100000, 999999)}", 0, "l"), (f"Nights: {trip['nights']}", 0.55, "l")])
    doc.gap()
    doc.cols([("Date", 0, "l"), ("Description", 0.17, "l"), ("Charges", 0.82, "r"), ("Credits", 1.0, "r")], bold=True)
    doc.rule()
    for day, desc, amt in rows:
        doc.cols([(day.strftime("%m/%d/%y"), 0, "l"), (desc, 0.17, "l"), (money(amt), 0.82, "r")])
    doc.cols([(depart.strftime("%m/%d/%y"), 0, "l"), (card_text(card, 1), 0.17, "l"), (money(total), 1.0, "r")])
    doc.rule()
    doc.cols([("Total charges", 0.17, "l"), (money(total), 0.82, "r"), (money(total), 1.0, "r")], bold=True)
    doc.cols([("Balance due", 0.17, "l"), ("0.00", 1.0, "r")], bold=True)
    doc.gap()
    doc.text("Thank you for staying with us. We hope to welcome you back soon.", scale=0.9)
    items = [(f"{desc} {day.isoformat()}", amt) for day, desc, amt in rows]
    breakdown = {"lodging": lodging}
    if meals:
        breakdown["meals"] = meals
    if parking:
        breakdown["parking_tolls"] = parking
    return record("lodging", "hotel_folio", vendor, checkout, city, trip["id"], items, total, D(0), D(0), total, card,
                  breakdown, doc, note="folio includes non-lodging charges" if len(breakdown) > 1 else "")


def build_car_rental(rng, trip):
    city = trip["city"]
    vendor, color = rng.choice(RENTALS)
    days = trip["nights"]
    pickup = datetime.combine(trip["start"], time(rng.randint(9, 13), rng.randint(0, 59)))
    ret = datetime.combine(trip["start"] + timedelta(days=days), time(rng.randint(12, 16), rng.randint(0, 59)))
    daily = pick_price(rng, 48, 79, 0.01)
    tm = daily * days
    concession = D(tm * Decimal("0.1111"))
    cfc = D(6) * days
    vlf = D("1.85") * days
    tax = D((tm + concession + vlf) * Decimal(str(LOCATIONS[city]["sales"])))
    items = [(f"Time & mileage {days} days @ {money(daily)}", tm), ("Concession recovery fee 11.11%", concession),
             (f"Customer facility charge {days} days @ 6.00", cfc), (f"Vehicle license fee {days} days @ 1.85", vlf),
             ("Sales tax", tax)]
    total = sum(a for _, a in items)
    card = COMPANY_CARD
    odo = rng.randint(12000, 48000)
    miles = rng.randint(60, 240)
    airport = LOCATIONS[city]["airport"]

    doc = Doc("page", min_height=1650)
    doc.band(vendor, color)
    doc.text("RENTAL RECEIPT", bold=True, scale=1.4)
    doc.cols([("Rental agreement:", 0, "l"), (str(rng.randint(10000000, 99999999)), 0.32, "l")])
    doc.cols([("Renter:", 0, "l"), (TRAVELER, 0.32, "l")])
    doc.cols([("Vehicle class:", 0, "l"), ("Intermediate SUV or similar", 0.32, "l")])
    doc.cols([("Pickup:", 0, "l"), (f"{airport} Airport  {fmt_dt(rng, pickup)}", 0.32, "l")])
    doc.cols([("Return:", 0, "l"), (f"{airport} Airport  {fmt_dt(rng, ret)}", 0.32, "l")])
    doc.cols([("Odometer out / in:", 0, "l"), (f"{odo:,} / {odo + miles:,}   ({miles} mi, unlimited)", 0.32, "l")])
    doc.gap()
    doc.text("Charges", bold=True, scale=1.15)
    doc.rule()
    for desc, amt in items:
        doc.lr(desc, money(amt))
    doc.rule()
    doc.lr("TOTAL CHARGES (USD)", money(total), bold=True, scale=1.2)
    doc.lr("Paid", card_text(card, rng.randint(0, 2)))
    doc.gap()
    doc.text("Fuel level at return: FULL.  Thank you for renting with us.", scale=0.9)
    return record("car_rental", "car_rental", vendor, ret, city, trip["id"], items, total - tax, tax, D(0), total, card,
                  {"car_rental": total}, doc)


def build_conference(rng, trip):
    city = trip["city"]
    vendor = trip["event"]
    bought = datetime.combine(trip["start"] - timedelta(days=rng.randint(30, 60)), time(rng.randint(8, 22), rng.randint(0, 59)))
    items = [("Full conference registration (early bird)", D(rng.choice([495, 595, 695])))]
    if rng.random() < 0.6:
        items.append(("Pre-conference workshop", D(rng.choice([150, 175]))))
    total = sum(a for _, a in items)
    card = COMPANY_CARD

    doc = Doc("page")
    doc.band(vendor, (70, 45, 120))
    doc.text("Registration Confirmation & Receipt", bold=True, scale=1.3)
    doc.gap()
    doc.cols([("Order #:", 0, "l"), (f"REG-{rng.randint(100000, 999999)}", 0.28, "l")])
    doc.cols([("Order date:", 0, "l"), (fmt_dt(rng, bought), 0.28, "l")])
    doc.cols([("Attendee:", 0, "l"), (f"{TRAVELER}, {COMPANY}", 0.28, "l")])
    doc.cols([("Event dates:", 0, "l"),
              (f"{trip['start'].strftime('%B %d')} - {(trip['start'] + timedelta(days=2)).strftime('%B %d, %Y')}", 0.28, "l")])
    doc.cols([("Location:", 0, "l"), (f"{city} Convention Center", 0.28, "l")])
    doc.gap()
    doc.rule()
    for desc, amt in items:
        doc.lr(desc, f"${money(amt)}")
    doc.rule()
    doc.lr("Amount paid", f"${money(total)}", bold=True, scale=1.2)
    doc.lr("Payment method", card_text(card, 2))
    doc.gap()
    doc.text("Cancellations received 14+ days before the event are refunded less a $50 fee.", scale=0.85)
    return record("conference", "registration", vendor, bought, city, trip["id"], items, total, D(0), D(0), total, card,
                  {"conference": total}, doc, note="purchased before the trip")


def build_tolls(rng, trip):
    city = trip["city"]
    vendor = "Cascade Toll Authority"
    crossings = []
    for _ in range(rng.randint(2, 4)):
        day = trip["start"] + timedelta(days=rng.randrange(trip["nights"]))
        when = datetime.combine(day, time(rng.randint(7, 19), rng.randint(0, 59)))
        place = rng.choice(["Evergreen Bridge EB", "Evergreen Bridge WB", "Harbor Tunnel NB", "Harbor Tunnel SB"])
        crossings.append((when, place, D(rng.choice([2.25, 3.40, 4.30, 5.15]))))
    crossings.sort()
    fee = D("1.75")
    total = sum(c[2] for c in crossings) + fee
    card = COMPANY_CARD
    paid = crossings[-1][0] + timedelta(days=1)

    doc = Doc("page")
    doc.band(vendor, (20, 90, 80))
    doc.text("Pay-By-Plate Toll Receipt", bold=True, scale=1.3)
    doc.cols([("Payment date:", 0, "l"), (fmt_dt(rng, paid, with_time=False), 0.3, "l")])
    doc.cols([("Plate:", 0, "l"), (f"RENTAL {rng.randint(100, 999)}-{''.join(rng.choice('BCDFGHJKLMN') for _ in range(3))}", 0.3, "l")])
    doc.gap()
    doc.cols([("Date / time", 0, "l"), ("Location", 0.38, "l"), ("Amount", 1.0, "r")], bold=True)
    doc.rule()
    for when, place, amt in crossings:
        doc.cols([(when.strftime("%m/%d/%Y %H:%M"), 0, "l"), (place, 0.38, "l"), (money(amt), 1.0, "r")])
    doc.cols([("", 0, "l"), ("Pay-by-plate processing fee", 0.38, "l"), (money(fee), 1.0, "r")])
    doc.rule()
    doc.lr("Total paid", f"${money(total)}", bold=True, scale=1.2)
    doc.lr("Payment", card_text(card, rng.randint(0, 2)))
    items = [(f"{p} {w:%Y-%m-%d}", a) for w, p, a in crossings] + [("Processing fee", fee)]
    return record("parking_tolls", "toll_statement", vendor, paid, city, trip["id"], items, total, D(0), D(0), total,
                  card, {"parking_tolls": total}, doc)


def build_all(rng):
    restaurants = rng.sample(RESTAURANTS, len(RESTAURANTS))
    cafes = rng.sample(CAFES, len(CAFES))
    receipts = []
    for trip in TRIPS:
        city, tid, start, n = trip["city"], trip["id"], trip["start"], trip["nights"]
        days = [start + timedelta(days=i) for i in range(n + 1)]
        receipts += [build_airport_parking(rng, trip), build_airfare(rng, trip), build_hotel(rng, trip)]
        if trip["event"]:
            receipts.append(build_conference(rng, trip))
        if trip["rental"]:
            receipts += [build_car_rental(rng, trip), build_fuel(rng, city, tid, days[-1])]
        else:
            receipts += [build_taxi(rng, city, tid, days[0], from_airport=True),
                         build_rideshare(rng, city, tid, days[1]),
                         build_train(rng, city, tid, days[-1])]
        if city == "Denver":
            receipts.append(build_garage(rng, city, tid, days[1]))
        if city == "Seattle":
            receipts.append(build_tolls(rng, trip))
        receipts += [build_cafe(rng, city, tid, days[1], cafes.pop()),
                     build_restaurant(rng, city, tid, days[0], restaurants.pop()),
                     build_restaurant(rng, city, tid, days[1], restaurants.pop())]
    # Expenses at home, not part of any trip.
    receipts += [build_office(rng, date(2026, 2, 17)), build_office(rng, date(2026, 6, 30)),
                 build_restaurant(rng, HOME, "local", date(2026, 4, 22), restaurants.pop()),
                 build_cafe(rng, HOME, "local", date(2026, 7, 14), cafes.pop()),
                 build_garage(rng, HOME, "local", date(2026, 7, 14))]
    return receipts


# --------------------------------------------------------------------------
# Image effects: clean / scan / photo
# --------------------------------------------------------------------------
def add_noise(img, rng, amount):
    noise = Image.frombytes("L", img.size, rng.randbytes(img.size[0] * img.size[1])).convert(img.mode)
    return Image.blend(img, noise, amount)


def to_jpeg(img, quality):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    buf.seek(0)
    out = Image.open(buf)
    out.load()
    return out


def age_paper(img, rng, thermal):
    """Paper tint, plus fading on thermal paper (one side lighter) and a fold crease."""
    params = {}
    paper = rng.choice([(252, 250, 244), (246, 245, 240), (250, 247, 236)])
    img = ImageChops.multiply(img, Image.new("RGB", img.size, paper))
    if thermal and rng.random() < 0.5:
        strength = rng.uniform(0.25, 0.5)
        grad = Image.linear_gradient("L").rotate(rng.choice([90, -90])).resize(img.size)
        mask = grad.point(lambda p: int(p * strength))
        img = Image.composite(Image.new("RGB", img.size, paper), img, mask)
        params["faded"] = round(strength, 2)
    if thermal and rng.random() < 0.6:
        crease = Image.new("L", img.size, 255)
        y = rng.randint(img.height // 4, 3 * img.height // 4)
        ImageDraw.Draw(crease).rectangle([0, y - 2, img.width, y + 2], fill=215)
        crease = crease.filter(ImageFilter.GaussianBlur(4))
        img = ImageChops.multiply(img, crease.convert("RGB"))
        params["crease"] = True
    return img, params


def style_scan(img, rng):
    params = {}
    bed_color = (238, 238, 235)
    bed = Image.new("RGB", (1275, max(1650, img.height + 260)), bed_color)
    angle = round(rng.uniform(0.8, 3.0) * rng.choice([-1, 1]), 2)
    rotated = img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=bed_color)
    x = rng.randint(20, max(21, bed.width - rotated.width - 20))
    bed.paste(rotated, (x, rng.randint(40, 120)))
    img = bed.filter(ImageFilter.GaussianBlur(rng.uniform(0.5, 0.9)))
    img = add_noise(img, rng, rng.uniform(0.06, 0.11))
    d = ImageDraw.Draw(img)
    for _ in range(rng.randint(80, 250)):
        cx, cy, r = rng.randint(0, img.width), rng.randint(0, img.height), rng.uniform(0.4, 1.5)
        g = rng.randint(50, 140)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(g, g, g))
    if rng.random() < 0.5:
        img = img.convert("L")
        params["grayscale"] = True
    params.update(rotation_degrees=angle)
    return img, params


def solve_linear(a, b):
    """Gaussian elimination for a small square system (avoids a numpy dependency)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [m[i][n] / m[i][i] for i in range(n)]


def perspective_coeffs(dst, src):
    """Coefficients that map output points (dst) back to input points (src), for Image.transform."""
    a, b = [], []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y]); b.append(v)
    return solve_linear(a, b)


def table_background(rng, size):
    w, h = size
    kind = rng.choice(["wood", "desk", "counter"])
    if kind == "wood":
        base = (rng.randint(130, 170), rng.randint(90, 115), rng.randint(55, 75))
        bg = Image.new("RGB", size, base)
        d = ImageDraw.Draw(bg)
        y = 0
        while y < h:
            shade = rng.uniform(0.8, 1.15)
            d.rectangle([0, y, w, y + rng.randint(2, 7)], fill=tuple(int(c * shade) for c in base))
            y += rng.randint(3, 9)
        bg = bg.filter(ImageFilter.GaussianBlur(1.5))
    elif kind == "desk":
        bg = Image.new("RGB", size, (rng.randint(45, 70),) * 3)
    else:
        bg = Image.new("RGB", size, (rng.randint(190, 215), rng.randint(190, 210), rng.randint(185, 200)))
    return add_noise(bg, rng, 0.08), kind


def style_photo(img, rng):
    """Place the receipt on a table and 'photograph' it: tilt, perspective, shadow, uneven light."""
    cw, ch = (1500, 2000)
    scale = min(0.86 * ch / img.height, 0.75 * cw / img.width)
    rw, rh = img.width * scale, img.height * scale
    cx, cy = cw / 2 + rng.uniform(-60, 60), ch / 2 + rng.uniform(-40, 40)
    angle = rng.uniform(-7, 7)
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    corners = []
    for dx, dy in [(-rw / 2, -rh / 2), (rw / 2, -rh / 2), (rw / 2, rh / 2), (-rw / 2, rh / 2)]:
        x = cx + dx * cos - dy * sin + rng.uniform(-0.03, 0.03) * rw
        y = cy + dx * sin + dy * cos + rng.uniform(-0.02, 0.02) * rh
        corners.append((x, y))
    src = [(0, 0), (img.width, 0), (img.width, img.height), (0, img.height)]
    coeffs = perspective_coeffs(corners, src)
    warped = img.convert("RGBA").transform((cw, ch), Image.Transform.PERSPECTIVE, coeffs,
                                           Image.Resampling.BICUBIC, fillcolor=(0, 0, 0, 0))
    bg, kind = table_background(rng, (cw, ch))
    alpha = warped.getchannel("A")
    shadow = Image.new("L", (cw, ch), 0)
    shadow.paste(alpha.point(lambda a: int(a * 0.55)).filter(ImageFilter.GaussianBlur(16)),
                 (rng.randint(8, 22), rng.randint(12, 28)))
    bg = Image.composite(Image.new("RGB", (cw, ch), (0, 0, 0)), bg, shadow)
    bg.paste(warped, (0, 0), warped)

    # Uneven lighting: brighter near one spot, darker toward the edges.
    strength = rng.uniform(0.2, 0.4)
    big = Image.radial_gradient("L").resize((int(cw * 1.8), int(ch * 1.8)))
    ox, oy = rng.randint(0, big.width - cw), rng.randint(0, big.height - ch)
    light = big.crop((ox, oy, ox + cw, oy + ch)).point(lambda p: int(255 - p * strength))
    img = ImageChops.multiply(bg, Image.merge("RGB", [light] * 3))
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.6, 1.3)))
    img = add_noise(img, rng, rng.uniform(0.03, 0.06))
    return img, dict(rotation_degrees=round(angle, 2), background=kind, lighting=round(strength, 2))


HANDWRITTEN_DIR = ROOT / "data" / "samples" / "receipts_handwritten"
HANDWRITTEN_SEED = 4242


def make_handwritten_batch(n):
    """N restaurant slips, all with handwritten tip and total, in their own folder."""
    rng = random.Random(HANDWRITTEN_SEED)
    HANDWRITTEN_DIR.mkdir(parents=True, exist_ok=True)
    key = []
    for i in range(1, n + 1):
        city = rng.choice(list(LOCATIONS))
        day = date(2026, 1, 5) + timedelta(days=rng.randrange(330))
        rec = build_handwritten_slip(rng, city, day, rng.choice(RESTAURANTS))
        doc = rec.pop("doc")
        img = render_doc(doc, rng)
        img, effects = age_paper(img, rng, thermal=True)
        style = rng.choices(["clean", "scan", "photo"], [0.1, 0.4, 0.5])[0]
        if style == "scan":
            img, more = style_scan(img, rng)
            effects.update(more)
        elif style == "photo":
            img, more = style_photo(img, rng)
            effects.update(more)
        quality = 92 if style == "clean" else rng.randint(62, 85)
        img = to_jpeg(img, quality)
        effects["jpeg_quality"] = quality
        name = f"hw_{i:02d}.jpg"
        img.save(HANDWRITTEN_DIR / name, quality=95)
        key.append(dict(receipt_id=f"H{i:02d}", file=name, style=style, image_effects=effects, **rec))
        print(f"  {name}  {style:<5}  {rec['handwriting']['pen']:<15} tip {rec['tip_written']:>7}"
              f"  total {rec['total_written']:>8}  {rec['note']}")
    meta = dict(generator="scripts/generate_receipts.py --handwritten", seed=HANDWRITTEN_SEED,
                notice="All receipts are synthetic. Vendors, people and card numbers are fictional.",
                categories=CATEGORIES)
    (HANDWRITTEN_DIR / "answer_key.json").write_text(json.dumps(dict(meta, receipts=key), indent=2))
    cols = ["receipt_id", "file", "style", "vendor", "date", "city", "amount_before_tip", "tip", "total",
            "tip_written", "total_written", "tip_crossed_out", "tip_habit", "note"]
    with open(HANDWRITTEN_DIR / "answer_key.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in key:
            w.writerow({c: r[c] for c in cols})
    print(f"\n{n} handwritten-tip receipts written to {HANDWRITTEN_DIR}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--handwritten", type=int, metavar="N",
                        help="instead of the main set, make N restaurant slips with handwritten tip and total")
    args = parser.parse_args()
    if args.handwritten:
        make_handwritten_batch(args.handwritten)
        return

    rng = random.Random(SEED)
    receipts = build_all(rng)
    rng.shuffle(receipts)                       # file order says nothing about trip or category
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    key = []
    for i, rec in enumerate(receipts, start=1):
        doc = rec.pop("doc")
        thermal = doc.kind == "thermal"
        img = render_doc(doc, rng)
        img, effects = age_paper(img, rng, thermal)
        weights = [0.15, 0.3, 0.55] if thermal else [0.4, 0.4, 0.2]
        style = rng.choices(["clean", "scan", "photo"], weights)[0]
        if style == "scan":
            img, more = style_scan(img, rng)
            effects.update(more)
        elif style == "photo":
            img, more = style_photo(img, rng)
            effects.update(more)
        quality = 92 if style == "clean" else rng.randint(62, 85)
        img = to_jpeg(img, quality)
        effects["jpeg_quality"] = quality
        name = f"receipt_{i:02d}.jpg"
        img.save(OUT_DIR / name, quality=95)
        key.append(dict(receipt_id=f"R{i:02d}", file=name, style=style, image_effects=effects, **rec))
        print(f"  {name}  {style:<5}  {rec['category']:<16} {rec['vendor'][:30]:<30} {rec['total']:>8}")

    meta = dict(generator="scripts/generate_receipts.py", seed=SEED, traveler=TRAVELER, company=COMPANY,
                notice="All receipts are synthetic. Vendors, people and card numbers are fictional.",
                categories=CATEGORIES,
                trips=[dict(id=t["id"], city=t["city"], start=t["start"].isoformat(),
                            end=(t["start"] + timedelta(days=t["nights"])).isoformat()) for t in TRIPS]
                + [dict(id="local", city=HOME, start=None, end=None)])
    (OUT_DIR / "answer_key.json").write_text(json.dumps(dict(meta, receipts=key), indent=2))

    cols = ["receipt_id", "file", "style", "format", "category", "vendor", "date", "city", "trip",
            "subtotal", "tax", "tip", "total", "payment", "breakdown", "note"]
    with open(OUT_DIR / "answer_key.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in key:
            row = {c: r[c] for c in cols if c != "breakdown"}
            row["breakdown"] = "; ".join(f"{k}={v}" for k, v in r["breakdown"].items())
            w.writerow(row)

    # Summary: totals by category, using the per-category breakdown.
    totals = {c: Decimal(0) for c in CATEGORIES}
    for r in key:
        for c, v in r["breakdown"].items():
            totals[c] += Decimal(v)
    print(f"\n{len(key)} receipts written to {OUT_DIR}")
    print("Spending by category (from breakdowns):")
    for c, v in totals.items():
        print(f"  {CATEGORIES[c]:<42} {money(v):>10}")
    print(f"  {'TOTAL':<42} {money(sum(totals.values())):>10}")


if __name__ == "__main__":
    main()

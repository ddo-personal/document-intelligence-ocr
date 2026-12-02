#!/usr/bin/env python3
"""
Generate synthetic healthcare intake forms for testing document extraction.

ALL DATA IS FAKE. Names, addresses, IDs and medical details are random
combinations from small built-in lists. Phone numbers use the 555-01xx range
reserved for fiction, emails use the reserved example.com domain, and the
clinic, insurers and doctors are invented. No Social Security numbers.

Output (ignored by Git -- re-run this script to recreate it exactly):
  data/samples/intake_forms/
    intake_01_clean.pdf   ... intake_05_clean.pdf     typed PDFs with a real text layer
    intake_06_scanned.pdf ... intake_10_scanned.pdf   image-only "scans": tilted, grainy,
                                                       some fields in handwriting
    answer_key.json, answer_key.csv                   correct value of every field

Usage (from the project folder):
  .venv/bin/python scripts/generate_intake_forms.py
"""

import csv
import io
import json
import random
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

SEED = 42  # fixed seed -> the same forms every run
ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "samples" / "intake_forms"

PAGE_W, PAGE_H = letter  # 612 x 792 points (1 point = 1/72 inch)
RENDER_DPI = 200         # draw the "scans" at high resolution...
SCAN_DPI = 150           # ...then shrink to a typical scanner resolution

SYNTHETIC_NOTICE = "SYNTHETIC TEST DOCUMENT - All information on this form is fictional. Not a real patient."


# --------------------------------------------------------------------------
# Fonts (built into macOS)
# --------------------------------------------------------------------------
FONT_DIRS = [Path("/System/Library/Fonts/Supplemental"), Path("/System/Library/Fonts"), Path("/Library/Fonts")]


def find_font(filename):
    for folder in FONT_DIRS:
        if (folder / filename).exists():
            return folder / filename
    raise FileNotFoundError(f"Font not found: {filename}")


FONTS = {
    "label": find_font("Arial.ttf"),
    "bold": find_font("Arial Bold.ttf"),
    "value": find_font("Courier New.ttf"),  # typed answers look "filled in by computer"
}
HAND_FONTS = ["Bradley Hand Bold.ttf", "Noteworthy.ttc", "MarkerFelt.ttc"]


# --------------------------------------------------------------------------
# Fake data pools (all invented)
# --------------------------------------------------------------------------
FIRST_F = ["Avery", "Brianna", "Celeste", "Delia", "Elena", "Fiona", "Gwen", "Harper", "Imani",
           "Jolene", "Kirsten", "Lena", "Marisol", "Nadia", "Opal", "Priya", "Rosalind", "Tamsin"]
FIRST_M = ["Abel", "Bennett", "Callum", "Dorian", "Emeka", "Felix", "Gideon", "Hector", "Ivan",
           "Jasper", "Kenji", "Lorenzo", "Malik", "Nolan", "Orrin", "Rafael", "Silas", "Tobias"]
LAST = ["Ashworth", "Bellamy", "Calloway", "Delacroix", "Everhart", "Fairbanks", "Galloway",
        "Holloway", "Ingram", "Jaramillo", "Kowalczyk", "Lindqvist", "Montague", "Nakamura",
        "Okonkwo", "Pemberton", "Quintero", "Rasmussen", "Sandoval", "Thistlewood", "Underhill",
        "Whitlock", "Yarborough"]
STREETS = ["Juniper Hollow Rd", "Copperleaf Ln", "Wrenfield Ave", "Bramblewood Dr", "Lanternfly Ct",
           "Saddlebrook Way", "Mossgate St", "Harrow Glen Blvd", "Pinecrest Ter", "Quarry Bend Rd"]
# (city, state, ZIP, area code)
CITIES = [("Springfield", "IL", "62704", "217"), ("Madison", "WI", "53703", "608"),
          ("Boise", "ID", "83702", "208"), ("Dayton", "OH", "45402", "937"),
          ("Tucson", "AZ", "85701", "520"), ("Raleigh", "NC", "27601", "919"),
          ("Albany", "NY", "12207", "518"), ("Eugene", "OR", "97401", "541")]
INSURERS = [("Bluepine Health Plan", "BPH"), ("Harborlight Health", "HLH"),
            ("Quillfield Insurance", "QFI"), ("Tamarack Mutual Health", "TMH"),
            ("Silverbrook Care Plan", "SBC")]
PCPS = ["Dr. Miriam Okafor", "Dr. Theo Vance", "Dr. Lucinda Park", "Dr. Anders Holm",
        "Dr. Rosa Bettencourt", "Dr. Calvin Mercer", "Dr. Yusuf Adeyemi", "Dr. Greta Sorensen"]
REASONS = ["Annual physical exam", "Persistent cough for two weeks", "Follow-up for high blood pressure",
           "Lower back pain", "Seasonal allergy symptoms", "Knee pain after running",
           "Medication refill", "Frequent headaches", "Sore throat and fever", "Skin rash on forearm"]
MEDICATIONS = ["None", "Lisinopril 10 mg once daily", "Metformin 500 mg twice daily",
               "Atorvastatin 20 mg at bedtime", "Levothyroxine 50 mcg every morning",
               "Lisinopril 10 mg daily; Metformin 500 mg twice daily", "Sertraline 50 mg daily",
               "Albuterol inhaler as needed", "Ibuprofen 400 mg as needed for pain"]
ALLERGIES = ["No known drug allergies", "Penicillin (hives)", "Sulfa drugs (rash)", "Peanuts", "Latex",
             "Codeine (nausea); Shellfish", "Seasonal pollen", "Amoxicillin"]
EC_RELATIONSHIPS = ["Spouse", "Mother", "Father", "Sister", "Brother", "Son", "Daughter", "Friend", "Partner"]


# --------------------------------------------------------------------------
# Form layout
# Coordinates are in points, measured from the TOP-LEFT corner of the page.
# --------------------------------------------------------------------------
def build_layout():
    """Return (static_ops, fields).

    static_ops: the printed form itself (titles, labels, lines, boxes).
    fields:     where each answer goes. kind "text" or "checkbox".
    """
    ops, fields = [], []

    def text(x, y, s, font="label", size=7.5):
        ops.append(("text", x, y, s, font, size))

    def header(y, title):
        ops.append(("rect", 50, y, 512, 16, 0, 0.85))  # gray bar
        text(56, y + 12, title, "bold", 10)

    def text_field(key, label, x, y, w):
        text(x, y + 9, label)
        ops.append(("line", x, y + 30, x + w, y + 30, 0.6))
        fields.append({"key": key, "label": label, "kind": "text", "x": x + 3, "y": y + 27, "w": w - 6})

    def checkbox_field(key, label, x, y, options, spacing):
        text(x, y + 9, label)
        boxes = {}
        for i, option in enumerate(options):
            bx = x + i * spacing
            ops.append(("rect", bx, y + 16, 9, 9, 0.8, None))
            text(bx + 13, y + 24, option, "label", 9)
            boxes[option] = (bx, y + 16)
        fields.append({"key": key, "label": label, "kind": "checkbox", "boxes": boxes})

    # Title block
    text(50, 62, "MAPLEBROOK FAMILY CLINIC", "bold", 16)
    text(50, 80, "New Patient Intake Form", "label", 11)
    text(50, 93, "Fictional clinic for testing purposes  |  Tel. 555-0100")
    text(420, 62, "Form ID:", "bold", 9)
    fields.append({"key": "form_id", "label": "Form ID", "kind": "text", "x": 462, "y": 62, "w": 100})
    ops.append(("line", 50, 100, 562, 100, 1.2))

    header(108, "1. PATIENT INFORMATION")
    text_field("last_name", "Last Name", 50, 128, 190)
    text_field("first_name", "First Name", 250, 128, 170)
    text_field("middle_initial", "M.I.", 430, 128, 40)
    text_field("date_of_birth", "DOB (MM/DD/YYYY)", 480, 128, 82)
    checkbox_field("sex", "Sex", 50, 168, ["Female", "Male", "Other"], 55)
    text_field("phone", "Phone", 230, 168, 120)
    text_field("email", "Email", 360, 168, 202)
    text_field("street_address", "Street Address", 50, 208, 250)
    text_field("city", "City", 310, 208, 120)
    text_field("state", "State", 440, 208, 40)
    text_field("zip", "ZIP", 490, 208, 72)

    header(258, "2. INSURANCE")
    text_field("insurance_provider", "Insurance Provider", 50, 278, 200)
    text_field("member_id", "Member ID", 260, 278, 140)
    text_field("group_number", "Group Number", 410, 278, 152)
    text_field("policy_holder", "Policy Holder Name", 50, 318, 250)
    text_field("policy_holder_relationship", "Policy Holder Relationship to Patient", 310, 318, 252)

    header(368, "3. EMERGENCY CONTACT")
    text_field("emergency_contact_name", "Name", 50, 388, 220)
    text_field("emergency_contact_relationship", "Relationship", 280, 388, 120)
    text_field("emergency_contact_phone", "Phone", 410, 388, 152)

    header(438, "4. MEDICAL HISTORY")
    text_field("primary_care_physician", "Primary Care Physician", 50, 458, 250)
    text_field("height", "Height", 310, 458, 110)
    text_field("weight", "Weight", 430, 458, 132)
    text_field("reason_for_visit", "Reason for Visit", 50, 498, 512)
    text_field("current_medications", "Current Medications (name, dose, frequency)", 50, 538, 512)
    text_field("allergies", "Allergies", 50, 578, 512)
    checkbox_field("tobacco_use", "Tobacco Use", 50, 618, ["Never", "Former", "Current"], 60)

    header(658, "5. CONSENT AND SIGNATURE")
    text(50, 686, "I certify that the information above is accurate and complete to the best of my knowledge.")
    text(50, 696, "I authorize Maplebrook Family Clinic to use this information to provide care and process insurance claims.")
    text_field("signature", "Patient Signature", 50, 706, 300)
    text_field("signature_date", "Date (MM/DD/YYYY)", 380, 706, 182)

    text(50, 772, SYNTHETIC_NOTICE, "bold", 7.5)
    return ops, fields


# --------------------------------------------------------------------------
# Fake patient generator
# --------------------------------------------------------------------------
def fmt_date(d):
    return d.strftime("%m/%d/%Y")


def fake_phone(rng, area):
    return f"({area}) 555-01{rng.randint(0, 99):02d}"


def make_patient(rng, form_id, last_name, used_first_names):
    sex = rng.choices(["Female", "Male", "Other"], weights=[47, 47, 6])[0]
    first_pool = {"Female": FIRST_F, "Male": FIRST_M, "Other": FIRST_F + FIRST_M}[sex]
    first = rng.choice([n for n in first_pool if n not in used_first_names])  # no repeats
    used_first_names.add(first)
    last = last_name
    city, state, zip_code, area = rng.choice(CITIES)

    visit = date(2026, 1, 5) + timedelta(days=rng.randint(0, 320))
    age = rng.randint(19, 84)
    dob = date(visit.year - age, rng.randint(1, 12), rng.randint(1, 28))

    insurer, prefix = rng.choice(INSURERS)
    if rng.random() < 0.7:
        holder, holder_rel = f"{first} {last}", "Self"
    else:
        holder_rel = "Parent" if age < 26 else "Spouse"
        holder = f"{rng.choice(FIRST_F + FIRST_M)} {last}"

    ec_rel = rng.choice(EC_RELATIONSHIPS)
    ec_last = rng.choice(LAST) if ec_rel in ("Friend", "Partner") else last
    ec_first = rng.choice([n for n in FIRST_F + FIRST_M if n != first])
    phone = fake_phone(rng, area)
    ec_phone = phone
    while ec_phone == phone:
        ec_phone = fake_phone(rng, area)

    if sex == "Male" or (sex == "Other" and rng.random() < 0.5):
        inches = rng.randint(66, 75)
    else:
        inches = rng.randint(60, 70)

    email_suffix = str(rng.randint(1, 99)) if rng.random() < 0.5 else ""
    group = rng.choice([f"GRP-{rng.randint(10000, 99999)}", f"{rng.randint(100000, 999999)}"])

    return {
        "form_id": form_id,
        "last_name": last,
        "first_name": first,
        "middle_initial": rng.choice("ABCDEFGHJKLMNPRSTW") if rng.random() < 0.7 else "",  # "" = left blank
        "date_of_birth": fmt_date(dob),
        "sex": sex,
        "phone": phone,
        "email": f"{first.lower()}.{last.lower()}{email_suffix}@example.com",
        "street_address": f"{rng.randint(12, 9890)} {rng.choice(STREETS)}",
        "city": city,
        "state": state,
        "zip": zip_code,
        "insurance_provider": insurer,
        "member_id": f"{prefix}{rng.randint(100000000, 999999999)}",
        "group_number": group,
        "policy_holder": holder,
        "policy_holder_relationship": holder_rel,
        "emergency_contact_name": f"{ec_first} {ec_last}",
        "emergency_contact_relationship": ec_rel,
        "emergency_contact_phone": ec_phone,
        "primary_care_physician": rng.choice(PCPS),
        "height": f"{inches // 12}' {inches % 12}\"",
        "weight": f"{rng.randint(112, 238)} lb",
        "reason_for_visit": rng.choice(REASONS),
        "current_medications": rng.choice(MEDICATIONS),
        "allergies": rng.choice(ALLERGIES),
        "tobacco_use": rng.choices(["Never", "Former", "Current"], weights=[60, 25, 15])[0],
        "signature": f"{first} {last}",
        "signature_date": fmt_date(visit),
    }


# --------------------------------------------------------------------------
# Clean PDF (vector, with a real text layer) -- ReportLab
# ReportLab measures y from the BOTTOM of the page, so we flip: PAGE_H - y.
# --------------------------------------------------------------------------
def register_pdf_fonts():
    for name, path in FONTS.items():
        pdfmetrics.registerFont(TTFont(name, str(path)))


def fit_size(text, size, max_width, width_fn, min_size=6.0):
    """Shrink the font until the text fits on its line."""
    while size > min_size and width_fn(text, size) > max_width:
        size -= 0.5
    return size


def render_clean_pdf(path, layout, values):
    ops, fields = layout
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(f"Synthetic intake form {values['form_id']}")
    c.setAuthor("scripts/generate_intake_forms.py")
    c.setSubject(SYNTHETIC_NOTICE)

    for op in ops:
        if op[0] == "text":
            _, x, y, s, font, size = op
            c.setFont(font, size)
            c.drawString(x, PAGE_H - y, s)
        elif op[0] == "line":
            _, x1, y1, x2, y2, lw = op
            c.setLineWidth(lw)
            c.line(x1, PAGE_H - y1, x2, PAGE_H - y2)
        elif op[0] == "rect":
            _, x, y, w, h, lw, fill = op
            if fill is not None:
                c.setFillGray(fill)
                c.rect(x, PAGE_H - y - h, w, h, stroke=0, fill=1)
                c.setFillGray(0)
            else:
                c.setLineWidth(lw)
                c.rect(x, PAGE_H - y - h, w, h, stroke=1, fill=0)

    def width_fn(t, s):
        return pdfmetrics.stringWidth(t, "value", s)

    for f in fields:
        v = values[f["key"]]
        if f["kind"] == "text":
            if v:
                size = fit_size(v, 10, f["w"], width_fn)
                c.setFont("value", size)
                c.drawString(f["x"], PAGE_H - f["y"], v)
        else:
            bx, by = f["boxes"][v]
            c.setFont("bold", 9)
            c.drawString(bx + 1.6, PAGE_H - (by + 8), "X")

    c.showPage()
    c.save()


# --------------------------------------------------------------------------
# "Scanned" form (raster image) -- Pillow
# --------------------------------------------------------------------------
class ImageRenderer:
    def __init__(self, rng, hand_font_file, ink):
        self.rng = rng
        self.s = RENDER_DPI / 72  # points -> pixels
        self.hand_font_path = str(find_font(hand_font_file))
        self.ink = ink
        self._cache = {}

    def font(self, path, size_pt):
        key = (str(path), round(size_pt * 2) / 2)
        if key not in self._cache:
            self._cache[key] = ImageFont.truetype(str(path), int(round(key[1] * self.s)), index=0)
        return self._cache[key]

    def draw_static(self, img, ops):
        s, d = self.s, ImageDraw.Draw(img)
        for op in ops:
            if op[0] == "text":
                _, x, y, txt, font, size = op
                d.text((x * s, y * s), txt, font=self.font(FONTS[font], size), fill=(0, 0, 0), anchor="ls")
            elif op[0] == "line":
                _, x1, y1, x2, y2, lw = op
                d.line([(x1 * s, y1 * s), (x2 * s, y2 * s)], fill=(0, 0, 0), width=max(1, round(lw * s)))
            elif op[0] == "rect":
                _, x, y, w, h, lw, fill = op
                box = [x * s, y * s, (x + w) * s, (y + h) * s]
                if fill is not None:
                    g = int(fill * 255)
                    d.rectangle(box, fill=(g, g, g))
                else:
                    d.rectangle(box, outline=(0, 0, 0), width=max(1, round(lw * s)))

    def draw_typed(self, img, text, x, y, w):
        size = fit_size(text, 10, w, lambda t, sz: self.font(FONTS["value"], sz).getlength(t) / self.s)
        ImageDraw.Draw(img).text((x * self.s, y * self.s), text, font=self.font(FONTS["value"], size),
                                 fill=(0, 0, 0), anchor="ls")

    def draw_handwritten(self, img, text, x, y, w, base_size=None, max_shift=8.0):
        """Draw text in a handwriting font, slightly crooked and wobbly, on the baseline at (x, y)."""
        rng, s = self.rng, self.s
        dx = rng.uniform(0, max_shift)
        size = base_size or rng.uniform(12.5, 15)
        size = fit_size(text, size, w - dx, lambda t, sz: self.font(self.hand_font_path, sz).getlength(t) / s, 7)
        font = self.font(self.hand_font_path, size)

        ascent, descent = font.getmetrics()
        pad = 10
        tw, th = int(font.getlength(text)) + 2 * pad, ascent + descent + 2 * pad
        layer = Image.new("L", (tw, th), 0)
        ImageDraw.Draw(layer).text((pad, pad + ascent), text, font=font, fill=255, anchor="ls")
        layer = layer.rotate(rng.uniform(-2.5, 2.5), resample=Image.BICUBIC, expand=True)

        px = int((x + dx) * s - pad - (layer.width - tw) / 2)
        py = int((y + rng.uniform(-3, 1.5)) * s - pad - ascent - (layer.height - th) / 2)
        img.paste(Image.new("RGB", layer.size, self.ink), (px, py), layer)


def apply_scan_effects(img, rng):
    """Make a clean page image look like it went through a cheap scanner."""
    params = {}
    paper = rng.choice([(250, 247, 238), (246, 246, 243), (252, 249, 242)])
    img = ImageChops.multiply(img, Image.new("RGB", img.size, paper))

    angle = round(rng.uniform(1.0, 2.5) * rng.choice([-1, 1]), 2)
    img = img.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=paper)
    params["rotation_degrees"] = angle

    blur = round(rng.uniform(0.6, 1.1), 2)
    img = img.filter(ImageFilter.GaussianBlur(blur))
    params["blur_radius_px"] = blur

    img = img.resize((int(PAGE_W * SCAN_DPI / 72), int(PAGE_H * SCAN_DPI / 72)), Image.LANCZOS)
    params["dpi"] = SCAN_DPI

    # Grain: blend in random noise.
    grain = round(rng.uniform(0.08, 0.14), 3)
    noise = Image.frombytes("L", img.size, rng.randbytes(img.size[0] * img.size[1])).convert("RGB")
    img = Image.blend(img, noise, grain)
    params["grain"] = grain

    # Dust specks and a dark scanner-lid edge.
    d = ImageDraw.Draw(img)
    for _ in range(rng.randint(150, 400)):
        cx, cy, r = rng.randint(0, img.width), rng.randint(0, img.height), rng.uniform(0.4, 1.6)
        g = rng.randint(40, 140)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(g, g, g))
    if rng.random() < 0.6:
        edge = rng.choice(["left", "top"])
        for i in range(14):
            g = 70 + i * 12
            if edge == "left":
                d.line([(i, 0), (i, img.height)], fill=(g, g, g))
            else:
                d.line([(0, i), (img.width, i)], fill=(g, g, g))
        params["dark_edge"] = edge

    grayscale = rng.random() < 0.6
    if grayscale:
        img = img.convert("L")
    params["grayscale"] = grayscale

    # JPEG compression artifacts.
    quality = rng.randint(55, 75)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    buf.seek(0)
    img = Image.open(buf)
    img.load()
    params["jpeg_quality"] = quality
    return img, params


def render_scanned_pdf(path, layout, values, rng):
    ops, fields = layout
    hand_font = rng.choice(HAND_FONTS)                       # one "person" fills in each form
    ink = rng.choice([(28, 38, 110), (25, 25, 30)])         # blue or black pen
    r = ImageRenderer(rng, hand_font, ink)

    s = r.s
    img = Image.new("RGB", (int(PAGE_W * s), int(PAGE_H * s)), "white")
    r.draw_static(img, ops)

    # Choose which fields are handwritten (signature always is; form_id is pre-printed).
    candidates = [f["key"] for f in fields if f["key"] not in ("form_id", "signature")]
    hand_keys = set(rng.sample(candidates, k=round(len(candidates) * rng.uniform(0.45, 0.75))))
    hand_keys.add("signature")

    styles = {}
    for f in fields:
        key, v = f["key"], values[f["key"]]
        hand = key in hand_keys
        styles[key] = "handwritten" if hand else "typed"
        if f["kind"] == "text":
            if not v:
                continue
            if hand:
                r.draw_handwritten(img, v, f["x"], f["y"], f["w"],
                                   base_size=rng.uniform(17, 20) if key == "signature" else None)
            else:
                r.draw_typed(img, v, f["x"], f["y"], f["w"])
        else:
            bx, by = f["boxes"][v]
            if hand:
                r.draw_handwritten(img, "X", bx - 0.5, by + 9.5, 40, base_size=rng.uniform(11, 12.5), max_shift=1.5)
            else:
                ImageDraw.Draw(img).text(((bx + 1.6) * s, (by + 8) * s), "X",
                                         font=r.font(FONTS["bold"], 9), fill=(0, 0, 0), anchor="ls")

    img, params = apply_scan_effects(img, rng)
    params["handwriting_font"] = Path(hand_font).stem
    params["ink"] = "blue" if ink[2] > 100 else "black"
    img.save(path, "PDF", resolution=SCAN_DPI, title=f"Synthetic intake form {values['form_id']}",
             author="scripts/generate_intake_forms.py", subject=SYNTHETIC_NOTICE)
    return styles, params


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    rng = random.Random(SEED)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    register_pdf_fonts()
    layout = build_layout()
    fields = layout[1]

    last_names = rng.sample(LAST, 10)  # no two patients share a surname
    used_first_names = set()
    key_forms, csv_rows = [], []

    for n in range(1, 11):
        form_id = f"SYN-IF-{n:03d}"
        values = make_patient(rng, form_id, last_names[n - 1], used_first_names)
        if n <= 5:
            form_type, filename = "clean_typed", f"intake_{n:02d}_clean.pdf"
            render_clean_pdf(OUT_DIR / filename, layout, values)
            styles, scan = {f["key"]: "typed" for f in fields}, None
        else:
            form_type, filename = "scanned", f"intake_{n:02d}_scanned.pdf"
            styles, scan = render_scanned_pdf(OUT_DIR / filename, layout, values, rng)

        entry = {"form_id": form_id, "file": filename, "form_type": form_type,
                 "has_text_layer": form_type == "clean_typed", "scan_effects": scan, "fields": {}}
        for f in fields:
            k = f["key"]
            entry["fields"][k] = {"label": f["label"], "kind": f["kind"], "style": styles[k], "value": values[k]}
            csv_rows.append([form_id, filename, form_type, k, f["label"], f["kind"], styles[k], values[k]])
        key_forms.append(entry)
        print(f"  wrote {filename}")

    answer_key = {
        "description": "Answer key for synthetic healthcare intake forms. All data is fictional.",
        "generated_by": "scripts/generate_intake_forms.py",
        "seed": SEED,
        "notes": [
            "value is exactly what is written on the form; an empty string means the field was left blank.",
            "checkbox fields give the option that is marked with an X.",
            "style tells you whether the answer is typed or handwritten (scanned forms only have handwriting).",
            "Scanned forms are image-only PDFs: they need OCR to read.",
        ],
        "forms": key_forms,
    }
    (OUT_DIR / "answer_key.json").write_text(json.dumps(answer_key, indent=2, ensure_ascii=False))
    with open(OUT_DIR / "answer_key.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["form_id", "file", "form_type", "field", "label", "kind", "style", "value"])
        w.writerows(csv_rows)
    print(f"  wrote answer_key.json and answer_key.csv\nDone: {OUT_DIR}")


if __name__ == "__main__":
    main()

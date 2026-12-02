"""
Image clean-up steps for scanned documents, using only Pillow.

Each step takes a grayscale ("L" mode) image and returns a new one:
  deskew         straighten a tilted page
  whiten_border  paint over dark scanner edges and rotation corners
  denoise        remove grain/specks, then boost contrast
  binarize       make every pixel pure black or pure white (Otsu's method)
"""

from PIL import Image, ImageDraw, ImageFilter, ImageOps


def otsu_threshold(gray):
    """Pick the gray level that best separates ink from paper (Otsu's method).

    It tries every cutoff 0-255 and keeps the one where the two groups
    (darker = ink, lighter = paper) are most clearly apart.
    """
    hist = gray.histogram()
    total = sum(hist)
    sum_all = sum(i * count for i, count in enumerate(hist))
    weight_dark = sum_dark = 0
    best_var, threshold = 0.0, 128
    for level in range(256):
        weight_dark += hist[level]
        if weight_dark == 0:
            continue
        weight_light = total - weight_dark
        if weight_light == 0:
            break
        sum_dark += level * hist[level]
        mean_dark = sum_dark / weight_dark
        mean_light = (sum_all - sum_dark) / weight_light
        between_var = weight_dark * weight_light * (mean_dark - mean_light) ** 2
        if between_var > best_var:
            best_var, threshold = between_var, level
    return threshold


def _frange(start, stop, step):
    n = int(round((stop - start) / step))
    return [start + i * step for i in range(n + 1)]


def estimate_skew(gray, max_angle=5.0):
    """Return the rotation (degrees, counter-clockwise) that straightens the page.

    Idea: when a page is straight, each row of pixels is either "mostly text"
    or "mostly blank", so the row-by-row ink totals jump sharply. When it is
    tilted, text smears across rows and the totals change smoothly. We try
    many angles and keep the one with the sharpest jumps.
    """
    # Work on a small copy for speed, and ignore the outer 5% (scanner edges).
    small = gray.resize((gray.width // 4, gray.height // 4), Image.BILINEAR)
    mx, my = small.width // 20, small.height // 20
    small = small.crop((mx, my, small.width - mx, small.height - my))
    t = otsu_threshold(small)
    ink = small.point(lambda p: 255 if p < t else 0)  # ink = white, paper = black

    def sharpness(angle):
        rotated = ink.rotate(angle, resample=Image.BILINEAR, fillcolor=0)
        # Shrinking to 1 pixel wide averages each row -> the row ink profile.
        profile = list(rotated.resize((1, rotated.height), Image.BOX).getdata())
        return sum((a - b) ** 2 for a, b in zip(profile, profile[1:]))

    coarse = max(_frange(-max_angle, max_angle, 0.5), key=sharpness)
    fine = max(_frange(coarse - 0.5, coarse + 0.5, 0.05), key=sharpness)
    return round(fine, 2)


def deskew(gray):
    angle = estimate_skew(gray)
    return gray.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=255), angle


def whiten_border(gray, fraction=0.03):
    """Paint the outer edge of the page white (scanner shadows, rotation corners)."""
    out = gray.copy()
    d = ImageDraw.Draw(out)
    bx, by = int(out.width * fraction), int(out.height * fraction)
    w, h = out.width, out.height
    for box in [(0, 0, w, by), (0, h - by, w, h), (0, 0, bx, h), (w - bx, 0, w, h)]:
        d.rectangle(box, fill=255)
    return out


def denoise(gray):
    """Median filter removes grain and small specks; autocontrast darkens faint text."""
    out = gray.filter(ImageFilter.MedianFilter(3))
    return ImageOps.autocontrast(out, cutoff=1)


def binarize(gray):
    t = otsu_threshold(gray)
    return gray.point(lambda p: 255 if p > t else 0)


def preprocess(img, steps):
    """Apply the named steps in order. Returns (image, info dict)."""
    gray = img.convert("L")
    info = {}
    for step in steps:
        if step == "deskew":
            gray, info["deskew_angle"] = deskew(gray)
        elif step == "border":
            gray = whiten_border(gray)
        elif step == "denoise":
            gray = denoise(gray)
        elif step == "binarize":
            gray = binarize(gray)
        else:
            raise ValueError(f"Unknown step: {step}")
    return gray, info

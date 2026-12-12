"""Edit settings in plain words, from the XMP file Lightroom keeps in its settings folder.

The file is named by the photo's develop.xmpCameraRaw.sha256 in the catalog. It's plain XMP text, read in place
(it's an ordinary file, not a database). Only Camera Raw settings (crs:) are read; nothing else in the file is
returned.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

CRS = "http://ns.adobe.com/camera-raw-settings/1.0/"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"

# (setting, label) in the order a person reads Lightroom's Edit panel. Zero or missing values are left out.
BASIC = [
    ("Exposure2012", "Exposure"), ("Contrast2012", "Contrast"), ("Highlights2012", "Highlights"),
    ("Shadows2012", "Shadows"), ("Whites2012", "Whites"), ("Blacks2012", "Blacks"),
]
PRESENCE = [
    ("Texture", "Texture"), ("Clarity2012", "Clarity"), ("Dehaze", "Dehaze"),
    ("Vibrance", "Vibrance"), ("Saturation", "Saturation"),
]
EFFECTS = [
    ("PostCropVignetteAmount", "Vignette"), ("GrainAmount", "Grain"),
]
DETAIL = [
    ("Sharpness", "Sharpening"), ("LuminanceSmoothing", "Noise reduction"), ("ColorNoiseReduction", "Color noise reduction"),
]
COLORS = ["Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple", "Magenta"]
GRADE = [
    ("ColorGradeShadowHue", "ColorGradeShadowSat", "Shadows"),
    ("ColorGradeMidtoneHue", "ColorGradeMidtoneSat", "Midtones"),
    ("ColorGradeHighlightHue", "ColorGradeHighlightSat", "Highlights"),
    ("ColorGradeGlobalHue", "ColorGradeGlobalSat", "Global"),
]


def parse(xmp_text: str) -> dict[str, str]:
    """The photo's own Camera Raw settings, as text.

    Only the top-level settings count. Values inside a profile's Look (its built-in curve and tone) and inside
    masks are part of those and aren't the photo's own sliders.
    """
    out: dict[str, str] = {}
    try:
        root = ET.fromstring(xmp_text)
    except ET.ParseError:
        return out
    desc = None
    for el in root.iter(f"{{{RDF}}}Description"):
        if any(k.startswith("{" + CRS + "}") for k in el.attrib):
            desc = el
            break
    if desc is None:
        return out
    for k, v in desc.attrib.items():
        if k.startswith("{" + CRS + "}"):
            out[k[len(CRS) + 2:]] = v
    for el in desc:
        if el.tag.startswith("{" + CRS + "}") and len(el) == 0 and el.text and el.text.strip():
            out.setdefault(el.tag[len(CRS) + 2:], el.text.strip())
    look = desc.find(f"{{{CRS}}}Look/{{{RDF}}}Description")
    if look is not None and look.get(f"{{{CRS}}}Name"):
        out["_look"] = look.get(f"{{{CRS}}}Name")
    out["_masks"] = str(_count_masks(desc))
    out["_curve"] = "1" if _custom_curve(desc) else "0"
    return out


def _items(el) -> list[str]:
    seq = el.find(f"{{{RDF}}}Seq")
    return [li.text or "" for li in seq.findall(f"{{{RDF}}}li")] if seq is not None else []


def _count_masks(desc) -> int:
    n = 0
    for tag in ("MaskGroupBasedCorrections", "GradientBasedCorrections", "CircularGradientBasedCorrections",
                "PaintBasedCorrections"):
        for el in desc.findall(f"{{{CRS}}}{tag}"):
            n += len(_items(el))
    return n


def _custom_curve(desc) -> bool:
    for tag in ("ToneCurvePV2012", "ToneCurvePV2012Red", "ToneCurvePV2012Green", "ToneCurvePV2012Blue"):
        for el in desc.findall(f"{{{CRS}}}{tag}"):
            pts = [p.replace(" ", "") for p in _items(el)]
            if pts and pts != ["0,0", "255,255"]:
                return True
    return False


def _num(v: str | None) -> float | None:
    try:
        return float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return None


def _fmt(v: float, label: str) -> str:
    if label == "Exposure":
        return f"{v:+.2f}"
    return f"{v:+.0f}"


def describe(settings: dict[str, str]) -> dict:
    """The develop settings in plain words: profile, light, color, effects, detail, crop and masks."""
    s = settings
    out: dict = {}
    # Lightroom shows the Look's name (Adobe Color, Adobe Landscape...) as the profile when there is one.
    profile = s.get("_look") or s.get("CameraProfile")
    if profile:
        out["profile"] = profile
    if s.get("ConvertToGrayscale", "").lower() == "true":
        out["treatment"] = "Black & White"
    wb = s.get("WhiteBalance")
    if wb:
        wb_text = wb
        if wb != "As Shot" and _num(s.get("Temperature")) is not None:
            wb_text += f", {int(_num(s['Temperature']))} K"
        if wb != "As Shot" and _num(s.get("Tint")) not in (None, 0):
            wb_text += f", tint {_num(s['Tint']):+.0f}"
        out["white_balance"] = wb_text

    def group(pairs):
        g = {}
        for key, label in pairs:
            v = _num(s.get(key))
            if v:
                g[label] = _fmt(v, label)
        return g

    for name, pairs in (("light", BASIC), ("presence", PRESENCE), ("effects", EFFECTS), ("detail", DETAIL)):
        g = group(pairs)
        if name == "detail":
            # Sharpening 40 and color noise reduction 25 are Lightroom's raw defaults; only changes matter.
            if g.get("Sharpening") == "+40":
                g.pop("Sharpening")
            if g.get("Color noise reduction") == "+25":
                g.pop("Color noise reduction")
        if g:
            out[name] = g
    if s.get("_curve") == "1":
        out["tone_curve"] = "Custom"

    mix = {}
    for c in COLORS:
        parts = []
        for kind, label in (("Hue", "hue"), ("Saturation", "saturation"), ("Luminance", "luminance")):
            v = _num(s.get(f"{kind}Adjustment{c}"))
            if v:
                parts.append(f"{label} {v:+.0f}")
        if parts:
            mix[c] = ", ".join(parts)
    if mix:
        out["color_mixer"] = mix

    grade = {}
    for hue_k, sat_k, label in GRADE:
        sat = _num(s.get(sat_k))
        if sat:
            grade[label] = f"hue {_num(s.get(hue_k)) or 0:.0f}, saturation {sat:.0f}"
    if grade:
        out["color_grading"] = grade

    if s.get("HasCrop", "").lower() == "true":
        crop = {}
        l, t, r, b = (_num(s.get(k)) for k in ("CropLeft", "CropTop", "CropRight", "CropBottom"))
        if None not in (l, t, r, b):
            crop["kept"] = f"{(r - l) * 100:.0f}% wide, {(b - t) * 100:.0f}% tall"
        angle = _num(s.get("CropAngle"))
        if angle:
            crop["straighten"] = f"{angle:+.1f}°"
        out["crop"] = crop or "Yes"
    upright = s.get("PerspectiveUpright")
    if upright and upright not in ("0", "Off"):
        out["upright"] = {"1": "Auto", "2": "Level", "3": "Vertical", "4": "Full", "5": "Guided"}.get(upright, upright)
    if s.get("LensProfileEnable") == "1":
        out["lens_corrections"] = "Profile on"
    masks = int(s.get("_masks", "0"))
    if masks:
        out["masks"] = masks
    return out

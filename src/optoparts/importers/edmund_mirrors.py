"""Edmund Optics mirrors from Edmund's 2026 print catalogs (PDF).

edmundoptics.com sits behind bot protection, so the source is Edmund's own printed catalogs,
read from local copies under ``.cache/catalogs/edmund/`` (vendor files: never commit them).

* Text: PyMuPDF word boxes (``pip install -e '.[catalogs]'``). Table *headers* and some
  spec boxes in these PDFs are vector outlines without a text layer, so every table is
  described by a hand-written layout (``TABLES``, transcribed from the rendered pages) that
  says which column holds what; the *values* (sizes, stock numbers, prices, row-level
  coating specs) are always read from the text layer. Cells are assigned to columns by
  x-position; rows whose required cells are missing from the text layer are refused.
* Price: the qty-1 column in USD (``unit_price``); volume columns become ``tiers``. Rows
  without a listed price ('*', 'N/A', '-', call for pricing) are not imported.
* Provenance: ``retrieved_at`` is the catalog's PDF creation date; the offer URL is the family
  web code printed in the catalog (``www.edmundoptics.com/1754``); every listing contributes a
  ``catalog-pdf`` source with the page number.
* Duplicates: a stock number listed in several catalogs is built from the newest catalog;
  older listings are recorded in ``checks['other_listings']`` (their volume tiers are used
  only if the qty-1 price is identical).
* Coatings: bands are parsed from the catalog's specification text (table cells, spec boxes
  or the metallic-coating legend the tables refer to). Laser-line specs '@ DWL' / '± 1% of
  DWL' are expanded around the row's design wavelength. Families without a stated spec get
  the coating kind/text only. ``checks['coating_text_in_text_layer']`` says whether the spec
  text could be found verbatim in the page's text layer (False = transcribed from outlines).
* Curved mirrors: stated ROC and EFL must agree (ROC = 2f within 2%); ROC = 2f is derived
  when only the focal length is printed.
"""
from __future__ import annotations

import math
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from .. import materials
from ..schema import Coating, CoatingBand, MirrorSpec, Offer, Part, PriceTier, Source
from .base import Skip

VENDOR = "edmund"
REPORT_NAME = "edmund-mirrors"
ROOT = Path(__file__).resolve().parents[3]
CATALOG_DIR = ROOT / ".cache" / "catalogs" / "edmund"
SITE = "https://www.edmundoptics.com"
ROC_TOL = 0.02

# key -> (display name, page count, fallback creation date, filename hint); newest first
CATALOGS = {
    "imaging": ("Imaging Optics Catalog (V263)", 196, "2026-03-03", "imaging"),
    "laser": ("Laser Optics Catalog (L262)", 172, "2026-02-13", "laser"),
    "main": ("Main Catalog", 484, "2025-12-04", "main"),
}
CATALOG_ORDER = list(CATALOGS)  # newest first

STOCK_RE = re.compile(r"#(\d{2}-\d{3})")
DASHES = "\u2010\u2011\u2012\u2013\u2014\u2212"


# ====================================================================== text helpers

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    for d in DASHES:
        s = s.replace(d, "-")
    s = s.replace("\u00b5", "µ").replace("\u03bc", "µ")
    return re.sub(r"\s+", " ", s).strip()


def squash(s: str) -> str:
    """Text for verbatim comparison: normalised, no whitespace, '≥' as '>='."""
    return re.sub(r"\s+", "", norm(s).replace("≥", ">=").replace("(avg)", "avg").replace("(abs)", "abs"))


def num(s: str | None) -> float | None:
    """'1,215.00' -> 1215.0; anything else -> None."""
    if s is None:
        return None
    m = re.fullmatch(r"[+]?(-?\d[\d,]*(?:\.\d+)?)", norm(s).rstrip("*†"))
    return float(m.group(1).replace(",", "")) if m else None


def price(s: str | None) -> float | None:
    s = norm(s or "")
    m = re.fullmatch(r"\$\s*(\d[\d,]*(?:\.\d+)?)", s)
    return float(m.group(1).replace(",", "")) if m else None


def blank(s: str | None) -> bool:
    return s is None or norm(s) in ("", "-", "*", "N/A", "n/a", "**")


def parse_dims(s: str) -> dict:
    """'5.0 Dia.' / '12.70' -> round; '25 x 35' / '10.0 Sq.' -> rectangular (mm)."""
    t = norm(s).replace("†", "").replace("*", "").replace("mm", "").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:Dia\.?)?", t, re.I)
    if m:
        return {"outline": "round", "diameter": float(m.group(1))}
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*Sq\.?", t, re.I)
    if m:
        w = float(m.group(1))
        return {"outline": "rectangular", "width": w, "height": w}
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)", t, re.I)
    if m:
        return {"outline": "rectangular", "width": float(m.group(1)), "height": float(m.group(2))}
    raise Skip(f"unparsed dimensions {s!r}")


def parse_aoi(s: str | None) -> tuple[float, float] | None:
    t = norm(s or "").replace("°", "").replace("˚", "").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", t)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)", t)
    if m:
        return float(m.group(1)), float(m.group(1))
    return None


def parse_wls(s: str | None) -> list[tuple[float, float]]:
    """Design wavelength cells: '1064' | '1030 - 1090' | '532, 1064' | '635 - 670, 1064' (nm)."""
    out = []
    for part in re.split(r"[,;&]", norm(s or "").replace("nm", "")):
        part = part.strip()
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:-\s*(\d+(?:\.\d+)?))?", part)
        if not m:
            if part:
                raise Skip(f"unparsed wavelength {s!r}")
            continue
        lo = float(m.group(1))
        out.append((lo, float(m.group(2)) if m.group(2) else lo))
    return out


# ====================================================================== coating spec parser

_N = r"\d+(?:\.\d+)?"
_UNIT = r"(?:nm|µm|um)"


def _f(unit: str | None) -> float:
    return 1000.0 if unit and unit.lower() in ("µm", "um") else 1.0


def _where_bands(where: str, dwl: list[tuple[float, float]] | None,
                 default_range: tuple[float, float] | None) -> list[tuple[float, float]]:
    """Wavelength ranges of the text following '@' / 'from' in one reflectance spec."""
    w = re.sub(_N + r"\s*eV\s*/?", " ", where)  # '65eV/19nm'
    w = re.sub(r"\(\s*\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?\s*µm\s*\)", " ", w)  # '(0.4 - 0.7µm)' duplicates
    out: list[tuple[float, float]] = []
    pct = re.search(r"±?\s*(" + _N + r")\s*%\s*of\s*DWL", w, re.I)
    if pct:
        if not dwl:
            raise Skip("spec relative to DWL but no design wavelength")
        r = float(pct.group(1)) / 100
        return [(round(lo * (1 - r), 2), round(hi * (1 + r), 2)) for lo, hi in dwl]
    if re.search(r"\bDWL\b", w):
        if not dwl:
            raise Skip("spec relative to DWL but no design wavelength")
        return list(dwl)
    w = re.sub(r"(?:" + _N + r"\s*-\s*)?" + _N + r"\s*[°˚]", " ", w)  # AOI expressions
    w = w.replace("~", "")
    rng = re.compile(r"(" + _N + r")\s*(" + _UNIT + r")?\s*(?:-|to)\s*(" + _N + r")\s*(" + _UNIT + r")")
    for m in rng.finditer(w):
        fh = _f(m.group(4))
        fl = _f(m.group(2)) if m.group(2) else fh
        out.append((float(m.group(1)) * fl, float(m.group(3)) * fh))
    w2 = rng.sub(" ", w)
    lst = re.compile(r"((?:" + _N + r"\s*(?:" + _UNIT + r")?\s*(?:,|&|and)\s*)*" + _N + r")\s*(" + _UNIT + r")")
    for m in lst.finditer(w2):
        f = _f(m.group(2))
        for v in re.findall(_N, m.group(1)):
            out.append((float(v) * f, float(v) * f))
    w3 = lst.sub(" ", w2)
    if not out:  # bare numbers: '@ 532 @ 45° AOI'
        for v in re.findall(r"(?<![\d.])(" + _N + r")(?![\d.]*\s*(?:%|fs|J|°))", w3):
            if 100 <= float(v) <= 20000:
                out.append((float(v), float(v)))
    if not out and default_range:
        out.append(default_range)
    return out


_SPEC_START = re.compile(
    r"(?:Average\s+Reflect(?:ance|ion|ivity)|\bR\s*(?:\(\s*(?:avg|abs)\s*\)|avg|abs|s|p)?(?=\s*(?:S\s*&\s*P)?\s*(?:>=|>|=)?\s*\d))",
    re.I)


def parse_spec(text: str, dwl: list[tuple[float, float]] | None = None,
               default_range: tuple[float, float] | None = None) -> list[CoatingBand]:
    """Reflectance bands from catalog spec text, e.g. 'Ravg >98% @ 400 - 750nm (0-45°, all pol.)',
    'Average Reflectance >85% from 400 - 700nm', 'Rabs >99.5% @ ± 1% of DWL',
    'R(avg) S & P >99.90% @ 1064nm @ 45° AOI', 'Rabs >98% @ 266, 355, 532nm'."""
    t = norm(text).replace("≥", ">=").replace("≧", ">=")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)  # 2,000nm
    starts = [m.start() for m in _SPEC_START.finditer(t)]
    bands: list[CoatingBand] = []
    for i, s0 in enumerate(starts):
        seg = t[s0: starts[i + 1] if i + 1 < len(starts) else len(t)]
        m = re.match(r"(?:Average\s+Reflect\w*|R\s*(\(\s*\w+\s*\)|avg|abs|s|p)?)\s*(S\s*&\s*P)?\s*"
                     r"(>=|>|=)?\s*(" + _N + r")\s*%", seg, re.I)
        if not m:
            continue
        sub = (m.group(1) or ("avg" if seg.lower().startswith("average") else "")).strip("() ").lower()
        sub = {"s": "s", "p": "p"}.get(sub, sub)
        label = f"R{sub}{' S&P' if m.group(2) else ''}{m.group(3) or ' '}{m.group(4)}%".replace("  ", " ")
        rest = seg[m.end():]
        at = re.search(r"@|\bfrom\b", rest)
        if not at and not default_range:
            continue
        where = rest[at.end():] if at else ""
        ctx = []
        a = re.search(r"(\d+(?:\.\d+)?\s*-\s*)?\d+(?:\.\d+)?\s*[°˚]", where)
        if a:
            ctx.append(re.sub(r"\s+", "", a.group(0)).replace("˚", "°"))
        p = re.search(r"(all polarizations|s-pol\w*|p-pol\w*|unpol\w*)", where, re.I)
        if p:
            ctx.append(p.group(1).lower())
        if ctx:
            label += f" ({', '.join(ctx)})"
        for lo, hi in _where_bands(where, dwl, default_range):
            if lo > hi:
                lo, hi = hi, lo
            b = CoatingBand(min_nm=round(lo, 3), max_nm=round(hi, 3), spec=label)
            if b not in bands:
                bands.append(b)
    return bands


# ====================================================================== metallic coating legends

# Main catalog p.89 legend (the tables say "See page 89 for specifications"); repeated on p.91.
METALS = {
    "protected-aluminum": ("Protected Aluminum", 89, [
        "Average Reflectance >85% from 400 - 700nm (0.4 - 0.7µm)",
        "Average Reflectance >90% from 400 - 2000nm (0.4 - 2.0µm)"]),
    "enhanced-aluminum": ("Enhanced Aluminum", 89, [
        "Average Reflectance >95% from 450 - 650nm (0.45 - 0.65µm)"]),
    "uv-enhanced-aluminum": ("UV Enhanced Aluminum", 89, [
        "Average Reflectance >89% from 250 - 450nm (0.25 - 0.45µm)",
        "Average Reflectance >85% from 250 - 700nm (0.25 - 0.7µm)"]),
    "protected-gold": ("Protected Gold", 89, [
        "Average Reflectance >96% from 700 - 2,000nm (0.7 - 2.0µm)",
        "Average Reflectance >96% from 2000 - 10,000nm (2.0 - 10.0µm)"]),
    "protected-silver": ("Protected Silver", 89, [
        "Average Reflectance >98% from 450 - 800nm (0.45 - 0.8µm)",
        "Average Reflectance >98% from 2000 - 10,000nm (2.0 - 10.0µm)"]),
    "uv-enhanced-silver": ("UV Enhanced Silver", 91, [
        "Average Reflection >90% from 0.35 - 0.40µm",
        "Average Reflection >96% from 0.40 to 3.0µm"]),
}


def metal(kind: str, **kw) -> dict:
    name, page, specs = METALS[kind]
    return dict(kind=kind, name=name, specs=specs, spec_page=("main", page), **kw)


# ====================================================================== table layouts

@dataclass
class Table:
    """One price table in a catalog. ``cols`` gives the meaning of each column, left to right:
    'dims' (5.0 Dia. / 25 x 35), 'dia', 'thick', 'efl', 'roc', 'dwl', 'wl' (wavelength range),
    'aoi', 'spec' (coating spec text), 'gdd', 'R' (reflection at DWL), 'type' (Flat/Concave),
    'cname' (coating name), 'dia_in'/'efl_in' (inch cross-checks), '-' (ignored),
    'S:g' (stock no. of group g), 'P:g:q' (price at min quantity q for group g; 'g+h' shared).
    """
    cat: str
    page: int
    family: str                      # printed web code (www.edmundoptics.com/<family>)
    title: str
    y: tuple[float, float]
    cols: list[str]
    groups: dict[str, dict]
    x: tuple[float, float] = (0.0, 10000.0)
    shape: str = "flat"
    substrate: str | None = None
    accuracy: str | None = None
    row: dict = field(default_factory=dict)  # defaults for row values (thick, dia, dwl, aoi ...)
    codes: list[str] = field(default_factory=list)  # all web codes printed for the table
    gap: float = 2.5
    note: str | None = None

    @property
    def tid(self) -> str:
        return f"{self.cat}:p{self.page}:{self.family}:{int(self.y[0])}"


def G(kind: str, name: str, specs: list[str] | None = None, **kw) -> dict:
    return dict(kind=kind, name=name, specs=specs or [], **kw)


def cols3(*groups: str, qty=(1, 6)) -> list[str]:
    out = []
    for g in groups:
        out += [f"S:{g}"] + [f"P:{g}:{q}" for q in qty]
    return out


def cols2(*groups: str) -> list[str]:
    return [c for g in groups for c in (f"S:{g}", f"P:{g}:1")]


METAL4 = {"eal": metal("enhanced-aluminum"), "uval": metal("uv-enhanced-aluminum"),
          "pau": metal("protected-gold"), "pag": metal("protected-silver")}

# --- spec texts transcribed from the catalogs (verified against the text layer when present)
BBD_UV_MAIN = ["Ravg >98% @ 340 - 488nm @ 0°, all polarizations",
               "Ravg >98% @ 320 - 450nm @ 45°, all polarizations",
               "Ravg >99% @ 320 - 450nm @ 45°, S-polarization"]
BBD_VN_MAIN = ["Ravg >98% @ 0 - 45°, all polarizations", "Ravg >99% @ 0°, all polarizations"]
BBD_MAIN = {"uv": G("dielectric-broadband", "320 - 450nm Coating", BBD_UV_MAIN),
            "vis": G("dielectric-broadband", "400 - 750nm Coating", BBD_VN_MAIN, default_range=(400, 750)),
            "nir": G("dielectric-broadband", "750 - 1100nm Coating", BBD_VN_MAIN, default_range=(750, 1100))}
BBD_LASER = {
    "uv": G("dielectric-broadband", "UV (320 - 450nm)", [
        "Ravg >98% @ 340 - 488nm (0°, All Polarizations)", "Ravg >98% @ 320 - 450nm (45°, All Polarizations)",
        "Ravg >99% @ 320 - 450nm (45°, S-Polarization)"], aoi=(0, 45)),
    "vis": G("dielectric-broadband", "VIS (400 - 750nm)", [
        "Ravg >98% @ 400 - 750nm (0 - 45°)", "Ravg >99% @ 400 - 750nm (0°)"], aoi=(0, 45)),
    "nir": G("dielectric-broadband", "NIR (750 - 1100nm)", [
        "Ravg >98% @ 750 - 1100nm (0 - 45°)", "Ravg >99% @ 750 - 1100nm (0°)"], aoi=(0, 45)),
}
UV_PREC = {  # main p.96 spec box (outlined) and laser p.65 table cells
    "vuv": G("VUV-enhanced-metallic", "VUV Coated (120 - 600nm)", ["Ravg >78% @ 120 - 125nm", "Ravg >85% @ 120 - 600nm"]),
    "duv": G("DUV-enhanced-metallic", "DUV Coated (190 - 900nm)", ["Ravg >88% @ 190 - 195nm", "Ravg >85% @ 200 - 600nm"]),
    "educ": G("enhanced-DUV-metallic", "Enh. DUV Coated (190 - 900nm)", ["Ravg ≥92% @ 190 - 250nm", "Ravg ≥83% @ 250 - 900nm"]),
}
NDYAG_MAIN_45 = ["Rabs >99.8% @ DWL", "Rabs >99.5% @ ± 1% of DWL"]
NDYAG_MAIN_45_266 = ["Rabs >99.5% @ 266nm", "Rabs >99.5% @ 263 - 268nm"]
NDYAG_MAIN_045 = ["Rabs >99.8% @ DWL"]
NDYAG_L_45 = ["Rabs >99.8% @ DWL", "Rabs >99.5% @ ± 1% of DWL"]
NDYAG_L_45_266 = ["Rabs >99.5% @ 266nm", "Ravg >99.5% @ 263 - 268nm"]
UFS_600_MAIN = ["Ravg >99% @ 600 - 1000nm, 0°", "Rs >99% @ 540 - 1000nm, 45°", "Rp >98.5% @ 730 - 870nm, 45°"]
UFS_800_MAIN = ["Ravg >99% @ 850 - 1100nm, 0°", "Rs >99% @ 800 - 1150nm, 45°", "Rp >98.5% @ 850 - 1100nm, 45°"]
UFS_600_L = ["Ravg >99% @ 600 - 1000nm, 0°", "Rs >99% @ 540 - 1000nm, 45°", "Rp >98.5% @ ~730 - 870nm, 45°"]
UFS_800_L = ["Ravg >99% @ 850 - 1150nm, 0°", "Rs >99% @ 800 - 1150nm, 45°", "Rp >98.5% @ ~850 - 1100nm, 45°"]


def ll(name: str, specs: list[str], aoi=None, **kw) -> dict:
    return G("dielectric-laser-line", name, specs, aoi=aoi, **kw)


def _ndyag_laser(page, y, x, dwl, aoi45_specs):
    return Table("laser", page, "3977", "TECHSPEC® Nd:YAG Laser Line Mirrors", y, x=x,
                 cols=["dims", "-", "thick", *cols2("a45", "a045")],
                 groups={"a45": ll("45° AOI", aoi45_specs, (45, 45), spec_page=("laser", 60)),
                         "a045": ll("0-45° AOI", NDYAG_MAIN_045, (0, 45), spec_page=("laser", 60))},
                 row={"dwl": dwl}, substrate="Fused Silica", accuracy="λ/10")


def _ybyag_laser(page, y, dwl):
    return Table("laser", page, "3978", "TECHSPEC® Yb:YAG Laser Line Mirrors", y, x=(95, 395),
                 cols=["dims", "thick", *cols2("a45", "a045")],
                 groups={"a45": ll("45° AOI", NDYAG_MAIN_45, (45, 45), spec_page=("main", 103)),
                         "a045": ll("0-45° AOI", NDYAG_MAIN_045, (0, 45))},
                 row={"dwl": dwl}, substrate="Fused Silica", accuracy="λ/10",
                 note="laser-catalog spec box prints 'Rabs >99.8% @ 515nm' for every DWL; the main catalog's "
                      "'Rabs >99.8% @ DWL, Rabs >99.5% @ ±1% of DWL' (p.103) is used")


TABLES: list[Table] = [
    # ------------------------------------------------------------------ Laser Optics catalog
    Table("laser", 59, "3863", "Extreme Ultraviolet (EUV) Flat Mirrors", (300, 340), x=(40, 530),
          cols=["type", "dwl", "aoi", "R", "S:a", "P:a:1"],
          groups={"a": G("EUV-multilayer", "Mo/Si multilayer", [], r_at_dwl=True)},
          row={"dia": "25.40", "thick": "6.35"}, substrate="Single Crystal Silicon"),
    Table("laser", 59, "4149", "UltraFast Innovations (UFI) EUV/XUV Attosecond Multilayer Mirrors", (685, 740),
          x=(40, 530), cols=["type", "dwl", "aoi", "R", "S:a", "P:a:1"],
          groups={"a": G("EUV-multilayer", "attosecond multilayer", ["Rs > 38% @ 65eV/19nm"])},
          row={"dia": "25.40", "thick": "6.35"}, substrate="Fused Silica"),
    _ndyag_laser(60, (562, 742), (95, 400), "266", NDYAG_L_45_266),
    _ndyag_laser(61, (93, 270), (180, 480), "355", NDYAG_L_45),
    _ndyag_laser(61, (328, 505), (180, 480), "532", NDYAG_L_45),
    _ndyag_laser(61, (561, 740), (180, 480), "1064", NDYAG_L_45),
    _ybyag_laser(62, (302, 417), "343"),
    _ybyag_laser(62, (465, 580), "515"),
    _ybyag_laser(62, (628, 742), "1030"),
    Table("laser", 63, "4451", "TECHSPEC® Yb:YAG ZERODUR Laser Line Mirrors", (360, 495), x=(30, 490),
          cols=["dims", "thick", "spec", "-", "S:a", "P:a:1"], groups={"a": ll("45° AOI", [], (45, 45))},
          row={"dwl": "515"}, substrate="ZERODUR", accuracy="λ/10"),
    Table("laser", 63, "4451", "TECHSPEC® Yb:YAG ZERODUR Laser Line Mirrors", (605, 740), x=(30, 490),
          cols=["dims", "thick", "spec", "-", "S:a", "P:a:1"], groups={"a": ll("45° AOI", [], (45, 45))},
          row={"dwl": "1030"}, substrate="ZERODUR", accuracy="λ/10"),
    Table("laser", 64, "2724", "TECHSPEC® Excimer Laser Line Mirrors", (455, 550), x=(95, 400),
          cols=["dia", "thick", "-", "R", "S:a", "P:a:1"], groups={"a": ll("45° AOI", [], (45, 45), r_at_dwl=True)},
          row={"dwl": "193"}, substrate="Fused Silica", accuracy="λ/10"),
    Table("laser", 64, "2724", "TECHSPEC® Excimer Laser Line Mirrors", (640, 730), x=(95, 400),
          cols=["dia", "thick", "-", "R", "S:a", "P:a:1"], groups={"a": ll("45° AOI", [], (45, 45), r_at_dwl=True)},
          row={"dwl": "248"}, substrate="Fused Silica", accuracy="λ/10"),
    *[Table("laser", 65, "2806", "TECHSPEC® Precision Ultraviolet Mirrors", y, x=(30, 490),
            cols=["cname", "spec", "dia", "thick", "S:a", "P:a:1"],
            groups={"a": G("UV-enhanced-metallic", "", [], by_cname={
                "VUV": "VUV-enhanced-metallic", "DUV": "DUV-enhanced-metallic",
                "Enh. DUV": "enhanced-DUV-metallic"}, aoi=(0, 0))},
            substrate="Fused Silica", accuracy="λ/10") for y in ((340, 505), (540, 740))],
    Table("laser", 66, "3869", "Low Cost Laser Line Mirrors", (305, 407), x=(30, 560),
          cols=["dwl", "dia", *cols2("a45", "a0")],
          groups={"a45": ll("45° AOI", ["R 99% @ DWL"], (45, 45), quote="Reflection at DWL (%): 99"),
                  "a0": ll("0° AOI", ["R 99% @ DWL"], (0, 0), quote="Reflection at DWL (%): 99")},
          row={"thick": "6.35"}, substrate="N-BK7", accuracy="λ/10",
          note="spec box: 'Reflection at DWL (%): 99'"),
    Table("laser", 66, "4214", "Low Cost Nd:YAG Multi-Line Mirrors", (728, 742), x=(30, 560),
          cols=["dwl", "dia", "S:a", "P:a:1"],
          groups={"a": ll("45° AOI", ["Rabs >98% @ 266, 355, 532nm, Rabs >97% @ 1064nm"], (45, 45))},
          row={"thick": "5.00"}, substrate="Fused Silica", accuracy="λ/8"),
    Table("laser", 67, "4266", "TECHSPEC® Dual Band Laser Line Mirrors", (395, 742), x=(30, 540),
          cols=["dwl", "dia", "thick", "-", "R", "S:a", "P:a:1"], groups={"a": ll("dual band", [], r_at_dwl=True)},
          substrate="Fused Silica", accuracy="λ/10"),
    Table("laser", 68, "4448", "TECHSPEC® Polarization Maintaining Mirrors", (535, 735), x=(30, 560),
          cols=["dwl", "dia", "thick", "spec", "S:a", "P:a:1"],
          groups={"a": G("dielectric-polarization-maintaining", "Laser V-Coat", [], aoi=(45, 45))},
          substrate="Fused Silica", accuracy="λ/8"),
    Table("laser", 70, "4503", "TECHSPEC® PeakPower High LDT Low GDD Ultrafast Mirrors", (460, 735), x=(30, 560),
          cols=["dia", "thick", "wl", "spec", "gdd", "S:a", "P:a:1"],
          groups={"a": G("dielectric-ultrafast", "low GDD", [], aoi=(45, 45))}, accuracy="λ/10", gap=12),
    Table("laser", 71, "4158", "UltraFast Innovations (UFI) Highly-Dispersive Ultrafast Mirrors", (575, 730),
          x=(30, 560), cols=["wl", "dia", "-", "thick", "spec", "aoi", "gdd", "S:a", "P:a:1"],
          groups={"a": G("dielectric-ultrafast-dispersive", "highly dispersive", [])},
          codes=["4158", "3933"], substrate="Fused Silica", accuracy="λ/10 (irregularity)",
          note="column headed 'Reflection at DWL (%)' holds the thickness (6.35 mm per spec box)"),
    Table("laser", 72, "3935", "UltraFast Innovations (UFI) Highly-Dispersive Ultrafast Mirrors", (420, 730),
          x=(30, 560), cols=["wl", "dia", "thick", "spec", "aoi", "gdd", "S:a", "P:a:1"],
          groups={"a": G("dielectric-ultrafast-dispersive", "highly dispersive", [])},
          codes=["3935", "3936", "3909"], substrate="Fused Silica", accuracy="λ/10 (irregularity)"),
    Table("laser", 73, "4157", "UltraFast Innovations (UFI) Specialty Ultrafast Mirrors", (445, 715), x=(30, 560),
          cols=["-", "dwl", "aoi", "wl", "gdd", "spec", "S:a", "P:a:1"],
          groups={"a": G("dielectric-ultrafast-dispersive", "specialty ultrafast", [])},
          row={"dia": "25.40", "thick": "6.35"}, codes=["4157", "4160", "4161"], substrate="Fused Silica",
          accuracy="λ/10 (irregularity)"),
    Table("laser", 74, "3924", "TECHSPEC® High Performance Low GDD Ultrafast Mirrors", (436, 732), x=(30, 560),
          cols=["dia", "-", "thick", "-", "-", "wl", "spec", "gdd", "S:a", "P:a:1"],
          groups={"a": G("dielectric-ultrafast", "low GDD", [], aoi=(45, 45))}, substrate="Fused Silica"),
    Table("laser", 75, "4408", "TECHSPEC® Low GDD Dielectric Ultrafast Laser Mirrors", (228, 740), x=(30, 560),
          cols=["dwl", "dia", "thick", "spec", "gdd", "S:a", "P:a:1"],
          groups={"a": G("dielectric-ultrafast", "low GDD", [], aoi=(45, 45))}, substrate="Fused Silica",
          accuracy="λ/8", gap=12),
    Table("laser", 76, "4002", "TECHSPEC® Ultrafast-Enhanced Silver Flat Laser Mirrors", (340, 430), x=(30, 560),
          cols=["wl", "dia", "thick", "acc", "-", "-", "S:a", "P:a:1"],
          groups={"a": G("ultrafast-enhanced-silver", "", [], by_wl={"600 - 1000": UFS_600_L, "800 - 1150": UFS_800_L})},
          codes=["4002", "4017"], substrate="Fused Silica"),
    Table("laser", 76, "4017", "TECHSPEC® Ultrafast-Enhanced Silver Concave Laser Mirrors", (480, 740), x=(30, 560),
          cols=["wl", "dia", "efl", "-", "-", "S:a", "P:a:1"], shape="concave",
          groups={"a": G("ultrafast-enhanced-silver", "", [], by_wl={"600 - 1000": UFS_600_L, "800 - 1150": UFS_800_L})},
          codes=["4002", "4017"], substrate="Fused Silica"),
    *[Table("laser", 77, "4249", "TECHSPEC® Dual Band Low GDD Ultrafast Mirrors", y, x=(30, 560),
            cols=["dia", "thick", "-", "wl", "spec", "gdd", "S:a", "P:a:1"],
            groups={"a": G("dielectric-ultrafast", "dual band low GDD", [], aoi=(45, 45))},
            substrate="Fused Silica", accuracy="λ/6") for y in ((535, 612), (655, 732))],
    *[Table("laser", 79, "3591", "TECHSPEC® Broadband Dielectric λ/10 Mirrors", (352, 545), x=x,
            cols=["dims", "thick", "S:" + g, f"P:{g}:1"], groups={g: BBD_LASER[g]},
            substrate="Fused Silica", accuracy="λ/10")
      for x, g in (((30, 160), "uv"), ((190, 325), "vis"), ((355, 490), "nir"))],
    *[Table("laser", 79, "4366", "TECHSPEC® Broadband Dielectric ZERODUR® λ/10 Mirrors", (694, 742), x=x,
            cols=["dims", "thick", "S:" + g, f"P:{g}:1"], groups={g: BBD_LASER[g]},
            substrate="ZERODUR", accuracy="λ/10")
      for x, g in (((30, 160), "uv"), ((190, 325), "vis"), ((355, 490), "nir"))],

    # ------------------------------------------------------------------ Main catalog
    Table("main", 91, "3112", "TECHSPEC® λ/10 First Surface Mirrors", (270, 545), x=(30, 560),
          cols=["dims", "thick", *cols3("eal", "uval", "pau", "pag")], groups=METAL4,
          substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 91, "3112", "TECHSPEC® λ/10 First Surface Mirrors", (575, 685), x=(30, 560),
          cols=["dims", "thick", *cols3("uvag"), "S:ufa", "S:ufb", "P:ufa+ufb:1", "P:ufa+ufb:6"],
          groups={"uvag": metal("uv-enhanced-silver"),
                  "ufa": G("ultrafast-enhanced-silver", "Ultrafast-Enhanced Silver (600 - 1000nm)", [],
                           design_range=(600, 1000)),
                  "ufb": G("ultrafast-enhanced-silver", "Ultrafast-Enhanced Silver (800 - 1150nm)", [],
                           design_range=(800, 1150))},
          substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 92, "3888", "TECHSPEC® ZERODUR® λ/10 First Surface Mirrors", (225, 305), x=(30, 560),
          cols=["dia", "thick", *cols3("eal", "uval", "pau", "pag")], groups=METAL4,
          substrate="ZERODUR", accuracy="λ/10"),
    Table("main", 92, "3888", "TECHSPEC® ZERODUR® λ/10 First Surface Mirrors", (350, 432), x=(40, 560),
          cols=["dims", "thick", *cols3("eal", "uval", "pau", "pag")], groups=METAL4,
          substrate="ZERODUR", accuracy="λ/10"),
    Table("main", 93, "1927", "TECHSPEC® λ/4 First Surface Mirrors", (190, 472), x=(30, 530),
          cols=["dims", "thick", *cols3("eal", "uval", "pau", "pag")], groups=METAL4,
          substrate="BOROFLOAT®", accuracy="λ/4"),
    Table("main", 94, "3591", "TECHSPEC® Broadband Dielectric λ/10 Mirrors - Fused Silica Substrate", (238, 470),
          x=(30, 560), cols=["dims", "thick", *cols3("uv", "vis", "nir")], groups=BBD_MAIN,
          substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 94, "4366", "TECHSPEC® Broadband Dielectric ZERODUR® λ/10 Mirrors", (510, 570), x=(30, 560),
          cols=["dia", "thick", *cols3("uv", "vis", "nir")], groups=BBD_MAIN, substrate="ZERODUR",
          accuracy="λ/10"),
    Table("main", 95, "4536", "TECHSPEC® Broadband Dielectric λ/4 Mirrors", (612, 680), x=(30, 560),
          cols=["dia", "thick", "S:a", "P:a:1"],
          groups={"a": G("dielectric-broadband", "Dielectric Mirror (400-750nm)", [
              "Ravg >98% @ 400 - 750nm (0-45°, All Polarizations)",
              "Ravg >99% @ 400 - 750nm (0-45°, S-Polarizations)"], aoi=(0, 45))},
          substrate="BOROFLOAT®", accuracy="λ/4 (typical)"),
    Table("main", 96, "2806", "TECHSPEC® Precision Ultraviolet Mirrors", (250, 317), x=(30, 560),
          cols=["dia", "thick", "-", *cols3("vuv"), "-", *cols3("duv"), "-", *cols3("educ")],
          groups={k: dict(v, aoi=(0, 0)) for k, v in UV_PREC.items()}, substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 96, "4363", "TECHSPEC® Precision Spherical Ultraviolet (UV) Mirrors", (352, 381), x=(30, 560),
          cols=["dia", "efl", "-", *cols3("vuv"), "-", *cols3("educ")], shape="concave",
          groups={k: dict(v, aoi=(0, 0)) for k, v in UV_PREC.items() if k != "duv"}, substrate="Fused Silica",
          accuracy="λ/10 (irregularity)"),
    Table("main", 96, "1931", "TECHSPEC® Precision Broadband Laser Mirrors", (582, 605), x=(30, 560),
          cols=["dia", "thick", *cols2("uv", "vis", "nir", "ag")],
          groups={"uv": G("dielectric-broadband", "UV", ["Ravg>99% @ 300 - 550nm"], aoi=(0, 45)),
                  "vis": G("dielectric-broadband", "VIS", ["Ravg>99% @ 400 - 700nm"], aoi=(0, 45)),
                  "nir": G("dielectric-broadband", "NIR", ["Ravg>99% @ 700 - 900nm"], aoi=(0, 45)),
                  "ag": G("enhanced-silver", "SILVER", ["Ravg>98% @ 450nm - 12µm"], aoi=(0, 45))},
          substrate="Borofloat®", accuracy="λ/10 @ 633nm"),
    Table("main", 97, "2328", "Metal Substrate Mirrors", (628, 680), x=(30, 400),
          cols=["dia", "thick", "-", *cols2("pal", "pau")],
          groups={"pal": metal("protected-aluminum"), "pau": metal("protected-gold")},
          substrate="Aluminum 6061-T6", accuracy="1/4λ RMS (1/2λ for ≥76.2mm Dia.)"),
    Table("main", 98, "1754", "TECHSPEC® First Surface Mirrors", (188, 682), x=(30, 560),
          cols=["dims", "thick", *cols3("eal", "pag", "pau")], groups=METAL4,
          substrate="Float Glass", accuracy="4-6λ per inch"),
    *[Table("main", 99, "2077", "4 - 6λ First Surface Mirrors", (200, 505), x=x,
            cols=["dims", "thick", *cols3("a")],
            groups={"a": G("metallic", "first surface", ["Ravg >85% @ 400 - 700nm"])},
            substrate="Float Glass", accuracy="4 - 6λ per inch") for x in ((30, 285), (285, 560))],
    Table("main", 100, "4516", "Ultra-Thin First Surface Mirrors", (145, 201), x=(230, 540),
          cols=["dims", "thick", "S:a", "P:a:1"],
          groups={"a": G("protected-aluminum", "Protected Aluminum (400 - 700nm)",
                         ["Ravg ≥85% @ 400 - 700nm @ 45° AOI"])},
          substrate="SCHOTT D 263® T eco"),
    Table("main", 102, "3977", "TECHSPEC® Nd:YAG Laser Line Mirrors", (247, 368), x=(30, 560),
          cols=["dims", "thick", *cols2("a266", "b266", "a355", "b355", "a532", "b532", "a1064", "b1064")],
          groups={**{f"a{w}": ll(f"{w}nm, 45° AOI", NDYAG_MAIN_45_266 if w == 266 else NDYAG_MAIN_45, (45, 45),
                                 dwl=str(w)) for w in (266, 355, 532, 1064)},
                  **{f"b{w}": ll(f"{w}nm, 0-45° AOI", NDYAG_MAIN_045, (0, 45), dwl=str(w))
                     for w in (266, 355, 532, 1064)}},
          substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 103, "3978", "TECHSPEC® Yb:YAG Laser Line Mirrors", (276, 433), x=(30, 560),
          cols=["dims", "thick", *cols2("a343", "b343", "a515", "b515", "a1030", "b1030")],
          groups={**{f"a{w}": ll(f"{w}nm, 45° AOI", NDYAG_MAIN_45, (45, 45), dwl=str(w)) for w in (343, 515, 1030)},
                  **{f"b{w}": ll(f"{w}nm, 0-45° AOI", NDYAG_MAIN_045, (0, 45), dwl=str(w))
                     for w in (343, 515, 1030)}},
          substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 103, "2724", "TECHSPEC® Excimer Laser Mirrors", (657, 680), x=(30, 560),
          cols=["dwl", "R", "-", *cols3("d12", "d25", "d50")],
          groups={"d12": ll("12.5mm", [], (45, 45), r_at_dwl=True, row={"dia": "12.5", "thick": "6.0"}),
                  "d25": ll("25.0mm", [], (45, 45), r_at_dwl=True, row={"dia": "25.0", "thick": "6.0"}),
                  "d50": ll("50.0mm", [], (45, 45), r_at_dwl=True, row={"dia": "50.0", "thick": "10.0"})},
          substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 105, "4501", "TECHSPEC® Ti:Sapphire Laser Line Mirrors", (370, 437), x=(30, 560),
          cols=["dwl", "wl", "thick", "aoi", *cols2("d12", "d25", "d50")],
          groups={g: ll("Ti:Sapphire", ["R >99.8% @ DWL"], row={"dia": d}, range_from_wl=True,
                        quote=">99.8% Reflectivity at Ti:Sapphire Fundamental and Harmonic Frequencies")
                  for g, d in (("d12", "12.7"), ("d25", "25.4"), ("d50", "50.8"))},
          substrate="Fused Silica (Corning 7980)", accuracy="λ/10"),
    Table("main", 104, "3760", "TECHSPEC® Laser Line Mirrors", (220, 402), x=(30, 560),
          cols=["dwl", "dia", "thick", *cols2("a0", "a45", "a045")],
          groups={"a0": ll("0° AOI", ["R >99% @ DWL"], (0, 0), quote=">99% Reflectivity at Design Wavelength"),
                  "a45": ll("45° AOI", ["R >99% @ DWL"], (45, 45), quote=">99% Reflectivity at Design Wavelength"),
                  "a045": ll("0-45° AOI", ["R >99% @ DWL"], (0, 45), quote=">99% Reflectivity at Design Wavelength")},
          substrate="Fused Silica", accuracy="λ/10"),
    Table("main", 104, "4450", "TECHSPEC® Zerodur Substrate Laser Mirrors", (498, 545), x=(230, 560),
          cols=["dia", *[f"S:w{w}" for w in (266, 355, 515, 532, 1030, 1064)],
                "P:" + "+".join(f"w{w}" for w in (266, 355, 515, 532, 1030, 1064)) + ":1",
                "P:" + "+".join(f"w{w}" for w in (266, 355, 515, 532, 1030, 1064)) + ":6"],
          groups={f"w{w}": ll(f"{w}nm", [], dwl=str(w), dwl_only=True) for w in (266, 355, 515, 532, 1030, 1064)},
          substrate="ZERODUR", accuracy="λ/10"),
    Table("main", 104, "4483", "TECHSPEC® Dual Band Laser Line Zerodur Mirrors", (615, 680), x=(230, 560),
          cols=["dia", "thick", "aoi", "S:a", "S:b", "P:a+b:1"],
          groups={"a": ll("532, 1064nm", [], dwl="532, 1064", dwl_only=True),
                  "b": ll("635 - 670, 1064nm", [], dwl="635 - 670, 1064", dwl_only=True)},
          substrate="ZERODUR", accuracy="λ/10"),
    Table("main", 105, "3869", "Low Cost Laser Line Mirrors", (562, 637), x=(30, 350),
          cols=["dwl", "dia", "thick", "-", *cols3("a0", "a45", qty=(1, 11))],
          groups={"a0": ll("0° AOI", ["Rabs > 99% @ DWL"], (0, 0)), "a45": ll("45° AOI", ["Rabs > 99% @ DWL"], (45, 45))},
          substrate="N-BK7", accuracy="λ/10"),
    Table("main", 105, "4214", "Low Cost Nd:YAG Multi-Line Mirrors", (671, 681), x=(30, 350),
          cols=["dwl", "dia", "thick", *cols3("a", qty=(1, 11))],
          groups={"a": ll("45° AOI", ["Rabs > 98% @ 266, 355, 532nm", "Rabs > 97% @ 1064nm"])}),
    Table("main", 106, "4503", "TECHSPEC® PeakPower High LDT Low GDD Ultrafast Mirrors", (230, 346), x=(30, 560),
          cols=["dia", "thick", "spec", "gdd", "-", "S:a", "P:a:1", "P:a:6"],
          groups={"a": G("dielectric-ultrafast", "low GDD", [], aoi=(45, 45))}, accuracy="λ/10", gap=9),
    Table("main", 106, "3924", "TECHSPEC® High Performance Low GDD Ultrafast Mirrors", (560, 676), x=(30, 560),
          cols=["wl", "spec", "gdd", *cols3("d12", "d25", "d50")],
          groups={g: G("dielectric-ultrafast", "low GDD", [], aoi=(45, 45), row={"dia": d})
                  for g, d in (("d12", "12.7"), ("d25", "25.4"), ("d50", "50.8"))},
          substrate="Fused Silica"),
    Table("main", 107, "4408", "TECHSPEC® Low GDD Dielectric Ultrafast Laser Mirrors", (200, 267), x=(30, 560),
          cols=["wl", *cols3("d12", "d25", "d50")],
          groups={g: G("dielectric-ultrafast", "low GDD", ["Rabs >99% @ DWL @ 45°"], aoi=(45, 45), row={"dia": d},
                       dwl_from_wl=True)
                  for g, d in (("d12", "12.7"), ("d25", "25.4"), ("d50", "50.8"))},
          substrate="Fused Silica", accuracy="λ/8"),
    Table("main", 108, "3936", "UltraFast Innovations (UFI) Highly Dispersive Ultrafast Mirrors", (188, 237),
          x=(30, 560), cols=["dwl", "aoi", "gdd", "wl", "R", *cols2("d12", "d25")],
          groups={g: G("dielectric-ultrafast-dispersive", "highly dispersive", [], r_at_dwl=True,
                       range_from_wl=True, row={"dia": d}) for g, d in (("d12", "12.7"), ("d25", "25.4"))},
          row={"thick": "6.35"}, substrate="Fused Silica", accuracy="λ/10 (irregularity)"),
    Table("main", 109, "UFI", "UltraFast Innovations (UFI) Specialty Ultrafast Mirrors", (193, 251), x=(30, 520),
          cols=["-", "dia", "dwl", "aoi", "wl", "gdd", "R", "S:a", "P:a:1", "P:a:10"],
          groups={"a": G("dielectric-ultrafast-dispersive", "specialty ultrafast", [], r_at_dwl=True,
                         range_from_wl=True)},
          row={"thick": "6.35"}, substrate="Fused Silica", accuracy="λ/10 (irregularity)"),
    Table("main", 115, "1752", "TECHSPEC® λ/4 Precision Spherical Mirrors", (200, 358), x=(30, 560),
          cols=["dia_in", "dia", "-", "-", "efl_in", "efl", "-", "-", "-",
                *cols2("unc", "pal", "uval", "eal", "pau", "pag")], shape="concave",
          groups={"unc": G("uncoated", "Uncoated", [], uncoated=True), "pal": metal("protected-aluminum"),
                  "uval": metal("uv-enhanced-aluminum"), "eal": metal("enhanced-aluminum"),
                  "pau": metal("protected-gold"), "pag": metal("protected-silver")},
          substrate="BOROFLOAT®", accuracy="λ/4"),
    Table("main", 115, "4589", "TECHSPEC® Broadband Dielectric Spherical Mirrors", (522, 682), x=(30, 560),
          cols=["dia_in", "-", "dia", "-", "efl_in", "efl", "-", "-", "-", *cols2("uv", "vis", "nir")],
          shape="concave",
          groups={g: G("dielectric-broadband", f"{lo} - {hi}nm Coating",
                       ["Average Reflectivity >99%"], design_range=(lo, hi),
                       quote="Average Reflectivity >99% Over Broad UV, Visible, and NIR Wavelengths")
                  for g, lo, hi in (("uv", 320, 450), ("vis", 400, 750), ("nir", 750, 1100))},
          substrate="BOROFLOAT®",
          note="table columns are offset under their headers (Inches | Tol. | mm ...); mm diameter is the 3rd cell"),
    Table("main", 116, "3647", "TECHSPEC® Convex Mirrors", (176, 258), x=(30, 560),
          cols=["dia", "efl", "roc", "-", "thick", *cols3("pal", "eal", "pau", "pag")], shape="convex",
          groups={"pal": metal("protected-aluminum"), "eal": metal("enhanced-aluminum"),
                  "pau": metal("protected-gold"), "pag": metal("protected-silver")},
          substrate="N-BK7", accuracy="λ/2"),
    Table("main", 116, "1909", "Concave Spherical Mirrors", (436, 512), x=(30, 560),
          cols=["dia", "efl", "roc", "-", *cols3("pal", "pau", qty=(1, 50))], shape="concave",
          groups={"pal": metal("protected-aluminum"), "pau": metal("protected-gold")},
          substrate="glass", note="edge thickness column not stored as centre thickness"),
]

# Families seen in the catalogs' mirror sections that are deliberately not imported.
SKIPPED_FAMILIES: list[tuple[str, int, str, str, str]] = [
    ("main", 90, "1669", "Precision Optical Flat Mirrors",
     "coated price is substrate code + coating adder (no single listed price); uncoated items are not mirrors"),
    ("main", 90, "3754", "λ/20 First Surface Mirrors", "price table has no text layer (vector outlines)"),
    ("main", 92, "1729", "λ/8 Precision Elliptical Flat Mirrors", "out of scope: elliptical outline"),
    ("main", 93, "3863", "Extreme Ultraviolet (EUV) Mirrors",
     "price table has no text layer (vector outlines); flats imported from the Laser Optics catalog"),
    ("main", 95, "4588", "Broadband Dielectric Elliptical Flat Mirrors", "out of scope: elliptical outline"),
    ("main", 97, "4002", "Ultrafast-Enhanced Silver Laser Mirrors",
     "price tables have no text layer (vector outlines); imported from the Laser Optics catalog"),
    ("main", 100, "4572", "ZERODUR® Mirror Substrates", "uncoated substrates, not mirrors"),
    ("main", 100, "4300", "λ/20 Fused Silica Right Angle Mirrors", "out of scope: right-angle prism mirror"),
    ("main", 101, "3592", "Broadband Dielectric Coated Right Angle Mirrors", "out of scope: right-angle prism mirror"),
    ("main", 101, "1930", "Right Angle Mirrors", "out of scope: right-angle prism mirror"),
    ("main", 101, "2233", "90° Specialty Mirrors", "out of scope: right-angle prism mirror"),
    ("main", 102, "4266", "TECHSPEC® Dual Band Laser Line Mirrors",
     "no family web code printed with this table; imported from the Laser Optics catalog (p.67)"),
    ("main", 105, "4448", "Polarization Maintaining Mirrors",
     "spec cells split irregularly in the text layer; imported from the Laser Optics catalog (p.68)"),
    ("main", 107, "4249", "Dual Band Low GDD Ultrafast Mirrors",
     "price table has no text layer (vector outlines); imported from the Laser Optics catalog"),
    ("main", 108, "4058", "UFI Ultra-Broadband Complementary Chirped Mirror Pairs", "sold as a matched pair"),
    ("main", 109, "3930", "Laser Mirror Substrates", "uncoated substrates, not mirrors"),
    ("main", 110, "3899", "Off-Axis Parabolic Mirrors", "out of scope: off-axis parabolic"),
    ("main", 111, "3899", "100Å Off-Axis Parabolic Mirrors (continued)", "out of scope: off-axis parabolic"),
    ("main", 112, "4397", "High Performance Fused Silica OAP Mirrors", "out of scope: off-axis parabolic"),
    ("main", 112, "4412", "Ultraviolet OAP Mirrors", "out of scope: off-axis parabolic"),
    ("main", 112, "3900", "Off-Axis Parabolic Mirror Mounting Plates", "out of scope: mount"),
    ("main", 113, "3912", "OAP Mirrors with Alignment Through Holes", "out of scope: off-axis parabolic"),
    ("main", 113, "3994", "Off-Axis Ellipsoidal Mirrors", "out of scope: ellipsoidal"),
    ("main", 114, "1660", "Precision Parabolic Mirrors", "out of scope: parabolic"),
    ("main", 114, "3889", "Concave Laser Line Mirrors", "price table has no text layer (vector outlines)"),
    ("main", 166, "3150", "High Performance Hot Mirrors", "out of scope: dichroic filter (hot mirror)"),
    ("main", 166, "1492", "Hot Mirrors", "out of scope: dichroic filter (hot mirror)"),
    ("main", 167, "3149", "High Performance Cold Mirrors", "out of scope: dichroic filter (cold mirror)"),
    ("main", 211, "1413", "45° Rod Mirrors", "out of scope: rod prism mirror"),
    ("main", 301, "4054", "Optotune Fast Steering Mirrors", "out of scope: steering mirror assembly"),
    ("main", 301, "4314", "Optotune Fine Steering Mirrors", "out of scope: steering mirror assembly"),
    ("main", 456, "1669", "Precision Optical Flat Mirrors (testing section)",
     "coated price is substrate code + coating adder (no single listed price)"),
    ("main", 466, "4657", "Acktar Diffusive Mirror Foils", "out of scope: diffuse reflector foil"),
    ("laser", 121, "4528", "Yb-Doped Dichroic Mirrors", "out of scope: dichroic beamsplitter"),
    ("laser", 69, "4058", "UFI Ultra-Broadband Complementary Chirped Mirror Pairs", "sold as a matched pair"),
    ("laser", 78, "3592", "Broadband Dielectric Coated Right Angle Mirrors", "out of scope: right-angle prism mirror"),
    ("laser", 80, "3930", "Laser Mirror Substrates", "uncoated substrates, not mirrors"),
    ("laser", 80, "3950", "Uncoated Laser Window Substrates", "not a mirror (window)"),
    ("laser", 81, "4081", "Superpolished Substrates", "uncoated substrates, not mirrors"),
]


# ====================================================================== catalogs

@dataclass
class Catalog:
    key: str
    name: str
    path: Path
    date: datetime
    doc: object = None

    @lru_cache(maxsize=None)
    def words(self, page: int) -> tuple:
        """(x0, y0, x1, y1, text) of the page's text layer (1-based page number)."""
        return tuple((w[0], w[1], w[2], w[3], norm(w[4])) for w in self.doc[page - 1].get_text("words"))

    @lru_cache(maxsize=None)
    def text(self, page: int) -> str:
        return norm(self.doc[page - 1].get_text())

    def __hash__(self):
        return hash(self.key)


def _pdf_date(s: str | None) -> datetime | None:
    m = re.match(r"D:(\d{4})(\d\d)(\d\d)(\d\d)?(\d\d)?(\d\d)?(?:([+-])(\d\d)'?(\d\d)?)?", s or "")
    if not m:
        return None
    y, mo, d, h, mi, se = (int(g or 0) for g in m.groups()[:6])
    tz = timezone.utc
    if m.group(7):
        off = timedelta(hours=int(m.group(8)), minutes=int(m.group(9) or 0))
        tz = timezone(off if m.group(7) == "+" else -off)
    return datetime(y, mo, d, h, mi, se, tzinfo=tz)


def open_catalog(path: Path) -> Catalog:
    try:
        import pymupdf
    except ImportError as e:  # pragma: no cover
        raise SystemExit("PyMuPDF is required: pip install -e '.[catalogs]'") from e
    doc = pymupdf.open(str(path))
    key = None
    for k, (_, pages, _, hint) in CATALOGS.items():
        if hint in path.name.lower():
            key = k
    if key is None:
        key = next((k for k, v in CATALOGS.items() if v[1] == doc.page_count), None)
    if key is None:
        raise SystemExit(f"unrecognised Edmund catalog: {path}")
    name, pages, fallback, _ = CATALOGS[key]
    date = _pdf_date(doc.metadata.get("creationDate")) or datetime.fromisoformat(fallback).replace(tzinfo=timezone.utc)
    return Catalog(key, name, path, date, doc)


# ====================================================================== table -> rows

@dataclass
class Row:
    y: float
    cells: dict[int, str]           # column index -> text
    error: str | None = None
    stocks: list[str] = field(default_factory=list)


def _lines(words, tol=2.0):
    out: list[list] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        yc = (w[1] + w[3]) / 2
        if out and abs(out[-1][0] - yc) < tol:
            out[-1][1].append(w)
        else:
            out.append([yc, [w]])
    return out


def _cluster(words, gap):
    """Group a row's words into cells by horizontal overlap/proximity."""
    cells: list[list] = []
    for w in sorted(words, key=lambda w: w[0]):
        if cells and w[0] <= cells[-1][1] + gap:
            cells[-1][1] = max(cells[-1][1], w[2])
            cells[-1][2].append(w)
        else:
            cells.append([w[0], w[2], [w]])
    out = []
    for x0, x1, ws in cells:
        text = " ".join(" ".join(t[4] for t in sorted(L, key=lambda t: t[0])) for _, L in _lines(ws, tol=2.6))
        out.append(((x0 + x1) / 2, x0, x1, text))
    return out


TEXT_COLS = {"-", "spec", "gdd"}  # free-text columns whose text may be split into several pieces


def _rotated(w) -> bool:
    """Vertical text (section tabs in the margins, big rotated wavelength labels)."""
    return len(w[4]) >= 3 and (w[3] - w[1]) >= 9 and (w[3] - w[1]) > 1.1 * (w[2] - w[0])


def table_rows(words, t: Table) -> list[Row]:
    """Rows of a table: anchors are text lines holding a stock number; other words in the
    region join the nearest anchor (multi-line cells); cells are matched to columns by x."""
    region = [w for w in words if t.x[0] <= (w[0] + w[2]) / 2 <= t.x[1] and t.y[0] <= (w[1] + w[3]) / 2 <= t.y[1]
              and not _rotated(w)]
    lines = _lines(region)
    anchors = [y for y, L in lines if any(STOCK_RE.fullmatch(w[4].rstrip("*†")) for w in L)]
    if not anchors:
        return []
    spacing = min((b - a for a, b in zip(anchors, anchors[1:])), default=16.0)
    reach = max(spacing * 0.55, 2.5)
    groups: dict[float, list] = {a: [] for a in anchors}
    for y, L in lines:
        a = min(anchors, key=lambda a: abs(a - y))
        if abs(a - y) <= reach:
            groups[a] += L
    rows_cells = {a: _cluster(ws, t.gap) for a, ws in groups.items()}
    n = len(t.cols)
    full = [c for c in rows_cells.values() if len(c) == n]
    if not full:
        raise Skip(f"no row with {n} cells in table {t.tid}")
    centers = [sum(c[i][0] for c in full) / len(full) for i in range(n)]
    halfgap = min((b - a for a, b in zip(centers, centers[1:])), default=50.0) / 2
    rows = []
    for a, cells in rows_cells.items():
        row = Row(y=a, cells={})
        for cx, x0, x1, text in cells:
            i = min(range(n), key=lambda i: abs(centers[i] - cx))
            if abs(centers[i] - cx) > max(halfgap, 4.0) * 1.2 and t.cols[i] not in TEXT_COLS:
                row.error = "cell layout does not match the table columns"
            if i in row.cells:
                if t.cols[i] not in TEXT_COLS:
                    row.error = "cell layout does not match the table columns"
                row.cells[i] = f"{row.cells[i]} {text}" if row.cells[i] else text
            else:
                row.cells[i] = text
        row.stocks = [m for v in row.cells.values() for m in STOCK_RE.findall(v)]
        rows.append(row)
    return rows


# ====================================================================== rows -> listings

@dataclass
class Listing:
    stock: str
    cat: Catalog
    table: Table
    group: str
    price: float | None = None
    tiers: list[tuple[int, float]] = field(default_factory=list)
    values: dict = field(default_factory=dict)
    error: str | None = None


def _col(t: Table, role: str) -> list[int]:
    return [i for i, c in enumerate(t.cols) if c == role]


def row_listings(row: Row, t: Table, cat: Catalog) -> list[Listing]:
    """Expand one table row into a listing per coating/size group holding a stock number."""
    base: dict = dict(t.row)
    for i, c in enumerate(t.cols):
        if ":" not in c and c != "-" and i in row.cells:
            base[c] = row.cells[i]
    out = []
    for gname, g in t.groups.items():
        sidx = _col(t, f"S:{gname}")
        if not sidx:
            continue
        cell = row.cells.get(sidx[0])
        if blank(cell):
            continue
        m = STOCK_RE.fullmatch(norm(cell).rstrip("*†"))
        if not m:
            out += [Listing(s, cat, t, gname, error=f"unexpected stock cell {cell!r}")
                    for s in STOCK_RE.findall(cell or "")]
            continue
        L = Listing(m.group(1), cat, t, gname, values={**base, **g.get("row", {})})
        if row.error:
            L.error = row.error
        prices = {}
        for i, c in enumerate(t.cols):
            if c.startswith("P:") and gname in c.split(":")[1].split("+"):
                q = int(c.split(":")[2])
                prices[q] = price(row.cells.get(i))
                if prices[q] is None and not blank(row.cells.get(i)) and not L.error:
                    L.error = f"unparsed price {row.cells.get(i)!r}"
        if not L.error:
            if prices.get(1) is None:
                L.error = ("no listed price (call for availability/pricing)" if any(
                    norm(row.cells.get(i) or "") in ("*", "-") for i, c in enumerate(t.cols)
                    if c.startswith("P:") and gname in c.split(":")[1].split("+"))
                    else "no qty-1 price in the text layer")
            else:
                L.price = prices[1]
                L.tiers = sorted((q, p) for q, p in prices.items() if q > 1 and p is not None)
        out.append(L)
    return out


def table_listings(cat: Catalog, t: Table, words=None) -> list[Listing]:
    words = cat.words(t.page) if words is None else words
    out = []
    for row in table_rows(words, t):
        out += row_listings(row, t, cat)
    return out


# ====================================================================== listing -> Part

def resolve_material(s: str | None) -> str | None:
    if not s:
        return None
    s = norm(s).replace("®", "")
    cands = [s, re.sub(r"\([^)]*\)", "", s).strip(), *re.findall(r"\(([^)]+)\)", s),
             re.sub(r"(?i)\bsingle crystal\b|\bUV\b", "", s).strip()]
    for c in cands:
        if c and materials.resolve(c):
            return materials.get(c).name
    return None


def _dwl(L: Listing) -> list[tuple[float, float]] | None:
    g = L.table.groups[L.group]
    src = g.get("dwl") or L.values.get("dwl")
    if src is None and g.get("dwl_from_wl"):
        src = L.values.get("wl")
    return parse_wls(src) if src else None


def build_coating(L: Listing) -> tuple[Coating, dict]:
    t, g, v = L.table, L.table.groups[L.group], L.values
    checks: dict = {}
    if g.get("uncoated"):
        raise Skip("uncoated substrate (not a mirror)")
    kind = g["kind"]
    if g.get("by_cname"):
        kind = g["by_cname"].get(norm(v.get("cname", "")), None)
        if kind is None:
            raise Skip(f"unknown coating name {v.get('cname')!r}")
    dwl = _dwl(L)
    specs = list(g.get("specs") or [])
    if g.get("by_wl"):
        specs = g["by_wl"].get(norm(v.get("wl", "")))
        if specs is None:
            raise Skip(f"no coating spec for wavelength range {v.get('wl')!r}")
    if v.get("spec"):
        specs = [v["spec"]] + specs
    bands: list[CoatingBand] = []
    for s in specs:
        for b in parse_spec(s, dwl=dwl, default_range=g.get("default_range") or g.get("design_range")):
            if b not in bands:
                bands.append(b)
    if specs and not bands:
        raise Skip("coating spec text without a parseable wavelength band")
    if g.get("r_at_dwl") and v.get("R"):
        r = norm(v["R"])
        m = re.fullmatch(r"(>|>=|≥)?\s*(\d+(?:\.\d+)?)", r)
        wl_points = dwl or []
        if m and wl_points:
            label = f"R{m.group(1) or ' '}{m.group(2)}% @ DWL".replace("  ", " ")
            aoi = v.get("aoi")
            if aoi:
                label += f" ({norm(aoi).replace(' ', '')}°)"
            for lo, hi in wl_points:
                b = CoatingBand(min_nm=lo, max_nm=hi, spec=label)
                if b not in bands:
                    bands.append(b)
    if g.get("range_from_wl") and v.get("wl"):
        for lo, hi in parse_wls(v["wl"]):
            b = CoatingBand(min_nm=lo, max_nm=hi, spec="design wavelength range (table)")
            if b not in bands:
                bands.append(b)
    if g.get("design_range") and not bands:
        lo, hi = g["design_range"]
        bands.append(CoatingBand(min_nm=lo, max_nm=hi, spec="coating design range (table header)"))
    if g.get("dwl_only") and dwl and not bands:
        bands = [CoatingBand(min_nm=lo, max_nm=hi, spec="HR @ design wavelength (no reflectance stated)")
                 for lo, hi in dwl]
    if not bands and not g.get("design_range") and kind not in ("metallic",):
        checks["coating_bands"] = "none stated in catalog"
    # text-layer verification of the spec strings
    page_cat, page_no = (L.cat.key, t.page)
    if g.get("spec_page"):
        page_cat, page_no = g["spec_page"]
    verify = [g["quote"]] if g.get("quote") else [s for s in specs if s != v.get("spec")]
    if verify:
        txt = None
        if page_cat == L.cat.key:
            txt = squash(L.cat.text(page_no))
        elif _CATS.get(page_cat):
            txt = squash(_CATS[page_cat].text(page_no))
        if txt is not None:
            checks["coating_text_in_text_layer"] = all(squash(s) in txt for s in verify)
    aoi = g.get("aoi")
    if v.get("aoi"):
        aoi = parse_aoi(v["aoi"]) or aoi
    text_parts = []
    name = g.get("name") or ""
    if v.get("cname"):
        name = norm(v["cname"])
    if name:
        text_parts.append(name)
    if specs:
        text_parts.append("; ".join(norm(s) for s in specs))
    if g.get("spec_page"):
        text_parts.append(f"(spec: {CATALOGS[g['spec_page'][0]][0]} p.{g['spec_page'][1]})")
    if v.get("gdd"):
        text_parts.append(f"GDD: {norm(v['gdd'])}")
    if dwl:
        text_parts.append("DWL " + ", ".join(f"{lo:g}" if lo == hi else f"{lo:g}-{hi:g}" for lo, hi in dwl) + " nm")
    return Coating(kind=kind, bands=bands, aoi_deg=tuple(aoi) if aoi else None,
                   text=" | ".join(text_parts) or None), checks


def build_mirror(L: Listing) -> tuple[MirrorSpec, dict]:
    t, v = L.table, L.values
    checks: dict = {}
    shape = t.shape
    if v.get("type"):
        ty = norm(v["type"]).lower()
        shape = "concave" if "concave" in ty else "convex" if "convex" in ty else "flat" if "flat" in ty else None
        if shape is None:
            raise Skip(f"unknown mirror type {v['type']!r}")
    if "dims" in v:
        d = parse_dims(v["dims"])
    elif "dia" in v:
        dia = num(v["dia"])
        if dia is None:
            raise Skip(f"unparsed diameter {v['dia']!r}")
        d = {"outline": "round", "diameter": dia}
    else:
        raise Skip("no size in the text layer")
    if d["outline"] == "round":
        diameter, w, h = d["diameter"], None, None
    else:
        w, h = d["width"], d["height"]
        diameter = round(math.hypot(w, h), 3)
    if not 0.5 <= diameter <= 1000:
        raise Skip(f"implausible size {diameter} mm")
    if v.get("dia_in"):
        din = num(v["dia_in"])
        ok = din is not None and abs(din * 25.4 - diameter) <= 0.01 * diameter + 0.1
        checks["diameter_inch_vs_mm"] = {"inch": din, "mm": diameter, "passed": ok}
        if not ok:
            raise Skip("inch and mm diameters disagree (column misread?)")
    thick = num(v["thick"].split("±")[0]) if v.get("thick") else None
    if v.get("thick") and thick is None:
        raise Skip(f"unparsed thickness {v['thick']!r}")
    roc = efl = None
    if shape != "flat":
        efl = num(v.get("efl")) if v.get("efl") else None
        r = num(v.get("roc")) if v.get("roc") else None
        if v.get("efl_in") and efl is not None:
            fin = num(v["efl_in"])
            ok = fin is not None and abs(abs(fin) * 25.4 - abs(efl)) <= 0.01 * abs(efl) + 0.1
            checks["efl_inch_vs_mm"] = {"inch": fin, "mm": efl, "passed": ok}
            if not ok:
                raise Skip("inch and mm focal lengths disagree (column misread?)")
        if r is not None and efl is not None:
            ok = abs(abs(r) - 2 * abs(efl)) <= ROC_TOL * abs(r)
            checks["roc_vs_efl"] = {"roc_mm": abs(r), "efl_mm": efl, "tolerance": ROC_TOL, "passed": ok}
            if not ok:
                raise Skip("stated ROC inconsistent with stated EFL (ROC != 2f)")
            roc = abs(r)
        elif r is not None:
            roc = abs(r)
        elif efl is not None:
            roc = 2 * abs(efl)
            checks["roc_vs_efl"] = {"roc_mm": roc, "efl_mm": efl, "derived": "ROC = 2f (only EFL printed)"}
        else:
            raise Skip("curved mirror without stated ROC or focal length")
        if roc <= diameter / 2:
            raise Skip("stated geometry is not physical (ROC <= semi-diameter)")
        efl = roc / 2 if shape == "concave" else -roc / 2
    acc = norm(v["acc"]) if v.get("acc") else t.accuracy
    m = MirrorSpec(shape=shape, diameter_mm=diameter, outline=d["outline"], width_mm=w, height_mm=h,
                   roc_mm=roc, efl_mm=efl, thickness_mm=thick,
                   substrate=resolve_material(t.substrate) or t.substrate, surface_accuracy=acc)
    return m, checks


def family_url(code: str) -> str:
    return f"{SITE}/{code}"


def source_for(L: Listing) -> Source:
    note = f"Edmund Optics 2026 {L.cat.name}, page {L.table.page}"
    if len(L.table.codes) > 1:
        note += f" (family codes printed for this table: {', '.join(L.table.codes)})"
    return Source(kind="catalog-pdf", url=family_url(L.table.family), retrieved_at=L.cat.date, note=note)


def build_part(listings: list[Listing]) -> Part:
    """Part from the listings of one stock number (newest catalog first)."""
    good = [L for L in listings if not L.error]
    if not good:
        raise Skip(listings[0].error)
    L = good[0]
    coating, checks = build_coating(L)
    mirror, mchecks = build_mirror(L)
    checks.update(mchecks)
    tiers = list(L.tiers)
    others = []
    for o in listings:
        if o is L:
            continue
        others.append({"catalog": o.cat.name, "page": o.table.page, "family": o.table.family,
                       "unit_price": o.price, **({"error": o.error} if o.error else {})})
        if not tiers and o.tiers and o.price == L.price and o.cat.key != L.cat.key:
            tiers = list(o.tiers)
            checks["tiers_source"] = f"{o.cat.name} p.{o.table.page} (same qty-1 price)"
    if others:
        checks["other_listings"] = others
    for q, p in tiers:
        if p > L.price:
            raise Skip("volume price above qty-1 price (misread columns?)")
    url_code = L.table.family
    if len(L.table.codes) > 1:
        single = [o for o in good if len(o.table.codes) <= 1 and o is not L]
        if single:
            url_code = single[0].table.family
            checks["family_code"] = (f"{L.cat.name} prints several codes ({', '.join(L.table.codes)}); "
                                     f"using {url_code} from {single[0].cat.name} p.{single[0].table.page}")
        else:
            checks["family_code"] = f"ambiguous: codes printed {', '.join(L.table.codes)}; using the first"
    if L.table.note:
        checks["table_note"] = L.table.note
    offer = Offer(vendor=VENDOR, sku=L.stock, url=family_url(url_code), currency="USD", unit_price=L.price,
                  tiers=[PriceTier(min_quantity=q, unit_price=p) for q, p in tiers], buyable=True,
                  in_stock=None, retrieved_at=L.cat.date)
    size = (f"Ø{mirror.diameter_mm:g} mm" if mirror.outline == "round"
            else f"{mirror.width_mm:g} x {mirror.height_mm:g} mm")
    gname = L.table.groups[L.group].get("name") or ""
    if L.values.get("cname"):
        gname = norm(L.values["cname"])
    title = norm(L.table.title.replace("TECHSPEC®", "").replace("TECHSPEC", ""))
    bits = [title, size]
    if mirror.roc_mm:
        bits.append(f"EFL {mirror.efl_mm:g} mm")
    dwl = _dwl(L)
    if dwl:
        bits.append(", ".join(f"{lo:g}" if lo == hi else f"{lo:g}-{hi:g}" for lo, hi in dwl) + " nm")
        gname = re.sub(r"^[\d ,.\-]+nm(, )?", "", gname)
    if gname:
        bits.append(gname)
    sources = [source_for(L)] + [source_for(o) for o in listings if o is not L]
    return Part(id=f"{VENDOR}:{L.stock}", vendor=VENDOR, part_number=L.stock, title=", ".join(bits),
                category="mirror", family=title, offer=offer, coating=coating, mirror=mirror,
                sources=sources, checks=checks)


# ====================================================================== discovery / items

_CATS: dict[str, Catalog] = {}


def covered_pages() -> set[tuple[str, int]]:
    return {(t.cat, t.page) for t in TABLES} | {(c, p) for c, p, *_ in SKIPPED_FAMILIES}


def family_titles(cat: Catalog, page: int) -> list[tuple[str, str]]:
    """(title, web code) of family headers on a page: '<title> ... www.edmundoptics.com/<code>'."""
    out = []
    for _, L in _lines(cat.words(page), tol=4.5):
        L = sorted(L, key=lambda w: w[0])
        for i, w in enumerate(L):
            m = re.fullmatch(r"www\.edmundoptics\.com/(\w+)", w[4])
            if m is None and w[4] == "ID" and i and L[i - 1][4] == "Family" and i + 1 < len(L):
                m = re.fullmatch(r"(\d+)", L[i + 1][4])
                i -= 1
            if m:
                out.append((" ".join(x[4] for x in L[:i]), m.group(1)))
                break
    return out


def unreviewed_pages(cat: Catalog) -> list[tuple[int, str, str]]:
    """Mirror families (by printed family header) on pages not described by TABLES or
    SKIPPED_FAMILIES, so a new catalog edition can't silently lose families."""
    out = []
    covered = covered_pages()
    for p in range(1, cat.doc.page_count + 1):
        if (cat.key, p) in covered:
            continue
        for title, code in family_titles(cat, p):
            if re.search(r"\bMirrors?\b", title) and not re.search(r"(?i)\bmounts?\b|holder|adapter", title):
                out.append((p, code, title))
    return out


def _raise(msg: str):
    def go():
        raise Skip(msg)
    return go


def collect(cats: list[Catalog], log=lambda *a: None) -> tuple[dict[str, list[Listing]], list[tuple[str, str]]]:
    """Listings per stock number (newest catalog first) and family-level skips."""
    by_stock: dict[str, list[Listing]] = {}
    fam_skips: list[tuple[str, str]] = []
    order = {k: i for i, k in enumerate(CATALOG_ORDER)}
    for cat in sorted(cats, key=lambda c: order[c.key]):
        for t in [t for t in TABLES if t.cat == cat.key]:
            try:
                ls = table_listings(cat, t)
            except Skip as e:
                fam_skips.append((f"table:{t.tid}", str(e)))
                continue
            if not ls:
                fam_skips.append((f"table:{t.tid}", "no rows found in the text layer"))
            log(f"{cat.key} p{t.page} {t.family} {t.title[:50]}: {len(ls)} listings, "
                f"{sum(1 for L in ls if L.error)} with errors")
            for L in ls:
                by_stock.setdefault(L.stock, []).append(L)
        for c, p, code, title, why in SKIPPED_FAMILIES:
            if c == cat.key:
                fam_skips.append((f"family:{code}@{c}p{p} {title}", why))
        for p, code, title in unreviewed_pages(cat):
            fam_skips.append((f"family:{code}@{cat.key}p{p} {title[:60]}",
                              "unreviewed mirror family (not described in TABLES)"))
    return by_stock, fam_skips


def items(cats: list[Catalog], log=lambda *a: None):
    global _CATS
    _CATS = {c.key: c for c in cats}
    by_stock, fam_skips = collect(cats, log)
    for key, why in fam_skips:
        yield key, _raise(why)
    for stock, ls in by_stock.items():
        yield f"{VENDOR}:{stock}", (lambda ls=ls: build_part(ls))


def default_catalogs() -> list[Path]:
    return sorted(CATALOG_DIR.glob("*.pdf"))


def cli(argv: list[str]) -> None:
    import argparse

    from .base import run
    p = argparse.ArgumentParser(prog="optoparts import edmund_mirrors",
                                description="Import Edmund Optics mirrors from Edmund's 2026 PDF catalogs")
    p.add_argument("--catalog", nargs="+", type=Path, help=f"catalog PDFs (default: {CATALOG_DIR}/*.pdf)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    paths = a.catalog or default_catalogs()
    if not paths:
        raise SystemExit(f"no catalogs found in {CATALOG_DIR}")
    cats = [open_catalog(Path(x)) for x in paths]

    def log(s):
        print(s, file=sys.stderr, flush=True)
    run(REPORT_NAME, items(cats, log if a.verbose else (lambda *x: None)), verbose=a.verbose, dry_run=a.dry_run)

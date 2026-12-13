"""Edmund Optics aspheric lenses, cylindrical lenses and off-axis parabolic (OAP) mirrors,
from Edmund's 2026 print catalogs (PDF, local copies only; the website is never contacted).

These parts are catalogue components (``ComponentSpec``), not ray traced: the stated
EFL/BFL/NA etc. are recorded as printed.

Pipeline
--------
* Text: PyMuPDF words of the declared catalog pages (``edmund.pdf_rows``: rotated side-tab
  labels dropped, words clustered into rows by height).
* Tables: column headers (and spec boxes) are vector outlines without a text layer, so each
  table is declared in ``TABLES`` (read off the rendered page once): its vertical extent on the
  page (``y``, PDF points), an optional horizontal window (to drop chart ticks next to it), and
  its column layout ``fields``. A table row (any row in the window holding a stock number) must
  match the layout *exactly* (one regular expression over the whole row); otherwise every stock
  number in that row is skipped with a reason.
* Stock-number columns (``S:<coating>``) are followed by the price columns they share (``P``);
  the first price column is the qty-1 unit price, further columns become volume ``tiers``
  (minimum quantities declared per table).
* A stock number listed in several catalogs is built from the newest catalog's listing
  (its price, ``retrieved_at`` = that catalog's creation date); the other listings must agree on
  diameter/size and EFL (1 %) and may only fill in values the newest listing lacks.
* Tables printed as images (no text layer) and tables without a printed price are recorded in
  the report with a reason (image-only tables cannot even name their stock numbers).
"""
from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..schema import Coating, CoatingBand, ComponentSpec, Offer, Part, PriceTier, Source
from .base import Skip
from .edmund import CATALOGS, COATINGS as EDMUND_COATINGS, CatalogInfo, family_url

VENDOR = "edmund"
REPORT_NAME = "edmund-aspheres"
ROOT = Path(__file__).resolve().parents[3]
CACHE_DIR = ROOT / ".cache" / "catalogs" / "edmund"
DATA_DIR = ROOT / "data" / "parts" / "edmund"
SITE = "https://www.edmundoptics.com"
CONSISTENCY_TOL = 0.01

# ------------------------------------------------------------------ coatings

@dataclass(frozen=True)
class Coat:
    label: str
    range_nm: tuple[float, float] | None = None
    spec: str | None = None
    kind: str = "broadband-AR"
    line_nm: float | None = None     # laser-line (V-coat) design wavelength


def _std(key: str) -> Coat:
    """Standard Edmund AR coatings (main catalog p.9, transcribed in edmund.COATINGS)."""
    kind, text, bands = EDMUND_COATINGS[key]
    lo = min(b[0] for b in bands)
    hi = max(b[1] for b in bands)
    return Coat(text, (lo, hi), "; ".join(f"{s} @ {a:g}-{b:g}nm" for a, b, s in bands), kind)


def _v(nm: float, spec: str | None = None) -> Coat:
    return Coat(f"{nm:g}nm V-Coat", None, spec, "V-coat", nm)


COATS: dict[str, Coat] = {
    "uncoated": Coat("Uncoated", kind="uncoated"),
    # precision / high precision / NIR aspheres (column headers state the bands)
    "VIS-EXT+": Coat("VIS-EXT+ (350-700nm)", (350, 700)),
    "NIR+": Coat("NIR+ (600-1050nm)", (600, 1050)),
    "SWIR+": Coat("SWIR+ (900-1700nm)", (900, 1700)),
    # TECHSPEC aspheric lenses p.51: band not stated on the page
    "VIS": Coat("VIS Coated"),
    "NIR": Coat("NIR Coated"),
    # fused silica aspheres p.52 spec box
    "FS-UV": Coat("UV", (250, 425), "Ravg <=1.5%"),
    "FS-UV-VIS": Coat("UV-VIS", (250, 700), "Ravg <2.5%"),
    "FS-VIS": Coat("VIS", (425, 675), "Ravg <1.5%"),
    "FS-NIR": Coat("NIR", (600, 1050), "Ravg <=1.5%"),
    # laser line V-coats
    "V266": _v(266, "Rabs <0.25% @ DWL"),
    "V355": _v(355, "Rabs <0.25% @ DWL"),
    "V532": _v(532, "Rabs <0.25% @ DWL"),
    "V1064": _v(1064, "Rabs <0.25% @ DWL"),
    "V1550": _v(1550),
    # LightPath Geltech p.54 spec box
    "GT-VIS": Coat("VIS", (350, 700), "Ravg <=0.5%"),
    "GT-NIR": Coat("NIR", (600, 1050), "Rabs <1.0%"),
    "GT-IR": Coat("IR", (1050, 1600), "Rabs <1.0%"),
    # molded acrylic aspheres p.56 spec box
    "AC-VIS": Coat("VIS Coated", (450, 650), "Ravg <0.5%"),
    "AC-NIR": Coat("NIR Coated", (700, 1100), "Ravg <0.5%"),
    # Powell lenses
    "PW-VIS": Coat("BBAR (400-500nm)", (400, 500), "Rabs <1.0%"),
    "PW-NIR": Coat("BBAR (500-850nm)", (500, 850), "Rabs <1.5%"),
    # silicon aspheres p.74
    "Si-1.65-3": Coat("BBAR 1.65-3µm", (1650, 3000), "Ravg <1%"),
    "Si-3-5": Coat("BBAR 3-5µm", (3000, 5000), "Ravg <3%"),
    # fast axis collimators
    "FAC": Coat("AR 790-990nm", (790, 990), "Ravg <1%"),
    # standard AR coatings
    "MgF2": _std("MgF2"), "VIS 0°": _std("VIS 0°"), "VIS-NIR": _std("VIS-NIR"),
    "NIR I": _std("NIR I"), "NIR II": _std("NIR II"), "UV-VIS": _std("UV-VIS"),
    # OAP metallic coatings (bands not stated on the OAP pages)
    "Protected Aluminum": Coat("Protected Aluminum", kind="protected-aluminum"),
    "UV Enhanced Aluminum": Coat("UV Enhanced Aluminum", kind="enhanced-aluminum"),
    "Protected Gold": Coat("Protected Gold", kind="protected-gold"),
    "Bare Gold": Coat("Bare Gold", kind="bare-gold"),
    "Protected Silver": Coat("Protected Silver", kind="protected-silver"),
}

# ------------------------------------------------------------------ fields

NUM = r"-?\d+(?:\.\d+)?"
PH = r"N/A|[-–—*]"
FIELD_RX: dict[str, str] = {
    "size": rf"\d+(?:\.\d+)?(?: Dia\.| x \d+(?:\.\d+)?)?",   # '25.0 Dia.', '25.4' (dia.) or '12.5 x 25.0'
    "lxw": r"\d+(?:\.\d+)? x \d+(?:\.\d+)?",
    "od": r"\d+(?:\.\d+)?(?: x \d+(?:\.\d+)?)?",
    "glass": r"Fused Silica|[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*",
    "shape": r"PCX|PCV|DCX|Meniscus",
    "twe": r"< ?\d*\.?\d+",
    "code": r"\d{6}",
    "window": r"\d*\.?\d+(?: \([A-Za-z0-9]+\))?|[–-]",
    "ca_lxw": r"\d+(?:\.\d+)? x \d+(?:\.\d+)?",
    "strehl": r">0\.8, (?:by design|tested)",
    "sq": r"\d+-\d+",
    "vcoat": r"Rabs <0\.25% @ \d+nm",
    "ldt": r"\d+(?:\.\d+)? J/cm2 @ \d+nm, 20ns, 20Hz",
    "bfl_star": rf"{NUM}\*?",
}
TEXT_FIELDS = {"size", "lxw", "od", "glass", "shape", "twe", "code", "window", "ca_lxw", "strehl", "sq",
               "vcoat", "ldt"}
STOCK_RX = rf"#\d\d-\d{{3}}\*?|{PH}"
PRICE_RX = rf"\$\d{{1,3}}(?:,\d{{3}})*\.\d\d|{PH}"
STOCK = re.compile(r"#(\d\d-\d{3})")


def field_rx(f: str) -> str:
    if f.startswith("S:"):
        return STOCK_RX
    if f == "P":
        return PRICE_RX
    return FIELD_RX.get(f, NUM)


# ------------------------------------------------------------------ table declarations

@dataclass(frozen=True)
class Table:
    catalog: str                       # key of edmund.CATALOGS
    page: int                          # 1-based
    name: str                          # table title (Part.family)
    web: str                           # family web code
    y: tuple[float, float]             # vertical extent (PDF points)
    fields: tuple[str, ...] = ()
    tiers: tuple[int, ...] = (1,)
    category: str = "asphere"
    subtype: str | Callable[[dict], str] = "asphere"
    material: str | None = None        # fixed substrate (else 'glass' column)
    attrs: dict = field(default_factory=dict, hash=False, compare=False)   # constant spec-box values
    x: tuple[float, float] = (0.0, 1e9)
    off_axis_deg: float | None = None
    star_note: str | None = None       # footnote for '*'-marked stock numbers
    star_coat: str | None = None       # coating that replaces the slot coating for '*'-marked stocks
    skip: str | None = None            # whole table not importable (reason)
    expect_rows: int | None = None     # number of table rows expected in the window


ASPH = ("dia", "efl", "na", "bfl", "ct", "et", "glass")
PREC_ATTRS = {"design_wavelength_nm": 587.6, "clear_aperture_%": 90, "asphere_figure_error_rms": "0.4λ @ 632.8nm",
              "surface_quality": "40-20"}


def _cyl_sub(v: dict) -> str:
    if v.get("shape") in ("PCX", "PCV"):
        return "plano-convex" if v["shape"] == "PCX" else "plano-concave"
    return "plano-convex" if v["efl"] > 0 else "plano-concave"


def _caf2_sub(v: dict) -> str:
    return "UV-asphere" if v["dwl"] < 400 else "IR-asphere"


OAP_100_ATTRS = {"surface_roughness": "<100Å RMS", "focal_length_tolerance_%": "±1"}
OAP_100 = ("dia", "efl", "pfl", "yoff", "A", "B", "C")
OAP_100_COATS = ("S:Protected Aluminum", "P", "P", "S:Bare Gold", "P", "P", "S:Protected Gold", "P", "P")

TABLES: list[Table] = [
    # ---------------- main catalog
    Table("main", 49, "TECHSPEC® High Precision Aspheric Lenses", "3991", (510, 595),
          ("dia", "efl", "na", "bfl", "dwl", "ct", "et", "glass", "S:uncoated", "P", "P",
           "S:VIS-EXT+", "S:NIR+", "S:SWIR+", "P", "P"), (1, 11), subtype="precision-asphere",
          attrs={"asphere_figure_error": "λ/40 RMS and 0.13λ PV @ 632.8nm"}, expect_rows=10),
    Table("main", 49, "TECHSPEC® High Precision Laser Grade Aspheric Lenses", "3951", (630, 680),
          ("dia", "efl", "na", "bfl", "dwl", "ct", "et", "strehl", "sq", "vcoat", "ldt", "S:V*", "P"),
          subtype="laser-asphere", material="Fused Silica",
          attrs={"asphere_figure_error": "λ/40 RMS @ 632.8nm"}, expect_rows=6),
    Table("main", 50, "TECHSPEC® Precision Aspheric Lenses", "4085", (170, 450),
          ASPH + ("S:uncoated", "P", "P", "S:VIS-EXT+", "S:NIR+", "S:SWIR+", "P", "P"), (1, 6),
          subtype="precision-asphere", attrs=PREC_ATTRS, expect_rows=33),
    Table("main", 51, "TECHSPEC® Aspheric Lenses", "2686", (195, 460),
          ASPH + ("S:uncoated", "P", "P", "S:VIS", "S:NIR", "P", "P"), (1, 6), subtype="polished-asphere",
          attrs={"design_wavelength_nm": 587.6, "clear_aperture_%": "90 (150 & 200mm dia.: 85)",
                 "asphere_figure_error_rms": "1.2λ @ 632.8nm", "surface_quality": "60-40"}, expect_rows=37),
    Table("main", 51, "TECHSPEC® Double-Sided Aspheric Lenses", "4224", (645, 680),
          ("dia", "efl", "bfl", "ct", "et", "ca", "r", "S:uncoated", "P", "P"), (1, 6),
          subtype="double-sided-asphere", material="N-BK7",
          attrs={"wavelength_range_nm": (330, 2400), "asphere_figure_error": "0.4λ RMS and 2λ PV @ 632.8nm",
                 "surface_quality": "40-20", "shape": "double-convex (R1 = -R2)",
                 "design": "1X magnification (finite conjugate)"}, expect_rows=4),
    Table("main", 52, "TECHSPEC® Fused Silica Aspheric Lenses (UV Range)", "2886", (220, 315),
          ("dia", "efl", "na", "bfl", "ct", "et", "afe", "dwl", "S:uncoated", "P", "P",
           "S:FS-UV", "S:FS-UV-VIS", "S:FS-VIS", "S:FS-NIR", "P", "P"), (1, 6),
          subtype="UV-asphere", material="UV Fused Silica", expect_rows=10),
    Table("main", 52, "TECHSPEC® Fused Silica Aspheric Lenses (VIS Range)", "2886", (360, 520),
          ("dia", "efl", "na", "bfl_star", "ct", "et", "afe", "dwl", "S:uncoated", "P", "P",
           "S:FS-UV", "S:FS-UV-VIS", "S:FS-VIS", "S:FS-NIR", "P", "P"), (1, 6),
          subtype="fused-silica-asphere", material="UV Fused Silica", expect_rows=17),
    Table("main", 53, "TECHSPEC® Precision Laser Aspheric Lenses", "4396", (170, 195),
          ASPH + ("S:uncoated", "P", "P", "S:V355", "S:V532", "S:V1064", "P", "P"), (1, 6),
          subtype="laser-asphere",
          attrs={"asphere_figure_error": "λ/2 RMS and 2.5λ PV", "clear_aperture_mm": 22.5,
                 "surface_quality": "20-10", "slope_error": "0.35µm/mm per 1mm window"}, expect_rows=3),
    Table("main", 53, "TECHSPEC® Sapphire Aspheric Lenses", "4491", (350, 375),
          ("dia", "efl", "na", "bfl", "ct", "S:uncoated", "P", "P", "S:V1064", "P", "P"), (1, 6),
          subtype="laser-asphere", material="Sapphire",
          attrs={"clear_aperture_mm": 22.5, "surface_quality": "40-20"}, expect_rows=3),
    Table("main", 53, "TECHSPEC® Near-Infrared (NIR) Aspheric Lenses", "3997", (530, 685),
          ("dia", "efl", "dwl", "na", "bfl", "ct", "et", "S:uncoated", "P", "P",
           "S:VIS-EXT+", "S:NIR+", "S:SWIR+", "S:V1550", "P", "P"), (1, 6), subtype="NIR-asphere",
          attrs={"clear_aperture_%": 90, "asphere_figure_error_rms": "1.2λ @ 632.8nm (1550nm V-coated: 0.4λ)",
                 "surface_quality": "40-20", "substrate": "S-LAH64 or N-BK7 (not stated per row)"},
          expect_rows=23),
    Table("main", 54, "LightPath® Geltech™ Molded Aspheric Lenses", "3610", (220, 570),
          ("na", "od", "efl", "ca", "wd", "ct", "twe", "dwl", "glass", "code", "window",
           "S:GT-VIS", "S:GT-NIR", "S:GT-IR", "P", "P"), (1, 11), subtype="molded-glass-asphere",
          star_note="*Rabs <1.0% @ 350 - 600nm", star_coat="GT-VIS*",
          attrs={"efl_tolerance_%": "±1"}, expect_rows=39),
    Table("main", 54, "LightPath® Laser Tool Molded Aspheric Lenses", "3363", (580, 700),
          skip="table printed as an image (no text layer)"),
    Table("main", 56, "TECHSPEC® Plastic Aspheric Lenses", "3225", (250, 320),
          skip="table printed as an image (no text layer)"),
    Table("main", 56, "Molded Acrylic Aspheric Lenses", "2734", (350, 460),
          ("dia", "efl", "fno", "bfl", "ct", "et", "S:uncoated", "P", "S:AC-VIS", "P", "S:AC-NIR", "P"),
          subtype="plastic-asphere", material="PMMA",
          attrs={"design_wavelength_nm": 632.8, "focal_length_tolerance_%": "±1.0",
                 "clear_aperture_mm_by_dia": "12.7mm: 11.4; 25.4mm: 23.9"}, expect_rows=13),
    Table("main", 56, "Small Diameter Plastic Aspheric Lenses", "3812", (580, 700),
          skip="table printed as an image (no text layer)"),
    Table("main", 57, "TECHSPEC® Plastic Hybrid Aspheric Lenses", "3200", (300, 400),
          skip="table printed as an image (no text layer)"),
    Table("main", 58, "TECHSPEC® Molded Aspheric Condenser Lenses", "3815", (200, 300),
          skip="table printed as an image (no text layer)"),
    Table("main", 58, "Molded Aspheric Condenser Lenses", "3787", (500, 700),
          skip="table printed as an image (no text layer)"),
    Table("main", 59, "Aspheric Condenser Lenses", "2454", (200, 500),
          skip="table printed as an image (no text layer)"),
    Table("main", 61, "Precision Powell Lenses", "4514", (570, 680),
          ("fan", "glass", "S:PW-VIS", "P", "P", "S:PW-NIR", "P", "P"), (1, 11), category="cylindrical-lens",
          subtype="powell", x=(0, 400),
          attrs={"diameter_mm": 8.9, "height_mm": 8.9, "index_of_refraction_nd": 1.458}, expect_rows=9),
    Table("main", 64, "TECHSPEC® Illumination Grade PCX Cylinder Lenses", "2110", (205, 685),
          ("size", "efl", "bfl", "ct", "et", "r", "glass", "S:uncoated", "P", "S:MgF2", "P",
           "S:VIS 0°", "S:VIS-NIR", "S:NIR I", "P"), category="cylindrical-lens", subtype=_cyl_sub,
          attrs={"efl_tolerance": "±3%", "surface_quality": "60-40"}, expect_rows=56),
    Table("main", 65, "TECHSPEC® Illumination Grade PCV Cylinder Lenses", "2107", (205, 465),
          ("size", "efl", "bfl", "ct", "et", "r", "glass", "S:uncoated", "P", "S:MgF2", "P",
           "S:VIS 0°", "S:VIS-NIR", "S:NIR I", "P"), category="cylindrical-lens", subtype=_cyl_sub,
          attrs={"efl_tolerance": "±3%", "surface_quality": "60-40"}, expect_rows=27),
    Table("main", 65, "TECHSPEC® Rod Lenses", "2092", (600, 680),
          ("dia", "length", "S:uncoated", "P", "P"), (1, 6), category="cylindrical-lens", subtype="rod",
          material="N-BK7", attrs={"wavelength_range_nm": (350, 2200), "surface_quality": "40-20"},
          expect_rows=9),
    Table("main", 66, "TECHSPEC® Imaging Grade Cylinder Lenses", "3794", (155, 345),
          ("size", "efl", "bfl", "ct", "et", "r", "shape", "S:uncoated", "P", "S:VIS 0°", "S:NIR I", "S:NIR II",
           "P"), category="cylindrical-lens", subtype=_cyl_sub, material="N-BK7",
          attrs={"power_pv": "1.5λ @ 632.8nm", "irregularity_pv": "λ/4 @ 632.8nm", "surface_quality": "40-20"},
          expect_rows=22),
    Table("main", 66, "TECHSPEC® Laser Grade Broadband Cylinder Lenses", "3868", (470, 560),
          ("size", "efl", "bfl", "ct", "et", "r", "shape", "S:uncoated", "P", "S:UV-VIS", "S:VIS 0°", "S:NIR I",
           "P"), category="cylindrical-lens", subtype=_cyl_sub, material="Fused Silica",
          attrs={"power_pv": "1.5λ @ 632.8nm", "irregularity_pv": "λ/4 @ 632.8nm", "surface_quality": "20-10",
                 "wedge_tolerance_arcmin": "<3"}, expect_rows=10),
    Table("main", 66, "TECHSPEC® Laser Grade Laser Line Cylinder Lenses", "3868", (598, 680),
          ("size", "efl", "bfl", "ct", "et", "r", "shape", "S:V266", "S:V355", "S:V532", "S:V1064", "P"),
          category="cylindrical-lens", subtype=_cyl_sub, material="Fused Silica", x=(200, 1e9),
          attrs={"power_pv": "1.5λ @ 632.8nm", "irregularity_pv": "λ/4 @ 632.8nm", "surface_quality": "20-10",
                 "wedge_tolerance_arcmin": "<3"}, expect_rows=9),
    Table("main", 67, "Fast Axis Collimators", "3603", (178, 222),
          ("length", "height", "width", "na", "efl", "bfl", "ca_lxw", "S:FAC", "P", "P"), (1, 11),
          category="cylindrical-lens", subtype="acylinder", material="S-TIH53",
          attrs={"surface_accuracy": "λ/4 (typical)", "transmission_%": ">99", "kind": "fast-axis collimator"},
          expect_rows=5),
    Table("main", 67, "Slow Axis Collimators", "3642", (255, 282),
          skip="out of scope: slow axis collimators are cylindrical lens arrays"),
    Table("main", 71, "TECHSPEC® Calcium Fluoride (CaF2) Aspheric Lenses", "4065", (398, 445),
          ("dia", "efl", "na", "bfl", "dwl", "ct", "et", "S:uncoated", "P", "P"), (1, 6), subtype=_caf2_sub,
          material="Calcium Fluoride (CaF2), VUV grade", x=(0, 380),
          attrs={"clear_aperture_mm": 22.5, "power": "1λ @ 632.8nm", "irregularity": "λ/2 @ 632.8nm"},
          expect_rows=6),
    Table("main", 72, "TECHSPEC® Zinc Selenide (ZnSe) Aspheric Lenses", "3894", (230, 340),
          skip="table printed as an image (no text layer)"),
    Table("main", 73, "TECHSPEC® Germanium IR Aspheric Lenses", "3335", (145, 236),
          skip="no listed price (visit website for pricing)"),
    Table("main", 74, "TECHSPEC® Silicon Aspheric Lenses", "3699", (205, 232),
          ("dia", "efl", "na", "bfl", "ct", "shape", "S:uncoated", "P", "P", "S:Si-1.65-3", "P", "P",
           "S:Si-3-5", "P", "P"), (1, 6), subtype="IR-asphere", material="Silicon",
          attrs={"design_wavelength_nm": 4000, "clear_aperture_%": "≥90", "surface_quality": "40-20"},
          expect_rows=3),
    Table("main", 110, "TECHSPEC® 50Å Off-Axis Parabolic Mirrors", "3899", (195, 380),
          ("dia", "efl", "pfl", "S:Protected Aluminum", "P", "P", "S:UV Enhanced Aluminum", "P", "P",
           "S:Protected Gold", "P", "P"), (1, 6), category="oap-mirror", off_axis_deg=90,
          material="Aluminum 6061-T6",
          attrs={"surface_figure": "λ/8 RMS", "surface_roughness": "<50Å RMS", "focal_length_tolerance_%": "±1"},
          expect_rows=20),
    Table("main", 110, "TECHSPEC® 100Å Off-Axis Parabolic Mirrors", "3899", (600, 680),
          OAP_100 + OAP_100_COATS, (1, 11), category="oap-mirror", off_axis_deg=15,
          material="Aluminum 6061-T6", attrs=OAP_100_ATTRS, expect_rows=8),
    Table("main", 111, "TECHSPEC® 100Å Off-Axis Parabolic Mirrors", "3899", (60, 175),
          OAP_100 + OAP_100_COATS, (1, 11), category="oap-mirror", off_axis_deg=30,
          material="Aluminum 6061-T6", attrs=OAP_100_ATTRS, expect_rows=10),
    Table("main", 111, "TECHSPEC® 100Å Off-Axis Parabolic Mirrors", "3899", (205, 276),
          OAP_100 + OAP_100_COATS, (1, 11), category="oap-mirror", off_axis_deg=45,
          material="Aluminum 6061-T6", attrs=OAP_100_ATTRS, expect_rows=6),
    Table("main", 111, "TECHSPEC® 100Å Off-Axis Parabolic Mirrors", "3899", (308, 342),
          OAP_100 + OAP_100_COATS, (1, 11), category="oap-mirror", off_axis_deg=60,
          material="Aluminum 6061-T6", attrs=OAP_100_ATTRS, expect_rows=3),
    Table("main", 111, "TECHSPEC® 100Å Off-Axis Parabolic Mirrors", "3899", (395, 680),
          OAP_100 + OAP_100_COATS + ("S:Protected Silver", "P", "P"), (1, 11), category="oap-mirror",
          off_axis_deg=90, material="Aluminum 6061-T6", attrs=OAP_100_ATTRS, expect_rows=25),
    Table("main", 112, "TECHSPEC® High Performance Fused Silica Off-Axis Parabolic (OAP) Mirrors", "4397",
          (190, 230), category="oap-mirror", skip="table printed as an image (no text layer)"),
    Table("main", 112, "TECHSPEC® Ultraviolet Off-Axis Parabolic (OAP) Mirrors", "4412", (400, 470),
          category="oap-mirror", skip="table printed as an image (no text layer)"),
    Table("main", 113, "TECHSPEC® Off-Axis Parabolic Mirrors with Alignment Through Holes", "3912",
          (230, 300), category="oap-mirror", skip="table printed as an image (no text layer)"),
    # ---------------- laser optics catalog L262
    Table("laser", 92, "TECHSPEC® Precision Aspheric Lenses", "4085", (300, 740),
          ASPH + ("S:uncoated", "P", "S:VIS-EXT+", "S:NIR+", "S:SWIR+", "P"),
          subtype="precision-asphere", attrs=PREC_ATTRS, expect_rows=27),
    Table("laser", 93, "TECHSPEC® Precision Laser Aspheric Lenses (Uncoated)", "4396", (320, 365),
          skip="catalogue misprint: the 'Uncoated' table repeats the 1064nm V-coat stock numbers "
               "(main catalog p.53 lists uncoated as #24-068/069/070)"),
    Table("laser", 93, "TECHSPEC® Precision Laser Aspheric Lenses", "4396", (445, 490),
          ("dia", "efl", "bfl", "ct", "et", "na", "S:V355", "P"), subtype="laser-asphere", material="Fused Silica",
          x=(170, 1e9), attrs={"clear_aperture_mm": 22.5, "surface_quality": "20-10"}, expect_rows=3),
    Table("laser", 93, "TECHSPEC® Precision Laser Aspheric Lenses", "4396", (570, 612),
          ("dia", "efl", "bfl", "ct", "et", "na", "S:V532", "P"), subtype="laser-asphere", material="Fused Silica",
          x=(170, 1e9), attrs={"clear_aperture_mm": 22.5, "surface_quality": "20-10"}, expect_rows=3),
    Table("laser", 93, "TECHSPEC® Precision Laser Aspheric Lenses", "4396", (690, 735),
          ("dia", "efl", "bfl", "ct", "et", "na", "S:V1064", "P"), subtype="laser-asphere", material="Fused Silica",
          x=(170, 1e9), attrs={"clear_aperture_mm": 22.5, "surface_quality": "20-10"}, expect_rows=3),
    Table("laser", 95, "TECHSPEC® Sapphire Aspheric Lenses", "4491", (590, 715),
          ("dia", "efl", "na", "S:uncoated", "P", "S:V1064", "P"), subtype="laser-asphere", material="Sapphire",
          attrs={"clear_aperture_mm": 22.5, "surface_quality": "40-20"}, expect_rows=3),
    Table("laser", 96, "TECHSPEC® Truncated Precision Aspheric Lenses", "4178", (565, 730),
          ("lxw", "efl", "na", "bfl", "ct", "et", "glass", "S:uncoated", "P"), subtype="truncated-precision-asphere",
          attrs={"design_wavelength_nm": 587.6, "clear_aperture_%": "≥80",
                 "asphere_figure_error_rms": "0.4λ @ 632.8nm", "surface_quality": "40-20"}, expect_rows=6),
    Table("laser", 97, "TECHSPEC® Laser Line Coated Aspheric Lenses", "3717", (435, 490),
          ("dia", "efl", "na", "bfl", "ct", "et", "S:V355", "P"), subtype="laser-asphere", material="Fused Silica",
          attrs={"design_wavelength_nm": 587.6, "clear_aperture_%": 90, "surface_quality": "60-40",
                 "asphere_figure_error_rms": "1.2λ @ 632.8nm"}, expect_rows=4),
    Table("laser", 97, "TECHSPEC® Laser Line Coated Aspheric Lenses", "3717", (560, 612),
          ("dia", "efl", "na", "bfl", "ct", "et", "S:V532", "P"), subtype="laser-asphere", material="Fused Silica",
          attrs={"design_wavelength_nm": 587.6, "clear_aperture_%": 90, "surface_quality": "60-40",
                 "asphere_figure_error_rms": "1.2λ @ 632.8nm"}, expect_rows=4),
    Table("laser", 97, "TECHSPEC® Laser Line Coated Aspheric Lenses", "3717", (685, 735),
          ("dia", "efl", "na", "bfl", "ct", "et", "S:V1064", "P"), subtype="laser-asphere", material="Fused Silica",
          attrs={"design_wavelength_nm": 587.6, "clear_aperture_%": 90, "surface_quality": "60-40",
                 "asphere_figure_error_rms": "1.2λ @ 632.8nm"}, expect_rows=4),
    Table("laser", 98, "TECHSPEC® Laser Grade Laser Line Cylinder Lenses", "3816", (605, 740),
          ("size", "efl", "bfl", "ct", "et", "r", "S:uncoated", "P", "S:V266", "S:V355", "S:V532", "S:V1064", "P"),
          category="cylindrical-lens", subtype=_cyl_sub, material="Fused Silica",
          attrs={"power_pv": "1.5λ @ 632.8nm", "irregularity_pv": "λ/4 @ 632.8nm", "surface_quality": "20-10",
                 "wedge_tolerance_arcmin": "<3"}, expect_rows=9),
    Table("laser", 99, "Fast Axis Collimators", "3603", (365, 500),
          ("height", "width", "na", "efl", "bfl", "ca_lxw", "S:FAC", "P"), category="cylindrical-lens",
          subtype="acylinder", material="S-TIH53", x=(200, 1e9),
          attrs={"length_mm": 12, "surface_accuracy": "λ/4 (typical)", "transmission_%": ">99",
                 "kind": "fast-axis collimator"}, expect_rows=5),
    Table("laser", 99, "Slow Axis Collimators", "3642", (605, 720),
          skip="out of scope: slow axis collimators are cylindrical lens arrays"),
    Table("laser", 133, "Precision Powell Lenses", "4514", (570, 740),
          ("fan", "glass", "S:PW-VIS", "P", "P", "S:PW-NIR", "P", "P"), (1, 11), category="cylindrical-lens",
          subtype="powell", attrs={"diameter_mm": 8.9, "height_mm": 8.9, "index_of_refraction_nd": 1.458},
          expect_rows=9),
]

# ------------------------------------------------------------------ row parsing

Row = tuple[float, list[tuple[float, str]]]


def norm(s: str) -> str:
    return s.replace("−", "-").replace("\u2011", "-").strip()


class RowError(ValueError):
    pass


def layout_regex(fields: tuple[str, ...]) -> re.Pattern:
    return re.compile("^" + " ".join(f"({field_rx(f)})" for f in fields) + "$")


def parse_value(f: str, s: str):
    if f in TEXT_FIELDS:
        return s
    s = s.rstrip("*")
    return float(s)


@dataclass
class Slot:
    coat: str
    stock: str
    starred: bool
    prices: list[float] | None


def parse_row(text: str, fields: tuple[str, ...]) -> tuple[dict, list[Slot]]:
    m = layout_regex(fields).match(text)
    if not m:
        raise RowError("table row does not match the declared layout")
    values: dict = {}
    slots: list[Slot] = []
    pending: list[tuple[str, str | None, bool]] = []
    prices: list[str] = []

    def flush():
        if not pending:
            return
        ps = None if any(p in ("N/A", "-", "–", "—", "*") for p in prices) or not prices else \
            [float(p[1:].replace(",", "")) for p in prices]
        for coat, stock, star in pending:
            if stock:
                slots.append(Slot(coat, stock, star, ps))
        pending.clear()
        prices.clear()

    for f, s in zip(fields, m.groups()):
        if f.startswith("S:"):
            if prices:
                flush()
            sm = STOCK.match(s)
            pending.append((f[2:], sm.group(1) if sm else None, s.endswith("*")))
        elif f == "P":
            prices.append(s)
        else:
            values[f] = parse_value(f, s)
    flush()
    if pending:
        raise RowError("stock-number column without price column")
    return values, slots


# ------------------------------------------------------------------ listings

@dataclass
class Listing:
    stock: str
    table: Table
    cat: CatalogInfo
    values: dict = field(default_factory=dict)
    slot: Slot | None = None
    error: str | None = None


def table_rows(t: Table, rows: list[Row]) -> list[tuple[float, str]]:
    out = []
    for y, toks in rows:
        if not (t.y[0] <= y <= t.y[1]):
            continue
        ts = [norm(s) for x, s in toks if t.x[0] <= x <= t.x[1]]
        if any(STOCK.match(s) for s in ts):
            out.append((y, " ".join(ts)))
    return out


def table_listings(t: Table, cat: CatalogInfo, rows: list[Row]) -> list[Listing]:
    out: list[Listing] = []
    trs = table_rows(t, rows)
    if t.skip:
        for _, text in trs:
            out += [Listing(m.group(1), t, cat, error=t.skip) for m in STOCK.finditer(text)]
        return out
    if t.expect_rows is not None and len(trs) != t.expect_rows:
        err = f"table window holds {len(trs)} rows, expected {t.expect_rows} (layout differs)"
        for _, text in trs:
            out += [Listing(m.group(1), t, cat, error=err) for m in STOCK.finditer(text)]
        return out
    for _, text in trs:
        try:
            values, slots = parse_row(text, t.fields)
        except RowError as e:
            out += [Listing(m.group(1), t, cat, error=str(e)) for m in STOCK.finditer(text)]
            continue
        for sl in slots:
            out.append(Listing(sl.stock, t, cat, values, sl))
    return out


# ------------------------------------------------------------------ listing -> Part

def _f(x) -> str:
    return f"{x:g}" if isinstance(x, float) else str(x)


def dims(t: Table, v: dict) -> dict:
    """Typed dimension slots from the table values."""
    d: dict = {}
    if "dia" in v:
        d["diameter_mm"] = v["dia"]
    if "od" in v:
        a = [float(p) for p in v["od"].split(" x ")]
        if len(a) == 1:
            d["diameter_mm"] = a[0]
        else:
            d["width_mm"], d["height_mm"] = a
    if "size" in v:
        s = v["size"]
        if " x " not in s:
            d["diameter_mm"] = float(s.split()[0])
        else:
            h, ln = (float(p) for p in s.split(" x "))
            d["height_mm"], d["length_mm"] = h, ln
    if "lxw" in v:
        ln, w = (float(p) for p in v["lxw"].split(" x "))
        d["length_mm"], d["width_mm"] = ln, w
    for k in ("length", "height", "width"):
        if k in v:
            d[f"{k}_mm"] = v[k]
    for k in ("diameter_mm", "height_mm", "length_mm"):
        if k in t.attrs and k not in d:
            d[k] = float(t.attrs[k])
    return d


def coat_of(li: Listing) -> tuple[str, Coat]:
    key = li.slot.coat
    if key == "V*":   # laser-line coat named in the row ('Rabs <0.25% @ 355nm')
        nm = float(re.search(r"@ (\d+)nm", li.values["vcoat"]).group(1))
        return f"V{nm:g}", Coat(f"{nm:g}nm V-Coat", None, li.values["vcoat"], "V-coat", nm)
    c = COATS[key]
    if li.slot.starred and li.table.star_coat:
        m = re.search(r"(R\w+ <[\d.]+%) @ (\d+) - (\d+)nm", li.table.star_note or "")
        if m:
            c = Coat(c.label, (float(m.group(2)), float(m.group(3))), m.group(1), c.kind)
    return key, c


def consistency(t: Table, v: dict) -> dict:
    """Plausibility checks between printed values; raises Skip on a likely misprint."""
    out: dict = {}
    if t.category == "cylindrical-lens" and v.get("r") is not None and v.get("efl"):
        k = abs(v["r"]) / abs(v["efl"])          # = n - 1 for a plano lens
        if not (0.4 <= k <= 1.0):
            raise Skip("printed radius and EFL inconsistent (|R/EFL| outside glass n-1 range)")
        out["radius_over_efl"] = round(k, 4)
    if t.category == "oap-mirror":
        th = math.radians(t.off_axis_deg)
        efl = 2 * v["pfl"] / (1 + math.cos(th))
        if abs(efl - v["efl"]) > 0.01 * v["efl"]:
            raise Skip("printed reflected EFL inconsistent with parent focal length and off-axis angle")
        out["reflected_efl_from_pfl_mm"] = round(efl, 3)
        if "yoff" in v:
            y = 2 * v["pfl"] * math.tan(th / 2)
            if abs(y - v["yoff"]) > max(0.02 * v["yoff"], 0.2):
                raise Skip("printed Y offset inconsistent with parent focal length and off-axis angle")
            out["y_offset_from_pfl_mm"] = round(y, 3)
    return out


def build_part(li: Listing, others: list[Listing]) -> Part:
    t, v, sl = li.table, li.values, li.slot
    plaus = consistency(t, v)
    if not sl.prices or sl.prices[0] <= 0:
        raise Skip("no listed price")
    if len(sl.prices) != len(t.tiers):
        raise Skip("price columns do not match declared quantity tiers")
    coat_key, coat = coat_of(li)
    sub = t.subtype(v) if callable(t.subtype) else t.subtype
    if t.category == "oap-mirror":
        sub = f"{t.off_axis_deg:g}deg"
    material = v.get("glass") or t.material
    d = dims(t, v)
    attrs: dict = {}
    a = {k: val for k, val in t.attrs.items() if k not in ("diameter_mm", "height_mm", "length_mm",
                                                          "wavelength_range_nm", "clear_aperture_mm")}
    attrs.update({k: (list(val) if isinstance(val, tuple) else val) for k, val in a.items()})
    names = {"bfl": "bfl_mm", "na": "NA", "et": "edge_thickness_mm", "dwl": "design_wavelength_nm",
             "fno": "f_number", "afe": "asphere_figure_error_um_rms", "r": "radius_mm", "wd": "working_distance_mm",
             "twe": "transmitted_wavefront_error_rms_waves", "code": "lightpath_lens_code",
             "window": "window_thickness_mm", "strehl": "strehl_ratio", "sq": "surface_quality",
             "ldt": "damage_threshold", "fan": "fan_angle_deg", "pfl": "parent_focal_length_mm",
             "yoff": "off_axis_distance_mm", "A": "A_mm", "B": "B_mm", "C": "C_mm",
             "shape": "lens_shape", "ca_lxw": "clear_aperture_mm"}
    for k, name in names.items():
        if k in v and v[k] is not None:
            attrs[name] = v[k]
    if "bfl_star" in v:
        attrs["bfl_mm"] = float(str(v["bfl_star"]).rstrip("*"))
        if str(v["bfl_star"]).endswith("*"):
            attrs["lens_shape"] = "DCX (catalogue footnote '*DCX Lens Profile')"
    attrs["coating"] = coat.label + (f" ({coat.spec})" if coat.spec else "")
    if li.slot.starred and t.star_note:
        attrs["footnote"] = t.star_note
    if coat.line_nm:
        attrs["coating_design_wavelength_nm"] = coat.line_nm
    ca = v.get("ca") if isinstance(v.get("ca"), float) else t.attrs.get("clear_aperture_mm")
    if t.category == "oap-mirror":
        attrs["reflected_efl_mm"] = v["efl"]
        attrs["off_axis_angle_deg"] = t.off_axis_deg
        attrs["off_axis_distance_note"] = "Y offset" if "yoff" in v else None
        if attrs["off_axis_distance_note"] is None:
            del attrs["off_axis_distance_note"]
    wl = t.attrs.get("wavelength_range_nm") or coat.range_nm
    # fill values the newest listing lacks from older listings of the same part
    for o in others:
        for k, name in (("bfl", "bfl_mm"), ("ct", None), ("et", "edge_thickness_mm"), ("na", "NA")):
            if k in o.values and k not in v:
                if name:
                    attrs[name] = o.values[k]
                elif k == "ct":
                    v = {**v, "ct": o.values["ct"]}
                attrs.setdefault("filled_from_older_catalog", []).append(f"{k} ({o.cat.name} p.{o.table.page})")
    if "filled_from_older_catalog" in attrs:
        attrs["filled_from_older_catalog"] = "; ".join(attrs["filled_from_older_catalog"])
    comp = ComponentSpec(subtype=sub, thickness_mm=v.get("ct"), clear_aperture_mm=ca,
                         material=material, efl_mm=v.get("efl"),
                         wavelength_range_nm=tuple(wl) if wl else None, attributes=attrs, **d)
    # title
    if "diameter_mm" in d:
        size = f"{d['diameter_mm']:g}mm Dia."
    else:
        size = " x ".join(f"{d[k]:g}" for k in ("length_mm", "height_mm", "width_mm") if k in d) + "mm"
    kind = {"asphere": "Aspheric Lens", "oap-mirror": f"{t.off_axis_deg or 0:g}° Off-Axis Parabolic Mirror"}.get(
        t.category, {"powell": "Powell Lens", "rod": "Rod Lens", "acylinder": "Fast Axis Collimator",
                     "plano-convex": "PCX Cylinder Lens", "plano-concave": "PCV Cylinder Lens"}.get(sub, "Lens"))
    parts = [size]
    if v.get("efl") is not None:
        parts.append(f"{v['efl']:g}mm {'Reflected ' if t.category == 'oap-mirror' else ''}EFL")
    if "fan" in v:
        parts.append(f"{v['fan']:g}° Fan Angle")
    if "length" in v and sub == "rod":
        parts[-1:] = [f"{d['diameter_mm']:g}mm Dia. x {v['length']:g}mm Length"]
    parts.append(coat.label)
    title = ", ".join(parts) + f", {material} {kind}" if material else ", ".join(parts) + f" {kind}"
    url = family_url(t.web)
    tiers = [PriceTier(min_quantity=q, unit_price=p) for q, p in zip(t.tiers, sl.prices)]
    offer = Offer(vendor=VENDOR, sku=li.stock, url=url, currency="USD", unit_price=sl.prices[0],
                  tiers=tiers if len(tiers) > 1 else [], buyable=True, in_stock=None,
                  retrieved_at=li.cat.created)
    sources = []
    for x in [li] + others:
        sources.append(Source(kind="catalog-pdf", url=family_url(x.table.web), retrieved_at=x.cat.created,
                              note=f"Edmund Optics 2026 {x.cat.name} p.{x.table.page}; {x.table.name}"))
    checks: dict = {"price_source": "catalogue"}
    if plaus:
        checks["consistency"] = plaus
    if others:
        checks["other_listings"] = [{"catalog": o.cat.name, "page": o.table.page,
                                     "prices_usd": o.slot.prices if o.slot else None} for o in others]
    pcoat = Coating(kind=coat.kind, text=coat.label,
                    bands=[CoatingBand(min_nm=coat.range_nm[0], max_nm=coat.range_nm[1], spec=coat.spec)]
                    if coat.range_nm and coat.spec else [])
    return Part(id=f"{VENDOR}:{li.stock}", vendor=VENDOR, part_number=li.stock, title=title,
                category=t.category, family=t.name, offer=offer, coating=pcoat, component=comp,
                sources=sources, checks=checks)


def _key_values(li: Listing) -> dict:
    v = li.values
    d = dims(li.table, v)
    out = {k: d[k] for k in ("diameter_mm", "length_mm", "height_mm", "width_mm") if k in d}
    if "efl" in v:
        out["efl"] = v["efl"]
    if "fan" in v:
        out["fan"] = v["fan"]
    return out


def existing_category(stock: str) -> str | None:
    p = DATA_DIR / f"{stock}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text()).get("category")
    except (OSError, ValueError):
        return None


def make_part(stock: str, listings: list[Listing], check_existing: bool = True) -> Part:
    ok = [li for li in listings if not li.error and li.slot and li.slot.prices and li.slot.prices[0] > 0]
    if not ok:
        errs = [li.error for li in listings if li.error]
        raise Skip(errs[0] if errs else "no listed price")
    ok.sort(key=lambda li: -li.cat.created.timestamp())
    primary, others = ok[0], ok[1:]
    kv = _key_values(primary)
    for o in others:
        if o.table.category != primary.table.category or coat_of(o)[0] != coat_of(primary)[0]:
            raise Skip("stock number listed more than once with conflicting category/coating")
        ov = _key_values(o)
        for k in set(kv) & set(ov):
            if abs(kv[k] - ov[k]) > CONSISTENCY_TOL * max(abs(kv[k]), 1e-9):
                raise Skip(f"stock number listed more than once with conflicting {k}")
    if len({li.stock for li in ok}) != 1:
        raise Skip("internal: mixed stock numbers")
    if check_existing:
        cat = existing_category(stock)
        if cat is not None and cat != primary.table.category:
            raise Skip(f"existing record with category '{cat}' (not overwritten)")
    part = build_part(primary, others)
    rejected = [{"catalog": li.cat.name, "page": li.table.page, "table": li.table.name, "reason": li.error}
                for li in listings if li.error]
    if rejected:
        part.checks["rejected_listings"] = rejected
    return part


# ------------------------------------------------------------------ catalog scanning

def catalog_listings(cat: CatalogInfo, page_rows, log=lambda *a: None) -> list[Listing]:
    out = []
    for t in TABLES:
        if t.catalog != cat.key:
            continue
        ls = table_listings(t, cat, page_rows(t.page))
        bad = sum(1 for li in ls if li.error and not t.skip)
        log(f"[{cat.key} p{t.page}] {t.name}: {len(ls)} listings" + (f" (skipped: {t.skip})" if t.skip else "")
            + (f", {bad} in rows not matching the layout" if bad else ""))
        out += ls
    return out


def items(paths: list[Path], log=lambda *a: None):
    from .edmund import open_catalog, pdf_rows
    by_stock: dict[str, list[Listing]] = {}
    image_tables = []
    for path in paths:
        doc, cat = open_catalog(path)
        cache: dict[int, list[Row]] = {}

        def page_rows(p, doc=doc, cache=cache):
            if p not in cache:
                cache[p] = pdf_rows(doc[p - 1])
            return cache[p]
        ls = catalog_listings(cat, page_rows, log)
        for li in ls:
            by_stock.setdefault(li.stock, []).append(li)
        for t in TABLES:
            if t.catalog == cat.key and t.skip and not table_rows(t, page_rows(t.page)):
                image_tables.append((cat, t))
    for cat, t in image_tables:
        yield f"table:{cat.key}:p{t.page}:{t.name}", _raise(t.skip)
    for stock, ls in by_stock.items():
        yield stock, (lambda s=stock, l=ls: make_part(s, l))


def _raise(msg):
    def go():
        raise Skip(msg)
    return go


def summary(parts: list[Part]) -> dict:
    out: dict = {}
    for p in parts:
        k = f"{p.category}/{p.component.subtype}"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def cli(argv: list[str]) -> None:
    import argparse

    from .base import REPORT_DIR, run
    p = argparse.ArgumentParser(prog="optoparts import edmund_aspheres",
                                description="Import Edmund aspheres, cylinder lenses and OAP mirrors "
                                            "from the 2026 print catalogs.")
    p.add_argument("--catalog", action="append", type=Path)
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    paths = a.catalog or [CACHE_DIR / c.filename for c in CATALOGS.values()]
    missing = [str(x) for x in paths if not x.exists()]
    if missing:
        raise SystemExit(f"catalog PDF not found: {', '.join(missing)}")

    def log(s):
        print(s, file=sys.stderr, flush=True)
    parts: list[Part] = []

    def wrap(its):
        for key, thunk in its:
            def go(thunk=thunk):
                part = thunk()
                if part is not None:
                    parts.append(part)
                return part
            yield key, go
    report = run(REPORT_NAME, wrap(items(paths, log if a.verbose else (lambda *x: None))),
                 verbose=a.verbose, dry_run=a.dry_run)
    report["summary"] = summary(parts)
    print(json.dumps(report["summary"], indent=2))
    if not a.dry_run:
        (REPORT_DIR / f"{REPORT_NAME}.json").write_text(json.dumps(report, indent=2, default=str) + "\n")

"""Edmund Optics optical windows, diffusers and prisms from Edmund's 2026 print catalogs (PDF).

edmundoptics.com is bot-protected, so this importer never contacts it: it reads local copies of
the vendor's print catalogs under ``.cache/catalogs/edmund/`` (vendor files: never commit them).

* Text: PyMuPDF word boxes; rotated words (side-tab labels, rotated table captions) are dropped,
  the rest is clustered into rows by vertical position and, within a row, into cells by
  horizontal gaps. Cells holding several stock numbers / prices are split into atoms.
* Tables: column headers are vector outlines without a text layer, so each table's columns were
  transcribed once from the rendered page and are declared in ``TABLES``. A table is located by
  an anchor (title text found in the text layer) or by a declared y-range, optionally limited to
  an x-window (side-by-side tables, transmission-curve axis labels). Two-page spreads are joined
  row by row. A row is accepted only if its cell count matches the declared layout exactly;
  otherwise every stock number in it is skipped with a reason.
* Parts: every stock number is its own part. Its price is the qty-1 column of its price group
  (volume columns become tiers); rows without a positive printed price are skipped. A stock
  number printed in several catalogs is built from the newest catalog; the other listings are
  kept as sources (their tiers are used only if the qty-1 price agrees).
* Provenance: ``retrieved_at`` = the catalog's PDF creation date; offer URL = the family web code
  printed with the table; one ``catalog-pdf`` source per listing with catalog and page.
"""
from __future__ import annotations

import json
import re
import unicodedata
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..schema import Coating, CoatingBand, ComponentSpec, Offer, Part, PriceTier, Source
from .base import Skip
from .edmund import CATALOGS, COATINGS as LENS_COATINGS, SITE, CatalogInfo, family_url

VENDOR = "edmund"
REPORT_NAME = "edmund-windows-prisms"
ROOT = Path(__file__).resolve().parents[3]
CACHE_DIR = ROOT / ".cache" / "catalogs" / "edmund"
PARTS_DIR = ROOT / "data" / "parts" / VENDOR
NEWEST_FIRST = ("imaging", "laser", "main")

STOCK_RE = re.compile(r"#(\d\d-\d{3})\*?")
PRICE_RE = re.compile(r"\$(\d{1,3}(?:,\d{3})*\.\d\d)")
PLACEHOLDERS = {"*", "-", "–", "—", "N/A", "NA"}
ATOM_RE = re.compile(r"#\d\d-\d{3}\*?|\$\d{1,3}(?:,\d{3})*\.\d\d|N/A|[*–—-](?=\s|$)")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")


# ====================================================================== coatings

# key -> (kind, text, bands [(lo, hi, spec)]) ; keys of edmund.COATINGS are used as is
EXTRA_COATINGS: dict[str, tuple[str, str, list[tuple[float, float, str]]]] = {
    "1.65-3µm": ("broadband-AR", "BBAR 1.65-3µm", [(1650, 3000, "")]),
    "2-5µm": ("broadband-AR", "BBAR 2-5µm", [(2000, 5000, "")]),
    "3-5µm": ("broadband-AR", "BBAR 3-5µm", [(3000, 5000, "")]),
    "3-12µm": ("broadband-AR", "BBAR 3-12µm", [(3000, 12000, "")]),
    "8-12µm": ("broadband-AR", "BBAR 8-12µm", [(8000, 12000, "")]),
    "NIR": ("broadband-AR", "NIR coating (700-1150nm)", [(700, 1150, "Ravg<=1.0%")]),
    "HDAR VIS-NIR": ("broadband-AR", "High durability AR, VIS-NIR (400-1100nm)", [(400, 1100, "")]),
    "HDAR 400-1100": ("broadband-AR", "High durability AR 400-1100nm", [(400, 1100, "")]),
    "HDAR 2000-5000": ("broadband-AR", "High durability AR 2000-5000nm", [(2000, 5000, "")]),
    "HEAR": ("broadband-AR", "High efficiency multi-layer AR, both sides", [(425, 700, "Ravg<0.5%")]),
    "AR 1000-1100": ("broadband-AR", "IBS AR 1000-1100nm", [(1000, 1100, "Ravg<0.3%")]),
    "V532/1064": ("V-coat", "Dual-band AR 532nm/1064nm", [(532, 532, "Rabs<0.25%"), (1064, 1064, "Rabs<0.10%")]),
    "UV-VIS-2": ("broadband-AR", "UV-VIS (250-700nm)", [(250, 700, "")]),
    "uncoated-plastic": ("uncoated", "Uncoated", []),
}
for _wl in (266, 343, 355, 515, 532, 980, 1030, 1064, 1080):
    EXTRA_COATINGS.setdefault(f"V{_wl}", ("V-coat", f"{_wl}nm laser V-coat", [(_wl, _wl, "Rabs<0.25%")]))


def coating_for(key: str | None) -> Coating | None:
    if key is None:
        return None
    if key in EXTRA_COATINGS:
        kind, text, bands = EXTRA_COATINGS[key]
    elif key in LENS_COATINGS:
        kind, text, bands = LENS_COATINGS[key]
    else:  # free text (prism reflective coatings etc.)
        return Coating(kind="other", text=key)
    return Coating(kind=kind, text=text, bands=[CoatingBand(min_nm=lo, max_nm=hi, spec=s or "AR")
                                                for lo, hi, s in bands])


def coating_range(c: Coating | None) -> tuple[float, float] | None:
    if c is None or not c.bands:
        return None
    lo, hi = min(b.min_nm for b in c.bands), max(b.max_nm for b in c.bands)
    return (lo, hi) if hi > lo else None


# ====================================================================== declarations

@dataclass(frozen=True)
class V:
    """A stock-number column variant: coating key or text plus per-variant overrides."""
    coating: str | None = "uncoated"
    attrs: tuple[tuple[str, object], ...] = ()
    subtype: str | None = None
    material: str | None = None
    diameter: float | None = None
    web: str | None = None
    label: str | None = None
    wl: tuple[float, float] | None = None
    center_nm: float | None = None


@dataclass(frozen=True)
class Seg:
    """Where a table's rows are: catalog page, anchor text (or y-range) and x-window (points)."""
    page: int
    anchor: str | None = None
    nth: int = -1                 # occurrence of the anchor (default: last on the page)
    y: tuple[float, float] | None = None
    x: tuple[float, float] = (0.0, 10000.0)


@dataclass
class Table:
    catalog: str
    name: str
    web: str
    category: str                                   # window | prism
    subtype: str
    segs: tuple[Seg, ...] = ()
    cols: tuple[str, ...] = ()                      # concatenation over segs
    variants: dict[str, V] = field(default_factory=dict)
    tiers: tuple[int, ...] = (1,)
    material: str | None = None
    attrs: dict = field(default_factory=dict)       # family-level stated specs
    fields: dict = field(default_factory=dict)      # family-level typed ComponentSpec values
    wl: tuple[float, float] | None = None           # stated transmission/operating range
    shape: str = "round"                            # default for bare size numbers
    inch: bool = False
    alt: tuple[tuple[str, ...], ...] = ()           # alternative layouts (by cell count)
    blocks: tuple[tuple[int, tuple[str, ...]], ...] = ()   # (row count, cols) blocks, top-down
    skip: str | None = None


def S(*names_and_vars) -> dict[str, V]:
    return dict(names_and_vars)


C = V  # short alias: C("VIS-NIR")

UVFS = "UV fused silica"
BK7 = "N-BK7"
STD_UVFS = {"unc": C("uncoated"), "UV-AR": C("UV-AR"), "UV-VIS": C("UV-VIS"), "VIS0": C("VIS 0°"),
            "NIR1": C("NIR I"), "NIR2": C("NIR II"), "VIS-EXT": C("VIS-EXT"), "VIS-NIR": C("VIS-NIR"),
            "YAG": C("YAG-BBAR"), "MgF2": C("MgF2"), "1.65-3": C("1.65-3µm"), "2-5": C("2-5µm"),
            "3-5": C("3-5µm"), "3-12": C("3-12µm"), "8-12": C("8-12µm")}
WIN17 = ("size", "t", "s:unc", "p", "p", "s:UV-AR", "s:UV-VIS", "p", "p", "s:VIS0", "s:NIR1", "s:NIR2",
         "p", "p", "s:VIS-NIR", "p", "p")
TAB_WORDS = {"optics", "optomechanics", "lasers", "microscopy", "imaging", "lenses", "cameras", "illumination",
             "targets", "testing", "&", "detection", "windows", "prisms", "diffusers", "precision", "glass",
             "specialty", "laser", "infrared", "plastic", "Clear Aperture"}

# prism coatings (reflective + AR), as printed in the column headers
AL_HYP = "aluminized hypotenuse"
TABLES: list[Table] = [
    # =========================================================== main catalog: windows
    Table("main", "TECHSPEC® λ/10 UV Fused Silica Windows", "2331", "window", "flat-window",
          (Seg(118, "TECHSPEC® λ/10 UV Fused Silica Windows"), Seg(119, "TECHSPEC® λ/10 UV Fused Silica Windows")),
          ("size", "t", "s:unc", "p", "p", "s:UV-AR", "s:UV-VIS", "p", "p",
           "s:VIS0", "s:NIR1", "s:NIR2", "p", "p", "s:VIS-EXT", "s:VIS-NIR", "s:YAG", "p", "p"),
          STD_UVFS, (1, 6), UVFS, {"surface_flatness": "λ/10 TWD @ 632.8nm"}),
    Table("main", "TECHSPEC® λ/4 UV Fused Silica Windows", "4088", "window", "flat-window",
          (Seg(120, "TECHSPEC® λ/4 UV Fused Silica Windows"),), WIN17, STD_UVFS, (1, 6), UVFS,
          {"surface_flatness": "λ/4 TWD @ 632.8nm"}),
    Table("main", "TECHSPEC® Precision Dual Surface Optical Flats", "1907", "window", "optical-flat",
          (Seg(120, "TECHSPEC® Precision Dual Surface Optical Flats"),),
          ("dia", "t", "mat", "a:surface_quality", "s:l20", "p", "s:l10", "p"),
          {"l20": V("uncoated", (("surface_flatness", "λ/20"),)), "l10": V("uncoated", (("surface_flatness", "λ/10"),))},
          inch=True),
    Table("main", "TECHSPEC® 1λ UV Fused Silica Windows", "2076", "window", "flat-window",
          (Seg(121, "TECHSPEC® 1λ UV Fused Silica Windows"),), WIN17, STD_UVFS, (1, 6), UVFS,
          {"surface_flatness": "1λ @ 632.8nm"}),
    Table("main", "High Durability Anti-Reflection (HDAR) Coated Fused Silica Windows", "4515", "window",
          "flat-window", (Seg(121, "High Durability Anti-Reflection (HDAR) Coated Fused Silica Windows"),),
          ("dia", "t", "s:hdar", "p", "p"), {"hdar": C("HDAR VIS-NIR")}, (1, 6), "fused silica"),
    Table("main", "TECHSPEC® Fused Silica Wedged Windows", "3770", "window", "wedged-window",
          (Seg(122, "TECHSPEC® Fused Silica Wedged Windows"),),
          ("dia", "a:wedge", "s:unc", "p", "p", "s:UV-VIS", "s:VIS0", "s:NIR1", "s:NIR2", "p", "p",
           "s:VIS-NIR", "p", "p"), STD_UVFS, (1, 6), UVFS),
    Table("main", "TECHSPEC® N-BK7 Wedged Windows", "4179", "window", "wedged-window",
          (Seg(122, "TECHSPEC® N-BK7 Wedged Windows"),),
          ("dia", "a:wedge", "s:unc", "p", "p", "s:VIS-EXT", "s:VIS-NIR", "p", "p"), STD_UVFS, (1, 6), BK7),
    Table("main", "TECHSPEC® Ultra-Thin Fused Silica Windows", "4424", "window", "flat-window",
          (Seg(122, "TECHSPEC® Ultra-Thin Fused Silica Windows"),),
          ("dia", "t", "s:unc", "p", "p", "s:UV-AR", "s:UV-VIS", "s:NIR1", "s:VIS-NIR", "p", "p"),
          STD_UVFS, (1, 6), UVFS),
    Table("main", "Infrared Fused Silica Windows", "4092", "window", "IR-window",
          skip="table printed without a text layer (see laser catalog Suprasil® Windows)"),
    Table("main", "TECHSPEC® λ/4 N-BK7 Precision Windows", "1923", "window", "flat-window",
          (Seg(123, "TECHSPEC® λ/4 N-BK7 Precision Windows"),),
          ("size", "t", "s:unc", "p", "p", "s:MgF2", "p", "p", "s:VIS0", "s:NIR1", "s:NIR2", "p", "p",
           "s:VIS-EXT", "s:VIS-NIR", "s:YAG", "p", "p"), STD_UVFS, (1, 6), BK7, {"surface_flatness": "λ/4"}),
    Table("main", "TECHSPEC® Ultra-Thin N-BK7 Windows", "3241", "window", "flat-window",
          (Seg(124, "TECHSPEC® Ultra-Thin N-BK7 Windows"),),
          ("dia", "t", "s:unc", "p", "p", "s:MgF2", "p", "p", "s:VIS0", "s:NIR1", "s:VIS-NIR", "p", "p"),
          STD_UVFS, (1, 6), BK7),
    Table("main", "SCHOTT AS 87 ECO Ultra-Thin Windows Round", "3934", "window", "flat-window",
          (Seg(124, "SCHOTT AS 87 ECO Ultra-Thin Windows Round", x=(0, 290)),),
          ("dia", "t", "s:unc", "p", "p"), STD_UVFS, (1, 11), "SCHOTT AS 87 eco"),
    Table("main", "SCHOTT AS 87 ECO Ultra-Thin Windows Rectangular", "3934", "window", "flat-window",
          (Seg(124, "SCHOTT AS 87 ECO Ultra-Thin Windows Round", x=(290, 10000)),),
          ("size", "t", "s:unc", "p", "p"), STD_UVFS, (1, 11), "SCHOTT AS 87 eco"),
    Table("main", "SCHOTT D263® T eco Windows", "4186", "window", "flat-window",
          (Seg(124, "SCHOTT D263® T eco Windows"),), ("size", "t", "s:unc", "p", "p"), STD_UVFS, (1, 6),
          "SCHOTT D263 T eco"),
    Table("main", "TECHSPEC® B270 Windows", "1755", "window", "flat-window",
          (Seg(125, "TECHSPEC® B270 Windows"),),
          ("size", "t", "s:unc", "p", "p", "s:MgF2", "p", "p", "s:VIS-NIR", "p", "p"), STD_UVFS, (1, 6), "B270"),
    Table("main", "TECHSPEC® BOROFLOAT® Borosilicate Windows", "1913", "window", "flat-window",
          (Seg(125, "TECHSPEC® BOROFLOAT® Borosilicate Windows"),),
          ("size", "t", "s:unc", "p", "p", "s:MgF2", "p", "p"), STD_UVFS, (1, 6), "BOROFLOAT 33",
          alt=(("size", "t", "s:unc", "p", "p", "s:MgF2", "p", "p", "s?:NIR", "p", "p"),)),
    Table("main", "TECHSPEC® Gorilla® Glass Windows - Round", "3379", "window", "flat-window",
          (Seg(126, "TECHSPEC® Gorilla® Glass Windows - Round", x=(0, 290)),),
          ("dia", "t", "s:unc", "p", "p", "s:MgF2", "p", "p"), STD_UVFS, (1, 6), "Gorilla Glass"),
    Table("main", "TECHSPEC® Gorilla® Glass Windows - Rectangular", "3379", "window", "flat-window",
          (Seg(126, "TECHSPEC® Gorilla® Glass Windows - Round", x=(290, 10000)),),
          ("size", "t", "s:unc", "p", "p"), STD_UVFS, (1, 6), "Gorilla Glass", shape="rect"),
    Table("main", "Indium Tin Oxide (ITO) Coated Conductive Windows", "4647", "window", "flat-window",
          skip="table printed without a text layer"),
    Table("main", "High Efficiency Anti-Reflection (HEAR) Coated Windows", "1919", "window", "flat-window",
          (Seg(127, "High Efficiency Anti-Reflection (HEAR) Coated Windows"),),
          ("size", "t", "s:H", "p", "p", "t", "s:H", "p", "p", "t", "s:H", "p", "p"), {"H": C("HEAR")}, (1, 6),
          "float glass"),
    Table("main", "Hydrophobic Windows", "3771", "window", "flat-window", skip="table printed without a text layer"),
    Table("main", "TECHSPEC® Uncoated Laser Window Substrates", "3950", "window", "laser-window",
          skip="table printed without a text layer (see laser catalog λ/10 Laser Line Coated Laser Windows)"),
    Table("main", "TECHSPEC® λ/4 N-BK7 Laser Line Windows", "2915", "window", "laser-window",
          skip="table printed without a text layer"),
    Table("main", "TECHSPEC® λ/10 Laser Line Coated Windows", "3872", "window", "laser-window",
          skip="table printed without a text layer (see laser catalog)"),
    Table("main", "TECHSPEC® λ/20 High Power Laser Line Windows", "2753", "window", "laser-window",
          skip="table printed without a text layer (see laser catalog)"),
    Table("main", "TECHSPEC® Ultrafast Thin Windows", "3987", "window", "laser-window",
          skip="table printed without a text layer (see laser catalog)"),
    Table("main", "TECHSPEC® Sapphire Windows", "1904", "window", "IR-window",
          (Seg(130, "TECHSPEC® Sapphire Windows"),),
          ("size", "a:diameter_tolerance", "t", "s:unc", "p", "s:MgF2", "p", "s:VIS-EXT", "s:VIS-NIR",
           "s:NIR1", "s:NIR2", "p", "s:1.65-3", "s:3-5", "p"), STD_UVFS, (1,), "sapphire"),
    Table("main", "High Durability Anti-Reflection (AR) Coated Sapphire Windows", "4198", "window", "IR-window",
          (Seg(131, "High Durability Anti-Reflection (AR) Coated Sapphire Windows"),),
          ("dia", "t", "s:a", "p", "p", "s:b", "p", "p"),
          {"a": C("HDAR 400-1100"), "b": C("HDAR 2000-5000")}, (1, 11), "sapphire"),
    Table("main", "TECHSPEC® Single-Side AR-Coated Sapphire Windows", "4678", "window", "IR-window",
          skip="table printed without a text layer"),
    Table("main", "Coherent® Optical Grade Polycrystalline CVD Diamond Windows", "3961", "window", "IR-window",
          skip="table printed without a text layer"),
    Table("main", "TECHSPEC® Germanium (Ge) Windows", "2685", "window", "IR-window",
          skip="no listed price (catalog says visit website for pricing)"),
    Table("main", "TECHSPEC® Zinc Selenide (ZnSe) Windows", "2721", "window", "IR-window",
          (Seg(133, "TECHSPEC® Zinc Selenide (ZnSe) Windows", x=(0, 380)),),
          ("dia", "t", "s:unc", "p", "s:1.65-3", "p", "s:3-12", "s:8-12", "p"), STD_UVFS, (1,), "ZnSe"),
    Table("main", "TECHSPEC® Zinc Sulfide Multispectral Windows", "3243", "window", "IR-window",
          skip="table printed without a text layer"),
    Table("main", "TECHSPEC® Silicon (Si) Windows", "2750", "window", "IR-window",
          (Seg(134, "TECHSPEC® Silicon (Si) Windows", x=(220, 10000)),),
          ("dia", "t", "s:unc", "p", "p", "s:1.65-3", "p", "p", "s:3-5", "p", "p"), STD_UVFS, (1, 11), "Si"),
    Table("main", "SCHOTT Chalcogenide Window Substrates", "4597", "window", "IR-window",
          (Seg(134, "SCHOTT Chalcogenide Window Substrates"),),
          ("mat", "dia", "t", "n:density_g_cm3", "s:unc", "p"), STD_UVFS, (1,)),
    Table("main", "TECHSPEC® Calcium Fluoride (CaF2) Windows", "2676", "window", "IR-window",
          (Seg(135, "TECHSPEC® Calcium Fluoride (CaF2) Windows"),),
          ("size", "t", "s:unc", "p", "p", "s:UV-VIS", "s:VIS-NIR", "s:NIR2", "p", "p", "s:1.65-3", "s:2-5",
           "p", "p"), STD_UVFS, (1, 11), "CaF2"),
    Table("main", "TECHSPEC® Magnesium Fluoride (MgF2) Windows", "3122", "window", "UV-window",
          (Seg(135, "TECHSPEC® Magnesium Fluoride (MgF2) Windows", x=(0, 370)),),
          ("dia", "t", "s:unc", "p", "p"), STD_UVFS, (1, 11), "MgF2", wl=(120, 7000)),
    Table("main", "TECHSPEC® Lithium Fluoride (LiF) Windows", "4135", "window", "UV-window",
          (Seg(135, "TECHSPEC® Lithium Fluoride (LiF) Windows", x=(0, 370)),),
          ("dia", "t", "s:unc", "p", "p"), STD_UVFS, (1, 11), "LiF", wl=(150, 6000)),
    Table("main", "TECHSPEC® Barium Fluoride (BaF2) Windows", "3622", "window", "IR-window",
          (Seg(136, "TECHSPEC® Barium Fluoride (BaF2) Windows", x=(220, 10000)),),
          ("dia", "t", "s:unc", "p", "p", "s:2-5", "p", "p"), STD_UVFS, (1, 11), "BaF2", wl=(200, 12000)),
    Table("main", "FTIR Windows", "3328", "window", "IR-window",
          (Seg(136, "FTIR Windows", x=(220, 10000)),),
          ("dia", "t", "s:KBr", "p", "s:NaCl", "p"),
          {"KBr": V("uncoated", material="KBr"), "NaCl": V("uncoated", material="NaCl")}, (1,)),
    Table("main", "Pure (Undoped) YAG Windows", "4545", "window", "IR-window",
          (Seg(136, "Pure (Undoped) YAG Windows"),), ("dia", "s:unc", "p", "p"), STD_UVFS, (1, 11),
          "YAG (undoped)", fields={"thickness_mm": 1.0}, wl=(210, 5500)),
    Table("main", "Acrylic and Polycarbonate Plastic Windows", "4245", "window", "flat-window",
          skip="table printed without a text layer"),
    Table("main", "Clear Optical Cast Plastic Windows", "1916", "window", "flat-window",
          skip="table printed without a text layer"),
    Table("main", "Infrared (IR) Material Windows", "2043", "window", "IR-window",
          (Seg(137, "Infrared (IR) Material Windows", x=(0, 190)),),
          ("size", "t", "s:tr", "s:wh", "p"),
          {"tr": V("uncoated", label="translucent"), "wh": V("uncoated", label="white")}, (1,),
          "IR material (polyethylene-type plastic)", wl=(8000, 14000), shape="square", inch=True),
    # diffusers (listed in the "Windows and Diffusers" section)
    Table("main", "Individual Holographic Diffusers", "1363", "window", "diffuser",
          (Seg(138, y=(340, 430)),),
          ("a:diffusing_angle_deg", "s:u", "p", "s:m25", "p", "s:m50", "p", "s:sh2", "p", "s:sh8", "p"),
          {"u": V(None, diameter=12.5, label="unmounted"),
           "m25": V(None, (("mounted", True),), diameter=25.0, label="mounted"),
           "m50": V(None, (("mounted", True),), diameter=50.0, label="mounted"),
           "sh2": V(None, (("size_in", "2 x 2"),), label="2\" x 2\" sheet"),
           "sh8": V(None, (("size_in", "8 x 8"),), label="8\" x 8\" sheet")}, (1,), wl=(400, 700)),
    Table("main", "Beam Shaping Diffusers", "4473", "window", "diffuser",
          (Seg(138, "Beam Shaping Diffusers"),),
          ("a:diffuser_type", "t", "a:diffusing_angle_deg", "s:d25", "p", "s:d50", "p"),
          {"d25": V(None, diameter=25.0), "d50": V(None, diameter=50.0)}, (1,)),
    Table("main", "Fused Silica Holographic Diffusers", "2265", "window", "diffuser",
          (Seg(139, "Fused Silica Holographic Diffusers", x=(0, 350)),),
          ("a:diffusing_angle_deg", "s:d25", "p", "s:d50", "p"),
          {"d25": V(None, diameter=25.0), "d50": V(None, diameter=50.0)}, (1,), "fused silica", wl=(400, 700)),
    Table("main", "White Diffusing Glass", "3774", "window", "diffuser",
          (Seg(139, "White Diffusing Glass"),), ("size", "t", "s:unc", "p", "p"), STD_UVFS, (1, 11),
          "white diffusing glass", wl=(400, 700)),
    Table("main", "Broadband Hybrid Diffusers", "3821", "window", "diffuser",
          (Seg(139, "Broadband Hybrid Diffusers"),), ("size", "t", "s:unc", "p", "p"), STD_UVFS, (1, 11),
          "white diffusing glass", {"grit": "120"}, wl=(400, 1100)),
    Table("main", "Float Ground Glass Diffusers", "1935", "window", "diffuser",
          (Seg(140, "Float Ground Glass Diffusers"),),
          ("size", "s:g120", "p", "p", "s:g220", "p", "p", "s:g600", "p", "p"),
          {"g120": V("uncoated", (("grit", "120"),)), "g220": V("uncoated", (("grit", "220"),)),
           "g600": V("uncoated", (("grit", "600"),))}, (1, 11), "float glass"),
    Table("main", "UV Fused Silica Ground Glass Diffusers", "2919", "window", "diffuser",
          (Seg(140, "UV Fused Silica Ground Glass Diffusers"),),
          ("size", "a:edges", "a:grit", "s:unc", "p", "p"), STD_UVFS, (1, 11), UVFS),
    Table("main", "Calcium Fluoride (CaF2) Diffusers", "4271", "window", "diffuser",
          (Seg(140, "Calcium Fluoride (CaF2) Diffusers"),), ("dia", "t", "a:grind", "s:unc", "p", "p"),
          STD_UVFS, (1, 11), "CaF2"),
    Table("main", "ZnSe Diffusers", "4271", "window", "diffuser",
          (Seg(140, "ZnSe Diffusers"),), ("dia", "t", "a:grind", "s:unc", "p", "p"), STD_UVFS, (1, 6), "ZnSe"),
    # =========================================================== main catalog: light pipes
    Table("main", "TECHSPEC® Light Pipe Homogenizing Rods", "2808", "prism", "light-pipe",
          (Seg(62, "TECHSPEC® Light Pipe Homogenizing Rods"),),
          ("aperture",) + ("L", "s:unc", "p", "s:VIS-EXT", "p") * 3, STD_UVFS, (1,), BK7,
          {"cross_section": "hexagonal"}),
    Table("main", "TECHSPEC® Fused Silica Light Pipe Homogenizing Rods", "3067", "prism", "light-pipe",
          (Seg(62, "TECHSPEC® Fused Silica Light Pipe Homogenizing Rods"),),
          ("aperture",) + ("L", "s:unc", "p", "s:UV-VIS", "s:VIS-NIR", "s:VIS-EXT", "p") * 3, STD_UVFS, (1,),
          "fused silica", {"cross_section": "hexagonal"}),
    Table("main", "TECHSPEC® Tapered Light Pipe Homogenizing Rods", "3071", "prism", "light-pipe",
          (Seg(63, "TECHSPEC® Tapered Light Pipe Homogenizing Rods"),),
          ("a:entrance_aperture_mm", "a:exit_aperture_mm", "a:magnification", "L", "s:unc", "p", "L", "s:unc", "p"),
          STD_UVFS, (1,), BK7, {"tapered": True}),
    # =========================================================== main catalog: prisms
    Table("main", "TECHSPEC® High Tolerance N-BK7 Right Angle Prisms", "2036", "prism", "right-angle",
          (Seg(208, "TECHSPEC® High Tolerance N-BK7 Right Angle Prisms"),),
          ("leg", "hyp", "s:unc", "p", "p", "s:al", "p", "p", "s:alv", "p", "p"),
          {"unc": C("uncoated"), "al": C(AL_HYP), "alv": C(AL_HYP + ", VIS 0° coated faces")}, (1, 6), BK7),
    Table("main", "TECHSPEC® Standard N-BK7 Right Angle Prisms", "2036", "prism", "right-angle",
          (Seg(208, "TECHSPEC® Standard N-BK7 Right Angle Prisms"),),
          ("leg", "hyp", "s:unc", "p", "p", "s:al", "p", "p", "s:alm", "p", "p", "s:alv", "p", "p",
           "s:ag", "p", "p"),
          {"unc": C("uncoated"), "al": C(AL_HYP), "alm": C(AL_HYP + ", MgF2 coated faces"),
           "alv": C(AL_HYP + ", VIS 0° coated faces"), "ag": C("silver hypotenuse")}, (1, 6), BK7),
    Table("main", "TECHSPEC® Broadband Anti-Reflection (BBAR) Coated Right Angle Prisms", "3406", "prism",
          "right-angle", (Seg(208, "TECHSPEC® Broadband Anti-Reflection (BBAR) Coated Right Angle Prisms"),),
          ("leg", "hyp", "s:VIS-EXT", "s:VIS0", "s:VIS-NIR", "s:NIR1", "s:NIR2", "p", "p"), STD_UVFS, (1, 6), BK7),
    Table("main", "TECHSPEC® High Tolerance UV Fused Silica Right Angle Prisms", "2055", "prism", "right-angle",
          (Seg(209, "TECHSPEC® High Tolerance UV Fused Silica Right Angle Prisms"),),
          ("leg", "hyp", "s:u10", "p", "p", "s:u20", "p", "p", "s:a10", "p", "p", "s:a20", "p", "p"),
          {"u10": V("uncoated", (("surface_flatness", "λ/10"),)), "u20": V("uncoated", (("surface_flatness", "λ/20"),)),
           "a10": V(AL_HYP + ", UV-VIS coated faces", (("surface_flatness", "λ/10"),)),
           "a20": V(AL_HYP + ", UV-VIS coated faces", (("surface_flatness", "λ/20"),))}, (1, 6), UVFS),
    Table("main", "TECHSPEC® Standard UV Fused Silica Right Angle Prisms", "2055", "prism", "right-angle",
          (Seg(209, "TECHSPEC® Standard UV Fused Silica Right Angle Prisms"),),
          ("leg", "hyp", "s:unc", "p", "p", "s:alm", "p", "p"),
          {"unc": C("uncoated"), "alm": C(AL_HYP + ", MgF2 coated faces")}, (1, 6), UVFS),
    Table("main", "TECHSPEC® BBAR Coated UV Fused Silica Right Angle Prisms", "4437", "prism", "right-angle",
          (Seg(209, "TECHSPEC® BBAR Coated UV Fused Silica Right Angle Prisms"),),
          ("leg", "hyp", "s:UV-VIS", "s:VIS-NIR", "p", "p"), STD_UVFS, (1, 6), UVFS),
    Table("main", "TECHSPEC® λ/10 Laser Line Right Angle Prisms", "3864", "prism", "right-angle",
          (Seg(210, "TECHSPEC® λ/10 Laser Line Right Angle Prisms", x=(0, 290)),),
          ("leg", "hyp", "s:V355", "s:V532", "s:V1064", "p"),
          {k: C(k) for k in ("V355", "V532", "V1064")}, (1,), UVFS, {"surface_flatness": "λ/10"}),
    Table("main", "TECHSPEC® N-SF11 Right Angle Prisms", "2058", "prism", "right-angle",
          (Seg(210, "TECHSPEC® N-SF11 Right Angle Prisms"),),
          ("leg", "hyp", "s:unc", "p", "p", "s:alm", "p", "p"),
          {"unc": C("uncoated"), "alm": C(AL_HYP + ", MgF2 coated faces")}, (1, 6), "N-SF11"),
    Table("main", "TECHSPEC® 45° Rod Mirrors", "1413", "prism", "rod-mirror-45deg",
          (Seg(211, "TECHSPEC® 45° Rod Mirrors"),), ("dia", "L", "s:al", "p", "p"),
          {"al": C("protected aluminum (45° face)")}, (1, 6), BK7),
    Table("main", "TECHSPEC® N-BK7 Penta Prisms", "2033", "prism", "penta",
          (Seg(211, "TECHSPEC® N-BK7 Penta Prisms"),),
          ("n:A_mm", "n:B_mm", "n:C_mm", "n:D_mm", "n:angle_tolerance_arcmin", "s:MgF2", "p", "p", "s:VIS0", "p", "p"),
          {"MgF2": C("MgF2"), "VIS0": C("VIS 0°")}, (1, 6), BK7, {"deviation_deg": 90}),
    Table("main", "TECHSPEC® Anamorphic Prism Pairs", "2429", "prism", "anamorphic-pair",
          (Seg(211, "TECHSPEC® Anamorphic Prism Pairs"),),
          ("a:mount", "a:coating_spec", "wlr", "a:magnification", "s:x", "p"), {"x": V(None)}, (1,), "N-SF11",
          alt=(("a:mount", "wlr", "a:magnification", "s:x", "p"),)),
    Table("main", "TECHSPEC® Amici Roof Prisms", "2057", "prism", "amici-roof",
          (Seg(212, "TECHSPEC® Amici Roof Prisms"),),
          ("n:A_mm", "n:B_mm", "n:C_mm", "ca", "s:unc", "p", "p", "s:ag", "p", "p"),
          {"unc": C("uncoated"), "ag": C("protected silver reflecting surfaces")}, (1, 6), BK7,
          {"deviation_deg": 90}),
    Table("main", "TECHSPEC® Half-Penta Prisms", "3249", "prism", "half-penta",
          (Seg(212, "TECHSPEC® Half-Penta Prisms"),),
          ("n:A_mm", "n:B_mm", "n:C_mm", "n:D_mm", "s:al", "p", "p"),
          {"al": C("protected aluminum reflecting surface")}, (1, 6), BK7, {"deviation_deg": 45}),
    Table("main", "TECHSPEC® Schmidt Prisms", "2430", "prism", "schmidt",
          (Seg(212, "TECHSPEC® Schmidt Prisms"),),
          ("n:A_mm", "n:B_mm", "n:C_mm", "n:D_mm", "n:E_mm", "s:al", "p", "p", "s:pc", "p", "p"),
          {"al": C("protected aluminum"), "pc": C("phase correcting coating")}, (1, 6), BK7, {"deviation_deg": 45}),
    Table("main", "TECHSPEC® Schmidt-Pechan Prisms", "3804", "prism", "schmidt-pechan",
          (Seg(212, "TECHSPEC® Schmidt-Pechan Prisms"),), ("a:description", "w", "h", "t", "s:x", "p", "p"),
          {"x": C("VIS 0° AR faces, aluminum roof")}, (1, 6), BK7),
    Table("main", "TECHSPEC® Dove Prisms", "2034", "prism", "dove",
          (Seg(213, "TECHSPEC® Dove Prisms", x=(0, 380)),),
          ("leg", "L", "n:D_mm", "s:unc", "p", "p", "s:VIS0", "p", "p"), STD_UVFS, (1, 6), BK7),
    Table("main", "TECHSPEC® Rhomboid Prisms", "2431", "prism", "rhomboid",
          (Seg(213, "TECHSPEC® Rhomboid Prisms", x=(0, 380)),),
          ("n:A_mm", "n:B_mm", "n:C_mm", "n:D_mm", "s:unc", "p", "p", "s:VIS0", "p", "p"), STD_UVFS, (1, 6), BK7),
    Table("main", "TECHSPEC® N-BK7 Wedge Prisms", "2052", "prism", "wedge",
          (Seg(213, "TECHSPEC® N-BK7 Wedge Prisms"),),
          ("dev", "a:wedge", "n:power_diopters", "s:u12", "p", "s:v12", "p", "s:n12", "p", "s:u25", "p",
           "s:v25", "p", "s:n25", "p"),
          {"u12": V("uncoated", diameter=12.5), "v12": V("VIS 0°", diameter=12.5), "n12": V("VIS-NIR", diameter=12.5),
           "u25": V("uncoated", diameter=25.0), "v25": V("VIS 0°", diameter=25.0), "n25": V("VIS-NIR", diameter=25.0)},
          (1,), BK7, {"deviation_wavelength_nm": 632.8}),
    Table("main", "TECHSPEC® Fused Silica Wedge Prisms", "3407", "prism", "wedge",
          (Seg(213, "TECHSPEC® Fused Silica Wedge Prisms"),),
          ("dev", "a:wedge", "n:power_diopters", "s:u12", "p", "s:v12", "p", "s:u25", "p", "s:v25", "p"),
          {"u12": V("uncoated", diameter=12.5), "v12": V("UV-VIS", diameter=12.5),
           "u25": V("uncoated", diameter=25.0), "v25": V("UV-VIS", diameter=25.0)},
          (1,), "fused silica", {"deviation_wavelength_nm": 355}),
    Table("main", "TECHSPEC® N-BK7 Corner Cube Retroreflectors", "2048", "prism", "corner-cube",
          (Seg(214, "TECHSPEC® N-BK7 Corner Cube Retroreflectors"),),
          ("mat", "dia", "h", "n:beam_deviation_arcsec", "s:unc", "p", "p", "s:VIS-EXT", "s:NIR1", "s:NIR2", "p", "p",
           "s:ag", "p", "p", "s:agv", "p", "p", "s:agn", "p", "p"),
          {"unc": C("uncoated"), "VIS-EXT": C("VIS-EXT"), "NIR1": C("NIR I"), "NIR2": C("NIR II"),
           "ag": C("silver coated reflective surfaces"), "agv": C("silver reflective surfaces, VIS 0° entrance face"),
           "agn": C("silver reflective surfaces, NIR II entrance face")}, (1, 6)),
    Table("main", "TECHSPEC® UV Fused Silica Corner Cube Retroreflectors", "2888", "prism", "corner-cube",
          (Seg(214, "TECHSPEC® UV Fused Silica Corner Cube Retroreflectors"),),
          ("mat", "dia", "h", "n:beam_deviation_arcsec", "s:unc", "p", "p", "s:al", "p", "p"),
          {"unc": C("uncoated"), "al": C("aluminum coated reflective surfaces")}, (1, 6)),
    Table("main", "TECHSPEC® Mounted Corner Cube Retroreflectors", "2056", "prism", "corner-cube",
          (Seg(214, "TECHSPEC® Mounted Corner Cube Retroreflectors"),),
          ("dia", "n:mount_diameter_mm", "s:ag", "p", "p", "s:agv", "p", "p", "s:agn", "p", "p"),
          {"ag": C("silver coated reflective surfaces"), "agv": C("silver reflective surfaces, VIS 0° entrance face"),
           "agn": C("silver reflective surfaces, NIR II entrance face")}, (1, 6), BK7, {"mounted": True}),
    Table("main", "Hollow Retroreflectors", "1943", "prism", "hollow-retroreflector",
          (Seg(215, "Hollow Retroreflectors"),),
          ("ca", "n:beam_deviation_arcsec", "a:exiting_wavefront", "s:al", "p", "s:au", "p", "s:ag", "p"),
          {"al": C("aluminum"), "au": C("gold"), "ag": C("silver")}, (1,), "BOROFLOAT (mirror substrates)",
          {"hollow": True}),
    Table("main", "Replicated Hollow Metal Retroreflectors", "4104", "prism", "hollow-retroreflector",
          (Seg(215, "Replicated Hollow Metal Retroreflectors", x=(0, 370)),),
          ("dia", "ca", "h", "n:beam_deviation_arcsec", "a:mounting_thread", "s:au", "p", "s:al", "p"),
          {"au": C("bare gold"), "al": C("enhanced aluminum")}, (1,), "aluminum", {"hollow": True}),
    Table("main", "Ultrafast Dispersion-Compensating Prisms", "3705", "prism", "dispersive-brewster",
          skip="table printed without a text layer (see laser catalog)"),
    Table("main", "TECHSPEC® Equilateral Prisms", "2049", "prism", "equilateral",
          (Seg(216, "TECHSPEC® Equilateral Prisms"),), ("n:face_mm", "L", "s:unc", "p", "p", "s:MgF2", "p", "p"),
          STD_UVFS, (1, 6), "N-SF11"),
    Table("main", "TECHSPEC® 30°- 60°- 90° Littrow Dispersion Prisms", "2051", "prism", "littrow",
          (Seg(216, "Littrow Dispersion Prisms"),),
          ("n:A_mm", "n:B_mm", "n:C_mm", "s:unc", "p", "p", "s:al", "p", "p"),
          {"unc": C("uncoated"), "al": C("aluminized")}, (1, 6), BK7),
    # =========================================================== laser optics catalog L262
    Table("laser", "TECHSPEC® λ/10 UV Fused Silica Windows", "2331", "window", "flat-window",
          (Seg(101, y=(380, 900)),),
          ("dia", "t", "s:unc", "p", "s:UV-AR", "s:UV-VIS", "p", "s:VIS0", "s:NIR1", "s:NIR2", "p",
           "s:VIS-EXT", "s:VIS-NIR", "s:YAG", "p"), STD_UVFS, (1,), UVFS, {"surface_flatness": "λ/10 TWD @ 632.8nm"}),
    Table("laser", "TECHSPEC® λ/20 High Power Laser Line Windows", "2753", "window", "laser-window",
          (Seg(102, y=(250, 900), x=(0, 340)),), (), {k: C(k) for k in ("V266", "V355", "V532", "V1064")}, (1,),
          "excimer grade UV fused silica", {"surface_flatness": "λ/20 TWD @ 632.8nm"}, {"thickness_mm": 3.0},
          blocks=tuple((4, ("dia", f"s:{k}", "p")) for k in ("V266", "V355", "V532", "V1064"))),
    Table("laser", "TECHSPEC® Ultrafast Thin Windows", "3987", "window", "laser-window",
          (Seg(103, y=(380, 900), x=(0, 480)),), ("dia", "mat", "s:unc", "p"),
          {"unc": C("uncoated"), **{k: C("UF " + k) for k in ("370-550", "700-900", "950-1150", "1900-2200")}},
          (1,), None, {"surface_flatness": "λ/6 TWD @ 632.8nm"}, {"thickness_mm": 1.0},
          alt=(("dia", "mat", "s:370-550", "s:700-900", "s:950-1150", "s:1900-2200", "p"),)),
    Table("laser", "TECHSPEC® λ/10 Laser Line Coated Laser Windows", "3872", "window", "laser-window",
          (Seg(104, y=(380, 900), x=(90, 370)),), (),
          {"unc": V("uncoated", web="3950", subtype="laser-window"), **{f"V{w}": C(f"V{w}") for w in
                                                                         (266, 343, 355, 980, 1030, 1064, 1080, 515, 532)}},
          (1,), "fused silica", {"surface_flatness": "λ/10"},
          blocks=((8, ("dia", "t", "s:unc", "s:V266", "s:V343", "s:V355", "p")),
                  (8, ("dia", "t", "s:V980", "s:V1030", "s:V1064", "s:V1080", "p")),
                  (8, ("dia", "t", "s:V515", "s:V532", "p")))),
    Table("laser", "TECHSPEC® Dual-Band Anti-Reflection (AR) Laser Windows", "4191", "window", "laser-window",
          (Seg(105, y=(300, 900), x=(0, 600)),), ("dia", "t", "s:x", "p"), {"x": C("V532/1064")}, (1,),
          "fused silica", {"surface_flatness": "λ/10"}),
    Table("laser", "Laser Debris Shields", "3802", "window", "debris-shield",
          (Seg(106, y=(300, 900), x=(90, 400)),), (),
          {"unc": C("uncoated"), "V355": C("V355"), "V532": C("V532"), "V1064": C("V1064"), "NIR1": C("NIR I")},
          (1,), None,
          blocks=tuple((n, ("dia", "mat", "t", "a:thickness_tolerance_mm", "a:transmitted_wavefront", "a:surface_quality",
                            "a:parallelism_arcmin", f"s:{k}", "p"))
                       for n, k in ((3, "unc"), (2, "V355"), (2, "V532"), (3, "V1064"), (2, "NIR1")))),
    Table("laser", "TECHSPEC® Calcium Fluoride Windows", "2676", "window", "IR-window",
          (Seg(107, y=(600, 900)),),
          ("size", "t", "s:unc", "p", "s:UV-VIS", "p", "s:VIS-NIR", "p", "s:NIR2", "p", "s:1.65-3", "p", "s:2-5", "p"),
          STD_UVFS, (1,), "CaF2"),
    Table("laser", "Laser Grade C-Axis Sapphire Windows", "4096", "window", "laser-window",
          (Seg(108, y=(500, 900), x=(90, 400)),), (), {"unc": C("uncoated"), "ar": C("AR 1000-1100")}, (1,),
          "sapphire (C-axis)", blocks=((3, ("dia", "t", "ca", "s:unc", "p")), (3, ("dia", "t", "ca", "s:ar", "p")))),
    Table("laser", "Suprasil® Windows", "4092", "window", "IR-window",
          (Seg(109, y=(500, 900)),), ("dia", "t", "s:unc", "p", "s:NIR2", "p", "s:1.65-3", "p"), STD_UVFS, (1,),
          "Suprasil 300 (IR fused silica)", wl=(200, 3500)),
    Table("laser", "TECHSPEC® Zinc Selenide (ZnSe) Windows", "2721", "window", "IR-window",
          (Seg(110, y=(500, 900)),),
          ("size", "t", "s:unc", "p", "s:1.65-3", "p", "s:3-12", "p", "s:8-12", "p"), STD_UVFS, (1,), "ZnSe"),
    Table("laser", "Pure (Undoped) YAG Windows", "4545", "window", "IR-window",
          (Seg(111, y=(500, 900)),), ("dia", "s:unc", "p", "p"), STD_UVFS, (1, 11),
          "YAG (undoped)", fields={"thickness_mm": 1.0}, wl=(210, 5500)),
    Table("laser", "TECHSPEC® Nd:YAG Laser Line λ/20 UV Fused Silica Right Angle Prisms", "3864", "prism",
          "right-angle", (Seg(130, y=(300, 900), x=(0, 400)),), (), {k: C(k) for k in ("V266", "V355", "V532", "V1064")},
          (1,), UVFS, {"surface_flatness": "λ/20"},
          blocks=tuple((6, ("leg", "hyp", f"s:{k}", "p")) for k in ("V266", "V355", "V532", "V1064"))),
    Table("laser", "TECHSPEC® Equilateral Prisms", "2049", "prism", "equilateral",
          (Seg(131, y=(450, 720)),), ("n:face_mm", "L", "s:unc", "p", "s:MgF2", "p"), STD_UVFS, (1,), "N-SF11"),
    Table("laser", "Ultrafast Dispersion-Compensating Prisms", "3705", "prism", "dispersive-brewster",
          (Seg(131, y=(680, 760)),),
          ("mat", "a:dimensions_mm", "a:surface_quality", "a:GVD_fs2_per_mm_at_800nm", "a:apex_angle_deg",
           "a:surface_flatness", "s:x", "p"), {"x": V(None)}, (1,)),
    Table("laser", "TECHSPEC® Fused Silica Wedge Prisms", "3407", "prism", "wedge",
          (Seg(132, y=(550, 900)),), ("dia", "dev", "a:wedge", "s:unc", "p", "s:V1064", "p"),
          {"unc": C("uncoated"), "V1064": C("V1064")}, (1,), "fused silica", {"surface_flatness": "λ/10"}),
    Table("laser", "TECHSPEC® Anamorphic Prism Pairs", "2429", "prism", "anamorphic-pair",
          (Seg(150, y=(520, 700)),), ("a:mount", "a:coating_spec", "wlr", "a:magnification", "s:x", "p"),
          {"x": V(None)}, (1,), "N-SF11", alt=(("a:mount", "wlr", "a:magnification", "s:x", "p"),)),
]


# ====================================================================== text extraction

Cell = tuple[float, float, str]          # (x0, x1, text)
Line = tuple[float, list[Cell]]          # (y centre, cells sorted by x)


def page_words(page) -> list[tuple[float, float, float, str]]:
    """(y centre, x0, x1, text) of the horizontal words of a PyMuPDF page."""
    rotated = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            if abs(ln["dir"][0]) < 0.99:
                rotated.append(ln["bbox"])

    def inside(w):
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        return any(r[0] - 1 <= cx <= r[2] + 1 and r[1] - 1 <= cy <= r[3] + 1 for r in rotated)

    return [((w[1] + w[3]) / 2, w[0], w[2], w[4]) for w in page.get_text("words") if not inside(w)]


def lines_from_words(words, ytol: float = 2.5, gap: float = 3.0) -> list[Line]:
    """Cluster words into lines (by y) and cells (by x gaps smaller than ``gap`` points)."""
    rows: list[list] = []
    for w in sorted(words):
        if rows and abs(w[0] - rows[-1][0]) <= ytol:
            rows[-1][1].append(w)
        else:
            rows.append([w[0], [w]])
    out = []
    for y, ws in rows:
        cells: list[list] = []
        for _, x0, x1, t in sorted(ws, key=lambda w: w[1]):
            if cells and x0 - cells[-1][1] < gap:
                cells[-1][1] = x1
                cells[-1][2] += " " + t
            else:
                cells.append([x0, x1, t])
        out.append((y, [tuple(c) for c in cells]))
    return out


def lines_from_layout(text: str, char_w: float = 4.0, line_h: float = 10.0) -> list[Line]:
    """Lines from fixed-width text (cells separated by 2+ spaces): used by the tests."""
    out = []
    for i, line in enumerate(text.splitlines()):
        cells = [(m.start() * char_w, m.end() * char_w, m.group()) for m in re.finditer(r"\S+(?: \S+)*", line)]
        if cells:
            out.append((i * line_h, cells))
    return out


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).replace("μ", "µ")
    s = s.replace("−", "-").replace("‒", "-").replace("\u00a0", " ")
    s = re.sub(r"#(\d) (\d-\d{3})", r"#\1\2", s)          # '#2 3-426'
    return s.strip()


def atoms(cell: str) -> list[str]:
    """Split a cell into stock numbers / prices / placeholders when it consists only of those."""
    s = norm(cell)
    s = re.sub(r"^N (?=#|\d)", "", s)                     # 'N' new-product marker
    found = ATOM_RE.findall(s)
    if found and not ATOM_RE.sub("", s).strip(" |"):
        return [a for a in found]
    # mixed cell 'value $price' or '... #stock' -> split off trailing atoms
    m = re.match(r"^(.*?)\s+((?:(?:#\d\d-\d{3}\*?|\$[\d,]+\.\d\d)\s*)+)$", s)
    if m and not re.search(r"#\d\d-\d{3}|\$\d", m.group(1)):
        return [m.group(1)] + ATOM_RE.findall(m.group(2))
    return [s]


def is_stock(t: str) -> bool:
    return bool(STOCK_RE.fullmatch(t))


def is_price(t: str) -> bool:
    return bool(PRICE_RE.fullmatch(t))


def row_tokens(cells: list[Cell], x: tuple[float, float]) -> list[str]:
    toks: list[str] = []
    for x0, x1, t in cells:
        cx = (x0 + x1) / 2
        if not (x[0] <= cx < x[1]):
            continue
        for a in atoms(t):
            if a in TAB_WORDS or re.fullmatch(r"[A-EN]|[a-z]|®", a):
                continue
            toks.append(a)
    return toks


def is_candidate(toks: list[str]) -> bool:
    return (any(is_stock(t) or is_price(t) for t in toks)
            or (len(toks) >= 3 and all(t in PLACEHOLDERS for t in toks)))


def is_stop(text: str) -> bool:
    return "www.edmundoptics.com/" in text or text.startswith("TECHSPEC")


def segment_rows(lines: list[Line], seg: Seg) -> list[list[str]]:
    """Candidate rows of one table segment, top to bottom."""
    texts = [(y, " ".join(c[2] for c in cells), cells) for y, cells in lines]
    if seg.y is not None:
        lo, hi = seg.y
        region = [(y, t, c) for y, t, c in texts if lo <= y <= hi]
    else:
        hits = [i for i, (_, t, _) in enumerate(texts) if norm(seg.anchor) in norm(t)]
        if not hits or seg.nth >= len(hits) or -seg.nth > len(hits):
            raise LookupError(f"anchor {seg.anchor!r} #{seg.nth} not found on page {seg.page}")
        start = hits[seg.nth]
        region = []
        for y, t, c in texts[start + 1:]:
            toks = row_tokens(c, seg.x)
            if not is_candidate(toks) and is_stop(norm(t)):
                break
            region.append((y, t, c))
    rows = []
    for _, _, cells in region:
        toks = row_tokens(cells, seg.x)
        if is_candidate(toks):
            rows.append(toks)
    return rows


# ====================================================================== row parsing

@dataclass
class Listing:
    stock: str
    table: Table
    catalog: CatalogInfo
    page: int
    variant: V
    values: dict                 # role -> raw text (snapshot when the stock column was read)
    prices: list[float | None]
    error: str | None = None
    join: tuple | None = None    # (table name, row index) when built by joining spread pages


def dims_key(values: dict) -> tuple:
    """Comparable outer dimensions of a listing (size/diameter numbers and thickness)."""
    size = values.get("size") or values.get("dia") or ""
    nums = tuple(sorted(set(float(x) for x in NUM_RE.findall(size))))
    t = values.get("t")
    return nums, (float(NUM_RE.search(t).group()) if t and NUM_RE.search(t) else None)


def price_of(t: str) -> float | None:
    m = PRICE_RE.fullmatch(t)
    return float(m.group(1).replace(",", "")) if m else None


def layout_for(t: Table, toks: list[str], block_cols: tuple[str, ...] | None) -> tuple[str, ...] | None:
    for cols in ((block_cols,) if block_cols else (t.cols,) + t.alt):
        if len(cols) == len(toks):
            return cols
    return None


def parse_row(t: Table, cat: CatalogInfo, page: int, toks: list[str],
              block_cols: tuple[str, ...] | None = None) -> list[Listing]:
    stocks = [STOCK_RE.fullmatch(x).group(1) for x in toks if is_stock(x)]
    cols = layout_for(t, toks, block_cols)
    if cols is None:
        return [Listing(s, t, cat, page, V(), {}, [], error="row does not match the declared column layout")
                for s in stocks]
    out: list[Listing] = []
    values: dict = {}
    pending: list[Listing] = []
    prices: list[str] = []

    def flush():
        ps = [price_of(p) for p in prices]
        for L in pending:
            L.prices = ps
        pending.clear()
        prices.clear()

    for role, tok in zip(cols, toks):
        if role == "p":
            prices.append(tok)
            continue
        if prices:
            flush()
        if role.startswith(("s:", "s?:")):
            if tok in PLACEHOLDERS:
                continue
            m = STOCK_RE.fullmatch(tok)
            if not m:
                return [Listing(s, t, cat, page, V(), {}, [], error="stock-number column holds a non-stock value")
                        for s in stocks]
            name = role.split(":", 1)[1]
            L = Listing(m.group(1), t, cat, page, t.variants.get(name, V()), dict(values), [])
            if role.startswith("s?"):
                L.error = "stock number position is ambiguous (merged cells spanning rows)"
            pending.append(L)
            out.append(L)
        elif role == "-":
            continue
        else:
            if is_stock(tok) or is_price(tok):
                return [Listing(s, t, cat, page, V(), {}, [], error="value column holds a stock number or price")
                        for s in stocks]
            values[role] = tok
    flush()
    return out


def table_listings(t: Table, cat: CatalogInfo, pages: dict[int, list[Line]]) -> list[Listing]:
    seg_rows = [segment_rows(pages[s.page], s) for s in t.segs]
    n = len(seg_rows[0])
    page = t.segs[0].page
    if any(len(r) != n for r in seg_rows):
        out = []
        for rs, s in zip(seg_rows, t.segs):
            for toks in rs:
                for x in toks:
                    if is_stock(x):
                        out.append(Listing(STOCK_RE.fullmatch(x).group(1), t, cat, s.page, V(), {}, [],
                                           error="spread pages have different row counts"))
        return out
    rows = [sum(parts, []) for parts in zip(*seg_rows)]
    block_of: list[tuple[str, ...] | None] = [None] * len(rows)
    if t.blocks:
        if sum(b[0] for b in t.blocks) != len(rows):
            return [Listing(STOCK_RE.fullmatch(x).group(1), t, cat, page, V(), {}, [],
                            error=f"expected {sum(b[0] for b in t.blocks)} rows in table blocks, found {len(rows)}")
                    for r in rows for x in r if is_stock(x)]
        i = 0
        for nrows, cols in t.blocks:
            for _ in range(nrows):
                block_of[i] = cols
                i += 1
    out = []
    for i, (toks, bc) in enumerate(zip(rows, block_of)):
        ls = parse_row(t, cat, page, toks, bc)
        if len(t.segs) > 1:
            first = len(seg_rows[0][i])
            right = {STOCK_RE.fullmatch(x).group(1) for x in toks[first:] if is_stock(x)}
            for L in ls:
                if L.stock in right:
                    L.join = (t.name, i)
                    L.page = t.segs[-1].page
        out.extend(ls)
    return out


def verify_joins(by_stock: dict[str, list[Listing]]) -> None:
    """Spread pages are joined row by row, but the print does not always keep the same row order
    on both pages. A joined row is accepted only if one of its stock numbers is also listed in
    another table (another catalog) with the same outer dimensions."""
    groups: dict[tuple, list[Listing]] = {}
    for ls in by_stock.values():
        for L in ls:
            if L.join and L.error is None:
                groups.setdefault(L.join, []).append(L)
    for key, ls in groups.items():
        confirmed = conflict = False
        for L in ls:
            for O in by_stock[L.stock]:
                if O is L or O.error or O.join:
                    continue
                if dims_key(O.values) == dims_key(L.values):
                    confirmed = True
                else:
                    conflict = True
        if conflict or not confirmed:
            why = ("spread-page row join contradicted by another catalog listing (row order differs between pages)"
                   if conflict else "spread-page row join not confirmed by another catalog listing")
            for L in ls:
                L.error = why


# ====================================================================== part building

def num(s: str | None) -> float | None:
    if s is None:
        return None
    m = NUM_RE.search(s.replace(",", ""))
    return float(m.group()) if m else None


def parse_size(s: str, default_shape: str) -> dict:
    """'5.0 Dia.', '25.0 Sq.', '6.0 x 6.0', '50 x 50mm', '12.5' -> diameter / width+height."""
    s0 = s.replace("‡", "").replace("mm", " ").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*", s0)
    if m:
        return {"width_mm": float(m.group(1)), "height_mm": float(m.group(2)), "shape": "rectangular"}
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(Dia\.?|Sq\.?)?\s*", s0)
    if not m:
        raise Skip(f"cannot parse size {s!r}")
    v = float(m.group(1))
    kind = (m.group(2) or "").lower()
    if kind.startswith("sq") or (not kind and default_shape == "square"):
        return {"width_mm": v, "height_mm": v, "shape": "square"}
    if not kind and default_shape == "rect":
        raise Skip(f"size {s!r} is not WxH")
    return {"diameter_mm": v, "shape": "round"}


def parse_wl_range(s: str) -> tuple[float, float] | None:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*(nm|µm)?", s.strip())
    if not m:
        return None
    f = 1000.0 if m.group(3) == "µm" else 1.0
    return (float(m.group(1)) * f, float(m.group(2)) * f)


def parse_angle_deg(s: str) -> float | None:
    """'0.5°' / '1.0°' -> degrees; "2° 5'56\"" -> degrees."""
    s = s.replace("’", "'").replace("”", '"').replace("˚", "°")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*°\s*(?:(\d+)\s*'\s*(?:(\d+(?:\.\d+)?)\s*\")?)?", s.strip())
    if not m:
        m2 = re.fullmatch(r"(\d+(?:\.\d+)?)", s.strip())
        return float(m2.group(1)) if m2 else None
    d = float(m.group(1)) + (float(m.group(2) or 0) / 60) + (float(m.group(3) or 0) / 3600)
    return round(d, 4)


def wedge_arcmin(s: str) -> float | None:
    s = s.replace("’", "'").replace("′", "'").replace("˚", "°")
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*'", s)
    if m:
        return float(m.group(1))
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*°(?:\s*(\d+)\s*')?(?:\s*(\d+(?:\.\d+)?)\s*\")?", s)
    if m:
        return round(float(m.group(1)) * 60 + float(m.group(2) or 0) + float(m.group(3) or 0) / 60, 3)
    return None


def build_component(L: Listing) -> tuple[ComponentSpec, Coating | None, str]:
    t, v, vals = L.table, L.variant, L.values
    k = 25.4 if t.inch else 1.0
    spec: dict = {"subtype": v.subtype or t.subtype, "material": v.material or t.material}
    spec.update(t.fields)
    attrs: dict = dict(t.attrs)
    attrs.update(dict(v.attrs))
    dims = ""
    for role, raw in vals.items():
        if role == "size":
            d = parse_size(raw, t.shape)
            shape = d.pop("shape")
            spec.update({a: round(b * k, 3) for a, b in d.items()})
            attrs["outline"] = shape
            if t.inch:
                attrs["size_in"] = raw
            dims = raw if not t.inch else f"{raw} in"
        elif role in ("dia", "t", "L", "ca", "w", "h", "aperture"):
            x = num(raw)
            if x is None or x <= 0:
                raise Skip(f"cannot parse {role} value {raw!r}")
            x = round(x * k, 3)
            key = {"dia": "diameter_mm", "t": "thickness_mm", "L": "length_mm", "ca": "clear_aperture_mm",
                   "w": "width_mm", "h": "height_mm", "aperture": "width_mm"}[role]
            spec[key] = x
            if role == "aperture":
                attrs["aperture_mm"] = x
            if t.inch and role in ("dia", "t"):
                attrs[f"{key[:-3]}_in"] = num(raw)
        elif role == "leg":
            x = num(raw)
            if not x:
                raise Skip(f"cannot parse leg length {raw!r}")
            spec["width_mm"] = spec["height_mm"] = x
            attrs["leg_mm"] = x
        elif role == "hyp":
            attrs["hypotenuse_mm"] = num(raw)
        elif role == "mat":
            spec["material"] = raw
        elif role == "wlr":
            spec["wavelength_range_nm"] = parse_wl_range(raw)
            if spec["wavelength_range_nm"] is None:
                raise Skip(f"cannot parse wavelength range {raw!r}")
        elif role == "dev":
            dv = parse_angle_deg(raw)
            if dv is None:
                raise Skip(f"cannot parse deviation {raw!r}")
            attrs["deviation_deg"] = dv
        elif role.startswith("n:"):
            x = num(raw)
            if x is None:
                raise Skip(f"cannot parse {role[2:]} value {raw!r}")
            attrs[role[2:]] = x
        elif role.startswith("a:"):
            key = role[2:]
            if key == "wedge":
                attrs["wedge"] = raw
                w = wedge_arcmin(raw)
                if w is not None:
                    attrs["wedge_arcmin"] = w
            else:
                attrs[key] = raw
    if v.diameter:
        spec["diameter_mm"] = v.diameter
    if v.label:
        attrs["variant"] = v.label
    coat = coating_for(v.coating)
    if coat is not None:
        attrs["coating"] = coat.text
    if v.coating is None and "coating_spec" in attrs:
        attrs["coating"] = attrs["coating_spec"]
    wl = v.wl or coating_range(coat) or spec.get("wavelength_range_nm") or t.wl
    spec["wavelength_range_nm"] = wl
    if v.center_nm:
        spec["center_wavelength_nm"] = v.center_nm
    elif coat is not None and coat.kind == "V-coat" and len(coat.bands) == 1:
        spec["center_wavelength_nm"] = coat.bands[0].min_nm
    if (spec.get("subtype") == "light-pipe" and "width_mm" in spec):
        spec["diameter_mm"] = None
    spec["attributes"] = {a: b for a, b in attrs.items() if b is not None}
    if not dims:
        parts = []
        if spec.get("diameter_mm"):
            parts.append(f"{spec['diameter_mm']:g}mm Dia.")
        elif spec.get("width_mm") and spec.get("height_mm"):
            parts.append(f"{spec['width_mm']:g} x {spec['height_mm']:g}mm")
        if spec.get("length_mm"):
            parts.append(f"{spec['length_mm']:g}mm L")
        dims = " ".join(parts)
    if spec.get("thickness_mm") and t.category == "window":
        dims += f" x {spec['thickness_mm']:g}mm"
    if "wedge" in attrs and t.category == "window":
        dims += f", {attrs['wedge']} wedge"
    if "deviation_deg" in attrs and t.subtype == "wedge":
        dims += f", {attrs['deviation_deg']:g}° deviation"
    return ComponentSpec(**spec), coat, dims.strip()


def check_existing(stock: str) -> None:
    f = PARTS_DIR / f"{stock}.json"
    if f.exists():
        try:
            cat = json.loads(f.read_text()).get("category")
        except (OSError, ValueError):
            cat = None
        if cat not in ("window", "prism"):
            raise Skip(f"stock number already stored as category {cat!r} by another importer")


def source_for(L: Listing) -> Source:
    return Source(kind="catalog-pdf", url=family_url(L.variant.web or L.table.web),
                  retrieved_at=L.catalog.created,
                  note=f"Edmund {L.catalog.name} ({L.catalog.filename}) p.{L.page}; {L.table.name}")


def offer_prices(L: Listing) -> tuple[float, list[PriceTier]]:
    t = L.table
    if len(L.prices) != len(t.tiers):
        raise Skip("price columns do not match the declared quantity tiers")
    if not L.prices or L.prices[0] is None or L.prices[0] <= 0:
        raise Skip("no listed price")
    tiers = [PriceTier(min_quantity=q, unit_price=p) for q, p in zip(t.tiers, L.prices) if p is not None and p > 0]
    return L.prices[0], tiers


def build_part(listings: list[Listing]) -> Part:
    good = [L for L in listings if L.error is None]
    if not good:
        raise Skip(listings[0].error)
    good.sort(key=lambda L: NEWEST_FIRST.index(L.catalog.key))
    L = good[0]
    check_existing(L.stock)
    price, tiers = offer_prices(L)
    others = []
    for O in good[1:]:
        try:
            op, ot = offer_prices(O)
        except Skip:
            continue
        others.append({"catalog": O.catalog.name, "page": O.page, "unit_price": op})
        if len(ot) > len(tiers) and op == price:
            tiers = ot
    comp, coat, dims = build_component(L)
    t = L.table
    noun = t.name.replace("TECHSPEC® ", "").replace("®", "")
    coat_txt = coat.text if coat is not None else None
    title = f"{dims}, {noun}" if dims else noun
    if coat_txt and coat_txt.lower() != "uncoated" and coat_txt.lower() not in noun.lower():
        title += f", {coat_txt}"
    elif coat_txt and coat_txt.lower() == "uncoated" and len(t.variants) > 1:
        title += ", Uncoated"
    if L.variant.label:
        title += f" ({L.variant.label})"
    checks = {"price_source": "catalogue", "layout": "declared columns matched by cell count"}
    if others:
        checks["other_listings"] = others
    sources = [source_for(x) for x in good]
    return Part(
        id=f"{VENDOR}:{L.stock}", vendor=VENDOR, part_number=L.stock, title=title, category=t.category,
        family=t.name,
        offer=Offer(vendor=VENDOR, sku=L.stock, url=family_url(L.variant.web or t.web), currency="USD",
                    unit_price=price, tiers=tiers, buyable=True, in_stock=None, retrieved_at=L.catalog.created),
        coating=coat, component=comp, sources=sources, checks=checks)


# ====================================================================== driver

def load_pages(cat: CatalogInfo, pages: set[int]) -> dict[int, list[Line]]:
    import pymupdf
    doc = pymupdf.open(CACHE_DIR / cat.filename)
    if doc.page_count != cat.pages:
        raise SystemExit(f"{cat.filename}: expected {cat.pages} pages, found {doc.page_count}")
    return {p: lines_from_words(page_words(doc[p - 1])) for p in sorted(pages)}


def collect(tables: list[Table], page_lines: dict[str, dict[int, list[Line]]]):
    by_stock: dict[str, list[Listing]] = {}
    table_skips: list[tuple[str, str]] = []
    for t in tables:
        if t.skip:
            table_skips.append((f"table:{t.catalog}:{t.name}", t.skip))
            continue
        try:
            ls = table_listings(t, CATALOGS[t.catalog], page_lines[t.catalog])
        except LookupError as e:
            table_skips.append((f"table:{t.catalog}:{t.name}", str(e)))
            continue
        if not ls:
            table_skips.append((f"table:{t.catalog}:{t.name}", "no rows found"))
        for L in ls:
            by_stock.setdefault(L.stock, []).append(L)
    verify_joins(by_stock)
    return by_stock, table_skips


def _raise(msg: str):
    def f():
        raise Skip(msg)
    return f


def items(tables: list[Table] | None = None):
    tables = tables if tables is not None else TABLES
    need: dict[str, set[int]] = {}
    for t in tables:
        if not t.skip:
            for s in t.segs:
                need.setdefault(t.catalog, set()).add(s.page)
    page_lines = {c: load_pages(CATALOGS[c], ps) for c, ps in need.items()}
    by_stock, table_skips = collect(tables, page_lines)
    for key, why in table_skips:
        yield key, _raise(why)
    for stock, ls in by_stock.items():
        yield f"{VENDOR}:{stock}", (lambda ls=ls: build_part(ls))


def cli(argv: list[str]) -> None:
    import argparse

    from .base import run
    p = argparse.ArgumentParser(prog="optoparts import edmund_windows_prisms",
                                description="Import Edmund Optics windows, diffusers and prisms from the 2026 PDF catalogs")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--dump", metavar="CAT:PAGE", help="print the extracted cell rows of one page and exit")
    a = p.parse_args(argv)
    if a.dump:
        c, pg = a.dump.split(":")
        for y, cells in load_pages(CATALOGS[c], {int(pg)})[int(pg)]:
            print(f"{y:6.1f}  " + " | ".join(f"{x0:.0f}:{t}" for x0, _, t in cells))
        return
    run(REPORT_NAME, items(), verbose=a.verbose, dry_run=a.dry_run)

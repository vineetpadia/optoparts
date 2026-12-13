"""Edmund Optics polarizers, waveplates and beamsplitters from the 2026 print catalogs.

Source: local copies of Edmund's printed catalogs (``.cache/catalogs/edmund``), never the web.
The text layer is read as ``pdftotext -layout`` text (pre-extracted under ``txt/``, or produced
on the fly); table *headers* and spec boxes in these PDFs are vector outlines, so every table
is described by a hand-written layout (``TABLES``, transcribed from the rendered pages): the
column order of the text-layer cells, which columns hold stock numbers and which prices
belong to them, plus the family facts printed in the spec box (substrate, wavelength range,
extinction ratio...). Values that vary per row (sizes, stock numbers, prices, row specs) are
always read from the text layer; a row whose cells do not match the declared layout is
refused (every stock number on it is skipped with a reason).

* Price: the qty-1 column in USD; further columns of the same price block become tiers.
  Stock numbers without a printed price ('-', 'N/A', 'prices vary') are not imported.
* Several stock columns followed by one price block share that price (e.g. λ/4 | λ/2 | Price).
* Waveplates become ``category="waveplate"`` only for λ/2 or λ/4 plates with a stated design
  wavelength or range (round parts: ``WaveplateSpec`` has no rectangular outline).
* Parts already on disk with another category (written by another importer) are left alone.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable

from .. import store
from ..schema import Coating, ComponentSpec, Offer, Part, PriceTier, Source, WaveplateSpec
from .base import Skip
from .edmund import CATALOGS, CatalogInfo, family_url

VENDOR = "edmund"
REPORT_NAME = "edmund-polarization"
ROOT = Path(__file__).resolve().parents[3]
CACHE_DIR = ROOT / ".cache" / "catalogs" / "edmund"
TXT_NAMES = {"main": "main-catalog.txt", "laser": "laser-optics-L262.txt", "imaging": "imaging-optics-V263.txt"}

STOCK_RE = re.compile(r"#(\d\d-\d{3})(\**)")
PRICE_RE = re.compile(r"^\$\s?(\d{1,3}(?:,\d{3})*\.\d\d)$")
BARE_PRICE_RE = re.compile(r"^(\d{1,3}(?:,\d{3})*\.\d\d)$")
PLACEHOLDER = {"N/A", "*", "-", "–", "—", ""}
DASHES = "\u2010\u2011\u2012\u2013\u2014\u2212"


# ====================================================================== table declarations

@dataclass
class Table:
    catalog: str                      # CATALOGS key
    page: int                         # 1-based PDF page
    anchor: str                       # regex for the table title line (last match on the page)
    name: str                         # family (table title)
    web: str                          # family web code
    category: str                     # polarizer | beamsplitter | waveplate
    subtype: str
    cols: tuple[str, ...]             # one name per text-layer cell, see Table docs below
    item: str = ""                    # singular item name for titles
    tiers: tuple[int, ...] = (1,)     # min quantities of the price columns of one block
    fam: dict = field(default_factory=dict)       # family facts (ComponentSpec fields / attrs)
    groups: dict = field(default_factory=dict)    # stock-column group -> overrides
    window: tuple[int, int] = (0, 10_000)         # char columns of the layout text
    optional_tail: int = 0            # trailing price cells that may be missing
    seq_groups: tuple[str, ...] = ()  # free sequence mode: priced stocks -> groups in order
    skip: str | None = None           # whole table refused with this reason
    post: Callable | None = None      # post(values: dict) -> None, row-dependent facts
    bare_prices: bool = False         # laser catalog prints prices without '$'
    star: dict = field(default_factory=dict)      # overrides for stock numbers with '*' / '**'
    wp: dict | None = None            # waveplate defaults (kind, material, mounted, ...)

# Column names: 'S' / 'S@g' stock number (group g), 'P' price, 'x' ignored, '<name>@g' value
# that belongs to group g only; data names: dims, dia, thk, ca, len, wl, dwl, wlum, ratio,
# aoi, mat, ret, tol, tolcoat, type; 'a:<key>' raw attribute.

P, S = "P", "S"
POL, BS, WP = "polarizer", "beamsplitter", "waveplate"
M = "main"


def _er_by_material(table: dict) -> Callable:
    def post(v):
        er = table.get(v.get("material", ""))
        if er:
            v["attrs"]["extinction_ratio"] = er
    return post


def _glan_subtype(v):
    t = v["attrs"].pop("type", "").lower()
    if t not in ("glan-taylor", "glan-laser", "glan-thompson"):
        raise Skip(f"unknown Glan type {t!r}")
    v["subtype"] = t
    v["item"] = {"glan-taylor": "Glan-Taylor Polarizer", "glan-laser": "Glan-Laser Polarizer",
                 "glan-thompson": "Glan-Thompson Polarizer"}[t]


def _harmonic_label(v):
    a = v["attrs"]
    r = a.get("reflected_DWL_nm") or a.get("reflected_wavelength_nm")
    tr = a.get("transmitted_DWL_nm") or a.get("transmitted_wavelength_nm")
    v["label"] = f"R {r}nm / T {tr}nm, {a['AOI_deg']:g}° AOI"


def _vis_nir_coating(v):
    c = v["attrs"].get("coating")
    rng = {"VIS": (400.0, 700.0), "NIR": (700.0, 1100.0)}.get(c)
    if not rng:
        raise Skip(f"unknown coating {c!r}")
    v["wavelength_range_nm"] = rng


def _inline_type(v):
    t = v["attrs"].pop("type", "")
    v["subtype"] = {"Non-Polarizing": "cube-nonpolarizing", "Standard": "cube"}.get(t) or _raise(f"type {t!r}")


def _cmount_ratio(v):
    m = re.search(r"(\d+)R/(\d+)T", v["attrs"].get("beamsplitter_included", ""))
    if not m:
        raise Skip("split ratio not stated")
    v["attrs"]["split_ratio_R:T"] = f"{m.group(1)}:{m.group(2)}"


def _plate_ar(v):
    c = v["attrs"].pop("comments", "")
    v["attrs"]["back_surface_AR"] = c == "AR CTD"


def _quantum_order(v):
    o = v["attrs"].pop("order", "")
    v["wp_kind"] = {"Zero": "zero-order", "First": "low-order"}.get(o) or _raise(f"retardance order {o!r}")
    v["attrs"]["retardance_order"] = o


def _raise(msg):
    raise Skip(msg)


VIS = (400.0, 700.0)
CUBE = {"cube": True}

TABLES: list[Table] = [
    # ------------------------------------------------------------------ polarizers, main p.182-189
    Table(M, 182, r"^\s*Ultraviolet \(UV\) Linear Polarizing Film\s*$", "Ultraviolet (UV) Linear Polarizing Film",
          "4402", POL, "linear-film", ("dims", "a:dimensional_tolerance_mm", "thk", "a:thickness_tolerance_mm", S, P, P),
          item="UV Linear Polarizing Film", tiers=(1, 10),
          fam={"material": "CTA (cellulose triacetate) film", "wavelength_range_nm": (320.0, 750.0),
               "extinction_ratio": "1000:1 @ 325-400nm, 6000:1 @ 400-750nm"}),
    Table(M, 182, r"XP38 Linear Polarizing Film", "XP38 Linear Polarizing Film", "4261", POL, "linear-film",
          ("dims", "a:dimensional_tolerance_mm", "thk", S, P, P), item="XP38 Linear Polarizing Film", tiers=(1, 10),
          fam={"material": "Polymer Film XP38", "wavelength_range_nm": VIS, "extinction_ratio": "up to 7500:1"}),
    Table(M, 182, r"TECHSPEC® Ultra-High Contrast Polarizing Film \(XP42HE\)\s*$",
          "TECHSPEC® Ultra-High Contrast Polarizing Film (XP42HE)", "4432", POL, "linear-film",
          ("dims", "a:dimensional_tolerance_mm", S, P, P), item="Ultra-High Contrast Polarizing Film (XP42HE)",
          tiers=(1, 11), fam={"material": "Polymer Film XP42HE-40", "wavelength_range_nm": (420.0, 700.0),
                              "thickness_mm": 0.40, "extinction_ratio": "30,000:1 (nominal at 555nm)"}),
    Table(M, 183, r"^\s*Commercial Grade NIR Polarizing Film \(XP-NIR\)\s*$", "Commercial Grade NIR Polarizing Film (XP-NIR)",
          "4629", POL, "linear-film", ("dims", "a:dimensional_tolerance_mm", S, P, P), optional_tail=1,
          item="Commercial Grade NIR Polarizing Film (XP-NIR)", tiers=(1, 11),
          fam={"material": "XP-NIR polarizing film", "wavelength_range_nm": (800.0, 1000.0), "thickness_mm": 0.21,
               "extinction_ratio": ">160:1 @ 800-1000nm"}),
    Table(M, 183, r"^\s*High Contrast Near-Infrared \(NIR\) Polarizing Film\s*$", "High Contrast Near-Infrared (NIR) Polarizing Film",
          "4365", POL, "linear-film", ("dims", "a:dimensional_tolerance_mm", "thk", S, P, P),
          item="High Contrast NIR Polarizing Film", tiers=(1, 10),
          fam={"material": "Polymer film on TAC", "wavelength_range_nm": (415.0, 1600.0),
               "extinction_ratio": ">1000:1 @ 700-1600nm, >10,000:1 @ 400-800nm"}),
    Table(M, 183, r"TECHSPEC® High Contrast Plastic Linear Polarizers\s*$", "TECHSPEC® High Contrast Plastic Linear Polarizers",
          "3434", POL, "linear-film", ("dims", S, P, P), item="High Contrast Plastic Linear Polarizer", tiers=(1, 6),
          fam={"material": "XP42-200 on PMMA", "wavelength_range_nm": VIS, "thickness_mm": 2.215,
               "extinction_ratio": "9,000:1"}),
    Table(M, 184, r"TECHSPEC® High Contrast Glass Linear Polarizers \(XP42\)\s*$",
          "TECHSPEC® High Contrast Glass Linear Polarizers (XP42)", "4263", POL, "linear-glass",
          ("dia", "S@u", P, P, "S@c", P, P), item="High Contrast Glass Linear Polarizer (XP42)", tiers=(1, 10),
          fam={"material": "XP42 film laminated between glass", "thickness_mm": 2.00,
               "extinction_ratio": "9000:1 @ 546nm"},
          groups={"u": {"wavelength_range_nm": VIS, "coating": "Uncoated", "label": "Uncoated"},
                  "c": {"wavelength_range_nm": (425.0, 700.0), "coating": "VIS AR (Ravg <0.5% @ 425-700nm)",
                        "label": "VIS AR Coated"}}),
    Table(M, 184, r"TECHSPEC® High Performance Glass Linear Polarizers\s*$", "TECHSPEC® High Performance Glass Linear Polarizers",
          "2342", POL, "linear-glass", ("dia", S, P, P), item="High Performance Glass Linear Polarizer", tiers=(1, 6),
          fam={"material": "Polymer film between B270", "wavelength_range_nm": VIS, "thickness_mm": 2.0,
               "extinction_ratio": "10,000:1"}),
    Table(M, 184, r"^\s*Linear Glass Polarizing Filters\s*$", "Linear Glass Polarizing Filters", "1558", POL, "linear-glass",
          ("dia", "thk", S, P, P), item="Linear Glass Polarizing Filter", tiers=(1, 6),
          fam={"wavelength_range_nm": VIS, "extinction_ratio": "100:1", "polarization_efficiency_%": 95}),
    Table(M, 185, r"^\s*Nanoparticle Polarizers\s*$", "Nanoparticle Polarizers", "2464", POL, "nanoparticle",
          ("dia", "S@uv", P, "S@vn", P, "S@nir", P), item="Nanoparticle Polarizer",
          fam={"material": "Soda lime float glass doped with silver nanoparticles", "thickness_mm": 2.0, "AOI_deg": "±20"},
          groups={"uv": {"wavelength_range_nm": (365.0, 395.0), "label": "UV 365-395nm",
                         "extinction_ratio": ">1,000:1 @ 365-395nm, >100,000:1 @ 372-388nm"},
                  "vn": {"wavelength_range_nm": (600.0, 1000.0), "label": "VIS-NIR 600-1000nm",
                         "extinction_ratio": ">1000:1 @ 600-1000nm, >100,000:1 @ 660-750nm"},
                  "nir": {"wavelength_range_nm": (650.0, 1700.0), "label": "NIR 650-1700nm",
                          "extinction_ratio": ">1,000:1 @ 650-1700nm, >100,000:1 @ 900-1200nm"}}),
    Table(M, 185, r"^\s*Ultra-Thin Nanoparticle Polarizers\s*$", "Ultra-Thin Nanoparticle Polarizers", "4416", POL,
          "nanoparticle", ("dims", "a:transmission_%", "wl", "S@u", P, "S@s", P, "S@d", P),
          item="Ultra-Thin Nanoparticle Polarizer",
          fam={"material": "Sodium silicate glass doped with silver nanoparticles", "thickness_mm": 0.09,
               "extinction_ratio": ">10,000:1"},
          groups={"u": {"coating": "Uncoated", "label": "Uncoated"},
                  "s": {"coating": "Single-side AR", "label": "Single-Side AR"},
                  "d": {"coating": "Double-side AR", "label": "Double-Side AR"}}),
    Table(M, 185, r"^\s*Corning Polarcor™ Glass Polarizers\s*$", "Corning Polarcor™ Glass Polarizers", "4037", POL,
          "linear-glass", ("dims", "S@a", "S@b", "S@c", P, "S@d", P, "S@e", P), item="Corning Polarcor™ Glass Polarizer",
          fam={"material": "Borosilicate glass containing elongated silver crystals", "thickness_mm": 0.5},
          groups={"a": {"wavelength_range_nm": (630.0, 700.0), "label": "633nm", "extinction_ratio": ">10,000:1"},
                  "b": {"wavelength_range_nm": (740.0, 860.0), "label": "800nm", "extinction_ratio": ">10,000:1"},
                  "c": {"wavelength_range_nm": (960.0, 1160.0), "label": "1060nm", "extinction_ratio": ">10,000:1"},
                  "d": {"wavelength_range_nm": (1510.0, 1590.0), "label": "1550nm", "extinction_ratio": ">100,000:1"},
                  "e": {"wavelength_range_nm": (600.0, 1100.0), "label": "600-1100nm", "extinction_ratio": ">10,000:1"}}),
    Table(M, 186, r"^\s*Protective Overcoat Wire Grid Polarizers\s*$", "Protective Overcoat Wire Grid Polarizers", "4060",
          POL, "wire-grid", ("dims", S, P, P), item="Protective Overcoat Wire Grid Polarizer", tiers=(1, 11),
          fam={"material": "Corning Eagle XG", "wavelength_range_nm": (420.0, 700.0), "thickness_mm": 0.70,
               "extinction_ratio": "348:1 @ 450nm, 885:1 @ 550nm, 1229:1 @ 650nm", "AOI_deg": "0 ±20"}),
    Table(M, 186, r"^\s*NIR Wire Grid Polarizers\s*$", "NIR Wire Grid Polarizers", "4431", POL, "wire-grid",
          ("dims", "thk", "ca", "S@hc", "S@ht", P), item="NIR Wire Grid Polarizer",
          fam={"material": "Wire grid on display grade glass", "wavelength_range_nm": (700.0, 2500.0), "AOI_deg": "0 ±20"},
          groups={"hc": {"label": "High Contrast", "version": "high contrast"},
                  "ht": {"label": "High Transmission", "version": "high transmission"}}),
    Table(M, 186, r"^\s*UV Wire Grid Linear Polarizers\s*$", "UV Wire Grid Linear Polarizers", "4156", POL, "wire-grid",
          ("dia", "thk", "ca", S, P), item="UV Wire Grid Linear Polarizer",
          fam={"material": "Fused Silica (Corning 7980)", "wavelength_range_nm": (240.0, 400.0), "AOI_deg": "0 ±20"}),
    Table(M, 187, r"^\s*Ultra Broadband Wire Grid Polarizers\s*$", "Ultra Broadband Wire Grid Polarizers", "3330", POL,
          "wire-grid", ("dims", "thk", "a:mount", S, P, P), item="Ultra Broadband Wire Grid Polarizer", tiers=(1, 11),
          fam={"material": "Fused Silica", "wavelength_range_nm": (300.0, 3200.0), "extinction_ratio": "5000:1 @ 3200nm"}),
    Table(M, 187, r"^\s*High Contrast IR Wire Grid Polarizers\s*$", "High Contrast IR Wire Grid Polarizers", "3632", POL,
          "wire-grid", ("wlum", "a:operating_temperature_C", "a:microwire_material", "S@a", P, "S@b", P, "S@c", P),
          item="High Contrast IR Wire Grid Polarizer", fam={"material": "Silicon (Si)", "thickness_mm": 0.7},
          groups={"a": {"width_mm": 12.5, "height_mm": 12.5, "label": "12.5 x 12.5mm"},
                  "b": {"width_mm": 25.0, "height_mm": 25.0, "label": "25 x 25mm"},
                  "c": {"width_mm": 50.0, "height_mm": 50.0, "label": "50 x 50mm"}}),
    Table(M, 188, r"^\s*NIR Glass Linear Polarizers\s*$", "NIR Glass Linear Polarizers", "2882", POL, "linear-glass",
          ("dia", "S@a", P, P, "S@b", P, P), item="NIR Glass Linear Polarizer", tiers=(1, 6),
          fam={"material": "Polymer film on B270", "thickness_mm": 2.0, "extinction_ratio": ">1000:1"},
          groups={"a": {"wavelength_range_nm": (750.0, 850.0), "coating": "Narrowband multi-layer (both sides)",
                        "label": "750-850nm"},
                  "b": {"wavelength_range_nm": (1000.0, 2000.0), "coating": "Uncoated", "label": "1000-2000nm"}}),
    Table(M, 188, r"^\s*Broadband Polarizers\s*$", "Broadband Polarizers", "3684", POL, "linear-glass",
          ("dia", "a:mount_thickness_mm", S, P), item="Broadband Polarizer",
          fam={"material": "Fused Silica", "wavelength_range_nm": (300.0, 2700.0), "thickness_mm": 2.50,
               "extinction_ratio": ">100:1 @ 300-400nm, >50,000:1 @ 450-550nm, >800:1 @ 700-1400nm, "
                                   ">1000:1 @ 1400-2650nm (typical)", "AOI_deg": "0 ±40"}),
    Table(M, 188, r"^\s*TECHSPEC® Thin Film Laser Line Polarizers\s*$", "TECHSPEC® Thin Film Laser Line Polarizers", "3511",
          POL, "thin-film", ("dwl", "S@a", P, P, "S@b", P, P), item="Thin Film Laser Line Polarizer", tiers=(1, 6),
          fam={"material": "Fused Silica", "thickness_mm": 6.00, "extinction_ratio": "10,000:1", "AOI_deg": 45},
          groups={"a": {"diameter_mm": 25.0}, "b": {"diameter_mm": 50.0}}),
    Table(M, 188, r"^\s*TECHSPEC® Ultrafast Thin Film Polarizers\s*$", "TECHSPEC® Ultrafast Thin Film Polarizers", "4051",
          POL, "thin-film", ("dwl", "S@a", P, "S@b", P), item="Ultrafast Thin Film Polarizer",
          fam={"material": "Fused Silica", "thickness_mm": 3.00, "extinction_ratio": "1000:1", "AOI_deg": 45},
          groups={"a": {"diameter_mm": 12.7}, "b": {"diameter_mm": 25.4}}),
    Table(M, 189, r"^\s*Wollaston Polarizers\s*$", "Wollaston Polarizers", "3331", POL, "wollaston",
          ("mat", "len", "wl", "a:separation_angle_deg", S, P), item="Wollaston Polarizer",
          fam={"diameter_mm": 25.4, "clear_aperture_mm": 10.0},
          post=_er_by_material({"Quartz": ">20,000:1", "a-BBO": ">200,000:1"})),
    Table(M, 189, r"^\s*Rochon Polarizers\s*$", "Rochon Polarizers", "3332", POL, "rochon",
          ("mat", "len", "wl", "a:separation_angle_deg", S, P), item="Rochon Polarizer",
          fam={"diameter_mm": 25.4, "clear_aperture_mm": 10.0},
          post=_er_by_material({"Quartz": ">20,000:1", "a-BBO": ">200,000:1", "MgF2": ">10,000:1"})),
    Table(M, 189, r"^\s*Glan-Type Polarizers\s*$", "Glan-Type Polarizers", "3686", POL, "glan",
          ("a:type", "wl", "mat", "len@a", "S@a", P, P, "len@b", "S@b", P, P, "len@c", "S@c", P, P),
          item="Polarizer", tiers=(1, 6), post=_glan_subtype,
          fam={"diameter_mm": 25.4, "extinction_ratio": "<5x10^-6"},
          groups={"a": {"clear_aperture_mm": 8.0}, "b": {"clear_aperture_mm": 10.0}, "c": {"clear_aperture_mm": 12.7}}),
    Table(M, 190, r"^\s*Circular Polarizing Film\s*$", "Circular Polarizing Film", "3624", POL, "circular",
          ("dims", "a:dimensional_tolerance_mm", "thk", "a:handedness", S, P, P), item="Circular Polarizing Film",
          tiers=(1, 6), window=(0, 125),
          fam={"material": "Polymer film CP42HE / CP42HER", "wavelength_range_nm": VIS}),
    Table(M, 190, r"^\s*Plastic \(PMMA\) Circular Polarizers\s*$", "Plastic (PMMA) Circular Polarizers", "3624", POL,
          "circular", ("dia", "a:dimensional_tolerance_mm", "thk", "a:handedness", S, P, P),
          item="Plastic (PMMA) Circular Polarizer", tiers=(1, 6), window=(125, 10_000),
          fam={"material": "Polymer film CP42HE / CP42HER on PMMA", "wavelength_range_nm": VIS}),
    # ------------------------------------------------------------------ waveplates, main p.190-195
    Table(M, 190, r"^\s*Polymer Retarder Film\s*$", "Polymer Retarder Film", "3646", WP, "polymer-film",
          ("ret", "a:transmission_%", "a:phase_shift_deg", "a:thickness_um", "a:haze_%",
           "S@a", P, "S@b", P, "S@c", P, "S@d", P, "S@e", P, "S@f", P, "S@g", P), item="Polymer Retarder Film",
          wp={"kind": "achromatic", "material": "modified polycarbonate film", "design_wavelength_nm": 588.0,
              "wavelength_range_nm": (400.0, 700.0)},
          groups={"a": {"width_mm": 25.0, "height_mm": 25.0}, "b": {"diameter_mm": 25.0},
                  "c": {"width_mm": 50.0, "height_mm": 50.0}, "d": {"diameter_mm": 50.0},
                  "e": {"width_mm": 100.0, "height_mm": 100.0}, "f": {"width_mm": 300.0, "height_mm": 300.0},
                  "g": {"width_mm": 500.0, "height_mm": 600.0}}),
    Table(M, 191, r"^\s*Polymer Waveplates \(Retarders\)\s*$", "Polymer Waveplates (Retarders)", "3581", WP, "polymer",
          ("dwl", "S@q", P, "S@h", P), item="Polymer Waveplate",
          fam={"diameter_mm": 25.0},
          wp={"kind": "zero-order", "material": "birefringent polymer between B270 windows",
              "retardation_tolerance": "±10nm @ DWL"},
          groups={"q": {"retardation": "lambda/4"}, "h": {"retardation": "lambda/2"}}),
    Table(M, 191, r"^\s*Ultra-Thin NIR Achromatic Polymer Retarders\s*$", "Ultra-Thin NIR Achromatic Polymer Retarders",
          "4537", WP, "polymer", ("dia", "wl", "a:coating", "thk", "ret", S, P, P),
          item="Ultra-Thin NIR Achromatic Polymer Retarder", tiers=(1, 11),
          wp={"kind": "achromatic", "material": "polymer stack", "retardation_tolerance": "±λ/100"}),
    Table(M, 192, r"^\s*Achromatic Waveplates \(Retarders\)\s+\*Thickness", "Achromatic Waveplates (Retarders)", "2421", WP,
          "achromatic", ("wl", "S@a4", "S@a2", P, "S@b4", "S@b2", P, "S@c4", "S@c2", P, "S@d4", "S@d2", P,
                         "S@e4", "S@e2", P), item="Achromatic Waveplate",
          wp={"kind": "achromatic", "material": "crystal quartz and MgF2", "mounted": True,
              "retardation_tolerance": "λ/100", "wavefront_distortion": "λ/4 @ 632.8nm"},
          star={"**": {"clear_aperture_mm": 27.0}},
          groups={**{f"a{r}": {"diameter_mm": 12.7, "clear_aperture_mm": 8.0} for r in "42"},
                  **{f"b{r}": {"diameter_mm": 25.4, "clear_aperture_mm": 11.5} for r in "42"},
                  **{f"c{r}": {"diameter_mm": 25.4, "clear_aperture_mm": 20.0} for r in "42"},
                  **{f"d{r}": {"diameter_mm": 30.0, "clear_aperture_mm": 23.0} for r in "42"},
                  **{f"e{r}": {"diameter_mm": 50.8, "clear_aperture_mm": 34.0} for r in "42"}}),
    Table(M, 192, r"^\s*Precision Achromatic Waveplates \(Retarders\) Family ID 2894\s*$",
          "Precision Achromatic Waveplates (Retarders)", "2894", WP, "polymer", ("wl", "S@q", P, "S@h", P),
          item="Precision Achromatic Waveplate", window=(0, 125),
          fam={"diameter_mm": 25.4, "clear_aperture_mm": 10.16},
          wp={"kind": "achromatic", "material": "birefringent polymer stack between N-BK7 windows", "mounted": True,
              "retardation_tolerance": "≤λ/100 over operating range"},
          groups={"q": {"retardation": "lambda/4"}, "h": {"retardation": "lambda/2"}}),
    Table(M, 192, r"^\s*Precision Zero Order Waveplates \(Retarders\) Family ID 2893\s*$",
          "Precision Zero Order Waveplates (Retarders)", "2893", WP, "polymer", ("dwl", "S@q", P, "S@h", P),
          item="Precision Zero Order Waveplate", window=(125, 10_000),
          fam={"diameter_mm": 25.4, "clear_aperture_mm": 10.16},
          wp={"kind": "zero-order", "material": "birefringent polymer stack between N-BK7 windows", "mounted": True,
              "retardation_tolerance": "≤λ/350 at operating wavelength"},
          groups={"q": {"retardation": "lambda/4"}, "h": {"retardation": "lambda/2"}}),
    Table(M, 193, r"^\s*Multiple Order Waveplates\s*$", "Quartz Waveplates (Retarders): Multiple Order", "1911", WP,
          "quartz", ("dwl", "S@a4", "S@a2", P, "S@b4", "S@b2", P, "S@c4", "S@c2", P), item="Multiple Order Quartz Waveplate",
          wp={"kind": "multiple-order", "material": "crystalline quartz", "mounted": True,
              "retardation_tolerance": "±λ/200 (typical)", "wavefront_distortion": "λ/10"},
          groups={**{f"a{r}": {"diameter_mm": 12.7, "clear_aperture_mm": 8.0} for r in "42"},
                  **{f"b{r}": {"diameter_mm": 25.4, "clear_aperture_mm": 15.0} for r in "42"},
                  **{f"c{r}": {"diameter_mm": 30.0, "clear_aperture_mm": 23.0} for r in "42"}}),
    Table(M, 193, r"^\s*Zero Order Waveplates\s+Clear Aperture", "Quartz Waveplates (Retarders): Zero Order", "1911", WP,
          "quartz", ("dwl", "S@a4", "S@a2", P, "S@b4", "S@b2", P, "S@c4", "S@c2", P, "S@d4", "S@d2", P,
                     "S@e4", "S@e2", P), item="Zero Order Quartz Waveplate",
          wp={"kind": "zero-order", "material": "crystalline quartz", "mounted": True,
              "retardation_tolerance": "±λ/200 (typical)", "wavefront_distortion": "λ/10"},
          star={"*": {"clear_aperture_mm": 35.0}},
          groups={**{f"a{r}": {"diameter_mm": 12.7, "clear_aperture_mm": 8.0} for r in "42"},
                  **{f"b{r}": {"diameter_mm": 25.4, "clear_aperture_mm": 15.0} for r in "42"},
                  **{f"c{r}": {"diameter_mm": 30.0, "clear_aperture_mm": 23.0} for r in "42"},
                  **{f"d{r}": {"diameter_mm": 50.8, "clear_aperture_mm": 34.0} for r in "42"},
                  **{f"e{r}": {"diameter_mm": 76.2, "clear_aperture_mm": 46.0} for r in "42"}}),
    Table(M, 193, r"^\s*Half Waveplates for Quantum Computing\s*$", "Half Waveplates for Quantum Computing", "4554", WP,
          "quartz", ("dwl", "dia", "ca", "a:mount_thickness_mm", "tolcoat", "a:order", S, P),
          item="Half Waveplate for Quantum Computing", post=_quantum_order,
          wp={"material": "crystalline quartz", "mounted": True, "retardation": "lambda/2",
              "wavefront_distortion": "λ/10 @ 632.8nm"}),
    Table(M, 194, r"^\s*High Energy Quartz Waveplates\s*$", "High Energy Quartz Waveplates", "3875", WP, "quartz",
          ("dwl", "dia", "ca", "a:mount_thickness_mm", "tol", "a:AR_coating_per_surface", "S@q", "S@h", P),
          item="High Energy Quartz Waveplate",
          wp={"kind": "multiple-order", "material": "crystalline quartz (optically bonded on UV fused silica)",
              "mounted": True, "wavefront_distortion": "<λ/10 @ 632.8nm"},
          groups={"q": {"retardation": "lambda/4"}, "h": {"retardation": "lambda/2"}}),
    Table(M, 194, r"^\s*Precision Waveplates for Laser Processing\s*$", "Precision Waveplates for Laser Processing", "4533",
          WP, "quartz", ("dwl", "dia", "ca", "a:damage_threshold", "a:transmitted_wavefront", S, P),
          item="Precision Waveplate for Laser Processing", window=(46, 10_000),
          wp={"kind": "air-spaced", "material": "crystal quartz", "mounted": True, "retardation": "lambda/2",
              "retardation_tolerance": "<λ/500 @ 20C"}),
    Table(M, 194, r"^\s*Dual-Wavelength Quartz Waveplates\s*$", "Dual-Wavelength Quartz Waveplates", "4354", WP, "quartz",
          ("a:wl", "a:ret", "tol", S, P), skip="dual-wavelength waveplate (different retardance at each wavelength)"),
    Table(M, 195, r"^\s*Mid-Wave Infrared \(MWIR\) Waveplates\s*$", "Mid-Wave Infrared (MWIR) Waveplates", "3401", WP,
          "mwir", ("dwl", "ret", "tol", "a:transmitted_wavefront", "a:mount_thickness_mm", "mat", S, P),
          item="MWIR Waveplate", fam={"diameter_mm": 25.40, "clear_aperture_mm": 10.0},
          wp={"kind": "zero-order", "mounted": True}),
    Table(M, 195, r"^\s*Meadowlark Optics Liquid Crystal Variable Retarders\s*$",
          "Meadowlark Optics Liquid Crystal Variable Retarders", "4567", WP, "lc-variable",
          ("a:wl", "a:dia", "a:x", S, P), skip="liquid crystal variable retarder (no fixed λ/2 or λ/4 retardance)"),
    Table("laser", 126, r"^\s*Retardance\s+Coating\s+DWL", "DUV Vacuum-Compatible Waveplates", "4522", WP, "quartz",
          ("ret", "a:coating", "dwl", "a:coating_specification", S, P), item="DUV Vacuum-Compatible Waveplate",
          bare_prices=True, fam={"diameter_mm": 12.70, "clear_aperture_mm": 7.0},
          wp={"kind": "air-spaced", "material": "crystal quartz", "mounted": True, "retardation_tolerance": "±λ/100 @ 20C",
              "wavefront_distortion": "λ/10 @ 632.8nm"}),
    # ------------------------------------------------------------------ beamsplitters, main p.197-206
    Table(M, 197, r"TECHSPEC® 30/70 and 70/30 Broadband Non-Polarizing Cube Beamsplitters",
          "TECHSPEC® 30/70 and 70/30 Broadband Non-Polarizing Cube Beamsplitters", "2239", BS, "cube-nonpolarizing",
          ("dims", "S@a", P, P, "S@b", P, P, "S@c", P, P, "S@d", P, P), item="Broadband Non-Polarizing Cube Beamsplitter",
          tiers=(1, 6), fam={**CUBE, "material": "N-BK7", "|Ts-Tp|_%": "<6"},
          groups={"a": {"wavelength_range_nm": (430.0, 670.0), "split_ratio_R:T": "30:70"},
                  "b": {"wavelength_range_nm": (720.0, 1080.0), "split_ratio_R:T": "30:70"},
                  "c": {"wavelength_range_nm": (430.0, 670.0), "split_ratio_R:T": "70:30"},
                  "d": {"wavelength_range_nm": (720.0, 1080.0), "split_ratio_R:T": "70:30"}}),
    Table(M, 197, r"TECHSPEC® 50/50 Broadband Non-Polarizing Cube Beamsplitters",
          "TECHSPEC® 50/50 Broadband Non-Polarizing Cube Beamsplitters", "2239", BS, "cube-nonpolarizing",
          ("dims", "S@a", P, P, "S@b", P, P, "S@c", P, P, "S@d", P, P), item="Broadband Non-Polarizing Cube Beamsplitter",
          tiers=(1, 6), fam={**CUBE, "material": "N-BK7", "|Ts-Tp|_%": "<6", "split_ratio_R:T": "50:50"},
          groups={"a": {"wavelength_range_nm": (400.0, 640.0), "label": "VIS-EXT"},
                  "b": {"wavelength_range_nm": (430.0, 670.0), "label": "Visible"},
                  "c": {"wavelength_range_nm": (720.0, 1080.0), "label": "NIR"},
                  "d": {"wavelength_range_nm": (1100.0, 1620.0), "label": "Telecom"}}),
    Table(M, 198, r"^\s*TECHSPEC® Laser Line Non-Polarizing Cube Beamsplitters\s*$",
          "TECHSPEC® Laser Line Non-Polarizing Cube Beamsplitters", "3803", BS, "cube-nonpolarizing",
          ("dims", "S@a", "S@b", "S@c", P, P), item="Laser Line Non-Polarizing Cube Beamsplitter", tiers=(1, 6),
          fam={**CUBE, "material": "N-BK7", "split_ratio_R:T": "50:50", "transmission_%": "45 ±5 @ DWL",
               "|Ts-Tp|_%": "<3 @ DWL"},
          groups={"a": {"center_wavelength_nm": 532.0}, "b": {"center_wavelength_nm": 632.8},
                  "c": {"center_wavelength_nm": 1064.0}}),
    Table(M, 198, r"^\s*TECHSPEC® Laser Line Polarizing Cube Beamsplitters\s{2,}532nm",
          "TECHSPEC® Laser Line Polarizing Cube Beamsplitters", "2295", BS, "cube-polarizing",
          ("dims", "S@a", "S@b", "S@c", "S@d", "S@e", P, P), item="Laser Line Polarizing Cube Beamsplitter",
          tiers=(1, 6),
          fam={**CUBE, "material": "N-BK7", "extinction_ratio": "Tp/Ts >1000:1 @ DWL",
               "transmission_%": "Tp >95% @ DWL", "reflection_%": "Rs >99.5% @ DWL"},
          groups={k: {"center_wavelength_nm": w} for k, w in
                  zip("abcde", (532.0, 632.8, 780.0, 850.0, 1064.0))}),
    Table(M, 199, r"^\s*TECHSPEC® Cube Beamsplitters\s{2,}\*Call", "TECHSPEC® Cube Beamsplitters", "2037", BS, "cube",
          ("dims", "a:coating", "S@a", "S@b", "S@c", P, P), item="Cube Beamsplitter", tiers=(1, 6),
          post=_vis_nir_coating, fam={**CUBE, "material": "N-BK7", "split_ratio_tolerance": "±5%"},
          groups={"a": {"split_ratio_R:T": "30:70"}, "b": {"split_ratio_R:T": "50:50"}, "c": {"split_ratio_R:T": "70:30"}}),
    Table(M, 199, r"^\s*Laser Line High Energy Polarizing Cube Beamsplitters\s*$",
          "Laser Line High Energy Polarizing Cube Beamsplitters", "3631", BS, "cube-polarizing",
          ("dims", "dwl", S, P, P), item="Laser Line High Energy Polarizing Cube Beamsplitter", tiers=(1, 11),
          fam={**CUBE, "material": "Fused Silica", "extinction_ratio": "Tp/Ts >1000:1 @ DWL"}),
    Table(M, 200, r"TECHSPEC® In-Line Illumination Cube Beamsplitters\s*$", "TECHSPEC® In-Line Illumination Cube Beamsplitters",
          "4265", BS, "cube", ("a:type", "dims", "wl", "ratio", "a:surface_quality", "a:surface_flatness",
                               "a:beam_deviation_arcmin", S, P), item="In-Line Illumination Cube Beamsplitter",
          post=_inline_type, fam={"material": "N-BK7"}),
    Table(M, 200, r"^\s*Wire Grid Polarizing Cube Beamsplitters\s*$", "Wire Grid Polarizing Cube Beamsplitters",
          "3687", BS, "cube-polarizing", ("dims", S, P, P), item="Wire Grid Polarizing Cube Beamsplitter", tiers=(1, 6),
          window=(80, 10_000),
          fam={**CUBE, "material": "N-BK7", "wavelength_range_nm": VIS,
               "extinction_ratio": "up to 6,000:1 (600-700nm, ±5° cone)"}),
    Table(M, 200, r"^\s*Polarizing Cube Beamsplitters for Quantum Computing\s*$",
          "Polarizing Cube Beamsplitters for Quantum Computing", "4615", BS, "cube-polarizing", ("dwl", "wl", S, P),
          item="Polarizing Cube Beamsplitter for Quantum Computing",
          fam={"width_mm": 12.7, "height_mm": 12.7, "length_mm": 12.7, "material": "Fused Silica",
               "extinction_ratio": ">1000:1", "reflection_%": "Rs >99.5", "transmission_%": "Tp >96"}),
    Table(M, 202, r"^\s*TECHSPEC® Visible \(400 - 700nm\) Plate Beamsplitters\s*$",
          "TECHSPEC® Visible (400 - 700nm) Plate Beamsplitters", "2185", BS, "plate", ("dims",),
          item="Visible Plate Beamsplitter", tiers=(1, 6), seq_groups=("t3", "t1"),
          fam={"material": "N-BK7", "wavelength_range_nm": VIS, "split_ratio_R:T": "50:50", "AOI_deg": 45},
          groups={"t3": {"thickness_mm": 3.0}, "t1": {"thickness_mm": 1.0}}),
    Table(M, 202, r"^\s*TECHSPEC® NIR \(700 - 1100nm\) Plate Beamsplitters\s*$",
          "TECHSPEC® NIR (700 - 1100nm) Plate Beamsplitters", "2185", BS, "plate", ("dims", "thk"),
          item="NIR Plate Beamsplitter", tiers=(1, 6), seq_groups=("t",),
          fam={"material": "N-BK7", "wavelength_range_nm": (700.0, 1100.0), "split_ratio_R:T": "50:50", "AOI_deg": 45},
          groups={"t": {}}),
    Table(M, 202, r"^\s*TECHSPEC® UV Plate Beamsplitters\s*$", "TECHSPEC® UV Plate Beamsplitters", "2752", BS, "plate",
          ("dims", "thk", "S@a", "S@b", "S@c", P, P), item="UV Plate Beamsplitter", tiers=(1, 6),
          fam={"material": "Fused Silica", "wavelength_range_nm": (250.0, 450.0), "AOI_deg": 45},
          groups={"a": {"split_ratio_R:T": "30:70"}, "b": {"split_ratio_R:T": "50:50"}, "c": {"split_ratio_R:T": "70:30"}}),
    Table(M, 203, r"^\s*Plate Beamsplitters\s*$", "Plate Beamsplitters", "2035", BS, "plate",
          ("dims", "thk", "a:comments", "S@a", "S@b", "S@c", "S@d", "S@e", "S@f", P, P), item="Plate Beamsplitter",
          tiers=(1, 10), post=_plate_ar,
          fam={"material": "Float Glass", "AOI_deg": 45, "split_ratio_tolerance": "±5% @ 550nm"},
          groups={k: {"split_ratio_R:T": r} for k, r in
                  zip("abcdef", ("25:75", "30:70", "40:60", "50:50", "70:30", "75:25"))}),
    Table(M, 204, r"^\s*TECHSPEC® Elliptical Plate Beamsplitters\s*$", "TECHSPEC® Elliptical Plate Beamsplitters", "2341",
          BS, "plate-elliptical", ("width", "height", "thk", "a:surface_flatness", "S@v", P, P, "S@n", P, P),
          item="Elliptical Plate Beamsplitter", tiers=(1, 6),
          fam={"outline": "elliptical (width = minor axis, height = major axis)", "material": "N-BK7", "split_ratio_R:T": "50:50", "AOI_deg": 45},
          groups={"v": {"wavelength_range_nm": VIS, "label": "VIS"},
                  "n": {"wavelength_range_nm": (700.0, 1100.0), "label": "NIR"}}),
    Table(M, 204, r"^\s*TECHSPEC® Lateral Displacement Beamsplitters\s*$", "TECHSPEC® Lateral Displacement Beamsplitters",
          "2339", BS, "lateral-displacement", ("dims", "a:beam_separation", "S@v", P, "S@n", P, "S@p", P),
          item="Lateral Displacement Beamsplitter", fam={"material": "N-BK7"},
          groups={"v": {"wavelength_range_nm": (430.0, 670.0), "label": "Non-Polarizing VIS",
                        "subtype": "lateral-displacement-nonpolarizing", "transmission_%": "45 ±5 (S and P)"},
                  "n": {"wavelength_range_nm": (720.0, 1080.0), "label": "Non-Polarizing NIR",
                        "subtype": "lateral-displacement-nonpolarizing", "transmission_%": "45 ±5 (S and P)"},
                  "p": {"center_wavelength_nm": 632.8, "label": "Polarizing 632.8nm",
                        "subtype": "lateral-displacement-polarizing", "extinction_ratio": ">1000:1"}}),
    Table(M, 204, r"^\s*TECHSPEC® C-Mounted Plate Beamsplitters\s*$", "TECHSPEC® C-Mounted Plate Beamsplitters", "2084", BS,
          "plate-mounted", ("wl", "a:housing_dimensions_mm", "a:beamsplitter_included", S, P, P, P),
          item="C-Mounted Plate Beamsplitter", tiers=(1, 5, 10), post=_cmount_ratio, fam={"AOI_deg": 45}),
    Table(M, 205, r"^\s*Broadband Polarizing Plate Beamsplitters\s*$", "Broadband Polarizing Plate Beamsplitters", "2781",
          BS, "plate-polarizing", ("dims", "a:clear_aperture_mm", S, P, P), item="Broadband Polarizing Plate Beamsplitter",
          tiers=(1, 11), fam={"material": "Corning Eagle XG (wire grid)", "wavelength_range_nm": (420.0, 670.0),
                              "thickness_mm": 0.7, "AOI_deg": "45 ±15"}),
    Table(M, 205, r"^\s*TECHSPEC® Laser Line Polarizing Plate Beamsplitters\s*$",
          "TECHSPEC® Laser Line Polarizing Plate Beamsplitters", "4289", BS, "plate-polarizing", ("dwl", "dia", S, P, P),
          item="Laser Line Polarizing Plate Beamsplitter", tiers=(1, 6),
          fam={"material": "Fused Silica", "thickness_mm": 6.00, "extinction_ratio": "10,000:1", "AOI_deg": "45 ±2"}),
    Table(M, 205, r"^\s*Ultrafast Beamsplitters\s+www", "TECHSPEC® Ultrafast Beamsplitters", "4050", BS, "plate",
          ("wl", "ratio", "S@a", P, "S@b", P), item="Ultrafast Beamsplitter",
          fam={"material": "Fused Silica", "thickness_mm": 3.00, "AOI_deg": 45},
          star={"*": {"thickness_mm": 6.35}},
          groups={"a": {"diameter_mm": 12.7}, "b": {"diameter_mm": 25.4}}),
    Table(M, 206, r"^\s*Nd:YAG Harmonic Separators\s+www", "TECHSPEC® Nd:YAG Harmonic Separators", "3873", BS,
          "dichroic-plate", ("a:reflected_DWL_nm", "a:transmitted_DWL_nm", "aoi", "a:R_abs", "a:T_abs",
                             "S@a6", "S@a3", P, "S@b6", "S@b3", P), item="Nd:YAG Harmonic Separator", post=_harmonic_label,
          fam={"material": "Fused Silica"},
          groups={"a6": {"diameter_mm": 12.7, "thickness_mm": 6.35}, "a3": {"diameter_mm": 12.7, "thickness_mm": 3.18},
                  "b6": {"diameter_mm": 25.4, "thickness_mm": 6.35}, "b3": {"diameter_mm": 25.4, "thickness_mm": 3.18}}),
    Table(M, 206, r"^\s*TECHSPEC® Ultrafast Harmonic Separators\s*$", "TECHSPEC® Ultrafast Harmonic Separators", "3962", BS,
          "dichroic-plate", ("a:reflected_wavelength_nm", "a:transmitted_wavelength_nm", "dia", "thk", "aoi", "x", "x", S, P),
          item="Ultrafast Harmonic Separator", window=(40, 10_000), post=_harmonic_label, fam={"material": "Fused Silica"}),
]

# Tables seen but not imported because their rows are missing from the text layer
# (vector outlines): main p.187 Infrared (IR) Wire Grid Polarizers, p.191 Glass Circular
# Polarizers (CP42HE), p.197 Broadband Polarizing Cube Beamsplitters, p.201 Polka-Dot and
# Pellicle Beamsplitters, p.203 λ/10 Plate Beamsplitters.


# ====================================================================== text layer

@lru_cache(maxsize=None)
def page_lines(catalog: str, page: int) -> tuple[str, ...]:
    txt = CACHE_DIR / "txt" / TXT_NAMES[catalog]
    if txt.exists():
        pages = txt.read_text().split("\f")
        return tuple(pages[page - 1].splitlines())
    pdf = CACHE_DIR / CATALOGS[catalog].filename
    if not pdf.exists() or not shutil.which("pdftotext"):
        raise Skip(f"catalog text not available ({txt.name} / {pdf.name})")
    out = subprocess.run(["pdftotext", "-layout", "-f", str(page), "-l", str(page), str(pdf), "-"],
                         capture_output=True, text=True, check=True).stdout
    return tuple(out.split("\f")[0].splitlines())


def norm(s: str) -> str:
    for d in DASHES:
        s = s.replace(d, "–" if d in "\u2013\u2014" else "-")
    return s.replace("\u00a0", " ")


def split_cells(line: str) -> list[str]:
    """Cells of one layout line: runs separated by 2+ spaces; runs that contain stock numbers
    or prices are split into single tokens; 'N' (new product) markers are dropped."""
    out = []
    for cell in re.split(r"\s{2,}", norm(line).strip()):
        if not cell:
            continue
        toks = cell.split()
        if any(STOCK_RE.fullmatch(t) or PRICE_RE.match(t) for t in toks):
            out.extend(t for t in toks if t != "N")
            continue
        out.append(re.sub(r"^N\s+(?=\d)", "", cell))
    return out


def table_rows(t: Table) -> list[tuple[int, list[str]]]:
    """(line number, cells) of the table's rows: lines with a stock number between the
    table's title line and the next family/table title or the page footer."""
    lines = [norm(x) for x in page_lines(t.catalog, t.page)]
    c0, c1 = t.window
    win = [x[c0:c1] for x in lines]
    starts = [i for i, x in enumerate(win) if re.search(t.anchor, x)]
    if not starts:
        raise Skip(f"table title not found on {t.catalog} p.{t.page}")
    start = starts[-1]
    others = [(re.compile(o.anchor), o.window) for o in TABLES
              if o is not t and (o.catalog, o.page) == (t.catalog, t.page)]
    rows = []
    for i in range(start + 1, len(lines)):
        full = lines[i]
        if ((re.search(r"edmundoptics\.com/\d", win[i]) and not STOCK_RE.search(win[i])) or "Shop www.edmundoptics" in full
                or "Edmund Optics® |" in full or any(o.search(full[w0:w1]) for o, (w0, w1) in others)):
            break
        if STOCK_RE.search(win[i]):
            rows.append((i + 1, split_cells(win[i])))
    return rows


# ====================================================================== cell parsing

def fnum(s: str) -> float:
    m = re.fullmatch(r"[>~<]?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:mm)?", s.strip())
    if not m:
        raise Skip(f"unparsed number {s!r}")
    return float(m.group(1).replace(",", ""))


def lead_num(s: str) -> float:
    m = re.match(r"\s*(\d+(?:\.\d+)?)", s)
    if not m:
        raise Skip(f"unparsed number {s!r}")
    return float(m.group(1))


def parse_dims(s: str) -> dict:
    t = s.replace("mm", "").strip().rstrip("*")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:Dia\.?)?", t, re.I)
    if m:
        return {"diameter_mm": float(m.group(1))}
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)(?:\s*[x×]\s*(\d+(?:\.\d+)?))?", t)
    if m:
        d = {"width_mm": float(m.group(1)), "height_mm": float(m.group(2))}
        if m.group(3):
            d["length_mm"] = float(m.group(3))
        return d
    raise Skip(f"unparsed dimensions {s!r}")


def parse_wl(s: str) -> tuple[float, float]:
    t = s.replace("nm", "").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", t)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)", t)
    if m:
        return float(m.group(1)), float(m.group(1))
    raise Skip(f"unparsed wavelength {s!r}")


def parse_ret(s: str) -> str | None:
    return {"λ/2": "lambda/2", "λ/4": "lambda/4"}.get(s.strip())


def price_of(s: str, bare: bool) -> float | None:
    m = PRICE_RE.match(s) or (BARE_PRICE_RE.match(s) if bare else None)
    return float(m.group(1).replace(",", "")) if m else None


def apply_cell(v: dict, name: str, cell: str) -> None:
    a = v["attrs"]
    if name == "x":
        return
    if name.startswith("a:"):
        a[name[2:]] = cell
    elif name == "dims":
        v.update(parse_dims(cell))
        v["size_text"] = cell
    elif name == "side":
        a_ = fnum(cell)
        v.update(width_mm=a_, height_mm=a_)
    elif name in ("dia", "thk", "ca", "len", "width", "height"):
        key = {"dia": "diameter_mm", "thk": "thickness_mm", "ca": "clear_aperture_mm", "len": "length_mm",
               "width": "width_mm", "height": "height_mm"}[name]
        if name == "ca" and not re.fullmatch(r"[>]?\s*\d+(?:\.\d+)?", cell):
            a["clear_aperture"] = cell
            return
        if name == "ca" and cell.startswith(">"):
            a["clear_aperture"] = cell
        v[key] = lead_num(cell) if name == "thk" else fnum(cell)
        if name == "dia":
            v["size_text"] = f"{v[key]:g}mm Dia."
    elif name == "wl":
        v["wavelength_range_nm"] = parse_wl(cell)
    elif name == "dwl":
        lo, hi = parse_wl(cell)
        if lo == hi:
            v["center_wavelength_nm"] = lo
        else:
            v["wavelength_range_nm"] = (lo, hi)
    elif name == "wlum":
        m = re.match(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*μm", cell.replace("µ", "μ"))
        if not m:
            raise Skip(f"unparsed wavelength {cell!r}")
        v["wavelength_range_nm"] = (float(m.group(1)) * 1000, float(m.group(2)) * 1000)
    elif name == "ratio":
        m = re.fullmatch(r"(\d+)/(\d+)", cell)
        if not m:
            raise Skip(f"unparsed split ratio {cell!r}")
        a["split_ratio_R:T"] = f"{m.group(1)}:{m.group(2)}"
    elif name == "aoi":
        a["AOI_deg"] = fnum(cell)
    elif name == "mat":
        v["material"] = {"a-BB0": "a-BBO", "MgF": "MgF2"}.get(cell, cell)
    elif name == "ret":
        v["retardation_text"] = cell
        v["retardation"] = parse_ret(cell)
    elif name == "tol":
        v["retardation_tolerance"] = cell
    elif name == "tolcoat":
        m = re.fullmatch(r"(λ/\d+ @ \d+C)\s+(R<.*)", cell)
        if not m:
            raise Skip(f"unparsed tolerance/coating cell {cell!r}")
        v["retardation_tolerance"], v["coating_text"] = m.group(1), m.group(2)
    else:  # pragma: no cover - declaration error
        raise ValueError(f"unknown column {name}")


@dataclass
class Listing:
    table: Table
    stock: str
    star: str
    line: int
    values: dict
    prices: list[float]
    error: str | None = None


def row_listings(t: Table, line: int, cells: list[str]) -> list[Listing]:
    stocks = [(m.group(1), m.group(2)) for c in cells for m in [STOCK_RE.fullmatch(c)] if m]
    if any(re.search(r"\bKit\b", c) for c in cells):
        return [Listing(t, s, st, line, {}, [], "kit (set of several parts)") for s, st in stocks]
    if t.skip:
        return [Listing(t, s, st, line, {}, [], t.skip) for s, st in stocks]
    if len({s for s, _ in stocks}) != len(stocks):
        return [Listing(t, s, st, line, {}, [], "stock number repeated within one table row") for s, st in stocks]
    if t.seq_groups:
        return seq_listings(t, line, cells, stocks)
    cols = list(t.cols)
    n = len(cells)
    if n > len(cols) and cols[-1] == P and price_of(cells[len(cols) - 1], t.bare_prices) is not None:
        cells = cells[:len(cols)]  # trailing junk (graph axis labels next to the table)
    elif len(cols) - t.optional_tail <= n < len(cols):
        cols = cols[:n]
    if len(cells) != len(cols):
        return [Listing(t, s, st, line, {}, [], f"row cells do not match table layout ({len(cells)} vs {len(t.cols)})")
                for s, st in stocks]
    common = {"attrs": {}}
    per_group: dict[str, dict] = {}
    out: list[Listing] = []
    pending: list[tuple[str, str, str]] = []  # (group, stock, star) awaiting prices
    block: list[str] = []
    errors = []

    def flush():
        for g, s, st in pending:
            out.append(Listing(t, s, st, line, {"group": g}, [p for p in (price_of(b, t.bare_prices) for b in block)
                                                              if p is not None] if all(
                price_of(b, t.bare_prices) is not None for b in block) else []))
        pending.clear()
        block.clear()

    for name, cell in zip(cols, cells):
        base, _, grp = name.partition("@")
        if base == "S":
            if block:
                flush()
            m = STOCK_RE.fullmatch(cell)
            if m:
                pending.append((grp, m.group(1), m.group(2)))
            elif cell not in PLACEHOLDER:
                errors.append(f"unexpected cell {cell!r} in stock column")
        elif base == "P":
            block.append(cell)
        else:
            if block:
                flush()
            target = common if not grp else per_group.setdefault(grp, {"attrs": {}})
            if grp and cell in PLACEHOLDER:
                continue
            try:
                apply_cell(target, base, cell)
            except Skip as e:
                errors.append(str(e))
    flush()
    for li in out:
        g = li.values["group"]
        v = {**common, "attrs": dict(common["attrs"])}
        gv = per_group.get(g, {"attrs": {}})
        v.update({k: x for k, x in gv.items() if k != "attrs"})
        v["attrs"].update(gv["attrs"])
        v["group"] = g
        li.values = v
        if errors:
            li.error = errors[0]
    return out


def seq_listings(t: Table, line: int, cells: list[str], stocks) -> list[Listing]:
    """Free sequence rows: leading data cells, then stock numbers each optionally followed by
    its prices; priced stock numbers map to ``seq_groups`` in order."""
    nlead = len(t.cols)
    v = {"attrs": {}}
    errors = []
    for name, cell in zip(t.cols, cells[:nlead]):
        try:
            apply_cell(v, name, cell)
        except Skip as e:
            errors.append(str(e))
    seq: list[tuple[str, str, list[float]]] = []
    for c in cells[nlead:]:
        m = STOCK_RE.fullmatch(c)
        if m:
            seq.append((m.group(1), m.group(2), []))
        elif (p := price_of(c, t.bare_prices)) is not None and seq:
            seq[-1][2].append(p)
    priced = [x for x in seq if x[2]]
    out = []
    if len(priced) != len(t.seq_groups):
        errors.append(f"{len(priced)} priced stock numbers, layout declares {len(t.seq_groups)}")
    gi = 0
    for s, st, prices in seq:
        if not prices:
            out.append(Listing(t, s, st, line, {}, [], "no printed price (other R/T ratios: 'prices may vary')"))
            continue
        g = t.seq_groups[gi] if gi < len(t.seq_groups) else None
        gi += 1
        out.append(Listing(t, s, st, line, {**v, "attrs": dict(v["attrs"]), "group": g}, prices,
                           errors[0] if errors else None))
    return out


# ====================================================================== part building

SPEC_FIELDS = ("subtype", "diameter_mm", "width_mm", "height_mm", "length_mm", "thickness_mm", "clear_aperture_mm",
               "material", "wavelength_range_nm", "center_wavelength_nm")
ATTR_ALIASES = {"extinction_ratio", "split_ratio_R:T", "AOI_deg"}


def merged_values(li: Listing) -> dict:
    """Family facts < group facts < row values < footnote ('*') overrides."""
    t = li.table
    v: dict = {"attrs": {}}
    layers = [t.fam, t.groups.get(li.values.get("group"), {}), li.values, t.star.get(li.star, {}) if li.star else {}]
    for layer in layers:
        for k, x in layer.items():
            if k == "attrs":
                v["attrs"].update(x)
            elif k in SPEC_FIELDS or k in ("size_text", "group", "label", "coating", "cube", "retardation",
                                           "retardation_text", "retardation_tolerance", "coating_text", "wp_kind", "item"):
                v[k] = x
            else:
                v["attrs"][k] = x
    if t.post:
        t.post(v)
    if v.pop("cube", False):
        side = v.pop("diameter_mm", None)
        if side:
            v.update(width_mm=side, height_mm=side, length_mm=side)
    return v


def size_text(v: dict) -> str:
    if v.get("diameter_mm"):
        return f"{v['diameter_mm']:g}mm Dia."
    dims = [v.get(k) for k in ("width_mm", "height_mm", "length_mm") if v.get(k)]
    return " x ".join(f"{d:g}" for d in dims) + "mm" if dims else ""


def wl_text(v: dict) -> str:
    if v.get("wavelength_range_nm"):
        lo, hi = v["wavelength_range_nm"]
        return f"{lo:g}nm" if lo == hi else f"{lo:g}-{hi:g}nm"
    if v.get("center_wavelength_nm"):
        return f"{v['center_wavelength_nm']:g}nm"
    return ""


def make_part(li: Listing) -> Part:
    if li.error:
        raise Skip(li.error)
    t = li.table
    if not li.prices:
        raise Skip("no printed price")
    if len(li.prices) > len(t.tiers):
        raise Skip("more price cells than declared quantity tiers")
    v = merged_values(li)
    cat: CatalogInfo = CATALOGS[t.catalog]
    url = family_url(t.web)
    tiers = [PriceTier(min_quantity=q, unit_price=p) for q, p in zip(t.tiers, li.prices)]
    offer = Offer(vendor=VENDOR, sku=li.stock, url=url, currency="USD", unit_price=li.prices[0],
                  tiers=tiers if len(tiers) > 1 else [], buyable=True, in_stock=None, retrieved_at=cat.created)
    note = f"Edmund Optics 2026 catalog {cat.name} p.{t.page}; {t.name}"
    sources = [Source(kind="catalog-pdf", url=url, retrieved_at=cat.created, note=note)]
    checks = {"price_source": "catalogue", "text_layer_line": li.line}
    attrs = {k: x for k, x in v["attrs"].items() if x is not None}
    label = v.get("label")
    category = t.category
    coating = None
    if v.get("coating") or v.get("coating_text"):
        txt = v.get("coating") or v.get("coating_text")
        coating = Coating(kind="uncoated" if txt == "Uncoated" else "AR", text=txt)
    if category == WP:
        wp = dict(t.wp or {})
        ret = v.get("retardation") or wp.pop("retardation", None)
        wp.pop("retardation", None)
        if v.get("retardation_text") and not v.get("retardation"):
            raise Skip(f"retardance {v['retardation_text']} is not λ/2 or λ/4")
        if v.get("group") and v["group"][-1:] in ("4", "2") and t.groups.get(v["group"]) is not None and not ret:
            ret = {"4": "lambda/4", "2": "lambda/2"}[v["group"][-1]]
        if ret not in ("lambda/2", "lambda/4"):
            raise Skip("retardance not stated as λ/2 or λ/4")
        if not v.get("diameter_mm"):
            raise Skip("rectangular waveplate (WaveplateSpec has no width/height)")
        rng = v.get("wavelength_range_nm") or wp.pop("wavelength_range_nm", None)
        wp.pop("wavelength_range_nm", None)
        dwl = v.get("center_wavelength_nm") or wp.pop("design_wavelength_nm", None)
        wp.pop("design_wavelength_nm", None)
        if rng and rng[0] == rng[1]:
            dwl, rng = rng[0], None
        if dwl is None and rng:
            dwl = round((rng[0] + rng[1]) / 2, 1)
            checks["design_wavelength_nm"] = "midpoint of the stated wavelength range (no single DWL printed)"
        if dwl is None:
            raise Skip("no design wavelength or range stated")
        kind = v.get("wp_kind") or wp.pop("kind", "zero-order")
        wp.pop("kind", None)
        if kind == "achromatic" and not rng:
            raise Skip("achromatic waveplate without stated wavelength range")
        if v.get("retardation_tolerance"):
            wp["retardation_tolerance"] = v["retardation_tolerance"]
        spec = WaveplateSpec(kind=kind, wavelength_range_nm=rng if kind == "achromatic" else None, retardation=ret,
                             design_wavelength_nm=dwl, diameter_mm=v["diameter_mm"],
                             clear_aperture_mm=v.get("clear_aperture_mm"),
                             **{k: x for k, x in wp.items() if k in ("material", "mounted", "wavefront_distortion",
                                                                      "retardation_tolerance")})
        if v.get("material") and not t.wp.get("material"):
            spec.material = v["material"]
        if attrs or v.get("thickness_mm"):
            checks["catalog_attributes"] = {**attrs, **({"thickness_mm": v["thickness_mm"]}
                                                       if v.get("thickness_mm") else {})}
        r = "λ/2" if ret == "lambda/2" else "λ/4"
        title = ", ".join(x for x in (f"{t.item} {r}", f"{dwl:g}nm" if not rng else wl_text(v) or "",
                                      size_text(v)) if x)
        return Part(id=f"{VENDOR}:{li.stock}", vendor=VENDOR, part_number=li.stock, title=title, category="waveplate",
                    family=t.name, offer=offer, coating=coating, waveplate=spec, sources=sources, checks=checks)
    spec = ComponentSpec(subtype=v.get("subtype") or t.subtype,
                         **{k: v[k] for k in SPEC_FIELDS if k != "subtype" and v.get(k) is not None},
                         attributes=attrs)
    if spec.center_wavelength_nm and not spec.wavelength_range_nm:
        spec.wavelength_range_nm = (spec.center_wavelength_nm, spec.center_wavelength_nm)
    bits = [size_text(v), label or "", wl_text(v) if not label else "",
            f"{attrs['split_ratio_R:T'].replace(':', 'R/')}T" if "split_ratio_R:T" in attrs else ""]
    title = f"{v.get('item') or t.item}, " + ", ".join(dict.fromkeys(b for b in bits if b))
    return Part(id=f"{VENDOR}:{li.stock}", vendor=VENDOR, part_number=li.stock, title=title, category=category,
                family=t.name, offer=offer, coating=coating, component=spec, sources=sources, checks=checks)


def existing_category(stock: str) -> str | None:
    import json
    p = store.PARTS_DIR / VENDOR / f"{stock}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text()).get("category")
    except ValueError:
        return "unreadable"


def build(li: Listing) -> Part:
    part = make_part(li)
    other = existing_category(li.stock)
    if other is not None and other != part.category:
        raise Skip(f"record exists with category {other!r} (written by another importer)")
    return part


def listings(tables: list[Table] | None = None, log=lambda *a: None) -> list[Listing]:
    out = []
    for t in tables or TABLES:
        try:
            rows = table_rows(t)
        except Skip as e:
            log(f"table {t.name}: {e}")
            continue
        n = 0
        for line, cells in rows:
            ls = row_listings(t, line, cells)
            n += len(ls)
            out.extend(ls)
        log(f"{t.catalog} p.{t.page} {t.name}: {len(rows)} rows, {n} stock numbers")
    return out


def items(tables: list[Table] | None = None, log=lambda *a: None):
    for li in listings(tables, log):
        yield li.stock, (lambda li=li: build(li))


def summary(parts: list[Part]) -> dict:
    from collections import Counter
    c = Counter(f"{p.category}/{(p.component.subtype if p.component else p.waveplate.kind)}" for p in parts)
    return dict(sorted(c.items()))


def cli(argv: list[str]) -> None:
    import argparse
    import json
    import sys

    from .base import REPORT_DIR, run
    ap = argparse.ArgumentParser(prog="optoparts import edmund_polarization",
                                 description="Import Edmund polarizers, waveplates and beamsplitters from the 2026 print catalogs.")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    def log(s):
        print(s, file=sys.stderr, flush=True)

    parts: list[Part] = []

    def wrap(its):
        for key, thunk in its:
            def go(thunk=thunk):
                p = thunk()
                if p is not None:
                    parts.append(p)
                return p
            yield key, go
    report = run(REPORT_NAME, wrap(items(log=log if a.verbose else (lambda *x: None))), verbose=a.verbose,
                 dry_run=a.dry_run)
    report["summary"] = summary(parts)
    print(json.dumps(report["summary"], indent=2))
    if not a.dry_run:
        (REPORT_DIR / f"{REPORT_NAME}.json").write_text(json.dumps(report, indent=2, default=str) + "\n")

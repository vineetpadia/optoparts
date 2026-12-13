"""Edmund Optics lens importer, from Edmund's 2026 print catalogs (PDF).

edmundoptics.com is bot-protected, so this importer never contacts it. It reads the text
layer of the vendor's print catalogs, which must be stored locally under
``.cache/catalogs/edmund/`` (vendor files: never commit them).

Pipeline
--------
1. Text: words of the known catalog pages via PyMuPDF (optional dependency ``catalogs``);
   rotated words (the side-tab labels) are dropped, the rest is clustered into rows by
   vertical position. Candidate table rows contain a stock number (``#45-227``), a price, or
   only availability placeholders (``*``, ``–``).
2. Tables: candidate rows on a page are split into tables at large vertical gaps. The column
   headers of these tables are images, so each table's column layout was read off the printed
   page once and is declared in ``TABLES``; a row is accepted only if the declared layout fits
   it exactly (numbers, glass, then stock-number slots and price columns).
3. Two-page spreads: the right page continues the left page's rows with more coated variants
   (stock numbers and prices only); rows are joined by vertical position.
4. Parts: every stock number is a separate part. It is accepted only if it has a listed price
   (qty-1 price = unit price, volume columns = tiers) and the table prescription (radii, centre
   thicknesses, glasses) reproduces the stated EFL and BFL under the ray tracer at the design
   wavelength (EFL 1.5 %, BFL max(3 %, 0.3 mm), as for Thorlabs), with the stated edge
   thickness as an additional consistency check. Nothing is solved for or assumed: tables
   that lack a radius, the glass, or the full doublet prescription are skipped with a reason.
"""
from __future__ import annotations

import re
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .. import materials
from ..optics import Surf, trace
from ..schema import Coating, CoatingBand, LensSpec, Offer, Part, PriceTier, Source, Surface
from .base import Skip

VENDOR = "edmund"
REPORT_NAME = "edmund-lenses"
SITE = "https://www.edmundoptics.com"
CACHE_DIR = Path(__file__).resolve().parents[3] / ".cache" / "catalogs" / "edmund"

EFL_TOL = 0.015          # relative (same as thorlabs.solve_lens)
BFL_TOL = 0.03           # relative, floor BFL_FLOOR_MM
BFL_FLOOR_MM = 0.3
ET_TOL_MM = 0.1          # stated edge thickness vs. geometry, floor ...
ET_TOL_REL = 0.05        # ... or 5 % of the stated value
MIN_EDGE_MM = 0.05       # computed edge thickness must be positive (physical lens)
CONCAVE_MIN_FRAC = 0.85  # concave faces: surface may end (flat annulus) at >= 85 % of the diameter


# ------------------------------------------------------------------ catalogs

@dataclass(frozen=True)
class CatalogInfo:
    key: str
    name: str            # used in Source notes
    filename: str
    pages: int
    created: datetime    # PDF creation date = retrieval date of the prices


CATALOGS = {
    "main": CatalogInfo("main", "Main Catalog", "edmund-2026-main-catalog.pdf", 484,
                        datetime(2025, 12, 4, 13, 58, 59, tzinfo=timezone.utc)),
    "laser": CatalogInfo("laser", "Laser Optics L262", "edmund-2026-laser-optics-L262.pdf", 172,
                         datetime(2026, 2, 13, 21, 25, 51, tzinfo=timezone.utc)),
    "imaging": CatalogInfo("imaging", "Imaging Optics V263", "edmund-2026-imaging-optics-V263.pdf", 196,
                           datetime(2026, 3, 3, 15, 16, 48, tzinfo=timezone.utc)),
}


def parse_pdf_date(s: str | None) -> datetime | None:
    m = re.match(r"D:(\d{4})(\d\d)(\d\d)(\d\d)?(\d\d)?(\d\d)?", s or "")
    if not m:
        return None
    y, mo, d, h, mi, se = (int(x) if x else 0 for x in m.groups())
    return datetime(y, mo, d, h, mi, se, tzinfo=timezone.utc)


def identify(page_count: int, created: datetime | None) -> CatalogInfo:
    """The known catalog edition with this page count and creation date (table layouts are
    edition-specific)."""
    for c in CATALOGS.values():
        if c.pages == page_count and created is not None and created.date() == c.created.date():
            return c
    raise ValueError(f"unknown Edmund catalog edition ({page_count} pages, created {created}); "
                     f"table layouts are declared for: "
                     + ", ".join(f"{c.filename} ({c.pages} p.)" for c in CATALOGS.values()))


# ------------------------------------------------------------------ coatings (main catalog p. 9,
# laser catalog pp. 84-91 specification boxes)

COATINGS: dict[str, tuple[str, str, list[tuple[float, float, str]]]] = {
    # key: (kind, text, bands)
    "uncoated": ("uncoated", "Uncoated", []),
    "MgF2": ("broadband-AR", "λ/4 MgF2 @ 550nm", [(400, 700, "Ravg<=1.75%")]),
    "VIS 0°": ("broadband-AR", "VIS 0° BBAR (425-675nm)", [(425, 675, "Ravg<=0.4%")]),
    "NIR I": ("broadband-AR", "NIR I BBAR (600-1050nm)", [(600, 1050, "Ravg<=0.5%")]),
    "NIR II": ("broadband-AR", "NIR II BBAR (750-1550nm)", [(750, 1550, "Ravg<=0.7%")]),
    "VIS-EXT": ("broadband-AR", "VIS-EXT BBAR (350-700nm)", [(350, 700, "Ravg<=0.5%")]),
    "VIS-NIR": ("broadband-AR", "VIS-NIR BBAR (400-1000nm)",
                [(400, 870, "Ravg<=1.25%"), (880, 880, "Rabs<=0.25%"), (890, 1000, "Ravg<=1.25%")]),
    "YAG-BBAR": ("broadband-AR", "YAG-BBAR (500-1100nm)",
                 [(500, 1100, "Ravg<1.0%"), (532, 532, "Rabs<0.25%"), (1064, 1064, "Rabs<0.25%")]),
    "UV-AR": ("broadband-AR", "UV-AR (250-425nm)", [(250, 425, "Ravg<=0.75%")]),
    "UV-VIS": ("broadband-AR", "UV-VIS (250-700nm)", [(250, 700, "Ravg<=1.5%")]),
    "SWIR": ("broadband-AR", "SWIR BBAR (1650-3000nm)", [(1650, 3000, "Ravg<1%")]),
    "Si 1.6-3µm": ("broadband-AR", "BBAR 1.6-3µm", [(1600, 3000, "Ravg<1%")]),
    "Si 3-5µm": ("broadband-AR", "BBAR 3-5µm", [(3000, 5000, "Ravg<3%")]),
    "ZnSe 3-12µm": ("broadband-AR", "BBAR 3-12µm", [(3000, 12000, "Ravg<=3.0%")]),
    "ZnSe 8-12µm": ("broadband-AR", "BBAR 8-12µm", [(8000, 12000, "Ravg<=0.5%")]),
    "V266": ("V-coat", "266nm laser V-coat", [(266, 266, "Rabs<0.25%")]),
    "V355": ("V-coat", "355nm laser V-coat", [(355, 355, "Rabs<0.25%")]),
    "V532": ("V-coat", "532nm laser V-coat", [(532, 532, "Rabs<0.25%")]),
    "V1064": ("V-coat", "1064nm laser V-coat", [(1064, 1064, "Rabs<0.25%")]),
    "UF VIS-EXT": ("broadband-AR", "VIS-EXT (350-700nm)", [(350, 700, "Ravg<=0.5%")]),
    "UF 370-550": ("broadband-AR", "Ultrafast BBAR 370-550nm", [(370, 550, "Rabs<0.55%")]),
    "UF 700-900": ("broadband-AR", "Ultrafast BBAR 700-900nm", [(700, 900, "Rabs<0.2%")]),
    "UF 950-1150": ("broadband-AR", "Ultrafast BBAR 950-1150nm", [(950, 1150, "Rabs<0.15%")]),
    "UF 1900-2200": ("broadband-AR", "Ultrafast BBAR 1900-2200nm", [(1900, 2200, "Rabs<0.15%")]),
}


def coating(key: str) -> Coating:
    kind, text, bands = COATINGS[key]
    return Coating(kind=kind, text=text,
                   bands=[CoatingBand(min_nm=lo, max_nm=hi, spec=s) for lo, hi, s in bands])


# ------------------------------------------------------------------ table declarations

@dataclass(frozen=True)
class Slot:
    """One stock-number column: its coating and (optionally) a substrate grade note."""
    coating: str
    grade: str | None = None


@dataclass(frozen=True)
class Group:
    """Stock-number columns followed by the price columns they share."""
    slots: tuple[Slot, ...]
    nprices: int


def G(nprices: int, *coatings: str, grade: str | None = None) -> Group:
    return Group(tuple(Slot(c, grade) for c in coatings), nprices)


@dataclass(frozen=True)
class Ref:
    """Table `segment` (0-based, top to bottom) of 1-based catalog `page`."""
    page: int
    segment: int = 0


@dataclass(frozen=True)
class Table:
    catalog: str
    name: str
    web: str                               # family web code: www.edmundoptics.com/<web>
    refs: tuple[Ref, ...]
    lens_type: str | None = None
    cols: tuple[str, ...] = ()             # leading numeric columns, in order
    glass: str | None = None               # fixed substrate; None = glass-type column
    groups: tuple[Group, ...] = ()
    tiers: tuple[int, ...] = (1,)          # min quantity of each price column
    wavelength: float = 587.6
    cont: tuple[tuple[Ref, Ref, tuple[Group, ...]], ...] = ()   # (left table, right page, groups)
    skip: str | None = None                # whole table cannot be imported (reason)
    image_only: bool = False               # table printed as an image (no stock numbers in text)


SINGLET = ("dia", "efl", "bfl", "ct", "et", "r1")
DOUBLET = ("dia", "efl", "bfl", "ct1", "ct2", "et", "r1", "r2", "r3")
STD_BBAR = (G(2, "VIS 0°", "NIR I", "NIR II"), G(2, "VIS-EXT", "VIS-NIR", "YAG-BBAR"))
UV_GRADE = "Corning 7980 (UV/VIS grade fused silica)"
IR_GRADE = "Corning 7979 (IR grade fused silica)"

NO_R_LASER_LINE = "table lists no radius or edge thickness (prescription only online); cannot verify"

TABLES: list[Table] = [
    # ---------------- main catalog (2026, created 2025-12-04)
    Table("main", "TECHSPEC® Plano-Convex (PCX) Lenses", "1747",
          (Ref(12), Ref(14), Ref(16), Ref(18)), "plano-convex", SINGLET, None,
          (G(2, "uncoated"), G(2, "MgF2")), (1, 10),
          cont=tuple((Ref(p), Ref(p + 1), STD_BBAR) for p in (12, 14, 16, 18))),
    Table("main", "TECHSPEC® Laser Line Coated Plano-Convex (PCX) Lenses", "3195",
          (Ref(20), Ref(21)), "plano-convex",
          skip="table lists no radius, back focal length or edge thickness; cannot verify"),
    Table("main", "Micro Plano-Convex (PCX) Lenses", "1747", (Ref(22),), "plano-convex",
          skip="table lists no radius of curvature or glass type; cannot verify"),
    Table("main", "TECHSPEC® UV Fused Silica Plano-Convex (PCX) Lenses", "2027",
          (Ref(24), Ref(26)), "plano-convex", SINGLET, "FUSED_SILICA",
          (G(2, "uncoated"), G(2, "UV-AR"), G(2, "UV-VIS")), (1, 6),
          cont=((Ref(24), Ref(25), tuple(G(2, c) for c in
                                         ("VIS 0°", "NIR I", "NIR II", "VIS-EXT", "VIS-NIR", "YAG-BBAR"))),
                (Ref(26), Ref(27), tuple(G(2, c) for c in
                                         ("VIS 0°", "NIR I", "NIR II", "UV-VIS", "VIS-EXT", "VIS-NIR",
                                          "YAG-BBAR"))))),
    Table("main", "TECHSPEC® Double-Convex (DCX) Lenses", "1748", (Ref(30), Ref(32)), "bi-convex",
          SINGLET, None, (G(2, "uncoated"), G(2, "MgF2")), (1, 10),
          cont=tuple((Ref(p), Ref(p + 1), STD_BBAR) for p in (30, 32))),
    Table("main", "TECHSPEC® UV Fused Silica Double-Convex (DCX) Lenses", "2028", (Ref(34),), "bi-convex",
          SINGLET, "FUSED_SILICA", (G(2, "uncoated"), G(2, "UV-AR", "UV-VIS")), (1, 6),
          cont=((Ref(34), Ref(35), (G(2, "VIS 0°", "NIR I", "NIR II"), G(2, "VIS-EXT", "VIS-NIR"))),)),
    Table("main", "Best Form Spherical Lenses / Positive Meniscus Lenses", "4353", (Ref(36),),
          skip="table printed as an image (no text layer)", image_only=True),
    Table("main", "TECHSPEC® UV Fused Silica Plano-Concave (PCV) Lenses", "2029", (Ref(37, 0),),
          "plano-concave", SINGLET, "FUSED_SILICA", (G(2, "uncoated"), G(2, "UV-AR"), G(2, "VIS-NIR")),
          (1, 6)),
    Table("main", "TECHSPEC® UV Fused Silica Double-Concave (DCV) Lenses", "2030", (Ref(37, 1),),
          "bi-concave", SINGLET, "FUSED_SILICA", (G(2, "uncoated"), G(2, "UV-AR")), (1, 6)),
    Table("main", "TECHSPEC® Plano-Concave (PCV) Lenses", "1921", (Ref(38, 0),), "plano-concave",
          SINGLET, None, (G(2, "uncoated"), G(2, "MgF2")), (1, 10),
          cont=((Ref(38, 0), Ref(39, 0), STD_BBAR),)),
    Table("main", "TECHSPEC® Double-Concave (DCV) Lenses", "1756", (Ref(38, 1),), "bi-concave",
          SINGLET, None, (G(2, "uncoated"), G(2, "MgF2")), (1, 10),
          cont=((Ref(38, 1), Ref(39, 1), (G(2, "VIS 0°", "NIR I", "NIR II"), G(2, "VIS-EXT", "VIS-NIR"))),)),
    Table("main", "TECHSPEC® Achromatic Lenses", "1749", (Ref(40), Ref(41), Ref(42)), "achromatic-doublet",
          skip="achromat table lists only R1 and R3 (no R2, element thicknesses or glasses); "
               "cannot verify"),
    Table("main", "TECHSPEC® Near-IR (NIR) Achromatic Lenses", "1938", (Ref(43),), "achromatic-doublet",
          DOUBLET, None, (G(2, "NIR I", "NIR II"),), (1, 6), wavelength=880.0),
    Table("main", "TECHSPEC® YAG-BBAR Coated Achromatic Lenses", "3728", (Ref(44),),
          skip="table printed as an image (no text layer)", image_only=True),
    Table("main", "TECHSPEC® Near-UV (NUV) Achromatic Lenses", "3189", (Ref(44),), "achromatic-doublet",
          DOUBLET, None, (G(2, "UV-VIS"),), (1, 6), wavelength=405.0),
    Table("main", "TECHSPEC® Negative Achromatic Lenses", "1926", (Ref(46, 0),), "achromatic-doublet",
          DOUBLET, None, (G(2, "MgF2"), G(2, "VIS 0°")), (1, 6)),
    Table("main", "TECHSPEC® Large Precision Achromatic Lenses", "1501", (Ref(47, 2),),
          "achromatic-doublet", skip="table lists no glass types; cannot verify"),
    Table("main", "TECHSPEC® SWIR Coated N-BK7 Plano-Convex (PCX) Lenses", "4535", (Ref(71, 0),),
          "plano-convex", SINGLET, "N-BK7", (G(2, "SWIR"),), (1, 10)),
    Table("main", "TECHSPEC® Calcium Fluoride (CaF2) Plano-Convex (PCX) Lenses", "3637", (Ref(71, 2),),
          "plano-convex", SINGLET, "CAF2", (G(2, "uncoated"), G(2, "VIS-NIR", "NIR II")), (1, 6),
          wavelength=266.0),
    Table("main", "TECHSPEC® Zinc Selenide Infrared (ZnSe) PCX Lenses", "3892", (Ref(72, 0),),
          "plano-convex", SINGLET, "ZNSE", (G(2, "uncoated"), G(2, "ZnSe 3-12µm"), G(2, "ZnSe 8-12µm")),
          (1, 11), wavelength=10600.0),
    Table("main", "TECHSPEC® Germanium Plano Convex (PCX) Lenses", "3361", (Ref(73, 1),), "plano-convex",
          skip="no listed price (call for pricing)"),
    Table("main", "TECHSPEC® Germanium Meniscus Lenses", "3621", (Ref(73, 2),), "positive-meniscus",
          skip="no listed price (call for pricing)"),
    Table("main", "TECHSPEC® Silicon Plano-Convex (PCX) Lenses", "3368", (Ref(74, 1),), "plano-convex",
          SINGLET, "SI", (G(2, "uncoated"), G(2, "Si 1.6-3µm"), G(2, "Si 3-5µm")), (1, 6),
          wavelength=10600.0),
    # ---------------- laser optics catalog L262 (created 2026-02-13)
    Table("laser", "Best Form Spherical Lenses", "4353", (Ref(83),), "bi-convex",
          ("dia", "efl", "bfl", "ct", "et", "r1", "r2", "na", "fno"), "FUSED_SILICA", (G(1, "uncoated"),)),
    Table("laser", "TECHSPEC® Ultrafast Thin Plano-Convex (PCX) Lenses", "3928", (Ref(84),),
          "plano-convex", SINGLET, "FUSED_SILICA",
          (G(1, "uncoated", grade=UV_GRADE), G(1, "uncoated", grade=IR_GRADE))),
    Table("laser", "TECHSPEC® Ultrafast Thin Plano-Convex (PCX) Lenses", "3928", (Ref(85, 0),),
          "plano-convex", SINGLET, "FUSED_SILICA", (G(1, "UF 370-550", "UF 700-900", grade=UV_GRADE),)),
    Table("laser", "TECHSPEC® Ultrafast Thin Plano-Convex (PCX) Lenses", "3928", (Ref(85, 1),),
          "plano-convex", SINGLET, "FUSED_SILICA",
          (G(1, "UF 950-1150", grade=IR_GRADE), G(1, "UF 1900-2200", grade=IR_GRADE))),
    Table("laser", "TECHSPEC® Ultrafast Thin Plano-Convex (PCX) Lenses", "3928", (Ref(85, 2),),
          "plano-convex", SINGLET, "FUSED_SILICA", (G(1, "UF VIS-EXT", grade=UV_GRADE),)),
    Table("laser", "TECHSPEC® Laser Grade PCX Lenses", "3212", (Ref(86),), "plano-convex", SINGLET,
          "FUSED_SILICA", (G(1, "uncoated"),), wavelength=355.0),
    Table("laser", "TECHSPEC® Laser Grade PCX Lenses", "3212", (Ref(87, 0),), "plano-convex", SINGLET,
          "FUSED_SILICA", (G(1, "V266"), G(1, "V355")), wavelength=355.0),
    Table("laser", "TECHSPEC® Laser Grade PCX Lenses", "3212", (Ref(87, 1),), "plano-convex", SINGLET,
          "FUSED_SILICA", (G(1, "V532"), G(1, "V1064")), wavelength=355.0),
    Table("laser", "TECHSPEC® Laser Line Coated Fused Silica PCX Lenses", "3752", (Ref(88),),
          "plano-convex", skip=NO_R_LASER_LINE),
    Table("laser", "TECHSPEC® Laser Line Coated Fused Silica PCX Lenses", "3762", (Ref(89, 0), Ref(89, 1)),
          "plano-convex", skip=NO_R_LASER_LINE),
    Table("laser", "TECHSPEC® Calcium Fluoride PCX Lenses", "3637", (Ref(90, 0),), "plano-convex", SINGLET,
          "CAF2", (G(1, "uncoated"),), wavelength=266.0),
    Table("laser", "TECHSPEC® Calcium Fluoride PCX Lenses", "3637", (Ref(90, 1),), "plano-convex", SINGLET,
          "CAF2", (G(1, "VIS-NIR"), G(1, "NIR II")), wavelength=266.0),
    Table("laser", "TECHSPEC® Zinc Selenide PCX Lenses", "3892", (Ref(91, 0),), "plano-convex", SINGLET,
          "ZNSE", (G(1, "uncoated"),), wavelength=10600.0),
    Table("laser", "TECHSPEC® Zinc Selenide PCX Lenses", "3892", (Ref(91, 1),), "plano-convex", SINGLET,
          "ZNSE", (G(1, "ZnSe 8-12µm"), G(1, "ZnSe 3-12µm")), wavelength=10600.0),
    # ---------------- imaging optics catalog V263: machine-vision lenses only, no singlet or
    # cemented-doublet tables (checked page by page), so nothing is declared for it.
]


def family_url(web: str) -> str:
    return f"{SITE}/{web}"


# ------------------------------------------------------------------ text extraction

Token = tuple[float, str]          # (x0, text)
Row = tuple[float, list[Token]]    # (y centre, tokens sorted by x)


def pdf_rows(page) -> list[Row]:
    """Rows of horizontal words of a PyMuPDF page (rotated side-tab labels dropped)."""
    rotated = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            if abs(ln["dir"][0]) < 0.99:
                rotated.append(ln["bbox"])

    def inside(w):
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        return any(r[0] - 1 <= cx <= r[2] + 1 and r[1] - 1 <= cy <= r[3] + 1 for r in rotated)

    words = [((w[1] + w[3]) / 2, w[0], w[4]) for w in page.get_text("words") if not inside(w)]
    return cluster_rows(words)


def cluster_rows(words: list[tuple[float, float, str]], tol: float = 2.5) -> list[Row]:
    """Group (y, x, text) words into rows by vertical position."""
    rows: list[Row] = []
    cur: list[tuple[float, float, str]] = []
    for w in sorted(words):
        if cur and abs(w[0] - statistics.fmean(c[0] for c in cur)) > tol:
            rows.append((statistics.fmean(c[0] for c in cur), sorted((c[1], c[2]) for c in cur)))
            cur = []
        cur.append(w)
    if cur:
        rows.append((statistics.fmean(c[0] for c in cur), sorted((c[1], c[2]) for c in cur)))
    return rows


def rows_from_layout(text: str, char_w: float = 5.0, line_h: float = 10.0) -> list[Row]:
    """Rows from fixed-width (``pdftotext -layout`` style) text: used by tests."""
    rows = []
    for i, line in enumerate(text.splitlines()):
        toks = [(m.start() * char_w, m.group()) for m in re.finditer(r"\S+", line)]
        if toks:
            rows.append((i * line_h, toks))
    return rows


# ------------------------------------------------------------------ token classes

STOCK = re.compile(r"#(\d\d-\d{3})")
PRICE = re.compile(r"\$(\d{1,3}(?:,\d{3})*\.\d\d)")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?|-?∞")
PLACEHOLDERS = {"*", "–", "—", "-", "N/A"}
GLASS = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*(?:/[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)?")


def norm_tok(s: str) -> str:
    return s.replace("−", "-").strip()


def is_slot_token(s: str) -> bool:
    return bool(STOCK.fullmatch(s) or PRICE.fullmatch(s)) or s in PLACEHOLDERS


def is_candidate(tokens: list[Token]) -> bool:
    t = [norm_tok(x) for _, x in tokens]
    return (any(STOCK.fullmatch(a) or PRICE.fullmatch(a) for a in t)
            or (len(t) >= 3 and all(a in PLACEHOLDERS for a in t)))


def segments(rows: list[Row]) -> list[list[Row]]:
    """Candidate table rows of a page, split into tables at large vertical gaps."""
    cand = [(y, [(x, norm_tok(s)) for x, s in toks]) for y, toks in rows if is_candidate(toks)]
    if not cand:
        return []
    gaps = [b[0] - a[0] for a, b in zip(cand, cand[1:])]
    med = statistics.median(gaps) if gaps else 10.0
    out = [[cand[0]]]
    for g, r in zip(gaps, cand[1:]):
        if g > max(2.6 * med, 15.0):
            out.append([])
        out[-1].append(r)
    return out


class RowError(ValueError):
    pass


@dataclass
class ParsedRow:
    values: dict[str, float | None]
    glass: str | None
    slots: list[tuple[Slot, str | None, list[float] | None]]   # (slot, stock, prices)


def parse_number(s: str) -> float | None:
    """Table number; '∞' (flat surface) -> None."""
    return None if "∞" in s else float(s)


def parse_row(tokens: list[Token], cols: tuple[str, ...], glass_col: bool,
              groups: tuple[Group, ...]) -> ParsedRow:
    """Fit one table row to the declared layout; RowError if it does not fit exactly."""
    toks = [(x, norm_tok(s)) for x, s in tokens]
    # slot columns start at the first stock number/price, extended left over the
    # availability placeholders of unavailable slots ("* – – #14-375 ..."); a row of
    # placeholders only starts at its first placeholder
    j = next((i for i, (_, s) in enumerate(toks) if STOCK.fullmatch(s) or PRICE.fullmatch(s)), None)
    if j is None:
        j = next((i for i, (_, s) in enumerate(toks) if s in PLACEHOLDERS), None)
        if j is None:
            raise RowError("no stock-number columns")
    i0 = j
    while i0 > 0 and toks[i0 - 1][1] in PLACEHOLDERS:
        i0 -= 1
    prefix = toks[:i0]
    glass = None
    if glass_col:
        if not prefix or not GLASS.fullmatch(prefix[-1][1]) or NUMBER.fullmatch(prefix[-1][1]):
            raise RowError("glass column missing")
        glass = prefix[-1][1]
        prefix = prefix[:-1]
    if len(prefix) < len(cols):
        raise RowError(f"expected {len(cols)} numeric columns, found {len(prefix)}")
    kept = prefix[len(prefix) - len(cols):]
    extra = prefix[:len(prefix) - len(cols)]
    if any(not NUMBER.fullmatch(s) for _, s in kept):
        raise RowError("non-numeric value in a numeric column")
    if extra and cols:
        # stray words left of the table (chart ticks, labels) must be clearly outside it
        xs = [x for x, _ in kept]
        pitch = statistics.median([b - a for a, b in zip(xs, xs[1:])]) if len(xs) > 1 else 20.0
        if xs[0] - extra[-1][0] < 1.5 * pitch:
            raise RowError("unexpected tokens before the numeric columns")
    elif extra:
        raise RowError("unexpected tokens before the stock-number columns")
    values = {c: parse_number(s) for c, (_, s) in zip(cols, kept)}
    slots: list[tuple[Slot, str | None, list[float] | None]] = []
    i = i0
    for g in groups:
        stocks = []
        for sl in g.slots:
            if i >= len(toks):
                raise RowError("row too short")
            s = toks[i][1]
            m = STOCK.fullmatch(s)
            if m:
                stocks.append((sl, m.group(1)))
            elif s in PLACEHOLDERS:
                stocks.append((sl, None))
            else:
                raise RowError(f"expected a stock number, found {s!r}")
            i += 1
        prices: list[float] | None = []
        for _ in range(g.nprices):
            if i >= len(toks):
                if all(st is None for _, st in stocks):
                    # unavailable slot whose trailing '–' placeholders are missing from the text
                    prices = None
                    continue
                raise RowError("row too short")
            s = toks[i][1]
            m = PRICE.fullmatch(s)
            if m:
                if prices is not None:
                    prices.append(float(m.group(1).replace(",", "")))
            elif s in PLACEHOLDERS:
                prices = None
            else:
                raise RowError(f"expected a price, found {s!r}")
            i += 1
        for sl, st in stocks:
            slots.append((sl, st, list(prices) if prices else None))
    if any(STOCK.fullmatch(s) or PRICE.fullmatch(s) for _, s in toks[i:]):
        raise RowError("more stock-number/price columns than declared")
    return ParsedRow(values, glass, slots)


# ------------------------------------------------------------------ listings

@dataclass
class Listing:
    stock: str
    table: Table
    catalog: CatalogInfo
    page: int
    values: dict[str, float | None] = field(default_factory=dict)
    glass: str | None = None
    slot: Slot | None = None
    prices: list[float] | None = None
    error: str | None = None            # row/table problem (listing cannot be imported)


def table_listings(table: Table, cat: CatalogInfo, page_rows) -> list[Listing]:
    """All stock-number listings of a declared table. `page_rows(page)` -> list[Row]."""
    out: list[Listing] = []
    segs_cache: dict[int, list[list[Row]]] = {}

    def seg(ref: Ref) -> list[Row] | None:
        if ref.page not in segs_cache:
            segs_cache[ref.page] = segments(page_rows(ref.page))
        s = segs_cache[ref.page]
        return s[ref.segment] if ref.segment < len(s) else None

    for ref in table.refs:
        rows = seg(ref)
        if rows is None:
            raise ValueError(f"{cat.key} p{ref.page}: table segment {ref.segment} not found "
                             f"(catalog layout differs from the declaration)")
        cont = [(r2, groups) for r1, r2, groups in table.cont if r1 == ref]
        if table.skip:
            for y, toks in rows:
                for _, s in toks:
                    m = STOCK.fullmatch(s)
                    if m:
                        out.append(Listing(m.group(1), table, cat, ref.page, error=table.skip))
            for r2, _ in cont:
                for y, toks in seg(r2) or []:
                    for _, s in toks:
                        m = STOCK.fullmatch(s)
                        if m:
                            out.append(Listing(m.group(1), table, cat, r2.page, error=table.skip))
            continue
        main: list[tuple[float, ParsedRow | None, list[str], str | None]] = []
        for y, toks in rows:
            try:
                main.append((y, parse_row(toks, table.cols, table.glass is None, table.groups), [], None))
            except RowError as e:
                stocks = [m.group(1) for _, s in toks if (m := STOCK.fullmatch(s))]
                main.append((y, None, stocks, f"table row does not match the declared layout ({e})"))
        for y, pr, stocks, err in main:
            if pr is None:
                out += [Listing(s, table, cat, ref.page, error=err) for s in stocks]
                continue
            for sl, st, prices in pr.slots:
                if st:
                    out.append(Listing(st, table, cat, ref.page, pr.values, pr.glass, sl, prices))
        for r2, groups in cont:
            crow = seg(r2)
            if crow is None:
                raise ValueError(f"{cat.key} p{r2.page}: continuation segment {r2.segment} not found")
            # facing pages print the table at nearly the same height but with slightly
            # different row pitch: map heights linearly through the first and last rows
            a, b = 0.0, 1.0
            if len(main) > 1 and len(crow) > 1 and crow[-1][0] > crow[0][0]:
                b = (main[-1][0] - main[0][0]) / (crow[-1][0] - crow[0][0])
                a = main[0][0] - b * crow[0][0]
            for y2, toks in crow:
                match = [m for m in main if abs(m[0] - (a + b * y2)) <= 2.0]
                stocks = [m.group(1) for _, s in toks if (m := STOCK.fullmatch(s))]
                if len(match) != 1 or match[0][1] is None:
                    why = (match[0][3] if match and match[0][3] else
                           "continuation row has no matching row on the facing page")
                    out += [Listing(s, table, cat, r2.page, error=why) for s in stocks]
                    continue
                try:
                    pr2 = parse_row(toks, (), False, groups)
                except RowError as e:
                    out += [Listing(s, table, cat, r2.page,
                                    error=f"table row does not match the declared layout ({e})")
                            for s in stocks]
                    continue
                base = match[0][1]
                for sl, st, prices in pr2.slots:
                    if st:
                        out.append(Listing(st, table, cat, r2.page, base.values, base.glass, sl, prices))
    return out


# ------------------------------------------------------------------ geometry and verification

def sag(R: float | None, h: float) -> float:
    if R is None:
        return 0.0
    if abs(R) <= h:
        return float("nan")
    return R - (1 if R > 0 else -1) * (R * R - h * h) ** 0.5


def efl_bfl(surfaces: list[Surface], wl: float, diameter: float) -> tuple[float, float]:
    """Paraxial EFL and BFL from a single near-axis real ray (as in the other importers)."""
    surfs, z = [], 0.0
    for s in surfaces:
        surfs.append(Surf(z=z, c=0.0 if s.radius_mm is None else 1 / s.radius_mm,
                          n_after=s.material, semi_ap=diameter))
        z += s.thickness_mm
    h = 1e-4
    r = trace(surfs, [[0, h, -1.0]], [[0, 0, 1.0]], wl)
    u = r.D[0, 1] / r.D[0, 2]
    if not r.alive[0] or u == 0:
        return float("inf"), float("inf")
    return -h / u, -r.P[0, 1] / u


def edge_thickness(surfaces: list[Surface], diameter: float) -> float:
    """Total axial edge thickness at the full diameter."""
    return edge_thickness_at(surfaces, diameter / 2)


def edge_thickness_at(surfaces: list[Surface], h: float) -> float:
    """Total axial thickness at height h."""
    return sum(s.thickness_mm for s in surfaces) - sag(surfaces[0].radius_mm, h) + sag(surfaces[-1].radius_mm, h)


def element_edges(surfaces: list[Surface], diameter: float) -> list[float]:
    h = diameter / 2
    return [a.thickness_mm - sag(a.radius_mm, h) + sag(b.radius_mm, h) for a, b in zip(surfaces, surfaces[1:])]


def resolve_glass(name: str) -> str:
    if materials.resolve(name) is None:
        raise Skip(f"unknown material: {name}"[:80])
    return materials.get(name).name


def candidates(lens_type: str, v: dict, glasses: list[str]) -> list[tuple[str, list[Surface]]]:
    """Surface lists (light order) built from the table values; several only where the table
    does not say which face comes first."""
    def S(r, t, m):
        return Surface(radius_mm=r, thickness_mm=t, material=m)
    if lens_type == "achromatic-doublet":
        if len(glasses) != 2:
            raise Skip("doublet glass column does not name two glasses")
        return [("as listed", [S(v["r1"], v["ct1"], glasses[0]), S(v["r2"], v["ct2"], glasses[1]),
                               S(v["r3"], 0, "AIR")])]
    g = glasses[0]
    r1 = v["r1"]
    if r1 is None:
        raise Skip("singlet radius listed as flat")
    if lens_type in ("plano-convex", "plano-concave"):
        if (r1 > 0) != (lens_type == "plano-convex"):
            raise Skip("radius sign inconsistent with lens type")
        return [("curved side first", [S(r1, v["ct"], g), S(None, 0, "AIR")])]
    if lens_type in ("bi-convex", "bi-concave"):
        if "r2" in v:  # asymmetric (best form): face order not stated -> both, BFL decides
            a, b = abs(r1), abs(v["r2"])
            sg = 1 if lens_type == "bi-convex" else -1
            return [("R1 side first", [S(sg * a, v["ct"], g), S(-sg * b, 0, "AIR")]),
                    ("R2 side first", [S(sg * b, v["ct"], g), S(-sg * a, 0, "AIR")])]
        if (r1 > 0) != (lens_type == "bi-convex"):
            raise Skip("radius sign inconsistent with lens type")
        return [("symmetric", [S(r1, v["ct"], g), S(-r1, 0, "AIR")])]
    raise Skip(f"unsupported lens type {lens_type}")


def verify(lens_type: str, v: dict, glasses: list[str], wl: float) -> tuple[list[Surface], dict]:
    """Trace the table prescription; accept only if stated EFL and BFL are reproduced and the
    stated edge thickness agrees with the geometry. Raises Skip otherwise."""
    efl, bfl, et, dia = v.get("efl"), v.get("bfl"), v.get("et"), v.get("dia")
    if efl is None or bfl is None or dia is None:
        raise Skip("missing diameter, EFL or BFL")
    matches, tried = [], []
    for name, surfs in candidates(lens_type, v, glasses):
        if any(not (e >= MIN_EDGE_MM) for e in element_edges(surfs, dia)):
            tried.append((name, None, None))
            continue
        try:
            e, b = efl_bfl(surfs, wl, dia)
        except ValueError as ex:  # e.g. wavelength outside the glass data range
            raise Skip(f"trace failed: {ex}"[:90]) from ex
        tried.append((name, e, b))
        if abs(e - efl) <= EFL_TOL * abs(efl) and abs(b - bfl) <= max(BFL_TOL * abs(bfl), BFL_FLOOR_MM):
            matches.append((name, surfs, e, b))
    if not matches:
        if all(e is None for _, e, _ in tried):
            raise Skip("stated geometry is not physical (edge thickness <= 0 at full diameter)")
        e = next(e for _, e, _ in tried if e is not None)
        if abs(e - efl) > EFL_TOL * abs(efl):
            raise Skip("traced EFL does not reproduce stated EFL")
        raise Skip("traced BFL does not reproduce stated BFL")
    matches.sort(key=lambda m: abs(m[3] - bfl))
    if len(matches) > 1 and abs(matches[1][3] - bfl) < 1.5 * abs(matches[0][3] - bfl) + 0.01:
        raise Skip("ambiguous: both face orientations reproduce EFL and BFL")
    name, surfs, e, b = matches[0]
    et_c = edge_thickness(surfs, dia)
    check = {"efl_stated_mm": efl, "efl_traced_mm": round(float(e), 3),
             "bfl_stated_mm": bfl, "bfl_traced_mm": round(float(b), 3),
             "efl_error_pct": round(abs(e - efl) / abs(efl) * 100, 3),
             "bfl_error_mm": round(abs(b - bfl), 3),
             "edge_thickness_computed_mm": round(et_c, 3), "wavelength_nm": wl,
             "orientation": name}
    if len(matches) > 1:
        check["other_orientation_bfl_mm"] = round(float(matches[1][3]), 3)
    if et is not None:
        check["edge_thickness_stated_mm"] = et
        tol = max(ET_TOL_MM, ET_TOL_REL * et)
        if abs(et_c - et) > tol:
            # Concave faces end in a flat annulus (catalog drawings): the edge thickness is then
            # taken where the concave surface ends, inside the full diameter.
            concave = (surfs[0].radius_mm or 0) < 0 or (surfs[-1].radius_mm or 0) > 0
            hs = [dia / 2 * (CONCAVE_MIN_FRAC + (1 - CONCAVE_MIN_FRAC) * k / 60) for k in range(61)]
            fit = [h for h in hs if abs(edge_thickness_at(surfs, h) - et) <= tol] if concave else []
            if not fit:
                raise Skip("stated edge thickness inconsistent with radii/thickness/diameter")
            h = min(fit, key=lambda h: abs(edge_thickness_at(surfs, h) - et))
            check["edge_thickness_computed_mm"] = round(edge_thickness_at(surfs, h), 3)
            check["edge_thickness_note"] = (f"concave face with flat annulus: stated ET matches the "
                                            f"geometry at Ø{2 * h:.2f} mm (full Ø{dia:g} mm: {et_c:.3f} mm)")
    check["passed"] = True
    return surfs, check


# ------------------------------------------------------------------ listing -> Part

DISPLAY = {"FUSED_SILICA": "UV Fused Silica", "CAF2": "CaF2", "ZNSE": "ZnSe", "SI": "Silicon"}
TYPE_TITLE = {"plano-convex": "Plano-Convex Lens", "plano-concave": "Plano-Concave Lens",
              "bi-convex": "Double-Convex Lens", "bi-concave": "Double-Concave Lens",
              "achromatic-doublet": "Achromatic Lens"}


def listing_glasses(li: Listing) -> list[str]:
    raw = li.glass if li.table.glass is None else li.table.glass
    parts = raw.split("/") if li.table.lens_type == "achromatic-doublet" else [raw]
    return [resolve_glass(p) for p in parts]


def check_listing(li: Listing) -> tuple[list[Surface], dict, list[str]]:
    """Raises Skip with the reason this listing cannot be imported."""
    if li.error:
        raise Skip(li.error)
    if not li.prices or li.prices[0] <= 0:
        raise Skip("no listed price (call for availability/pricing)")
    glasses = listing_glasses(li)
    surfs, check = verify(li.table.lens_type, li.values, glasses, li.table.wavelength)
    cols = ", ".join(c.upper() for c in li.table.cols if c not in ("na", "fno"))
    check["source"] = (f"catalog table ({cols}, " + ("glass" if li.table.glass is None else
                                                     f"substrate {li.table.glass}") + ")")
    return surfs, check, glasses


def source_note(li: Listing) -> str:
    return f"Edmund Optics 2026 catalog {li.catalog.name}, page {li.page}"


def make_part(stock: str, listings: list[Listing]) -> Part:
    """One part from every listing of a stock number (all catalogs/pages)."""
    ok, reasons = [], []
    for li in listings:
        try:
            ok.append((li, *check_listing(li)))
        except Skip as e:
            reasons.append((li, str(e)))
    if not ok:
        # most specific reason: prefer a verification failure over a table-level skip
        specific = [r for li, r in reasons if not li.table.skip and not li.error] or [r for _, r in reasons]
        raise Skip(specific[0])
    # all verified listings must describe the same part
    sig = {(li.slot.coating, li.slot.grade, li.table.lens_type,
            tuple(sorted((k, v) for k, v in li.values.items() if k not in ("na", "fno"))), tuple(gl))
           for li, _, _, gl in ok}
    if len(sig) > 1:
        raise Skip("stock number listed with conflicting specifications")
    # the newest catalog's listing provides price and prescription
    ok.sort(key=lambda t: (-t[0].catalog.created.timestamp(), t[0].page))
    li, surfs, check, glasses = ok[0]
    t = li.table
    v = li.values
    tiers = [PriceTier(min_quantity=q, unit_price=p) for q, p in zip(t.tiers, li.prices)]
    if len(li.prices) != len(t.tiers):
        raise Skip("price columns do not match declared quantity tiers")
    url = family_url(t.web)
    offer = Offer(vendor=VENDOR, sku=stock, url=url, currency="USD", unit_price=li.prices[0],
                  tiers=tiers if len(tiers) > 1 else [], buyable=True, in_stock=None,
                  retrieved_at=li.catalog.created)
    sources, seen = [], set()
    for x in [li] + [o[0] for o in ok[1:]] + [r[0] for r in reasons]:
        key = (x.catalog.key, x.page)
        if key in seen:
            continue
        seen.add(key)
        sources.append(Source(kind="catalog-pdf", url=family_url(x.table.web), retrieved_at=x.catalog.created,
                              note=source_note(x)))
    others = [{"catalog": x.catalog.name, "page": x.page, "prices_usd": x.prices,
               "used": x is li, **({"rejected": r} if r else {})}
              for x, r in [(o[0], None) for o in ok] + reasons]
    checks = {"prescription": check}
    if len(others) > 1:
        checks["catalog_listings"] = others
    coat = coating(li.slot.coating)
    material = li.glass if t.glass is None else DISPLAY.get(t.glass, t.glass)
    if li.slot.grade:
        material = li.slot.grade
        coat = coat.model_copy(update={"text": f"{coat.text}; substrate {li.slot.grade}"})
    title = (f"{v['dia']:g}mm Dia. x {v['efl']:g}mm FL, {COATINGS[li.slot.coating][1]}, "
             f"{material} {TYPE_TITLE[t.lens_type]}")
    spec = LensSpec(lens_type=t.lens_type, diameter_mm=v["dia"], efl_mm=v["efl"], bfl_mm=v["bfl"],
                    design_wavelength_nm=t.wavelength, surfaces=surfs, edge_thickness_mm=v.get("et"),
                    materials=glasses)
    return Part(id=f"{VENDOR}:{stock}", vendor=VENDOR, part_number=stock, title=title, category="lens",
                family=t.name, offer=offer, coating=coat, lens=spec, sources=sources, checks=checks)


# ------------------------------------------------------------------ catalog scanning

def open_catalog(path: Path):
    try:
        import pymupdf  # noqa: PLC0415
    except ImportError as e:  # pragma: no cover
        raise SystemExit("PyMuPDF is required: pip install -e '.[catalogs]'") from e
    doc = pymupdf.open(path)
    return doc, identify(doc.page_count, parse_pdf_date(doc.metadata.get("creationDate")))


def catalog_listings(cat: CatalogInfo, page_rows, log=lambda *a: None) -> tuple[list[Listing], list[Table]]:
    """(listings, image-only tables) of one catalog."""
    out, images = [], []
    for t in TABLES:
        if t.catalog != cat.key:
            continue
        if t.image_only:
            images.append(t)
            continue
        ls = table_listings(t, cat, page_rows)
        log(f"[{cat.key} p{','.join(str(r.page) for r in t.refs)}] {t.name}: {len(ls)} listings"
            + (f" (skipped table: {t.skip})" if t.skip else ""))
        out += ls
    return out, images


def items(catalog_paths: list[Path], log=lambda *a: None):
    """(key, thunk) pairs for base.run: one per stock number (+ one per image-only table)."""
    by_stock: dict[str, list[Listing]] = {}
    image_tables = []
    for path in catalog_paths:
        doc, cat = open_catalog(path)
        cache: dict[int, list[Row]] = {}

        def page_rows(p, doc=doc, cache=cache):
            if p not in cache:
                cache[p] = pdf_rows(doc[p - 1])
            return cache[p]
        ls, imgs = catalog_listings(cat, page_rows, log)
        log(f"{path.name}: {cat.name}, {doc.page_count} pages, {len(ls)} listings")
        for li in ls:
            by_stock.setdefault(li.stock, []).append(li)
        image_tables += [(cat, t) for t in imgs]
    for cat, t in image_tables:
        yield (f"table:{cat.key}:p{t.refs[0].page}:{t.name}",
               _raise(f"{t.skip}"))
    for stock, ls in by_stock.items():
        yield stock, _part_thunk(stock, ls)


def _raise(msg: str):
    def go():
        raise Skip(msg)
    return go


def _part_thunk(stock: str, ls: list[Listing]):
    return lambda: make_part(stock, ls)


# ------------------------------------------------------------------ report extras

def summary(parts: list[Part]) -> dict:
    by_type: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    efl_err, bfl_err, et_err = [], [], []
    for p in parts:
        by_type[p.lens.lens_type] = by_type.get(p.lens.lens_type, 0) + 1
        cat = (p.sources[0].note or "").split(" catalog ", 1)[-1].rsplit(", page", 1)[0]
        by_cat[cat] = by_cat.get(cat, 0) + 1
        c = p.checks["prescription"]
        efl_err.append(c["efl_error_pct"])
        bfl_err.append(c["bfl_error_mm"])
        if "edge_thickness_stated_mm" in c:
            et_err.append(abs(c["edge_thickness_computed_mm"] - c["edge_thickness_stated_mm"]))

    def st(x):
        return {"median": round(statistics.median(x), 4), "max": round(max(x), 4)} if x else None
    return {"by_lens_type": by_type, "by_source_catalog": by_cat,
            "efl_error_pct": st(efl_err), "bfl_error_mm": st(bfl_err), "edge_thickness_error_mm": st(et_err)}


# ------------------------------------------------------------------ CLI

def cli(argv: list[str]) -> None:
    import argparse
    import json

    from .base import REPORT_DIR, run
    p = argparse.ArgumentParser(prog="optoparts import edmund",
                                description="Import Edmund Optics lenses from the 2026 print catalogs.")
    p.add_argument("--catalog", action="append", type=Path,
                   help="catalog PDF (repeatable; default: the three 2026 catalogs in .cache/catalogs/edmund)")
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
    report["catalogs"] = [x.name for x in paths]
    print(json.dumps(report["summary"], indent=2))
    if not a.dry_run:
        (REPORT_DIR / f"{REPORT_NAME}.json").write_text(json.dumps(report, indent=2, default=str) + "\n")

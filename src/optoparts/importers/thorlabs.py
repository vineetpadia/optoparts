"""Thorlabs importer.

* Price / availability / title / family: Thorlabs storefront GraphQL (same public endpoint the
  website uses, anonymous, rate-limited to robots.txt Crawl-delay of 30 s).
* Geometry: the per-item CAD drawing PDF ("CAD PDF" asset). Parsed with pdftotext, then
  *verified by ray tracing*: a lens prescription is accepted only if it reproduces the focal
  length and back focal length printed on the same drawing.
* Items that are not purchasable online with a real price are skipped.
"""
from __future__ import annotations

import html
import itertools
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

from .. import http, materials, zmx
from ..optics import Surf, trace
from ..schema import (Coating, CoatingBand, LensSpec, MirrorSpec, Offer, Part, PriceTier,
                      Source, Surface)

GRAPHQL = "https://www.thorlabs.com/graphql"
SITE = "https://www.thorlabs.com"
CDN_HOST = "thin01mstroc282prod.dxcloud.episerver.net"
http.HOST_DELAYS.setdefault(CDN_HOST, 5.0)

QUERY = """query($q:String,$n:Int,$after:String){ products(storeId:"Thorlabs-Website", userId:"Anonymous",
 currencyCode:"USD", cultureName:"en-US", query:$q, first:$n, after:$after){ totalCount items{ code
 descriptionsWithFallbacksTL{reviewType content} assets{group url}
 availabilityData{isActive isBuyable isAvailable isInStock}
 price{actual{amount} tierPrices{quantity price{amount}}} } } }"""

PRICE_MAX_AGE_S = 24 * 3600


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def search(query: str, first: int = 100, max_items: int | None = None) -> list[dict]:
    """Storefront search; pages through results when max_items > first."""
    out: list[dict] = []
    max_items = max_items or first
    while len(out) < max_items:
        variables = {"q": query, "n": first}
        if out:
            variables["after"] = str(len(out))
        d = http.post_json(GRAPHQL, {"query": QUERY, "variables": variables}, max_age_s=PRICE_MAX_AGE_S)
        if "errors" in d:
            raise RuntimeError(d["errors"])
        p = d["data"]["products"]
        out += p["items"]
        if not p["items"] or len(out) >= p["totalCount"]:
            break
    return out[:max_items]


# ------------------------------------------------------------------ helpers

def _desc(item: dict) -> dict:
    return {x["reviewType"]: html.unescape(x["content"]).strip() if x["content"] else x["content"]
            for x in item["descriptionsWithFallbacksTL"]}


def breadcrumb(item: dict) -> list[str]:
    b = _desc(item).get("Breadcrumb")
    return [x[0] for x in json.loads(b)] if b else []


def classify(item: dict) -> str | None:
    title = (_desc(item).get("Title") or "").lower()
    crumbs = " / ".join(breadcrumb(item)).lower()
    if re.search(r"(?<!un)mount(ed|ing)?\b|\bpack\b|\bkit\b|\bblank\b|\badapter\b|cell for", title):
        return None
    if "mirror" in crumbs and "mirror" in title:
        return "mirror"
    if "spherical singlet lenses" in crumbs or "achromatic doublets" in crumbs:
        return "lens"
    return None


def make_offer(item: dict) -> Offer:
    av = item["availabilityData"] or {}
    price = item["price"]["actual"]["amount"]
    return Offer(
        vendor="thorlabs", sku=item["code"], url=f"{SITE}/item/{item['code'].lower()}",
        currency="USD", unit_price=price,
        tiers=[PriceTier(min_quantity=t["quantity"], unit_price=t["price"]["amount"])
               for t in item["price"].get("tierPrices") or [] if t["price"]["amount"] > 0],
        buyable=bool(av.get("isBuyable") and av.get("isActive") and price and price > 0),
        in_stock=av.get("isInStock"), retrieved_at=now())


def drawing_text(item: dict) -> tuple[str, str] | None:
    urls = [a["url"] for a in item["assets"] if a["group"] == "CAD PDF"]
    if not urls:
        return None
    pdf = http.fetch(urls[0])
    if not pdf.startswith(b"%PDF"):  # truncated cache entry (e.g. written while the disk was full)
        http.cache_path(urls[0]).unlink(missing_ok=True)
        pdf = http.fetch(urls[0])
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(pdf)
        f.flush()
        txt = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True,
                             text=True, check=True).stdout
    return fix_encoding(txt), urls[0]


def fix_encoding(txt: str) -> str:
    """Some older drawings embed fonts whose glyphs are offset by 29 code points."""
    if "THORLABS" in txt.upper() or "FOCAL" in txt.upper():
        return txt
    dec = "".join(c if c in "\n " else chr(ord(c) + 29) for c in txt)
    return dec if "THORLABS" in dec.upper() else txt


_NUM = r"(\d+(?:\.\d+)?)"
_CRYSTALS = ["UV FUSED SILICA", "FUSED SILICA", "CALCIUM FLUORIDE", "CAF2", "ZINC SELENIDE",
             "ZNSE", "ZINC SULFIDE", "SAPPHIRE", "GERMANIUM", "SILICON", "MAGNESIUM FLUORIDE",
             "BARIUM FLUORIDE"]
# Glass codes shorter than 4 characters are only accepted from this list (short tokens are
# otherwise too easily confused with drawing/revision codes). Older drawings say "BK7".
_SHORT_GLASSES = {"BK7", "SF2", "SF5", "SF6", "SF8"}
# Glasses missing from the materials DB, mapped to a catalogue glass with the same 6-digit glass
# code (nd/vd). The prescription is still verified by ray trace with the substitute's dispersion.
# "N-LAK2" is not a Schott glass; it appears on some -B doublet drawings whose family uses
# N-LAK22 (truncated label). Like every substitution it only stands if the ray trace verifies.
GLASS_EQUIV = {"E-BAF11": "BAF11",  # Hikari 667483 = HOYA BAF11 (nd 1.66672, vd 48.3)
               "N-LAK2": "N-LAK22",
               "FD10": "E-FD10",  # HOYA FD10 -> its lead-free successor E-FD10 (728283)
               "E-BAF10": "N-BAF10",  # HOYA 670472 ~ Schott 670471
               "SSKN5": "N-SSK5"}  # Schott legacy name, 658509


def _resolve_glass(tok: str) -> str | None:
    tok = GLASS_EQUIV.get(tok, tok)
    return materials.get(tok).name if materials.resolve(tok) else None


def numbered_materials(txt: str) -> list[str] | None:
    """Newer achromat drawings carry a material table numbering the elements in light order
    ("MATERIAL / 1  E-BAF11 / 2  N-SF11"). Returns the resolved glasses, or None."""
    m = re.search(r"MATERIAL\s*\n\s*[1I]\s+([A-Z][\w-]*)\s*\n\s*2\s+([A-Z][\w-]*)\s*\n", txt)
    if not m:
        return None
    out = [_resolve_glass(g) for g in m.groups()]
    return out if all(out) else None


def find_materials(txt: str) -> list[str]:
    """Glass/crystal names in order of appearance, resolved against the materials DB."""
    found: list[tuple[int, str]] = []
    up = txt.upper()
    for c in _CRYSTALS:
        for m in re.finditer(r"\b" + re.escape(c) + r"\b", up):
            found.append((m.start(), c))
    for m in re.finditer(r"(?<![\w-])([A-Z]{1,4}-?[A-Z]*\d+[A-Z0-9]*)(?!\w|-\w)", up):
        tok = m.group(1)
        if ((len(tok) >= 4 or tok in _SHORT_GLASSES) and re.match(r"[A-Z]", tok)
                and _resolve_glass(tok)):
            found.append((m.start(), tok))
    found.sort()
    out: list[str] = []
    for pos, name in found:
        # drop sub-matches inside "UV FUSED SILICA"
        if name == "FUSED SILICA" and any(n == "UV FUSED SILICA" and abs(p - pos) <= 3 for p, n in found):
            continue
        canon = _resolve_glass(name) or name
        if canon not in out:
            out.append(canon)
    return out


def drawing_area(txt: str) -> str:
    """Dimension annotations live above the NOTES/SPECIFICATIONS block (or the first note)."""
    for marker in ("NOTES/SPECIFICATIONS", "FOCAL LENGTH", "NOTES:"):
        i = txt.find(marker)
        if i >= 0:
            return txt[:i]
    return txt


def diameter_from_title(title: str) -> float | None:
    m = re.search(r"Ø\s*(\d+)\s*/\s*(\d+)\s*(?:\"|in\b)", title)
    if m:
        return round(25.4 * int(m.group(1)) / int(m.group(2)), 2)
    m = re.search(r"Ø\s*(\d+(?:\.\d+)?)\s*(?:\"|in\b)", title)
    if m:
        return round(25.4 * float(m.group(1)), 2)
    m = re.search(r"(?:Ø|\bDia(?:meter)?\.?\s*=)\s*(\d+(?:\.\d+)?)\s*mm", title, re.I)
    return float(m.group(1)) if m else None


def _inch(v: str) -> float:
    a, _, b = v.partition("/")
    return float(a) / float(b) if b else float(a)


def rect_from_title(title: str) -> tuple[float, float] | None:
    """(width, height) in mm from '1" x 1"', '1/2" x 1/2"', '25 mm x 36 mm' (mm form preferred)."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*x\s*(\d+(?:\.\d+)?)\s*mm", title)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.search(r"(\d+(?:/\d+)?(?:\.\d+)?)\s*\"\s*x\s*(\d+(?:/\d+)?(?:\.\d+)?)\s*\"", title)
    if m:
        return round(25.4 * _inch(m.group(1)), 2), round(25.4 * _inch(m.group(2)), 2)
    return None


def diameter_from_drawing(txt: str) -> float | None:
    """Diameter from the drawing's title block ("Ø50.8mm BK7 ...", "D=50.8mm, f=...", "f -30.0mm
    d 12.7mm"; some old fonts render Ø as ®), accepted only if the same value is also printed as
    a dimension in the figure and no other confirmed candidate exists."""
    cands = {float(m.group(1) or m.group(2)) for m in re.finditer(
        r"(?:[Ø®]\s*|\bDIA(?:METER)?\.?\s*=\s*|\bD\s*=\s*|(?<=mm )\s*d\s+)(\d+(?:\.\d+)?)(?:\s*mm)?(?![\w.])"
        r"|(\d+(?:\.\d+)?)\s*mm,?\s+f\s*=", txt, re.I)}
    if not cands:
        return None
    figure = drawing_area(txt)
    dims = set(_mm_values(figure)) | set(_bare_dims(figure)) | set(_paired_dims(txt)[0]) | set(_bare_pairs(txt)[0])
    ok = {c for c in cands if any(abs(c - d) < 1e-6 for d in dims)}
    return ok.pop() if len(ok) == 1 else None


def _half_ulp(s: str) -> float:
    """Half a unit in the last printed place of a decimal string."""
    return 0.5 * 10 ** -(len(s.split(".")[1]) if "." in s else 0)


def _is_inch_of(inch: str, mm: str) -> bool:
    """True if the printed value `inch` is the inch conversion of the printed value `mm`."""
    return abs(float(inch) * 25.4 - float(mm)) <= 25.4 * _half_ulp(inch) + _half_ulp(mm) + 1e-9


def _cols_overlap(a: tuple[int, int], b: tuple[int, int], slack: int = 3) -> bool:
    return a[0] - slack < b[1] and b[0] - slack < a[1]


def _bare_dims(txt: str) -> list[float]:
    """Older drawings: bare numbers, dual dimensioning with the inch value printed directly above
    its mm value ("ALL DIMENSIONS ARE IN THE FORM [in] / mm"). Inch values are dropped, otherwise
    e.g. the inch value of a radius (R77.3 -> 3.04) is mistaken for a thickness."""
    lines = txt.splitlines()
    # integers are kept as possible mm twins ("7.874" above "R200") but are never values here
    toks = [[(m.group(1), m.group(2), m.span(2)) for m in
             re.finditer(r"(?<![\w.])(R?)(\d+(?:\.\d+)?)(?![\w.])", ln)] for ln in lines]
    vals = []
    for i, row in enumerate(toks):
        for r, v, span in row:
            if r or "." not in v:
                continue
            below = [t for j in (i + 1, i + 2) if j < len(toks) for t in toks[j]]
            if any(_cols_overlap(span, s2) and _is_inch_of(v, v2) for _, v2, s2 in below):
                continue
            vals.append(float(v))
    return vals


def _paired_dims(txt: str) -> tuple[list[float], list[float]]:
    """Dimension labels anywhere on the sheet printed as an mm value with its inch conversion
    directly below ("1.5mm" over "0.06in"). Such pairs are unmistakably figure dimensions, even
    when pdftotext places them beside the NOTES block. Returns (lengths, radii)."""
    lines = txt.splitlines()
    lengths, radii = [], []
    for i, ln in enumerate(lines[:-1]):
        for m in re.finditer(r"(?<![\w.])(R?)(\d+(?:\.\d+)?)\s*mm\b", ln):
            for m2 in re.finditer(r"(?<![\w.])(\d*\.\d+)\s*in\b", lines[i + 1]):
                if _cols_overlap(m.span(), m2.span()) and _is_inch_of(m2.group(1), m.group(2)):
                    (radii if m.group(1) else lengths).append(float(m.group(2)))
                    break
    return lengths, radii


def _bare_pairs(txt: str) -> tuple[list[float], list[float]]:
    """Older dual-dimensioned drawings anywhere on the sheet: an inch value with >= 2 decimals
    (".197", "7.874") printed directly above its exact mm conversion ("5", "R200"). The pair
    is unmistakably a figure dimension even when pdftotext places it beside the notes, and it
    recovers integer mm values that `_bare_dims` cannot. Returns (lengths, radii)."""
    lines = txt.splitlines()
    lengths, radii = [], []
    for i, ln in enumerate(lines[:-1]):
        for m in re.finditer(r"(?<![\w.])(\d*\.\d{2,}(?![\w.%])|\d+(?:\.\d+)?(?=\"))", ln):
            nxt = [j for j in range(i + 1, min(i + 6, len(lines))) if lines[j].strip()][:3]
            below = [m2 for j in nxt for m2 in
                     re.finditer(r"(?<![\w.])(R?)(\d+(?:\.\d+)?)(?![\w.%])", lines[j])]
            for m2 in below:
                if (_cols_overlap(m.span(1), m2.span(2)) and float(m.group(1)) > 0
                        and (_is_inch_of(m.group(1), m2.group(2)) if '"' not in ln[m.end(1):m.end(1) + 1]
                             else abs(float(m.group(1)) * 25.4 - float(m2.group(2))) <= _half_ulp(m2.group(2)))
                        and float(m2.group(2)) != float(m.group(1))):
                    (radii if m2.group(1) else lengths).append(float(m2.group(2)))
                    break
    return lengths, radii


def _ref_dims(txt: str) -> set[float]:
    """Dimensions marked REF ("3.3mm REF", or "(REF)" printed under a label and its inch twin).
    Thorlabs marks derived dimensions (edge or overall thickness) this way; toleranced centre
    thicknesses never carry it."""
    lines = txt.splitlines()
    num = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(\s*mm|\s*in\b)?(?![\w.])")
    out: set[float] = set()
    for i, ln in enumerate(lines):
        for r in re.finditer(r"\(?\bREF\b\)?", ln):
            same = [m for m in num.finditer(ln[:r.start()]) if not (m.group(2) or "").strip() == "in"]
            if same and len(ln[same[-1].end():r.start()]) <= 2 and not ln[same[-1].end():r.start()].strip():
                out.add(float(same[-1].group(1)))
                continue
            for j in range(i - 1, max(i - 4, -1), -1):
                hits = [m for m in num.finditer(lines[j]) if _cols_overlap(m.span(1), r.span())]
                hits = [m for m in hits if (m.group(2) or "").strip() != "in"]
                if hits:
                    out.add(float(hits[0].group(1)))
                    break
    return out


def _mm_values(txt: str) -> list[float]:
    vals = [float(x) for x in re.findall(r"(?<![R\d.])" + _NUM + r"\s*mm", txt)]
    if not vals:  # older drawings: bare numbers, dual inch/mm dimensioning
        vals = _bare_dims(txt)
    return vals


def _radii(txt: str) -> list[float]:
    return [float(x) for x in re.findall(r"\bR" + _NUM + r"(?=\s*mm|\s|$)", txt)]


def _field(txt: str, pattern: str) -> float | None:
    m = re.search(pattern, txt, re.I)
    return float(m.group(1)) if m else None


def _spec_name(q: str) -> str:
    return re.sub(r"\s*AND\s*", "&", re.sub(r"[.]", "", q.upper())).replace(" ", "")


def parse_coating_bands(txt: str) -> list[CoatingBand]:
    bands = []
    unit = {"nm": 1.0, "µm": 1000.0, "um": 1000.0, "μm": 1000.0}
    # "Ravg: >97% FROM ...", "Rs avg. and Rp avg. >99% FROM 750-1100 nm"
    q_pat = r"(?:R|T)\w*(?:\s+avg\.?)?"
    pat = (r"(" + q_pat + r"(?:\s+and\s+" + q_pat + r")?)\s*:?\s*([<>])\s*" + _NUM + r"\s*%\s*(?:FROM|@|AT)?\s*" + _NUM +
           r"\s*(nm|µm|μm|um)?\s*(?:-|TO)\s*" + _NUM + r"\s*(nm|µm|μm|um)")
    for m in re.finditer(pat, txt, re.I):
        q, op, val, lo, ulo, hi, uhi = m.groups()
        uhi_f = unit[uhi]
        ulo_f = unit[ulo] if ulo else uhi_f
        bands.append(CoatingBand(min_nm=float(lo) * ulo_f, max_nm=float(hi) * uhi_f,
                                 spec=_spec_name(q) + f"{op}{val}%"))
    # "HR 2-20 μm, Ravg: >98%"  (band first, then spec)
    pat2 = (r"HR\s*" + _NUM + r"\s*(nm|µm|μm|um)?\s*-\s*" + _NUM + r"\s*(nm|µm|μm|um)\s*,?\s*"
            r"(R\w*)\s*:?\s*([<>])\s*" + _NUM + r"\s*%")
    for m in re.finditer(pat2, txt, re.I):
        lo, ulo, hi, uhi, q, op, val = m.groups()
        f_hi = unit[uhi]
        f_lo = unit[ulo] if ulo else f_hi
        bands.append(CoatingBand(min_nm=float(lo) * f_lo, max_nm=float(hi) * f_hi,
                                 spec=f"{q.upper()}{op}{val}%"))
    return bands


def band_from_title(title: str) -> tuple[float, float] | None:
    unit = {"nm": 1.0, "µm": 1000.0, "μm": 1000.0, "um": 1000.0}
    m = re.search(_NUM + r"\s*(nm|µm|μm|um)?\s*[-–]\s*" + _NUM + r"\s*(nm|µm|μm|um)\b", title)
    if not m:
        return None
    f_hi = unit[m.group(4)]
    f_lo = unit[m.group(2)] if m.group(2) else f_hi
    return float(m.group(1)) * f_lo, float(m.group(3)) * f_hi


def coating_from_title(title: str) -> tuple[str, list[CoatingBand]]:
    t = title.replace("–", "-")
    m = re.search(r"(?:ARC|AR-Coating|AR Coating|AR-Coated|AR Coated)\s*:?\s*" + _NUM + r"\s*(nm|µm)?\s*-\s*" + _NUM +
                  r"\s*(nm|µm)", t, re.I)
    if m:
        f = 1000.0 if m.group(4) == "µm" else 1.0
        f_lo = (1000.0 if m.group(2) == "µm" else 1.0) if m.group(2) else f
        return "broadband-AR", [CoatingBand(min_nm=float(m.group(1)) * f_lo, max_nm=float(m.group(3)) * f,
                                            spec="AR")]
    m = re.search(_NUM + r"\s*nm\s*V-Coat", t, re.I)
    if m:
        w = float(m.group(1))
        return "V-coat", [CoatingBand(min_nm=w, max_nm=w, spec="R<0.25%")]
    return "uncoated", []


# ------------------------------------------------------------------ lens geometry solving

def lens_type_from_title(title: str) -> str | None:
    t = re.sub(r"\s+", " ", title.lower())
    for key, name in [(r"plano-convex", "plano-convex"), (r"plano-concave", "plano-concave"),
                      (r"bi-convex", "bi-convex"), (r"bi-concave", "bi-concave"),
                      # "+ Meniscus Lens", "- Meniscus", and the misspelt "Neg.tive Meniscus" occur
                      (r"(?:positive|(?:^|[\s,])\+) ?meniscus", "positive-meniscus"),
                      (r"(?:negative|neg\.tive|(?:^|[\s,])-) ?meniscus", "negative-meniscus"),
                      (r"achromat", "achromatic-doublet")]:
        if re.search(key, t):
            return name
    return None


def _efl_bfl(surfaces: list[Surface], wl: float, diameter: float) -> tuple[float, float]:
    """Paraxial EFL and BFL from a single near-axis real ray."""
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


def _sag(R: float | None, r: float) -> float:
    if R is None:
        return 0.0
    if abs(R) <= r:
        return float("nan")
    return R - (1 if R > 0 else -1) * (R * R - r * r) ** 0.5


def physically_valid(surfs: list[Surface], diameter: float, min_edge: float = 0.2) -> bool:
    """Every glass element must have positive edge thickness at the full diameter."""
    r = diameter / 2
    for a, b in zip(surfs, surfs[1:]):
        et = a.thickness_mm - _sag(a.radius_mm, r) + _sag(b.radius_mm, r)
        if not et >= min_edge:  # also catches NaN
            return False
    return True


_WL_UNIT = r"\s*(nm|µm|μm|um)\b"


def _wl_nm(value: str, unit: str) -> float:
    return float(value) * (1.0 if unit.lower() == "nm" else 1000.0)


def design_wavelength(txt: str) -> float | None:
    m = re.search(r"FOCAL LENGTH[^\n]*?\bAT\s*" + _NUM + _WL_UNIT, txt, re.I)
    if m:
        return _wl_nm(m.group(1), m.group(2))
    line = re.search(r"DESIGN WAVELENGTHS?\s*:?([^\n]*)", txt, re.I)
    if not line:
        return None
    wls = [_wl_nm(v, u) for v, u in re.findall(_NUM + _WL_UNIT, line.group(1), re.I)]
    if not wls:
        return None
    if 587.6 in wls:
        return 587.6
    return sorted(wls)[len(wls) // 2]


def _candidates(lens_type: str, radii: list[float], thick: list[float], glasses: list[str],
                glass_order_known: bool = False, repeated: frozenset = frozenset()):
    """Yield candidate surface lists for the given lens type. `repeated`: thickness values printed
    more than once on the drawing (a doublet may use the same value for both elements)."""
    rs = sorted(set(radii))
    if lens_type in ("plano-convex", "plano-concave"):
        sgn = 1 if lens_type == "plano-convex" else -1
        for R, t in itertools.product(rs, thick):
            yield [Surface(radius_mm=sgn * R, thickness_mm=t, material=glasses[0]),
                   Surface(radius_mm=None, thickness_mm=0, material="AIR")]
    elif lens_type in ("bi-convex", "bi-concave"):
        sgn = 1 if lens_type == "bi-convex" else -1
        pairs = [(r, r) for r in rs] + list(itertools.permutations(rs, 2))
        for (R1, R2), t in itertools.product(pairs, thick):
            yield [Surface(radius_mm=sgn * R1, thickness_mm=t, material=glasses[0]),
                   Surface(radius_mm=-sgn * R2, thickness_mm=0, material="AIR")]
    elif lens_type in ("positive-meniscus", "negative-meniscus"):
        for (R1, R2), t in itertools.product(itertools.permutations(rs, 2), thick):
            for s in (1, -1):
                yield [Surface(radius_mm=s * R1, thickness_mm=t, material=glasses[0]),
                       Surface(radius_mm=s * R2, thickness_mm=0, material="AIR")]
    elif lens_type == "achromatic-doublet" and len(glasses) >= 2 and len(rs) >= 2:
        # all radii shown on the drawing must be used; a flat 3rd surface only if 2 are shown
        r3 = rs if len(rs) >= 3 else rs + [None]
        for R1, R2, R3 in itertools.permutations(r3, 3):
            if R1 is None or R2 is None:
                continue
            signs = (itertools.product((1, -1), repeat=3) if R3 is not None
                     else ((a, b, 1) for a, b in itertools.product((1, -1), repeat=2)))
            # the drawing's material table does not reliably list the glasses in light order
            for (s1, s2, s3), (g1, g2), (t1, t2) in itertools.product(
                    list(signs), [tuple(glasses[:2])] if glass_order_known else
                    itertools.permutations(glasses[:2]),
                    list(itertools.permutations(thick, 2)) + [(t, t) for t in thick if t in repeated]):
                yield [Surface(radius_mm=s1 * R1, thickness_mm=t1, material=g1),
                       Surface(radius_mm=s2 * R2, thickness_mm=t2, material=g2),
                       Surface(radius_mm=None if R3 is None else s3 * R3, thickness_mm=0, material="AIR")]


def solve_lens(lens_type: str, radii, thick, glasses, efl, bfl, wl, diameter,
               efl_tol=0.015, bfl_tol=0.03, glass_order_known=False, repeated=frozenset(),
               edge_dims=None):
    """Return (surfaces, check) for the unique candidate matching stated EFL/BFL, else raise.

    Candidates are ranked by how many of their edge thicknesses match printed dimensions
    (`edge_dims`, default `thick`): first at 0.12 mm, then at a looser 0.25 mm (radii and diameters
    are printed rounded), then by EFL/BFL residual. Two different geometries in the same rank with
    similar residuals are refused as ambiguous."""
    edge_dims = thick if edge_dims is None else edge_dims
    matches = []
    for surfs in _candidates(lens_type, radii, thick, glasses, glass_order_known, repeated):
        if not physically_valid(surfs, diameter):
            continue
        try:
            e, b = _efl_bfl(surfs, wl, diameter)
        except Exception:
            continue
        if not (abs(e - efl) <= efl_tol * abs(efl)):
            continue
        if bfl is not None and abs(b - bfl) > max(bfl_tol * abs(bfl), 0.3):
            continue
        score = abs(e - efl) / abs(efl) + (abs(b - bfl) / max(abs(bfl), 1) if bfl is not None else 0)
        et_hits = (_edge_hits(surfs, edge_dims, diameter), _edge_hits(surfs, edge_dims, diameter, 0.25))
        matches.append(((-et_hits[0], -et_hits[1]), score, surfs, e, b))
    if not matches:
        raise ValueError("no prescription candidate reproduces the stated EFL/BFL")
    matches.sort(key=lambda m: (m[0], m[1]))
    best = matches[0]
    # Ambiguity: a different geometry, equally consistent with the drawing, matching nearly as well.
    for m in matches[1:]:
        if (m[0] == best[0] and m[1] < best[1] * 1.5 + 1e-4
                and [s.model_dump() for s in m[2]] != [s.model_dump() for s in best[2]]):
            raise ValueError("ambiguous prescription: multiple geometries reproduce EFL/BFL")
    return best[2], {"efl_stated_mm": efl, "efl_traced_mm": round(float(best[3]), 3),
                     "bfl_stated_mm": bfl, "bfl_traced_mm": round(float(best[4]), 3),
                     "edge_thickness_dims_matched": -best[0][0],
                     "edge_thickness_dims_matched_loose": -best[0][1],
                     "wavelength_nm": wl, "candidates_tested": "exhaustive", "passed": True}


def _edge_hits(surfs: list[Surface], dims: list[float], diameter: float, tol: float = 0.12) -> int:
    """How many edge thicknesses of the candidate (each element's, plus the whole cemented group's
    edge and centre thickness) match a dimension printed on the drawing that the candidate does not
    use as a centre thickness."""
    r = diameter / 2
    used = {s.thickness_mm for s in surfs}
    free = [v for v in dims if v not in used]
    edges = [a.thickness_mm - _sag(a.radius_mm, r) + _sag(b.radius_mm, r) for a, b in zip(surfs, surfs[1:])]
    if len(edges) > 1:  # cemented group: overall edge and overall centre thickness
        edges.append(sum(edges))
        edges.append(sum(s.thickness_mm for s in surfs))
    return sum(1 for et in edges if any(abs(et - v) <= tol for v in free))


def parse_lens(item: dict, txt: str, zmx_source=None) -> tuple[LensSpec, Coating, dict]:
    """Lens spec from the drawing text. `zmx_source`, if given, is a callable returning
    (zmx_text, url), None (no Zemax asset) or raising (file unavailable); the drawing-derived
    prescription is then cross-checked against it (see `zemax_crosscheck`)."""
    title = _desc(item).get("Title") or ""
    lt = lens_type_from_title(title)
    if lt == "achromatic-doublet" and "air-spaced" in (title + " " + " ".join(breadcrumb(item))).lower():
        lt = None  # no radii on these drawings; the cemented-doublet model does not apply
    if lt is None:
        raise ValueError(f"unsupported lens type: {title}")
    # "mm?": some drawings misprint "f=35.1m"; harmless, since the value must still be
    # reproduced by the ray trace (a true metre value would simply fail verification).
    # "f=- 9.0mm" and "f=-50.0.0mm" also occur.
    # "f=1,000.0 mm" also occurs.
    num = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    m = re.search(r"FOCAL LENGTH\s*:?\s*f?\s*=?\s*(-?)\s*" + num + r"(?:\.0+)?\s*mm?\b", txt, re.I)
    efl = float(m.group(1) + m.group(2).replace(",", "")) if m else None
    m = re.search(r"BACK FOCAL(?: LENGTH)?[^:\n]*:\s*(?:bf\s*=\s*)?(-?)\s*" + num + r"\s*mm", txt, re.I)
    bfl = float(m.group(1) + m.group(2).replace(",", "")) if m else None
    wl = design_wavelength(txt)
    if efl is None or wl is None:
        raise ValueError("drawing lacks focal length or design wavelength")
    if lt in ("plano-concave", "bi-concave", "negative-meniscus") and efl > 0:
        efl = -efl
    if bfl is not None and efl < 0 and bfl > 0:
        bfl = -bfl
    diameter = diameter_from_title(title) or diameter_from_drawing(txt)
    if diameter is None:
        raise ValueError("cannot determine diameter")
    figure = drawing_area(txt)
    mm = _mm_values(figure)
    radii = _radii(figure)
    p_len, p_rad = _paired_dims(txt)
    b_len, b_rad = _bare_pairs(txt)
    mm += [v for v in p_len + b_len if v not in mm]
    radii += [v for v in p_rad + b_rad if v not in radii]
    numbered = numbered_materials(txt) if lt == "achromatic-doublet" else None
    unprefixed_radius = False
    if not radii and lt in ("plano-convex", "plano-concave"):
        # Some drawings print the radius without its "R" ("23.4mm"). For a plano lens the radius
        # alone fixes the EFL (f = R/(n-1)), so an unlabelled length can only pass verification
        # if it really is the radius; the thickness must then also reproduce the BFL.
        unprefixed_radius = True
    glasses = numbered or find_materials(txt)
    if not glasses:
        raise ValueError("no recognised material on drawing")
    dims = sorted({v for v in mm if v < diameter and v not in radii and v > 0.2})
    ref = _ref_dims(txt)
    thick = [v for v in dims if v not in ref] or dims
    if unprefixed_radius:
        radii = [v for v in mm if v not in ref and v != diameter]
    drawing_err = None
    try:
        surfaces, check = solve_lens(lt, radii, thick, glasses, efl, bfl, wl, diameter,
                                     glass_order_known=numbered is not None,
                                     repeated=frozenset(v for v in thick if mm.count(v) > 1),
                                     edge_dims=dims)
        if unprefixed_radius:
            check["radius_from_unprefixed_dimension"] = True
    except ValueError as e:
        if zmx_source is None:
            raise
        surfaces, check, drawing_err = None, None, str(e)
    extra: dict = {}
    if zmx_source is not None:
        zx, z_surfs, z_check = zemax_crosscheck(zmx_source, surfaces, efl, bfl, wl, diameter, drawing_err)
        if zx is not None:
            extra["zemax_crosscheck"] = zx
        if z_surfs is not None:
            surfaces, check = z_surfs, z_check
    if surfaces is None:
        raise ValueError(drawing_err)
    ca = _field(txt, r"CLEAR APERTURE\s*:?\s*>\s*" + _NUM + r"\s*mm")
    kind, bands = coating_from_title(title)
    coating = Coating(kind=kind, bands=bands,
                      text=(re.search(r"COATING(?:\s*\(S\d\))?\s*:([^\n]*)", txt) or [None, None])[1])
    if coating.text:
        coating.text = coating.text.strip()
    spec = LensSpec(lens_type=lt, diameter_mm=diameter, efl_mm=efl, bfl_mm=bfl, design_wavelength_nm=wl,
                    surfaces=surfaces, clear_aperture_mm=ca, materials=[x.material for x in surfaces[:-1]])
    return spec, coating, {"prescription": check, **extra}


# ------------------------------------------------------------------ Zemax cross-check

def zmx_url(item: dict) -> str | None:
    urls = [a["url"] for a in item.get("assets") or [] if a["group"] == "Zemax (ZMX)"]
    return urls[0] if urls else None


def zmx_surfaces(text: str) -> list[Surface]:
    """The cemented glass group of a Zemax file as schema surfaces, in file order."""
    z = zmx.parse(text)
    group = zmx.lens_group(z)
    idx = [i for i, sf in enumerate(z.surfaces) if sf.glass]
    if not zmx.is_spherical(z, idx[0], idx[-1] + 1):
        raise ValueError("ZMX lens is not spherical")
    out = []
    for r, t, g in group:
        mat = "AIR" if g == "AIR" else _resolve_glass(g.upper())
        if mat is None:
            raise ValueError(f"ZMX glass {g} not in materials DB")
        out.append(Surface(radius_mm=None if r is None else round(r, 4), thickness_mm=round(t, 4), material=mat))
    return out


def _reverse(surfs: list[Surface]) -> list[Surface]:
    rad = [None if x.radius_mm is None else -x.radius_mm for x in reversed(surfs)]
    th = [x.thickness_mm for x in reversed(surfs[:-1])] + [0.0]
    mats = [x.material for x in reversed(surfs[:-1])] + ["AIR"]
    return [Surface(radius_mm=r, thickness_mm=t, material=m) for r, t, m in zip(rad, th, mats)]


def _prescription_diff(a: list[Surface], b: list[Surface]) -> dict | None:
    """Largest radius/thickness differences between two prescriptions, None if not comparable."""
    if len(a) != len(b):
        return None
    dr = dt = 0.0
    for x, y in zip(a, b):
        if (x.radius_mm is None) != (y.radius_mm is None):
            # a flat vs a very long radius: compare curvatures instead
            c1 = 0.0 if x.radius_mm is None else 1 / x.radius_mm
            c2 = 0.0 if y.radius_mm is None else 1 / y.radius_mm
            dr = max(dr, float("inf") if abs(c1 - c2) > 1e-5 else 0.0)
        elif x.radius_mm is not None:
            dr = max(dr, abs(x.radius_mm - y.radius_mm) / max(1.0, 1e-3 * abs(x.radius_mm)))
        dt = max(dt, abs(x.thickness_mm - y.thickness_mm))
    return {"radius": dr, "thickness": dt,
            "materials": all(_same_glass(x.material, y.material) for x, y in zip(a, b))}


def _same_glass(a: str, b: str) -> bool:
    """Identical, or the same Schott glass type under another name: high-transmission variant
    (N-SF6 / N-SF6HT, identical index data) or the lead-free "N-" successor that Zemax files
    often still list under the legacy name (SF10 / N-SF10, nd differing by ~3e-5)."""
    strip = lambda g: re.sub(r"HT(ULTRA)?$", "", re.sub(r"^N-", "", g.upper()))  # noqa: E731
    return a == b or strip(a) == strip(b)


# Drawings print radii and thicknesses to 0.1 mm (radii > 1 m to ~0.1 %), so differences up to
# half a unit (plus float noise) are rounding.
_ROUND_R, _ROUND_T = 0.051, 0.051


def _verify(surfs, efl, bfl, wl, diameter, efl_tol=0.015, bfl_tol=0.03):
    if not physically_valid(surfs, diameter):
        return None
    e, b = _efl_bfl(surfs, wl, diameter)
    if abs(e - efl) > efl_tol * abs(efl):
        return None
    if bfl is not None and abs(b - bfl) > max(bfl_tol * abs(bfl), 0.3):
        return None
    return e, b, abs(e - efl) / abs(efl) + (abs(b - bfl) / max(abs(bfl), 1) if bfl is not None else 0)


def zemax_crosscheck(zmx_source, surfaces, efl, bfl, wl, diameter, drawing_err=None):
    """Compare the drawing-derived prescription with the vendor's Zemax file.

    Returns (check_record or None, adopted_surfaces or None, adopted_prescription_check or None).
    The ZMX prescription is adopted only if it reproduces the drawing's stated EFL/BFL, and only
    when it disagrees with the drawing beyond rounding or the drawing alone was not conclusive."""
    try:
        got = zmx_source()
    except Exception as e:  # noqa: BLE001 - not cached offline, network error, ...
        return {"status": "unavailable", "reason": str(e).split("\n")[0][:120]}, None, None
    if got is None:
        return None, None, None
    text, url = got
    rec: dict = {"url": url.split("?")[0]}
    try:
        zs = zmx_surfaces(text)
    except Exception as e:  # noqa: BLE001
        rec.update(status="unusable", reason=str(e)[:120])
        return rec, None, None
    orients = {"same": zs, "reversed": _reverse(zs)}
    if surfaces is not None:
        diffs = {k: _prescription_diff(surfaces, v) for k, v in orients.items()}
        for k, d in diffs.items():
            if d and d["materials"] and d["radius"] <= _ROUND_R and d["thickness"] <= _ROUND_T:
                rec.update(status="agree", zmx_orientation=k,
                           max_radius_diff_mm=round(d["radius"], 4), max_thickness_diff_mm=round(d["thickness"], 4))
                zm = [x.material for x in orients[k][:-1]]
                if zm != [x.material for x in surfaces[:-1]]:
                    rec["zmx_materials"] = zm  # equivalent glass under another name; drawing's kept
                return rec, None, None
        best = min((d for d in diffs.values() if d), default=None,
                   key=lambda d: (not d["materials"], d["radius"] + d["thickness"]))
        if best:
            rec.update(max_radius_diff_mm=None if best["radius"] == float("inf") else round(best["radius"], 4),
                       max_thickness_diff_mm=round(best["thickness"], 4), materials_match=best["materials"])
    ok = []
    for k, v in orients.items():
        try:
            r = _verify(v, efl, bfl, wl, diameter)
        except Exception:  # noqa: BLE001 - e.g. wavelength outside a glass's data range
            r = None
        if r:
            ok.append((r[2], k, v, r))
    if not ok:
        rec["status"] = "disagree-drawing-kept" if surfaces is not None else "zmx-fails-verification"
        rec["zmx_reproduces_stated_efl_bfl"] = False
        if drawing_err:
            rec["drawing"] = drawing_err
        return rec, None, None
    ok.sort(key=lambda x: x[0])
    _, k, v, (e, b, _) = ok[0]
    rec.update(status="disagree-zmx-adopted" if surfaces is not None else "zmx-adopted",
               zmx_orientation=k, zmx_reproduces_stated_efl_bfl=True)
    if drawing_err:
        rec["drawing"] = drawing_err
    print(f"  zemax: {rec['status']} {rec['url'].rsplit('/', 1)[-1]}"
          + (f" (drawing: {drawing_err})" if drawing_err else
             f" (dR={rec.get('max_radius_diff_mm')}, dt={rec.get('max_thickness_diff_mm')},"
             f" materials_match={rec.get('materials_match')})"), file=sys.stderr, flush=True)
    check = {"efl_stated_mm": efl, "efl_traced_mm": round(float(e), 3), "bfl_stated_mm": bfl,
             "bfl_traced_mm": round(float(b), 3), "wavelength_nm": wl, "source": "zemax", "passed": True}
    return rec, v, check


def parse_mirror(item: dict, txt: str) -> tuple[MirrorSpec, Coating, dict]:
    title = _desc(item).get("Title") or ""
    t = title.lower()
    crumbs = " / ".join(breadcrumb(item)).lower()
    # some titles omit the shape ("Gold-Coated Herriott Cell Mirror, No Hole, f=200.0 mm")
    shape = ("concave" if "concave" in t or "concave mirrors" in crumbs else
             "convex" if "convex" in t or "convex mirrors" in crumbs else "flat")
    if any(w in t for w in ("parabolic", "elliptical", "d-shaped", "right-angle", "prism", "cylindrical",
                            "spherical cap", "wedged")) or ("hole" in t and "no hole" not in t):
        raise ValueError(f"unsupported mirror geometry: {title}")
    rect = rect_from_title(title)
    # Dimensions come from the figure (tolerances in the notes, e.g. "+0.0mm/-0.1mm", are not
    # dimensions), plus mm/inch label pairs that pdftotext placed beside the notes.
    figure = drawing_area(txt).split("\nSPECIFICATIONS:")[0]
    radii, mm = _radii(figure), _mm_values(figure)
    if not mm:
        radii, mm = _radii(txt), _mm_values(txt)
    p_len, p_rad = _paired_dims(txt)
    b_len, b_rad = _bare_pairs(txt)
    mm += [v for v in p_len + b_len if v not in mm]
    radii += [v for v in p_rad + b_rad if v not in radii]
    if rect:
        # rectangular: both sides must also be printed as figure dimensions
        for side in rect:
            if not any(abs(side - v) <= 0.05 for v in mm):
                raise ValueError(f"rectangular size {rect[0]} x {rect[1]} mm not confirmed by drawing")
        diameter = round((rect[0] ** 2 + rect[1] ** 2) ** 0.5, 2)
    else:
        diameter = diameter_from_title(title) or diameter_from_drawing(txt)
    if diameter is None:
        diameter = max(v for v in mm if v not in radii) if mm else None
    if diameter is None:
        raise ValueError("no diameter on drawing")
    roc = None
    checks: dict = {}
    if shape != "flat":
        if not radii:
            raise ValueError("curved mirror drawing has no radius")
        roc = radii[0]
        f_title = re.search(r"f\s*=\s*" + _NUM + r"\s*mm", title)
        if f_title:
            ok = abs(roc / 2 - float(f_title.group(1))) <= 0.02 * float(f_title.group(1))
            checks["roc_vs_title_f"] = {"roc_mm": roc, "f_title_mm": float(f_title.group(1)), "passed": ok}
            if not ok:
                raise ValueError("drawing ROC inconsistent with title focal length")
    thick_c = [v for v in mm if v < diameter and v not in radii]
    bands = parse_coating_bands(txt)
    if not bands:
        # dielectric: "Rs and Rp >99% OVER WAVELENGTH RANGE", range given in the title
        m = re.search(r"(R[\w ]*?)\s*([<>])\s*" + _NUM + r"\s*%\s*(AVERAGE\s+)?OVER (?:THE )?WAVELENGTH RANGE",
                      txt, re.I)
        dr = re.search(r"DESIGN WAVELENGTH RANGE\s*:?\s*([^\n]*)", txt, re.I)
        tb = (dr and band_from_title(dr.group(1))) or band_from_title(title)
        if m and tb:
            bands = [CoatingBand(min_nm=tb[0], max_nm=tb[1],
                                 spec=_spec_name(m.group(1) + (" avg" if m.group(4) else ""))
                                 + f"{m.group(2)}{m.group(3)}%")]
    laser_line = False
    if not bands:
        # older laser-line mirror drawings give only the band ("COATING: 1047-1064nm FUNDAMENTAL");
        # accepted when the storefront title states the same band; no reflectance value is invented
        m = re.search(r"COATING[^:\n]*:\s*" + _NUM + r"\s*-\s*" + _NUM + r"\s*nm", txt, re.I)
        tb = band_from_title(title)
        if m and tb and (float(m.group(1)), float(m.group(2))) == tb:
            bands = [CoatingBand(min_nm=tb[0], max_nm=tb[1], spec="HR (value not stated)")]
            laser_line = True
    if not bands:
        raise ValueError("no reflectance bands on drawing")
    aoi = (re.search(r"AOI\s*:?\s*" + _NUM + r"\s*(?:°|DEG)?\s*(?:TO|-)\s*" + _NUM, txt, re.I)
           or re.search(r"FROM\s*" + _NUM + r"\s*(?:°|DEG)?\s*TO\s*" + _NUM + r"\s*(?:°|DEG)?\s*AOI", txt, re.I))
    ctext = re.search(r"COATING(?:\s*\(S\d\))?\s*:\s*([^\n]*)", txt)
    kind = (re.sub(r"[^a-z0-9]+", "-", re.split(r"\s{2,}", ctext.group(1).strip())[0].lower()).strip("-")
            if ctext else "unknown")
    if laser_line:
        kind = "laser-line-dielectric"
    acc = re.search(r"(?:SURFACE ACCURACY|SURFACE FLATNESS|SURFACE IRREGULARITY)[^:]*:\s*[<≤]?\s*(λ(?:/\d+)?)", txt)
    subs = find_materials(txt)
    ca = _field(txt, r"CLEAR APERTURE\s*:?\s*>\s*" + _NUM + r"\s*mm")
    if rect:  # "CLEAR APERTURE: >22.86mm x 22.86mm": keep the inscribed circle (smaller side)
        cam = re.search(r"CLEAR APERTURE\s*:?\s*>\s*" + _NUM + r"\s*(?:mm)?\s*x\s*" + _NUM, txt, re.I)
        ca = min(float(cam.group(1)), float(cam.group(2))) if cam else None
    spec = MirrorSpec(shape=shape, diameter_mm=diameter, roc_mm=roc, efl_mm=roc / 2 if roc else None,
                      thickness_mm=min(thick_c) if thick_c else None, substrate=subs[0] if subs else None,
                      surface_accuracy=acc.group(1) if acc else None, clear_aperture_mm=ca,
                      **({"outline": "rectangular", "width_mm": rect[0], "height_mm": rect[1]} if rect else {}))
    coating = Coating(kind=kind, bands=bands,
                      aoi_deg=(float(aoi.group(1)), float(aoi.group(2))) if aoi else None,
                      text=re.split(r"\s{3,}", ctext.group(1).strip())[0] if ctext else None)
    return spec, coating, checks


# ------------------------------------------------------------------ main entry

# "fetch": cross-check lenses against the Zemax file, downloading it if not cached (offline mode
# turns a cache miss into status "unavailable"); "off": no cross-check.
ZMX_MODE = "fetch"


def _zmx_source(item: dict):
    url = zmx_url(item)
    if url is None:
        return None
    return zmx.extract(http.fetch(url)), url


def import_item(item: dict) -> Part:
    cat = classify(item)
    if cat is None:
        raise ValueError("not a supported lens/mirror listing")
    offer = make_offer(item)  # raises for quote-only / non-buyable
    dt = drawing_text(item)
    if dt is None:
        raise ValueError("no CAD drawing available")
    txt, durl = dt
    if not txt.strip():
        raise ValueError("drawing PDF has no text layer")
    d = _desc(item)
    if cat == "lens":
        spec, coating, checks = parse_lens(
            item, txt, (lambda: _zmx_source(item)) if ZMX_MODE == "fetch" else None)
        kw = {"lens": spec}
    else:
        spec, coating, checks = parse_mirror(item, txt)
        kw = {"mirror": spec}
    crumbs = breadcrumb(item)
    t = now()
    zx = checks.get("zemax_crosscheck") or {}
    extra_src = ([Source(kind="zemax", url=zx["url"], retrieved_at=t,
                         note="prescription" if zx.get("status", "").endswith("adopted") else "cross-check")]
                 if zx.get("url") and zx.get("status") not in (None, "unusable") else [])
    return Part(id=f"thorlabs:{item['code']}", vendor="thorlabs", part_number=item["code"],
                title=d.get("Title") or item["code"], category=cat,
                family=crumbs[0] if crumbs else None, offer=offer, coating=coating, checks=checks,
                sources=[Source(kind="storefront-api", url=offer.url, retrieved_at=t),
                         Source(kind="drawing-pdf", url=durl.split("?")[0], retrieved_at=t)] + extra_src, **kw)


# ------------------------------------------------------------------ CLI

def _thunk(item: dict):
    def go():
        if classify(item) is None:
            return None
        return import_item(item)
    return go


def cli(argv: list[str]) -> None:
    import argparse

    from .base import run
    p = argparse.ArgumentParser(prog="optoparts import thorlabs")
    p.add_argument("queries", nargs="+", help="storefront search queries, e.g. LA1 AC254 CM254")
    p.add_argument("--first", type=int, default=100)
    p.add_argument("--max-items", type=int, default=400)
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--zmx", choices=["fetch", "off"], default="fetch",
                   help="cross-check lens prescriptions against the per-item Zemax file")
    a = p.parse_args(argv)
    global ZMX_MODE
    ZMX_MODE = a.zmx

    def items():
        for q in a.queries:
            try:
                res = search(q, a.first, max_items=a.max_items)
            except Exception as e:  # noqa: BLE001 - e.g. offline cache miss; go on with the rest
                print(f"[{q}] search failed: {str(e)[:120]}", file=sys.stderr, flush=True)
                continue
            print(f"[{q}] {len(res)} listings", file=sys.stderr, flush=True)
            for it in res:
                yield it["code"], _thunk(it)
    run("thorlabs", items(), verbose=a.verbose, dry_run=a.dry_run)

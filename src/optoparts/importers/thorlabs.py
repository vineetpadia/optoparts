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

from .. import http, materials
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


def find_materials(txt: str) -> list[str]:
    """Glass/crystal names in order of appearance, resolved against the materials DB."""
    found: list[tuple[int, str]] = []
    up = txt.upper()
    for c in _CRYSTALS:
        for m in re.finditer(r"\b" + re.escape(c) + r"\b", up):
            found.append((m.start(), c))
    for m in re.finditer(r"(?<![\w-])([A-Z]{1,4}-?[A-Z]*\d+[A-Z0-9]*)(?![\w-])", up):
        tok = m.group(1)
        if ((len(tok) >= 4 or tok in _SHORT_GLASSES) and re.match(r"[A-Z]", tok)
                and materials.resolve(tok)):
            found.append((m.start(), tok))
    found.sort()
    out: list[str] = []
    for pos, name in found:
        # drop sub-matches inside "UV FUSED SILICA"
        if name == "FUSED SILICA" and any(n == "UV FUSED SILICA" and abs(p - pos) <= 3 for p, n in found):
            continue
        canon = materials.get(name).name if materials.resolve(name) else name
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
    m = re.search(r"Ø\s*(\d+(?:\.\d+)?)\s*mm", title)
    return float(m.group(1)) if m else None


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
    toks = [[(m.group(1), m.group(2), m.span(2)) for m in
             re.finditer(r"(?<![\w.])(R?)(\d+\.\d+)(?![\w.])", ln)] for ln in lines]
    vals = []
    for i, row in enumerate(toks):
        for r, v, span in row:
            if r:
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
    m = re.search(r"(?:ARC|AR-Coating|AR Coating)\s*:?\s*" + _NUM + r"\s*(nm|µm)?\s*-\s*" + _NUM +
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
    t = title.lower()
    for key, name in [("plano-convex", "plano-convex"), ("plano-concave", "plano-concave"),
                      ("bi-convex", "bi-convex"), ("bi-concave", "bi-concave"),
                      ("positive meniscus", "positive-meniscus"), ("negative meniscus", "negative-meniscus"),
                      ("achromat", "achromatic-doublet")]:
        if key in t:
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


def design_wavelength(txt: str) -> float | None:
    m = re.search(r"FOCAL LENGTH[^\n]*?\bAT\s*" + _NUM + r"\s*nm", txt, re.I)
    if m:
        return float(m.group(1))
    line = re.search(r"DESIGN WAVELENGTHS?\s*:?([^\n]*)", txt, re.I)
    if not line:
        return None
    wls = [float(x) for x in re.findall(_NUM + r"\s*nm", line.group(1))]
    if not wls:
        return None
    if 587.6 in wls:
        return 587.6
    return sorted(wls)[len(wls) // 2]


def _candidates(lens_type: str, radii: list[float], thick: list[float], glasses: list[str]):
    """Yield candidate surface lists for the given lens type."""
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
            for s1, s2, s3 in signs:
                for t1, t2 in itertools.permutations(thick, 2):
                    yield [Surface(radius_mm=s1 * R1, thickness_mm=t1, material=glasses[0]),
                           Surface(radius_mm=s2 * R2, thickness_mm=t2, material=glasses[1]),
                           Surface(radius_mm=None if R3 is None else s3 * R3, thickness_mm=0, material="AIR")]


def solve_lens(lens_type: str, radii, thick, glasses, efl, bfl, wl, diameter,
               efl_tol=0.015, bfl_tol=0.03):
    """Return (surfaces, check) for the unique candidate matching stated EFL/BFL, else raise."""
    matches = []
    for surfs in _candidates(lens_type, radii, thick, glasses):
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
        et_hits = _edge_hits(surfs, thick, diameter)
        matches.append((-et_hits, score, surfs, e, b))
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
                     "edge_thickness_dims_matched": -best[0],
                     "wavelength_nm": wl, "candidates_tested": "exhaustive", "passed": True}


def _edge_hits(surfs: list[Surface], dims: list[float], diameter: float, tol: float = 0.12) -> int:
    """How many elements' computed edge thickness matches a dimension printed on the drawing."""
    r = diameter / 2
    hits = 0
    for a, b in zip(surfs, surfs[1:]):
        et = a.thickness_mm - _sag(a.radius_mm, r) + _sag(b.radius_mm, r)
        if any(abs(et - v) <= tol and v != a.thickness_mm for v in dims):
            hits += 1
    return hits


def parse_lens(item: dict, txt: str) -> tuple[LensSpec, Coating, dict]:
    title = _desc(item).get("Title") or ""
    lt = lens_type_from_title(title)
    if lt == "achromatic-doublet" and "air-spaced" in (title + " " + " ".join(breadcrumb(item))).lower():
        lt = None  # no radii on these drawings; the cemented-doublet model does not apply
    if lt is None:
        raise ValueError(f"unsupported lens type: {title}")
    # "mm?": some drawings misprint "f=35.1m"; harmless, since the value must still be
    # reproduced by the ray trace (a true metre value would simply fail verification).
    efl = _field(txt, r"FOCAL LENGTH\s*:?\s*f?\s*=?\s*(-?\d+(?:\.\d+)?)\s*mm?\b")
    bfl = _field(txt, r"BACK FOCAL LENGTH[^:]*:\s*(?:bf\s*=\s*)?(-?\d+(?:\.\d+)?)\s*mm")
    wl = design_wavelength(txt)
    if efl is None or wl is None:
        raise ValueError("drawing lacks focal length or design wavelength")
    if lt in ("plano-concave", "bi-concave", "negative-meniscus") and efl > 0:
        efl = -efl
    if bfl is not None and efl < 0 and bfl > 0:
        bfl = -bfl
    diameter = diameter_from_title(title)
    if diameter is None:
        raise ValueError("cannot determine diameter")
    figure = drawing_area(txt)
    mm = _mm_values(figure)
    radii = _radii(figure)
    p_len, p_rad = _paired_dims(txt)
    mm += [v for v in p_len if v not in mm]
    radii += [v for v in p_rad if v not in radii]
    glasses = find_materials(txt)
    if not glasses:
        raise ValueError("no recognised material on drawing")
    thick = sorted({v for v in mm if v < diameter and v not in radii and v > 0.2})
    surfaces, check = solve_lens(lt, radii, thick, glasses, efl, bfl, wl, diameter)
    ca = _field(txt, r"CLEAR APERTURE\s*:?\s*>\s*" + _NUM + r"\s*mm")
    kind, bands = coating_from_title(title)
    coating = Coating(kind=kind, bands=bands,
                      text=(re.search(r"COATING(?:\s*\(S\d\))?\s*:([^\n]*)", txt) or [None, None])[1])
    if coating.text:
        coating.text = coating.text.strip()
    spec = LensSpec(lens_type=lt, diameter_mm=diameter, efl_mm=efl, bfl_mm=bfl, design_wavelength_nm=wl,
                    surfaces=surfaces, clear_aperture_mm=ca, materials=glasses[:2 if lt == "achromatic-doublet" else 1])
    return spec, coating, {"prescription": check}


def parse_mirror(item: dict, txt: str) -> tuple[MirrorSpec, Coating, dict]:
    title = _desc(item).get("Title") or ""
    t = title.lower()
    shape = "concave" if "concave" in t else "convex" if "convex" in t else "flat"
    if any(w in t for w in ("parabolic", "elliptical", "d-shaped", "right-angle", "prism", "cylindrical")):
        raise ValueError(f"unsupported mirror geometry: {title}")
    # Dimensions come from the figure (tolerances in the notes, e.g. "+0.0mm/-0.1mm", are not
    # dimensions), plus mm/inch label pairs that pdftotext placed beside the notes.
    figure = drawing_area(txt)
    radii, mm = _radii(figure), _mm_values(figure)
    if not mm:
        radii, mm = _radii(txt), _mm_values(txt)
    p_len, p_rad = _paired_dims(txt)
    mm += [v for v in p_len if v not in mm]
    radii += [v for v in p_rad if v not in radii]
    diameter = diameter_from_title(title)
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
        m = re.search(r"(R[\w ]*?)\s*([<>])\s*" + _NUM + r"\s*%\s*OVER (?:THE )?WAVELENGTH RANGE", txt, re.I)
        tb = band_from_title(title)
        if m and tb:
            bands = [CoatingBand(min_nm=tb[0], max_nm=tb[1],
                                 spec=re.sub(r"\s*and\s*", "&", m.group(1).strip(), flags=re.I) + f"{m.group(2)}{m.group(3)}%")]
    if not bands:
        raise ValueError("no reflectance bands on drawing")
    aoi = re.search(r"AOI\s*:?\s*" + _NUM + r"\s*(?:°|DEG)?\s*(?:TO|-)\s*" + _NUM, txt, re.I)
    ctext = re.search(r"COATING(?:\s*\(S\d\))?\s*:\s*([^\n]*)", txt)
    kind = ctext.group(1).strip().split("  ")[0].lower().replace(" ", "-") if ctext else "unknown"
    acc = re.search(r"(?:SURFACE ACCURACY|SURFACE FLATNESS)[^:]*:\s*(λ/\d+)", txt)
    subs = find_materials(txt)
    ca = _field(txt, r"CLEAR APERTURE\s*:?\s*>\s*" + _NUM + r"\s*mm")
    spec = MirrorSpec(shape=shape, diameter_mm=diameter, roc_mm=roc, efl_mm=roc / 2 if roc else None,
                      thickness_mm=min(thick_c) if thick_c else None, substrate=subs[0] if subs else None,
                      surface_accuracy=acc.group(1) if acc else None, clear_aperture_mm=ca)
    coating = Coating(kind=kind, bands=bands,
                      aoi_deg=(float(aoi.group(1)), float(aoi.group(2))) if aoi else None,
                      text=re.split(r"\s{3,}", ctext.group(1).strip())[0] if ctext else None)
    return spec, coating, checks


# ------------------------------------------------------------------ main entry

def import_item(item: dict) -> Part:
    cat = classify(item)
    if cat is None:
        raise ValueError("not a supported lens/mirror listing")
    offer = make_offer(item)  # raises for quote-only / non-buyable
    dt = drawing_text(item)
    if dt is None:
        raise ValueError("no CAD drawing available")
    txt, durl = dt
    d = _desc(item)
    if cat == "lens":
        spec, coating, checks = parse_lens(item, txt)
        kw = {"lens": spec}
    else:
        spec, coating, checks = parse_mirror(item, txt)
        kw = {"mirror": spec}
    crumbs = breadcrumb(item)
    t = now()
    return Part(id=f"thorlabs:{item['code']}", vendor="thorlabs", part_number=item["code"],
                title=d.get("Title") or item["code"], category=cat,
                family=crumbs[0] if crumbs else None, offer=offer, coating=coating, checks=checks,
                sources=[Source(kind="storefront-api", url=offer.url, retrieved_at=t),
                         Source(kind="drawing-pdf", url=durl.split("?")[0], retrieved_at=t)], **kw)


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
    a = p.parse_args(argv)

    def items():
        for q in a.queries:
            res = search(q, a.first, max_items=a.max_items)
            print(f"[{q}] {len(res)} listings", file=sys.stderr, flush=True)
            for it in res:
                yield it["code"], _thunk(it)
    run("thorlabs", items(), verbose=a.verbose, dry_run=a.dry_run)

"""OptoSigma (US store, www.optosigma.com/us_en/) importer.

* Discovery: the store's XML sitemap (one request), filtered to lens/mirror pages; category
  pages found there contribute the family links on their first page (no sort/filter queries).
* Data: each family is a Magento "grouped product" page whose static HTML table has one row
  per SKU with price, delivery, an add-to-cart form and a spec sub-table (material, design
  wavelength, f, fb, r, tc, te, diameter, coating ...).
* Price: the row's final price in USD; rows without a positive price or without an
  add-to-cart form (request-a-quote) are skipped.
* Geometry: lens prescriptions are accepted only if the ray tracer reproduces the stated
  focal length AND back focal length (same tolerances as the Thorlabs importer). Curved
  mirrors: stated ROC must be consistent with the stated focal length (f = R/2) when given.
* Politeness: robots.txt is fetched and every URL is checked against it before fetching;
  >= 10 s between requests (shared limiter in optoparts.http).
"""
from __future__ import annotations

import html
import re
import sys
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse

from .. import http, materials
from ..optics import Surf, trace
from ..schema import Coating, CoatingBand, LensSpec, MirrorSpec, Offer, Part, Source, Surface
from .base import Skip

HOST = "www.optosigma.com"
SITE = f"https://{HOST}"
STORE = f"{SITE}/us_en/"
SITEMAP = f"{SITE}/pub/media/sitemap/sitemap.xml"
ROBOTS = f"{SITE}/robots.txt"
http.HOST_DELAYS[HOST] = max(http.HOST_DELAYS.get(HOST, 0.0), 10.0)

PAGE_MAX_AGE_S = 24 * 3600          # prices
SITEMAP_MAX_AGE_S = 7 * 24 * 3600
CURRENCY = "USD"


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


# ------------------------------------------------------------------ robots.txt

def parse_robots(txt: str, agent: str = "optoparts") -> list[tuple[bool, str]]:
    """Rules (allow?, pattern) of the group matching `agent` (else '*')."""
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    cur_agents: list[str] = []
    cur_rules: list[tuple[bool, str]] = []
    last_was_agent = False
    for raw in txt.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            if not last_was_agent and (cur_agents or cur_rules):
                groups.append((cur_agents, cur_rules))
                cur_agents, cur_rules = [], []
            cur_agents.append(v.lower())
            last_was_agent = True
        elif k in ("allow", "disallow"):
            last_was_agent = False
            if v:
                cur_rules.append((k == "allow", html.unescape(v)))
        else:
            last_was_agent = False
    if cur_agents or cur_rules:
        groups.append((cur_agents, cur_rules))
    agent = agent.lower()
    for agents, rules in groups:
        if any(a != "*" and a in agent for a in agents):
            return rules
    for agents, rules in groups:
        if "*" in agents:
            return rules
    return []


def _rule_regex(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    rx = "".join(".*" if c == "*" else re.escape(c) for c in body)
    return re.compile(rx + ("$" if anchored else ""))


def robots_allowed(url: str, rules: list[tuple[bool, str]]) -> bool:
    """Google semantics: the longest matching rule wins; Allow wins ties."""
    u = urlparse(url)
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    best: tuple[int, bool] | None = None
    for allow, pat in rules:
        if _rule_regex(pat).match(path):
            cand = (len(pat), allow)
            if best is None or cand[0] > best[0] or (cand[0] == best[0] and allow):
                best = cand
    return True if best is None else best[1]


_RULES: list[tuple[bool, str]] | None = None


def get(url: str, max_age_s: float | None = PAGE_MAX_AGE_S) -> str:
    """Fetch a store page after checking robots.txt."""
    global _RULES
    if _RULES is None:
        _RULES = parse_robots(http.fetch(ROBOTS, max_age_s=24 * 3600).decode("utf-8", "replace"),
                              http.USER_AGENT)
    if urlparse(url).netloc != HOST or not robots_allowed(url, _RULES):
        raise Skip(f"disallowed by robots.txt: {url}")
    return http.fetch(url, max_age_s=max_age_s).decode("utf-8", "replace")


# ------------------------------------------------------------------ discovery

# Pages whose products are out of scope (geometry the schema/tracer cannot represent, or not
# optics at all). Matched against the URL path.
EXCLUDE = [
    (r"mount|holder|positioner|adapter|adaptor|cage|base-?plate|plates-for|lens-paper|insert",
     "not an optic (mount/accessory)"),
    (r"objective|tube-lens|zoom|rear-converter|front-converter|focusing-lenses-for-fiber",
     "out of scope: objective/assembly"),
    (r"beam-expander|optical-assemblies|airy-shaper|f-theta|fi-lenses", "out of scope: lens assembly"),
    (r"cylindrical", "out of scope: cylindrical lens"),
    (r"aspher|collimating-lens", "out of scope: asphere"),
    (r"fresnel|fly-eye|micro-lens|micro-sphere|ball-lens|rod-lens|lenses-rodb|lenses-slm|lenses-fel",
     "out of scope: fresnel/fly-eye/micro/rod/ball lens"),
    (r"parabol|ellipsoid|off-axis|oap", "out of scope: aspheric mirror"),
    (r"half-mirror|beamsplitter|dichroic|cold-mirror|filters", "out of scope: beamsplitter/filter"),
    (r"faraday|fiber", "out of scope: fiber optics"),
]
INCLUDE = re.compile(r"/us_en/(?:products/)?optics/(?:lenses|mirrors|windows-substrates/concave)"
                     r"|/us_en/[^/]*(?:lens|mirror)[^/]*$", re.I)


def exclusion_reason(url: str) -> str | None:
    path = urlparse(url).path.lower()
    for pat, why in EXCLUDE:
        if re.search(pat, path):
            return why
    return None


def sitemap_urls() -> list[str]:
    xml = get(SITEMAP, max_age_s=SITEMAP_MAX_AGE_S)
    out = []
    for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml):
        u = html.unescape(u)
        if u.startswith(STORE) and INCLUDE.search(urlparse(u).path) and u not in out:
            out.append(u)
    return out


def is_family_page(page: str) -> bool:
    return 'id="super-product-table"' in page


def category_links(page: str) -> list[str]:
    """Product links on the first page of a category listing."""
    out = []
    for u in re.findall(r'class="product-item-link"\s*href="([^"]+)"', page):
        u = html.unescape(u)
        if u.startswith(STORE) and "?" not in u and u not in out:
            out.append(u)
    return out


# ------------------------------------------------------------------ family page parsing

def _text(s: str) -> str:
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def page_title(page: str) -> str:
    m = re.search(r'<h1[^>]*class="page-title"[^>]*>(.*?)</h1>', page, re.S)
    if not m:
        m = re.search(r"<title>(.*?)</title>", page, re.S)
    return _text(m.group(1)) if m else ""


def family_sku(page: str) -> str | None:
    m = re.search(r'<div class="value"[^>]*>\s*([^<]+?)\s*</div>', page)
    return html.unescape(m.group(1)) if m else None


def parse_family(page: str) -> list[dict]:
    """Rows of the grouped-product table: sku, url, price, delivery, cart, specs{label: value}."""
    m = re.search(r'<table class="grouped-items" id="super-product-table"', page)
    if not m:
        return []
    depth, end = 0, len(page)
    for t in re.finditer(r"<(/?)table\b", page[m.start():]):
        depth += -1 if t.group(1) else 1
        if depth == 0:
            end = m.start() + t.end()
            break
    body = page[m.start():end]
    rows = []
    chunks = re.split(r'<tr class="grouped-item"', body)[1:]
    for ch in chunks:
        attrs = dict(re.findall(r'\s(data-[\w-]+)="([^"]*)"', ch.split(">", 1)[0]))
        link = re.search(r'<a href="(https?://[^"]+)" class="link">\s*([^<]+?)\s*</a>', ch)
        prices = [float(x) for x in re.findall(r'data-price-amount="([\d.]+)"', ch)]
        specs = {}
        for lab, val in re.findall(r'<th class="col label" scope="row">(.*?)</th>\s*'
                                   r'<td class="col data"[^>]*>(.*?)</td>', ch, re.S):
            specs[_norm_label(_text(html.unescape(lab)))] = _text(val)
        rows.append({
            "sku": html.unescape(link.group(2)) if link else None,
            "url": html.unescape(link.group(1)) if link else None,
            "price": prices[0] if prices else _float(attrs.get("data-price")),
            "data_price": _float(attrs.get("data-price")),
            "delivery": attrs.get("data-delivery"),
            "cart": bool(re.search(r'action="[^"]*/checkout/cart/add/', ch)),
            "quote": bool(re.search(r"amasty_quote|add to quote|request a quote|tocart-quote", ch, re.I)),
            "specs": specs,
        })
    return rows


def _float(s) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _norm_label(lab: str) -> str:
    return re.sub(r"\s+", " ", lab).strip().lower()


def discover(log=lambda *a: None) -> tuple[list[str], dict[str, str]]:
    """(family page URLs, {excluded URL: reason}). Category pages from the sitemap are opened
    once to pick up family links that the sitemap does not list."""
    families: list[str] = []
    excluded: dict[str, str] = {}
    queue = sitemap_urls()
    seen: set[str] = set()
    while queue:
        u = queue.pop(0)
        if u in seen:
            continue
        seen.add(u)
        why = exclusion_reason(u)
        if why:
            excluded[u] = why
            continue
        try:
            page = get(u)
        except Skip as e:
            excluded[u] = str(e)
            continue
        except Exception as e:  # noqa: BLE001
            excluded[u] = f"fetch failed: {type(e).__name__}: {e}"[:120]
            continue
        if is_family_page(page):
            families.append(u)
            log(f"family   {u}")
        else:
            new = [x for x in category_links(page) if x not in seen and x not in queue]
            log(f"category {u} (+{len(new)} links)")
            queue += new
    return families, excluded


# ------------------------------------------------------------------ value parsing

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    for a in "−–—":
        s = s.replace(a, "-")
    return re.sub(r"\s+", " ", s).strip()


def mm_value(s: str | None) -> float | None:
    """A single length in mm ('φ25.4mm', '-53.09 mm'); None for anything else (ranges, text)."""
    if s is None:
        return None
    m = re.fullmatch(r"[φΦøØ]?\s*(-?\d+(?:\.\d+)?)\s*mm", norm(s))
    return float(m.group(1)) if m else None


def wavelengths_nm(s: str | None) -> list[float]:
    out = []
    for v, u in re.findall(r"(\d+(?:\.\d+)?)\s*(nm|μm|µm|um)\b", norm(s or "")):
        out.append(float(v) * (1.0 if u == "nm" else 1000.0))
    return out


def resolve_material(s: str | None) -> str | None:
    """Canonical material name for a vendor material string, else None."""
    s = norm(s or "")
    if not s:
        return None
    base = re.sub(r"\([^)]*\)", "", s).strip()
    cands = [s, *re.findall(r"\(([^)]+)\)", s), base,
             re.sub(r"\b(?:optical|single|crystal|glass)\b|\bfor\b.*$", "", base, flags=re.I).strip()]
    for c in cands:
        if c and materials.resolve(c):
            return materials.get(c).name
    return None


def spec(row: dict, *prefixes: str) -> str | None:
    """First spec value whose (normalised) label starts with one of the prefixes."""
    for p in prefixes:
        for k, v in row["specs"].items():
            if norm(k).startswith(p):
                return norm(v)
    return None


def fraction_of_diameter(s: str | None, diameter: float) -> float | None:
    s = norm(s or "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*% of the diameter", s, re.I)
    if m:
        return round(diameter * float(m.group(1)) / 100, 3)
    return mm_value(s)


# ------------------------------------------------------------------ classification

LENS_TYPES = [(r"plano[- ]?convex", "plano-convex"), (r"plano[- ]?concave", "plano-concave"),
              (r"bi[- ]?convex", "bi-convex"), (r"bi[- ]?concave", "bi-concave"),
              (r"meniscus", "meniscus"), (r"achromat|doublet", "achromatic-doublet")]


def classify_family(title: str, url: str) -> tuple[str, str | None]:
    """('lens', lens_type) | ('mirror', shape) | ('other', None) from family title and URL."""
    t = norm(title).lower() + " " + urlparse(url).path.lower()
    if "mirror" in t and "lens" not in t:
        if re.search(r"parabol|ellips|off-axis|cylind", t):
            return "other", None
        shape = "concave" if "concave" in t else "convex" if "convex" in t else "flat"
        return "mirror", shape
    if "lens" in t or "achromat" in t or "doublet" in t:
        if re.search(r"cylind|aspher|fresnel|fly-eye|rod|ball|micro|f-theta|air gap", t):
            return "other", None
        for pat, name in LENS_TYPES:
            if re.search(pat, t):
                return "lens", name
        return "lens", None
    return "other", None


# ------------------------------------------------------------------ offers

def make_offer(row: dict) -> Offer:
    price = row.get("price")
    if not row.get("sku") or not row.get("url"):
        raise Skip("row without SKU/product link")
    if not price or price <= 0 or not row.get("cart"):
        raise Skip("no online price / request-a-quote only")
    if row.get("data_price") is not None and abs(row["data_price"] - price) > 0.005:
        raise Skip("inconsistent prices in table row")
    return Offer(vendor="optosigma", sku=row["sku"], url=row["url"], currency=CURRENCY,
                 unit_price=price, buyable=True,
                 in_stock=(row.get("delivery") or "").strip().lower() == "in stock",
                 retrieved_at=now())


# ------------------------------------------------------------------ geometry verification

EFL_TOL = 0.015       # relative, as for Thorlabs
BFL_TOL = 0.03        # relative, floor 0.3 mm


def efl_bfl(surfaces: list[Surface], wl: float, diameter: float) -> tuple[float, float]:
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


def sag(R: float | None, r: float) -> float:
    if R is None:
        return 0.0
    if abs(R) <= r:
        return float("nan")
    return R - (1 if R > 0 else -1) * (R * R - r * r) ** 0.5


def edge_thickness(surfaces: list[Surface], diameter: float) -> float:
    a, b = surfaces[0], surfaces[1]
    return a.thickness_mm - sag(a.radius_mm, diameter / 2) + sag(b.radius_mm, diameter / 2)


def flip(surfaces: list[Surface]) -> list[Surface]:
    a, b = surfaces
    return [Surface(radius_mm=None if b.radius_mm is None else -b.radius_mm,
                    thickness_mm=a.thickness_mm, material=a.material),
            Surface(radius_mm=None if a.radius_mm is None else -a.radius_mm,
                    thickness_mm=0, material="AIR")]


def singlet(lens_type: str, r: float, tc: float, glass: str) -> list[Surface]:
    """Reference orientation (curved side first for plano lenses); symmetric bi-lenses."""
    R = abs(r)
    first, second = {"plano-convex": (R, None), "plano-concave": (-R, None),
                     "bi-convex": (R, -R), "bi-concave": (-R, R)}[lens_type]
    return [Surface(radius_mm=first, thickness_mm=tc, material=glass),
            Surface(radius_mm=second, thickness_mm=0, material="AIR")]


def edge_to_centre(lens_type: str, r: float, te: float, diameter: float) -> float | None:
    """Centre thickness of the reference-orientation singlet with edge thickness te."""
    s = singlet(lens_type, r, 0.0, "AIR")
    h = diameter / 2
    tc = te + sag(s[0].radius_mm, h) - sag(s[1].radius_mm, h)
    return round(tc, 4) if tc == tc and tc > 0 else None


def verify_singlet(lens_type, r, tc, glass, efl, bfl, wl, diameter) -> tuple[list[Surface], dict]:
    """Trace the stated prescription; accept only if stated EFL and BFL are reproduced.
    The stated BFL may refer to either orientation of a plano lens; the matching orientation
    is recorded. Raises Skip otherwise."""
    surfs = singlet(lens_type, r, tc, glass)
    et = edge_thickness(surfs, diameter)
    if not et >= 0.2:  # also NaN (radius smaller than the semi-diameter)
        raise Skip("stated geometry is not physical (edge thickness <= 0.2 mm)")
    orientations = [("reference", surfs)]
    if lens_type in ("plano-convex", "plano-concave"):
        orientations.append(("flat side first", flip(surfs)))
    tried = []
    for name, s in orientations:
        e, b = efl_bfl(s, wl, diameter)
        tried.append((e, b))
        if abs(e - efl) <= EFL_TOL * abs(efl) and abs(b - bfl) <= max(BFL_TOL * abs(bfl), 0.3):
            return surfs, {"efl_stated_mm": efl, "efl_traced_mm": round(float(e), 3),
                           "bfl_stated_mm": bfl, "bfl_traced_mm": round(float(b), 3),
                           "bfl_orientation": name, "wavelength_nm": wl,
                           "edge_thickness_computed_mm": round(et, 3),
                           "source": "vendor table (r, tc, material)", "passed": True}
    e, b = tried[0]
    if abs(e - efl) > EFL_TOL * abs(efl):
        raise Skip("traced EFL does not reproduce stated f")
    raise Skip("traced BFL does not reproduce stated fb")


# ------------------------------------------------------------------ coatings

def lens_coating(row: dict) -> Coating:
    text = spec(row, "coating")
    ar = spec(row, "wavelength range of antireflection", "wavelength range")
    if re.fullmatch(r"uncoated", text or ar or "", re.I):
        return Coating(kind="uncoated", text=text)
    bands = []
    rng = _band(ar) or _band(text)
    if rng:
        bands = [CoatingBand(min_nm=rng[0], max_nm=rng[1], spec="AR")]
    kind = "broadband-AR" if rng and rng[1] > rng[0] else "AR" if text else "unknown"
    return Coating(kind=kind, bands=bands, text=text)


def _band(s: str | None) -> tuple[float, float] | None:
    s = norm(s or "").replace("～", "-").replace("~", "-")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(nm|μm|µm|um)?\s*-\s*(\d+(?:\.\d+)?)\s*(nm|μm|µm|um)", s)
    if m:
        f_hi = 1.0 if m.group(4) == "nm" else 1000.0
        f_lo = (1.0 if m.group(2) == "nm" else 1000.0) if m.group(2) else f_hi
        return float(m.group(1)) * f_lo, float(m.group(3)) * f_hi
    return None


def parse_aoi(s: str) -> tuple[float, float] | None:
    """'45°±3°' -> (42, 48); '0° - 20°' -> (0, 20); '0°' -> (0, 0)."""
    s = norm(s)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*°\s*±\s*(\d+(?:\.\d+)?)\s*°?", s)
    if m:
        c, d = float(m.group(1)), float(m.group(2))
        return (max(c - d, 0.0), c + d)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*°?\s*(?:-|to)\s*(\d+(?:\.\d+)?)\s*°", s)
    if m:
        return (float(m.group(1)), float(m.group(2)))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*°", s)
    if m:
        return (float(m.group(1)), float(m.group(1)))
    return None


def mirror_coating(row: dict) -> Coating:
    text = spec(row, "coating")
    t = (text or "").lower()
    if re.search(r"\bal\b|alumin", t):
        kind = "protected-aluminum" if re.search(r"mgf|sio|protect|dielectric", t) else "aluminum"
    elif re.search(r"\bag\b|silver", t):
        kind = "protected-silver"
    elif re.search(r"\bau\b|gold", t):
        kind = "gold" if not re.search(r"protect|dielectric|sio", t) else "protected-gold"
    elif "dielectric" in t:
        kind = "dielectric"
    else:
        kind = "unknown"
    bands: list[CoatingBand] = []
    refl = spec(row, "reflectance")
    rng = spec(row, "wavelength range", "wavelength", "design wavelength")
    rspec = None
    if refl:
        m = re.search(r"([<>≧≥=]*)\s*(?:ave\.?\s*)?(\d+(?:\.\d+)?)\s*%", norm(refl), re.I)
        if m:
            rspec = f"R{'avg' if 'ave' in refl.lower() else ''}>{m.group(2)}%"
    band = _band(refl) or _band(rng)
    if band is None:
        wls = wavelengths_nm(rng)
        if len(wls) >= 1:
            bands = [CoatingBand(min_nm=w, max_nm=w, spec=rspec or "HR") for w in wls]
    else:
        bands = [CoatingBand(min_nm=band[0], max_nm=band[1], spec=rspec or "HR")]
    aoi = None
    a = spec(row, "incident angle", "angle of incidence")
    if a:
        aoi = parse_aoi(a)
    return Coating(kind=kind, bands=bands, aoi_deg=aoi, text=text)


# ------------------------------------------------------------------ row -> Part

def lens_part(row: dict, fam: dict, lens_type: str | None) -> Part:
    if spec(row, "material of frame"):
        raise Skip("mounted lens / lens assembly (has a frame)")
    shape = (spec(row, "shape type", "lens type") or "").lower()
    for pat, name in LENS_TYPES:
        if shape and re.search(pat, shape):
            lens_type = name
            break
    if lens_type is None:
        raise Skip("lens type not determinable from family")
    if lens_type == "achromatic-doublet":
        raise Skip("doublet radii not published in table (cannot verify prescription)")
    if lens_type == "meniscus":
        raise Skip("meniscus radii not published in table (cannot verify prescription)")
    diameter = mm_value(spec(row, "diameter"))
    efl = mm_value(spec(row, "focal length f", "focal length"))
    bfl = mm_value(spec(row, "back focal length"))
    tc = mm_value(spec(row, "center thickness"))
    te = mm_value(spec(row, "edge thickness"))
    rads = [k for k in row["specs"] if norm(k).startswith("radius of curvature")]
    if len(rads) > 1:
        raise Skip("several radii stated for a singlet type (ambiguous)")
    r = mm_value(row["specs"][rads[0]]) if rads else None
    if r is None:
        raise Skip("no radius of curvature stated")
    tc_from_te = False
    if tc is None and te is not None and diameter is not None:
        # centre thickness from the stated edge thickness and radius (pure geometry)
        tc = edge_to_centre(lens_type, r, te, diameter)
        tc_from_te = tc is not None
    if diameter is None or efl is None or tc is None:
        raise Skip("missing diameter, focal length or thickness")
    if bfl is None:
        raise Skip("no back focal length stated (cannot verify)")
    wls = wavelengths_nm(spec(row, "design wavelength"))
    if len(set(wls)) != 1:
        raise Skip("design wavelength missing or ambiguous")
    wl = wls[0]
    glass = resolve_material(spec(row, "material"))
    if glass is None:
        raise Skip(f"unknown material: {spec(row, 'material')}"[:80])
    if lens_type in ("plano-concave", "bi-concave"):
        efl, bfl = -abs(efl), -abs(bfl)
    try:
        surfaces, check = verify_singlet(lens_type, r, tc, glass, efl, bfl, wl, diameter)
    except ValueError as e:
        if isinstance(e, Skip):
            raise
        raise Skip(f"trace failed: {e}"[:80]) from e
    if te is not None:
        check["edge_thickness_stated_mm"] = te
    if tc_from_te:
        check["source"] = "vendor table (r, te, material); tc computed from te and r"
    spec_ = LensSpec(lens_type=lens_type, diameter_mm=diameter, efl_mm=efl, bfl_mm=bfl,
                     design_wavelength_nm=wl, surfaces=surfaces,
                     clear_aperture_mm=fraction_of_diameter(spec(row, "clear aperture"), diameter),
                     edge_thickness_mm=te, materials=[glass])
    title = f"{fam['title']}, Ø{diameter:g} mm, f={efl:g} mm"
    return _part(row, fam, title, "lens", lens_coating(row), {"prescription": check}, lens=spec_)


def mirror_part(row: dict, fam: dict, shape: str) -> Part:
    coat = spec(row, "coating") or ""
    if re.fullmatch(r"uncoated", coat, re.I):
        raise Skip("uncoated substrate, not a mirror")
    size = spec(row, "diameter", "optics size", "outer dimension", "size", "dimensions")
    diameter = mm_value(size)
    if diameter is None:
        raise Skip("non-circular mirror (schema stores a diameter only)" if size
                   else "no diameter stated")
    r = mm_value(spec(row, "radius of curvature", "curvature radius r"))
    f = mm_value(spec(row, "focal length"))
    checks: dict = {}
    if shape == "flat":
        if r is not None:
            raise Skip("flat-mirror family row states a radius of curvature")
        roc = None
    else:
        if r is None:
            raise Skip("curved mirror without stated radius of curvature")
        roc = abs(r)
        if f is not None:
            ok = abs(roc / 2 - abs(f)) <= 0.02 * abs(f)
            checks["roc_vs_stated_f"] = {"roc_mm": roc, "f_stated_mm": f, "passed": ok}
            if not ok:
                raise Skip("stated ROC inconsistent with stated focal length")
        if roc <= diameter / 2:
            raise Skip("stated geometry is not physical (ROC <= semi-diameter)")
    thick = mm_value(spec(row, "thickness t", "center thickness", "thickness"))
    sub_raw = spec(row, "material")
    acc = spec(row, "surface flatness", "spherical surface accuracy", "surface accuracy")
    m = MirrorSpec(shape=shape, diameter_mm=diameter, roc_mm=roc, efl_mm=roc / 2 if roc else None,
                   thickness_mm=thick, substrate=resolve_material(sub_raw) or sub_raw,
                   surface_accuracy=acc,
                   clear_aperture_mm=fraction_of_diameter(spec(row, "clear aperture"), diameter))
    title = f"{fam['title']}, Ø{diameter:g} mm" + (f", R={roc:g} mm" if roc else "")
    return _part(row, fam, title, "mirror", mirror_coating(row), checks, mirror=m)


def _part(row, fam, title, category, coating, checks, **kw) -> Part:
    offer = make_offer(row)
    t = now()
    return Part(id=f"optosigma:{row['sku']}", vendor="optosigma", part_number=row["sku"],
                title=title, category=category, family=fam["title"], offer=offer, coating=coating,
                checks=checks,
                sources=[Source(kind="storefront-api", url=fam["url"], retrieved_at=t),
                         Source(kind="storefront-api", url=row["url"], retrieved_at=t)], **kw)


def import_row(row: dict, fam: dict) -> Part | None:
    make_offer(row)  # quote-only rows are skipped before anything else
    cat, sub = fam["category"], fam["subtype"]
    if cat == "lens":
        return lens_part(row, fam, sub)
    if cat == "mirror":
        return mirror_part(row, fam, sub)
    raise Skip(f"unsupported family: {fam['title']}"[:80])


# ------------------------------------------------------------------ CLI

def family_info(url: str, page: str) -> dict:
    title = page_title(page)
    cat, sub = classify_family(title, url)
    return {"url": url, "title": title, "sku": family_sku(page), "category": cat, "subtype": sub}


def _raise(msg: str):
    def go():
        raise Skip(msg)
    return go


def _row_thunk(row: dict, fam: dict):
    return lambda: import_row(row, fam)


def family_items(url: str, log=lambda *a: None):
    """(key, thunk) pairs for every row of one family page."""
    why = exclusion_reason(url)
    if why:
        yield f"family:{url}", _raise(why)
        return
    try:
        page = get(url)
    except Exception as e:  # noqa: BLE001
        yield f"family:{url}", _raise(f"family page not fetched: {e}"[:100])
        return
    if not is_family_page(page):
        yield f"family:{url}", _raise("not a family (grouped product) page")
        return
    fam = family_info(url, page)
    rows = parse_family(page)
    log(f"[{fam['sku']}] {fam['title']}: {len(rows)} rows ({fam['category']}/{fam['subtype']})")
    if fam["category"] == "other":
        yield f"family:{url}", _raise(f"unsupported family: {fam['title']}"[:100])
        return
    for i, row in enumerate(rows):
        yield row["sku"] or f"{url}#row{i}", _row_thunk(row, fam)


def cli(argv: list[str]) -> None:
    import argparse

    from .base import run
    p = argparse.ArgumentParser(prog="optoparts import optosigma")
    p.add_argument("urls", nargs="*", help="family page URLs (default: all lens/mirror families "
                                           "discovered from the sitemap)")
    p.add_argument("--match", help="only families whose URL contains this substring")
    p.add_argument("--list", action="store_true", help="only list discovered families")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)

    def log(s):
        print(s, file=sys.stderr, flush=True)

    if a.urls:
        families, excluded = list(a.urls), {}
    else:
        families, excluded = discover(log if a.verbose else (lambda *x: None))
    if a.match:
        families = [u for u in families if a.match in u]
        excluded = {u: w for u, w in excluded.items() if a.match in u}
    if a.list:
        for u in families:
            print(u)
        for u, w in excluded.items():
            print(f"# excluded ({w}): {u}")
        return

    def items():
        for u, w in excluded.items():
            yield f"family:{u}", _raise(w)
        for u in families:
            yield from family_items(u, log)
    run("optosigma", items(), verbose=a.verbose, dry_run=a.dry_run)

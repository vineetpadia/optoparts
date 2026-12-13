"""Eksma Optics (www.eksmaoptics.com) importer.

* robots.txt: ``User-agent: *  Allow: /`` (content signals search/ai-input/ai-train = yes).
  It is still fetched and checked before every request; >= 10 s between requests.
* Discovery: the XML sitemap (``/sitemaps/products-1.xml``), filtered to lens and mirror
  families by URL slug (no crawling of category pages or configurator queries).
* Offers: each family page carries a static variant table (SKU, spec columns, stock, USD
  price, add-to-cart form).  Rows without a positive price or without an add-to-cart form
  are skipped.  Volume discounts stated on the page become price tiers.
* Lens geometry: the variant page (``/v/<sku>/<id>``) states centre thickness, edge
  thickness, focal length, focal-length wavelength, material and the surface radii.  The
  prescription built from the *stated radii* is accepted only if the ray tracer reproduces
  the stated focal length and the stated edge thickness is consistent with the stated
  centre thickness and radii.  Coated variants (``<base>+AR...``) share the geometry of the
  base SKU, so only one variant page per geometry is fetched.
* Mirrors: geometry/coating straight from the family table (shape, Ø or W×H, radius,
  coating, wavelength band, reflectivity, AOI).
"""
from __future__ import annotations

import html
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from .. import http, materials
from ..schema import (Coating, CoatingBand, LensSpec, MirrorSpec, Offer, Part, PriceTier, Source,
                      Surface)
from .base import Skip
from .optosigma import edge_thickness, efl_bfl, flip, norm, parse_robots, robots_allowed

VENDOR = "eksma"
HOST = "www.eksmaoptics.com"
SITE = f"https://{HOST}"
ROBOTS = f"{SITE}/robots.txt"
SITEMAP_INDEX = f"{SITE}/sitemap.xml"
CURRENCY = "USD"   # prices shown as "$"; variant pages declare priceCurrency USD (JSON-LD)
http.HOST_DELAYS[HOST] = max(http.HOST_DELAYS.get(HOST, 0.0), 10.0)

PAGE_MAX_AGE_S = 24 * 3600
SITEMAP_MAX_AGE_S = 7 * 24 * 3600
GEOMETRY_MAX_AGE_S = 30 * 24 * 3600   # variant spec pages (geometry changes rarely)

EFL_TOL = 0.015       # relative
ET_TOL = 0.3          # mm, stated vs computed edge thickness
BFL_TOL = 0.03


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


# ------------------------------------------------------------------ polite fetching

_RULES: dict[str, list] = {}


def get(url: str, max_age_s: float | None = PAGE_MAX_AGE_S) -> str:
    host = urlparse(url).netloc
    if host != HOST:
        raise Skip(f"refusing off-site URL: {url}")
    if host not in _RULES:
        _RULES[host] = parse_robots(http.fetch(ROBOTS, max_age_s=24 * 3600).decode("utf-8", "replace"),
                                    http.USER_AGENT)
    if not robots_allowed(url, _RULES[host]):
        raise Skip(f"disallowed by robots.txt: {url}")
    return http.fetch(url, max_age_s=max_age_s).decode("utf-8", "replace")


# ------------------------------------------------------------------ discovery

LENS_RX = re.compile(r"lens", re.I)
MIRROR_RX = re.compile(r"mirror", re.I)
EXCLUDE = [
    (r"mount|adapter|positioner|holder|platform", "not an optic (mount/accessory)"),
    (r"kit", "out of scope: lens kit"),
    (r"f-theta|expander|telescope|spatial-filter", "out of scope: lens assembly"),
    (r"cylindrical", "out of scope: cylindrical lens"),
    (r"aspher|axicon|conical|top-hat", "out of scope: asphere/axicon/beam shaper"),
    (r"dichroic|beamsplitter|harmonic-separator|output-coupler", "out of scope: beamsplitter/dichroic/output coupler"),
]


def classify_slug(url: str) -> tuple[str, str | None]:
    """('lens'|'mirror'|'other', exclusion reason)."""
    slug = urlparse(url).path.lower()
    if not (LENS_RX.search(slug) or MIRROR_RX.search(slug)):
        return "other", "not a lens/mirror family"
    for pat, why in EXCLUDE:
        if re.search(pat, slug):
            return "other", why
    if MIRROR_RX.search(slug):
        return "mirror", None
    if LENS_RX.search(slug):
        return "lens", None
    return "other", "not a lens/mirror family"


def sitemap_families() -> tuple[list[tuple[str, str]], dict[str, str]]:
    idx = get(SITEMAP_INDEX, max_age_s=SITEMAP_MAX_AGE_S)
    maps = [html.unescape(u) for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", idx)]
    prod = [u for u in maps if "/sitemaps/products" in u]
    fams, excluded = [], {}
    for sm in prod:
        for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", get(sm, max_age_s=SITEMAP_MAX_AGE_S)):
            u = html.unescape(u)
            cat, why = classify_slug(u)
            if cat in ("lens", "mirror"):
                fams.append((u, cat))
            elif why != "not a lens/mirror family":
                excluded[u] = why
    return fams, excluded


# ------------------------------------------------------------------ HTML parsing

def _text(s: str) -> str:
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def page_title(page: str) -> str:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S) or re.search(r"<title>(.*?)</title>", page, re.S)
    t = _text(m.group(1)) if m else ""
    return re.sub(r"\s*\|\s*Eksma Optics\s*$", "", t)


def parse_family(page: str, base_url: str = SITE) -> dict:
    """{'columns': [...], 'rows': [...], 'tiers': [(min_qty, pct)]}."""
    cols: list[str] = []
    out = {"columns": cols, "rows": [], "tiers": parse_tiers(page)}
    tm = None
    for t in re.finditer(r"<thead>(.*?)</thead>", page, re.S):
        if "sku-cell" in t.group(1):
            tm = t
            break
    if tm is None:
        return out
    for th in re.findall(r"<th\b([^>]*)>(.*?)</th>", tm.group(1), re.S):
        attrs, body = th
        if "data-col" not in attrs:
            continue
        title = re.search(r'title="([^"]*)"', attrs)
        cols.append(_norm_title(html.unescape(title.group(1)) if title else _text(body)))
    body = page[tm.end():]
    for rm in re.finditer(r'<tr class="variants__row"(.*?)</tr>', body, re.S):
        ch = rm.group(0)
        sku = re.search(r'data-variant-sku="([^"]+)"', ch)
        link = re.search(r'class="variant-sku-link"[^>]*href="([^"]+)"', ch)
        cells = {}
        for i, v in re.findall(r'<td class="spec-col[^"]*" data-col="(\d+)">(.*?)</td>', ch, re.S):
            i = int(i)
            if i < len(cols):
                cells[cols[i]] = _text(v)
        price = re.search(r'<span class="price-info__price">\s*([^<]*?)\s*</span>', ch, re.S)
        stock = re.search(r'stock-pill[^"]*">\s*([^<]+?)\s*<', ch)
        avail = _text(" ".join(re.findall(r'<span class="avail-info__lead">(.*?)</span>', ch, re.S)))
        out["rows"].append({
            "sku": html.unescape(sku.group(1)) if sku else None,
            "url": urljoin(base_url, html.unescape(link.group(1))) if link else None,
            "cells": cells,
            "price_text": _text(price.group(1)) if price else "",
            "price": _money(price.group(1)) if price else None,
            "cart": bool(re.search(r'action="/cart_items"', ch)) and "Add to cart" in ch,
            "in_stock": bool(stock and re.search(r"\bin stock\b", stock.group(1), re.I)
                             and not re.search(r"out of stock", avail, re.I)),
            "stock_text": (stock.group(1) if stock else avail),
        })
    return out


def _norm_title(t: str) -> str:
    """'Surface 1, Wavelength 1 — Coating' -> 's1w1 coating'; 'Product — Diameter' -> 'diameter'."""
    t = norm(t)
    m = re.fullmatch(r"(.*?)\s+-\s+(.+)", t)  # norm() turns the em dash into "-"
    group, name = (m.group(1), m.group(2)) if m else ("Product", t)
    p = group_key(group)
    return (p + " " if p != "product" else "") + name.lower()


def group_key(group: str) -> str:
    """'Surface 1, Wavelength 1' -> 's1w1'; 'Surface 2' -> 's2'; anything else -> 'product'."""
    g = group.lower()
    prefix = ""
    s = re.search(r"surface\s*(\d+)", g)
    w = re.search(r"wavelength\s*(\d+)", g)
    if s:
        prefix += f"s{s.group(1)}"
    if w:
        prefix += f"w{w.group(1)}"
    return prefix or "product"


def _money(s: str) -> float | None:
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", s or "")
    return float(m.group(1).replace(",", "")) if m else None


def parse_tiers(page: str) -> list[tuple[int, float]]:
    """Volume discounts: [(min_qty, percent_off)]."""
    out = []
    for q, p in re.findall(r'volume-discount__qty">\s*(\d+)\s*(?:[–-]\s*\d+|\+)?\s*units\s*</span>\s*'
                           r'<span class="volume-discount__percent">\s*[−-]\s*(\d+(?:\.\d+)?)\s*%', page):
        out.append((int(q), float(p)))
    return out


def parse_variant(page: str) -> dict:
    """Variant spec tables -> {'product': {...}, 's1': {...}, 's1w1': {...}, 's2': {...}}, plus price."""
    groups: dict[str, dict[str, str]] = {}
    for tbl in re.findall(r'<table class="variant-specifications">(.*?)</table>', page, re.S):
        head = re.search(r'<th scope="col">(.*?)</th>', tbl, re.S)
        d = groups.setdefault(group_key(_text(head.group(1)) if head else "Product"), {})
        for lab, val in re.findall(r'<th scope="row">(.*?)</th>\s*<td>(.*?)</td>', tbl, re.S):
            d[_text(lab).lower()] = _text(val)
    price = re.search(r'variant-purchase__price-block">.*?<strong>(.*?)</strong>', page, re.S)
    cur = re.search(r'"priceCurrency"\s*:\s*"([A-Z]{3})"', page)
    sku = re.search(r'variant-purchase__sku">\s*SKU:\s*([^<]+?)\s*<', page)
    return {"groups": groups, "price": _money(price.group(1)) if price else None,
            "currency": cur.group(1) if cur else None, "sku": html.unescape(sku.group(1)) if sku else None}


# ------------------------------------------------------------------ values

def mm(s: str | None) -> float | None:
    if s is None:
        return None
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*mm", norm(s))
    return float(m.group(1)) if m else None


def nm(s: str | None) -> float | None:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(nm|µm|μm|um)", norm(s or ""))
    if not m:
        return None
    return float(m.group(1)) * (1.0 if m.group(2) == "nm" else 1000.0)


def band(s: str | None) -> tuple[float, float] | None:
    s = norm(s or "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(nm|µm|μm|um)?\s*-\s*(\d+(?:\.\d+)?)\s*(nm|µm|μm|um)", s)
    if m:
        f2 = 1.0 if m.group(4) == "nm" else 1000.0
        f1 = (1.0 if m.group(2) == "nm" else 1000.0) if m.group(2) else f2
        return float(m.group(1)) * f1, float(m.group(3)) * f2
    w = nm(s)
    return (w, w) if w else None


MATERIAL_NOTES = {"N-BK7": "vendor states 'BK7'; modelled as Schott N-BK7"}
# Names that would resolve to an unrelated glass in the materials DB (e.g. 'BaF2' -> CDGM BAF2
# barium flint, not barium fluoride crystal).
UNSAFE_MATERIALS = {"BAF2": "BaF2 resolves to CDGM BAF2 glass in the materials DB, not barium fluoride"}


def resolve_glass(name: str | None) -> tuple[str, str | None]:
    """(canonical material name, note) or raise Skip."""
    raw = norm(name or "")
    if not raw:
        raise Skip("material not stated")
    key = re.sub(r"[\s\-_]", "", raw.upper())
    key = re.sub(r"[\s\-_]", "", materials.ALIASES.get(key, key).upper())
    if key in UNSAFE_MATERIALS:
        raise Skip(f"unsupported material: {UNSAFE_MATERIALS[key]}")
    if not materials.resolve(raw):
        raise Skip(f"unknown material: {raw}"[:80])
    g = materials.get(raw).name
    note = MATERIAL_NOTES.get(g) if raw.upper() != g.upper() else None
    return g, note


# ------------------------------------------------------------------ lens verification (shared)

SHAPES = {("convex", "plano"): "plano-convex", ("concave", "plano"): "plano-concave",
          ("plano", "convex"): "plano-convex", ("plano", "concave"): "plano-concave",
          ("convex", "convex"): "bi-convex", ("concave", "concave"): "bi-concave"}


def lens_surfaces(shape1: str, r1: float | None, shape2: str, r2: float | None, tc: float,
                  glass: str) -> tuple[str, list[Surface]]:
    """Lens type and surfaces in the reference orientation (curved side first for plano lenses)
    from the stated surface shapes and radius magnitudes."""
    s1, s2 = shape1.lower(), shape2.lower()
    lt = SHAPES.get((s1, s2))
    if lt is None:
        raise Skip(f"unsupported surface shapes: {shape1}/{shape2}")

    def rad(shape, r, first):
        if shape == "plano":
            return None
        if r is None or r == 0:
            raise Skip("no radius of curvature stated")
        sign = 1 if (shape == "convex") == first else -1
        return sign * abs(r)
    if s1 == "plano":  # put the curved side first
        s1, s2, r1, r2 = s2, s1, r2, r1
    surfs = [Surface(radius_mm=rad(s1, r1, True), thickness_mm=tc, material=glass),
             Surface(radius_mm=rad(s2, r2, False), thickness_mm=0, material="AIR")]
    return lt, surfs


def verify_lens(surfaces: list[Surface], lens_type: str, efl: float, wl: float, diameter: float,
                et: float | None = None, bfl: float | None = None, et_tol: float = ET_TOL) -> dict:
    """Trace stated radii/thickness. Accept only if the stated EFL is reproduced and (when given)
    the stated edge thickness and BFL are consistent. Raises Skip otherwise."""
    et_c = edge_thickness(surfaces, diameter)
    if not et_c >= 0.2:
        raise Skip("stated geometry is not physical (edge thickness <= 0.2 mm)")
    try:
        e, b = efl_bfl(surfaces, wl, diameter)
    except ValueError as ex:
        raise Skip(f"trace failed: {ex}"[:90]) from ex
    if not abs(e - efl) <= EFL_TOL * abs(efl):
        raise Skip("traced EFL does not reproduce stated focal length")
    check = {"efl_stated_mm": efl, "efl_traced_mm": round(float(e), 3), "wavelength_nm": wl,
             "edge_thickness_computed_mm": round(et_c, 3), "passed": True}
    independent = []
    if et is not None:
        check["edge_thickness_stated_mm"] = et
        if abs(et_c - et) > et_tol:
            raise Skip("stated edge thickness inconsistent with stated CT and radii")
        independent.append("edge thickness")
    if bfl is not None:
        cands = [("reference", surfaces)]
        if lens_type in ("plano-convex", "plano-concave"):
            cands.append(("flat side first", flip(surfaces)))
        for name, s in cands:
            e2, b2 = efl_bfl(s, wl, diameter)
            if abs(b2 - bfl) <= max(BFL_TOL * abs(bfl), 0.3):
                check.update(bfl_stated_mm=bfl, bfl_traced_mm=round(float(b2), 3), bfl_orientation=name)
                independent.append("BFL")
                break
        else:
            raise Skip("traced BFL does not reproduce stated BFL")
    check["bfl_traced_mm"] = check.get("bfl_traced_mm", round(float(b), 3))
    check["independent_checks"] = independent
    return check


# ------------------------------------------------------------------ offers

def make_offer(row: dict) -> Offer:
    if not row.get("sku") or not row.get("url"):
        raise Skip("row without SKU/variant link")
    p = row.get("price")
    if not p or p <= 0 or not row.get("cart"):
        raise Skip("no online price / not orderable online")
    return Offer(vendor=VENDOR, sku=row["sku"], url=row["url"], currency=CURRENCY, unit_price=p,
                 tiers=[PriceTier(min_quantity=q, unit_price=round(p * (1 - pct / 100), 2))
                        for q, pct in row.get("tiers", [])],
                 buyable=True, in_stock=row.get("in_stock"), retrieved_at=now())


# ------------------------------------------------------------------ coatings

def lens_coating(cells: dict) -> Coating:
    kind = (cells.get("s1w1 coating") or cells.get("coating") or "").strip()
    wl = cells.get("s1w1 wavelength") or cells.get("wavelength")
    if not kind or re.fullmatch(r"uncoated", kind, re.I):
        return Coating(kind="uncoated", text=kind or None)
    b = band(wl)
    bands = [CoatingBand(min_nm=b[0], max_nm=b[1], spec="AR")] if b else []
    k = "V-coat" if b and b[0] == b[1] else "broadband-AR" if b else "AR"
    return Coating(kind=k, bands=bands, text=f"{kind} {wl or ''}".strip())


def mirror_coating(cells: dict) -> Coating:
    text = cells.get("s1w1 coating") or cells.get("coating") or ""
    t = text.lower()
    if "silver" in t:
        kind = "protected-silver" if "protect" in t or "enhanced" in t else "silver"
    elif "alumin" in t:
        kind = "protected-aluminum" if "protect" in t or "enhanced" in t else "aluminum"
    elif "gold" in t:
        kind = "protected-gold" if "protect" in t else "gold"
    elif re.search(r"\bhr\b|dielectric|ibs|gdd", t):
        kind = "dielectric"
    else:
        kind = "unknown"
    bands = []
    for k in sorted({re.match(r"(s\d+w\d+) ", c).group(1) for c in cells if re.match(r"s\d+w\d+ ", c)}
                    | ({""} if "wavelength" in cells else set())):
        pre = f"{k} " if k else ""
        b = band(cells.get(pre + "wavelength"))
        if not b:
            continue
        r = norm(cells.get(pre + "reflectivity, %") or "")
        m = re.search(r"([<>≥≤]?)\s*(\d+(?:\.\d+)?)\s*%", r)
        spec = f"R{m.group(1) or '='}{m.group(2)}%" if m else "HR"
        bands.append(CoatingBand(min_nm=b[0], max_nm=b[1], spec=spec))
    aoi = None
    a = norm(cells.get("s1w1 aoi (angle of incidence)") or cells.get("aoi (angle of incidence)") or "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:-\s*(\d+(?:\.\d+)?))?\s*deg.*", a)
    if m:
        aoi = (float(m.group(1)), float(m.group(2) or m.group(1)))
    pol = cells.get("s1w1 polarization") or cells.get("polarization")
    txt = "; ".join(x for x in [text, f"AOI {a}" if a else "", f"pol {pol}" if pol else ""] if x)
    return Coating(kind=kind, bands=bands, aoi_deg=aoi, text=txt or None)


# ------------------------------------------------------------------ rows -> parts

_GEOM: dict[str, dict] = {}
_BASE_URL: dict[str, str] = {}


def base_sku(sku: str) -> str:
    return sku.split("+", 1)[0]


def variant_geometry(url: str) -> dict:
    if url not in _GEOM:
        _GEOM[url] = parse_variant(get(url, max_age_s=GEOMETRY_MAX_AGE_S))
    return _GEOM[url]


def _g(groups: dict, group: str, key: str) -> str | None:
    return groups.get(group, {}).get(key)


def lens_part(row: dict, fam: dict, geom_url: str) -> Part:
    offer = make_offer(row)
    cells = row["cells"]
    v = variant_geometry(geom_url)
    G = v["groups"]
    if v.get("currency") and v["currency"] != CURRENCY:
        raise Skip(f"unexpected currency {v['currency']}")
    if (_g(G, "product", "shape type") or "Round").lower() != "round":
        raise Skip("non-round lens")
    shape1 = _g(G, "s1", "surface shape") or cells.get("s1 surface shape")
    shape2 = _g(G, "s2", "surface shape") or cells.get("s2 surface shape")
    if not shape1 or not shape2:
        raise Skip("surface shapes not stated")
    D = mm(_g(G, "product", "diameter")) or mm(cells.get("diameter"))
    f = mm(_g(G, "product", "focal length")) or mm(cells.get("focal length"))
    tc = mm(_g(G, "product", "center thickness"))
    et = mm(_g(G, "product", "edge thickness"))
    wl = nm(_g(G, "product", "focal length wavelength"))
    r1, r2 = mm(_g(G, "s1", "radius")), mm(_g(G, "s2", "radius"))
    if D is None or f is None:
        raise Skip("missing diameter or focal length")
    if tc is None:
        raise Skip("unverifiable prescription: no centre thickness stated")
    if wl is None:
        raise Skip("focal-length wavelength not stated")
    cd = mm(cells.get("diameter"))
    cf = mm(cells.get("focal length"))
    if (cd is not None and abs(cd - D) > 0.05) or (cf is not None and abs(abs(cf) - abs(f)) > 0.05):
        raise Skip("variant page geometry does not match the family table row")
    glass, mat_note = resolve_glass(_g(G, "product", "material") or cells.get("material"))
    lt, surfs = lens_surfaces(shape1, r1, shape2, r2, tc, glass)
    if lt in ("plano-concave", "bi-concave"):
        f = -abs(f)
    else:
        f = abs(f)
    check = verify_lens(surfs, lt, f, wl, D, et=et)
    check["method"] = ("stated radii + CT (variant page) traced; reproduces stated EFL"
                       + ("; stated ET consistent" if et is not None else ""))
    check["source"] = geom_url
    if mat_note:
        check["material_note"] = mat_note
    spec = LensSpec(lens_type=lt, diameter_mm=D, efl_mm=f, design_wavelength_nm=wl, surfaces=surfs,
                    edge_thickness_mm=et, materials=[glass],
                    clear_aperture_mm=_ca(_g(G, "s1", "clear aperture, %"), D))
    title = f"{fam['title']}, Ø{D:g} mm, f={f:g} mm"
    return _part(row, fam, offer, title, "lens", lens_coating(cells), {"prescription": check},
                 extra_sources=[geom_url], lens=spec)


def _ca(s: str | None, D: float) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", s or "")
    return round(D * float(m.group(1)) / 100, 3) if m else None


def mirror_part(row: dict, fam: dict) -> Part:
    offer = make_offer(row)
    c = row["cells"]
    coat = c.get("s1w1 coating") or c.get("coating") or ""
    if not coat or re.fullmatch(r"uncoated", coat, re.I):
        raise Skip("uncoated substrate, not a mirror")
    outline = (c.get("shape type") or "Round").lower()
    shape_txt = (c.get("s1 surface shape") or c.get("surface shape") or "plano").lower()
    shape = {"plano": "flat", "flat": "flat", "concave": "concave", "convex": "convex"}.get(shape_txt)
    if shape is None:
        raise Skip(f"unsupported mirror surface: {shape_txt}")
    w = h = None
    if outline == "round":
        D = mm(c.get("diameter"))
        if D is None:
            raise Skip("no diameter stated")
    elif outline in ("rectangular", "square"):
        w, h = mm(c.get("width")), mm(c.get("height"))
        if w is None or h is None:
            raise Skip("rectangular mirror without width/height")
        D = round((w * w + h * h) ** 0.5, 3)
    else:
        raise Skip(f"unsupported outline: {outline}")
    r = mm(c.get("s1 radius") or c.get("radius"))
    checks: dict = {}
    if shape == "flat":
        if r not in (None, 0.0):
            raise Skip("flat mirror row states a radius")
        roc = None
    else:
        if r is None:
            raise Skip("curved mirror without stated radius")
        roc = abs(r)
        if (shape == "concave") != (r < 0):
            checks["radius_sign_note"] = f"stated radius {r:g} mm with surface '{shape_txt}'"
        if roc <= D / 2:
            raise Skip("stated geometry is not physical (ROC <= semi-diameter)")
    sub = c.get("material")
    sub_n = None
    if sub:
        try:
            sub_n = resolve_glass(sub)[0]
        except Skip:
            sub_n = sub
    m = MirrorSpec(shape=shape, diameter_mm=D, outline="round" if outline == "round" else "rectangular",
                   width_mm=w, height_mm=h, roc_mm=roc, efl_mm=roc / 2 if roc else None,
                   substrate=sub_n)
    size = f"Ø{D:g} mm" if outline == "round" else f"{w:g}×{h:g} mm"
    title = f"{fam['title']}, {size}" + (f", R={roc:g} mm" if roc else "")
    return _part(row, fam, offer, title, "mirror", mirror_coating(c), checks, mirror=m)


def _part(row, fam, offer, title, category, coating, checks, extra_sources=(), **kw) -> Part:
    t = now()
    srcs = [Source(kind="storefront-html", url=fam["url"], retrieved_at=t, note="family variant table")]
    for u in extra_sources:
        srcs.append(Source(kind="storefront-html", url=u, retrieved_at=t, note="variant specifications"))
    return Part(id=f"{VENDOR}:{row['sku']}", vendor=VENDOR, part_number=row["sku"], title=title,
                category=category, family=fam["title"], offer=offer, coating=coating, checks=checks,
                sources=srcs, **kw)


# ------------------------------------------------------------------ CLI

def _raise(msg: str):
    def go():
        raise Skip(msg)
    return go


def family_items(url: str, cat: str, log=lambda *a: None):
    try:
        page = get(url)
    except Exception as e:  # noqa: BLE001
        yield f"family:{url}", _raise(f"family page not fetched: {e}"[:100])
        return
    fam = {"url": url, "title": page_title(page), "category": cat}
    data = parse_family(page, SITE)
    rows = data["rows"]
    log(f"[{cat}] {fam['title']}: {len(rows)} variants")
    if not rows:
        yield f"family:{url}", _raise("no variant table on family page")
        return
    by_sku = {r["sku"]: r for r in rows if r["sku"]}
    for r in rows:
        r["tiers"] = data["tiers"]
        key = r["sku"] or f"{url}#?"
        if cat == "mirror":
            yield key, (lambda r=r: mirror_part(r, fam))
            continue
        s1 = (r["cells"].get("s1 surface shape") or "").lower()
        s2 = (r["cells"].get("s2 surface shape") or "").lower()
        if s1 == "plano" and s2 in ("plano", ""):
            yield key, (lambda: None)   # window in a mixed "components" family: out of scope
            continue
        b = base_sku(r["sku"] or "")
        base = by_sku.get(b)
        # coated variants (<base>+<coating>) share the base lens; one variant page per base SKU,
        # also across families (e.g. Femtoline AR families vs the uncoated family)
        geom_url = (base or {}).get("url") or _BASE_URL.setdefault(b, r["url"])
        yield key, (lambda r=r, g=geom_url: lens_part(r, fam, g))


def cli(argv: list[str]) -> None:
    import argparse

    from .base import run
    p = argparse.ArgumentParser(prog="optoparts import eksma")
    p.add_argument("urls", nargs="*", help="family page URLs (default: lens/mirror families from the sitemap)")
    p.add_argument("--match", help="only families whose URL contains this substring")
    p.add_argument("--list", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)

    def log(s):
        print(s, file=sys.stderr, flush=True)

    if a.urls:
        fams = [(u, classify_slug(u)[0]) for u in a.urls]
        excluded = {}
    else:
        fams, excluded = sitemap_families()
    if a.match:
        fams = [(u, c) for u, c in fams if a.match in u]
        excluded = {u: w for u, w in excluded.items() if a.match in u}
    if a.list:
        for u, c in fams:
            print(c, u)
        for u, w in excluded.items():
            print(f"# excluded ({w}): {u}")
        return

    def items():
        for u, w in excluded.items():
            yield f"family:{u}", _raise(w)
        for u, c in fams:
            if c not in ("lens", "mirror"):
                yield f"family:{u}", _raise("not a lens/mirror family")
                continue
            yield from family_items(u, c, log)
    run(VENDOR, items(), verbose=a.verbose, dry_run=a.dry_run)

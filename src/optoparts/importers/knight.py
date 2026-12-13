"""Knight Optical (www.knightoptical.com/stock/) importer.

* robots.txt (``User-agent: *``): disallows /wp-admin/, /cart/, /checkout/, /my-account/,
  /cdn-cgi/; everything else allowed.  Checked before every request; >= 10 s between requests.
* Discovery: the WordPress sitemaps do not list the Magento stock shop, so the importer starts
  from the stock category pages for lenses, mirrors and laser optics and follows only their
  sub-category links (no search, filter or sort queries).  A category page that already shows
  a product table is paginated (``?p=N``) instead of descending further.
* Offers: each category page has a static product table (SKU, spec columns, price with
  currency symbol, add-to-cart form).  Rows without a positive price or add-to-cart are
  skipped.
* Lenses: most stock lenses are listed with focal length, diameter and material ("N-BK7 or
  equivalent") only -> skipped as 'unverifiable prescription'.  Where the table also states
  centre thickness (and radii, edge thickness or back focal length), the product page is
  fetched for the focal-length wavelength stated in its specification text, then:
    - stated radii: traced; must reproduce the stated EFL (and ET/BFL when stated);
    - no radii: R is derived from EFL, CT and n(λ) (lensmaker; bi-lenses assumed symmetric).
      That EFL check is circular, so the lens is accepted only if an independent stated
      quantity (edge thickness and/or BFL) is reproduced; the method is recorded in checks.
* Mirrors: flat (round or rectangular) and spherical concave mirrors; ROC must equal twice the
  stated focal length.  Coating bands only where the vendor states a numeric wavelength range.
"""
from __future__ import annotations

import html
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse

from .. import http, materials
from ..schema import Coating, CoatingBand, LensSpec, MirrorSpec, Offer, Part, Source
from .base import Skip
from .eksma import lens_surfaces, resolve_glass, verify_lens
from .optosigma import norm, parse_robots, robots_allowed

VENDOR = "knight"
HOST = "www.knightoptical.com"
SITE = f"https://{HOST}"
ROBOTS = f"{SITE}/robots.txt"
STOCK = f"{SITE}/stock"
ROOTS = [f"{STOCK}/optical-lenses", f"{STOCK}/optical-mirrors", f"{STOCK}/laser-optics"]
http.HOST_DELAYS[HOST] = max(http.HOST_DELAYS.get(HOST, 0.0), 10.0)

PAGE_MAX_AGE_S = 24 * 3600
CURRENCIES = {"US$": "USD", "£": "GBP", "€": "EUR", "$": "USD"}


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


# ------------------------------------------------------------------ polite fetching

_RULES: list | None = None


def get(url: str, max_age_s: float | None = PAGE_MAX_AGE_S) -> str:
    global _RULES
    if urlparse(url).netloc != HOST:
        raise Skip(f"refusing off-site URL: {url}")
    if _RULES is None:
        _RULES = parse_robots(http.fetch(ROBOTS, max_age_s=24 * 3600).decode("utf-8", "replace"),
                              http.USER_AGENT)
    if not robots_allowed(url, _RULES):
        raise Skip(f"disallowed by robots.txt: {url}")
    return http.fetch(url, max_age_s=max_age_s).decode("utf-8", "replace")


# ------------------------------------------------------------------ parsing

def _text(s: str) -> str:
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _strip_comments(page: str) -> str:
    return re.sub(r"<!--.*?-->", "", page, flags=re.S)


def page_title(page: str) -> str:
    m = (re.search(r'<h1[^>]*data-role="title"[^>]*>(.*?)</h1>', page, re.S)
         or re.search(r'<h1[^>]*class="page-title"[^>]*>(.*?)</h1>', page, re.S)
         or re.search(r"<title>(.*?)</title>", page, re.S))
    return _text(m.group(1)) if m else ""


def has_table(page: str) -> bool:
    return "tocart-form" in page and "<thead" in page


def subcategories(page: str, url: str) -> list[str]:
    base = url.rstrip("/")
    out = []
    for u in re.findall(r'href="(' + re.escape(base) + r'/[a-z0-9-]+)"', page):
        if u not in out:
            out.append(u)
    return out


def total_items(page: str) -> int | None:
    m = re.search(r"Items\s+\d+\s*-\s*\d+\s+of\s+(\d+)", _text(page))
    return int(m.group(1)) if m else None


def parse_table(page: str) -> list[dict]:
    page = _strip_comments(page)
    hm = re.search(r"<thead>(.*?)</thead>", page, re.S)
    if not hm:
        return []
    heads = [_text(h) for h in re.findall(r"<td[^>]*>(.*?)</td>", hm.group(1), re.S)]
    body_start = hm.end()
    body_end = page.find("</table>", body_start)
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", page[body_start:body_end], re.S):
        tds = re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S)
        if not tds:
            continue
        link = re.search(r'<a class="product-sku" href="([^"]+)">\s*([^<]+?)\s*</a>', tr)
        cells = {}
        for h, td in zip(heads, tds):
            if h.lower() in ("name", "price", "buy"):
                continue
            cells[h] = _text(td)
        amt = re.search(r'data-price-amount="([\d.]+)"', tr)
        sym = re.search(r'<span class="price">\s*([^\d<]*?)\s*[\d,.]+\s*</span>', tr)
        rows.append({
            "sku": html.unescape(link.group(2)) if link else None,
            "url": html.unescape(link.group(1)) if link else None,
            "cells": cells,
            "price": float(amt.group(1)) if amt else None,
            "currency": CURRENCIES.get(html.unescape(sym.group(1)).strip()) if sym else None,
            "cart": bool(re.search(r'data-role="tocart-form"', tr)) and 'checkout/cart/add' in tr,
        })
    return rows


def num(s: str | None) -> float | None:
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)", norm(s or ""))
    return float(m.group(1)) if m else None


def cell(row: dict, *prefixes: str) -> str | None:
    for p in prefixes:
        for k, v in row["cells"].items():
            if k.lower().startswith(p):
                return v
    return None


# ------------------------------------------------------------------ classification

def classify(url: str, title: str) -> tuple[str, str | None]:
    t = (urlparse(url).path + " " + title).lower()
    if re.search(r"polaris|beamsplit|filter", t):
        return "other", "out of scope: polariser/beamsplitter/filter"
    if "mirror" in t:
        if re.search(r"ellip|parabol|cone|rod", t):
            return "other", "out of scope: aspheric/elliptical mirror"
        return "mirror", ("concave" if "concave" in t else None)
    if "lens" in t:
        if re.search(r"cylind|aspher|fresnel|ball|rod|condenser|plastic|achromat|doublet", t):
            return "lens-out", "out of scope or unverifiable: no prescription published for this lens type"
        for pat, lt in [(r"planoconvex|plano-convex", "plano-convex"), (r"planoconcave|plano-concave", "plano-concave"),
                        (r"biconvex|bi-convex", "bi-convex"), (r"biconcave|bi-concave", "bi-concave")]:
            if re.search(pat, t):
                return "lens", lt
        return "lens", None
    return "other", None


# ------------------------------------------------------------------ offers / parts

def make_offer(row: dict) -> Offer:
    if not row.get("sku") or not row.get("url"):
        raise Skip("row without SKU/product link")
    if not row.get("price") or row["price"] <= 0 or not row.get("cart"):
        raise Skip("no online price / not orderable online")
    if not row.get("currency"):
        raise Skip("price currency not recognised")
    return Offer(vendor=VENDOR, sku=row["sku"], url=row["url"], currency=row["currency"],
                 unit_price=row["price"], buyable=True, in_stock=None, retrieved_at=now())


def mirror_coating(row: dict) -> Coating:
    text = cell(row, "coating") or ""
    t = text.lower()
    if "gold" in t:
        kind = "gold" if "protect" not in t else "protected-gold"
    elif "silver" in t:
        kind = "protected-silver" if re.search(r"protect|sio|/", t) else "silver"
    elif "ali" in t or "alu" in t:
        kind = "protected-aluminum" if re.search(r"sio|mgf|/", t) else "aluminum"
    elif "dielectric" in t:
        kind = "dielectric"
    else:
        kind = "unknown"
    rng = norm(cell(row, "wavelength range") or "")
    bands = []
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", rng)
    if m:
        r = re.search(r"([<>≥]?)\s*(\d+(?:\.\d+)?)\s*%", text)
        spec = f"R{r.group(1) or '~'}{r.group(2)}%" if r else "HR"
        bands.append(CoatingBand(min_nm=float(m.group(1)), max_nm=float(m.group(2)), spec=spec))
    return Coating(kind=kind, bands=bands, text=f"{text}; {rng} nm".strip("; ") if rng else text or None)


def mirror_part(row: dict, fam: dict) -> Part:
    offer = make_offer(row)
    coat = cell(row, "coating") or ""
    if not coat or re.search(r"uncoated", coat, re.I):
        raise Skip("uncoated substrate, not a mirror")
    D = num(cell(row, "diameter"))
    L, W = num(cell(row, "length")), num(cell(row, "width"))
    t = num(cell(row, "thickness"))
    R = num(cell(row, "radius"))
    f = num(cell(row, "focal length"))
    checks: dict = {}
    if R is not None or f is not None or fam["sub"] == "concave":
        if R is None or R == 0:
            raise Skip("curved mirror without stated radius")
        roc = abs(R)
        if f is not None:
            ok = abs(roc / 2 - abs(f)) <= max(0.02 * abs(f), 0.5)
            checks["roc_vs_stated_f"] = {"roc_mm": roc, "f_stated_mm": f, "passed": ok}
            if not ok:
                raise Skip("stated ROC inconsistent with stated focal length")
        shape = "concave"
    else:
        roc, shape = None, "flat"
    if D is not None:
        outline, w, h, diag = "round", None, None, D
    elif L is not None and W is not None:
        outline, w, h, diag = "rectangular", L, W, round((L * L + W * W) ** 0.5, 3)
    else:
        raise Skip("no diameter or length/width stated")
    if roc is not None and roc <= diag / 2:
        raise Skip("stated geometry is not physical (ROC <= semi-diameter)")
    m = MirrorSpec(shape=shape, diameter_mm=diag, outline=outline, width_mm=w, height_mm=h, roc_mm=roc,
                   efl_mm=roc / 2 if roc else None, thickness_mm=t)
    size = f"Ø{D:g} mm" if outline == "round" else f"{w:g}×{h:g} mm"
    title = f"{fam['title']} mirror, {size}" + (f", R={roc:g} mm" if roc else "")
    if "mirror" in fam["title"].lower():
        title = f"{fam['title']}, {size}" + (f", R={roc:g} mm" if roc else "")
    tm = now()
    return Part(id=f"{VENDOR}:{row['sku']}", vendor=VENDOR, part_number=row["sku"], title=title,
                category="mirror", family=fam["title"], offer=offer, coating=mirror_coating(row),
                mirror=m, checks=checks,
                sources=[Source(kind="storefront-html", url=fam["page_url"], retrieved_at=tm, note="category table"),
                         Source(kind="storefront-html", url=row["url"], retrieved_at=tm)])


FORMS = {"planoconvex": "plano-convex", "plano-convex": "plano-convex", "planoconcave": "plano-concave",
         "plano-concave": "plano-concave", "biconvex": "bi-convex", "bi-convex": "bi-convex",
         "biconcave": "bi-concave", "bi-concave": "bi-concave"}
SHAPES = {"plano-convex": ("convex", "plano"), "plano-concave": ("concave", "plano"),
          "bi-convex": ("convex", "convex"), "bi-concave": ("concave", "concave")}


def design_wavelength(page: str) -> tuple[float | None, str | None]:
    """Focal-length wavelength stated in the product page's specification text."""
    t = _text(re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S))
    cands = []
    for m in re.finditer(r"Focal Length\s*\(@\s*(\d+(?:\.\d+)?)\s*nm\)", t, re.I):
        cands.append((float(m.group(1)), m.group(0)))
    for m in re.finditer(r"measured at\s*(\d+(?:\.\d+)?)\s*(micron|µm|um|nm)", t, re.I):
        cands.append((float(m.group(1)) * (1 if m.group(2).lower() == "nm" else 1000), m.group(0)))
    for m in re.finditer(r"\(>\s*1000\s*mm\)\s*@\s*(\d+(?:\.\d+)?)\s*nm(?!\s*-)", t):
        cands.append((float(m.group(1)), m.group(0)))  # tolerance line '± 5.0% (>1000mm) @ 587.6nm'
    vals = {round(v, 1) for v, _ in cands}
    if len(vals) != 1:
        return None, None
    return cands[0]


def lens_coating(row: dict) -> Coating:
    text = cell(row, "coating") or ""
    if not text or re.fullmatch(r"uncoated", text, re.I):
        return Coating(kind="uncoated", text=text or None)
    m = re.search(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*nm", text)
    r = re.search(r"([<>])\s*(\d+(?:\.\d+)?)\s*%", text)
    bands = [CoatingBand(min_nm=float(m.group(1)), max_nm=float(m.group(2)),
                         spec=f"R{r.group(1)}{r.group(2)}%" if r else "AR")] if m else []
    return Coating(kind="broadband-AR" if bands else "AR", bands=bands, text=text)


def derive_symmetric_radius(lt: str, f: float, tc: float, n: float) -> float:
    """|R| of a plano or symmetric bi- lens with paraxial EFL f, thickness tc, index n."""
    if lt.startswith("plano"):
        return (n - 1) * abs(f)                     # exact, independent of tc
    a, b, c = (n - 1) ** 2 * tc / n, -2 * (n - 1), 1 / abs(f)   # a x^2 + b x + c = 0, x = 1/R
    disc = b * b - 4 * a * c
    if disc < 0:
        raise Skip("no symmetric lens with the stated EFL and CT")
    x = (-b - disc ** 0.5) / (2 * a) if lt == "bi-convex" else None
    if lt == "bi-concave":   # 1/f = -2(n-1)x - a x^2  ->  a x^2 + 2(n-1) x - 1/|f| = 0
        x = (-2 * (n - 1) + ((2 * (n - 1)) ** 2 + 4 * a / abs(f)) ** 0.5) / (2 * a)
    return 1 / x


def lens_part(row: dict, fam: dict) -> Part:
    offer = make_offer(row)
    mat = cell(row, "material") or ""
    tc = num(cell(row, "centre thickness", "center thickness"))
    et = num(cell(row, "edge thickness"))
    bfl = num(cell(row, "back focal length"))
    r1_txt, r2_txt = cell(row, "radius 1"), cell(row, "radius 2")
    if tc is None and et is None:
        note = " ('N-BK7 or equivalent')" if "equivalent" in mat.lower() else ""
        raise Skip(f"unverifiable prescription: only FL, Ø, material stated{note}")
    if tc is None:
        raise Skip("unverifiable prescription: no centre thickness stated")
    form = (cell(row, "form") or "").lower()
    lt = FORMS.get(form) or (fam.get("sub") if not form else None)
    if lt is None:
        raise Skip(f"unsupported lens form: {form or 'not stated'}")
    D, f = num(cell(row, "diameter")), num(cell(row, "focal length"))
    if D is None or f is None:
        raise Skip("missing diameter or focal length")
    f = -abs(f) if "concave" in lt else abs(f)
    page = get(row["url"])
    wl, wl_txt = design_wavelength(page)
    if wl is None:
        raise Skip("design wavelength not stated (or ambiguous)")
    base = re.sub(r"\s+or equivalent", "", mat, flags=re.I)
    try:
        glass, note = resolve_glass(base)
    except Skip:   # 'Calcium Fluoride (UV Grade)' -> 'Calcium Fluoride'
        glass, note = resolve_glass(re.sub(r"\s*\([^)]*\)", "", base))
    if "equivalent" in mat.lower():
        note = f"vendor states '{mat}'; modelled as {glass} (equivalent glass may differ slightly)"
    s1, s2 = SHAPES[lt]
    r1, r2 = num(r1_txt), num(r2_txt)
    stated_r = r1 is not None or r2 is not None
    if stated_r:
        if (s2 == "plano") != ((r2_txt or "").lower() in ("plano", "flat", "")):
            raise Skip("stated radii do not match the lens form")
        _, surfs = lens_surfaces(s1, r1, s2, r2, tc, glass)
        method = "stated radii + CT traced; reproduces stated EFL"
    else:
        if et is None and bfl is None:
            raise Skip("unverifiable prescription")
        n = materials.n(glass, wl)
        R = round(derive_symmetric_radius(lt, f, tc, n), 4)
        _, surfs = lens_surfaces(s1, R, s2, R if s2 != "plano" else None, tc, glass)
        method = ("radius derived from stated EFL, CT and n(λ) (lensmaker equation"
                  + (", symmetric lens assumed" if lt.startswith("bi") else "") + "); EFL check is circular, "
                  "accepted only because the independent stated quantities below are reproduced")
    check = verify_lens(surfs, lt, f, wl, D, et=et, bfl=bfl)
    if not stated_r and not check["independent_checks"]:
        raise Skip("unverifiable prescription")
    check.update(method=method, wavelength_source=wl_txt, source=row["url"])
    if note:
        check["material_note"] = note
    spec = LensSpec(lens_type=lt, diameter_mm=D, efl_mm=f, bfl_mm=bfl, design_wavelength_nm=wl,
                    surfaces=surfs, edge_thickness_mm=et, materials=[glass])
    tm = now()
    return Part(id=f"{VENDOR}:{row['sku']}", vendor=VENDOR, part_number=row["sku"],
                title=f"{mat} {lt} lens, Ø{D:g} mm, f={f:g} mm", category="lens",
                family=fam["title"], offer=offer, coating=lens_coating(row), lens=spec,
                checks={"prescription": check},
                sources=[Source(kind="storefront-html", url=fam["page_url"], retrieved_at=tm, note="category table"),
                         Source(kind="storefront-html", url=row["url"], retrieved_at=tm, note="product page")])


# ------------------------------------------------------------------ discovery / CLI

def _raise(msg: str):
    def go():
        raise Skip(msg)
    return go


def _page_url(url: str, p: int) -> str:
    return url if p == 1 else f"{url}?{urlencode({'p': p})}"


def walk(url: str, log=lambda *a: None, seen: set | None = None):
    """Yield (key, thunk) for every product row below the category `url`."""
    seen = seen if seen is not None else set()
    if url in seen:
        return
    seen.add(url)
    kind, sub = classify(url, "")
    if (kind == "other" and sub) or kind == "lens-out":   # decided by URL alone: don't fetch
        yield f"category:{url}", _raise(sub)
        return
    try:
        page = get(url)
    except Exception as e:  # noqa: BLE001
        yield f"category:{url}", _raise(f"category page not fetched: {e}"[:100])
        return
    title = page_title(page)
    if not has_table(page):
        subs = subcategories(page, url)
        log(f"category {url}: {len(subs)} sub-categories")
        for s in subs:
            yield from walk(s, log, seen)
        return
    if kind == "lens-out":
        yield f"category:{url}", _raise(sub)
        return
    n = total_items(page) or 0
    log(f"[{kind}/{sub}] {title}: {n} items")
    fam = {"url": url, "page_url": url, "title": title, "kind": kind, "sub": sub}
    pages = max(1, -(-n // 10))  # the shop's default page size is 10
    for p in range(1, pages + 1):
        if p > 1:
            try:
                page = get(_page_url(url, p))
            except Exception as e:  # noqa: BLE001
                yield f"category:{url}#p{p}", _raise(f"category page not fetched: {e}"[:100])
                continue
        rows = parse_table(page)
        for r in rows:
            f = dict(fam, page_url=_page_url(url, p))
            if kind == "mirror":
                yield r["sku"] or f"{url}#?", (lambda r=r, f=f: mirror_part(r, f))
            elif kind == "lens":
                yield r["sku"] or f"{url}#?", (lambda r=r, f=f: lens_part(r, f))


def cli(argv: list[str]) -> None:
    import argparse

    from .base import run
    ap = argparse.ArgumentParser(prog="optoparts import knight")
    ap.add_argument("urls", nargs="*", help="stock category URLs (default: lenses, mirrors, laser optics)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    def log(s):
        print(s, file=sys.stderr, flush=True)

    def items():
        seen: set = set()
        for u in a.urls or ROOTS:
            yield from walk(u, log, seen)
    run(VENDOR, items(), verbose=a.verbose, dry_run=a.dry_run)

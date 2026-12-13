"""Lambda Research Optics (www.lambda.cc) importer, vendor id ``lambda``.

* robots.txt: ``User-agent: *  Disallow: /wp-admin/`` (``admin-ajax.php`` allowed). It is
  fetched and checked before every request; >= 10 s between requests.
* Offers: the public WooCommerce Store API (``/wp-json/wc/store/v1/products``, anonymous,
  read-only, the same endpoint the shop front-end uses).  Product listing and the variations
  of a variable product (``?type=variation&parent=<id>``) carry the USD price,
  ``is_purchasable`` and the add-to-cart action; the item code is in the variation
  description.  Items without a positive price or add-to-cart are skipped.
* Lens geometry: the store lists diameter, material and focal length (or radius) only.  The
  radius and centre thickness come from Lambda's published catalogue PDF (linked from every
  store page; a scanned/OCR'd PDF).  A catalogue row is used only if
    - its diameter equals the part's diameter,
    - its radius, traced with the stated material at the stated design wavelength, reproduces
      the stated focal length (store value, or catalogue value where the store states R),
    - the thickness columns are unambiguous; where centre *and* edge thickness are printed,
      they must be consistent with the radius,
    - all catalogue rows for the part that pass agree.
  For plano-convex lenses the store's own "FL to ROC" table (when present) is recorded as a
  second radius source.
* Mirrors: flat metallic and dielectric HR mirrors from the variation attributes (dimension,
  substrate, wavelength, AOI/polarisation); coating bands only where the vendor states the
  wavelength (range).
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse

from .. import http, materials
from ..schema import Coating, CoatingBand, LensSpec, MirrorSpec, Offer, Part, Source
from .base import Skip
from .eksma import lens_surfaces, verify_lens
from .optosigma import edge_thickness, efl_bfl, norm, parse_robots, robots_allowed

VENDOR = "lambda"
HOST = "www.lambda.cc"
SITE = f"https://{HOST}"
ROBOTS = f"{SITE}/robots.txt"
API = f"{SITE}/wp-json/wc/store/v1/products"
# Linked as "Download Catalog" from every store page.
CATALOG_URL = f"{SITE}/wp-content/uploads/2020/02/Lambda-Research-Optics-Inc.-Catalog.pdf"
http.HOST_DELAYS[HOST] = max(http.HOST_DELAYS.get(HOST, 0.0), 10.0)

PRICE_MAX_AGE_S = 24 * 3600
EFL_TOL = 0.015
ET_TOL = 0.4          # mm; catalogue thicknesses are rounded to 0.1 mm
INCH = 25.4


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


# ------------------------------------------------------------------ polite fetching

_RULES: list | None = None


def _check(url: str) -> None:
    global _RULES
    if urlparse(url).netloc != HOST:
        raise Skip(f"refusing off-site URL: {url}")
    if _RULES is None:
        _RULES = parse_robots(http.fetch(ROBOTS, max_age_s=24 * 3600).decode("utf-8", "replace"),
                              http.USER_AGENT)
    if not robots_allowed(url, _RULES):
        raise Skip(f"disallowed by robots.txt: {url}")


def get_json(url: str, max_age_s: float | None = PRICE_MAX_AGE_S):
    _check(url)
    return json.loads(http.fetch(url, headers={"Accept": "application/json"}, max_age_s=max_age_s))


def all_products() -> list[dict]:
    out, page = [], 1
    while True:
        batch = get_json(f"{API}?{urlencode({'per_page': 100, 'page': page})}")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def variations(parent: int) -> list[dict]:
    out, page = [], 1
    while True:
        batch = get_json(f"{API}?{urlencode({'type': 'variation', 'parent': parent, 'per_page': 100, 'page': page})}")
        out += batch
        if len(batch) < 100:
            return out
        page += 1


# ------------------------------------------------------------------ catalogue PDF

_CATALOG: dict[str, list[dict]] | None = None
PARTNO = re.compile(r"\b((?:PCX|PCC|BCX|BCC)-\d+(?:\.\d+)?[A-Z]{1,3}-\d+)\b")
NUM = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])")


def catalog_text() -> str:
    _check(CATALOG_URL)
    pdf = http.fetch(CATALOG_URL)  # cached forever; ~66 MB, fetched once
    path = http.cache_path(CATALOG_URL)
    txt = path.with_suffix(".txt")
    if not txt.exists() or txt.stat().st_mtime < path.stat().st_mtime:
        subprocess.run(["pdftotext", "-layout", str(path), str(txt)], check=True)
    del pdf
    return txt.read_text(errors="replace")


def parse_catalog(text: str) -> dict[str, list[dict]]:
    """{part number: [{'tokens': [floats], 'line': n, 'header_wl': [nm...]}]} for every catalogue
    line where a part number is followed by numbers on the same line."""
    out: dict[str, list[dict]] = {}
    header_wl: list[float] = []
    for i, line in enumerate(text.splitlines()):
        if re.search(r"Part\s*No", line):
            wl = [float(v) * (1000 if u in ("pm", "µm", "um", "μm") else 1)
                  for v, u in re.findall(r"@\s*(\d+(?:\.\d+)?)\s*(nm|pm|µm|um|μm)", line)]
            if wl:
                header_wl = wl
        ms = list(PARTNO.finditer(line))
        for k, m in enumerate(ms):
            end = ms[k + 1].start() if k + 1 < len(ms) else len(line)
            seg = line[m.end():end]
            # stop at the first wide gap followed by text (layout columns)
            seg = re.split(r"\s{3,}[A-Za-z]", seg)[0]
            toks = [float(x) for x in NUM.findall(seg)]
            if len(toks) >= 3:
                out.setdefault(m.group(1), []).append({"tokens": toks, "line": i + 1, "header_wl": header_wl})
    return out


def catalog() -> dict[str, list[dict]]:
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = parse_catalog(catalog_text())
    return _CATALOG


# ------------------------------------------------------------------ store data

def _text(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def attrs(v: dict) -> dict[str, str]:
    """'Material: BK7 Grade A, Diameter: 2.0″ dia, Focal Length: 100 mm @ 633nm' -> dict."""
    s = html.unescape(v.get("variation") or "")
    out = {}
    for part in re.split(r",\s*(?=[A-Z][\w ()/–-]*:\s)", s):
        if ":" in part:
            k, val = part.split(":", 1)
            out[norm(k).lower()] = norm(val)
    return out


def sku_of(v: dict) -> str | None:
    s = v.get("sku") or _text(v.get("description"))
    m = re.match(r"[A-Z][A-Z0-9]*(?:-[A-Za-z0-9./]+)+", s or "")
    return m.group(0) if m else None


def price_of(v: dict) -> tuple[float | None, str | None]:
    p = v.get("prices") or {}
    try:
        return int(p["price"]) / 10 ** int(p.get("currency_minor_unit", 2)), p.get("currency_code")
    except (KeyError, TypeError, ValueError):
        return None, None


def _inch(s: str) -> str:
    """Normalise inch marks (NFKC turns '″' into two primes)."""
    s = norm(s)
    for a in ("′′", "″", "''", '""'):
        s = s.replace(a, '"')
    return s


def length_mm(s: str) -> float | None:
    s = _inch(s)
    m = re.match(r"([\d.]+)\s*(\"|mm)", s)
    if not m:
        return None
    return round(float(m.group(1)) * (INCH if m.group(2) == '"' else 1.0), 3)


def dimension(s: str) -> tuple[float | None, float | None]:
    """'1.0″ dia x 0.25″ t' -> (25.4, 6.35); '36.0mm dia. X 5.5mm t' -> (36, 5.5)."""
    s = _inch(s)
    m = re.search(r"([\d.]+)\s*(\"|mm)\s*dia\.?\s*[xX×]\s*([\d.]+)\s*(\"|mm)\s*t\b", s)
    if not m:
        return None, None
    f = lambda v, u: round(float(v) * (INCH if u == '"' else 1.0), 3)  # noqa: E731
    return f(m.group(1), m.group(2)), f(m.group(3), m.group(4))


def offer(v: dict) -> Offer:
    sku = sku_of(v)
    price, cur = price_of(v)
    cart = (v.get("add_to_cart") or {}).get("text", "")
    if not price or price <= 0 or not v.get("is_purchasable") or "add to cart" not in cart.lower():
        raise Skip("no online price / not orderable online")
    if not sku:
        raise Skip("variation without item code")
    return Offer(vendor=VENDOR, sku=sku, url=html.unescape(v["permalink"]), currency=cur or "USD",
                 unit_price=price, buyable=True, in_stock=bool(v.get("is_in_stock")),
                 retrieved_at=now())


# ------------------------------------------------------------------ classification

def classify(p: dict) -> tuple[str, str | None]:
    """('lens', type) | ('mirror', None) | ('skip', reason) | ('other', None)."""
    name = _text(p.get("name"))
    cats = " ".join(_text(c["name"]) for c in p.get("categories", []))
    t = f"{name} {cats}".lower()
    if re.search(r"mirror blank|mirror substrate|uncoated mirror", t):
        return "skip", "uncoated substrate, not a mirror"
    if "cylindrical" in t:
        return "other", None
    if re.search(r"replacement focusing|lenses for ", t):
        return "skip", "unverifiable prescription: replacement CO2 lenses (no radii/thickness published)"
    if "achromat" in t:
        return "skip", "unverifiable prescription: doublet radii not published"
    if "best form" in t:
        return "skip", "unverifiable prescription: best-form radii not reliably parseable from catalogue"
    for pat, lt in [(r"\(pcx\)", "plano-convex"), (r"\(pcc\)", "plano-concave"),
                    (r"\(bcx\)", "bi-convex"), (r"\(bcc\)", "bi-concave")]:
        if re.search(pat, t):
            return "lens", lt
    if "mirror" in t or "reflector" in t:
        if re.search(r"partial|output coupler|harmonic separator|phase retard|beamsplitter|retro|prism", t):
            return "other", None
        return "mirror", None
    return "other", None


# ------------------------------------------------------------------ lenses

MATERIALS = {"BK7 GRADE A": ("N-BK7", "vendor states 'BK7 grade A'; modelled as Schott N-BK7"),
             "UV GRADE FUSED SILICA": ("FUSED_SILICA", "Corning 7980 per vendor"),
             "IR GRADE FUSED SILICA": ("FUSED_SILICA", "IR-grade fused silica modelled as fused silica"),
             "IR GRADE CAF2": ("CAF2", None), "UV GRADE CAF2": ("CAF2", None),
             "UV GRADE MGF2": ("MGF2", "MgF2 is birefringent; ordinary index used")}


def material_of(a: dict, desc: str) -> tuple[str, str | None]:
    raw = (a.get("material") or a.get("matrerial") or "").upper()
    if raw in MATERIALS:
        name, note = MATERIALS[raw]
        if materials.resolve(name):
            return materials.get(name).name, note
    raise Skip(f"unknown material: {raw or 'not stated'}"[:80])


def store_wavelength(a: dict, desc: str, glass: str) -> float | None:
    fl = a.get("focal length") or a.get("effective focal length") or ""
    m = re.search(r"@\s*(\d+(?:\.\d+)?)\s*nm", fl)
    if m:
        return float(m.group(1))
    m = re.search(r"designed at (\d+(?:\.\d+)?)\s*(nm|µm|μm|um|microns)", desc, re.I)
    if m:
        return float(m.group(1)) * (1 if m.group(2) == "nm" else 1000)
    # "For BK7A, the Design Focal Length @ 633nm For UV Fused Silica, the Design Focal Length @ 250nm"
    for name, key in (("N-BK7", r"BK7A?"), ("FUSED_SILICA", r"(?:UV )?Fused Silica")):
        if glass == name:
            m = re.search(key + r"[^@]{0,40}@\s*(\d+)\s*nm", desc, re.I)
            if m:
                return float(m.group(1))
    return None


def roc_table(desc_html: str) -> dict[float, float]:
    """Store 'FL to ROC Conversion Table' {FL: R} (first and last numeric column)."""
    out = {}
    if "ROC" not in desc_html and "Radius of Curvature" not in desc_html:
        return out
    for tr in re.findall(r"<tr>(.*?)</tr>", desc_html, re.S):
        cells = [_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        try:
            nums = [float(c) for c in cells]
        except ValueError:
            continue
        if len(nums) >= 2:
            out[nums[0]] = nums[-1]
    return out


def part_diameter(sku: str) -> float | None:
    m = re.match(r"[A-Z]+-(\d+(?:\.\d+)?)", sku)
    return float(m.group(1)) if m else None


def _close(a: float, b: float, rel: float = 0.002, abs_: float = 0.011) -> bool:
    return abs(a - b) <= max(abs(b) * rel, abs_)


def _distinct(xs: list[float]) -> list[float]:
    out: list[float] = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


def solve_row(row: dict, lt: str, D: float, glass: str, wl: float | None, f_store: float | None,
              r_store: float | None) -> dict:
    """Interpret one catalogue row. Returns {'R','tc','te','f','wl','surfaces','line'} or raises Skip.

    Columns are identified by value, never fitted: D must equal the part diameter; the radius
    is the store radius (PCC/BCC) or a positive token (PCX/BCX); focal-length columns are the
    remaining large tokens, assigned to the table header's wavelengths in order.  With a
    store focal length + wavelength (PCX/BCX) that pair is what must be reproduced; otherwise
    (PCC/BCC) every focal-length column must be reproduced at its header wavelength."""
    toks = row["tokens"]
    if not _close(toks[0], D, abs_=0.06):
        raise Skip("catalogue row diameter mismatch")
    rest = toks[1:]
    concave = lt in ("plano-concave", "bi-concave")
    thick = [t for t in rest if 0 < t < 0.6 * D]
    big = [t for t in rest if t not in thick]
    if f_store is not None:
        if wl is None:
            raise Skip("design wavelength not stated")
        if not any(_close(t, f_store) for t in big):
            raise Skip("catalogue row does not list the store focal length")
        rcands = [t for t in big if t > 0 and not _close(t, f_store)]
    elif r_store is not None:
        rcands = [t for t in big if t > 0 and _close(t, r_store)]
    else:
        raise Skip("no focal length or radius stated")
    if len(thick) == 1:
        pairs = [(thick[0], None)]
    elif len(thick) == 2:
        pairs = [(thick[0], thick[1]), (thick[1], thick[0])]
    else:
        raise Skip("catalogue thickness columns ambiguous")
    sols = []
    for R in rcands:
        fcols = [t for t in big if t != R and ((t < 0) == concave)]
        if f_store is not None:
            targets = [(wl, f_store)]
        else:
            wls = _distinct(row["header_wl"])
            if not wls or len(wls) != len(fcols):
                continue
            targets = list(zip(wls, fcols))
        for tc, te in pairs:
            s1 = "concave" if concave else "convex"
            s2, r2 = (s1, R) if lt.startswith("bi") else ("plano", None)
            try:
                _, surfs = lens_surfaces(s1, R, s2, r2, tc, glass)
            except Skip:
                continue
            if te is not None and abs(edge_thickness(surfs, D) - te) > ET_TOL:
                continue
            ok = True
            for w, f in targets:
                try:
                    e, _ = efl_bfl(surfs, w, D)
                except ValueError:
                    ok = False
                    break
                f = -abs(f) if concave else abs(f)
                if abs(e - f) > EFL_TOL * abs(f):
                    ok = False
                    break
            if ok:
                w, f = targets[-1]
                sols.append({"R": R, "tc": tc, "te": te, "f": -abs(f) if concave else abs(f), "wl": w,
                             "surfaces": surfs, "line": row["line"], "columns": targets})
    if not sols:
        if not rcands:
            raise Skip("catalogue row: no radius column")
        raise Skip("traced EFL does not reproduce stated focal length (catalogue row)")
    if len({(s["R"], s["tc"]) for s in sols}) > 1:
        raise Skip("catalogue row ambiguous (several radius/thickness readings fit)")
    return sols[0]


def lens_part(v: dict, fam: dict) -> Part:
    off = offer(v)
    sku = off.sku
    a = attrs(v)
    lt = fam["lens_type"]
    glass, note = material_of(a, fam["desc"])
    D = part_diameter(sku)
    dstore = length_mm(a.get("diameter") or a.get("dimension") or "")
    if D is None or dstore is None or abs(D - dstore) > 0.06:
        raise Skip("diameter in item code does not match store diameter")
    f_store = r_store = None
    m = re.match(r"(\d+(?:\.\d+)?)", a.get("focal length", ""))
    if m:
        f_store = float(m.group(1))
    m = re.match(r"(\d+(?:\.\d+)?)", a.get("radius", ""))
    if m:
        r_store = float(m.group(1))
    if f_store is None and r_store is None:
        raise Skip("no focal length or radius stated")
    wl = store_wavelength(a, fam["desc"], glass)
    rows = catalog().get(sku, [])
    if not rows:
        raise Skip("unverifiable prescription: item not in catalogue tables (no radius/thickness)")
    sols, errs = [], []
    for row in rows:
        try:
            sols.append(solve_row(row, lt, D, glass, wl, f_store, r_store))
        except Skip as e:
            errs.append(str(e))
    if not sols:
        raise Skip(errs[0] if errs else "no usable catalogue row")
    s = sols[0]
    if any(not _close(x["R"], s["R"], rel=0.001, abs_=0.011) or x["tc"] != s["tc"] for x in sols):
        raise Skip("catalogue rows disagree on radius/thickness")
    check = verify_lens(s["surfaces"], lt, s["f"], s["wl"], D, et=s["te"], et_tol=ET_TOL)
    independent = list(check.get("independent_checks", []))
    check["method"] = ("radius + centre thickness from vendor catalogue PDF (OCR text) traced; "
                       "radius reproduces stated focal length" + ("; stated ET consistent" if s["te"] else ""))
    check["focal_length_source"] = "store" if f_store is not None else "catalogue"
    check["radius_source"] = "store" if r_store is not None else "catalogue"
    check["catalogue_lines"] = [x["line"] for x in sols]
    if f_store is None:
        check["catalogue_focal_columns_verified"] = [{"wavelength_nm": w, "f_mm": f} for w, f in s["columns"]]
    check["tc_independently_verified"] = s["te"] is not None
    roc = fam.get("roc_table", {})
    if lt == "plano-convex" and f_store in roc:
        agree = _close(roc[f_store], s["R"], rel=0.005)
        check["store_roc_table_mm"] = roc[f_store]
        check["store_roc_table_agrees"] = agree
        if agree and s["wl"] == wl:
            independent.append("store FL-to-ROC table")
    check["independent_checks"] = independent
    if note:
        check["material_note"] = note
    spec = LensSpec(lens_type=lt, diameter_mm=D, efl_mm=s["f"], design_wavelength_nm=s["wl"],
                    surfaces=s["surfaces"], edge_thickness_mm=s["te"], materials=[glass],
                    clear_aperture_mm=round(0.85 * D, 3) if "85% of diameter" in fam["desc"] else None)
    title = f"{fam['title']}, Ø{D:g} mm, f={s['f']:g} mm"
    t = now()
    return Part(id=f"{VENDOR}:{sku}", vendor=VENDOR, part_number=sku, title=title, category="lens",
                family=fam["title"], offer=off, coating=Coating(kind="uncoated", text="supplied uncoated"),
                lens=spec, checks={"prescription": check},
                sources=[Source(kind="storefront-api", url=v["_api_url"], retrieved_at=t),
                         Source(kind="catalog-pdf", url=CATALOG_URL, retrieved_at=t,
                                note=f"text lines {check['catalogue_lines']}")])


# ------------------------------------------------------------------ mirrors

def wl_band(s: str, desc: str) -> tuple[float, float] | None:
    s = norm(s)
    m = re.search(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*nm", s)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*nm", s)
    if m:
        w = float(m.group(1))
        # broadband families: "Wavelength Table ... 800 650-1000nm"
        for c, lo, hi in re.findall(r"\b(\d{3,4})\s+(\d{3,4})\s*-\s*(\d{3,4})\s*nm", desc):
            if float(c) == w:
                return float(lo), float(hi)
        return w, w
    return None


def refl_spec(desc: str) -> str:
    m = (re.search(r"reflectance of at least (\d+(?:\.\d+)?)\s*%", desc, re.I)
         or re.search(r"at least (\d+(?:\.\d+)?)\s*% reflectance", desc, re.I))
    if not m:
        return "HR"
    avg = "avg" if re.search(r"average reflectance", desc, re.I) else ""
    return f"R{avg}>{m.group(1)}%"


def mirror_coating(fam_title: str, a: dict, desc: str) -> Coating:
    t = fam_title.lower()
    kind = ("protected-gold" if "gold" in t else "protected-silver" if "silver" in t
            else "protected-aluminum" if "alumin" in t else "dielectric")
    bands = []
    spec = refl_spec(desc)
    for k in sorted(k for k in a if k.startswith("wavelength")):
        b = wl_band(a[k], desc)
        if b:
            bands.append(CoatingBand(min_nm=b[0], max_nm=b[1], spec=spec))
    aoi_txt = a.get("aoi - polarization") or a.get("aoi -polarization") or a.get("aoi") or ""
    aoi = None
    m = re.match(r"(\d+(?:\.\d+)?)", aoi_txt)
    if m:
        aoi = (float(m.group(1)), float(m.group(1)))
    pol = a.get("polarization")
    text = "; ".join(x for x in [fam_title, f"wavelength {', '.join(a[k] for k in sorted(a) if k.startswith('wavelength'))}",
                                 f"AOI/pol {aoi_txt}" if aoi_txt else "", f"pol {pol}" if pol else ""] if x)
    return Coating(kind=kind, bands=bands, aoi_deg=aoi, text=text)


def mirror_part(v: dict, fam: dict) -> Part:
    off = offer(v)
    a = attrs(v)
    sub_type = (a.get("substrate type") or "").lower()
    if sub_type and "plane" not in sub_type and "flat" not in sub_type:
        raise Skip("curved mirror without stated radius")
    D, t = dimension(a.get("dimension") or "")
    if D is None:
        raise Skip("no diameter stated (or non-round mirror)")
    raw = (a.get("material") or "").upper()
    sub = MATERIALS.get(raw, (a.get("material"), None))[0]
    m = MirrorSpec(shape="flat", diameter_mm=D, thickness_mm=t, substrate=sub,
                   clear_aperture_mm=round(0.85 * D, 3) if re.search(r">\s*85% of diameter", fam["desc"]) else None)
    coat = mirror_coating(fam["title"], a, fam["desc"])
    tm = now()
    return Part(id=f"{VENDOR}:{off.sku}", vendor=VENDOR, part_number=off.sku,
                title=f"{fam['title']}, Ø{D:g} mm", category="mirror", family=fam["title"], offer=off,
                coating=coat, mirror=m, checks={},
                sources=[Source(kind="storefront-api", url=v["_api_url"], retrieved_at=tm)])


# ------------------------------------------------------------------ CLI

def _raise(msg: str):
    def go():
        raise Skip(msg)
    return go


def items(products: list[dict], log=lambda *a: None):
    seen_names: set[str] = set()
    for p in products:
        kind, sub = classify(p)
        title = _text(p.get("name"))
        key = f"family:{p['id']}:{title}"
        if kind == "other":
            continue
        if kind == "skip":
            yield key, _raise(sub)
            continue
        if p.get("type") != "variable":
            yield key, _raise("no online price / not orderable online" if not p.get("is_purchasable")
                              else "simple product without variations")
            continue
        if title in seen_names:      # the shop lists some families twice (two categories)
            continue
        seen_names.add(title)
        desc_html = html.unescape((p.get("short_description") or "") + (p.get("description") or ""))
        fam = {"id": p["id"], "title": re.sub(r"\s*\([A-Z/ ]+\)\s*$", "", title), "desc": _text(desc_html),
               "lens_type": sub, "roc_table": roc_table(desc_html)}
        try:
            vs = variations(p["id"])
        except Exception as e:  # noqa: BLE001
            yield key, _raise(f"variations not fetched: {e}"[:100])
            continue
        api_url = f"{API}?{urlencode({'type': 'variation', 'parent': p['id']})}"
        log(f"[{kind}] {title}: {len(vs)} variations")
        for v in vs:
            v["_api_url"] = api_url
            k = sku_of(v) or f"variation:{v.get('id')}"
            yield k, ((lambda v=v: lens_part(v, fam)) if kind == "lens" else (lambda v=v: mirror_part(v, fam)))


def cli(argv: list[str]) -> None:
    import argparse

    from .base import run
    ap = argparse.ArgumentParser(prog="optoparts import lambda_research")
    ap.add_argument("--match", help="only product families whose name contains this substring")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    def log(s):
        print(s, file=sys.stderr, flush=True)

    prods = all_products()
    if a.match:
        prods = [p for p in prods if a.match.lower() in _text(p.get("name")).lower()]
    if a.list:
        for p in prods:
            print(p["id"], classify(p), _text(p.get("name")))
        return
    run(VENDOR, items(prods, log), verbose=a.verbose, dry_run=a.dry_run)

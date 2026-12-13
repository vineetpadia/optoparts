"""Newport (MKS Instruments) importer.

* Discovery: the product sitemap linked from https://www.newport.com/robots.txt
  (``/occ/v2/newport/sitemap/product-en-usd.xml``): one request lists every product SKU. Lens and
  mirror SKUs are selected by Newport's part-number families (KPX, PAC, 10D20, 10DC..., see
  ``LENS_PREFIXES`` / ``MIRROR_RE``); each candidate's family is then confirmed from the API.
* Price / availability / specifications: the anonymous SAP Commerce OCC product endpoint the
  website itself uses (``/occ/v2/newport/products/{sku}``). Only items marked ``purchasable`` with
  a ``BUY`` price are imported; quote-only items are skipped.
* Geometry: the listing's classification attributes (R, R2, R3, Tc, Tc1, Tc2, material) and, when
  the listing links one (``requiresLogin: false``), the per-item Zemax file, which is parsed with
  ``optoparts.zmx`` and used as a cross-check (or as the primary source when the listing lacks
  part of the prescription). A prescription is accepted only if optoparts' ray tracer reproduces
  the stated EFL *and* BFL (same tolerances as the Thorlabs importer). Disagreeing sources that
  both verify are refused as ambiguous.
* Mirrors: flat and spherical (concave/convex) round mirrors; ROC must be consistent with the
  stated focal length.
* Politeness: robots.txt Crawl-delay 10 s is applied to every Newport/MKS host via HOST_DELAYS;
  everything goes through ``optoparts.http`` (shared cross-process rate limiter + cache). No
  login, cart or checkout paths are touched. Vendor files are cached under .cache/ only; part
  records store derived facts plus source URLs.
"""
from __future__ import annotations

import html
import re
import statistics
import sys
from datetime import datetime, timezone
from urllib.parse import quote

from .. import http, materials, zmx
from ..schema import (Coating, CoatingBand, LensSpec, MirrorSpec, Offer, Part, PriceTier,
                      Source, Surface)
from .base import Skip
from .thorlabs import _efl_bfl, _sag, physically_valid

VENDOR = "newport"
API = "https://api.p1.mks.com/occ/v2/newport"
SITE = "https://www.newport.com"
SITEMAP = API + "/sitemap/product-en-usd.xml"
CRAWL_DELAY_S = 10.0  # www.newport.com/robots.txt: "Crawl-delay: 10"
for _h in ("www.newport.com", "api.p1.mks.com", "newport.com", "www.mks.com"):
    http.HOST_DELAYS[_h] = max(http.HOST_DELAYS.get(_h, 0.0), CRAWL_DELAY_S)

# Only the attributes needed (the default FULL response is ~140 kB because of accessory tables).
FIELDS = ("code,name,summary,purchasable,price(FULL),stock(FULL),classifications(FULL),"
          "resources(FULL),baseProduct,baseProductName,url,stockAvailability,showPrice,isObsolete,"
          "volumePrices(FULL),showCart,showQuote,suppress,neverShowPDP")
PRICE_MAX_AGE_S = 24 * 3600
SITEMAP_MAX_AGE_S = 7 * 24 * 3600

# Same tolerance philosophy as thorlabs.solve_lens: EFL within 1.5 %, BFL within max(3 %, 0.3 mm).
EFL_TOL = 0.015
BFL_TOL = 0.03
BFL_ABS_TOL = 0.3
ROC_F_TOL = 0.02

# Lens families in import priority order (most common first).
LENS_PREFIXES = ["KPX", "PAC", "KBX", "KPC", "KBC", "SPX", "SBX", "SPC", "SBC", "NAC", "SFPX",
                 "MSCP", "MSCN", "CAPX", "SAPX", "ZNPX", "AMPX"]
# Flat / spherical mirror families: <size><substrate code><...>, e.g. 10D20ER.2, 05Z40AL.2,
# 10Q20BB.1, 10QM20HM.15, 10DC500ER.2, 10BV100UF.20, 3MD20BD.1, 10CM00SR.30F, square 10SJ00ER.3,
# rectangular 10RQ00UB.2. (E = elliptical and SD = D-shaped are not enumerated: the schema has no
# outline for them; DD (D-shaped) is enumerated but refused by shape.)
MIRROR_RE = re.compile(r"^(\d{1,2})(D|DD|Z|Q|QM|QE|DC|MD|B|BV|CM|CV|J|SJ|K|RQ)(\d+)")


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


# ------------------------------------------------------------------ discovery

def sitemap_skus(max_age_s: float = SITEMAP_MAX_AGE_S) -> list[str]:
    xml = http.fetch(SITEMAP, max_age_s=max_age_s).decode("utf-8", "replace")
    return parse_sitemap(xml)


def parse_sitemap(xml: str) -> list[str]:
    out = []
    for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml):
        m = re.search(r"/p/([^/?#]+)$", html.unescape(loc))
        if m:
            out.append(m.group(1))
    return out


def lens_family(sku: str) -> str | None:
    m = re.match(r"^([A-Z]+)\d", sku)
    return m.group(1) if m and m.group(1) in LENS_PREFIXES else None


def is_mirror_candidate(sku: str) -> bool:
    return bool(MIRROR_RE.match(sku))


def candidates(skus: list[str], kinds=("lens", "mirror"), prefixes: list[str] | None = None) -> list[str]:
    """Candidate SKUs ordered by family priority (lenses first, then mirrors)."""
    out: list[str] = []
    if "lens" in kinds:
        for p in LENS_PREFIXES:
            if prefixes and p not in prefixes:
                continue
            out += sorted(s for s in skus if lens_family(s) == p)
    if "mirror" in kinds:
        mir = [s for s in skus if is_mirror_candidate(s)]
        if prefixes:
            mir = [s for s in mir if any(s.startswith(p) or MIRROR_RE.match(s).group(2) == p for p in prefixes)]
        # most common sizes/substrates first: 1" then 1/2" then 2", Borofloat (D) before others
        order = {"D": 0, "DC": 1, "Q": 2, "Z": 3, "QM": 4, "BV": 5, "B": 6}
        size = {"10": 0, "05": 1, "20": 2}
        mir.sort(key=lambda s: (order.get(MIRROR_RE.match(s).group(2), 9),
                                size.get(MIRROR_RE.match(s).group(1), 9), s))
        out += mir
    return out


def product_url(sku: str) -> str:
    return f"{API}/products/{quote(sku, safe='')}"


def get_product(sku: str, max_age_s: float = PRICE_MAX_AGE_S, attempts: int = 3) -> dict:
    """Product JSON; transient network/5xx errors are retried (each retry still goes through the
    shared rate limiter). 4xx errors (e.g. a sitemap SKU without a live listing) are not retried."""
    import time
    import urllib.error
    for i in range(attempts):
        try:
            return http.get_json(f"{product_url(sku)}?fields={FIELDS}&curr=USD", max_age_s=max_age_s)
        except urllib.error.HTTPError as e:
            if e.code < 500 or i == attempts - 1:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if i == attempts - 1:
                raise
        time.sleep(30 * (i + 1))
    raise AssertionError("unreachable")


# ------------------------------------------------------------------ attribute helpers

def clean(v: str) -> str:
    v = re.sub(r"<br\s*/?>", "; ", v, flags=re.I)
    v = re.sub(r"<[^>]+>", "", html.unescape(v))
    return re.sub(r"\s+", " ", v.replace("\u00ae", "").replace("\u2122", "")).strip()


def features(prod: dict) -> dict[str, str]:
    """Classification attributes keyed by the last part of the feature code (first wins)."""
    out: dict[str, str] = {}
    for c in prod.get("classifications") or []:
        for f in c.get("features") or []:
            key = f["code"].rsplit(".", 1)[-1].lower()
            vals = [clean(str(x.get("value", ""))) for x in f.get("featureValues") or []]
            if key not in out and vals:
                out[key] = "; ".join(v for v in vals if v)
    return out


def classification_codes(prod: dict) -> list[str]:
    return [c.get("code", "") for c in prod.get("classifications") or []]


_NUM = r"[-+−–]?\d+(?:\.\d+)?"


def length_mm(v: str | None, bare_ok: bool = True) -> float | None:
    """'51.680 mm' -> 51.68, '-6.861 mm', '10.622' (bare numbers are mm). None for plano/∞."""
    if v is None:
        return None
    s = v.strip().replace("−", "-").replace("–", "-")
    if re.fullmatch(r"(?i)(plano|flat|infinity|∞|inf)", s):
        return None
    m = re.fullmatch(r"(" + _NUM + r")\s*(mm)?", s)
    if not m or (m.group(2) is None and not bare_ok):
        raise Skip(f"unparseable length {v!r}")
    return float(m.group(1))


def wavelength_nm(v: str | None) -> float | None:
    """'589 nm', '2.94 µm', '486.1, 587.6, 656.3 nm' (unit applies to the preceding list)."""
    if not v:
        return None
    vals: list[float] = []
    pending: list[float] = []
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(nm|µm|μm|um)?", v):
        pending.append(float(num))
        if unit:
            f = 1000.0 if unit != "nm" else 1.0
            vals += [x * f for x in pending]
            pending = []
    if not vals:
        return None
    for d in (587.6, 589.0, 589.3, 588.0):
        if d in vals:
            return d
    return sorted(vals)[len(vals) // 2]


def band_nm(text: str) -> tuple[float, float] | None:
    """'430-700 nm', '1.1-20 µm', '480-20000 nm', '1064 nm', '10.6 µm' -> (lo, hi) nm."""
    t = text.replace("–", "-").replace(",", "")
    unit = {"nm": 1.0, "µm": 1000.0, "μm": 1000.0, "um": 1000.0}
    m = re.search(r"(\d+(?:\.\d+)?)\s*(nm|µm|μm|um)?\s*-\s*(\d+(?:\.\d+)?)\s*(nm|µm|μm|um)", t)
    if m:
        fhi = unit[m.group(4)]
        flo = unit[m.group(2)] if m.group(2) else fhi
        return float(m.group(1)) * flo, float(m.group(3)) * fhi
    m = re.search(r"(\d+(?:\.\d+)?)\s*(nm|µm|μm|um)\b", t)
    if m:
        w = float(m.group(1)) * unit[m.group(2)]
        return w, w
    return None


def clear_aperture(v: str | None, diameter: float) -> float | None:
    if not v:
        return None
    m = re.search(r"central\s*(\d+(?:\.\d+)?)\s*%", v)
    if m:
        return round(diameter * float(m.group(1)) / 100, 3)
    m = re.fullmatch(r"[≥>]?\s*(\d+(?:\.\d+)?)\s*mm", v.strip())
    return float(m.group(1)) if m else None


def canon_material(name: str) -> str | None:
    p = materials.resolve(name)
    return materials.get(name).name if p else None


def material_list(v: str | None) -> list[str]:
    if not v:
        return []
    return [x.strip() for x in re.split(r"\s*/\s*", v) if x.strip()]


# ------------------------------------------------------------------ offer

def stock_flag(prod: dict) -> bool | None:
    s = (prod.get("stockAvailability") or "").strip().lower()
    if s == "in stock":
        return True
    if re.search(r"\d+\s*(day|week)", s):
        return False
    return None


def make_offer(prod: dict) -> Offer:
    price = prod.get("price") or {}
    value = price.get("value")
    # The website shows an add-to-cart button only when showCart is true; showQuote marks
    # request-a-quote listings. A missing showCart flag is not accepted as proof of purchasability.
    buyable = bool(prod.get("purchasable") and price.get("priceType") == "BUY" and value and value > 0
                   and prod.get("showPrice", True) and prod.get("showCart") is True
                   and not prod.get("showQuote") and not prod.get("suppress") and not prod.get("neverShowPDP"))
    if not buyable:
        raise Skip("not purchasable online with a BUY price (quote-only)")
    if prod.get("isObsolete"):
        raise Skip("listing marked obsolete (sold while stocks last, availability 'Contact Us')")
    cur = price.get("currencyIso") or "USD"
    if cur != "USD":
        raise Skip(f"unexpected currency {cur}")
    tiers = []
    for vp in prod.get("volumePrices") or []:
        q, v = vp.get("minQuantity"), vp.get("value")
        if q and v and v > 0 and vp.get("currencyIso", cur) == cur:
            tiers.append(PriceTier(min_quantity=int(q), unit_price=float(v)))
    return Offer(vendor=VENDOR, sku=prod["code"], url=f"{SITE}/p/{quote(prod['code'], safe='.-')}",
                 currency=cur, unit_price=float(value), tiers=tiers, buyable=True,
                 in_stock=stock_flag(prod), retrieved_at=now())


# ------------------------------------------------------------------ lenses

SHAPES = {"plano-convex": "plano-convex", "plano-concave": "plano-concave", "bi-convex": "bi-convex",
          "biconvex": "bi-convex", "double-convex": "bi-convex", "bi-concave": "bi-concave",
          "biconcave": "bi-concave", "double-concave": "bi-concave",
          "positive meniscus": "positive-meniscus", "negative meniscus": "negative-meniscus"}
NEGATIVE_TYPES = ("plano-concave", "bi-concave", "negative-meniscus")


def lens_type(prod: dict, f: dict) -> str:
    codes = " ".join(classification_codes(prod)).lower()
    if "achromat" in codes or "achromat" in (f.get("lenstype") or "").lower():
        lt = (f.get("lenstype") or "").lower()
        if "doublet" not in lt or "air" in lt or "triplet" in lt:
            raise Skip(f"unsupported lens type: {f.get('lenstype') or 'achromat'}")
        return "achromatic-doublet"
    if "spherical_lenses" not in codes:
        raise Skip("unsupported lens type: " + (", ".join(classification_codes(prod)) or "no classification"))
    shape = (f.get("lensshape") or "").strip().lower()
    if shape not in SHAPES:
        raise Skip(f"unsupported lens type: {f.get('lensshape') or 'unknown shape'}")
    return SHAPES[shape]


def api_prescription(lt: str, f: dict) -> list[Surface]:
    """Prescription from listing attributes, in the schema's reference orientation."""
    r1 = length_mm(f.get("radiusofcurvature"))
    r2 = length_mm(f.get("radius2")) if f.get("radius2") else None
    if lt == "achromatic-doublet":
        r3 = length_mm(f.get("radius3")) if f.get("radius3") else None
        t1 = length_mm(f.get("thicknesscenter1")) if f.get("thicknesscenter1") else None
        t2 = length_mm(f.get("thicknesscenter2")) if f.get("thicknesscenter2") else None
        mats = [canon_material(m) for m in material_list(f.get("lensmaterial"))]
        if r1 is None or r2 is None or not f.get("radius3"):
            raise Skip("listing lacks doublet radii")
        if t1 is None or t2 is None:
            raise Skip("listing lacks doublet element thicknesses")
        if len(mats) != 2 or None in mats:
            raise Skip(f"listing does not name two known doublet glasses: {f.get('lensmaterial')}")
        return [Surface(radius_mm=r1, thickness_mm=t1, material=mats[0]),
                Surface(radius_mm=r2, thickness_mm=t2, material=mats[1]),
                Surface(radius_mm=r3, thickness_mm=0, material="AIR")]
    tc = length_mm(f.get("centerthickness"))
    glass = canon_material(f.get("lensmaterial") or "")
    if tc is None or tc <= 0:
        raise Skip("listing lacks center thickness")
    if glass is None:
        raise Skip(f"unrecognised lens material: {f.get('lensmaterial')}")
    if r1 is None:
        raise Skip("listing lacks radius of curvature")
    R = abs(r1)
    if lt == "plano-convex":
        s = [(R, None)]
    elif lt == "plano-concave":
        s = [(-R, None)]
    elif lt in ("bi-convex", "bi-concave"):
        sg = 1 if lt == "bi-convex" else -1
        R2 = abs(r2) if r2 is not None else R
        s = [(sg * R, -sg * R2)]
    else:  # meniscus: needs both signed radii
        if r2 is None:
            raise Skip("listing lacks second meniscus radius")
        s = [(r1, r2)]
    a, b = s[0]
    return [Surface(radius_mm=a, thickness_mm=tc, material=glass),
            Surface(radius_mm=b, thickness_mm=0, material="AIR")]


def edge_thickness(surfs: list[Surface], diameter: float) -> float:
    r = diameter / 2
    return sum(a.thickness_mm - _sag(a.radius_mm, r) + _sag(b.radius_mm, r) for a, b in zip(surfs, surfs[1:]))


def trace_check(surfs: list[Surface], efl: float, bfl: float, wl: float, diameter: float) -> dict:
    """Trace; return the check record (passed True/False). Never loosens tolerances."""
    rec = {"efl_stated_mm": efl, "bfl_stated_mm": bfl, "wavelength_nm": wl}
    if not physically_valid(surfs, diameter):
        return {**rec, "passed": False, "reason": "non-positive edge thickness"}
    try:
        e, b = _efl_bfl(surfs, wl, diameter)
    except Exception as ex:  # noqa: BLE001 - e.g. wavelength outside glass data range
        return {**rec, "passed": False, "reason": f"trace failed: {ex}"[:120]}
    ok = abs(e - efl) <= EFL_TOL * abs(efl) and abs(b - bfl) <= max(BFL_TOL * abs(bfl), BFL_ABS_TOL)
    return {**rec, "efl_traced_mm": round(float(e), 3), "bfl_traced_mm": round(float(b), 3),
            "efl_err_pct": round(100 * abs(e - efl) / abs(efl), 4), "bfl_err_mm": round(abs(b - bfl), 4),
            "passed": bool(ok)}


def zmx_resource(prod: dict) -> str | None:
    for r in prod.get("resources") or []:
        url = r.get("pdfUrl") or ""
        title = (r.get("title") or "").lower()
        ft = (r.get("fileType") or "").upper()
        if r.get("requiresLogin"):
            continue
        if ft == "ZMX" or url.lower().endswith(".zmx") or (
                ft == "ZIP" and ("zemax" in title or "zemax" in url.lower()
                                 or (r.get("resourceType") or r.get("code")) == "Software")):
            return url if url.startswith("http") else SITE + url
    return None


# Legacy Schott names used in some older Newport ZMX files that the materials DB lacks, mapped to the
# current lead-free equivalent (same nd to 1e-4). Only used for the ZMX cross-check / ZMX-primary path,
# where the result must still reproduce the stated EFL and BFL.
ZMX_GLASS_ALIASES = {"BAK4": "N-BAK4"}


def zmx_prescription(url: str) -> tuple[list[Surface], dict]:
    z = zmx.parse(zmx.extract(http.fetch(url)))
    group = zmx.lens_group(z)
    surfs = []
    raw_glasses = []
    for R, t, g in group:
        if g != "AIR":
            raw_glasses.append(g)
            c = canon_material(g) or canon_material(ZMX_GLASS_ALIASES.get(g.upper(), ""))
            if c is None:
                raise Skip(f"ZMX glass not in materials DB: {g}")
            g = c
        surfs.append(Surface(radius_mm=R, thickness_mm=t, material=g))
    return surfs, {"zmx_glasses": raw_glasses, "zmx_wavelength_nm": z.primary_wavelength_nm}


def _flip(surfs: list[Surface]) -> list[Surface]:
    n = len(surfs)
    out = []
    for i in range(n):
        src = surfs[n - 1 - i]
        out.append(Surface(radius_mm=None if src.radius_mm is None else -src.radius_mm,
                           thickness_mm=surfs[n - 2 - i].thickness_mm if i < n - 1 else 0.0,
                           material=surfs[n - 2 - i].material if i < n - 1 else "AIR"))
    return out


def same_material(a: str, b: str, wl: float, tol: float = 2e-3) -> bool:
    """Same glass, allowing legacy/new names of one glass (BK7 vs N-BK7): equal index at wl."""
    if a.upper() == b.upper():
        return True
    try:
        return abs(materials.n(a, wl) - materials.n(b, wl)) <= tol
    except Exception:  # noqa: BLE001
        return False


def same_prescription(a: list[Surface], b: list[Surface], wl: float = 587.6, r_rel=2e-3, t_abs=0.011) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if (x.radius_mm is None) != (y.radius_mm is None):
            # a very long radius vs flat counts as different: listings print radii, not curvatures
            return False
        if x.radius_mm is not None and abs(x.radius_mm - y.radius_mm) > r_rel * abs(x.radius_mm) + 1e-3:
            return False
        if abs(x.thickness_mm - y.thickness_mm) > t_abs or not same_material(x.material, y.material, wl):
            return False
    return True


def parse_lens(prod: dict, use_zmx: bool = True) -> tuple[LensSpec, Coating, dict, str | None]:
    f = features(prod)
    lt = lens_type(prod, f)
    diameter = length_mm(f.get("diameter"), bare_ok=False)
    efl = length_mm(f.get("effectivefocallength"), bare_ok=False) if f.get("effectivefocallength") else None
    bfl = length_mm(f.get("focallengthback"), bare_ok=False) if f.get("focallengthback") else None
    wl = wavelength_nm(f.get("designwavelength") or f.get("designwavelengths"))
    if not diameter:
        raise Skip("listing lacks diameter")
    if efl is None:
        raise Skip("listing states no EFL")
    if bfl is None:
        raise Skip("listing states no BFL (cannot verify prescription)")
    if wl is None:
        raise Skip("listing states no design wavelength")
    if lt in NEGATIVE_TYPES and efl > 0:
        efl = -efl
    if efl < 0 and bfl > 0 and lt in NEGATIVE_TYPES:
        bfl = -bfl

    api_surfs, api_reason = None, None
    try:
        api_surfs = api_prescription(lt, f)
    except Skip as e:
        api_reason = str(e)
    zurl = zmx_resource(prod) if use_zmx else None
    z_surfs, z_meta, z_reason = None, {}, None
    if zurl:
        try:
            z_surfs, z_meta = zmx_prescription(zurl)
        except Exception as e:  # noqa: BLE001 - recorded, the listing may still verify on its own
            z_reason = (str(e).split("\n")[0] or type(e).__name__)[:120]

    checks: dict = {}
    api_chk = trace_check(api_surfs, efl, bfl, wl, diameter) if api_surfs else None
    z_chk, z_orient = None, None
    if z_surfs:
        z_chk = trace_check(z_surfs, efl, bfl, wl, diameter)
        z_orient = "as-file"
        if not z_chk["passed"]:
            alt = trace_check(_flip(z_surfs), efl, bfl, wl, diameter)
            if alt["passed"]:
                z_surfs, z_chk, z_orient = _flip(z_surfs), alt, "reversed"

    if api_chk and api_chk["passed"]:
        surfaces, primary, check = api_surfs, "listing-attributes", api_chk
        if z_surfs is not None:
            agree = (same_prescription(api_surfs, z_surfs, wl)
                     or same_prescription(api_surfs, _flip(z_surfs), wl))
            checks["zmx_crosscheck"] = {"url": zurl, "agrees": agree, "zmx_trace_passed": z_chk["passed"],
                                        **z_meta}
            if not agree and z_chk["passed"]:
                raise Skip("ambiguous prescription: listing and ZMX differ and both reproduce EFL/BFL")
        elif zurl:
            checks["zmx_crosscheck"] = {"url": zurl, "agrees": None, "error": z_reason}
    elif z_chk and z_chk["passed"]:
        # Listing attributes are incomplete or fail; the vendor's own Zemax model verifies.
        listed = [canon_material(m) for m in material_list(f.get("lensmaterial"))]
        zg = [s.material for s in z_surfs if s.material != "AIR"]
        if listed and None not in listed and (len(listed) != len(zg) or not all(
                same_material(x, y, wl) for x, y in zip(listed, zg))):
            raise Skip("ZMX glasses disagree with listing material")
        tc_total = length_mm(f.get("centerthickness")) if f.get("centerthickness") else None
        zt = sum(s.thickness_mm for s in z_surfs)
        if tc_total is not None and abs(tc_total - zt) > 0.05:
            raise Skip("ZMX center thickness disagrees with listing")
        surfaces, primary, check = z_surfs, "zmx", z_chk
        checks["zmx_primary"] = {"url": zurl, "orientation": z_orient, "listing_reason": api_reason,
                                 "listing_trace": api_chk, "listing_center_thickness_mm": tc_total, **z_meta}
    else:
        if api_chk is None and z_chk is None:
            raise Skip(api_reason or "no prescription available")
        raise Skip("no prescription reproduces the stated EFL/BFL")
    check["source"] = primary
    check["candidates_tested"] = "listing attributes" + (" + ZMX" if z_surfs else "")
    checks["prescription"] = check
    te_stated = length_mm(f.get("edgethickness"), bare_ok=False) if f.get("edgethickness") else None
    if te_stated is not None:
        te = edge_thickness(surfaces, diameter)
        checks["edge_thickness"] = {"stated_mm": te_stated, "computed_mm": round(te, 3),
                                    "diff_mm": round(abs(te - te_stated), 3)}
    ar = f.get("antireflectioncoating") or ""
    ctype = f.get("coatingtype")
    code = f.get("coatingcode")
    if not ar or ar.lower().startswith("uncoated"):
        coating = Coating(kind="uncoated", bands=[], text=None)
    else:
        b = band_nm(ar)
        kind = "V-coat" if b and b[0] == b[1] and "broad" not in (ctype or "").lower() else "broadband-AR"
        rs = re.search(r"R\s*(avg|abs|max)?\s*([<≤])\s*(\d+(?:\.\d+)?)\s*%", f"{ar} {ctype or ''}")
        spec_s = f"R{rs.group(1) or ''}<{rs.group(3)}%" if rs else "AR"
        coating = Coating(kind=kind, bands=[CoatingBand(min_nm=b[0], max_nm=b[1], spec=spec_s)] if b else [],
                          text="; ".join(x for x in (code, ctype, ar) if x) or None)
    mats = [s.material for s in surfaces if s.material != "AIR"]
    spec = LensSpec(lens_type=lt, diameter_mm=diameter, efl_mm=efl, bfl_mm=bfl, design_wavelength_nm=wl,
                    surfaces=surfaces, clear_aperture_mm=clear_aperture(f.get("clearaperture"), diameter),
                    edge_thickness_mm=te_stated, materials=mats)
    return spec, coating, checks, zurl if primary == "zmx" or z_surfs is not None else None


# ------------------------------------------------------------------ mirrors

def parse_reflectivity(text: str | None) -> list[CoatingBand]:
    """'Ravg>96%, Rmin>93% @ 480-1100 nm; Ravg>98.5% @ 1.1-20 µm' -> bands. Back-side AR segments
    ('AR.14: Tavg...') are ignored."""
    bands = []
    for seg in re.split(r";", text or ""):
        seg = seg.strip()
        if not seg or "@" not in seg:
            continue
        m = re.match(r"^([A-Z]{1,3}\.\d+\w*)\s*:\s*(.*)$", seg)
        if m:
            if m.group(1).startswith("AR"):
                continue
            seg = m.group(2)
        spec, _, rng = seg.partition("@")
        b = band_nm(rng)
        spec = re.sub(r"\s+", "", spec)
        if not b or not spec or spec[0] not in "R":
            continue
        bands.append(CoatingBand(min_nm=b[0], max_nm=b[1], spec=spec))
    return bands


def parse_mirror(prod: dict) -> tuple[MirrorSpec, Coating, dict]:
    f = features(prod)
    shape_s = (f.get("mirrorshape") or "").strip().lower()
    shape = {"round": "flat", "concave": "concave", "convex": "convex",
             "square": "flat", "rectangular": "flat", "rectangle": "flat"}.get(shape_s)
    if shape is None:
        raise Skip(f"unsupported mirror shape: {f.get('mirrorshape') or 'unknown'}")
    checks: dict = {}
    size = f.get("mirrorsize")
    outline, width, height = "round", None, None
    if shape_s in ("square", "rectangular", "rectangle"):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*mm", size or "")
        if not m:
            raise Skip("rectangular mirror listing lacks width x height")
        outline, width, height = "rectangular", float(m.group(1)), float(m.group(2))
        diameter = round((width ** 2 + height ** 2) ** 0.5, 3)
    else:
        diameter = length_mm(f.get("diameter"), bare_ok=False) if f.get("diameter") else None
        if not diameter:
            raise Skip("listing lacks diameter")
        if size:
            m = re.search(r"(\d+(?:\.\d+)?)\s*mm", size)
            if m and abs(float(m.group(1)) - diameter) > 0.05:
                raise Skip("mirror size disagrees with diameter")
    roc = efl = None
    if shape != "flat":
        r = f.get("radiusofcurvature") or f.get("radiusofcurviture")
        roc = abs(length_mm(r)) if r else None
        efl = length_mm(f.get("effectivefocallength")) if f.get("effectivefocallength") else None
        if roc is None:
            raise Skip("curved mirror listing has no radius")
        if efl is None:
            raise Skip("curved mirror listing states no focal length")
        ok = abs(roc / 2 - abs(efl)) <= ROC_F_TOL * abs(efl)
        checks["roc_vs_stated_f"] = {"roc_mm": roc, "f_stated_mm": efl, "passed": ok}
        if not ok:
            raise Skip("ROC inconsistent with stated focal length")
    th = f.get("thickness") or f.get("edgethickness") or f.get("centerthickness")
    thickness = length_mm(th, bare_ok=False) if th else None
    sub = f.get("material")
    substrate = None
    if sub:
        sub_c = re.sub(r"(?i)\b(grade\s*a|uv\s*grade|or equivalent|precision)\b", "", sub).strip()
        substrate = canon_material(sub) or (canon_material(sub_c) if sub_c else None) or sub
    acc = re.match(r"(λ/\d+|\d+(?:\.\d+)?\s*λ)", f.get("surfaceflatness") or "")
    bands = parse_reflectivity(f.get("reflectivity"))
    if not bands:
        raise Skip("no reflectance bands in listing")
    aoi = None
    a = (f.get("angleofincidence") or "").replace("–", "-")
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*°?\s*(?:-|to)\s*(\d+(?:\.\d+)?)\s*°", a)
    if m:
        aoi = (float(m.group(1)), float(m.group(2)))
    else:
        m = re.match(r"\s*(\d+(?:\.\d+)?)\s*°", a)
        if m:
            aoi = (float(m.group(1)), float(m.group(1)))
    ctype = f.get("coatingtype") or "unknown"
    kind = re.sub(r"[^a-z0-9]+", "-", ctype.lower()).strip("-") or "unknown"
    code = f.get("coatingcode")
    coating = Coating(kind=kind, bands=bands, aoi_deg=aoi,
                      text="; ".join(x for x in (code, ctype) if x))
    spec = MirrorSpec(shape=shape, diameter_mm=diameter, outline=outline, width_mm=width, height_mm=height,
                      roc_mm=roc, efl_mm=roc / 2 if roc else None,
                      thickness_mm=thickness, substrate=substrate,
                      surface_accuracy=acc.group(1).replace(" ", "") if acc else None,
                      clear_aperture_mm=clear_aperture(f.get("clearaperture"), diameter))
    return spec, coating, checks


# ------------------------------------------------------------------ main entry

def category(prod: dict) -> str | None:
    codes = " ".join(classification_codes(prod)).lower()
    if "lenses" in codes or "lens_" in codes:
        return "lens"
    if "mirror" in codes:
        return "mirror"
    return None


def import_product(prod: dict, use_zmx: bool = True) -> Part | None:
    if not prod.get("classifications"):
        raise Skip("listing has no specification attributes")
    cat = category(prod)
    if cat is None:
        return None
    title = clean(prod.get("summary") or prod.get("name") or prod["code"])
    if re.search(r"\bpack\b|\bqty\s*\d|\bkit\b|\bset\b|mounted", title, re.I):
        raise Skip("multi-piece pack, kit or mounted assembly")
    offer = make_offer(prod)
    t = now()
    sources = [Source(kind="storefront-api", url=product_url(prod["code"]), retrieved_at=t)]
    if cat == "lens":
        spec, coating, checks, zurl = parse_lens(prod, use_zmx=use_zmx)
        if zurl:
            sources.append(Source(kind="zemax", url=zurl, retrieved_at=t))
        kw = {"lens": spec}
    else:
        spec, coating, checks = parse_mirror(prod)
        kw = {"mirror": spec}
    return Part(id=f"{VENDOR}:{prod['code']}", vendor=VENDOR, part_number=prod["code"], title=title,
                category=cat, family=clean(prod.get("baseProductName") or "") or None, offer=offer,
                coating=coating, checks=checks, sources=sources, **kw)


def _thunk(sku: str, use_zmx: bool):
    def go():
        if re.search(r"-PK$", sku):
            raise Skip("multi-piece pack, kit or mounted assembly")
        try:
            prod = get_product(sku)
        except Exception as e:  # noqa: BLE001
            raise Skip(f"API error: {e}") from e
        return import_product(prod, use_zmx=use_zmx)
    return go


def verification_stats(vendor_dir=None) -> dict:
    """Summary of trace residuals over imported Newport lenses (for reports)."""
    from .. import store
    e, b, te = [], [], []
    src: dict[str, int] = {}
    for d in store.load_all():
        if d["vendor"] != VENDOR or d["category"] != "lens":
            continue
        p = d["checks"].get("prescription") or {}
        if "efl_err_pct" in p:
            e.append(p["efl_err_pct"])
            b.append(p["bfl_err_mm"])
        src[p.get("source", "?")] = src.get(p.get("source", "?"), 0) + 1
        if "edge_thickness" in d["checks"]:
            te.append(d["checks"]["edge_thickness"]["diff_mm"])
    zx = [d["checks"]["zmx_crosscheck"]["agrees"] for d in store.load_all()
          if d["vendor"] == VENDOR and "zmx_crosscheck" in d["checks"]]

    def q(v):
        return {"n": len(v), "median": round(statistics.median(v), 4), "max": round(max(v), 4)} if v else None
    return {"efl_err_pct": q(e), "bfl_err_mm": q(b), "edge_thickness_diff_mm": q(te), "prescription_source": src,
            "zmx_crosscheck": {"agree": zx.count(True), "disagree": zx.count(False), "unavailable": zx.count(None)}}


def cli(argv: list[str]) -> None:
    import argparse
    import json

    from .base import run
    p = argparse.ArgumentParser(prog="optoparts import newport")
    p.add_argument("skus", nargs="*", help="explicit SKUs (default: all lens/mirror families from the sitemap)")
    p.add_argument("--kinds", default="lens,mirror", help="comma list: lens,mirror")
    p.add_argument("--prefix", action="append", help="restrict to family prefixes, e.g. KPX PAC D DC")
    p.add_argument("--limit", type=int, help="max SKUs (after ordering)")
    p.add_argument("--per-family", type=int, help="at most N SKUs per family prefix (sampling)")
    p.add_argument("--no-zmx", action="store_true", help="skip the per-item Zemax cross-check")
    p.add_argument("--list", action="store_true", help="print candidate SKUs and exit")
    p.add_argument("--stats", action="store_true", help="print verification statistics of stored parts")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    if a.stats:
        print(json.dumps(verification_stats(), indent=2))
        return
    if a.skus:
        skus = a.skus
    else:
        skus = candidates(sitemap_skus(), kinds=tuple(a.kinds.split(",")), prefixes=a.prefix)
        if a.per_family:
            seen: dict[str, int] = {}
            keep = []
            for s in skus:
                fam = lens_family(s) or (MIRROR_RE.match(s).group(2) if MIRROR_RE.match(s) else "?")
                if seen.get(fam, 0) < a.per_family:
                    seen[fam] = seen.get(fam, 0) + 1
                    keep.append(s)
            skus = keep
        if a.limit:
            skus = skus[:a.limit]
    if a.list:
        print("\n".join(skus))
        print(f"{len(skus)} candidates", file=sys.stderr)
        return
    print(f"[newport] {len(skus)} candidate SKUs", file=sys.stderr, flush=True)
    run(VENDOR, ((s, _thunk(s, not a.no_zmx)) for s in skus), verbose=a.verbose, dry_run=a.dry_run)

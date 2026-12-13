"""Edmund Optics optical filters from Edmund's 2026 print catalogs (PDF text layer).

edmundoptics.com is bot-protected and never contacted. The source is the text layer of the
vendor's print catalogs stored locally under ``.cache/catalogs/edmund/`` (``pdftotext -layout``
output in ``.cache/catalogs/edmund/txt/``, pages separated by form feeds).

* Table headers and specification boxes in these PDFs are images, so every table is declared
  by hand in ``TABLES`` (read off the rendered page once): which leading columns it has, which
  stock-number/price column groups follow (one per diameter / size / mount variant) and the
  quantity break of each price column. Only the *values* come from the text layer.
* A row is accepted only if it fits the declared layout exactly (number of leading cells, then
  stock/price groups, then at most the declared trailing text column). Rows that don't fit are
  recorded as skips with the stock numbers they contain.
* Every stock number is a separate part; qty-1 price = ``unit_price``, further price columns
  become ``tiers``. Rows without a printed price are skipped.
* A stock number listed in several catalogs is built from the newest catalog; all listings are
  kept as sources.
* An existing ``data/parts/edmund/<stock>.json`` of another category (lens, mirror, ...) written
  by another importer is never overwritten.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..schema import ComponentSpec, Offer, Part, PriceTier, Source
from .base import Skip, run
from .edmund import CATALOGS, SITE, CatalogInfo, family_url

VENDOR = "edmund"
REPORT_NAME = "edmund-filters"
ROOT = Path(__file__).resolve().parents[3]
TXT_DIR = ROOT / ".cache" / "catalogs" / "edmund" / "txt"
PARTS_DIR = ROOT / "data" / "parts" / VENDOR
TXT_FILES = {"main": "main-catalog.txt", "laser": "laser-optics-L262.txt",
             "imaging": "imaging-optics-V263.txt"}

STOCK = re.compile(r"#(\d\d-\d{3})")
PRICE = re.compile(r"\$(\d{1,3}(?:,\d{3})*\.\d\d)")
PLACE = {"*", "–", "—", "-", "N/A", "NA", "‒"}
NUM = re.compile(r"^(?P<q>[<>≥≤~]=?)?\s*(?P<v>\d+(?:\.\d+)?)\s*(?P<u>nm|mm|µm|%)?"
                 r"(?:\s*(?P<tol>±\s*\d+(?:\.\d+)?)\s*(?:nm|mm|µm|%)?)?$")
SIZE = re.compile(r"^(?P<a>\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:(?P<dia>Dia\.?)|x\s*(?P<b>\d+(?:\.\d+)?)\s*(?:mm)?)?$")
RANGE = re.compile(r"^(?P<a>\d+(?:\.\d+)?)\s*(?P<ua>nm|µm)?\s*[-–]\s*(?P<b>\d+(?:\.\d+)?)\s*(?P<u>nm|µm)?$")
SIDE_TABS = {"optics", "optomechanics", "lasers", "microscopy", "imaging lenses", "cameras",
             "illumination", "targets", "testing &", "detection", "imaging filters &", "filters"}


# ------------------------------------------------------------------ declarations

@dataclass(frozen=True)
class V:
    """One stock-number column group: the variant's typed fields / attributes."""
    fields: tuple = ()          # ((field, value), ...) e.g. (("diameter_mm", 25.0),)
    attrs: tuple = ()           # ((key, value), ...)
    label: str = ""             # title fragment, e.g. "25mm Dia."


def D(mm: float, label: str | None = None, **attrs) -> V:
    """Round variant of diameter `mm`."""
    return V((("diameter_mm", float(mm)),), tuple(attrs.items()), label or f"{mm:g}mm Dia.")


def SQ(w: float, h: float | None = None, **attrs) -> V:
    h = w if h is None else h
    return V((("width_mm", float(w)), ("height_mm", float(h))), tuple(attrs.items()), f"{w:g} x {h:g}mm")


def A(label: str, **attrs) -> V:
    return V((), tuple(attrs.items()), label)


@dataclass(frozen=True)
class Table:
    catalog: str
    page: int
    name: str
    web: str | None
    subtype: str
    cols: tuple[str, ...] = ()          # leading cells (see COLS); '-' = ignored
    groups: tuple = ()                  # V, or a tuple of V sharing the group's price columns
    nprices: int = 1                    # price columns per group
    tiers: tuple[int, ...] = (1,)       # min quantity of each price column
    start: str | None = None            # regex of the line after which rows start
    end: str | None = None              # regex of the line where rows stop
    xcut: tuple[int, int] | None = None  # char-column slice (side-by-side tables)
    trail: str | None = None            # attribute name of a trailing text column
    gcols: tuple[str, ...] = ()         # per-group leading cells (before each group's stock numbers)
    lead_re: str | None = None          # regex (named groups in `cols` order) for the leading text
    price_rows: tuple[str, ...] = ()    # regexes of separate price rows (one per tier, one price per group)
    match: str | None = None            # only lines matching this regex are rows
    lines: tuple[int, int] | None = None  # 0-based line slice of the page (tables without anchors)
    stars: tuple = ()                   # ((n_stars, ((field, value), ...)), ...) footnotes on lead cells
    const: tuple = ()                   # ((field_or_attr, value), ...) for every row
    skip: str | None = None             # whole table not importable (reason)
    subtype_col: dict | None = None     # map of a cell value -> subtype


# leading column key -> typed ComponentSpec field (value parsed as number / range)
FIELDS = {"cwl": "center_wavelength_nm", "fwhm": "bandwidth_nm", "cut": "cut_wavelength_nm",
          "od": "optical_density", "dia": "diameter_mm", "thick": "thickness_mm",
          "ca": "clear_aperture_mm", "w": "width_mm", "h": "height_mm", "len": "length_mm",
          "range": "wavelength_range_nm", "material": "material"}
UNITS = {"cwl": "nm", "fwhm": "nm", "cut": "nm", "dia": "mm", "thick": "mm", "ca": "mm", "w": "mm",
         "h": "mm", "len": "mm", "range": "nm"}


def _attr_name(col: str) -> str:
    return col.split("=", 1)[1] if "=" in col else col


# ------------------------------------------------------------------ text helpers

def norm(s: str) -> str:
    return s.replace("−", "-").replace("\u00a0", " ").strip()


_R = r"\d+(?:\.\d+)?\s*(?:nm|µm)?\s*[-–]\s*\d+(?:\.\d+)?\s*(?:nm|µm)?"
TWO_RANGES = re.compile(rf"({_R}) ({_R})")


def tokenize(line: str) -> list[str]:
    """Cells of a layout line (split at 2+ spaces); cells that are several stock numbers /
    prices separated by single spaces are split further, as are text cells that end in a stock
    number / price ('Silicon #33-967') and two ranges joined by one space."""
    out = []
    line = re.sub(r"(#\d\d-\d{3})\*+", r"\1", norm(line))      # footnote marks on stock numbers
    line = re.sub(r"(^|\s)N (?=#\d\d-\d{3})", r"\1  ", line)    # 'N' = new-product marker
    raw = []
    for c in re.split(r"\s{2,}", line):
        raw += [x for x in re.split(r" (?=#\d\d-\d{3}|\$\d)", c)]
    for c in raw:
        if not c:
            continue
        m = TWO_RANGES.fullmatch(c)
        if m:
            out += [m.group(1), m.group(2)]
            continue
        parts = c.split(" ")
        if len(parts) > 1 and all(STOCK.fullmatch(p) or PRICE.fullmatch(p) or p in PLACE for p in parts) \
                and any(STOCK.fullmatch(p) or PRICE.fullmatch(p) for p in parts):
            out += parts
        else:
            out.append(c)
    return out


def parse_num(s: str) -> tuple[float | None, str | None]:
    """'≥85' -> (85, '≥'); '532nm' -> (532, None)."""
    m = NUM.match(s.replace(",", "").strip())
    if not m:
        return None, None
    return float(m.group("v")), m.group("q")


def parse_range(s: str) -> tuple[float, float] | None:
    m = RANGE.match(s.replace(",", "").strip())
    if not m:
        return None
    a, b = float(m.group("a")), float(m.group("b"))
    unit = m.group("u") or m.group("ua")
    if unit == "µm":
        a, b = a * 1000, b * 1000
    return (a, b) if a < b else None


# ------------------------------------------------------------------ rows

class RowError(ValueError):
    pass


@dataclass
class Listing:
    stock: str
    table: Table
    catalog: CatalogInfo
    page: int
    cells: list[str] = field(default_factory=list)   # leading cells
    trail: str | None = None
    variant: V | None = None
    gvals: list[str] = field(default_factory=list)
    prices: list[float] | None = None
    error: str | None = None


def _is_stock_cell(s: str) -> bool:
    return bool(STOCK.fullmatch(s)) or s in PLACE


def _is_price_cell(s: str) -> bool:
    return bool(PRICE.fullmatch(s)) or s in PLACE


def _slots(g) -> tuple:
    return g if isinstance(g, tuple) else (g,)


def split_row(cells: list[str], t: Table) -> tuple[list[str], list[tuple], list[str]]:
    """(leading cells, [(variant, stock, prices, group values)], trailing cells); RowError if no fit."""
    shape = []                                       # per cell: 'v' group value / 's' stock / 'p' price
    for g in t.groups:
        shape += ["v"] * len(t.gcols) + ["s"] * len(_slots(g)) + ["p"] * t.nprices
    need = len(shape)
    for i0 in range(len(cells)):
        seg = cells[i0:i0 + need]
        if len(seg) < need:
            break
        if i0 > 0 and STOCK.fullmatch(cells[i0 - 1]):
            continue
        if not all((_is_stock_cell(c) if k == "s" else _is_price_cell(c) if k == "p" else
                    not (STOCK.fullmatch(c) or PRICE.fullmatch(c))) for k, c in zip(shape, seg)):
            continue
        if not any(STOCK.fullmatch(c) for c in seg):
            continue
        out, k = [], 0
        for g in t.groups:
            sl = _slots(g)
            gv = seg[k:k + len(t.gcols)]
            k += len(t.gcols)
            stocks = seg[k:k + len(sl)]
            pr = seg[k + len(sl):k + len(sl) + t.nprices]
            k += len(sl) + t.nprices
            prices = [float(PRICE.fullmatch(p).group(1).replace(",", "")) if PRICE.fullmatch(p) else None
                      for p in pr]
            for v, st in zip(sl, stocks):
                m = STOCK.fullmatch(st)
                if m:
                    out.append((v, m.group(1), prices if prices and prices[0] is not None else None, gv))
        rest = cells[i0 + need:]
        if any(STOCK.fullmatch(c) or PRICE.fullmatch(c) for c in rest):
            raise RowError("more stock-number/price columns than declared")
        return cells[:i0], out, rest
    raise RowError("stock-number/price columns do not match the declared groups")


def page_lines(text: str, t: Table) -> list[str]:
    lines = text.splitlines()
    if t.lines:
        lines = lines[t.lines[0]:t.lines[1]]
    i0 = 0
    if t.start:
        i0 = next((i + 1 for i, l in enumerate(lines) if re.search(t.start, l)), None)
        if i0 is None:
            raise ValueError(f"{t.catalog} p{t.page}: start anchor {t.start!r} not found")
    i1 = len(lines)
    if t.end:
        i1 = next((i for i in range(i0, len(lines)) if re.search(t.end, lines[i])), len(lines))
    out = lines[i0:i1]
    if t.xcut:
        out = [l[t.xcut[0]:t.xcut[1]] for l in out]
    return out


def table_listings(t: Table, cat: CatalogInfo, text: str) -> list[Listing]:
    out: list[Listing] = []
    pending: list[str] = []          # numeric-only line (a row's leading cells wrapped above it)
    lines = page_lines(text, t)
    tier_prices: list[list[str]] = []
    for rx in t.price_rows:          # transposed tables: one price row per quantity tier
        row = next((l for l in lines if re.search(rx, l)), None)
        cells = [c for c in tokenize(row)[1:]] if row else []
        tier_prices.append(cells if len(cells) == len(t.groups) else [])
    for line in lines:
        if t.match and not re.search(t.match, line):
            continue
        if any(re.search(rx, line) for rx in t.price_rows):
            continue
        cells = tokenize(line)
        if cells and (cells[0].lower() in SIDE_TABS or cells[0] == "N"):   # side tab / new-product mark
            cells = cells[1:]
        while cells and cells[-1].lower() in SIDE_TABS:
            cells = cells[:-1]
        stocks = [m.group(1) for c in cells if (m := STOCK.fullmatch(c))]
        if not stocks:
            pending = cells if cells and all(parse_num(c)[0] is not None for c in cells) else \
                (pending if not cells else [])
            continue
        if t.skip:
            out += [Listing(s, t, cat, t.page, error=t.skip) for s in stocks]
            continue
        try:
            lead, groups, rest = split_row(cells, t)
            if t.lead_re:
                m = re.fullmatch(t.lead_re, " ".join(" ".join(lead).split()))
                if not m:
                    raise RowError("leading cells do not match the declared pattern")
                lead = [x.strip() for x in m.groups()]
            if len(lead) < len(t.cols) and pending and len(lead) + len(pending) == len(t.cols):
                lead = pending + lead
            pending = []
            if len(lead) != len(t.cols):
                raise RowError(f"expected {len(t.cols)} leading cells, found {len(lead)}")
            if rest and not t.trail:
                raise RowError("unexpected trailing cells")
        except RowError as e:
            out += [Listing(s, t, cat, t.page, error=f"row does not match the declared layout ({e})")
                    for s in stocks]
            continue
        for v, st, prices, gv in groups:
            if t.price_rows:
                gi = next(i for i, g in enumerate(t.groups) if v in _slots(g))
                if not all(tier_prices):
                    prices = None
                else:
                    pr = [PRICE.fullmatch(tp[gi]) for tp in tier_prices]
                    prices = [float(m.group(1).replace(",", "")) if m else None for m in pr]
                    prices = prices if prices[0] is not None else None
            out.append(Listing(st, t, cat, t.page, lead, " ".join(rest) or None, v, gv, prices))
    return out


# ------------------------------------------------------------------ listing -> Part

def spec_from(li: Listing) -> tuple[dict, dict]:
    """(typed fields, attributes) of a listing. Raises Skip on unparsable typed values."""
    t = li.table
    f: dict = {}
    attrs: dict = {}
    star_over: dict = {}
    for col, cell in zip(t.cols, li.cells):
        key = col.split("=", 1)[0]
        scale = 1.0
        if key.endswith("_um"):
            key, scale = key[:-3], 1000.0
        ms = re.search(r"\*+$", cell)
        if ms and t.stars:
            cell = cell[:ms.start()]
            star_over.update(dict(dict(t.stars).get(len(ms.group()), ())))
        if key == "-" or cell in PLACE:
            continue
        if key == "subtype":
            continue
        fld = FIELDS.get(key) if key != "size" else "size"
        if fld is None:
            attrs[_attr_name(col)] = cell
            continue
        if key == "material":
            f[fld] = cell
            continue
        if key == "size":           # '12.5 Dia.' / '25.4' (round) or '25 x 35' (rectangular)
            m = SIZE.match(cell.replace(",", ""))
            if not m:
                raise Skip(f"unparsable size: {cell!r}"[:90])
            if m.group("b"):
                f["width_mm"], f["height_mm"] = float(m.group("a")), float(m.group("b"))
            else:
                f["diameter_mm"] = float(m.group("a"))
            continue
        if key == "range":
            r = parse_range(cell)
            if r is None:
                raise Skip(f"unparsable range in column {_attr_name(col)}: {cell!r}"[:90])
            f[fld] = (round(r[0] * scale, 3), round(r[1] * scale, 3))
            if "=" in col:
                attrs[_attr_name(col)] = cell
            continue
        v, q = parse_num(cell)
        if v is None:
            raise Skip(f"unparsable number in column {key}: {cell!r}"[:90])
        if q:  # qualified value ('>85'): not a nominal value, keep as stated
            attrs[_attr_name(col) if "=" in col else (col if col.endswith("_um") else fld)] = cell
            continue
        if key in ("dia", "thick", "ca", "w", "h", "len", "cwl", "fwhm", "cut") and v <= 0:
            continue
        if "±" in cell:
            attrs[_attr_name(col) if "=" in col else (col if col.endswith("_um") else fld)] = cell
        f[fld] = round(v * scale, 3) if key not in ("od", "dia", "thick", "ca", "w", "h", "len") else v
        if "=" in col:
            attrs[_attr_name(col)] = cell
    for col, cell in zip(t.gcols, li.gvals):
        if cell not in PLACE:
            key = col.split("=", 1)[0]
            v, q = parse_num(cell)
            if key in FIELDS and v is not None and not q:
                f[FIELDS[key]] = v
            else:
                attrs[_attr_name(col)] = cell
    for k, val in t.const + li.variant.fields + li.variant.attrs:
        if k in ComponentSpec.model_fields:
            f.setdefault(k, val)
        else:
            attrs.setdefault(k, val)
    for k, val in star_over.items():
        (f if k in ComponentSpec.model_fields else attrs)[k] = val
    if t.trail and li.trail:
        attrs[t.trail] = li.trail
    return f, attrs


def subtype_of(li: Listing) -> str:
    t = li.table
    if t.subtype_col:
        i = t.cols.index("subtype")
        cell = li.cells[i]
        for k, v in t.subtype_col.items():
            if re.search(k, cell, re.I):
                return v
        raise Skip(f"unknown filter type {cell!r}"[:80])
    return t.subtype


SUB_TITLE = {"bandpass": "Bandpass Filter", "longpass": "Longpass Filter", "shortpass": "Shortpass Filter",
             "notch": "Notch Filter", "ND-absorptive": "Absorptive ND Filter",
             "ND-reflective": "Reflective ND Filter", "dichroic": "Dichroic Filter",
             "colored-glass": "Colored Glass Filter", "hot-mirror": "Hot Mirror",
             "cold-mirror": "Cold Mirror", "multiband-bandpass": "Multi-Band Bandpass Filter",
             "dichroic-longpass": "Dichroic Longpass Filter", "dichroic-shortpass": "Dichroic Shortpass Filter",
             "colored-glass-longpass": "Colored Glass Longpass Filter",
             "colored-glass-bandpass": "Colored Glass Bandpass Filter",
             "heat-absorbing": "Heat Absorbing Glass Filter", "IR-cut": "IR Cut-Off Filter",
             "ND-variable": "Variable ND Filter", "color": "Color Filter"}


def make_title(li: Listing, sub: str, f: dict, attrs: dict) -> str:
    bits = []
    if f.get("center_wavelength_nm"):
        bits.append(f"{f['center_wavelength_nm']:g}nm CWL")
    if f.get("bandwidth_nm"):
        bits.append(f"{f['bandwidth_nm']:g}nm FWHM")
    if f.get("cut_wavelength_nm"):
        edge = {"longpass": "cut-on", "shortpass": "cut-off"}.get(sub.split("-")[0], "edge")
        bits.append(f"{f['cut_wavelength_nm']:g}nm {edge}")
    if f.get("optical_density") is not None:
        bits.append(f"OD {f['optical_density']:g}")
    if attrs.get("laser_wavelength_nm"):
        bits.append(f"{attrs['laser_wavelength_nm']}nm laser")
    for k in ("color", "name", "glass", "kit", "type"):
        if attrs.get(k):
            bits.append(str(attrs[k]))
    if li.variant.label:
        bits.append(li.variant.label)
    head = li.table.name.replace("TECHSPEC® ", "").strip()
    return f"{head}: " + ", ".join(bits) if bits else head


def listing_part(li: Listing) -> tuple[Part, dict]:
    if li.error:
        raise Skip(li.error)
    if not li.prices or not li.prices[0] or li.prices[0] <= 0:
        raise Skip("no listed price")
    t = li.table
    sub = subtype_of(li)
    f, attrs = spec_from(li)
    if not t.tiers or len(li.prices) != len(t.tiers):
        raise Skip("price columns do not match declared quantity tiers")
    tiers = [PriceTier(min_quantity=q, unit_price=p) for q, p in zip(t.tiers, li.prices) if p]
    url = family_url(t.web) if t.web else SITE
    offer = Offer(vendor=VENDOR, sku=li.stock, url=url, currency="USD", unit_price=li.prices[0],
                  tiers=tiers if len(tiers) > 1 else [], buyable=True, in_stock=None,
                  retrieved_at=li.catalog.created)
    comp = ComponentSpec(subtype=sub, attributes=attrs, **f)
    src = Source(kind="catalog-pdf", url=url, retrieved_at=li.catalog.created,
                 note=f"Edmund Optics 2026 {li.catalog.name} p.{li.page}; {t.name}")
    part = Part(id=f"{VENDOR}:{li.stock}", vendor=VENDOR, part_number=li.stock,
                title=make_title(li, sub, f, attrs), category="filter", family=t.name, offer=offer,
                component=comp, sources=[src], checks={"price_source": "catalogue",
                                                       "layout": "declared table layout; row fits exactly"})
    return part, {"catalog": li.catalog.name, "page": li.page, "prices_usd": li.prices}


def existing_category(stock: str) -> str | None:
    p = PARTS_DIR / f"{stock}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text()).get("category")
    except (OSError, ValueError):
        return None


def make_part(stock: str, listings: list[Listing], parts_dir_check=existing_category) -> Part:
    cat = parts_dir_check(stock)
    if cat is not None and cat != "filter":
        raise Skip(f"existing record of category {cat!r} from another importer (not overwritten)")
    ok, errs = [], []
    for li in listings:
        try:
            ok.append((li, *listing_part(li)))
        except Skip as e:
            errs.append((li, str(e)))
    if not ok:
        specific = [r for li, r in errs if not li.table.skip] or [r for _, r in errs]
        raise Skip(specific[0])
    ok.sort(key=lambda x: (-x[0].catalog.created.timestamp(), x[0].page))
    li, part, info = ok[0]
    seen = {(li.catalog.key, li.page)}
    for o, p2, _ in ok[1:]:
        if (o.catalog.key, o.page) not in seen:
            seen.add((o.catalog.key, o.page))
            part.sources.append(p2.sources[0])
    if len(ok) > 1:
        part.checks["catalog_listings"] = [i for _, _, i in ok]
        others = {(p2.component.subtype, p2.component.center_wavelength_nm, p2.component.bandwidth_nm,
                   p2.component.cut_wavelength_nm, p2.component.diameter_mm) for _, p2, _ in ok}
        part.checks["listings_consistent"] = len(others) == 1
    return part


# ------------------------------------------------------------------ catalog scanning

def load_pages(cat_key: str) -> list[str]:
    path = TXT_DIR / TXT_FILES[cat_key]
    if not path.exists():
        raise SystemExit(f"catalog text not found: {path} (pdftotext -layout of the catalog PDF)")
    return path.read_text().split("\f")


def collect(tables, page_text, log=lambda *a: None) -> dict[str, list[Listing]]:
    by_stock: dict[str, list[Listing]] = {}
    for t in tables:
        cat = CATALOGS[t.catalog]
        ls = table_listings(t, cat, page_text(t.catalog, t.page))
        log(f"[{t.catalog} p{t.page}] {t.name}: {len(ls)} listings"
            + (f" (skipped table: {t.skip})" if t.skip else ""))
        for li in ls:
            by_stock.setdefault(li.stock, []).append(li)
    return by_stock


def items(tables=None, page_text=None, log=lambda *a: None):
    tables = TABLES if tables is None else tables
    if page_text is None:
        cache: dict[str, list[str]] = {}

        def page_text(cat, p):
            if cat not in cache:
                cache[cat] = load_pages(cat)
            return cache[cat][p - 1]
    for stock, ls in collect(tables, page_text, log).items():
        yield stock, (lambda stock=stock, ls=ls: make_part(stock, ls))


def summary(parts: list[Part]) -> dict:
    by_sub: dict[str, int] = {}
    by_fam: dict[str, int] = {}
    for p in parts:
        by_sub[p.component.subtype] = by_sub.get(p.component.subtype, 0) + 1
        by_fam[p.family] = by_fam.get(p.family, 0) + 1
    return {"by_subtype": dict(sorted(by_sub.items())), "by_family": dict(sorted(by_fam.items()))}


def cli(argv: list[str]) -> None:
    import argparse

    from .base import REPORT_DIR
    ap = argparse.ArgumentParser(prog="optoparts import edmund_filters",
                                 description="Import Edmund Optics optical filters from the 2026 print catalogs.")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    log = (lambda s: print(s, file=sys.stderr, flush=True)) if a.verbose else (lambda *x: None)
    parts: list[Part] = []

    def wrap(its):
        for key, thunk in its:
            def go(thunk=thunk):
                p = thunk()
                if p is not None:
                    parts.append(p)
                return p
            yield key, go
    report = run(REPORT_NAME, wrap(items(log=log)), verbose=a.verbose, dry_run=a.dry_run)
    report["summary"] = summary(parts)
    report["tables"] = len(TABLES)
    print(json.dumps(report["summary"], indent=2))
    if not a.dry_run:
        (REPORT_DIR / f"{REPORT_NAME}.json").write_text(json.dumps(report, indent=2, default=str) + "\n")


# ------------------------------------------------------------------ table declarations
# Column layouts read off the rendered catalog pages (headers are images).

T = Table
BP = ("cwl", "fwhm", "min_transmission_%", "range=blocking_range_nm")
D3 = (D(12.5), D(25), D(50))
D2 = (D(12.5), D(25))
Q6 = (1, 6)

THK_EDGE = (D(12.5, thickness_mm=1.5), D(25, thickness_mm=3.0), D(50, thickness_mm=5.0))


def _d(mm, **kw):
    v = D(mm)
    return V(v.fields + tuple((k, x) for k, x in kw.items() if k in ComponentSpec.model_fields),
             tuple((k, x) for k, x in kw.items() if k not in ComponentSpec.model_fields), v.label)


THK_EDGE = (_d(12.5, thickness_mm=1.5), _d(25, thickness_mm=3.0), _d(50, thickness_mm=5.0))
KIT3 = (D(12.5, "12.5mm Dia. kit"), D(25, "25mm Dia. kit"), D(50, "50mm Dia. kit"))
SIXSQ = SQ(6)
LP2 = ("cut", "range=transmission_band_nm", "rejection_band_nm")
SP2 = ("cut", "range=transmission_band_nm", "rejection_band_nm")

TABLES: list[Table] = [
    # ---------------------------------------------------------------- main catalog
    T("main", 142, "TECHSPEC® Fluorescence Bandpass Filters", "3227", "bandpass",
      ("cwl", "min_transmission_bandwidth_nm", "fwhm"), D3, 1, (1,),
      start=r"TECHSPEC® Fluorescence Bandpass Filters\s+\*See", trail="typical_fluorophores"),
    T("main", 143, "TECHSPEC® Fluorescence Bandpass Filters", "3227", "bandpass",
      ("cwl", "min_transmission_bandwidth_nm", "fwhm"), D3, 1, (1,), trail="typical_fluorophores"),
    T("main", 144, "TECHSPEC® Unmounted Fluorescence Bandpass Filters", "4209", "bandpass",
      ("cwl", "min_transmission_%", "fwhm"), D2, 2, Q6,
      start=r"Unmounted Fluorescence Bandpass Filters\s+www", end=r"Fluorescence Filter Sets\s+www",
      trail="typical_applications", const=(("mounted", False),)),
    T("main", 145, "TECHSPEC® OD 8.0 Fluorescence Bandpass Filters", "4454", "bandpass",
      ("cwl", "fwhm"), (A("unmounted 6 x 6mm", mounted=False) if False else
                        V((("width_mm", 6.0), ("height_mm", 6.0)), (("mounted", False),), "unmounted 6 x 6mm"),
                        V((("diameter_mm", 12.5),), (("mounted", True),), "mounted 12.5mm Dia.")), 1, (1,),
      start=r"OD 8.0 Fluorescence Bandpass Filters\s+www", end=r"Multi-Band Fluorescence", trail="typical_applications",
      const=(("optical_density", 8.0),)),
    T("main", 145, "TECHSPEC® Multi-Band Fluorescence Bandpass Filters", "3578", "multiband-bandpass",
      ("band1_cwl_x_bw_nm", "band2_cwl_x_bw_nm", "band3_cwl_x_bw_nm", "band4_cwl_x_bw_nm"), D3, 2, Q6,
      start=r"Multi-Band Fluorescence Bandpass Filters\s+www", trail="typical_applications"),
    T("main", 146, "TECHSPEC® Hard Coated OD 4.0 10nm Bandpass Filters", "3159", "bandpass", BP, D3, 2, Q6,
      start=r"TECHSPEC® Hard Coated OD 4.0 10nm Bandpass Filters\s+\*See", trail="typical_applications"),
    T("main", 147, "TECHSPEC® Hard Coated OD 4.0 10nm Bandpass Filters", "3159", "bandpass", BP, D3, 2, Q6,
      trail="typical_applications"),
    T("main", 148, "TECHSPEC® Hard Coated OD 4.0 25nm Bandpass Filters", "3503", "bandpass", BP, D3, 2, Q6,
      trail="typical_applications"),
    T("main", 149, "TECHSPEC® Hard Coated OD 4.0 50nm Bandpass Filters", "3403", "bandpass", BP, D3, 2, Q6,
      trail="typical_applications"),
    T("main", 150, "TECHSPEC® Unmounted OD 4.0 Bandpass Filters", "4086", "bandpass", BP, D2, 2, Q6,
      end=r"Hard Coated OD 4.0 5nm Bandpass Filters\s+www", trail="typical_applications",
      const=(("mounted", False),)),
    T("main", 150, "TECHSPEC® Hard Coated OD 4.0 5nm Bandpass Filters", "3874", "bandpass", BP, D3, 2, Q6,
      start=r"Hard Coated OD 4.0 5nm Bandpass Filters\s+www", trail="typical_applications"),
    T("main", 151, "TECHSPEC® Hard Coated OD 4.0 Bandpass Filter Kits", "3635", "bandpass-kit",
      end=r"High Performance Laser-Line", skip="kit table with multi-line row labels (not parsed)"),
    T("main", 151, "High Performance Laser-Line Bandpass Filters", "2581", "bandpass",
      ("cwl", "-", "fwhm", "blocking_OD5_range_nm", "blocking_OD6_range_nm"), D2, 1, (1,),
      start=r"High Performance Laser-Line Bandpass Filters\s+www", const=(("laser_line", True),)),
    T("main", 152, "Ultra Narrow Hard Coated Bandpass Filters", "3827", "bandpass",
      ("dia", "cwl", "fwhm", "min_transmission_%", "blocking_avg", "blocking_range_nm"), (A(""),), 1, (1,),
      end=r"OD 6.0 Laser Line Clean-Up Filters\s+www", xcut=(122, 400)),
    T("main", 152, "TECHSPEC® OD 6 Laser Line Clean-Up Filters", "3464", "bandpass",
      ("cwl", "fwhm", "min_transmission_%", "blocking_OD5_range_nm", "blocking_OD6_range_nm"), D2, 2, Q6,
      start=r"OD 6.0 Laser Line Clean-Up Filters\s+www", const=(("laser_line", True),)),
    T("main", 153, "High Transmission Traditional Coated Bandpass Filters", "4555", "bandpass",
      ("cwl", "fwhm", "min_transmission_%", "blocking"), D3, 1, (1,), end=r"Ultra Narrow Traditional"),
    T("main", 153, "Ultra Narrow Traditional Coated Bandpass Filters", "4283", "bandpass",
      ("dia", "thick", "fwhm", "fwhm_tolerance_nm", "min_transmission_%", "note"),
      tuple(V((("center_wavelength_nm", w),), (), "") for w in (532.0, 632.8, 656.3, 1064.0)), 1, (1,),
      start=r"Ultra Narrow Traditional Coated Bandpass Filters\s+www"),
    T("main", 154, "Traditional Coated Bandpass Interference Filter Kits", "bandpass-filters", "bandpass-kit",
      start=r"Interference Filter Kits", end=r"Traditional Coated Bandpass Interference Filters\s*$",
      skip="kit table with multi-line row labels (not parsed)"),
]
for _p in (154, 155, 156):
    TABLES.append(T("main", _p, "Traditional Coated Bandpass Interference Filters", "bandpass-filters", "bandpass",
                    ("cwl", "fwhm", "thick", "min_transmission_%", "od"), D3, 2, (1, 10),
                    start=r"Traditional Coated Bandpass Interference Filters\s*$" if _p == 154 else None,
                    trail="typical_applications"))
TABLES += [
    T("main", 157, "Hard Coated OD5 Bandpass Filters", "4617", "bandpass",
      ("cwl", "fwhm", "bandwidth_nm", "range=blocking_range_nm", "min_transmission_%"), (D(25),), 1, (1,),
      end=r"Infrared \(IR\) Bandpass Filters\s+www", xcut=(0, 100), const=(("optical_density_avg", ">5"),)),
    T("main", 157, "Hard Coated OD5 Bandpass Filters", "4617", "bandpass",
      ("cwl", "fwhm", "bandwidth_nm", "range=blocking_range_nm", "min_transmission_%"), (D(25),), 1, (1,),
      end=r"Infrared \(IR\) Bandpass Filters\s+www", xcut=(100, 400), const=(("optical_density_avg", ">5"),)),
    T("main", 157, "Infrared (IR) Bandpass Filters", "3387", "bandpass",
      ("cwl_um", "cwl_tolerance_um", "dia", "fwhm_um", "fwhm_tolerance_um", "min_transmission_%",
       "surface_quality", "typical_applications"), (A(""),), 1, (1,),
      start=r"Infrared \(IR\) Bandpass Filters\s+www", xcut=(0, 135)),
    T("main", 158, "TECHSPEC® High Performance OD 4.0 Longpass Filters", "3044", "longpass",
      ("cut", "blocking_range_nm", "range=transmission_range_nm"), THK_EDGE, 2, Q6,
      end=r"Longpass Filter Kits\s+www", xcut=(110, 260),
      stars=((1, (("thickness_mm", 1.5),)), (2, (("thickness_mm", 3.0),)))),
    T("main", 158, "TECHSPEC® OD 4.0 High Performance Longpass Filter Kits", "3432", "longpass-kit",
      ("kit", "contents"), KIT3, 1, (1,), start=r"Longpass Filter Kits\s+www"),
    T("main", 159, "TECHSPEC® High Performance OD 4.0 Shortpass Filters", "2955", "shortpass",
      ("cut", "blocking_range_nm", "range=transmission_range_nm"), THK_EDGE, 2, Q6,
      end=r"Shortpass Filter Kits\s+www", xcut=(0, 140), stars=((1, (("thickness_mm", 3.0),)),)),
    T("main", 159, "TECHSPEC® OD 4.0 High Performance Shortpass Filter Kits", "3432", "shortpass-kit",
      ("kit", "contents"), KIT3, 1, (1,), start=r"Shortpass Filter Kits\s+www"),
    T("main", 160, "OD 2.0 Longpass Filters", "4095", "longpass", LP2, (SIXSQ, D(12.5), D(25)), 2, (1, 10),
      end=r"OD 2.0 Shortpass Filters\s+www", xcut=(130, 400),
      const=(("thickness_mm", 2.0), ("material", "BOROFLOAT®"), ("optical_density_blocking", "≥2.0"))),
    T("main", 160, "OD 2.0 Shortpass Filters", "4094", "shortpass", SP2, (SIXSQ, D(12.5), D(25)), 2, (1, 10),
      start=r"OD 2.0 Shortpass Filters\s+www", xcut=(130, 400),
      const=(("thickness_mm", 2.0), ("material", "BOROFLOAT®"), ("optical_density_blocking", "≥2.0"))),
    T("main", 161, "Infrared (IR) Longpass Filters", "3326", "longpass",
      ("cut_um", "cut_tolerance_um", "range_um=transmission_band_um", "material"), (D(12.5), D(25), D(50)), 0, (),
      end=r"Infrared \(IR\) Shortpass Filters\s+www", xcut=(0, 130)),
    T("main", 161, "Infrared (IR) Shortpass Filters", "4294", "shortpass",
      ("cut_um", "range_um=transmission_band_um", "rejection_band_um", "material"), (D(25),), 1, (1,),
      start=r"Infrared \(IR\) Shortpass Filters\s+www", end=r"Colored Glass Replacement Longpass Filters\s+www"),
    T("main", 161, "Colored Glass Replacement Longpass Filters", "4084", "longpass",
      ("cut", "cut_tolerance_nm", "rejection_band_nm", "range=transmission_band_nm"), (D(12.7), D(25.4)), 1, (1,),
      start=r"Colored Glass Replacement Longpass Filters\s+www", xcut=(0, 128)),
]

DICHROIC_4 = (D(12.5), SQ(12.5, 17.6), D(25), SQ(25.2, 35.6))
DICHROIC_C = (("material", "fused silica"), ("thickness_mm", 1.05), ("aoi_deg", 45))
TABLES += [
    T("main", 162, "TECHSPEC® Dichroic Longpass Filters", "3386", "dichroic",
      ("cut", "reflection_band_nm", "range=transmission_band_nm"), DICHROIC_4, 2, Q6,
      start=r"Dichroic Longpass Filters\s+www", end=r"^\s*VIS Filter Kit",
      const=DICHROIC_C + (("edge", "longpass"),)),
    T("main", 162, "TECHSPEC® Dichroic Longpass Filter Kits", "3386", "dichroic-kit",
      ("kit",), (D(25, "25mm Dia. kit"), SQ(25.2, 35.6)), 1, (1,), match=r"Kit \(",
      start=r"Dichroic Longpass Filters\s+www", end=r"Dichroic Laser Beam Combiners\s+www",
      const=(("edge", "longpass"),)),
    T("main", 162, "TECHSPEC® Dichroic Laser Beam Combiners", "3466", "dichroic",
      ("cut", "reflection_band_nm", "range=transmission_band_nm"), D3, 2, Q6,
      start=r"Dichroic Laser Beam Combiners\s+www", const=(("aoi_deg", 45), ("edge", "longpass"))),
    T("main", 163, "TECHSPEC® Dichroic Shortpass Filters", "3344", "dichroic",
      ("cut", "range=transmission_band_nm", "reflection_band_nm"), DICHROIC_4, 2, Q6,
      end=r"^\s*VIS Filter Kit", const=DICHROIC_C + (("edge", "shortpass"),)),
    T("main", 163, "TECHSPEC® Dichroic Shortpass Filter Kits", "3344", "dichroic-kit",
      ("kit",), (D(25, "25mm Dia. kit"), SQ(25.2, 35.6)), 1, (1,), match=r"Kit \(",
      end=r"High Performance Fluorescence Dichroic Filters\s+www", const=(("edge", "shortpass"),)),
    T("main", 163, "TECHSPEC® High Performance Fluorescence Dichroic Filters", "3773", "dichroic",
      ("cut", "reflection_band_nm", "range=transmission_band_nm"), (SQ(12.5, 17.6), SQ(25.2, 35.6)), 2, Q6,
      start=r"High Performance Fluorescence Dichroic Filters\s+www", xcut=(0, 170),
      const=(("material", "UV grade fused silica"), ("thickness_mm", 1.05), ("aoi_deg", 45), ("edge", "longpass"))),
    T("main", 164, "TECHSPEC® Fluorescence Dichroic Filters", "3228", "dichroic",
      ("cut", "reflection_band_nm", "range=transmission_band_nm"), (SQ(12.5, 17.6), SQ(25.2, 35.6)), 2, Q6,
      end=r"Fluorescent Glass Filters\s+www",
      const=(("material", "UV grade fused silica"), ("thickness_mm", 1.05), ("aoi_deg", 45), ("edge", "longpass"))),
    T("main", 164, "Fluorescent Glass Filters", "3201", "fluorescent-glass",
      ("glass", "emission_color", "peak_emission_nm", "range=excitation_range_nm", "index_nd", "Tg_C"),
      (D(12.5), D(25), SQ(50)), 1, (1,), start=r"Fluorescent Glass Filters\s+www", const=(("thickness_mm", 3.0),)),
    T("main", 165, "TECHSPEC® OD 6.0 Notch Filters", "3433", "notch",
      ("cwl", "fwhm", "range=transmission_range_nm"), D3, 2, Q6, end=r"OD 4.0 Notch Filters\s+www",
      const=(("rejection_band_OD", ">6.0"), ("thickness_mm", 3.5)),
      stars=((1, (("pass_band_transmission_note", ">80% average (355nm CWL)"),)),)),
    T("main", 165, "TECHSPEC® OD 4.0 Notch Filters", "3214", "notch",
      ("cwl", "fwhm", "range=transmission_range_nm"), D3, 2, Q6, start=r"OD 4.0 Notch Filters\s+www",
      end=r"Raman Longpass Edge Filters\s+www", const=(("rejection_band_OD", "≥4.0"), ("thickness_mm", 5.0))),
    T("main", 165, "TECHSPEC® Raman Longpass Edge Filters", "3465", "longpass",
      ("laser_wavelength_nm", "transition_width_nm"), D3, 2, Q6, start=r"Raman Longpass Edge Filters\s+www",
      const=(("laser_line_blocking_OD", ">6.0"), ("thickness_mm", 3.5))),
    T("main", 166, "IR Cut-Off Filters", "1328", "shortpass",
      ("size", "thick"), (A(""),), 2, (1, 25), start=r"IR Cut-Off Filters\s+www", xcut=(0, 120),
      const=(("cut_wavelength_nm", 710.0), ("material", "BOROFLOAT®"), ("type", "IR cut-off"))),
    T("main", 167, "TECHSPEC® High Performance Cold Mirrors", "3149", "cold-mirror",
      ("size", "thick"), ((A("0° AOI", aoi_deg=0), A("45° AOI", aoi_deg=45)),), 2, (1, 10),
      end=r"45° Reflective Dichroic Color Filters\s+www", xcut=(0, 150),
      const=(("material", "BOROFLOAT®"),)),
    T("main", 167, "TECHSPEC® 45° Reflective Dichroic Color Filter Kits", "2433", "dichroic-kit",
      ("kit",), (D(25, "25mm Dia. kit"),), 1, (1,), start=r"45° Reflective Dichroic Color Filters\s+www",
      end=r"45º Reflective Dichroic Color Filters", xcut=(150, 400)),
    T("main", 167, "TECHSPEC® 45° Reflective Dichroic Color Filters", "2433", "dichroic",
      ("color", "reflection_band_Ravg>98%", "R50%_wavelength"), (D(12.5), D(25), SQ(35), SQ(50)), 1, (1,),
      start=r"45º Reflective Dichroic Color Filters", end=r"Additive/Subtractive Dichroic Color Filters\s+www",
      const=(("material", "N-BK7"), ("aoi_deg", 45))),
    T("main", 167, "Additive/Subtractive Dichroic Color Filters", "1734", "dichroic",
      ("color",), (D(12.5), D(25), D(50), SQ(12.5), SQ(25), SQ(50)), 0, (1, 25),
      start=r"Additive/Subtractive Dichroic Color Filters\s+www", xcut=(0, 95),
      match=r"^\s*(Red|Blue|Green|Cyan|Magenta|Yellow)\s", price_rows=(r"1-24 pcs", r"25-49 pcs"),
      const=(("material", "BOROFLOAT®"), ("aoi_deg", 0))),
    T("main", 167, "Additive/Subtractive Dichroic Color Filter Sets", "1734", "dichroic-kit",
      ("kit",), (D(12.5), D(25), D(50), SQ(12.5), SQ(25), SQ(50)), 0, (1,),
      start=r"Additive/Subtractive Dichroic Color Filters\s+www", xcut=(0, 95),
      match=r"Set: 3 Filters", price_rows=(r"1 Set of 3 Filters",),
      const=(("material", "BOROFLOAT®"), ("set_note", "additive set: R, G, B; subtractive set: C, M, Y (same size)"))),
    T("main", 168, "Everix Ultra-Thin OD2 Broadband Bandpass Filters", None, "bandpass",
      ("cwl", "range=blocking_range_nm", "fwhm"), (D(12.5),), 1, (1,), lines=(0, 33), xcut=(85, 400),
      const=(("family_id", "4303"),)),
    T("main", 168, "Everix Ultra-Thin 10nm OD2 Bandpass Filters", None, "bandpass",
      ("cwl", "blocking_range_nm", "fwhm"), (D(12.5),), 1, (1,), lines=(34, 76), xcut=(0, 118),
      const=(("family_id", "4433"),)),
    T("main", 168, "Everix Ultra-Thin Notch Filters", None, "notch",
      ("cwl",), (D(12.5, "12.5mm Dia., OD 4.0", optical_density=4.0) if False else
                 V((("diameter_mm", 12.5), ("optical_density", 4.0)), (), "12.5mm Dia."),
                 V((("diameter_mm", 12.5), ("optical_density", 6.0)), (), "12.5mm Dia.")), 1, (1,),
      lines=(34, 76), xcut=(118, 400), const=(("family_id", "4341"),)),
    T("main", 168, "Everix Ultra-Thin OD4 Longpass Filters", None, "longpass",
      ("cut", "cut_tolerance_%", "dia", "min_transmission_%", "optical_density_blocking", "clear_aperture_%"),
      (A(""),), 1, (1,), lines=(77, 100), const=(("family_id", "4504"),)),
    T("main", 168, "Everix Ultra-Thin OD4 Shortpass Filters", None, "shortpass",
      ("cut", "cut_tolerance_%", "dia", "min_transmission_%", "optical_density_blocking", "clear_aperture_%"),
      (A(""),), 1, (1,), lines=(100, 125), const=(("family_id", "4505"),)),
    T("main", 169, "Everix Ultra-Thin OD4 Bandpass Filters", "4662", "bandpass",
      ("cwl", "range=transmission_range_nm", "blocking_range_nm"), (D(12.5),), 1, (1,),
      end=r"Kodak Wratten Filters\s+www", xcut=(0, 155),
      const=(("thickness_max_mm", "<0.4"), ("fwhm_nm", "10"))),
    T("main", 169, "Kodak Wratten Filters", "1326", "colored-gel",
      ("color", "kodak_no"), (SQ(75),), 1, (1,), start=r"Kodak Wratten Filters\s+www",
      end=r"Optical Cast Plastic Filters\s+www", xcut=(0, 75), const=(("thickness_mm", 0.1),)),
    T("main", 169, "Optical Cast Plastic Color Filters - Round", "1918", "colored-plastic",
      ("size",), ((A("", color="Blue"), A("", color="Green"), A("", color="Red"), A("", color="IR")),),
      2, (1, 50), start=r"Optical Cast Plastic Filters\s+www", xcut=(0, 125),
      const=(("thickness_mm", 1.5), ("material", "thermoset ADC (CR-39®)"))),
    T("main", 169, "Optical Cast Plastic Color Filters - Rectangular", "1918", "colored-plastic",
      ("size",), ((A("", color="Blue"), A("", color="Green"), A("", color="Red"), A("", color="IR")),),
      2, (1, 50), start=r"Optical Cast Plastic Filters\s+www", xcut=(125, 400),
      const=(("thickness_mm", 1.5), ("material", "thermoset ADC (CR-39®)"))),
]

ND_KIT = (("kit", "ND filter kit"),)
SCHOTT_LP_G = tuple(_d(12.5, thickness_mm=t_) for t_ in (1.0, 2.0, 3.0)) + (_d(25.4, thickness_mm=3.0),
              _d(50, thickness_mm=3.0)) + tuple(V((("width_mm", 50.0), ("height_mm", 50.0), ("thickness_mm", t_)),
                                                    (), "50 x 50mm") for t_ in (1.0, 2.0, 3.0))
HOYA_LP_G = tuple(_d(d_, thickness_mm=t_) for d_ in (12.5, 25.4, 50) for t_ in (1.0, 2.5)) + tuple(
    V((("width_mm", 50.8), ("height_mm", 50.8), ("thickness_mm", t_)), (), "50.8 x 50.8mm") for t_ in (1.0, 2.5))
KG = tuple(A("", glass=g) for g in ("SCHOTT KG1", "SCHOTT KG2", "SCHOTT KG3", "SCHOTT KG5"))
MATTE_RE = r"(SCHOTT \S+) (.+?) (Bandpass Filter|Longpass Filter|Heat Absorbing)"
MATTE_SUB = {"Bandpass": "colored-glass", "Longpass": "colored-glass", "Heat": "colored-glass"}
TABLES += [
    T("main", 170, "Kodak Wratten 2 Neutral Density (ND) Filters", "2928", "ND-absorptive",
      ("od", "transmission_%"), (D(25), D(48), SQ(75), SQ(100, 300)), 0, (1,), xcut=(100, 400),
      start=r"Kodak Wratten 2 Neutral Density \(ND\) Filters\s*$", end=r"Wratten Filter Kit",
      price_rows=(r"^\s*Price\s",), const=(("thickness_mm", 0.1), ("material", "Kodak Wratten 2 gel (No. 96)"))),
    T("main", 170, "Kodak Wratten 2 ND Filter Kit", "2928", "ND-absorptive",
      ("kit",), (SQ(75),), 1, (1,), match=r"Wratten Filter Kit", const=(("thickness_mm", 0.1),)),
    T("main", 170, "Continuously Variable Apodizing Filters", "3121", "ND-variable",
      ("filter_type", "density_range"), (D(25), D(50)), 1, (1,), start=r"Continuously Variable Apodizing Filters\s+www",
      end=r"VUV Neutral Density", xcut=(95, 165), const=(("material", "B270"), ("thickness_mm", 1.5))),
    T("main", 170, "VUV Neutral Density (ND) Filters", "4262", "ND-reflective",
      ("od", "transmission_%", "od_tolerance"), (_d(12.5, thickness_mm=2.0), _d(25, thickness_mm=3.0)), 1, (1,),
      start=r"VUV Neutral Density \(ND\) Filters\s+www", xcut=(95, 400),
      const=(("material", "UV grade MgF2"), ("wavelength_range_nm", (120.0, 200.0)))),
    T("main", 171, "TECHSPEC® VIS-NIR Neutral Density (ND) Filters", "4428", "ND-reflective",
      ("od", "transmission_%"), (D(12.5), D(25), D(50), SQ(50)), 1, (1,), end=r"UV-NIR Neutral Density",
      const=(("material", "N-BK7"), ("coating", "Inconel (surface 1)"), ("thickness_mm", 1.0),
             ("wavelength_range_nm", (350.0, 1100.0)))),
    T("main", 171, "TECHSPEC® UV-NIR Neutral Density (ND) Filters", "3657", "ND-reflective",
      ("od", "transmission_%"), THK_EDGE, 2, Q6, start=r"UV-NIR Neutral Density \(ND\) Filters\s+www",
      end=r"UV-VIS Neutral Density", xcut=(0, 140),
      const=(("material", "UV grade fused silica"), ("coating", "metallic"), ("wavelength_range_nm", (190.0, 1700.0)))),
    T("main", 171, "TECHSPEC® UV-NIR Neutral Density (ND) Filter Kit", "3657", "ND-reflective",
      ("kit",) if False else (), THK_EDGE, 1, (1,), start=r"UV-NIR Neutral Density \(ND\) Filters\s+www",
      end=r"UV-VIS Neutral Density", xcut=(0, 140), match=r"^\s+#",
      const=(("kit", "Kit - includes 6 optical densities"), ("material", "UV grade fused silica"))),
    T("main", 171, "TECHSPEC® UV-VIS Neutral Density (ND) Filters", "2332", "ND-reflective",
      ("od", "transmission_%"), THK_EDGE, 2, Q6, start=r"UV-VIS Neutral Density \(ND\) Filters\s+www", xcut=(0, 140),
      const=(("material", "UV grade fused silica"), ("coating", "metallic"), ("wavelength_range_nm", (250.0, 700.0)))),
    T("main", 171, "TECHSPEC® UV-VIS Neutral Density (ND) Filter Kit", "2332", "ND-reflective",
      (), THK_EDGE, 1, (1,), start=r"UV-VIS Neutral Density \(ND\) Filters\s+www", xcut=(0, 140), match=r"^\s+#",
      const=(("kit", "Kit - includes 8 optical densities"), ("material", "UV grade fused silica"))),
    T("main", 172, "TECHSPEC® NIR Neutral Density (ND) Filters", "2586", "ND-reflective",
      ("od", "transmission_%"), THK_EDGE, 2, Q6, end=r"^\s*IR Neutral Density \(ND\) Filters\s+www", xcut=(140, 400),
      const=(("material", "UV grade fused silica"), ("wavelength_range_nm", (700.0, 1100.0)))),
    T("main", 172, "TECHSPEC® NIR Neutral Density (ND) Filter Kit", "2586", "ND-reflective",
      (), THK_EDGE, 1, (1,), end=r"^\s*IR Neutral Density \(ND\) Filters\s+www", xcut=(140, 400), match=r"^\s+#",
      const=(("kit", "Kit - includes 8 optical densities"), ("material", "UV grade fused silica"))),
    T("main", 172, "IR Neutral Density (ND) Filters", "3114", "ND-reflective",
      ("od", "transmission_%"), (D(12.5), D(25), D(50)), 0, (),
      start=r"^\s*IR Neutral Density \(ND\) Filters\s+www", end=r"Non-Reflective Neutral Density", xcut=(140, 400),
      skip="no listed price (catalog says: visit website for pricing)"),
    T("main", 172, "Non-Reflective Neutral Density (ND) Filters", "3082", "ND-absorptive",
      ("od", "transmission_%", "avg_reflection_%"),
      ((A("VIS", design="VIS 400-700nm"), A("NIR", design="NIR 700-1200nm")),) * 0 +
      ((V((("diameter_mm", 12.5),), (("design", "VIS 400-700nm"),), "12.5mm Dia. VIS"),
        V((("diameter_mm", 12.5),), (("design", "NIR 700-1200nm"),), "12.5mm Dia. NIR")),
       (V((("diameter_mm", 25.0),), (("design", "VIS 400-700nm"),), "25mm Dia. VIS"),
        V((("diameter_mm", 25.0),), (("design", "NIR 700-1200nm"),), "25mm Dia. NIR"))), 2, (1, 11),
      start=r"Non-Reflective Neutral Density \(ND\) Filters\s+www", xcut=(140, 400),
      const=(("material", "B270"), ("thickness_mm", 1.5))),
]
TABLES.append(T("main", 172, "Non-Reflective Neutral Density (ND) Filter Kits", "3082", "ND-absorptive",
                ("kit",), ((V((("diameter_mm", 12.5),), (("design", "VIS 400-700nm"),), "12.5mm Dia. VIS"),
                            V((("diameter_mm", 12.5),), (("design", "NIR 700-1200nm"),), "12.5mm Dia. NIR")),
                           (V((("diameter_mm", 25.0),), (("design", "VIS 400-700nm"),), "25mm Dia. VIS"),
                            V((("diameter_mm", 25.0),), (("design", "NIR 700-1200nm"),), "25mm Dia. NIR"))), 2, (1, 11),
                start=r"Non-Reflective Neutral Density \(ND\) Filters\s+www", xcut=(140, 400), match=r"Kit",
                const=(("material", "B270"), ("thickness_mm", 1.5))))
for _i, (_d_, _l) in enumerate(((12.5, (28, 64)), (25, (64, 102)), (50, (102, 130)))):
    TABLES.append(T("main", 173, f"{_d_:g}mm Dia. Anti-Reflection (AR) Coated HOYA Neutral Density (ND) Filters", "4111",
                    "ND-absorptive", ("od", "transmission_%", "material", "thick"),
                    (A("VIS 0° AR", ar_coating="VIS 0° (425-675nm)"), A("NIR I AR", ar_coating="NIR I (600-1050nm)"),
                     A("NIR II AR", ar_coating="NIR II (750-1550nm)")), 1, (1,), gcols=("nominal_OD_in_AR_band",),
                    lines=_l, const=(("diameter_mm", float(_d_)), ("od_note", "average OD/transmission of the uncoated filter, 400-700nm"))))
TABLES += [
    T("main", 174, "HOYA Absorptive Neutral Density (ND) Filters", "1945", "ND-absorptive",
      ("od", "thick", "transmission_%", "material", "Tg_C", "index_nd"), (D(12.5), D(25), D(50), SQ(50)), 1, (1,),
      end=r"SCHOTT NG Absorptive", xcut=(108, 400),
      lead_re=r"(\S+ ?±\S+) (\S+) (\S+) (ND-\S+) (\S+) (\S+)"),
    T("main", 174, "HOYA Absorptive ND Filter Kits", "1945", "ND-absorptive",
      (), (D(12.5), D(25), D(50), SQ(50)), 1, (1,), end=r"SCHOTT NG Absorptive", xcut=(108, 400), match=r"Kit",
      lead_re=r"Kit .*", const=(("kit", "Kit - includes all optical densities except OD 3.0 to 4.0"),)),
    T("main", 174, "SCHOTT NG Absorptive Neutral Density (ND) Filters", "4057", "ND-absorptive",
      ("od", "thick", "transmission_%", "material"), (D(12.5), D(25), SQ(50)), 1, (1,),
      start=r"SCHOTT NG Absorptive Neutral Density \(ND\) Filters\s+www"),
    T("main", 174, "SCHOTT NG Absorptive ND Filter Kits", "4057", "ND-absorptive",
      ("kit",), (D(12.5), D(25), SQ(50)), 1, (1,), match=r"Kit",
      start=r"SCHOTT NG Absorptive Neutral Density \(ND\) Filters\s+www"),
    T("main", 175, "SCHOTT NG Gray Glass Neutral Density (ND) Filters", "4041", "ND-absorptive",
      ("material", "thick", "od", "transmission_%", "index_nd", "density_g_cm3", "Tg_C"), (D(25), SQ(50)), 1, (1,),
      end=r"Precision Anti-Reflection"),
    T("main", 175, "Precision Anti-Reflection (AR) Coated Absorptive Neutral Density (ND) Filters", "4108", "ND-absorptive",
      ("od", "transmission_%", "material", "thick", "index_nd", "Tg_C"), (D(25), SQ(50)), 1, (1,),
      start=r"Precision Anti-Reflection .*www", end=r"Mounted Circular Neutral", xcut=(0, 170),
      const=(("ar_coating", "Rabs ≤1.0% @ 450-700nm"),)),
    T("main", 175, "Mounted Circular Neutral Density (ND) Filters", "1280", "ND-variable",
      ("density_range", "dia"), (A(""),), 2, (1, 10), start=r"Mounted Circular Neutral Density .*www", xcut=(0, 160),
      const=(("mounted", True), ("thickness_mm", 2.0))),
    T("main", 176, "SCHOTT Colored Glass Longpass Filters", "4043", "colored-glass",
      ("material", "cut", "color"), SCHOTT_LP_G, 1, (1,),
      const=(("filter_type", "longpass"), ("cut_on_note", "cut-on wavelength for 3mm thick filters"))),
    T("main", 177, "SCHOTT Colored Glass Bandpass Filters", "4042", "colored-glass",
      ("material", "cwl", "color"), tuple(_d(12.5, thickness_mm=t_) for t_ in (1.0, 2.0, 3.0)) + (
          _d(25.4, thickness_mm=3.0), _d(50, thickness_mm=3.0),
          V((("width_mm", 50.0), ("height_mm", 50.0), ("thickness_mm", 1.0)), (), "50 x 50mm"),
          V((("width_mm", 50.0), ("height_mm", 50.0), ("thickness_mm", 2.0)), (), "50 x 50mm")), 1, (1,),
      const=(("filter_type", "bandpass"),)),
    T("main", 178, "SCHOTT KG Colored Glass Heat Absorbing Filters", "4044", "colored-glass",
      ("size", "dimensional_tolerance_mm", "thick", "thickness_tolerance_mm", "surface_quality"), KG, 1, (1,),
      end=r"Isuzu ISK", const=(("filter_type", "heat absorbing"),)),
    T("main", 178, "Isuzu ISK Colored Glass Heat Absorbing Filters", "4093", "colored-glass",
      ("material", "OD_at_1064nm", "cut", "min_transmission_400-550nm_%"), (D(12.5), D(25), D(50)), 1, (1,),
      start=r"Isuzu ISK Colored Glass .*www", end=r"SCHOTT Matte", const=(("filter_type", "heat absorbing"),
                                                                      ("thickness_mm", 3.0))),
]
for _x in ((0, 88), (88, 161), (161, 400)):
    TABLES.append(T("main", 178, "SCHOTT Matte Colored Glass Filter Plates", "4162", "colored-glass",
                    ("material", "color", "filter_type"), (SQ(165),), 1, (1,), start=r"SCHOTT Matte Colored Glass .*www",
                    xcut=_x, lead_re=MATTE_RE, const=(("thickness_mm", 4.5), ("matte_unpolished", True))))
TABLES += [
    T("main", 179, "Hoya Colored Glass Longpass Filters", "1512", "colored-glass",
      ("material", "cut", "dimensional_tolerance_mm", "color"), HOYA_LP_G, 1, (1,), end=r"Hoya Colored Glass Bandpass",
      const=(("filter_type", "longpass"),)),
    T("main", 179, "Hoya Colored Glass Bandpass Filters", "1924", "colored-glass",
      ("material", "range_label", "cwl", "fwhm", "thick", "density_g_cm3", "Tg_C", "surface_quality"),
      (D(12, "12mm Dia."), SQ(25), D(25.4), D(50), SQ(50.8)), 1, (1,), start=r"Hoya Colored Glass Bandpass .*www",
      const=(("filter_type", "bandpass"),)),
]

"""Git-friendly part store (one JSON file per part) with in-memory search."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from . import materials
from .schema import Part

PARTS_DIR = Path(__file__).resolve().parents[2] / "data" / "parts"


def _path(part: Part) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", part.part_number)
    return PARTS_DIR / part.vendor / f"{safe}.json"


def save(part: Part) -> Path:
    p = _path(part)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(part.model_dump_json(indent=2) + "\n")
    load_all.cache_clear()
    return p


@lru_cache(maxsize=1)
def load_all() -> tuple[dict, ...]:
    out = []
    for f in sorted(PARTS_DIR.glob("*/*.json")):
        d = json.loads(f.read_text())
        Part.model_validate(d)  # refuse to serve invalid records
        out.append(d)
    return tuple(out)


def get(part_id: str) -> dict | None:
    pid = part_id.lower()
    for d in load_all():
        if d["id"].lower() == pid:
            return d
    return None


def _spectra() -> dict[str, Path]:
    return _spectrum_index(PARTS_DIR.parent / 'spectra')


@lru_cache(maxsize=1)
def _spectrum_index(directory: Path) -> dict[str, Path]:
    # Index only known files. Never interpolate a user-provided ID into a path.
    index = {json.loads(path.read_text())['part_id'].casefold(): path
             for folder in (directory, directory.parent / 'vendor_spectra')
             for path in folder.glob('*/*.json')}
    database = directory.parent.parent / '.cache/catalogs/searchlight/spectra.sqlite'
    if database.is_file():
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
            index.update((pid.casefold(), database) for pid, in db.execute('SELECT part_id FROM matches'))
    return index


def spectrum(part_id: str, min_nm: float = 0, max_nm: float = float('inf')) -> dict | None:
    if not 0 <= min_nm <= max_nm:
        raise ValueError('Expected 0 <= min_nm <= max_nm')
    path = _spectra().get(part_id.casefold())
    if path is None:
        return None
    if path.suffix != '.sqlite':
        record = json.loads(path.read_text())
        record['samples'] = [p for p in record['samples'] if min_nm <= p[0] <= max_nm]
        return record
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        row = db.execute('SELECT m.part_id,d.id,d.name,d.retrieved_at,d.batch_sha256 '
                         'FROM matches m JOIN designs d ON m.design_id=d.id WHERE m.part_id=?',
                         (part_id,)).fetchone()
        if not row:
            return None
        pid, key, name, stamp, digest = row
        points = db.execute('SELECT wavelength_nm,transmission_percent FROM samples '
                            'WHERE design_id=? AND wavelength_nm BETWEEN ? AND ? ORDER BY wavelength_nm',
                            (key, min_nm, max_nm))
        return dict(schema_version=1, part_id=pid, vendor='semrock', part_number=pid.split(':', 1)[1],
                    kind='vendor_reference_curve', vendor_measurement=False,
                    source=dict(url='https://searchlight.idex-hs.com/', design=name, viewer_id=key,
                                retrieved_at=stamp, batch_sha256=digest),
                    warnings=['SearchLight design reference, not a guaranteed specification or lot measurement. '
                              'Sampling may be sparse. Do not infer blocking OD from the plotting floor.'],
                    columns=['wavelength_nm', 'transmission_percent'], samples=[list(p) for p in points])


def covers_wavelength(d: dict, wl: float) -> bool:
    c = d.get("coating") or {}
    bands = c.get("bands") or []
    if d["category"] == "lens":
        if c.get("kind") == "uncoated" or not bands:
            try:
                return all(materials.get(m).range_um[0] * 1000 <= wl <= materials.get(m).range_um[1] * 1000
                           for m in d["lens"].get("materials") or [])
            except KeyError:
                return False
        for b in bands:
            lo, hi = b["min_nm"], b["max_nm"]
            if lo == hi:  # V-coat: narrow band around design wavelength
                lo, hi = lo * 0.98, hi * 1.02
            if lo <= wl <= hi:
                return True
        return False
    return any(b["min_nm"] <= wl <= b["max_nm"] for b in bands)


PRICE_STALE_DAYS = 365


def price_age(retrieved_at: str) -> tuple[int, bool]:
    """Days since the price was retrieved, and whether it is older than PRICE_STALE_DAYS."""
    from datetime import datetime, timezone
    t = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
    days = (datetime.now(timezone.utc) - t).days
    return days, days > PRICE_STALE_DAYS


def summary(d: dict) -> dict:
    offer = d.get('offer') or {}
    pdf = next((src for src in d.get('sources', []) if src.get('kind') == 'catalog-pdf'), {})
    s = {"id": d["id"], "title": d["title"], "category": d["category"],
         "price": offer.get('unit_price'), "currency": offer.get('currency'),
         "spec_only": not offer, "catalog_price": bool(offer and pdf),
         "price_retrieved_at": offer.get('retrieved_at'), "in_stock": offer.get('in_stock'),
         "url": offer.get('url') or pdf.get('url') or next((s['url'] for s in d.get('sources', [])), None)}
    if d['category'] == 'filter':
        s['has_spectrum'] = d['id'].casefold() in _spectra()
    if d.get('checks', {}).get('model_only'):
        s['model_only'] = True
    if historical := d.get('checks', {}).get('historical_price'):
        s['historical_price'] = historical
    if d["category"] == "lens":
        L = d["lens"]
        s.update(lens_type=L["lens_type"], efl_mm=L["efl_mm"], diameter_mm=L["diameter_mm"],
                 materials=L.get("materials"))
    elif d.get("component"):
        C = d["component"]
        if d['category'] == 'imaging-lens' or not offer:
            s['attributes'] = C.get('attributes', {})
        s.update({k: C.get(k) for k in ("subtype", "diameter_mm", "width_mm", "height_mm", "length_mm", "thickness_mm", "material",
                                         "wavelength_range_nm", "center_wavelength_nm", "bandwidth_nm",
                                         "cut_wavelength_nm", "optical_density", "efl_mm") if C.get(k) is not None})
    elif d["category"] == "waveplate":
        W = d["waveplate"]
        s.update(retardation=W["retardation"], design_wavelength_nm=W["design_wavelength_nm"],
                 diameter_mm=W["diameter_mm"], mounted=W["mounted"])
    else:
        M = d["mirror"]
        s.update(shape=M["shape"], efl_mm=M.get("efl_mm"), diameter_mm=M["diameter_mm"],
                 substrate=M.get("substrate"))
    c = d.get("coating") or {}
    s["coating"] = c.get("kind")
    s["price_age_days"], s["price_stale"] = price_age(offer['retrieved_at']) if offer else (None, None)
    s["coating_bands"] = [f"{b['min_nm']:g}-{b['max_nm']:g} nm {b['spec']}" for b in c.get("bands", [])]
    return s


def _wp_covers(d: dict, wl: float, tol_nm: float = 10.0) -> bool:
    """Waveplates are specified at one design wavelength (+/- tol)."""
    c = d.get("component")
    if c:
        r = c.get("wavelength_range_nm")
        if r:
            return r[0] <= wl <= r[1]
        cw = c.get("center_wavelength_nm")
        bw = c.get("bandwidth_nm") or 2 * tol_nm
        return cw is not None and abs(cw - wl) <= bw / 2
    w = d.get("waveplate")
    if not w:
        return False
    if w.get("wavelength_range_nm"):
        lo, hi = w["wavelength_range_nm"]
        return lo <= wl <= hi
    return abs(w["design_wavelength_nm"] - wl) <= tol_nm


def search(category: str | None = None, lens_type: str | None = None, mirror_shape: str | None = None,
           efl_mm: float | None = None, efl_tolerance_pct: float = 5.0,
           diameter_mm: float | None = None, diameter_tolerance_mm: float = 0.6,
           wavelength_nm: float | None = None, material: str | None = None,
           max_price: float | None = None, text: str | None = None,
           sort: str = "price", limit: int = 20, subtype: str | None = None,
           mount: str | None = None, magnification_x: float | None = None,
           priced_only: bool = False, vendor: str | None = None,
           with_spectrum: bool = False) -> dict:
    hits = []
    for d in load_all():
        if with_spectrum and d['id'].casefold() not in _spectra():
            continue
        if vendor and d['vendor'].casefold() != vendor.casefold():
            continue
        if (priced_only or max_price is not None) and not d.get('offer'):
            continue
        if category and d["category"] != category:
            continue
        spec = d.get("lens") or d.get("mirror") or d.get("component") or d.get("waveplate") or {}
        if subtype and spec.get("subtype") != subtype:
            continue
        if mount is not None or magnification_x is not None:
            attrs = spec.get('attributes') or {}
            designation = str(attrs.get('mount', '')).casefold()
            if mount is not None and mount.casefold() not in (designation, designation.split(' (')[0]):
                continue
            if magnification_x is not None and attrs.get('magnification_x', attrs.get('magnification')) != magnification_x:
                continue
        if lens_type and (d["category"] != "lens" or d["lens"]["lens_type"] != lens_type):
            continue
        if mirror_shape and (d["category"] != "mirror" or d["mirror"]["shape"] != mirror_shape):
            continue
        f = spec.get("efl_mm")
        if efl_mm is not None:
            if f is None or abs(f - efl_mm) > abs(efl_mm) * efl_tolerance_pct / 100:
                continue
        if diameter_mm is not None and (spec.get("diameter_mm") is None or abs(spec["diameter_mm"] - diameter_mm) > diameter_tolerance_mm):
            continue
        if wavelength_nm is not None and not _wp_covers(d, wavelength_nm) and not covers_wavelength(d, wavelength_nm):
            continue
        if material:
            mats = ((d.get("lens") or {}).get("materials") or [(d.get("mirror") or {}).get("substrate")
                     or (d.get("component") or {}).get("material") or ""])
            if not any(material.lower().replace("-", "") in (m or "").lower().replace("-", "") for m in mats):
                continue
        if max_price is not None and d["offer"]["unit_price"] > max_price:
            continue
        if text:
            hay = (d["title"] + " " + d["part_number"] + " " + (d.get("family") or "")).lower()
            if not all(t in hay for t in text.lower().split()):
                continue
        hits.append(d)
    if sort == "efl" and efl_mm is not None:
        hits.sort(key=lambda d: abs((d.get("lens") or d.get("mirror") or d["component"])["efl_mm"] - efl_mm))
    else:
        hits.sort(key=lambda d: d['offer']['unit_price'] if d.get('offer') else float('inf'))
    return {"total": len(hits), "results": [summary(d) for d in hits[:limit]]}


def stats() -> dict:
    parts = load_all()
    by: dict[str, int] = {}
    for d in parts:
        if d["category"] == "lens":
            k = "lens:" + d["lens"]["lens_type"]
        elif d["category"] == "mirror":
            k = "mirror:" + d["mirror"]["shape"]
        elif d["category"] == "waveplate":
            k = d["category"] + ":" + d["waveplate"]["retardation"]
        else:
            k = d["category"] + ":" + (d.get("component") or {}).get("subtype", "?")
        by[k] = by.get(k, 0) + 1
    vendors = sorted({d["vendor"] for d in parts})
    prices = [d['offer']['retrieved_at'] for d in parts if d.get('offer')]
    oldest = min(prices, default=None)
    return {"parts": len(parts), "with_spectrum": sum(d['id'].casefold() in _spectra() for d in parts),
            "priced": len(prices), "spec_only": len(parts) - len(prices), "vendors": vendors, "by_type": by, "oldest_price_snapshot": oldest}

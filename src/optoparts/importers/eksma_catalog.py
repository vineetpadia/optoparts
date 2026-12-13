"""Offline EKSMA 2022 catalog components. Never refreshes storefront records."""
import argparse
import re
import subprocess
from pathlib import Path

from .. import store
from ..schema import ComponentSpec, Offer, Part, Source
from . import base
from datetime import datetime, timezone

DATE = datetime(2022, 5, 10, tzinfo=timezone.utc)
SITE = 'https://www.eksmaoptics.com'
PDF = 'EKSMA_Optics_Optical_Components2022.pdf'
UV_FS = 'UV fused silica'

NUMBER = r'(-?\d+(?:\.\d+)?) '
ND = re.compile(NUMBER*2 + ' '.join(r'(240-' + prefix + r'\d\d) (\d+)' for prefix in ('25','26','50','56')) + '$')
CYL = re.compile(NUMBER*6 + r'(12[02]-[01]\d{3}E) (\d+)$')
WEDGE = re.compile(NUMBER + r'[\d.]+ [\d.]+ (?:[\d.]+ )?(31[01]-[01]1\d\dE) (\d+) (31[01]-[01]2\d\dE) (\d+)$')
CUBE = re.compile(r'(\d+) (?:– (\d+)|Rs>[\d.]+ Tp>[\d.]+) (\d+) × \3 ((?:351|430)-[01]\d{3}) (\d+) (\4-M2Ps?) (\d+)$')


def rows(page, text):
    for raw in text.splitlines():
        line = ' '.join(raw.split())
        if page == 17 and (m := ND.search(line)):
            for i, size in enumerate((25.4, 25.4, 50.8, 50.8)):
                dims = dict(width_mm=size, height_mm=size) if i%2 else dict(diameter_mm=size)
                spec = ComponentSpec(subtype='ND-absorptive', optical_density=m[1], wavelength_range_nm=(450,650),
                                     attributes={'internal_transmittance_pct_546nm': float(m[2])}, **dims)
                yield m[3+i*2], m[4+i*2], 'filter', f'Absorptive ND {m[1]}, {size} mm ' + ('square' if i%2 else 'round'), spec
        elif page in (47,48,49) and (m := CYL.search(line)):
            focal, a, b, ct, et, roc, sku, price = m.groups()
            material = UV_FS if sku[4]=='1' else 'BK7'
            shape = 'plano-convex' if sku.startswith('120') else 'plano-concave'
            spec = ComponentSpec(subtype=shape, efl_mm=focal, width_mm=a, height_mm=b, material=material,
                                 thickness_mm=ct, attributes={'edge_thickness_mm':float(et), 'radius_mm':float(roc)})
            yield sku, price, 'cylindrical-lens', f'{material} {shape} cylindrical lens, f={focal} mm, {a} × {b} mm', spec
        elif page in (53,54) and (m := WEDGE.search(line)):
            if m[2][:5] + '2' + m[2][6:] != m[4]:
                continue
            for i, diameter in ((2,12.7),(4,25.4)):
                material = UV_FS if m[i][4]=='1' else 'BK7'
                subtype = 'wedge' if page==53 else 'precision-wedge'
                spec = ComponentSpec(subtype=subtype, diameter_mm=diameter, thickness_mm=3 if page==53 else 6,
                                     material=material, attributes={'wedge_deg':float(m[1])})
                yield m[i], m[i+1], 'prism', f'{material} {subtype} prism, {m[1]}°, Ø{diameter} mm', spec
        elif page in (57,63) and (m := CUBE.search(line)):
            subtype = 'cube-polarizing' if page==63 else 'cube-nonpolarizing'
            band = (int(m[1]), int(m[2])) if m[2] else None
            label = f'{m[1]}–{m[2]}' if band else m[1]
            for i in (4,6):
                spec = ComponentSpec(subtype=subtype, width_mm=m[3], height_mm=m[3], length_mm=m[3],
                                     material=UV_FS if m[4][4]=='1' else 'BK7', wavelength_range_nm=band,
                                     center_wavelength_nm=None if band else m[1], attributes={'mounted':i==6})
                mount = 'Mounted' if i==6 else 'Unmounted'
                yield m[i], m[i+1], 'beamsplitter', f'{mount} {subtype} beamsplitter, {label} nm, {m[3]} mm', spec


def build(page, row):
    sku, price, category, title, spec = row
    return Part(id=f'eksma:{sku}', vendor='eksma', part_number=sku, title=title, category=category,
                component=spec, family=spec.subtype,
                offer=Offer(vendor='eksma', sku=sku, url=SITE, currency='EUR', unit_price=price,
                            buyable=True, retrieved_at=DATE),
                sources=[Source(kind='catalog-pdf', url=SITE, retrieved_at=DATE,
                                note=f'{PDF} p. {page}; catalogue price (not live); stock not verified')],
                checks={'price_source':'catalogue', 'catalog_rev':'20220510'})


def checked(part):
    path = store._path(part)
    if path.exists() and Part.model_validate_json(path.read_text()) != part:
        raise base.Skip('conflicting existing record')
    return part


def run(argv, name, parse):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('text', type=Path, nargs='?', help='optional pdftotext -layout output')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    text = args.text.read_text() if args.text else subprocess.check_output(
        ['pdftotext', '-layout', Path('.cache/catalogs/eksma') / PDF, '-'], encoding='utf-8')
    parts = list(parse(text))
    if not parts or len({p.id for p in parts}) != len(parts):
        parser.error('empty or duplicate catalog')
    base.run(name, ((p.id, lambda p=p: checked(p)) for p in parts), dry_run=args.dry_run)


def parse(text):
    pages = text.split('\f')
    for page in (17,47,48,49,53,54,57,63):
        for row in rows(page, pages[page-1]):
            yield build(page, row)


def cli(argv):
    run(argv, 'eksma-catalog', parse)

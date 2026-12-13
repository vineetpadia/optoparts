"""Offline import of three reviewed mount tables, Edmund 2026 Main Catalog p. 260."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .. import store
from ..schema import ComponentSpec, Offer, Part, Source
from . import base
from .edmund_mechanics import PDF
from .edmund_mirrors import VENDOR, family_url, open_catalog

# Transcribed from the rendered PDF: text extraction drops headers and #64-551.
# Optic diameter(s) or tube, centerline, H, W, T, CA, barrel thread or
# required circular mount, then (stock, USD) for 8-32, M4, dual post threads.
COMPACT = (
    ('12.7', 25.4, 37.9, 18, 6.4, 9.9, None, ('13-599', 18.50), ('13-598', 18.50), None),
    ('25.4', 25.4, 43.9, 30, 6.4, 22.9, None, ('13-591', 21), ('13-590', 20), None),
    ('50.8', 38.1, 69, 56, 10, 48, None, ('17-713', 30.50), ('17-712', 30.50), None),
    ('75/76.2', 38.1, 66.1, 56, 12.7, 71.5, None, ('18-702', 60), ('18-701', 60), None),
    ('12.5/12.7', 25.4, 34.4, 18, 10, 10.5, 'SM05', ('13-790', 19.50), ('13-789', 19.50), None),
    ('25/25.4', 25.4, 40.4, 30, 12, 23, 'SM1', ('13-788', 21), ('13-787', 21), None),
    ('50/50.8', 38.1, 66.1, 56, 12.7, 48, 'SM2', None, None, ('17-716', 36.25)),
    ('75/76.2', 50.8, 101.6, 84.5, 12.7, 71.5, 'SM3', None, None, ('18-703', 79.50)),
    ('100/101.6', 63.5, 127, 110, 20, 98, 'SM4', None, None, ('18-704', 102)),
    ('16', 25.4, 36.4, 22, 8, 16, 'S-Mount', ('13-792', 23), ('13-791', 23), None),
    ('30', 25.4, 43.4, 36, 8, 30, 'C-Mount', ('13-794', 27.25), ('13-793', 27.25), None),
    ('48', 38.1, 76.2, 54, 10, 48, 'T-Mount', None, None, ('17-715', 30.50)),
)

# Stock, optic diameter, CA, A, B, T1 (max optic thickness), T2, USD.
COMPONENT = (
    ('64-551', 5, 4, 30, 13.5, 5.7, 12, 32.75),
    ('64-552', 6, 5, 30, 13.5, 5.7, 12, 32.75),
    ('64-553', 9, 6, 30, 13.5, 6, 12, 32.75),
    ('64-554', 10, 7, 30, 13.5, 6, 12, 32.75),
    ('64-555', 12, 9, 35, 16, 10, 16, 32.75),
    ('64-556', 12.7, 9.5, 35, 16, 10, 16, 32.75),
    ('64-557', 15, 12, 35, 16, 10, 16, 32.75),
    ('64-558', 18, 15, 40, 19, 12, 18, 32.75),
    ('64-559', 20, 17, 40, 19, 12, 18, 32.75),
    ('64-560', 25, 22, 45, 21.5, 10, 16, 32.75),
    ('64-561', 25.4, 22, 45, 21.5, 10, 16, 32.75),
    ('64-562', 25.4, 22, 45, 21.5, 13, 19, 32.75),
    ('64-563', 30, 26, 50, 24, 6, 12, 32.75),
    ('64-564', 30, 26, 50, 24, 12, 18, 32.75),
    ('64-565', 38.1, 34, 60, 29, 12, 18, 32.75),
    ('64-566', 40, 36, 60, 29, 12, 18, 32.75),
    ('64-567', 50, 46, 70, 34, 12, 18, 49.25),
    ('64-568', 50, 46, 70, 34, 18, 24, 49.25),
    ('64-569', 50.8, 46, 70, 34, 12, 18, 49.25),
    ('64-570', 76.2, 71, 100, 49, 20, 26, 65.50),
)


def rows():
    for size, center, h, w, t, ca, interface, *cells in COMPACT:
        kind = 'Mirror' if interface is None else 'Lens'
        attrs = {'centerline_height_mm': center}
        label = f'{size}mm'
        if interface and interface.endswith('-Mount'):
            label += ' Tube'
            attrs.update(tube_diameter_mm=float(size), required_circular_mount=interface)
        else:
            attrs['optic_diameter_mm'] = size if '/' in size else float(size)
            if interface:
                attrs.update(barrel_thread=interface, retainer_ring_included=True)
            else:
                attrs['retention'] = 'set screw'
        for thread, cell in zip(('8-32', 'M4', 'M4 & 8-32'), cells, strict=True):
            if cell:
                spec = ComponentSpec(subtype=f'{kind.lower()}-mount', height_mm=h, width_mm=w,
                                     thickness_mm=t, clear_aperture_mm=ca, attributes={**attrs, 'post_thread': thread})
                yield (*cell, '4021', 'Compact Mirror & Lens Mounts', f'Compact {kind} Mount, {label}, {thread}', spec)
    for stock, size, ca, a, b, t1, t2, price in COMPONENT:
        spec = ComponentSpec(subtype='optic-mount', diameter_mm=a, thickness_mm=t2, clear_aperture_mm=ca,
                             material='Black Anodized Aluminum', attributes={'optic_diameter_mm': size, 'B_mm': b,
                             'optic_thickness_max_mm': t1, 'post_thread': '1/4-20 & M6'})
        yield stock, price, '3171', 'Optic Component Mounts', f'Optic Component Mount, {size}mm, {t1}mm max thickness', spec


def build_part(date, row):
    stock, price, code, family, title, spec = row
    url = family_url(code)
    offer = Offer(vendor=VENDOR, sku=stock, url=url, currency='USD', unit_price=price,
                  buyable=True, in_stock=None, retrieved_at=date)
    from .edmund_mechanics import interface_evidence
    updates, note = interface_evidence(260, code, spec)
    spec = spec.model_copy(update={'attributes': {**spec.attributes, **updates}})
    source = Source(kind='catalog-pdf', url=url, retrieved_at=date, note=note)
    part = Part(id=f'{VENDOR}:{stock}', vendor=VENDOR, part_number=stock, title=title, category='optomechanics',
                family=family, component=spec, offer=offer, sources=[source])
    path = store._path(part)
    if path.exists() and Part.model_validate_json(path.read_text()) != part:
        raise base.Skip('conflicting existing record')
    return part


def cli(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, default=PDF)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args(argv)
    catalog = open_catalog(args.catalog)
    if catalog.key != 'main':
        parser.error('expected 2026 Main Catalog')
    items = ((f'{VENDOR}:{row[0]}', lambda r=row: build_part(catalog.date, r)) for row in rows())
    base.run('edmund-mounts', items, verbose=args.verbose, dry_run=args.dry_run)


if __name__ == '__main__':
    cli(sys.argv[1:])

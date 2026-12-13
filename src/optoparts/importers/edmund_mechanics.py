"""Offline import of reviewed 2026 Main Catalog tables (pdftotext -layout)."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from .. import store
from ..schema import ComponentSpec, Offer, Part, PriceTier, Source
from . import base
from .edmund_mirrors import CATALOG_DIR, VENDOR, family_url, open_catalog

PDF = CATALOG_DIR / 'edmund-2026-main-catalog.pdf'
TEXT = CATALOG_DIR / 'txt/main-catalog.txt'
SKU = r'#(\d{2}-\d{3})'
USD = r'\$(\d+\.\d{2})'
PAIR = SKU + ' ' + USD
NUM = r'(\d+(?:\.\d+)?)'
THREADS = ('S-Mount', 'C-Mount', 'T-Mount')


FAMILIES = {'4669': 'Stainless Steel Mounting Posts', '2786': 'Post Holders', '4125': 'Pedestal Posts',
            '2855': 'Kinematic Mounts', '4315': 'Stainless Steel Extended Contact Ball Bearing Linear Translation Stages',
            '3968': 'S-, C-, and T-Mount Tube System Extension Tubes', '3970': 'S-, C-, and T-Mount Tube System Focus Tubes',
            '3813': 'SM Lens Tubes'}

# Main p.270: outlined table (not in text layer), transcribed from PDF.
# Extension length, SM1 SKU/price, SM05 SKU/price. Excludes retainer rings.
SM_TUBES = (
    (5, '35-754', 9, '35-775', 10.50),
    (10, '35-755', 9, '35-776', 10.50),
    (15, '35-756', 10.50, '35-777', 10.50),
    (20, '35-757', 10.50, '35-778', 13),
    (25, '35-758', 10.50, '35-779', 13),
    (50, '35-759', 14.25, '35-780', 20.25),
    (75, '35-760', 30.50, '35-781', 29.25),
    (100, '35-761', 41, '35-782', 35.25),
)


def rows(page: int, text: str):
    """Yield stock, price, optional (quantity, price), family ID, title, spec."""
    if page == 270 and 'www.edmundoptics.com/3813' in text:
        for length, a, p, b, q in SM_TUBES:
            for stock, price, thread, od, ca in ((a, p, 'SM1', 30, 22), (b, q, 'SM05', 16, 10)):
                yield stock, price, None, '3813', f'{thread} Lens Tube, {length}mm', ComponentSpec(
                    subtype='lens-tube', diameter_mm=od, clear_aperture_mm=ca, length_mm=length,
                    attributes={'thread': thread})
    for line in text.splitlines():
        s = ' '.join(line.split())
        if page == 249:
            m = re.search(NUM + r' [\d.]+ ' + (SKU + ' ') * 4 + USD, s)
            if m:
                length, *stocks, price = m.groups()
                for stock, stud in zip(stocks, ('8-32', '1/4-20', 'M4', 'M6')):
                    yield stock, price, None, '4669', f'Stainless Steel Mounting Post, {length}mm, {stud} stud', ComponentSpec(
                        subtype='post', diameter_mm=12.7, length_mm=float(length), material='Stainless Steel',
                        attributes={'stud': stud})
            m = re.search(r'\(' + NUM + r'mm\) ' + SKU + ' ' + SKU + ' ' + USD + ' ' + USD, s)
            if m:
                length, a, b, price, bulk = m.groups()
                for stock, thread in ((a, '1/4-20'), (b, 'M6 x 1')):
                    yield stock, price, (10, bulk), '2786', f'Post Holder, {length}mm, {thread}', ComponentSpec(
                        subtype='post-holder', length_mm=float(length), diameter_mm=25.4, attributes={'base_thread': thread})
        elif page == 248:
            # Two side-by-side tables; the extender column starts at 15-855.
            for length, a, b, price in re.findall(r'\(' + NUM + r'mm\) ' + SKU + ' ' + SKU + ' ' + USD, s):
                extender = a >= '15-855'
                name = 'Pedestal Extender' if extender else 'Pedestal Post'
                for stock, top, bottom in ((a, '8-32', '1/4-20'), (b, 'M4 x 0.7', 'M6 x 1')):
                    yield stock, price, None, '4125', f'{name}, {length}mm, {top}', ComponentSpec(
                        subtype='pedestal-extender' if extender else 'pedestal-post', diameter_mm=25.4,
                        length_mm=float(length), attributes={'top_thread': top, 'bottom_thread': top if extender else bottom})
        elif page == 250:
            # Square tables give each edge twice; only collapse equal edges.
            square = ' Sq. ' in s
            s = re.sub(r'([\d.]+) x \1(?= )', r'\1', s).replace(' Sq.', '').replace(' - ', ' ')
            m = re.fullmatch(r'([\d.]+/[\d.]+) ' + (NUM + ' ') * 4 + PAIR + ' ' + PAIR, s)
            if m:
                size, low, high, clear, thick, a, p, b, q = m.groups()
                shape = 'Square' if square else 'Circular'
                for screws, stock, price in ((2, a, p), (3, b, q)):
                    yield stock, price, None, '2855', f'Kinematic {shape} Optic Mount, {size}mm, {screws} screws', ComponentSpec(
                        subtype='kinematic-mount', clear_aperture_mm=float(clear), attributes={
                            'shape': shape, 'adjustment_screws': screws, 'optic_size_min_mm': float(low),
                            'optic_size_max_mm': float(high), 'optic_thickness_min_mm': float(thick)})
        elif page == 238:
            m = re.fullmatch(r'(\d+) x (\d+) [\d.]+" / ' + NUM + r'mm (Metric|English) ' + NUM + r' (.+) (\d+) ' + PAIR, s)
            if m:
                w, length, travel, pattern, accuracy, threads, load, stock, price = m.groups()
                yield stock, price, None, '4315', f'Ball Bearing Linear Translation Stage, {w} x {length}mm, {pattern}', ComponentSpec(
                    subtype='translation-stage', width_mm=float(w), length_mm=float(length), material='Stainless Steel',
                    attributes={'travel_mm': float(travel), 'hole_pattern': pattern, 'straight_line_accuracy_um': float(accuracy),
                                'mounting_threads': threads, 'load_capacity_kg': int(load)})
        elif page == 267:
            m = re.match(NUM + r'(?: - ' + NUM + r')?mm (Extension|Ext\. \(Acktar Hexa-Black™\)††|Focus Tube) ', s)
            if not m:
                continue
            low, high, kind = m.groups()
            # Missing S/C/T variants are explicit cells, not omitted columns.
            cells = re.match((r'(?:\* – –|' + PAIR + ' ' + USD + r')\s*') * 3, s[m.end():])
            if not cells:
                raise ValueError(f'Unrecognized tube row: {s}')
            for i, thread in enumerate(THREADS):
                stock, price, bulk = cells.groups()[3*i:3*i+3]
                if not stock:
                    continue
                attrs = {'thread': thread}
                if high:
                    attrs.update(length_min_mm=float(low), length_max_mm=float(high))
                    name = f'{low}-{high}mm Focus Tube'
                else:
                    name = f'{low}mm Extension Tube'
                    if 'Acktar' in kind:
                        attrs['finish'] = 'Acktar Hexa-Black'
                        name += ', Acktar Hexa-Black'
                yield stock, price, (5, bulk), '3970' if high else '3968', f'{thread} {name}', ComponentSpec(
                    subtype='lens-tube', length_mm=None if high else float(low), attributes=attrs)


def interface_evidence(page: int, code: str, spec: ComponentSpec) -> tuple[dict, str]:
    """Combine the row with its reviewed Main Catalog drawing and table headers.

    Some labels are outlines, not text. Pitches below are local to the indicated
    family, not defaults for metric threads. Keep rows() as the raw transcription.
    """
    attrs = spec.attributes
    note = f'Edmund Optics 2026 Main Catalog, page {page}'
    if page == 248 and code == '4125':
        table = 'Pedestal Extenders' if spec.subtype == 'pedestal-extender' else 'Pedestal Posts'
        return dict(top_thread_gender='female', bottom_thread_gender='female'), (
            f'{note}: {table} table specifies tapped holes at both top and bottom.')
    if page == 249 and code == '4669':
        # The female ends are not identified as top vs bottom. Only the stud
        # column identifies which removable screw the SKU is supplied with.
        stud = {'M4': 'M4 x 0.7', 'M6': 'M6 x 1', '8-32': '8-32', '1/4-20': '1/4-20'}[attrs['stud']]
        ends = 'M4 x 0.7 & M6 x 1' if stud.startswith('M') else '8-32 & 1/4-20'
        return dict(stud=stud, stud_gender='male', stud_preinstalled=True,
                    end_threads=ends, end_threads_gender='female'), (
            f'{note}: Stud column identifies the preinstalled set screw. Both post ends are female; '
            'the text specifies M4 x 0.7 / M6 x 1.0 (metric) or 8-32 / 1/4-20 (English). '
            'Drawing notes: End threads are unordered; no stud projection or installed height specified.')
    if page == 249 and code == '2786':
        # Use the contact circle in the end view, not the holder outside
        # diameter (25.4 mm) or the thumbscrew knob diameter (13.97 mm).
        return dict(post_diameter_mm=12.7, base_thread_gender='female',
                    post_hole_depth_mm=round(spec.length_mm - 6.35, 2), bore_floor_thickness_mm=6.35,
                    locking_screw_axis_from_top_mm=12.7, locking_screw_included=True), (
            f'{note}: Post Holders center the 12.7 mm posts described alongside. Drawing shows '
            '12.7 mm contact diameter and internal 1/4-20 or M6 x 1.0 base thread. '
            'Post hole depth is holder length minus 6.35 mm, not installed insertion depth. '
            'Drawing notes: 25.4 mm body OD, 6.35 mm floor, included locking thumbscrew axis '
            '12.7 mm below rim. Not a minimum insertion or thread engagement specification.')
    if page == 260 and code == '4021':
        thread = {'M4': 'M4 x 0.7', '8-32': '8-32', 'M4 & 8-32': 'M4 x 0.7 & 8-32'}[attrs['post_thread']]
        updates = dict(post_thread=thread, post_thread_gender='female')
        note = (f'{note}: Compact Mirror & Lens Mounts post mounting columns select the thread(s); '
                'section drawing labels the tapped hole M4 x 0.7 or #8-32.')
        if '&' not in thread:  # Section shows a single centered tapped hole.
            updates['post_axis_from_face_mm'] = spec.thickness_mm / 2
            note += (' Drawing notes: Post axis is T/2 from the face along the optical axis; '
                     'centerline height is measured from the mounting flat, not the bench.')
        return updates, note
    if page == 260 and code == '3171':
        return dict(post_thread='1/4-20 & M6 x 1', post_thread_gender='female',
                    centerline_height_mm=attrs['B_mm']), (
            f'{note}: Optic Component Mounts have two tapped post holes, shown as 1/4-20 and '
            'M6 x 1.0. Drawing dimension B runs from either mounting flat to the optical centerline.')
    return {}, note


def build_part(page, date, row):
    stock, price, bulk, code, title, spec = row
    url = family_url(code)
    tiers = [PriceTier(min_quantity=bulk[0], unit_price=float(bulk[1]))] if bulk else []
    offer = Offer(vendor=VENDOR, sku=stock, url=url, currency='USD', unit_price=float(price),
                  tiers=tiers, buyable=True, in_stock=None, retrieved_at=date)
    updates, note = interface_evidence(page, code, spec)
    spec = spec.model_copy(update={'attributes': {**spec.attributes, **updates}})
    source = Source(kind='catalog-pdf', url=url, retrieved_at=date, note=note)
    part = Part(id=f'{VENDOR}:{stock}', vendor=VENDOR, part_number=stock, title=title,
                category='optomechanics', family=FAMILIES[code], component=spec, offer=offer, sources=[source])
    path = store._path(part)
    if path.exists() and Part.model_validate_json(path.read_text()) != part:
        raise base.Skip('conflicting existing record')
    return part


def items(text, date):
    pages = text.split('\f')
    for page in (238, 248, 249, 250, 267, 270):
        for row in rows(page, pages[page-1]):
            yield f'{VENDOR}:{row[0]}', lambda p=page, r=row: build_part(p, date, r)


def cli(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, default=PDF)
    parser.add_argument('--text', type=Path, default=TEXT)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args(argv)
    catalog = open_catalog(args.catalog)
    if catalog.key != 'main':
        parser.error('expected 2026 Main Catalog')
    base.run('edmund-mechanics', items(args.text.read_text(encoding='utf8'), catalog.date),
             verbose=args.verbose, dry_run=args.dry_run)

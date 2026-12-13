"""Import telecentric lenses from Edmund's offline Imaging Optics V263, pp. 145–171."""
import argparse
import re
from pathlib import Path

from .. import store
from ..schema import ComponentSpec, Offer, Part, Source
from . import base
from .edmund_mirrors import CATALOG_DIR, VENDOR, family_titles, family_url, open_catalog

PDF = CATALOG_DIR / 'edmund-2026-imaging-optics-V263.pdf'
# Table headings are partly outlined and graph captions sometimes disagree.
# Key by first lens in each table, not PDF drawing order. Gold has two columns.
MAG = {
    '34-033': .179, '34-032': .238, '34-031': .368, '34-018': .093,
    '34-017': .124, '34-016': .191, '34-015': .377, '34-013': .066,
    '34-012': .088, '34-011': .136, '34-010': .268, '34-008': .045,
    '34-007': .06, '34-006': .093, '34-005': .184, '34-003': .037,
    '34-002': .05, '34-001': .077, '34-000': .151,
    '88-602': .367, '62-911': .5, '15-871': .345, '88-603': .55,
    '15-873': .69, '62-901': .9, '16-748': .28, '16-749': .5,
    '63-232': 1.7, '62-922': .28, '62-912': .5, '16-750': .9,
    '17-205': .06, '17-204': .08, '58-259': .09, '55-348': .125,
    '58-258': .18, '55-349': .25, '58-257': .36, '54-798': .5,
    '58-256': .73, '55-350': 1, '63-073': .2, '56-676': .25,
    '58-428': .3, '56-677': .4, '63-074': .5, '56-678': .6,
    '67-731': .75, '58-430': 1, '58-431': 2, '58-432': 4,
    '63-745': 1, '63-746': 2, '63-747': 3, '63-748': 4,
    '63-741': .5, '63-742': .8, '63-733': 1, '63-734': 2,
    '63-735': 3, '63-736': 4, '63-743': 6, '63-744': 8,
    '63-729': .5, '63-730': .75, '63-731': 1, '63-732': 2,
    '63-738': 3, '33-096': 1, '33-100': 1, '33-101': 2,
}
# Tables drawn as paths rather than text in V263.
OUTLINED = {
    152: [('21-069', 3495, .274, 110, 'In-Line'), ('21-068', 3260, .274, 110, 'Standard'),
          ('62-921', 6370, .28, 182, 'Standard')],
    160: [('56-675', 1295, .16, 177, 'Standard'), ('26-624', 1335, .16, 177, 'SWIR')],
}
SKU = r'#(\d\d-\d{3})\*?'
PRICE = r'\$([\d,]+\.\d{2})'
GOLD = re.compile('Stock No. ' + SKU + ' ' + SKU + ' Price ' + PRICE + ' ' + PRICE)
LENS = re.compile(r'(?:(?<!Clamp )(?:(Standard|SWIR|In[ -]Line) )?Stock No\.|'
                  r'((?:[CF]-Mount|TFL-Mount|M\d+ x [\d.]+) \([\d.]+mm Flange\)))'
                  r' */ *Price ' + SKU + ' ' + PRICE)


def rows(page, text):
    for sku, cost, mag, wd, variant in OUTLINED.get(page, []):
        yield sku, cost, dict(magnification_x=mag, working_distance_mm=wd, mount='C-Mount', variant=variant)
    for block in text.split('Working Distance (')[1:]:
        wd = re.match(r'(?:±(\d+))?mm\): (\d+)(?: *- *(\d+))?', block)
        tolerance, low, high = wd.groups()
        if high:
            left, right, p1, p2 = GOLD.search(block).groups()
            for sku, cost in [(left, p1), (right, p2)]:
                yield sku, float(cost.replace(',', '')), dict(magnification_x=MAG[sku], mount='C-Mount',
                    working_distance_min_mm=int(low), working_distance_max_mm=int(high))
            continue
        matches = LENS.findall(block)
        mag = MAG[matches[0][2]]
        inline = False
        for label, mount, sku, cost in matches:
            if label != 'SWIR':
                inline = label.startswith('In')
            variant = 'In-Line' if inline else 'Standard'
            if label == 'SWIR':
                variant = 'In-Line SWIR' if inline else 'SWIR'
            attrs = dict(magnification_x=mag, working_distance_mm=int(low),
                         mount=mount or 'C-Mount', variant=variant)
            if tolerance:
                attrs['working_distance_tolerance_mm'] = int(tolerance)
            yield sku, float(cost.replace(',', '')), attrs


def build(page, date, family, code, row):
    sku, cost, attrs = row
    url = family_url(code)
    wd = attrs.get('working_distance_mm') or f"{attrs['working_distance_min_mm']}-{attrs['working_distance_max_mm']}"
    title = f"{family}, {attrs['magnification_x']:g}X, {wd}mm WD, {attrs['mount']}"
    if attrs.get('variant', 'Standard') != 'Standard':
        title += ', ' + attrs['variant']
    part = Part(id=f'{VENDOR}:{sku}', vendor=VENDOR, part_number=sku, title=title,
                category='imaging-lens', family=family,
                component=ComponentSpec(subtype='telecentric', attributes=attrs),
                offer=Offer(vendor=VENDOR, sku=sku, url=url, currency='USD', unit_price=cost,
                            buyable=True, in_stock=None, retrieved_at=date),
                sources=[Source(kind='catalog-pdf', url=url, retrieved_at=date,
                                note=f'Edmund Optics 2026 Imaging Optics Catalog (V263), page {page}')])
    path = store._path(part)
    if path.exists() and Part.model_validate_json(path.read_text()) != part:
        raise base.Skip('conflicting existing record')
    return part


def items(cat):
    seen = set()
    for page in range(145, 172):
        family, code = family_titles(cat, page)[0]
        family = family.replace('TLTM', 'TL').replace('®', '')
        for row in rows(page, cat.text(page)):
            if row[0] in seen:
                raise ValueError(f'Duplicate lens {row[0]}')
            seen.add(row[0])
            yield f'{VENDOR}:{row[0]}', lambda p=page, f=family, c=code, r=row: build(p, cat.date, f, c, r)


def cli(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, default=PDF)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    cat = open_catalog(args.catalog)
    if cat.key != 'imaging':
        parser.error('expected Imaging Optics Catalog V263')
    base.run('edmund-telecentric', items(cat), dry_run=args.dry_run)


if __name__ == '__main__':
    import sys
    cli(sys.argv[1:])

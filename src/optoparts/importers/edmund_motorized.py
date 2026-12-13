"""Offline Edmund 2026 Main Catalog motorized stages and actuators, pp. 243–248."""
import argparse
import re
import sys
from pathlib import Path

from .. import store
from ..schema import ComponentSpec, Offer, Part, Source
from . import base
from .edmund_mechanics import PDF, TEXT
from .edmund_mirrors import VENDOR, family_url, open_catalog

CELL = r'#(\d\d-\d{3}) \$([\d,]+\.\d{2})'
OPTION = rf'(?:{CELL}|- -)'
# Paired tables: no encoder, then rotary encoder. Keep blank cells on p.244.
PAIRED = {'3306': 200, '2918': 500, '3694': 500, '3305': 200, '4406': 200}
# Match only the stage columns; accessory tables can occur on either side.
PATTERNS = {
    '3306': r'^(\d+\.\d+) \d+ \(Unidirectional\) [\d.]+ [\d.]+ 21',
    '4525': r'^(\d+\.0) \d+ x \d+ [\d.]+',
    '2918': r'(\d+\.0) \d+ \(unidirectional\) 0\.0003 to \d+',
    '4364': r'(\d+\.0) \d+ \(unidirectional\) 0\.0002 to \d+ [\d.]+ x 131\.0 57\.2 400 CPR',
    '4275': r'(\d+)mm Travel, Belt Driven Motorized Linear Stage \d+',
    '3694': r'^(20\.0)',
    '3305': r'^(60)',  # diameter, not travel
    '4406': r'^40 x 40 [\d.]+ (±\d+) \d+',
    '3692': r'(\d+) x (\d+)mm (N/A|200 CPR) \d+ x \d+mm \d+ \(Unidirectional\) <\d+',
    '4520': r'Centered Load (\d+) in X (\d+) in Y [\d.]+ to 750',
    '4648': r'^(Linear \([XZ]\)|Goniometer|Rotary) [\d.]+ x [\d.]+ (±?[\d.]+) \d+ (High|Low) vacuum \(10-\d Torr\)',
    '4582': r'^(\d+) (Metric|English) (\d+ x \d+) \d+ \d+ 30',
    '3304': r'^(\d+\.\d+) 25 \d+ \(Unidirectional\) [\d.]+ L x 49\.4 W x 20\.0 H (N/A|250 CPR)',
}


def details(code, fields, column):
    travel, *extra = fields
    attrs = {'axes': 1}
    labels = []
    if code == '4648':
        motion, travel, vacuum = fields
        attrs.update(motion=motion, vacuum=vacuum)
        labels.extend([motion, vacuum + ' vacuum'])
        if motion.startswith('Linear'):
            attrs['axis'] = motion[-2]
    if code == '3694':
        attrs['axis'] = 'Z'
    if code == '4582':
        attrs.update(hole_pattern=extra[0], platform_size_mm=extra[1])
        labels.extend([extra[0], extra[1] + 'mm platform'])
    if code in ('3692', '4520'):
        attrs.update(axes=2, travel_x_mm=int(travel), travel_y_mm=int(extra[0]))
        labels.append(f'{travel} x {extra[0]}mm travel')
    elif travel.startswith('±'):
        attrs['travel_plus_minus_deg'] = int(travel[1:])
        labels.append(travel + '°')
    elif code == '3305' or (code == '4648' and travel == '360'):
        attrs['travel_deg'] = 360
        labels.append('360°')
    else:
        attrs['travel_mm'] = float(travel)
        labels.append(travel + 'mm travel')
    if code in PAIRED or code in ('3692', '3304'):
        encoder = (f'{PAIRED[code]} CPR' if column else 'N/A') if code in PAIRED else extra[-1]
        attrs['encoder'] = encoder != 'N/A'
        labels.append(encoder + ' encoder' if attrs['encoder'] else 'no encoder')
    return ', '.join(labels), attrs


def rows(text):
    code = None
    for line in text.splitlines():
        line = ' '.join(line.split())
        heading = re.fullmatch(r'(.+) www\.edmundoptics?\.com/(\d+)', line)
        if heading:
            family, code = heading.groups()
        if code not in PATTERNS:
            continue
        cells = OPTION + ' ' + OPTION if code in PAIRED else CELL
        match = re.search(PATTERNS[code] + ' ' + cells, line)
        if not match:
            continue
        groups = match.groups()
        count = 4 if code in PAIRED else 2
        for i in range(0, count, 2):
            sku, price = groups[-count:][i:i+2]
            if sku:
                label, attrs = details(code, groups[:-count], i // 2)
                yield sku, float(price.replace(',', '')), code, family, label, attrs


def build_part(page, date, row):
    sku, price, code, family, label, attrs = row
    url = family_url(code)
    subtype = 'linear-actuator' if code == '3304' else 'motorized-stage'
    part = Part(id=f'{VENDOR}:{sku}', vendor=VENDOR, part_number=sku, title=f'{family}, {label}',
                category='optomechanics', family=family,
                component=ComponentSpec(subtype=subtype, attributes=attrs),
                offer=Offer(vendor=VENDOR, sku=sku, url=url, currency='USD', unit_price=price,
                            buyable=True, in_stock=None, retrieved_at=date),
                sources=[Source(kind='catalog-pdf', url=url, retrieved_at=date,
                                note=f'Edmund Optics 2026 Main Catalog, page {page}')])
    if store._path(part).exists():
        raise base.Skip('existing record')
    return part


def items(text, date):
    for page, section in enumerate(text.split('\f')[242:248], 243):
        for row in rows(section):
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
    base.run('edmund-motorized', items(args.text.read_text(encoding='utf8'), catalog.date),
             verbose=args.verbose, dry_run=args.dry_run)


if __name__ == '__main__':
    cli(sys.argv[1:])

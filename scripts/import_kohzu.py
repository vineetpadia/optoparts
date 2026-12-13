"""Import explicit Kohzu specification table models from PDF layout text."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/kohzu'
STAGES = {
    'linear-stage': 'XM XA SXA MVXA',
    'xy-stage': 'YM YA SYA',
    'vertical-stage': 'ZM ZA MVZA',
    'rotation-stage': 'RM RA MVRA',
    'swivel-stage': 'SH ST SA MVSA',
    'xy-theta-stage': 'YRA',
}
KINDS = {prefix: kind for kind, prefixes in STAGES.items() for prefix in prefixes.split()}
MANUAL = {'XM', 'YM', 'ZM', 'RM', 'SH', 'ST'}
MODEL = re.compile(r'([A-Z]+)(?:\d{2}[ABF]|\d{4})-[A-Z0-9]+(?:-[A-Z]+)*|(YRA)-\d{3}')
CONTROLS = {
    'CRUX-D': 'motor-controller', 'ARIES': 'motor-controller', 'LYNX': 'motor-controller',
    'TITAN-AⅡ': 'motor-driver-box', 'TITAN-DⅡF': 'motor-driver-box',
    **{sku: 'motor-driver' for sku in 'MD-551F MD-55F MD-255F MD-355F MD-455F'.split()},
}


def rows(page):
    text = ' '.join(page.replace('－', '-').split())
    if 'Vibration Isolating Table /' in text:
        for row in re.findall(r'型式 (.{1,180}?) Model Number', text):
            for sku in row.split():
                if re.fullmatch(r'(?:AS|RB|HAX|HMX)-\d{4}|RBJ-\d{4}T', sku):
                    yield sku, 'vibration-isolation-table', {}
    if ' Product Type ' in text:
        for row in re.findall(r'型式 (.{1,80}?) Model Number', text):
            for sku in row.split():
                if sku in CONTROLS:
                    yield sku, CONTROLS[sku], {}

    # Stop at the table size row: assembly examples and accessory references
    # elsewhere on the page do not establish orderable stage models.
    table = re.search(r' 型式 (.{1,285}?) テーブル面 (.{1,75}?) Table Size', ' ' + text[:600])
    if not table:
        return
    standard, _, mirror = table[1].partition('勝手違い型式')
    sizes = set(re.findall(r'Φ\d+mm|\d+mm×\d+mm', table[2].replace(' ', '')))
    for mirrored, row in enumerate((standard, mirror)):
        label = 'Mirror Model Number' if mirrored else 'Model Number'
        if label not in row or '①' in row:
            continue
        for sku in row.split():
            match = MODEL.fullmatch(sku)
            if not match:
                continue
            prefix = match[1] or match[2]
            if prefix not in KINDS:
                continue
            attrs = {'operation': 'manual' if prefix in MANUAL else 'motorized'}
            if mirrored:
                attrs['mirror_configuration'] = True
            if prefix.startswith('MV'):
                attrs['vacuum_compatible'] = True
            # Merged columns prevent assigning multiple sizes reliably.
            if len(sizes) == 1:
                attrs['table_size'] = next(iter(sizes))
            yield sku, KINDS[prefix], attrs


def parts(root=ROOT):
    seen = {}
    for path in sorted(root.glob('*.pdf.txt')):
        for page, text in enumerate(path.read_text().split('\f'), 1):
            for sku, kind, attrs in rows(text):
                if sku in seen:
                    if seen[sku] != (kind, attrs):
                        raise ValueError(f'Conflicting specifications for {sku}')
                    continue
                seen[sku] = kind, attrs
                title = ' '.join(filter(None, (sku, attrs.get('operation'), kind.replace('-', ' '))))
                yield make(path.with_suffix(''), page, sku, 'optomechanics', kind, title, attributes=attrs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = [checked(p) for p in parts()]
    if not records:
        parser.error('No Kohzu specification tables found')
    if not args.dry_run:
        for record in records:
            store.save(record)
    print(len(records), Counter(p.component.subtype for p in records))

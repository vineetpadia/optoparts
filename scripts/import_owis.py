"""Import printed OWIS type/order-number pairs from cached PDF layout text."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/owis'
# Some tables contain several kinds of hardware; classify by the printed type,
# not the table heading. Unreviewed families are deliberately excluded.
FAMILIES = {
    'linear-stage': 'LPT LT LPTM LTM LIMES HPL',
    'translation-stage': 'VT MVT',
    'measuring-stage': 'MT MTM',
    'xy-stage': 'KT KTA MKT PKT PKTM CROSS FV',
    'vertical-stage': 'HV HT HVM HUMES',
    'rotation-stage': 'DT DV DMT DRTM',
    'angular-stage': 'WV',
    'goniometer': 'GO TP MOGO TPM',
    'linear-actuator': 'MMS',
    'micrometer': 'MS MSD',
    'fine-thread-screw': 'FGS',
    'mounting-plate': 'UMP',
    'mirror-mount': 'K',
    'transmitting-mount': 'TRANS',
    'fiber-positioner': 'FAPO',
    'tilt-stage': 'NT DNT DTT',
    'prism-stage': 'PR',
    'laser-mount': 'LJ',
    'mounting-cube': 'W',
    'adjustable-insert': 'JT',
    'iris-diaphragm': 'IB IBM',
    'slit': 'SP',
    'optic-holder': 'OH OHU UNOH G',
    'rotary-mount': 'DOH',
    'reduction-insert': 'EINSR EINS',
    'fiber-adapter': 'FASE',
    'filter-slide': 'FS',
    'filter-holder': 'FH',
    'filter-wheel': 'FR FRM',
    'flip-mirror-holder': 'KSH KSHM',
    'column': 'SL',
    'pin': 'STF',
    'spherical-head': 'KKGL',
    'magnetic-base': 'MAGF',
    'optical-delay-line': 'ODL',
    'grid-board': 'ARP',
    'pinhole': 'LB',
    'drilled-aperture': 'TB',
}
KINDS = {family: kind for kind, names in FAMILIES.items() for family in names.split()}
PAIR = re.compile(
    r'(?<!\S)(?P<model>(?P<family>' + '|'.join(KINDS) + r')'
    r'(?:[ -]?\d[\w.,/-]*(?: 40-\d+)?|-[A-Z][\w.,/-]*)?) +'
    r'(?P<sku>\d{2}\.[A-Z0-9]{3}\.[A-Z0-9]{4,5}(?:\.ESM)?|75\.\d{3}\.\d{3}|'
    r'87\.\d{3}\.\d{3}\.\d{2})(?=\s|$)'
)
RANGE = re.compile(r'\b(\d+(?:[.,]\d+)?) mm (?:Stellweg/|Hub/)?(travel|measuring range)\b')


def rows(page):
    block = page.partition('Ordering Information')[2]
    block = re.split(r'Zubehör|Accessories', block, maxsplit=1)[0]
    if not re.search(r'Typ\s*/\s*type\s+Bestell-Nr\./part no\.', block, re.I):
        return
    motor = None
    for line in block.splitlines():
        line = ' '.join(line.split())
        if 'Typ/type' in line:
            drive = re.search(r'with (step motor|DC (?:servo ?)?motor)', line)
            motor = drive[1].replace('servomotor', 'servo motor') if drive else None
        # Both switch columns share the travel value. Never infer travel from
        # the model name (e.g. LTM 80-75 is listed with 70 mm travel).
        distance = RANGE.search(line)
        for pair in PAIR.finditer(line):
            model = pair['model']
            if model == pair['family'] and model != 'MAGF':
                continue
            attrs = {'model': model}
            if motor:
                attrs['motor'] = motor
            if distance:
                key = 'travel_range_mm' if distance[2] == 'travel' else 'measuring_range_mm'
                attrs[key] = float(distance[1].replace(',', '.'))
            yield pair['sku'], KINDS[pair['family']], attrs


def parts(root=ROOT):
    seen = {}
    for path in sorted(root.glob('OWIS_catalog_*.pdf.txt')):
        for page, text in enumerate(path.read_text().split('\f'), 1):
            for sku, kind, attrs in rows(text):
                if 'ManPos' in path.name and kind != 'mounting-plate':
                    attrs['operation'] = 'manual'
                elif 'MotPos' in path.name:
                    attrs['operation'] = 'motorized'
                if sku in seen:
                    if seen[sku] != attrs:
                        raise ValueError(f'Conflicting types for {sku}')
                    continue
                seen[sku] = attrs
                title = f"{attrs['model']} {kind.replace('-', ' ')}"
                yield make(path.with_suffix(''), page, sku, 'optomechanics', kind, title, attributes=attrs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = [checked(p) for p in parts()]
    if not records:
        parser.error('No OWIS ordering tables found')
    if not args.dry_run:
        for record in records:
            store.save(record)
    print(len(records), Counter(p.sources[0].note.split(',')[0] for p in records))

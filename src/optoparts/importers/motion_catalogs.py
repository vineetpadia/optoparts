"""Offline PI and Standa motion tables from cached pdftotext -layout pages."""
import re
from pathlib import Path

from ._catalog import make, run

ROOT = Path(__file__).resolve().parents[3] / '.cache/catalogs'
# PDF page intervals for the mechanical sections of these editions. In particular,
# omit the 412/417 configurator fragments, controller and accessory sections.
SECTIONS = {
    '131': [(25, 75, 'piezo-stage'), (87, 103, 'piezo-scanner'),
            (107, 117, 'tip-tilt-platform'), (121, 165, 'piezo-actuator')],
    '132': [(31, 51, 'linear-stage'), (73, 125, 'linear-stage'),
            (127, 133, 'vertical-stage'), (141, 161, 'xy-stage'),
            (165, 191, 'rotation-stage'), (203, 231, 'linear-actuator')],
    '135': [(27, 47, 'linear-stage'), (49, 49, 'vertical-stage'),
            (53, 59, 'xy-stage'), (65, 75, 'rotation-stage'),
            (79, 83, 'parallel-positioner'), (87, 101, 'linear-actuator')],
    '136': [(33, 49, 'hexapod'), (57, 77, 'hexapod')],
}
PI_CODE = re.compile(r'(?<!\S)[PLMAQVNSHU]-\d{3}\.[A-Z0-9]{2,}(?=\**(?:\s|$))')


def pi_rows(text):
    lines = text.splitlines()
    for i, line in enumerate(lines):
        head, unit, _ = line.partition('Unit')
        codes = PI_CODE.findall(head)
        if not unit or not codes:
            continue
        rows = [codes]
        for extra in lines[i+1:i+8]:
            if not extra.strip():
                continue
            if not PI_CODE.match(extra.lstrip()) or 'Unit' in extra:
                break
            rows.append(PI_CODE.findall(extra))
        # Only assign values where the columns are unambiguous. Stacked models
        # can represent successive travel lengths or alternative connectors.
        attrs = [{} for _ in codes]
        for raw in lines[i+1:i+32]:
            if 'Unit' in raw:
                break
            fields = re.split(r'\s{2,}', raw.strip())
            key = fields[0].lower()
            if key == 'active axes' and len(fields) == len(codes)+1:
                for spec, axes in zip(attrs, fields[1:]):
                    if not axes.endswith(','):
                        spec['axes'] = axes
            if not re.match(r'^(travel range|rotation range|closed-loop travel|open-loop travel|load capacity|push force capacity|sensor resolution|mass)\b', key):
                continue
            if len(fields) < len(codes)+2 or fields[len(codes)+1] not in ('mm','μm','nm','°','N','kg','g'):
                continue
            label = f'{key.removesuffix(" at").rstrip(",")} ({fields[len(codes)+1]})'
            for spec, value in zip(attrs, fields[1:]):
                values = value.split(' / ')
                if all(re.fullmatch(r'[±>–−-]?\d+(?:\.\d+)?(?: × \d+)?', v) for v in values):
                    if len(values) == 1 or len(values) == len(rows):
                        spec[label] = values
        for j, row in enumerate(rows):
            for k, sku in enumerate(row):
                spec = {}
                if len(row) == len(codes) and head.count('.') == len(codes):
                    for name, val in attrs[k].items():
                        spec[name] = val[j if len(val) > 1 else 0] if isinstance(val, list) else val
                yield sku, spec


# Only complete lines in identified ordering blocks, not nearby examples or kits.
ORDERS = {
    103: ('optical-positioner', r'(5ZYP-\S+) – (\d” Positioner with ring \S+)'),
    122: ('optical-mount', r'(5LAOMV?-600) – (.*?Optical Mount)'),
    198: ('linear-stage', r'(8MT200-\S+) (Motorized Translation Stage with .+)'),
    200: ('xy-stage', r'(8MTF-\S+) (Travel range .+)'),
    217: ('rotation-stage', r'(8MR174\S+) (Motorized Rotation Stage with .*?motor \S+)'),
    235: ('mirror-mount', r'(8MKVDOM\S+) (.*?motor for Ø[\d.]+ mm)'),
}


def standa_rows(page, text):
    block = '\n'.join(' '.join(line.split()) for line in
                      text.partition('ORDERING INFORMATION')[2].splitlines())
    if page in ORDERS:
        kind, pattern = ORDERS[page]
        for sku, description in re.findall(pattern, block):
            yield sku, kind, {'configuration': description}
    if page == 205:
        for a, b, resolution in re.findall(r'(8MTL1301-170-LEn1(?:-\d+)?)\s+(8MTL1401-300-LEn1(?:-\d+)?)\s+[^8]*?Resolution: ([\d.]+) µm', block):
            for sku in (a, b):
                yield sku, 'linear-stage', {'resolution_um': float(resolution)}
    header = re.search(r'^ *Model +(?:Units +)?(8\S+(?: +8\S+)*)', text, re.M)
    if not header:
        return
    models = header[1].split()
    travel = re.search(r'^ *Travel range +(?:\(.*?\) +)?(mm|deg) +(.+)', text, re.M)
    for i, sku in enumerate(models):
        if 'XXX' in sku or not re.fullmatch(r'8[A-Za-z0-9.-]+', sku):
            continue
        if sku.startswith('8MR') or sku in ('8-0143', '8-0165'):
            kind = 'rotation-stage'
        elif sku.startswith('8MVT') or 'Z-' in sku:
            kind = 'vertical-stage'
        elif sku.startswith('8HEX'):
            kind = 'hexapod'
        elif 'XY' in sku:
            kind = 'xy-stage'
        else:
            kind = 'linear-stage' if sku.startswith('8MTL') else 'motion-system'
        attrs = {}
        if travel:
            values = re.split(r'  +', travel[2].strip())
            if len(values) == len(models):
                attrs['travel_range_' + travel[1]] = values[i]
        yield sku, kind, attrs


def parts(root=ROOT):
    seen = set()
    for vendor in ('pi', 'standa'):
        for path in sorted((root/vendor).glob('*.pdf.txt')):
            pdf = path.with_suffix('')
            for page, text in enumerate(path.read_text().split('\f'), 1):
                if vendor == 'pi':
                    ranges = SECTIONS.get(path.name[6:9], [])
                    subtype = next((s for lo, hi, s in ranges if lo <= page <= hi), None)
                    if not subtype:
                        continue
                    rows = ((sku, subtype, spec) for sku, spec in pi_rows(text))
                else:
                    rows = standa_rows(page, text)
                for sku, kind, spec in rows:
                    key = vendor, sku.casefold()
                    if key not in seen:
                        seen.add(key)
                        yield make(pdf, page, sku, 'optomechanics', kind,
                                   f'{sku} {kind.replace("-", " ")}', attributes=spec)


def cli(argv=None):
    run('motion_catalogs', parts(), argv)


if __name__ == '__main__':
    cli()

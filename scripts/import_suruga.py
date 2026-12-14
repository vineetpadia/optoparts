"""Read reviewed Suruga Seiki stage SPEC tables from the local PDF layout cache."""
import re
import sys
from pathlib import Path

from optoparts.importers._catalog import make, run

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/suruga-seiki'
# PDF pages, not printed folios. Only tables listing finished model numbers.
PAGES = {
    101: {2: 'X'},
    103: {2: 'X', 8: 'XY', 12: 'Z', 16: 'XYZ'},
    105: {3: 'X', 5: 'XY', 7: 'Z', 13: 'X', 15: 'XY', 17: 'Z',
          21: 'X', 23: 'XY', 25: 'Z', 29: 'X'},
    106: {3: 'X', 7: 'X', 11: 'XY', 13: 'Z'},
    107: {1: 'Z', 5: 'Z'},
    108: dict.fromkeys((20, 24, 28, 32), 'gonio'),
    109: dict.fromkeys((12, 23, 35), 'rotary'),
    112: {13: 'X', 15: 'X', 17: 'XY', 19: 'XY', 21: 'Z', 23: 'Z',
          25: 'XYZ', 27: 'XYZ', 39: 'X', 41: 'X', 43: 'Z'},
    113: dict.fromkeys((7, 9, 11, 13), 'gonio'),
    203: {**dict.fromkeys((*range(3, 16, 2), 19), 'X'),
          **dict.fromkeys((21, 25, 27, 29, 31, 33, 35), 'XY')},
    204: {3: 'X', 5: 'X', 9: 'XY', 11: 'XY'},
    205: {1: 'Z'}, 206: {3: 'X'},
    207: dict.fromkeys((3, 7, 11, 13, 15, 17, 19, 21, 23, 25, 27, 31), 'gonio'),
    208: dict.fromkeys((3, 5, 7, 8), 'rotary'),
    209: {1: 'X'},
}
KINDS = {'X': 'linear-stage', 'XY': 'xy-stage', 'Z': 'vertical-stage',
         'XYZ': 'xyz-stage', 'gonio': 'goniometer', 'rotary': 'rotation-stage'}


def field(table, label):
    match = re.search(r'\b(?:' + label + r') +([^\n]+)', table)
    return match[1] if match else ''


def expand(values, count, spans=()):
    """Never interpolate missing cells. Only expand reviewed merged columns."""
    if len(values) == count:
        return values
    if values and len(set(values)) == 1:
        return values[:1] * count
    if len(values) == len(spans) and sum(spans) == count:
        return [v for v, n in zip(values, spans) for _ in range(n)]
    return []


def model_rows(table, book):
    # The covered and uncovered slide stages share one set of travel columns.
    labels = ('Uncovered', 'Covered') if book == 106 else ('Model', r'\(?Opposite hand\)?')
    count = len(field(table, labels[0]).split())
    for label in labels:
        row = field(table, label).split()
        if len(row) != count:
            continue
        if not row or not all(re.fullmatch(r'(?:[BK][A-Z]*\d[A-Z0-9]*(?:-[A-Z0-9]+)*|BDLX[RB]-\d+)', sku) for sku in row):
            continue
        yield row, 'Opposite' in label


def gonio_travel(text, models, page):
    # A two-axis cell may be printed as (Up)...(Down)... or Upper/Lower.
    cells = re.findall(r'(?:\(Up\) )?±([\d.]+)°(?:(?: \(Down\) |/)±([\d.]+)°)?', text)
    single = sum(s.startswith(('B54-', 'B56-', 'B58-', 'KGW')) for s in models)
    if page == 25 and models[0].startswith('B58-40'):
        cells = expand(cells, len(models), (1, 2, 1, 1))
    elif single and len(cells) == 2 and cells[1][1]:
        cells = expand(cells, len(models), (single, len(models) - single))
    else:
        cells = expand(cells, len(models))
    for i, (up, down) in enumerate(cells):
        if i < single and not down:
            yield dict(axis_count=1, travel_deg='±' + up)
        elif i >= single and down:
            yield dict(axis_count=2, upper_travel_deg='±' + up, lower_travel_deg='±' + down)
        else:
            return


def motion(table, book, page, axis, models, spans):
    count = len(models)
    travel = field(table, r'Travel (?:length|distance)(?! per)')
    if axis == 'gonio':
        heights = field(table, 'Heights of the center of rotation|Height of center rotation')
        centers = expand(re.findall(r'(\d+)(?:±([\d.]+))? *mm', heights), count)
        angles = list(gonio_travel(travel, models, page))
        stage = re.findall(r'(\d+)±([\d.]+)mm', field(table, 'Height of stage'))
        for attrs, (center, tol) in zip(angles, centers):
            if len(set(stage)) == 1:
                attrs['stage_height_mm'], attrs['stage_height_tolerance_mm'] = map(float, stage[0])
            attrs['rotation_center_height_mm'] = float(center)
            if tol:
                attrs['rotation_center_height_tolerance_mm'] = float(tol)
            yield attrs
    elif book == 208 and page in (5, 7, 8):
        if 'Coarse motion 360°' in table:
            for _ in range(count):
                attrs = {'coarse_travel_deg': 360}
                if page != 5 and 'Fine motion ±5°' in travel:
                    attrs['fine_travel_deg'] = '±5'
                yield attrs
    elif axis == 'rotary':
        for angle in expand(re.findall(r'(±?[\d.]+)°', travel), count):
            yield {'travel_deg': angle if angle.startswith('±') else float(angle)}
    else:
        if book == 204:
            spans = (2, 4) if page in (3, 9) else (4, 2)
        elif (book, page) == (107, 5):
            spans = (2, 1, 1)
        for mm in expand(re.findall(r'(±?[\d.]+) *mm', travel), count, spans):
            yield {'axes': axis, 'travel_mm': mm if mm.startswith('±') else float(mm)}


def rows(text, book, page):
    axis = PAGES.get(book, {}).get(page)
    if not axis or 'SPEC' not in text:
        return
    table = '\n'.join(' '.join(line.split()) for line in text.split('SPEC')[1].splitlines())
    table = table.replace('Height of center\nrotation', 'Height of center rotation')
    size = field(table, r'Stage (?:table |surface )?size(?:\(\*1\))?|Table size')
    if (book, page) == (109, 12):  # parenthesized sizes are the optional square top
        size = re.sub(r'\([^)]*\)', '', size)
    sizes = re.findall(r'(φ\d+|\d+×\d+) *mm', size)
    guide = re.search(r'Guide (Linear ball guide|(?:Wedge type )?Cross(?:ed)? roller guide|'
                      r'Slide guide|Dovetail|Deep groove ball bearing|Cross roller bearing|Fitting method)',
                      table, re.I)
    load = field(table, 'Load capacity')
    loads = re.findall(r'[【\[]([\d.]+) *N[】\]]', load)
    screws = re.findall(r'(\d+) of (M\d+) *[-ー－] *(\d+)', field(table, r'Provided screws?'))
    if book in (112, 113):
        accessories = ' '.join(text.partition('SPEC')[0].split())
        screws = re.findall(r'For Main Body (\d+) of (M\d+)[×-](\d+)', accessories)
    for models, opposite in model_rows(table, book):
        count = len(models)
        # Adjacent pairs share sizes in these tables (e.g. center/side feeds).
        spans = (2,) * (count // 2) if book in (101, 103, 106, 203, 204) else ()
        if (book == 105 and page in (3, 5, 7)) or (book, page) == (109, 12):
            spans = (2, 4)
        platforms = expand(sizes, count, spans)
        travels = list(motion(table, book, page, axis, models, spans))
        if len(travels) != count or len(platforms) != count:
            continue
        load_spans = spans
        if book == 207:
            single = sum(a['axis_count'] == 1 for a in travels)
            load_spans = (single, 1, 1) if page in (7, 11) else (single, count - single)
        elif (book, page) == (109, 12):
            # The -Z pair shares table diameter with the preceding pair,
            # but has its own load and hardware columns.
            load_spans = (4, 2)
        elif (book, page) == (107, 5):
            load_spans = (2, 2)
        capacities = expand(loads, count, load_spans)
        screw_spans = spans
        if (book, page) == (109, 12):
            screw_spans = (2, 2, 2)
        elif book == 203 and page in (19, 21, 25):
            screw_spans = (4, 4)
        elif book == 204 and page in (5, 11):
            screw_spans = (4, 2)
        elif book == 105 and page in (13, 15):
            screw_spans = (2, 1, 1)
        bolts = expand(screws, count, screw_spans)
        for i, (sku, platform, attrs) in enumerate(zip(models, platforms, travels)):
            # PA requires an additional cable code. Do not complete it, or
            # import other servo stems with separate cable requirements.
            if book == 105 and sku.endswith(('PA', 'QA')):
                continue
            attrs['operation'] = 'manual' if book >= 200 else 'motorless' if book >= 112 else 'motorized'
            if guide:
                attrs['guide'] = guide[1].lower()
            if opposite:
                attrs['mirror_configuration'] = True
            if book in (112, 113):
                attrs['motor_option'] = sku[-3:]
            if book == 106:
                attrs['covered'] = '-C' in sku
            if book in (107, 205) or (book, page) == (112, 43):
                attrs['horizontal_z'] = True
            if platform.startswith('φ'):
                attrs['table_diameter_mm'] = int(platform[1:])
            else:
                attrs['table_width_mm'], attrs['table_length_mm'] = map(int, platform.split('×'))
            if capacities:
                key = 'load_capacity_excited_n' if 'Excitation' in load else 'load_capacity_n'
                attrs[key] = float(capacities[i])
            if bolts:
                # Supplied hardware is not evidence of a tapped hole pattern.
                qty, thread, length = bolts[i]
                attrs['provided_screw_count'] = int(qty)
                attrs['provided_screw_thread'] = thread
                attrs['provided_screw_length_mm'] = int(length)
            yield sku, KINDS[axis], attrs


def parts(root=ROOT):
    seen = set()
    for path in sorted(root.glob('*.pdf.txt')):
        prefix = path.name.partition('_')[0]
        if not prefix.isdigit() or int(prefix) not in PAGES:
            continue
        for page, text in enumerate(path.read_text().split('\f'), 1):
            for sku, kind, attrs in rows(text, int(prefix), page):
                if sku in seen:
                    raise ValueError(f'Duplicate Suruga Seiki model {sku}')
                seen.add(sku)
                title = f"{sku} {attrs['operation']} {kind.replace('-', ' ')}"
                yield make(path.with_suffix(''), page, sku, 'optomechanics', kind, title, attributes=attrs)


if __name__ == '__main__':
    run('suruga-seiki', parts(), sys.argv[1:])

"""Extract printed lens tables from the cached Computar 2026 v2.3 catalog."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/computar'
NUM = r'\d+(?:\.\d+)?'
MODEL = r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+'


def column(lines, label, pattern, count):
    """Do not shift values across blank, merged or malformed cells."""
    row, = [s[len(label)+1:] for s in lines if s.startswith(label + ' ')]
    if not re.fullmatch(rf'(?:{pattern})(?: (?:{pattern})){{{count-1}}}', row):
        raise ValueError(f'expected {count} cells for {label}: {row}')
    return re.findall(pattern, row)


def detailed(lines, page):
    # Only the drawing captions are standalone model lists. On p.6 the
    # third caption is displaced vertically; preserve its printed order.
    captions, = [s for s in lines if re.fullmatch(rf'{MODEL}(?: {MODEL})+', s)]
    names = captions.split()
    if page == 6:
        extra, = [s for s in lines if re.fullmatch(r'DL\d+SC-MPY', s)]
        names.append(extra)
    n = len(names)
    if n < 2:
        raise ValueError(f'missing drawing captions on {page}')
    attrs = [{} for _ in names]

    def add(key, label, pattern, convert=float):
        for a, value in zip(attrs, column(lines, label, pattern, n), strict=True):
            a[key] = convert(value)

    add('mount', 'Mount', r'CS?-Mount', str)
    # The I2C and USB tables repeat the same VL-MPZ numbers with different weights.
    if page not in (18, 19):
        add('weight_g', 'Weight', rf'({NUM})g')
    if page in (4, 5, 12, 13):
        kind = 'telecentric'
        add('magnification', 'Optical Magnification', rf'({NUM})x')
        add('numerical_aperture', 'NA', NUM)
        distances = column(lines, 'Adjustable Working Distance', rf'({NUM})mm - ({NUM})mm', n)
        for a, (lo, hi) in zip(attrs, distances):
            a.update(working_distance_min_mm=float(lo), working_distance_max_mm=float(hi))
    else:
        iris = rf'F{NUM} *- *F?{NUM}C?'
        if page in (8, 9, 16, 17):
            iris = rf'(?:WIDE：{iris} TELE：{iris}|{iris})'
        add('iris_range', 'Operation Iris', iris, str)
        for a in attrs:
            a['f_number'] = float(re.search(rf'F({NUM})', a['iris_range'])[1])
        if page in (40, 41):
            kind = 'macro-zoom' if page == 40 else 'telecentric-macro'
            add('focus_range', 'Range Focus', rf'{NUM}mm(?: - (?:Inf\.|{NUM}mm))?', str)
        elif page in (8, 9, 16, 17, 38, 39):
            kind = 'varifocal'
            focal = column(lines, 'Focal Length', rf'({NUM})mm *- *({NUM})mm', n)
            for a, (lo, hi) in zip(attrs, focal):
                a.update(focal_length_min_mm=float(lo), focal_length_max_mm=float(hi))
        else:
            kind = 'fixed-focal'
            add('efl_mm', 'Focal Length', rf'({NUM})mm')
            add('back_focal_length_mm', 'Back Focal Length', rf'({NUM})mm(?: \(In Air\))?')
            if page != 33:  # qualified by a footnote
                add('minimum_focus_m', 'Range Focus', rf'({NUM})m *- *Inf\.?')
    for name, a in zip(names, attrs):
        yield name, kind, a


def telecentric(lines):
    # p.42 has a single-model table followed by a four-column one.
    for line in lines:
        m = re.fullmatch(rf'({MODEL}) Model \1 Mount C-mount', line)
        if m:
            head = lines[:lines.index(next(s for s in lines if s.startswith('Model ')))]
            mag, weight = column(head, 'Magnification', rf'({NUM})x Weight ({NUM})g', 1)[0]
            yield m[1], 'telecentric', dict(mount='C-Mount', magnification=float(mag),
                weight_g=float(weight), numerical_aperture=float(column(head, 'NA', NUM, 1)[0]),
                working_distance_mm=float(column(head, 'Working Distance', rf'({NUM})mm', 1)[0]))
    starts = [i for i, s in enumerate(lines) if s.startswith(('Model TEC-', 'Model (with coaxial type)'))]
    for i, start in enumerate(starts):
        block = lines[start:(starts + [len(lines)])[i+1]]
        variants = (' (with coaxial type)', ' (straight type)') if '(' in block[0] else ('',)
        for suffix in variants:
            n = 3 if suffix else 4
            for name, mag, wd, na, mount, weight in zip(
                    column(block, 'Model'+suffix, MODEL, n), column(block, 'Magnification', rf'({NUM})x', n),
                    column(block, 'Working Distance', rf'({NUM})mm', n), column(block, 'NA', NUM, n),
                    column(block, 'Mount', 'C-Mount', n), column(block, 'Weight'+suffix, rf'({NUM})g', n), strict=True):
                a = dict(magnification=float(mag), working_distance_mm=float(wd), numerical_aperture=float(na),
                         mount=mount, weight_g=float(weight))
                if suffix:
                    a['configuration'] = suffix.strip(' ()')
                yield name, 'telecentric', a


def boards(lines):
    starts = [i for i, s in enumerate(lines) if s.startswith('Model Name ')]
    for i, start in enumerate(starts):
        block = lines[start:(starts + [len(lines)])[i+1]]
        n = len(block[0].split()) - 2
        mount, = column(block, 'Mount', 'M12', 1)
        for name, fmt, focal, aperture in zip(column(block, 'Model Name', r'[EHL]\d{4}K[A-Z0-9]+', n),
                column(block, 'Format', r'[0-9./]+"', n), column(block, 'Focal Length', rf'({NUM})mm', n),
                column(block, 'Aperture', rf'F({NUM})', n), strict=True):
            yield name, 'board', dict(efl_mm=float(focal), sensor_format=fmt, mount=mount, f_number=float(aperture))


def rows(page, text):
    lines = [' '.join(l.split()).removeprefix('NEW ') for l in text.replace('‐', '-').splitlines() if l.strip()]
    if (4 <= page <= 41 and page not in (10, 11)) or 46 <= page <= 49:
        yield from detailed(lines, page)
    elif 42 <= page <= 45:
        yield from telecentric(lines)
    elif page == 50:
        yield from boards(lines)
    elif page in (52, 53):
        for line in lines:
            prefix = rf'({MODEL}) ([0-9./]+") '
            if page == 52:
                m = re.fullmatch(prefix + rf'({NUM})mm F({NUM}) ({NUM})m - Inf ([-+0-9.]+%\(y={NUM}\)) ({NUM})g', line)
                if m:
                    yield m[1], 'ruggedized', dict(sensor_format=m[2], efl_mm=float(m[3]), f_number=float(m[4]),
                        minimum_working_distance_m=float(m[5]), distortion=m[6], weight_g=float(m[7]))
            else:
                m = re.fullmatch(prefix + rf'CS ({NUM})mm - ({NUM})mm F({NUM}) - F\d+C (\S+) ({NUM})m .+ ({NUM})g', line)
                if m:
                    yield m[1], 'varifocal', dict(sensor_format=m[2], mount='CS', focal_length_min_mm=float(m[3]),
                        focal_length_max_mm=float(m[4]), f_number=float(m[5]), iris_type=m[6],
                        minimum_object_distance_m=float(m[7]), weight_g=float(m[8]))


def parts(root=ROOT):
    seen = set()
    for path in root.glob('computar_ProductCatalog2026_v2.3.pdf.txt'):
        for page, text in enumerate(path.read_text().split('\f'), 1):
            for sku, kind, attrs in rows(page, text):
                if sku in seen:
                    raise ValueError(f'duplicate model {sku}')
                seen.add(sku)
                focal = attrs.pop('efl_mm', None)
                title = f'Computar {sku} {kind} lens'
                if focal:
                    title += f', {focal:g} mm'
                yield make(path.with_suffix(''), page, sku, 'imaging-lens', kind, title,
                           efl_mm=focal, attributes=attrs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = list(parts())
    if not records:
        parser.error('no cached catalog')
    if not args.dry_run:
        for part in records:
            store.save(checked(part))
    print(len(records), Counter(p.component.subtype for p in records))

"""Literal Rainbow catalog rows; page numbers below are one-based PDF pages."""
from collections import Counter
from pathlib import Path
import re
import sys

from optoparts.importers._catalog import make, run

PDF = Path(__file__).resolve().parents[1] / '.cache/catalogs/rainbow/RainbowCatalog.pdf'
NUM = r'\d+(?:\.\d+)?'
GLASSES = {'C': 'BK7', 'UV': 'Fused Silica', 'CF': 'VUV CaF2', 'MF': 'VUV MgF2',
           'CFIR': 'IR CaF2', 'SF11': 'SF11'}
SHAPES = {'PX': 'plano-convex', 'PV': 'plano-concave', 'BX': 'bi-convex', 'BV': 'bi-concave'}


def lenses(page, row, heading):
    sku, *cells = row.split()
    if page == 38:
        if not re.fullmatch(rf'ADL-{NUM}-{NUM}(?: {NUM}){{5}} [A-Za-z0-9-]+', row):
            return
        d, efl, bfl, tc, te = map(float, cells[:5])
        if list(map(float, sku.split('-')[1:])) == [d, efl]:
            yield sku, 'catalog-lens', 'achromatic-doublet', dict(
                diameter_mm=d, efl_mm=efl, thickness_mm=tc, material=cells[-1],
                attributes={'BFL_mm': bfl, 'Te_mm': te})
        return

    if '-' not in sku:
        return
    rectangular = page >= 47
    prefix, *dims, suffix = sku.split('-')
    if suffix not in GLASSES or len(dims) != (3 if rectangular else 2):
        return
    # Reject inconsistent printed identifiers; never repair or generate a code.
    if dims != cells[1:1 + len(dims)] or not all(re.fullmatch(NUM, x) for x in dims):
        return
    glass = GLASSES[suffix]
    if page <= 36:
        if prefix not in SHAPES or glass not in heading or len(cells) != (8 if suffix == 'UV' else 7):
            return
        kind, shape = 'catalog-lens', SHAPES[prefix]
        geometry = dict(diameter_mm=float(cells[1]))
    else:
        if not re.fullmatch(r'CLP[XV]' if page <= 42 else r'C[SR]P[XV]', prefix):
            return
        if ' '.join(cells[len(dims)+2:]) != glass:
            return
        cells = cells[:len(dims)+2]
        kind = 'cylindrical-lens'
        shape = SHAPES[prefix[-2:]]
        if rectangular:
            geometry = dict(length_mm=float(cells[1]), width_mm=float(cells[2]))
        elif page >= 43:
            geometry = dict(length_mm=float(cells[1]), width_mm=float(cells[1]))
        else:
            geometry = dict(diameter_mm=float(cells[1]))
    if not all(re.fullmatch('-?' + NUM, x) for x in cells):
        return
    if (float(cells[0]) < 0) != shape.endswith('concave'):
        return
    # Nominal f is not labelled EFL. Omit wavelength-specific columns.
    yield sku, kind, shape, dict(**geometry, thickness_mm=float(cells[-1]), material=glass,
                                 attributes={'nominal_f_mm': float(cells[0]), 'R_mm': float(dims[-1])})


def mm(token):
    if token.endswith('mm'):
        return float(token[:-2])
    return round(float(token[:-1]) * 25.4, 6)


def blanks(page, row):
    size = rf'{NUM}(?:mm|")'
    if page >= 68:
        prefix, shape = ('MX', 'convex') if page <= 69 else ('MC', 'concave')
        match = re.fullmatch(rf'({prefix}-\d{{4}}-({NUM}))-C \1-UV ({size}) ({size}) ({NUM})m', row)
        if match and float(match[2]) == float(match[5]):
            for sku, glass in zip(row.split()[:2], ('BK7', 'Fused Silica')):
                yield sku, 'catalog-mirror', shape + '-spherical-blank', dict(
                    diameter_mm=mm(match[3]), thickness_mm=mm(match[4]), material=glass,
                    attributes={'radius_m': float(match[5])})
        return
    if page >= 66:
        prefix, subtype, middle = 'MP', 'plane-blank', r'λ/\d+ '
    elif page == 59:
        prefix, subtype, middle = 'IF', 'interferometer-flat', ''
    else:
        prefix, subtype = ('WI', 'plain') if page <= 55 else ('PW', 'parallel')
        middle = r'λ/\d+ (?:@ 10\.6um )?\d+-\d+ '
    match = re.fullmatch(rf'({prefix}-\d{{4}}-[A-Z]+) ({size}) ({size}) {middle}([A-Za-z0-9 ]+)', row)
    if match:
        yield match[1], 'catalog-mirror' if page >= 66 else 'window', subtype, dict(
            diameter_mm=mm(match[2]), thickness_mm=mm(match[3]), material=match[4])


def filters(page, row):
    cells = row.split()
    if page <= 139:
        if len(cells) != 6 or not all(re.fullmatch(NUM, x) for x in cells[3:]):
            return
        cwl, width, peak = map(float, cells[3:])
        for sku, code, diameter in zip(cells[:3], ('050', '100', '200'), (12.7, 25.4, 50.8)):
            m = re.fullmatch(rf'BF-{code}-({NUM})-(\d+)', sku)
            if m and float(m[1]) == cwl and float(m[2]) == width:
                yield sku, 'filter', 'bandpass', dict(diameter_mm=diameter, center_wavelength_nm=cwl,
                    bandwidth_nm=width, attributes={'min_Tpeak_%': peak})
        return
    if len(cells) != (5 if page <= 141 else 4):
        return
    value = cells[0]
    if page <= 143:
        if not re.fullmatch(NUM, value):
            return
        prefix, subtype = {140: ('RND', 'ND-reflective'), 141: ('AND', 'ND-absorptive'),
                           142: ('LPF', 'longpass'), 143: ('SPF', 'shortpass')}[page]
        spec = {'optical_density' if page <= 141 else 'cut_wavelength_nm': float(value)}
        stem = prefix + '-' + value
    else:
        if not re.fullmatch(r'(BG|WG|CG|OG|RG)-\d+', value):
            return
        stem = re.sub(r'-(\d)$', r'-0\1', value)
        subtype = 'color-glass-bandpass' if page == 144 else 'color-glass-longpass'
        spec = dict(material=value)
    for sku, suffix, geometry in zip(cells[-3:], ('1.00-R', '2.00-R', '2.00-S'),
            (dict(diameter_mm=25.4), dict(diameter_mm=50.8), dict(width_mm=50.8, height_mm=50.8))):
        if sku == stem + '-' + suffix:
            yield sku, 'filter', subtype, dict(**geometry, **spec)


def parts(pdf=PDF):
    text = pdf.with_suffix('.pdf.txt').read_text()
    counts = Counter(text.split())  # exclude even duplicates outside accepted rows
    for page, block in enumerate(text.split('\f'), 1):
        if 'Part Number' not in block:
            continue
        for line in block.splitlines():
            row = ' '.join(line.split())
            if not row:
                continue
            if 15 <= page <= 36 or 38 <= page <= 50:
                records = lenses(page, row, block[:350])
            elif 52 <= page <= 59 or 66 <= page <= 73:
                records = blanks(page, row)
            elif 137 <= page <= 144 or page == 147:
                records = filters(page, row)
            else:
                continue
            for sku, category, subtype, spec in records:
                if counts[sku] == 1:
                    title = f'Rainbow Research Optics {subtype} {category.removeprefix("catalog-")} {sku}'
                    yield make(pdf, page, sku, category, subtype, title, **spec)


if __name__ == '__main__':
    run('rainbow', parts(), sys.argv[1:])

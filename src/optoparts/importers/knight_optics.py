"""Specification-only optics from Knight's 2022/2023 stock tables."""
import re

from .. import store
from ._catalog import make, run
from .knight_catalog import PDF, SIZE, size

ROW = re.compile(r'\b([LM][A-Z]{2}\d+(?:-A[UV]\d)?)\*? ([^£]*?) £')
KINDS = {15: 'achromatic-doublet', 16: 'aspheric', 17: 'ball', 18: 'biconvex',
         19: 'concave', 20: 'cylindrical', 21: 'fresnel', 22: 'plano-convex',
         23: 'plano-convex', 24: 'plastic', 25: 'condenser', 26: 'rod',
         46: 'general-purpose', 47: 'general-purpose', 48: 'general-purpose',
         49: 'front-surface-1λ', 50: 'front-surface-λ/4', 51: 'front-surface-λ/10',
         52: 'concave', 53: 'elliptical'}
BK7 = 'N-BK7 or equivalent'


def mirror(page, row):
    if page == 52:
        fl, d, radius = map(float, row.split())
        return dict(efl_mm=fl, diameter_mm=d, attributes={'radius_mm': radius})
    m = re.fullmatch(rf'(\d+)-(\d+|FAR IR) (.+?\)) {SIZE}', row)
    if not m:
        return
    lo, hi, coating, dimensions = m.groups()
    attrs = {'coating': coating}
    spec = size(dimensions)
    if page == 53:
        attrs.update(minor_axis_mm=spec.pop('width_mm'), major_axis_mm=spec.pop('length_mm'))
    if hi == 'FAR IR':
        attrs['wavelength_range_nm'] = f'{lo}-{hi}'
    else:
        spec['wavelength_range_nm'] = (float(lo), float(hi))
    return dict(**spec, attributes=attrs)


def lens(page, sku, row):
    fields = row.split()
    attrs = {}
    spec = dict(attributes=attrs)
    if '-' in sku:
        attrs['coating'] = sku.split('-')[1]
    if page == 20:
        attrs['form'] = fields.pop(0)
    fl = float(fields.pop(0))
    # The concave table prints unsigned focal length magnitudes.
    spec['efl_mm'] = -abs(fl) if page == 19 else fl
    if page == 21:
        aperture, overall, facet, t = row.split(' ', 1)[1].rsplit(' ', 3)
        w, length = map(float, overall.split('x'))
        spec.update(width_mm=w, length_mm=length, thickness_mm=float(t), material='PMMA')
        attrs['facet_width_mm'] = float(facet)
        if 'dia' in aperture:
            spec['clear_aperture_mm'] = float(aperture.split()[0])
        else:
            attrs['clear_aperture_mm'] = aperture
            attrs['form'] = 'cylindrical'
        attrs['grade'] = 'precision' if sku.startswith('LFQ') else 'standard'
        return spec
    if page == 16 and sku.startswith('LAQ'):
        bfl, d, ca, ct, na, material = fields
        spec.update(diameter_mm=float(d), clear_aperture_mm=float(ca),
                    thickness_mm=float(ct), material=material)
        attrs.update(bfl_mm=float(bfl), NA=float(na), coating='AR')
        return spec
    d = float(fields.pop(0))
    spec['diameter_mm'] = d
    if page == 15:
        bfl, ca, ct, et = map(float, fields)
        spec.update(clear_aperture_mm=ca, thickness_mm=ct)
        attrs.update(bfl_mm=bfl, edge_thickness_mm=et)
    elif page == 16:
        spec['thickness_mm'] = float(fields.pop(0))
        attrs.update(grade=fields.pop(), coating='Uncoated')
        n = 2 if fields[0] == 'Spherical' else 1
        attrs['form'] = ' '.join(fields[:n])
        spec['material'] = ' '.join(fields[n:])
    elif page in (17, 19, 22):
        if page == 17:
            attrs['bfl_mm'] = float(fields.pop(0))
        spec['material'] = ' '.join(fields)
    elif page in (18, 23):
        spec['material'] = BK7 if sku.startswith('LBV') else 'UV fused silica'
    elif page == 20:
        spec['material'] = BK7 if sku.startswith('LCC') else 'UV fused silica'
        if fields:
            spec.update(width_mm=spec.pop('diameter_mm'), length_mm=float(fields[0]))
    elif page == 24:
        ca, bfl, form = fields
        spec['material'] = 'PMMA'
        if ca != '-':
            spec['clear_aperture_mm'] = float(ca)
        attrs['form'] = form
        if bfl != '-':
            attrs['bfl_mm'] = float(bfl)
    elif page == 25:
        ct, form, *coating, grade = fields
        spec['thickness_mm'] = float(ct)
        attrs.update(form=form, grade=grade)
        if coating:
            attrs['coating'] = ' '.join(coating)
        elif sku == 'LSQ200100':  # wrapped above and below the row
            attrs['coating'] = 'AR coated 400-700nm'
    elif page == 26:
        length, spread, mounting = fields
        spec.update(length_mm=float(length), material='LEGB (Borosilicate) or equivalent')
        attrs.update(spread_angle_deg=float(spread), mounting=mounting)
    return spec


def lines(page, text):
    yield from text.splitlines()
    # A handful of short blocks were extracted column-first, including prices.
    block = ' '.join(text.split())
    layouts = {16: ('LAF2516 LAF1625 LAF2018', 3, 9),
               20: ('LCC2550 LCC4025', 2, 7),
               24: ('LAP1311 LPP0812', 2, 8),
               48: ('MGS6507 MGS6502', 2, 8)}
    if page in layouts:
        start, n, columns = layouts[page]
        if start not in block:
            return
        cells = block[block.index(start):].replace('Silver (96% vis/NIR)', 'Silver_(96%_vis/NIR)').split()
        if page == 20:  # second cylinder has only D, not W and L
            cells.insert(9, '')
        cells = cells[:n * columns]
        if len(cells) == n * columns and all(x.startswith('$') for x in cells[-n:]):
            for i in range(n):
                yield ' '.join(cells[i::n]).replace('_', ' ')
    elif page == 25:
        if m := re.search(r'(LSQ8575 [\d. ]+Planoconvex AR coated) (Toughened £\S+ \$\S+) € \S+ L 400-700nm', block):
            yield f'{m[1]} 400-700nm {m[2]}'


def parts(pdf=PDF):
    records = {}
    for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
        if page not in KINDS:
            continue
        optic = 'mirror' if page >= 46 else 'lens'
        category = {16: 'asphere', 20: 'cylindrical-lens'}.get(page, f'catalog-{optic}')
        kind = KINDS[page]
        for line in lines(page, text):
            line = ' '.join(line.split())
            for match in ROW.finditer(line):
                sku, row = match.groups()
                spec = mirror(page, row) if optic == 'mirror' else lens(page, sku, row)
                if not spec:
                    continue
                item = make(pdf, page, sku, category, kind, f'{kind} {optic} ({sku})', **spec)
                price = re.match(r'[\d,]+\.\d{2} \$([\d,]+\.\d{2})', line[match.end():])
                if price:
                    item.checks['historical_price'] = dict(currency='USD', edition='2022/2023',
                        unit_price=float(price[1].replace(',', '')))
                key = item.id.casefold()
                # Repeated MGI rows under different flatness grades are ambiguous.
                if records.setdefault(key, item) != item:
                    records[key] = None
    existing = {p.stem.casefold(): p for p in (store.PARTS_DIR / pdf.parent.name).glob('*.json')}
    for item in filter(None, records.values()):
        path = existing.get(item.part_number.casefold())
        if path is None or path == store._path(item):  # exact paths protected by _catalog.checked
            yield item


def cli(argv=None):
    run('knight_optics', parts(), argv)


if __name__ == '__main__':
    cli()

"""Read literal legacy OptoSigma clearance rows, never offers. Run with --write to append."""
import argparse
from collections import Counter, defaultdict
import json
import math
import re

from optoparts import store
from optoparts.importers._catalog import make
from optoparts.importers.optosigma_catalog import ROOT


# PDF pages (not printed folios). Only identifiers following a price cell count.
SKU = re.compile(r'\$\s*[\d,]+\.\d\d\s+(0\d{2}-\d{4}(?:-A55)?)(?![\w-])')
SHAPES = {**dict.fromkeys([4, 5, 6, 7, 8, 21, 22, 23, 24], 'plano-convex'),
          **dict.fromkeys([9, 10, 11, 12, 13, 25, 26, 27, 28], 'biconvex'),
          **dict.fromkeys([15, 16, 30, 31], 'plano-concave'),
          **dict.fromkeys([18, 19, 33, 34], 'biconcave')}


def lens(page, cells, sku):
    category = 'catalog-lens'
    if page in SHAPES or 36 <= page <= 49:
        bk7 = page < 20 or 36 <= page <= 42
        if page in SHAPES:
            shape = SHAPES[page]
            # Centration, optionally followed by scratch-dig, ends the dimensions.
            end = next(i for i, c in enumerate(cells) if c.startswith(('≤', '<')))
            d, f, thick, thin, back, radius = map(float, cells[end-6:end])
            size = dict(diameter_mm=d)
        else:
            category = 'cylindrical-lens'
            shape = 'plano-concave' if page in (41, 42, 48, 49) else 'plano-convex'
            f, w, h, thick, thin, back, radius = map(float, ' '.join(cells[-8:]).replace(' x ', ' ').split())
            size = dict(width_mm=w, height_mm=h)
        if (f > 0) != shape.endswith('convex') or thick < thin or thin <= 0 or f * back <= 0:
            return None
        # Reject inconsistent rows, never patch printed numbers with estimates.
        center, edge = (thick, thin) if f > 0 else (thin, thick)
        n = 1.519 if bk7 else 1.46
        bi = shape.startswith('bi')
        aperture = size.get('diameter_mm') or size['width_mm']
        if radius < aperture / 2:
            return None
        sag = (1 + bi) * (radius - math.sqrt(radius**2 - (aperture / 2)**2))
        power = math.copysign((n - 1) / radius, f)
        predicted_f = 1 / (power * (2 - center * power / n) if bi else power)
        predicted_back = f * (1 - center * power / n) if bi else f - center / n
        if (abs(sag - (thick - thin)) > .25 or abs(predicted_back - back) > .2
                or not math.isclose(f, predicted_f, rel_tol=.01)):
            return None
        coated = sku.endswith('-A55')
        return category, shape, dict(**size, material='BK7' if bk7 else 'Fused silica',
            thickness_mm=center, efl_mm=f, wavelength_range_nm=(425, 675) if coated else None,
            attributes={'edge_thickness_mm': edge, 'bfl_mm': back, 'radius_mm': radius,
                        'coating': 'A55' if coated else 'uncoated'})
    if page in (51, 52, 53):
        d, f, tc, te, r1, r2, ff, fb = map(float, cells[-9:-1])
        if not (tc > te > 0 and f > fb > 0 and r1 > 0 > r2):
            return None
        return category, 'achromatic-doublet', dict(diameter_mm=d, efl_mm=f, thickness_mm=tc,
            attributes={'edge_thickness_mm': te, 'r1_mm': r1, 'r2_mm': r2, 'ffl_mm': ff, 'bfl_mm': fb})
    if page == 55:
        power, na, ca, wd = cells[-4:]
        return 'objective', 'microscope', dict(clear_aperture_mm=float(ca), attributes={
            'magnification': int(power.rstrip('x')), 'NA': float(na), 'working_distance_mm': float(wd)})
    if page == 57:
        nm, na, _, d, length, pitch, index, constant = map(float, cells[-8:])
        shape = 'grin-convex' if sku.startswith('024-1') else 'grin-plano'
        return category, shape, dict(diameter_mm=d, length_mm=length, center_wavelength_nm=nm,
            attributes={'NA': na, 'pitch': pitch, 'axial_index': index, 'index_constant_per_mm': constant})
    if page == 58:
        d, length, field, power = map(float, cells[-4:])
        return category, 'grin-imaging', dict(diameter_mm=d, length_mm=length,
            attributes={'field_of_view_deg': field, 'magnification': power})
    if page == 59:
        d, length, pitch = map(float, cells[-3:])
        return category, 'grin-relay', dict(diameter_mm=d, length_mm=length, attributes={'pitch': pitch})


def mirror(page, cells, sku):
    category = 'catalog-mirror'
    if page in (6, 7, 8, 9, 11, 12, 13):
        shape = {6: 'laser-line', 7: 'laser-line', 8: 'wide-angle', 9: 'high-power',
                 11: 'broadband', 12: 'broadband', 13: 'ultra-broadband'}[page]
        attrs = {}
        if page == 8:
            attrs['AOI_deg'] = cells.pop()
        reflectance = cells.pop()
        if cells[-1] == 'Ave':
            reflectance = cells.pop() + ' ' + reflectance
        attrs['reflectance_%'] = reflectance
        if page >= 8:
            rear = cells.pop()
            if rear in ('Ground', 'Polished'):  # three ambiguous 'Gound' cells omitted
                attrs['rear_surface'] = rear
        band, d, t = cells[-3:]
        wave = (dict(wavelength_range_nm=tuple(map(float, band.split('-')))) if '-' in band
                else dict(center_wavelength_nm=float(band)))
        return category, shape, dict(diameter_mm=float(d), thickness_mm=float(t), attributes=attrs, **wave)
    if page == 15:
        coating = re.search(r'(?:UV Enhanced Aluminum|Enhanced Aluminum|Enhanced Silver|Protected Gold)',
                            ' '.join(cells))[0]
        reflectance, band, _, d, t = cells[-5:]
        attrs = {'coating': coating, 'reflectance_%': reflectance}
        if band.endswith('IR'):
            attrs['wavelength_range_nm'] = band
            wave = None
        else:
            wave = tuple(map(float, band.split('-')))
        return category, 'metallic-flat', dict(diameter_mm=float(d), thickness_mm=float(t),
            attributes=attrs, wavelength_range_nm=wave)
    if page in (17, 19):
        if cells[-2:] == ['Fused', 'Silica']:
            cells[-2:] = ['Fused silica']
        if page == 17:
            flatness, _, d, t, material = cells[-5:]
            size = dict(diameter_mm=float(d))
        else:
            flatness, _, _, _, w, _, h, t, material = cells[-9:]
            size = dict(width_mm=float(w), height_mm=float(h))
        return category, 'metallized-flat', dict(**size, thickness_mm=float(t), material=material,
            attributes={'surface_flatness': flatness})
    if page == 20:
        size = (dict(diameter_mm=float(cells[-2])) if 'Round' in cells else
                dict(width_mm=float(cells[-4]), height_mm=float(cells[-2])))
        return category, 'uv-hot', dict(**size, thickness_mm=float(cells[-1]))
    if page == 22:
        r, d, edge, tc = map(float, cells[-4:])
        return category, 'concave', dict(diameter_mm=d, thickness_mm=tc,
            attributes={'roc_mm': r, 'edge_thickness_mm': edge})


def candidates(root=ROOT):
    for name, parse in [('Lenses', lens), ('Mirrors', mirror)]:
        pdf = root / f'Clearance-{name}.pdf'
        for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
            for line in text.splitlines():
                cells = line.partition('$')[0].split()
                for sku in SKU.findall(line):
                    spec = parse(page, cells.copy(), sku)
                    if spec:
                        category, shape, fields = spec
                        title = f'{shape} {category.removeprefix("catalog-")} {sku}'
                        yield make(pdf, page, sku, category, shape, title, **fields)


def signature(record):
    """Conservative cross-series alias guard: ignore coatings for lenses and rounding of EFL."""
    spec = record.get('component') or record.get('lens') or record.get('mirror')
    if not spec:
        return None
    shape = spec.get('subtype') or spec.get('lens_type') or spec.get('shape')
    size = spec.get('diameter_mm') or tuple(sorted([spec.get('width_mm') or 0, spec.get('height_mm') or 0]))
    attrs = spec.get('attributes', {})
    if record['category'] == 'objective' and shape == 'microscope':
        return (shape, attrs['NA']), attrs['magnification']
    if 'mirror' in record['category']:
        if shape == 'concave':
            return (size, 'concave'), abs(spec.get('roc_mm') or attrs['roc_mm'])
        coating = record.get('coating') or {}
        bands = coating.get('bands') or []
        wave = spec.get('wavelength_range_nm') or [spec.get('center_wavelength_nm')]*2
        if bands:
            wave = [bands[0]['min_nm'], bands[0]['max_nm']]
        if shape in ('metallized-flat', 'metallic-flat', 'aluminum-flat', 'gold-flat') or coating.get('kind') not in (None, 'dielectric'):
            return (size, 'metal'), 0
        return (size, 'mirror', tuple(round(x or 0) for x in wave)), 0
    if spec.get('efl_mm'):
        material = spec.get('material') or (spec.get('materials') or [''])[0]
        glass = 'silica' if 'silica' in material.lower() else 'other'
        return (size, shape.replace('bi-', 'bi'), glass), spec['efl_mm']


def new_parts(records, existing):
    known = set()
    values = defaultdict(set)
    for record in existing:
        known.add(record['part_number'].casefold())
        sig = signature(record)
        if sig:
            values[sig[0]].add(sig[1])
    records = list(records)
    counts = Counter(p.part_number for p in records)
    for part in records:
        if part.part_number.casefold() in known or counts[part.part_number] != 1:
            continue
        sig = signature(part.model_dump())
        if sig and any(math.isclose(sig[1], x, rel_tol=.015) for x in values[sig[0]]):
            continue
        yield part


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    existing = (json.loads(f.read_text()) for f in (store.PARTS_DIR / 'optosigma').glob('*.json'))
    parts = list(new_parts(candidates(), existing))
    print(len(parts), Counter(p.component.subtype for p in parts))
    if args.write:
        for part in parts:
            with store._path(part).open('x') as dest:
                dest.write(part.model_dump_json(indent=2) + '\n')


if __name__ == '__main__':
    main()

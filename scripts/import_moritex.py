"""Read printed product rows in the cached Moritex machine vision lens catalog."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/moritex'
N = r'\d+(?:\.\d+)?'
SPAN = rf'{N}(?: *[~-] *{N})?'


def focal(page, line):
    m = re.match(rf'(ML-[A-Z]*\d[A-Z0-9]*(?:-[A-Z0-9]+)*) ({N}) (.+)', line)
    dims = re.search(rf'[φΦФ]({N}) x ({N})', line)
    if not m or not dims:
        return
    sku, length, rest = m.groups()
    # Printed focal length disagrees with the model on this row.
    if sku == 'ML-MC5020XR-18C':
        return
    kind = 'fixed-focal' if page <= 7 else 'macro' if page <= 11 else 'line-scan'
    a = dict(efl_mm=float(length), diameter_mm=float(dims[1]), length_mm=float(dims[2]))
    # Do not propagate merged cells between rows.
    iris = re.match(rf'f/({N})-f/({N}) ', rest)
    if iris:
        a.update(f_number=float(iris[1]), f_number_max=float(iris[2]))
    mag = re.search(rf'({N})x ({N})° x ({N})°', rest)
    if mag:
        a.update(closest_magnification=float(mag[1]), horizontal_angle_deg=float(mag[2]),
                 vertical_angle_deg=float(mag[3]))
        wd = re.search(rf'\b({N}) {N}x {N}°', rest)
        if wd:
            a['minimum_working_distance_mm'] = float(wd[1])
    ranges = re.search(rf'({N}) ~ ({N}) ({N}) ~ ({N})x', rest)
    if ranges:
        lo, hi = sorted(map(float, ranges.group(1, 2)))
        small, large = sorted(map(float, ranges.group(3, 4)))
        a.update(working_distance_min_mm=lo, working_distance_max_mm=hi,
                 magnification_min=small, magnification_max=large)
    yield sku, kind, a


def telecentric(line):
    m = re.match(rf'((?:MML{N}|SOD)(?:-[A-Z0-9]+)+) ({N})x ({N}) ({N}) '
                 rf'({SPAN}) ({SPAN}) ({SPAN}) ({SPAN}) ', line)
    # Rows with missing or merged interior cells: keep only the intact prefix.
    if not m:
        partial = re.match(rf'(MML{N}-HR[A-Z0-9-]+) ({N})x ({N}) .+ ≤? ?-?{N} {N} {N} ', line)
        if partial and partial[1] in {'MML035-HR255VI-18C', 'MML1-HR110DVI-16C',
                'MML1.5-HR110DVI-16C', 'MML2-HR110DVI-16C', 'MML04-HR300VI', 'MML4-HR65D'}:
            yield partial[1], 'telecentric', dict(magnification=float(partial[2]), working_distance_mm=float(partial[3]))
        return
    # Two conflicting entries for this exact ID on p.21. Never guess a variant.
    if m[1] == 'MML014-HR110D-5M':
        return
    a = dict(magnification=float(m[2]), working_distance_mm=float(m[3]), max_sensor_size_mm=float(m[4]))
    for key, unit, cell in zip(('depth_of_field', 'resolution', 'numerical_aperture', 'effective_f_number'),
                               ('_mm', '_um', '', ''), m.group(5, 6, 7, 8), strict=True):
        values = list(map(float, re.findall(N, cell)))
        if len(values) == 1:
            a[key + unit] = values[0]
        else:
            a[key + '_min' + unit], a[key + '_max' + unit] = sorted(values)
    flags = re.search(r' (YES|NO) (YES|NO)$', line)
    if flags:
        a.update(coaxial_illumination=flags[1] == 'YES', variable_iris=flags[2] == 'YES')
    band = re.search(r' (\d{3})~(\d{4}) [\d.]+ (C|F|M58)$', line)
    if band:
        a.update(wavelength_range_nm=(float(band[1]), float(band[2])), mount=band[3])
    yield m[1], 'telecentric', a


def rows(page, text):
    for raw in text.splitlines():
        line = ' '.join(raw.split())
        if 3 <= page <= 13:
            yield from focal(page, line)
        elif page == 15:
            m = re.match(rf'(SOD-\d+(?:-[A-Z0-9]+)+) ({N}) φ({N}) ({N}) ≤ -?{N}% (C|M\d+ x {N}) ', line)
            if m:
                yield m[1], 'tube-lens', dict(efl_mm=float(m[2]), max_sensor_size_mm=float(m[3]),
                                             effective_f_number=float(m[4]), mount=m[5])
        elif page == 16:
            m = re.match(rf'(MOL\d+-\d+HR-38MA) ({N}) ({N}) ({N}) ({N}) ({N}) ({N}) (W26) ', line)
            if m:
                yield m[1], 'objective', dict(efl_mm=float(m[2]), numerical_aperture=float(m[3]),
                    working_distance_mm=float(m[4]), parfocal_length_mm=float(m[5]),
                    resolution_um=float(m[6]), field_number=float(m[7]), mount=m[8])
        elif 17 <= page <= 28:
            yield from telecentric(line)
            m = re.match(rf'(MTL-\d+[A-Z]\d*-\d+) ({N}) mm ({N})x ({N}) ({N}) ({N}) -?{N} {N} ([A-Z]\d*) ({N}) ', line)
            if m:
                yield m[1], 'bi-telecentric', dict(field_of_view_mm=float(m[2]), magnification=float(m[3]),
                    working_distance_mm=float(m[4]), effective_f_number=float(m[5]), resolution_um=float(m[6]),
                    mount=m[7], depth_of_field_mm=float(m[8]))


def parts(root=ROOT):
    seen = set()
    for path in root.glob('Catalog_Lens_EN.pdf.txt'):
        for page, text in enumerate(path.read_text().split('\f'), 1):
            for sku, kind, attrs in rows(page, text):
                if sku in seen:
                    raise ValueError(f'duplicate model {sku}')
                seen.add(sku)
                title = f'Moritex {sku} {kind}' + ('' if kind in ('objective', 'tube-lens') else ' lens')
                yield make(path.with_suffix(''), page, sku, 'imaging-lens', kind, title,
                           efl_mm=attrs.pop('efl_mm', None), wavelength_range_nm=attrs.pop('wavelength_range_nm', None),
                           diameter_mm=attrs.pop('diameter_mm', None), length_mm=attrs.pop('length_mm', None),
                           attributes=attrs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = list(parts())
    if not records:
        parser.error('no cached catalog records')
    if not args.dry_run:
        for part in records:
            store.save(checked(part))
    print(len(records), Counter(p.component.subtype for p in records))

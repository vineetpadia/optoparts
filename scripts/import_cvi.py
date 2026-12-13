"""CVI 2017: explicit table rows only, never expand coating or size menus."""
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

PDF = Path(__file__).resolve().parents[1] / '.cache/catalogs/cvi/CVI_Catalog_2017.pdf'
MATERIAL = {'UV': 'Fused silica', 'C': 'N-BK7', 'SF11': 'N-SF11', 'CFUV': 'CaF2'}
SHAPE = {'PLCX': 'plano-convex', 'LUP': 'plano-convex', 'LPX': 'plano-convex',
         'PLCC': 'plano-concave', 'LUK': 'plano-concave', 'LPK': 'plano-concave',
         'BICX': 'bi-convex', 'LDX': 'bi-convex', 'BICC': 'bi-concave',
         'BFPL': 'positive-bestform', 'LAO': 'cemented-achromat', 'LAI': 'diode-laser-doublet'}
CYL = {'RCX', 'RCC', 'SCX', 'SCC', 'CLCX', 'CLCC'}
NUM = r'\d+(?:\.\d+)?'


def lens(page, line):
    m = re.search(r'\b([A-Z]+)-(\d+\.\d+)-(\d+\.\d+)(?:-\d+\.\d+)?(?:-CFUV|-UV|-C|-SF11|-1550|-HE-780-850)?(?= |$)', line)
    if not m:
        return
    sku, series = m[0], m[1]
    if series not in SHAPE and series not in CYL:
        return
    material = MATERIAL.get(sku.split('-')[-1])
    if not material and series not in ('LAO', 'LAI'):
        return
    row = line[:m.start()].strip(' *').replace('–', '-').replace('−', '-')
    if page == 43:
        row = re.sub(r'(-\d+\.\d+)\. ', r'\1 ', row)
    if series == 'LAI':
        row = row.rsplit(' ', 1)[0]
    if not re.fullmatch(fr'-?{NUM}(?: -?{NUM})+', row):
        return
    values = list(map(float, row.split()))
    count = {40: 10, 41: 10, 46: 10, 49: 10, 51: 8, 57: 6, 63: 8, 68: 8, 77: 6, 79: 8}
    if len(values) != count.get(page, 11 if page <= 50 else 7):
        return
    f, d = values[:2]
    first, second = map(float, m.group(2, 3))
    if series in ('LAO', 'LAI'):
        if (f, d) != (first, second):
            return
    elif d != first:
        return
    spec = dict(efl_mm=f, material=material)
    if series in CYL:
        shape = 'plano-convex' if series.endswith('X') else 'plano-concave'
        if series.startswith('R'):
            if values[2] != second:
                return
            spec.update(width_mm=d, height_mm=second)
        elif series.startswith('S'):
            spec.update(width_mm=d, height_mm=d)
        else:
            spec.update(diameter_mm=d)
        radius, tc, te, _, fb = values[-5:]
        spec.update(thickness_mm=tc, attributes={'radius_mm': radius, 'edge_thickness_mm': te, 'BFL_mm': fb})
        category = 'cylindrical-lens'
    else:
        category, shape = 'catalog-lens', SHAPE[series]
        spec.update(diameter_mm=d)
        if series == 'LAO':
            spec.update(thickness_mm=values[3], wavelength_range_nm=(400, 700), attributes={'BFL_mm': values[-1]})
        elif series == 'LAI':
            spec.update(thickness_mm=values[5], attributes={'efl_at_1550nm_mm': values[2]})
        elif series == 'BFPL':
            spec.update(attributes={'edge_thickness_mm': values[-1]})
        else:
            attrs = {'BFL_mm': values[3]}
            if page in (41, 46, 49, 57):  # te only, not center thickness
                attrs['edge_thickness_mm'] = values[4]
            else:
                spec.update(thickness_mm=values[4])
            spec.update(attributes=attrs)
    if (f < 0) == ('concave' in shape) and f != 0:
        yield sku, category, shape, spec


def disk(d, t):
    return dict(diameter_mm=float(d), thickness_mm=float(t))


def rows(page, line):
    if page == 60:
        if m := re.search(fr'({NUM}) ({NUM}) {NUM} (CX|P) ({NUM}) ({NUM}) (LAG-\2-\1-C)\b', line):
            yield m[6], 'asphere', 'glass-condenser', dict(efl_mm=float(m[1]), diameter_mm=float(m[2]),
                thickness_mm=float(m[4]), attributes={'BFL_mm': float(m[5]), 'non_aspheric_side': m[3]})
    elif 34 <= page <= 79:
        yield from lens(page, line)
    elif page == 11:
        if m := re.search(r'25\.4 6\.35 (Y([1-4])S-1025-(0|45))\b', line):
            wave = [1064, 532, 355, 266][int(m[2])-1]
            yield m[1], 'catalog-mirror', 'nd-yag', dict(**disk(25.4, 6.35), center_wavelength_nm=wave,
                                                          attributes={'AOI_deg': int(m[3])})
    elif page in (12, 13):
        if m := re.search(fr'(\d+(?:/532)?) (0|45)°? ({NUM}) ({NUM}) ((?:FLM-\d+|HM)-\d{{4}}-\2)\b', line):
            w, angle, d, t, sku = m.groups()
            spec = disk(d, t)
            attrs = {'AOI_deg': int(angle)}
            if page == 12 and sku.startswith('FLM-' + w + '-'):
                spec.update(center_wavelength_nm=int(w))
            elif page == 13 and w == '1064/532':
                attrs['wavelengths_nm'] = w
            else:
                return
            yield sku, 'catalog-mirror', 'fiber-laser' if page == 12 else 'dual-wavelength', dict(**spec, attributes=attrs)
    elif page == 26:
        if m := re.search(fr'({NUM}) ({NUM}) ({NUM}) (SMCC-\d{{4}}-{NUM}-(UV|C))\b', line):
            yield m[4], 'catalog-mirror', 'concave-spherical-blank', dict(**disk(m[1], m[2]), material=MATERIAL[m[5]],
                                                                        attributes={'radius_m': float(m[3])})
    elif page in (27, 92, 94, 95):
        if m := re.search(fr'({NUM}) ({NUM}) (?:(< λ/\d+|\d°) )?((PM|PW1|IF|LW-\d)-\d{{4}}M?-(UV|C))\b', line):
            d, t, grade, sku, family, mat = m.groups()
            shape = {27: 'plane-round-blank', 92: 'plane-parallel', 94: 'interferometer-flat', 95: 'wedged'}[page]
            attrs = {{27: 'surface_figure', 92: 'wavefront_error', 95: 'wedge'}[page]: grade} if grade else {}
            yield sku, 'catalog-mirror' if family == 'PM' else 'window', shape, dict(**disk(d, t), material=MATERIAL[mat], attributes=attrs)
    elif page in (100, 101):
        if m := re.search(fr'(\d+) (\d+) ±({NUM}) (UNP|P|S) ({NUM}) ({NUM}) (BS1-\1-\2-\d{{4}}-45\4)\b', line):
            w, r, tol, pol, d, t, sku = m.groups()
            yield sku, 'beamsplitter', 'high-energy-plate', dict(**disk(d, t), center_wavelength_nm=int(w), attributes={
                'reflection_%': int(r), 'tolerance_%': float(tol), 'polarization': pol, 'AOI_deg': 45})
    elif page == 102:
        if m := re.search(fr'(\d+) – (\d+) ({NUM}) (BBS-\1-\2-\d{{4}}-45)\b', line):
            yield m[4], 'beamsplitter', 'broadband-plate', dict(diameter_mm=float(m[3]), wavelength_range_nm=(int(m[1]), int(m[2])))
    elif page == 103:
        if m := re.search(fr'(25|50) (Round|Square) (\d+/\d+) {NUM}x{NUM} (BTF-VIS-\d+-(?:SQW-)?\d+M-C)\b', line):
            dims = dict(diameter_mm=25) if m[2] == 'Round' else dict(width_mm=50, height_mm=50)
            yield m[4], 'beamsplitter', 'visible-plate', dict(**dims, attributes={'R/T': m[3], 'AOI_deg': 45})
    elif page in (105, 106, 107):
        band = r'\d+(?:(?:/| – )\d+)?'
        if m := re.search(fr'({band}) ({band}) ≥? ?{NUM} ≥? ?{NUM} {band}(?:\.0)? ({NUM}) ({NUM}) (BSR-\d+-\d{{4}}|[LS]WP-[A-Z0-9/-]+-PW1-\d{{4}}-UV)(?= |$)', line):
            r, t, dia, thick, sku = m.groups()
            shape = {105: 'harmonic-separator', 106: 'longpass-dichroic', 107: 'shortpass-dichroic'}[page]
            yield sku, 'beamsplitter', shape, dict(**disk(dia, thick), attributes={'reflected_nm': r, 'transmitted_nm': t})
    elif page == 108:
        if m := re.search(fr'(\d+) ({NUM}) 50±5% (BSNP-\1-50-\d{{4}})\b', line):
            yield m[3], 'beamsplitter', 'nonpolarizing-plate', dict(center_wavelength_nm=int(m[1]), diameter_mm=float(m[2]),
                                                                  attributes={'reflection_%': '50±5'})
    elif 109 <= page <= 114:
        for m in re.finditer(r'\b(UPBS|PBS[OIH]?|BSC)-(\d+)(?:-(\d+))?-(050|100)(?= |$)', line):
            family, lo, hi, size = m.groups()
            spec = dict(wavelength_range_nm=(int(lo), int(hi))) if hi else dict(center_wavelength_nm=int(lo))
            if family != 'PBSI':
                side = 12.7 if size == '050' else 25.4
                spec.update(width_mm=side, height_mm=side, length_mm=side)
            yield m[0], 'beamsplitter', 'hybrid-cube' if family == 'BSC' else 'polarizing-cube', spec
    elif page == 115:
        if m := re.search(fr'(\d+) ({NUM}) ({NUM}) ({NUM}) (ABSO-\2-\1)\b', line):
            yield m[5], 'beamsplitter', 'variable', dict(center_wavelength_nm=int(m[1]), clear_aperture_mm=float(m[2]),
                                                        diameter_mm=float(m[3]), length_mm=float(m[4]))
    elif page == 126:
        if m := re.search(r'(PBSK-700-900-(?:050|100))\b', line):
            yield m[1], 'beamsplitter', 'polarizing-cube', dict(wavelength_range_nm=(700, 900))
    elif page == 127:
        if m := re.search(fr'(\d+) (?:Ø )?({NUM})(?:x({NUM}))? ({NUM}) (TFP-\1-(?:PW-\d{{4}}|RW-28\.6-14\.3-3\.2)-UV)\b', line):
            w, x, y, t, sku = m.groups()
            dims = dict(width_mm=float(x), height_mm=float(y), thickness_mm=float(t)) if y else disk(x, t)
            yield sku, 'polarizer', 'thin-film-plate', dict(**dims, center_wavelength_nm=int(w), attributes={'AOI_deg': 56})
    elif page == 128:
        if m := re.search(r'(\d+) (TFPN-\1-PW-1025-UV)\b', line):
            yield m[2], 'polarizer', 'thin-film-plate', dict(center_wavelength_nm=int(m[1]), attributes={'AOI_deg': 45})
    elif page == 138:
        if m := re.search(r'(\d+)\.0 ([PS]) (FABS-\1-45\2-PW1-1004-UV)\b', line):
            yield m[3], 'beamsplitter', 'femtosecond', dict(center_wavelength_nm=int(m[1]), attributes={'polarization': m[2], 'AOI_deg': 45})
    elif page in (149, 150):
        if m := re.search(fr'({NUM}) (\d+) ± {NUM} \d+ (F(\d+)-({NUM})-4-25\.0M)(?= |$)', line):
            if float(m[1]) == float(m[5]) and int(m[2]) == int(m[4]):
                yield m[3], 'filter', 'bandpass', dict(center_wavelength_nm=float(m[1]), bandwidth_nm=int(m[2]), diameter_mm=25)


def parts(pdf=PDF):
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')
    found = [(page, row) for page, text in enumerate(pages, 1) for line in text.splitlines()
             for row in rows(page, ' '.join(line.split())) if row[0] in line.split()]
    counts = Counter(row[0] for _, row in found)
    for page, (sku, category, shape, spec) in found:
        if counts[sku] == 1:
            title = f"CVI {shape.replace('-', ' ')} {category.removeprefix('catalog-').replace('-', ' ')} {sku}"
            yield make(pdf, page, sku, category, shape, title, **spec)


if __name__ == '__main__':
    records = [checked(part) for part in parts()]
    for record in records:
        store.save(record)
    print(len(records), Counter(p.category for p in records))

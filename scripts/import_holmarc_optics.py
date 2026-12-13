"""Import printed optical component tables, Holmarc Research Tools PDF pp. 116–153."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make
from optoparts.schema import COMPONENT_CATEGORIES

PDF = Path(__file__).resolve().parents[1] / '.cache/catalogs/holmarc/Research_Tools.pdf'
COATINGS = ('Uncoated', 'Single layer MgF2', 'Broadband AR')
LENSES = {'PXL': 'plano-convex', 'BXL': 'bi-convex', 'PVL': 'plano-concave',
          'BVL': 'bi-concave', 'PML': 'positive-meniscus', 'PXCL': 'plano-convex',
          'PVCL': 'plano-concave', 'PAL': 'positive-achromatic',
          'NAL': 'negative-achromatic', 'CAL': 'achromatic'}
N = r'\d+(?:\.\d+)?'
GLASS = r'(N-BK7|(?:UV )?Fused Silica)'


def coated(codes, category, subtype, **spec):
    for code, coating in zip(codes.split(), COATINGS):
        attrs = dict(spec.get('attributes', {}), coating=coating)
        yield code, category, subtype, dict(spec, attributes=attrs)


def rows(line):
    line = ' '.join(line.split()) + ' '
    # Capture all three printed codes; suffix checks never generate variants.
    if m := re.search(rf'((HO-([A-Z]+)({N})-{N}(?:-01)?) \2C \2B) (?:positive )?(-?{N}) (-?{N}) ', line):
        codes, _, family, size, a, b = m.groups()
        if family not in LENSES:
            return
        a, b = float(a), float(b)
        category = 'cylindrical-lens' if family.endswith('CL') or family == 'CAL' else 'catalog-lens'
        if family.endswith('CL'):
            dims = re.match(rf'({N}) ({N}) ', line[m.end():])
            if not dims:
                return
            spec = dict(efl_mm=a, length_mm=b, height_mm=float(dims[1]),
                        attributes={'edge_thickness_mm': float(dims[2])})
        else:
            if float(size) != a:
                return
            spec = dict(diameter_mm=a, efl_mm=b)
        if (spec['efl_mm'] < 0) != (family in ('PVL', 'BVL', 'PVCL', 'NAL')):
            return
        if family in ('PXL', 'BXL', 'PVL', 'BVL', 'PML'):
            spec['material'] = 'N-BK7'
        yield from coated(codes, category, LENSES[family], **spec)

    if m := re.search(rf'(HO-(W[CRS][BS])(-\d+-\d+) HO-\2C\3 HO-\2B\3) ({N})(?: x ({N}))? ({N}) ({N}) {GLASS} ', line):
        codes, family, _, a, b, thickness, parallel, glass = m.groups()
        shape = {'C': 'round', 'R': 'rectangular', 'S': 'square'}[family[1]]
        if (shape == 'round') == (b is None):
            dims = dict(width_mm=float(a), height_mm=float(b)) if b else dict(diameter_mm=float(a))
            yield from coated(codes, 'window', shape, material=glass, thickness_mm=float(thickness),
                              attributes={'parallelism_arcmin': float(parallel)}, **dims)

    for family, subtype, axes in [('RHB', 'rhomboid', 'ABCD'), ('SP', 'schmidt', 'ABCDE')]:
        pattern = rf'(HO-{family}-(\d+)) \2 ' + rf'({N}) ' * (len(axes) - 1)
        if m := re.search(pattern, line):
            attrs = {f'{axis}_mm': float(value) for axis, value in zip(axes, m.groups()[1:])}
            yield m[1], 'prism', subtype, dict(attributes=attrs)

    if m := re.search(r'(HO-(RP[BSF])-A-(\d+) HO-\2-B-\3 HO-\2-C-\3 HO-\2-D-\3 HO-\2-E-\3 HO-\2-F-\3) \3 ', line):
        glass = {'RPB': 'N-BK7', 'RPS': 'Fused Silica', 'RPF': 'F2'}[m[2]]
        for sku in m[1].split():
            yield sku, 'prism', 'right-angle', dict(material=glass, attributes={'A_mm': float(m[3]), 'coating_option': sku.split('-')[2]})

    if m := re.search(rf'(HO-(DP|PP|EPB|EPF|LP|CCR|ARP)-({N}) HO-\2([BC])-\3) \3 ', line):
        family = m[2]
        shape = {'DP': 'dove', 'PP': 'penta', 'EPB': 'equilateral', 'EPF': 'equilateral',
                 'LP': 'littrow', 'CCR': 'retroreflector', 'ARP': 'amici-roof'}[family]
        key = {'CCR': 'diameter_mm', 'ARP': 'clear_aperture_mm'}.get(family)
        spec = {key: float(m[3])} if key else dict(attributes={'A_mm': float(m[3])})
        if family.startswith('EP') and (glass := re.match(r'(N-BK7|F2) ', line[m.end():])):
            spec['material'] = glass[1]
        for sku in m[1].split():
            yield sku, 'prism', shape, spec

    if m := re.search(r'(HO-(WP[BS])(-\d+) HO-\2C\3 HO-\2B\3) (\d+) (\d+)° \d+° \d+’ ' + GLASS + ' ', line):
        yield from coated(m[1], 'prism', 'wedge', diameter_mm=float(m[4]), material=m[6],
                          attributes={'beam_deviation_deg': float(m[5])})
    if m := re.search(rf'(HO-AX-25-({N}) HO-AX-25A-\2 HO-AX-25B-\2 HO-AX-25C-\2 HO-AX-25D-\2) \2° ({N}) ', line):
        for sku in m[1].split():
            yield sku, 'catalog-lens', 'axicon', dict(diameter_mm=25, material='UV fused silica',
                thickness_mm=float(m[3]), attributes={'axicon_angle_deg': float(m[2])})

    if m := re.search(r'(HO-MCBS-(\d+) HO-MCBS-C-\2 HO-MCBS-B-\2) \2 (\d+) - (\d+) ', line):
        yield from coated(m[1], 'beamsplitter', 'metallic-cube', width_mm=float(m[2]),
                          wavelength_range_nm=(float(m[3]), float(m[4])))
    for m in re.finditer(rf'(HO-([MD])P([SC])BS-({N})[ABC]) \4(?: dia\.| x \4)? ({N}) (\d+) / (\d+) ', line):
        sku, kind, shape, size, thickness, r, t = m.groups()
        dims = dict(diameter_mm=float(size)) if shape == 'C' else dict(width_mm=float(size), height_mm=float(size))
        if int(r) + int(t) == 100:
            yield sku, 'beamsplitter', 'metallic-plate' if kind == 'M' else 'dielectric-plate', dict(
                thickness_mm=float(thickness), attributes={'R_%': int(r), 'T_%': int(t)}, **dims)
    if m := re.search(rf'(HO-BS-[NF]-({N})) \2 ({N}) {GLASS} ', line):
        yield m[1], 'beamsplitter', 'beam-sampler', dict(diameter_mm=float(m[2]), thickness_mm=float(m[3]), material=m[4])
    if m := re.search(rf'(HO-(VND|VBS)-[NF](\d+)) \3 (\d+) {GLASS} ', line):
        category, subtype = ('filter', 'circular-variable-nd') if m[2] == 'VND' else ('beamsplitter', 'variable')
        yield m[1], category, subtype, dict(diameter_mm=float(m[3]), material=m[5],
                                          attributes={'inner_diameter_mm': float(m[4]), 'mounted': True})
    if m := re.search(rf'(HO-(ND[AR])-({N})-({N})) (HO-\2-\3M-\4) ({N}) ({N}) ', line):
        if float(m[3]) == float(m[6]) and float(m[4]) == float(m[7]):
            for mounted, sku in enumerate((m[1], m[5])):
                yield sku, 'filter', 'ND-absorptive' if m[2] == 'NDA' else 'ND-reflective', dict(
                    diameter_mm=float(m[6]), optical_density=float(m[7]), attributes={'mounted': bool(mounted)})

    if m := re.search(rf'(HO-P([CS])M([AS])-({N})) (Φ\4|\4 *x *\4) ({N}) ', line):
        d = float(m[4])
        dims = dict(diameter_mm=d) if m[2] == 'C' else dict(width_mm=d, height_mm=d)
        yield m[1], 'catalog-mirror', 'plane', dict(thickness_mm=float(m[6]), **dims,
            attributes={'coating': 'Aluminium' if m[3] == 'A' else 'Silver'})
    if m := re.search(rf'(HO-CCMA-({N})-{N}) \2 ({N}) ', line):
        yield m[1], 'catalog-mirror', 'concave', dict(diameter_mm=float(m[2]), efl_mm=float(m[3]))
    if m := re.search(rf'(HO-BMM-[A-Z]+({N})) \2 ({N}) ([A-Za-z ]+) (>[0-9]+%) (\d+) - (\d+|IR) ', line):
        band = (float(m[6]), float(m[7])) if m[7] != 'IR' else None
        yield m[1], 'catalog-mirror', 'broadband-metallic', dict(diameter_mm=float(m[2]), thickness_mm=float(m[3]),
            wavelength_range_nm=band, attributes={'coating': m[4], 'reflectance': m[5], 'band_nm': f'{m[6]} - {m[7]}'})
    if m := re.search(r'(HO-RM45-\d+) (\d+) (\d+) ', line):
        yield m[1], 'catalog-mirror', '45-degree-rod', dict(diameter_mm=float(m[2]), length_mm=float(m[3]))
    if m := re.search(rf'(HO-CM-({N})) \2 ({N}) ({N}) ', line):
        yield m[1], 'catalog-mirror', 'cone', dict(diameter_mm=float(m[2]), length_mm=float(m[4]))
    if m := re.search(rf'(HO-CS({N})-{N}) \2 ({N}) ', line):
        yield m[1], 'catalog-lens', 'condenser', dict(diameter_mm=float(m[2]), efl_mm=float(m[3]))


    # Only wavelength-specific ordering tables, not the dimension-key prefixes.
    for block in re.finditer(r'((?:HO-W(?:M|CZ|Z)[HQ]-(?:12\.5|25|10|22)M?-\d{3,4} ){2,4})(\d{3,4}) ', line):
        for sku in block[1].split():
            _, series, size, wavelength = sku.split('-')
            if wavelength != block[2]:
                continue
            order = {'WM': 'multiple-order', 'WZ': 'zero-order', 'WCZ': 'cemented-true-zero-order'}[series[:-1]]
            mounted = size.endswith('M')
            attrs = {'mounted': mounted, 'retardance_waves': 0.5 if series.endswith('H') else 0.25}
            if mounted:
                aperture = {'10M': 10, '22M': 22, '12.5M': 10, '25M': 22}[size]
                dims = dict(clear_aperture_mm=aperture)
            else:
                dims = dict(diameter_mm=float(size))
            yield sku, 'catalog-waveplate', order, dict(center_wavelength_nm=float(wavelength), attributes=attrs, **dims)


def parts(pdf=PDF):
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')
    found = {}
    conflicts = set()
    for page, text in enumerate(pages[115:153], 116):
        for line in text.splitlines():
            for sku, category, subtype, spec in rows(line):
                # WaveplateSpec requires an offer. Never mislabel a retarder as a polarizer.
                if category not in COMPONENT_CATEGORIES or sku not in line.split():
                    continue
                key = sku.casefold()
                row = (sku, category, subtype, spec)
                if found.setdefault(key, (page, row))[1] != row:
                    conflicts.add(key)
    for key, (page, (sku, category, subtype, spec)) in found.items():
        if key not in conflicts:
            title = f"Holmarc {subtype} {category.removeprefix('catalog-')} {sku}"
            yield make(pdf, page, sku, category, subtype, title, **spec)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = [checked(p) for p in parts()]
    if not records:
        parser.error('no optics tables found')
    if not args.dry_run:
        for part in records:
            store.save(part)
    print(len(records), Counter(p.category for p in records))

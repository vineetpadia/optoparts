"""Import intact specification rows from UNICE's B and L general optics catalogs."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/unice'
CATALOGS = ('2019%20*-B%E7%B3%BB%E5%88%97.pdf.txt', 'L%E7%B3%BB%E5%88%97_Optics-1.pdf.txt')
GLASS = {'K': 'N-BK7', 'FS': 'UV-grade fused silica', 'CF': 'CaF2', 'ZS': 'ZnSe',
         'SI': 'Silicon', 'GE': 'Germanium', 'S': 'Sapphire'}
SHAPE = {'UA': 'plano-convex', 'UB': 'bi-convex', 'UC': 'plano-concave',
         'UD': 'bi-concave', 'UE': 'positive-meniscus', 'UF': 'negative-meniscus',
         'UJ': 'plano-convex', 'UK': 'plano-concave'}
LEGACY = {'LPX': 'UA', 'LUP': 'UA', 'PLCX': 'UA', 'LDX': 'UB', 'LUD': 'UB', 'BICX': 'UB',
          'LPK': 'UC', 'LUK': 'UC', 'PLCC': 'UC', 'LDK': 'UD', 'BICC': 'UD',
          'LCP': 'UJ', 'RCX': 'UJ', 'SCX': 'UJ', 'CLCX': 'UJ',
          'LCN': 'UK', 'RCC': 'UK', 'SCC': 'UK', 'CLCC': 'UK'}
PRISM = {'UL': 'right-angle', 'UR': 'roof', 'UP': 'penta', 'UQ': 'dove',
         'US': 'retroreflector', 'UM': 'equilateral', 'UN': 'wedge'}


def numbers(tokens, count):
    if len(tokens) >= count and all(re.fullmatch(r'-?\d+(?:\.\d+)?', t) for t in tokens[:count]):
        return list(map(float, tokens[:count]))


def spec(sku, cells):
    if re.fullmatch(r'123[59][AB]', sku) and (v := numbers(cells, 2)):
        return 'catalog-mirror', 'first-surface', dict(diameter_mm=v[0], thickness_mm=v[1])
    if re.fullmatch(r'8[48]0\.1A', sku) and (v := numbers(cells, 1)):
        return 'beamsplitter', 'plate', dict(attributes={'size_mm': v[0]})
    if re.fullmatch(r'(?:ARF|KRF|Y[1-5])-\d{4}-(?:0|45)|TLM1-\d+-(?:0|45)-\d{4}(?:-\d\.\d{2}C[XC])?|PR1-\d+-\d+-\d{4}', sku):
        if len(cells) == 4 and cells[0].isdigit() and (v := numbers(cells[2:], 2)):
            return 'catalog-mirror', 'laser', dict(center_wavelength_nm=float(cells[0]),
                                                  diameter_mm=v[0], thickness_mm=v[1])
    prefix = sku[:2]
    if m := re.fullmatch(r'U([A-F])\d{4}(K|FS|CF|ZS|GE|SI)', sku):
        # The older bi-concave table erroneously prints UA codes. Reject
        # sign mismatches rather than repairing or generating model numbers.
        if (v := numbers(cells, 3)) and v[1] > 0 and v[0] * (1 if m[1] in 'ABE' else -1) > 0:
            return 'catalog-lens', SHAPE[prefix], dict(efl_mm=v[0], diameter_mm=v[1], material=GLASS[m[2]])
    elif m := re.fullmatch(r'UAC(N?)\d{3}-\d{3}-[ABC]', sku):
        if (v := numbers(cells, 3)) and v[1] > 0 and v[0] * (-1 if m[1] else 1) > 0:
            return 'catalog-lens', 'achromatic-doublet', dict(efl_mm=v[0], diameter_mm=v[1])
    elif m := re.fullmatch(r'U[JK]\d{4}(L[12]|R)?(K|FS)', sku):
        if (v := numbers(cells, 4)) and v[0] * (1 if prefix == 'UJ' else -1) > 0:
            # Round: EFL, Dia, R, Tc. Rectangular: EFL, R, L, H.
            dims = dict(diameter_mm=v[1]) if m[1] == 'R' else dict(length_mm=v[2], height_mm=v[3])
            if min(dims.values()) > 0:
                return 'cylindrical-lens', SHAPE[prefix], dict(efl_mm=v[0], material=GLASS[m[2]], **dims)
    elif m := re.fullmatch(r'U[GH]\d{4}(K|FS)', sku):
        ball = prefix == 'UG'
        if (v := numbers(cells, 1 if ball else 2)) and min(v) > 0:
            dims = dict(diameter_mm=v[0], material=GLASS[m[1]])
            if not ball:
                dims['length_mm'] = v[1]
            return 'catalog-lens', 'ball' if ball else 'rod', dims
    elif m := re.fullmatch(r'UW\d{5}([RS])(K|FS|CF|ZS|SI|GE|S)', sku):
        if (v := numbers(cells, 2)) and min(v) > 0:
            round_ = m[1] == 'R'
            dims = dict(diameter_mm=v[0]) if round_ else dict(width_mm=v[0], height_mm=v[0])
            return 'window', 'round' if round_ else 'square', dict(material=GLASS[m[2]], thickness_mm=v[1], **dims)
    elif re.fullmatch(r'U[LRPQSMN]\d{3}(?:K|FS)?', sku):
        if (v := numbers(cells, 2)) and min(v) > 0:
            dims = dict(diameter_mm=v[1]) if prefix == 'UN' else dict(attributes={'A_mm': v[0]})
            if prefix == 'US':
                dims = dict(diameter_mm=v[0], length_mm=v[1])
            if prefix != 'UM':
                dims['material'] = GLASS['FS' if sku.endswith('FS') else 'K']
            return 'prism', PRISM[prefix], dims
    elif m := re.fullmatch(r'([A-Z]+)-(\d+\.\d+)-(?:\d+\.\d+-){1,2}(?:C|UV|EUV|CFUV)(?:-\d+)?', sku):
        family = LEGACY.get(m[1])
        if family and (v := numbers(cells, 2)) and v[1] == float(m[2]) > 0:
            if v[0] * (1 if family in ('UA', 'UB', 'UJ') else -1) > 0:
                if family in ('UJ', 'UK'):
                    return 'cylindrical-lens', SHAPE[family], dict(efl_mm=v[0])
                return 'catalog-lens', SHAPE[family], dict(efl_mm=v[0], diameter_mm=v[1])


def rows(page):
    # Never join lines: some extracted pages stack whole columns separately.
    # Kit contents reverse the EFL and diameter columns.
    for line in page.partition('PXLK-1 Included')[0].splitlines():
        tokens = re.sub(r'(?<=\d\.) +(?=\d{2}\b)', '', line).split()
        for i, sku in enumerate(tokens):
            if not sku.isascii() or not any(c.isalpha() for c in sku):
                continue
            if result := spec(sku, tokens[i+1:i+5]):
                yield sku, result
            elif re.fullmatch(r'CVND\d{2}-[BQ]\d{2,3}A', sku) and i >= 2 and tokens[i-1].isdigit():
                yield sku, ('filter', 'circular-variable-nd', dict(diameter_mm=float(tokens[i-1])))


def parts(root=ROOT):
    records = {}
    conflicts = set()
    for pattern in CATALOGS:
        for path in sorted(root.glob(pattern)):
            for page, text in enumerate(path.read_text().split('\f'), 1):
                for sku, fields in rows(text):
                    first, _, _ = records.setdefault(sku, (fields, path.with_suffix(''), page))
                    if first != fields:
                        conflicts.add(sku)
    # Prefer the 2019 English source when both catalogs agree.
    for sku, ((category, subtype, kwargs), pdf, page) in records.items():
        if sku not in conflicts:
            title = f"{sku} {subtype.replace('-', ' ')} {category.removeprefix('catalog-').replace('-', ' ')}"
            yield make(pdf, page, sku, category, subtype, title, **kwargs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = [checked(p) for p in parts()]
    if not records:
        parser.error('No UNICE general optics tables found')
    if not args.dry_run:
        for record in records:
            store.save(record)
    print(len(records), Counter(p.category for p in records))

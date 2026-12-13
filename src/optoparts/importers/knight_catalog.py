"""Knight Optical 2022/2023 stock tables (pdftotext -layout)."""
from pathlib import Path
import re

from ._catalog import make, run

PDF = Path('.cache/catalogs/knight/KO_Catalogue_2020.pdf')
NUM = r'\d+(?:\.\d+)?'
SIZE = rf'({NUM}(?: {NUM})? {NUM})'
# Two independent tables often share a line. Stop each match at its first price.
ROW = re.compile(r'\b(\d{3,4}[A-Z]{3}\d*|[A-Z]{3}\d{4,6}(?:-[A-Z0-9]+)?) ([^£]*?) £')


def size(values):
    """D W L T: either D or W and L are blank."""
    *face, thickness = map(float, values.split())
    if len(face) == 1:
        return dict(diameter_mm=face[0], thickness_mm=thickness)
    return dict(width_mm=face[0], length_mm=face[1], thickness_mm=thickness)


def dichroic(page, sku, row):
    # The order suffix legend applies to the three price columns on pp. 33-35.
    fields = row.replace('> ', '>').split()
    if page == 33 and len(fields) == 7:
        lo, hi, center, lo45, hi45, center45, t = map(float, fields)
        kind = 'bandpass'
        spec = dict(center_wavelength_nm=center, wavelength_range_nm=(lo, hi),
                    attributes={'cut_on_45deg_nm': lo45, 'cut_off_45deg_nm': hi45,
                                'CWL_45deg_nm': center45})
    elif page == 34 and len(fields) == 5:
        off, on, off45, on45, t = map(float, fields)
        kind = 'shortpass'
        spec = dict(cut_wavelength_nm=off, attributes={'cut_on_nm': on,
                    'cut_off_45deg_nm': off45, 'cut_on_45deg_nm': on45})
    elif page == 35 and len(fields) == 4:
        on, on45, transmission, t = fields
        kind = 'longpass'
        spec = dict(cut_wavelength_nm=float(on), attributes={'cut_on_45deg_nm': float(on45),
                    'transmission': transmission})
    else:
        return
    for suffix, face in [('12', '12.5'), ('25', '25'), ('50', '50 50')]:
        yield sku + suffix, 'filter', kind, f'Dichroic {kind} filter', {**spec, **size(f'{face} {t}')}


GLASS = {'WGW': 'White float glass', 'WGT': 'White float glass',
         'WQK': 'N-BK7 or equivalent', 'WHF': 'UV fused silica'}
CRYSTAL = {'WGE': 'Germanium', 'WMG': 'Magnesium fluoride', 'WHS': 'Random cut sapphire',
           'WSC': 'C-cut sapphire'}


def parse(page, sku, row):
    prefix = sku[:3]
    if 27 <= page <= 29 and re.fullmatch(r'\d+DI[BJNWR]\d+', sku):
        if not re.fullmatch(rf'(?:{NUM} ){{3}}{NUM}', row):
            return
        cwl, peak, width, d = map(float, row.split())
        yield sku, 'filter', 'bandpass', f'{cwl:g} nm interference bandpass filter', dict(
            diameter_mm=d, center_wavelength_nm=cwl, bandwidth_nm=width,
            attributes={'peak_transmission_%': peak})
    elif 30 <= page <= 32 and 'FCS' in sku:
        m = re.fullmatch(rf'({NUM}) (?:({NUM}) )?({NUM}) (\w+|Hoya B-410) {SIZE}', row.replace('- ', ''))
        if not m:
            return
        lo, center, hi, glass, dims = m.groups()
        kind = {30: 'bandpass', 31: 'shortpass', 32: 'longpass'}[page]
        spec = size(dims)
        if center and float(lo) < float(center) < float(hi):
            spec['center_wavelength_nm'] = float(center)
        elif page == 30:
            return
        else:
            spec['cut_wavelength_nm'] = float(hi if page == 31 else lo)
        yield sku, 'filter', kind, f'Colour glass {kind} filter', dict(
            **spec, wavelength_range_nm=(float(lo), float(hi)), attributes={'equivalent_glass': glass})
    elif 33 <= page <= 35 and re.fullmatch(r'\d+FD[CSL]', sku):
        yield from dichroic(page, sku, row)
    elif page == 36 and 'FCC' in sku:
        if m := re.fullmatch(rf'(\d+K to \d+K) (CT[BO]) {SIZE}', row):
            conversion, kind, dims = m.groups()
            yield sku, 'filter', 'colour-conversion', f'{kind} colour conversion filter', dict(
                **size(dims), attributes={'conversion': conversion, 'type': kind})
    elif page in (38, 39) and re.fullmatch(r'\d+(?:FHC|FHQ|FIP)\d+', sku):
        if re.fullmatch(SIZE, row):
            kind = {'FHC': 'heat-absorbing', 'FHQ': 'heat-reflecting', 'FIP': 'IR-cut'}[sku[3:6]]
            yield sku, 'filter', kind, f'{kind} filter', size(row)
    elif 40 <= page <= 42 and prefix in ('FNG', 'FNU', 'FNM'):
        m = re.fullmatch(rf'({NUM}) ({NUM}) ({NUM}) ({NUM}(?: {NUM})?) (NG\d+|UV|Visible/NIR)', row)
        if m:
            od, transmission, t, face, grade = m.groups()
            kind = 'ND-absorptive' if prefix == 'FNG' else 'ND-metallic'
            attrs = {'transmission_546nm_%': float(transmission), 'OD_reference_nm': 546,
                     'equivalent_glass' if prefix == 'FNG' else 'range': grade}
            yield sku, 'filter', kind, f'{kind} filter OD {od}', dict(
                **size(f'{face} {t}'), optical_density=float(od), attributes=attrs)
    elif 56 <= page <= 62 or 80 <= page <= 87:
        # This coating wraps above and below the part number on page 59.
        if page == 59 and sku.endswith('-AV2') and row.startswith('Both sides '):
            row = 'AR coated (Ext.Vis@450-900nm) ' + row
        if spec := window(prefix, row):
            yield sku, 'window', 'flat', f"{spec['material']} window", spec
    elif page == 64 and prefix in ('PEF', 'PES', 'PEG'):
        m = re.fullmatch(rf'({NUM}) ({NUM}) ({NUM}) (Uncoated|AR coated vis \(.+\)) (.+)', row)
        if m:
            h, length, nd, coating, material = m.groups()
            yield sku, 'prism', 'equilateral', 'Equilateral dispersion prism', dict(
                height_mm=float(h), length_mm=float(length), material=material,
                attributes={'nd': float(nd), 'coating': coating})
    elif page in (65, 66) and prefix in ('PRK', 'PTF', 'PTK'):
        if m := re.fullmatch(rf'(.+?) ({NUM}) ({NUM}) (N-BK7 or equivalent|UV fused silica)', row):
            treatment, a, b, material = m.groups()
            yield sku, 'prism', 'right-angle', f'{material} right-angle prism', dict(
                material=material, attributes={'entry_face_AC_mm': float(a),
                'entry_face_BC_mm': float(b), 'coating_type': treatment})
    elif page in (69, 70) and prefix in ('BGF', 'BHE', 'BAE', 'BAN', 'BQN', 'BQP', 'BCF'):
        if m := re.fullmatch(rf'(\d+) (\d+) (\d+) (\d+) {SIZE}', row):
            lo, hi, r, t, dims = m.groups()
            yield sku, 'beamsplitter', 'plate', f'{r}:{t} plate beamsplitter', dict(
                **size(dims), wavelength_range_nm=(float(lo), float(hi)),
                attributes={'reflection_%': int(r), 'transmission_%': int(t)})


def window(prefix, row):
    if prefix in GLASS and (m := re.fullmatch(rf'(.+?) {SIZE}', row)):
        coating, dims = m.groups()
        return dict(**size(dims), material=GLASS[prefix], attributes={'coating': coating})
    if prefix in ('WGP', 'WHP') and (m := re.fullmatch(rf'{SIZE} (Float|Optically polished) (.+)', row)):
        dims, grade, coating = m.groups()
        return dict(**size(dims), material='Borosilicate or equivalent',
                    attributes={'grade': grade, 'coating': coating})
    if prefix in ('WHQ', 'WQF') and (m := re.fullmatch(rf'{SIZE} (Quartz|JGS3)', row)):
        return dict(**size(m[1]), material=m[2])
    if prefix in ('WCF', 'WBF', 'WSI') and (m := re.fullmatch(rf'(.+?) {SIZE}(?: (Undrilled|Drilled))?', row)):
        material = {'WCF': 'Calcium fluoride', 'WBF': 'Barium fluoride', 'WSI': 'Silicon'}[prefix]
        attrs = {'grade': m[1]}
        if m[3]:
            attrs['drilled'] = m[3] == 'Drilled'
        return dict(**size(m[2]), material=material, attributes=attrs)
    if prefix in CRYSTAL and (m := re.fullmatch(rf'({NUM} {NUM})(?: (.+))?', row)):
        coating = m[2].removesuffix(' None') if m[2] else None
        return dict(**size(m[1]), material=CRYSTAL[prefix], attributes={'coating': coating} if coating else {})
    if prefix == 'WZN' and (m := re.fullmatch(rf'(ZnSe|ZnS) ({NUM} {NUM}) (.+)', row)):
        return dict(**size(m[2]), material=m[1], attributes={'coating': m[3].removesuffix(' None')})


def parts(pdf=PDF):
    # Only non-lens/non-mirror stock families; discard conflicting duplicate SKUs.
    records = {}
    for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
        for line in text.splitlines():
            line = ' '.join(line.split())
            matches = list(ROW.finditer(line))
            for index, match in enumerate(matches):
                end = matches[index+1].start() if index+1 < len(matches) else len(line)
                cells = line[match.end()-1:end]
                prices = re.findall(r'£[\d,]+\.\d{2} \$([\d,]+\.\d{2})', cells)
                variants = list(parse(page, *match.groups()))
                for col, (sku, category, kind, title, spec) in enumerate(variants):
                    item = make(pdf, page, sku, category, kind, f'{title} ({sku})', **spec)
                    if len(prices) == len(variants) == cells.count('£'):
                        # A dated print reference is not an active offer.
                        item.checks['historical_price'] = dict(currency='USD', edition='2022/2023',
                            unit_price=float(prices[col].replace(',', '')))
                    if records.setdefault(sku, item) != item:
                        records[sku] = None
    yield from filter(None, records.values())


def cli(argv=None):
    run('knight_catalog', parts(), argv)


if __name__ == '__main__':
    cli()

"""Import printed Omega Optical SKUs from the local Laser Components PDFs."""
import re
from pathlib import Path

from optoparts.importers._catalog import make, run


NUM = r'\d+(?:\.\d+)?'


def standard(page, line):
    # Pages 5–6 describe unassigned/custom numbers, not stock SKUs.
    if page > 4:
        return
    m = re.fullmatch(rf'({NUM}) ({NUM}) (\d+)% (\d+) (XB\d+) (\1(?:BP|NB|DF)\2)', line)
    if m:
        # Minimum OD in each product row, not the family-average OD on p.4.
        yield m[5], 'bandpass', 'standard bandpass', dict(
            center_wavelength_nm=float(m[1]), bandwidth_nm=float(m[2]),
            attributes={'peak_transmission_%': int(m[3]), 'blocking_OD': int(m[4]),
                        'blocking_OD_basis': 'minimum', 'description': m[6]})


def edge(page, line):
    if page != 1:
        return
    # The table explicitly says the SKU denotes cut-on. The plotted example
    # transposes R and L; use the Product SKU column, not the plot caption.
    m = re.fullmatch(rf'({NUM}) (\d+)% average to (\d+) nm (XRLP(\d+)) \5QMLP', line)
    if m and float(m[1]) < int(m[5]) < int(m[3]):
        yield m[4], 'longpass', 'QuantaMAX laser edge longpass', dict(
            cut_wavelength_nm=int(m[5]), attributes={
                'laser_wavelength_nm': float(m[1]), 'blocking_OD': 5,
                'blocking_OD_basis': 'minimum at laser wavelength',
                'average_transmission_%': int(m[2]), 'transmission_to_nm': int(m[3]),
                'tunable_AOI_deg': '0-10', 'thickness_mm': '<4.0'})


def laser(page, line):
    if page == 1:
        m = re.fullmatch(rf'({NUM}) > (\d+)% ({NUM}) (\d+) – (\d+) (XLL({NUM})) ({NUM}BP{NUM})', line)
        if m and float(m[1]) == float(m[7]) and int(m[4]) < float(m[1]) < int(m[5]):
            # Bandwidth is not labelled FWHM. Preserve the actual column
            # separately from the often different BP description suffix.
            yield m[6], 'bandpass', 'QuantaMAX laser line', dict(
                center_wavelength_nm=float(m[1]), attributes={
                    'nominal_bandwidth_nm': float(m[3]), 'description': m[8],
                    'peak_transmission_%': '>' + m[2], 'blocking_OD': 5,
                    'blocking_range_nm': f'{m[4]}-{m[5]}', 'tunable_AOI_deg': '0-10',
                    'thickness_mm': '<4.0'})
    elif page == 2:
        # Multi-line rejection only; XB23 says both 632 and 633.
        m = re.match(r'(\d+(?:, \d+)+) (?:≥ (\d+)% )?OD(\d+) (XB\d+) ([\d/]+) (\d+) mm ≤ (\d+) mm ', line)
        if m and m[1].replace(', ', '/') == m[5]:
            attrs = {'blocked_wavelengths_nm': m[1], 'blocking_OD': int(m[3]),
                     'size_mm': int(m[6]), 'thickness_mm': '≤' + m[7]}
            if m[2]:
                attrs['min_peak_transmission_%'] = int(m[2])
            yield m[4], 'notch', 'multi-line laser rejection', dict(attributes=attrs)
    elif page in (3, 4):
        m = re.search(r' (\d+) \+ *([\d.]+), *-([\d.]+) nm (\d+) ± ([\d.]+) nm ≥ (\d+)% '
                      r'(UV - (?:FIR|\d+ nm)|\.\d+ - 1\.\d+ X CWL) (XLK?\d{2}) (\1(?:NB|WB|BP)\4)$', line)
        # Skip XL34 and XLK34: 5 nm FWHM conflicts with 430NB2.
        if not m or m[8].startswith('XLK') != (page == 4):
            return
        attrs = {'center_tolerance_plus_nm': float(m[2]), 'center_tolerance_minus_nm': float(m[3]),
                 'FWHM_tolerance_nm': float(m[5]), 'blocking_range': m[7], 'description': m[9]}
        if page == 3:
            attrs['min_peak_transmission_%'] = int(m[6])
        else:
            # p.4 gives *unblocked* transmission only. Do not calculate a spec.
            attrs.update({'unblocked_min_peak_transmission_%': int(m[6]),
                          'blocking_peak_transmission_reduction_%': 20, 'available_diameter_mm': 25})
        family = 'limited blocking' if page == 3 else 'fully blocked'
        yield m[8], 'bandpass', f'standard laser line ({family})', dict(
            center_wavelength_nm=int(m[1]), bandwidth_nm=int(m[4]), attributes=attrs)


def neutral_density(line):
    # p.29, matched by size column. A square aperture is not a diameter.
    m = re.fullmatch(r'ND (\d+\.\d+)\*? (XND.+)', line)
    if not m:
        return
    aperture = {'18': 13, '25': 20, '32': 27, '45': 40, '50': 45}
    for sku in m[2].split():
        if not sku.startswith(f'XND{m[1]}/'):
            continue
        size = sku.split('/')[-1]
        if size == '50x50':
            spec = dict(width_mm=50, height_mm=50, attributes={'clear_aperture_mm': '45 x 45'})
        elif size in aperture:
            spec = dict(diameter_mm=int(size), clear_aperture_mm=aperture[size])
        else:
            continue
        yield sku, 'neutral-density', 'neutral density', dict(optical_density=float(m[1]), **spec)


def filter_sets(text):
    # Use only the set column (applications also mention other XF numbers).
    # Preserve the printed descriptions, without decoding them as FWHM/cuts.
    header = next((s for s in text.splitlines() if 'Filter Set SKU' in s), None)
    if header is None:
        return
    col = header.index('Filter Set SKU')
    starts = list(re.finditer(rf'^.{{{col}}} ?(XF\d{{2,3}}(?:-\d+)?)\s', text, re.M))
    for i, start in enumerate(starts):
        block = text[start.start():starts[i+1].start() if i+1 < len(starts) else None]
        cells = re.findall(r'(Excitation|Dichroic|Emission) +(XF\d{4}) +(\S+) *$', block, re.M)
        if [c[0] for c in cells] != ['Excitation', 'Dichroic', 'Emission']:
            continue
        attrs = {}
        for role, sku, desc in cells:
            attrs[role.lower() + '_sku'] = sku
            attrs[role.lower() + '_description'] = desc.upper()
        descriptions = ' / '.join(desc.upper() for _, _, desc in cells)
        yield start[1], 'fluorescence-set', f'single-band fluorescence filter set {descriptions}', dict(attributes=attrs)


TABLES = {'standard-bandpass-filters': standard, 'laser-line-filters': laser,
          'laser-edge-longpass-filters': edge}


def rows(name, page, text):
    # PDF text maps capital L to l in XLL, XL, XLK, XRLP and LP
    # descriptions. Case checked against rendered product tables.
    if name == 'fluorescence-filters':
        if 4 <= page <= 8:
            yield from filter_sets(text)
        elif page == 29:
            for line in text.splitlines():
                yield from neutral_density(' '.join(line.split()))
    else:
        for line in text.splitlines():
            yield from TABLES[name](page, ' '.join(line.split()).replace('l', 'L').replace('oD', 'OD'))


def parts(root=Path('.cache/catalogs/omega-new')):
    records = {}
    conflicts = set()
    for name in (*TABLES, 'fluorescence-filters'):
        pdf = root / (name + '.pdf')
        for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
            for sku, subtype, label, spec in rows(name, page, text):
                p = make(pdf, page, sku, 'filter', subtype, f'Omega Optical {sku} {label}', **spec)
                # make uses the cache folder name; omega-new is only staging.
                p = p.model_copy(update={'vendor': 'omega', 'id': f'omega:{sku}'})
                if records.setdefault(sku, p).component != p.component:
                    conflicts.add(sku)
    for sku, part in records.items():
        if sku not in conflicts:
            yield part


if __name__ == '__main__':
    run('omega', parts(), None)

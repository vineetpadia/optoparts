"""Import printed SKUs from Optogama 2026 and Sill Optics Laser Optics 2025."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs'
OPTO = 'optogama/Optogama_catalog_2026_.pdf'
SILL = 'unice/SILL%20OPTICS%20Catalogue%20Laser%20Optics%202025.pdf'


def spectral(value):
    if value.isdigit():
        return dict(center_wavelength_nm=float(value))
    if re.fullmatch(r'\d+-\d+', value):
        return dict(wavelength_range_nm=tuple(map(float, value.split('-'))))
    return dict(attributes={'wavelengths_nm': value})


def sill_rows(page, text):
    wave = None
    for line in text.splitlines():
        line = ' '.join(line.split())
        if m := re.fullmatch(r'(\d+(?:[-+]\d+)?) nm', line):
            wave = m[1]
            continue
        sku, _, tail = line.partition(' ')
        if not re.fullmatch(r'S(?:4LFT|6EX[ZKP]|6EZM|1ADX|6ASS)\d{4}(?:-\d{3})?', sku):
            continue
        cells = tail.split()
        if page == 11 and re.fullmatch(r'S6ASS\d{4}(?:-\d{3})?', sku):
            if m := re.match(r'(\d+) (\d+|-) (\d+\.\d+) (0\.\d+) ', tail):
                w = m[1] if m[2] == '-' else f'{m[1]}+{m[2]}'
                spec = spectral(w)
                spec.setdefault('attributes', {})['NA'] = float(m[4])
                yield sku, 'objective', 'trapped-ion', dict(efl_mm=float(m[3]), **spec)
            continue
        if not wave or '-' not in sku:
            continue
        spec = spectral(wave)
        attrs = spec.setdefault('attributes', {})
        if page in (4, 5) and sku.startswith('S4LFT'):
            if m := re.match(r'(\d+(?:\.\d+)?) (\d+) ?x ?(\d+) ', tail):
                attrs.update(scan_width_mm=float(m[2]), scan_height_mm=float(m[3]))
                yield sku, 'catalog-lens', 'f-theta', dict(efl_mm=float(m[1]), **spec)
        elif page in (6, 7, 8) and sku.startswith(('S6EX', 'S6EZM')):
            if re.fullmatch(r'[\d.]+(?:-\d+x)? (?:\d+(?:\.\d+)? ){3}\S+', tail):
                mag, inp, out, length, thread = cells
                attrs.update(magnification=mag, input_aperture_mm=float(inp),
                             output_aperture_mm=float(out), thread=thread)
                yield sku, 'catalog-lens', 'beam-expander', dict(length_mm=float(length), **spec)
        elif page == 9 and sku.startswith('S1ADX') and re.fullmatch(r'\d+(?: \d+\.\d+){3}', tail):
            f, d, t, wd = map(float, cells)
            attrs['working_distance_mm'] = wd
            yield sku, 'asphere', 'aspheric', dict(efl_mm=f, diameter_mm=d, thickness_mm=t, **spec)
        elif page == 10 and sku.startswith('S6ASS') and re.fullmatch(r'\d+(?: \d+\.\d+){4}', tail):
            f, spot, housing, length, wd = map(float, cells)
            attrs.update(focus_size_um=spot, housing_diameter_mm=housing, working_distance_mm=wd)
            yield sku, 'catalog-lens', 'multi-element-focusing', dict(efl_mm=f, length_mm=length, **spec)


# Fixed PDF pages: read only cells on the same line immediately before SKU.
# Don't carry down merged cells (often printed midway through a group).
TYPES = {
    90: 'catalog-mirror ibs-low-loss', 91: 'catalog-mirror ibs-low-gdd',
    92: 'catalog-mirror ibs-multiwavelength', 93: 'window ibs-ar',
    94: 'beamsplitter ibs-wavelength-separator', 95: 'beamsplitter ibs-nonpolarizing',
    96: 'polarizer ibs-high-contrast', 100: 'catalog-mirror laser-line',
    101: 'catalog-mirror broadband', 102: 'catalog-mirror multiwavelength',
    103: 'catalog-mirror variable-reflectivity', 104: 'catalog-mirror output-coupler',
    105: 'catalog-mirror ultrafast-low-gdd', 106: 'beamsplitter wavelength-separator',
    107: 'catalog-mirror metal-coated', 111: 'catalog-lens plano-convex',
    113: 'catalog-lens plano-concave', 114: 'catalog-lens bi-convex', 115: 'catalog-lens bi-concave',
    116: 'cylindrical-lens plano-convex', 117: 'cylindrical-lens plano-concave',
    118: 'catalog-lens axicon', 119: 'asphere aspheric', 122: 'prism dispersing',
    123: 'prism right-angle', 124: 'prism retroreflector', 125: 'prism hr-retroreflector',
    128: 'window flat-parallel', 129: 'window wedged', 130: 'window curved',
    134: 'filter nd-absorptive', 135: 'filter bandpass', 136: 'filter circular-variable-nd',
    143: 'polarizer glan', 144: 'polarizer cube', 145: 'polarizer brewster-thin-film',
    147: 'polarizer ultrafast-thin-film', 151: 'catalog-lens motorized-beam-expander',
    153: 'catalog-lens high-power-motorized-beam-expander', 155: 'catalog-lens variable-beam-expander',
    156: 'catalog-lens fixed-beam-expander', 157: 'filter motorized-attenuator',
    158: 'filter advanced-motorized-attenuator', 159: 'filter manual-attenuator',
    160: 'filter oem-attenuator', 161: 'filter unpolarized-motorized-attenuator',
    163: 'optomechanics motorized-polarization-rotator', 164: 'optomechanics motorized-flipper',
    174: 'optomechanics translation-stage', 175: 'optomechanics kinematic-mount',
    177: 'optomechanics holder-system',
}


def opto_spec(page, row):
    row = re.sub(r'(?<=\d),(?=\d)', '.', row)
    if page in (111, 113, 114, 115, 116, 117, 119):
        if m := re.search(r'(?:^| )(-?\d+(?:\.\d+)?) mm$', row):
            f = float(m[1])
            if f and (f < 0) == (page in (113, 115, 117)):
                return dict(efl_mm=f)
    elif page in (96, 125, 145, 151, 153, 155, 156, 157, 158, 159, 160, 161):
        if m := re.search(r'(?:^| )(\d{3,4}(?:-\d{3,4})?(?: ?\+ ?\d{3,4}(?:-\d{3,4})?)?) nm$', row):
            if not row[:m.start()].endswith(('+', '-')):
                return spectral(m[1])
    elif page in (90, 91, 92, 93, 94, 95, 100, 101, 102, 105, 106):
        if m := re.search(r'(\d{3,4}(?:-\d{3,4})?(?:(?: nm)? ?\+ ?\d{3,4}-\d{3,4})*) nm.*? (\d+(?:-\d+)?)°$', row):
            spec = spectral(m[1].replace(' nm', '')) if page not in (94, 105, 106) else {}
            attrs = spec.setdefault('attributes', {})
            attrs['AOI_deg'] = float(m[2]) if m[2].isdigit() else m[2]
            if coating := re.search(r'(?:HR|AR/AR|PR\(|R[sp]?>).+?(?= \d+°$)', row):
                attrs['coating'] = coating[0]
            if page in (100, 101, 102):
                attrs['reflectance'] = row[m.end(1)+4:m.start(2)].strip()
            return spec
    elif page in (103, 104):
        if m := re.search(r'(\d+(?:\.\d+)?%)(?: ± [\d.]+% [\d-]+°)?$', row):
            return dict(attributes={'reflectance': m[1]})
    elif page in (107, 130):
        if m := re.search(r'([+-]?\d+ mm|Infinity)$', row):
            return dict(attributes={'ROC': m[1]})
    elif page == 118:
        if m := re.search(r'(\d+(?:\.\d+)?)°$', row):
            return dict(attributes={'angle_deg': float(m[1])})
    elif page == 122:
        if m := re.search(r'([\d.]+) mm ([\d.]+) mm ([\d.]+) mm$', row):
            return dict(thickness_mm=float(m[1]), attributes={'side_mm': float(m[2]), 'max_input_mm': float(m[3])})
    elif page == 123:
        if m := re.search(r' (Regular|Advanced)$', ' ' + row):
            return dict(attributes={'grade': m[1]})
    elif page == 124:
        if m := re.search(r'ø([\d.]+) mm ([\d.]+) mm$', row):
            return dict(diameter_mm=float(m[1]), height_mm=float(m[2]))
    elif page in (128, 129, 147):
        if m := re.search(r'(?:ø([\d.]+)|([\d.]+) ?x ?([\d.]+)) mm ([\d.]+) mm(?: (\S+(?: nm)?))?$', row):
            dims = dict(diameter_mm=float(m[1])) if m[1] else dict(width_mm=float(m[2]), height_mm=float(m[3]))
            if m[5]:
                dims['attributes'] = {'flatness' if page == 128 else 'wedge': m[5]}
            return dict(thickness_mm=float(m[4]), **dims)
    elif page == 134:
        if m := re.search(r'([\d.]+) ([\d.]+%)$', row):
            return dict(optical_density=float(m[1]), attributes={'transmission': m[2]})
    elif page == 135:
        if m := re.match(r'(\d+(?:\.\d+)?) nm (\S+%) (\d+) nm ', row):
            return dict(center_wavelength_nm=float(m[1]), bandwidth_nm=float(m[3]), attributes={'peak_transmission': m[2]})
    elif page == 136:
        if m := re.search(r'([\d.]+-[\d.]+) ([\d.]+% to [\d.]+%)$', row):
            return dict(attributes={'OD_range': m[1], 'visible_transmission': m[2]})
    elif page == 143:
        if m := re.search(r'ø([\d.]+) mm ([\d.]+) mm ([\d.]+) mm$', row):
            return dict(clear_aperture_mm=float(m[2]), attributes={'mount_diameter_mm': float(m[1]), 'mount_length_mm': float(m[3])})
    elif page == 144:
        if m := re.search(r'([\d.]+) x \1 x \1 mm$', row):
            return dict(width_mm=float(m[1]), height_mm=float(m[1]), length_mm=float(m[1]))
    elif page == 163:
        if m := re.search(r'(\d+) nm (L/[24]) ', row):
            return dict(center_wavelength_nm=float(m[1]), attributes={'retardation': m[2]})
    elif page in (164, 174, 175, 177):
        if re.search(r'\b(?:MF-|M-STAGE|VEX|XYIND-)', row):
            return dict(attributes={'description': row})


def opto_rows(page, text):
    if page not in TYPES or 'SKU' not in text:
        return
    category, subtype = TYPES[page].split()
    for line in text.splitlines():
        # The spherical tables have two independent SKU columns per line.
        for m in re.finditer(r'(.*?) (\d{4,5}) (?:Request|[\d,.]+ €)(?= |$)', ' '.join(line.split())):
            spec = opto_spec(page, m[1].strip())
            if spec:
                yield m[2], category, subtype, spec


def parts(root=ROOT):
    for vendor, filename, parse in [('optogama', OPTO, opto_rows), ('sill-optics', SILL, sill_rows)]:
        pdf = root / filename
        rows = {}
        conflicts = set()
        for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
            for sku, category, subtype, spec in parse(page, text):
                fields = category, subtype, spec
                if rows.setdefault(sku, (fields, page))[0] != fields:
                    conflicts.add(sku)
        for sku, ((category, subtype, spec), page) in rows.items():
            if sku in conflicts:
                continue
            name = 'Sill Optics' if vendor == 'sill-optics' else 'Optogama'
            label = subtype.replace('-', ' ')
            if category != 'optomechanics' and not subtype.endswith(('expander', 'attenuator')):
                label += ' ' + category.removeprefix('catalog-').replace('-', ' ')
            title = f'{name} {sku} {label}'
            part = make(pdf, page, sku, category, subtype, title, **spec)
            # Sill's catalog is hosted by distributor UNICE.
            yield part.model_copy(update={'vendor': vendor, 'id': f'{vendor}:{sku}'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = [checked(p) for p in parts()]
    if not args.dry_run:
        for record in records:
            store.save(record)
    print(Counter(p.vendor for p in records))

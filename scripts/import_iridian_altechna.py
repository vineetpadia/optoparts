"""Import printed product IDs only. The qPCR sheet lists filter names, not part numbers."""
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.schema import COMPONENT_CATEGORIES
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs'


def iridian(page, text):
    if page == 1 and 'Iridian Notch Filter Catalogue' in text:
        for line in text.splitlines():
            m = re.fullmatch(r'(\d+(?:\.\d+)?) (ZX\d{6}) (\d+) \$[\d,.]+ (ZX\d{6}) (\d+) \$[\d,.]+', ' '.join(line.split()))
            if m:
                for kind, sku, width in [('standard', m[2], m[3]), ('narrow', m[4], m[5])]:
                    yield sku, 'filter', 'notch', dict(center_wavelength_nm=float(m[1]), bandwidth_nm=float(width),
                                                       diameter_mm=25, attributes={'series': kind})
    if page != 2:
        return
    for block in text.strip().split('\n\n'):
        lines = block.splitlines()
        if len(lines) < 2 or not (m := re.fullmatch(r'Part Number (CSS\d{6})', lines[1])):
            continue
        def value(label):
            return next(line.removeprefix(label + ' ') for line in lines if line.startswith(label + ' '))

        attrs = {'thread': value('Filter Thread'), 'transmission_%': value('Transmission (%)'),
                 'substrate_thickness_mm': value('Substrate Thickness (mm)')}
        spec = dict(diameter_mm=float(value('Outer Diameter (mm)')), clear_aperture_mm=float(value('Clear Aperture CA (mm)')),
                    thickness_mm=float(attrs['substrate_thickness_mm'].split()[0]), attributes=attrs)
        if 'Long Pass' in lines[0]:
            kind = 'longpass'
            spec.update(cut_wavelength_nm=float(value('CutOn Wavelength (nm)')), material=value('Substrate'),
                        optical_density=float(value('Optical Density OD')))
            attrs.update(transmission_nm=value('Transmission Wavelength (nm)'), rejection_nm=value('Rejection Wavelength (nm)'),
                         surface_quality=value('Surface Quality'))
        else:
            kind = 'bandpass'
            spec.update(center_wavelength_nm=float(value('CWL (nm)')), bandwidth_nm=float(value('FWHM (nm)')))
            attrs.update(color=value('Color'), blocking_nm=value('Blocking Wavelength Range (nm)'))
            for od, band in re.findall(r'OD =([\d.]+) @ ([\d-]+)', block):
                attrs[f'OD_{band}_nm'] = float(od)
        yield m[1], 'filter', kind, spec


def wavelength(s):
    if '-' in s:
        return dict(wavelength_range_nm=tuple(map(float, s.split('-'))))
    return dict(center_wavelength_nm=float(s))


def altechna(page, text):
    lines = [' '.join(line.split()) for line in text.splitlines()]
    band = None  # merged cells within each table
    for i, line in enumerate(lines):
        if not line:
            continue
        fields = line.split()
        sku = fields[-1]
        if page in (7, 9) and re.fullmatch(r'1-OS-\d-\d{4}-\d-\[[A-Z0-9-]+\](?:-0-45)?', sku):
            wave, refl, material = fields[:3]
            spec = wavelength(wave)
            if page == 9:
                diameter, thickness = fields[3].lstrip('Ø').split('x')
                spec['thickness_mm'] = float(thickness)
            else:
                diameter = 25.4
            attrs = {'AOI_deg': '0-45' if sku.endswith('-0-45') else 45 if '/' in refl else 0}
            if '/' in refl:
                attrs['reflectance_s_%'], attrs['reflectance_p_%'] = refl.split('/')
            else:
                attrs['reflectance_%'] = refl
            yield sku, 'catalog-mirror', 'low-loss-HR' if page == 9 else 'HR-laser-line', dict(
                diameter_mm=float(diameter), material=material, attributes=attrs, **spec)
        elif page in (10, 11) and re.fullmatch(r'2-HC[A-Z45]+TFP-\d{4}-\d{4}', sku):
            wave, tp, rs, contrast, ls, lp, _ = fields
            attrs = {'AOI': 'Brewster' if page == 10 else '45°', 'Tp_%': tp, 'Rs_%': rs, 'Tp/Ts': contrast,
                     'typical_LIDT_s_J/cm2_10ns_10Hz': ls, 'typical_LIDT_p_J/cm2_10ns_10Hz': lp}
            yield sku, 'polarizer', 'thin-film', dict(attributes=attrs, **wavelength(wave))
        elif page == 12 and re.fullmatch(r'2-HPCB-[A-D]-\d{4}', sku):
            if '(centered @' in line:
                band = dict(**wavelength(fields[0]), center_wavelength_nm=float(fields[3].rstrip(')')))
            w, h, length = map(float, fields[-4].split('x'))
            yield sku, 'beamsplitter', 'cube-polarizing', dict(width_mm=w, height_mm=h, length_mm=length,
                attributes={'Rs_%': fields[-3], 'Tp_%': fields[-2]}, **band)
        elif page in (14, 15):
            if line.startswith('Typical items Ø'):
                diameter = float(fields[2][1:])
            for code in fields[1:]:
                if not (m := re.fullmatch(r'2-CPW-[A-Z0-9]+-L([24])-(\d{4})(?:-[SW])?', code)):
                    continue
                if page == 15:
                    # First column is blank at 266 nm; use layout positions, not token count.
                    diameter = 12.7 if text.splitlines()[i].index(code) < 60 else 25.4
                attrs = {'retardation': f'lambda/{m[1]}', 'clear_aperture_mm': '>8' if diameter == 12.7 else '>18'}
                yield code, 'catalog-waveplate', 'zero-order-air-spaced' if page == 14 else 'high-energy', dict(
                    diameter_mm=diameter, thickness_mm=6, material='crystalline quartz' if page == 14 else None,
                    attributes=attrs, **wavelength(fields[0]))
        elif 17 <= page <= 21 and re.fullmatch(r'PXP-(?:08|18)-(?:T-|R-|CL-|C-)?\d{4}', sku):
            config = ' '.join(fields[1:-3])
            if config.endswith(' Broadband'):
                config = config.removesuffix(' Broadband')
                fields[-3] = 'Broadband ' + fields[-3]
            if i + 1 < len(lines) and lines[i+1].startswith('+ '):
                config += ' ' + lines[i+1]
            attrs = {'configuration': config}
            if page == 21:
                attrs['Tmin-Tmax_p_%'], attrs['Tmin-Tmax_s_%'] = fields[-3:-1]
            else:
                attrs['optimization'] = fields[-3]
                attrs['Tmin-Tmax_s_%' if page == 20 else 'Tmin-Tmax_p_%'] = fields[-2]
            yield sku, 'filter', 'motorized-attenuator', dict(clear_aperture_mm=8 if page == 17 else 18,
                attributes=attrs, **wavelength(fields[0]))
        elif page == 22 and re.fullmatch(r'FBE-[\d.]+X?-\d{4}-\d{4}', sku):
            if len(fields) == 7:
                band = wavelength(fields[0])
            attrs = {'expansion': fields[-6], 'max_input_beam_diameter_mm_1/e²': float(fields[-5])}
            yield sku, 'catalog-lens', 'fixed-beam-expander', dict(diameter_mm=float(fields[-4][1:]),
                length_mm=float(fields[-2]), attributes=attrs, **band)
        elif page in (23, 24, 25) and re.fullmatch(r'[VM]BE-[\d.X-]+(?:B(?:-2M)?|v\.3\.4\.3)', sku):
            if page == 25:
                band = wavelength(fields[1])
                attrs = {'expansion': fields[0], 'LIDT_J/cm2_10ns_100Hz': fields[-2]}
            else:
                if len(fields) == 6:
                    band = wavelength(fields[0])
                attrs = {'expansion': fields[-5]}
            for row in lines[i:]:
                if not (m := re.search(r'([\d.]+)[xX] - Ø?([\d.]+)', row)) or (row != line and 'BE-' in row):
                    break
                attrs[f'max_input_beam_diameter_{m[1]}x_mm'] = float(m[2])
            yield sku, 'catalog-lens', 'motorized-beam-expander' if page == 25 else 'variable-beam-expander', dict(attributes=attrs, **band)
        elif page == 26 and re.fullmatch(r'SD-\d{3}-\d{2}-VC-RS-M', sku):
            yield sku, 'optomechanics', 'mirror-mount', dict(height_mm=float(fields[2]), width_mm=float(fields[4]),
                length_mm=float(fields[6]), attributes={'optic_diameter_mm': float(fields[0]), 'optic_thickness_mm': float(fields[1])})


def parts(pdf, parser):
    seen = {}
    for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
        for sku, category, subtype, spec in parser(page, text):
            if category not in COMPONENT_CATEGORIES:
                continue
            if sku in seen:
                if seen[sku] != (category, subtype, spec):
                    raise ValueError(f'conflicting specifications: {sku}')
                continue
            seen[sku] = category, subtype, spec
            label = subtype.replace('-', ' ')
            if category in ('catalog-mirror', 'catalog-waveplate', 'beamsplitter', 'polarizer') or subtype in ('notch', 'bandpass', 'longpass'):
                label += ' ' + category.removeprefix('catalog-')
            title = f'{label} {sku}'
            yield make(pdf, page, sku, category, subtype, title, **spec)


if __name__ == '__main__':
    for vendor, parser in [('iridian', iridian), ('altechna', altechna)]:
        records = [p for path in sorted((ROOT / vendor).glob('*.pdf.txt')) for p in parts(path.with_suffix(''), parser)]
        for record in records:
            store.save(checked(record))
        print(vendor, len(records), Counter(p.category for p in records))

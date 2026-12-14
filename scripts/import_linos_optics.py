"""LINOS plano, mirror and polarization tables. Only literal order rows, not options."""
from pathlib import Path
import re

from optoparts.importers._catalog import make, run

PDF = Path('.cache/catalogs/linos/105976.pdf')


def dimensions(size, thickness=None):
    spec = {}
    if 'x' in size:
        spec['width_mm'], spec['length_mm'] = map(float, size.split('x'))
    else:
        spec['diameter_mm'] = float(size)
    if thickness is not None:
        spec['thickness_mm'] = float(thickness)
    return spec


def band(text):
    return tuple(map(float, text.split('-')))


def plate(page, row):
    cells = row.removeprefix('Elliptical ').lstrip('Ø ').split()
    size, thick = cells[:2]
    attrs = {}
    if page <= 303:
        kind = 'plane-plate'
        if page == 303:
            kind = 'brewster-plate' if 'x' in size else 'shear-plate'
        material = 'N-BK7' if page == 300 or kind == 'shear-plate' else 'fused silica'
        if kind == 'shear-plate':
            attrs.update(rd_max_mm=float(thick), wedge_angle=cells[-1])
            thick = None
        elif kind == 'brewster-plate':
            attrs.update(flatness_both_surfaces_lambda=cells[-4], parallelism=cells[-2])
        else:
            attrs['wedge_angle'] = cells[-1]
            key = 'flatness_one_surface_lambda' if page == 302 else 'flatness_both_surfaces_lambda'
            attrs[key] = cells[-2] if 'x' in size and page != 302 else cells[3]
        if row.startswith('Elliptical'):
            attrs['shape'] = 'elliptical'
        return 'window', kind, material, dict(dimensions(size, thick), material=material, attributes=attrs)
    if page == 330:
        return 'window', 'ground-glass', 'Diffuser', dict(dimensions(size, cells[-1]), material=' '.join(cells[1:-1]))
    label = {323: 'UV', 324: 'VIS-NIR', 325: 'VIS-NIR', 326: 'NIR', 327: 'IR', 328: ''}[page]
    spec = dimensions(size, thick)
    if page in (323, 325) and row.startswith('Ø') and 'x' in size:
        attrs['shape'] = 'elliptical'
    if page == 323:
        attrs['ratio_R_T'] = next(c for c in cells if ':' in c)
        if size == '22x31':  # separate footnote marker in the size column
            spec['thickness_mm'] = float(cells[2])
    elif page == 328:
        attrs.update(transmission_percent=float(cells[2]), reflection_percent=float(cells[3]))
    if page in (324, 326, 327, 328):
        spec['material'] = 'N-BK7'
    spec['wavelength_range_nm'] = {323: (248, 400), 324: (450, 1000), 326: (700, 1200),
                                   327: (1250, 1650)}.get(page)
    return 'beamsplitter', 'plate', label, dict(spec, attributes=attrs)


def prism(page, row):
    size, rest = row.split(' ', 1)
    a, h = map(float, size.split('x'))
    kind = {304: 'right-angle', 305: 'right-angle-coated', 306: 'porro' if size == '36x15' else 'penta',
            307: 'equilateral'}[page]
    spec = dict(height_mm=h)
    if kind == 'porro':
        spec['attributes'] = {'s_mm': a}
    else:
        spec['length_mm'] = a
        spec['material'] = rest.split(' -')[0] if page in (304, 307) else 'N-BK7'
    if page == 305:
        spec['attributes'] = dict(coating='silver and anti-reflection', flatness_hypotenuse_lambda=rest.split()[-2])
    return 'prism', kind, size + ' mm', spec


def filters(page, row):
    attrs = {}
    if page in (313, 314, 317, 318, 319):
        size = row.split()[-1].removeprefix('Ø=').lower()
        if page in (313, 314):
            return 'filter', 'color', row.split()[0], dimensions(size, 1.1)
        # Two independently headed tables on each page; select by heading in parts().
        name = row.rsplit(' ', 1)[0]
        kind = {'CALFLEX X': 'nir-blocking', 'UV-B': 'uv-blocking', 'KS 93/45°': 'cold'}.get(name, 'heat-protection')
        category = 'catalog-mirror' if kind == 'cold' else 'filter'
        return category, kind, name, dimensions(size, 1.8 if name == 'CALFLEX B1/K1' else 1.1)
    if row.startswith('Neutral wedge'):
        w, l, t = map(float, row.split()[-2].split('x'))
        return 'filter', 'neutral-wedge', '', dict(width_mm=w, length_mm=l, thickness_mm=t)
    mounted = 'Mount' in row
    attrs['mounted'] = mounted
    spec = dict(attributes=attrs)
    if mounted:
        mount, row = row.split(' mm ')
        value = float(mount.split()[-1])
        if 'clear' in mount:
            spec['clear_aperture_mm'] = value
        else:
            attrs['mount_outer_diameter_mm'] = value
    cells = row.removeprefix('- ').split()
    if page == 315:
        d, transmission, _, od, tol = cells
        attrs.update(transmission_percent=float(transmission), optical_density_tolerance=tol)
        spec.update(dimensions(d, 2), optical_density=float(od))
        return 'filter', 'neutral-density', f'OD {od}', spec
    kind = 'colored-glass'
    if page == 316:
        label, data = row.removeprefix('- ').split(' Ø ')
        d, t, limits, coeff = data.split()
        attrs['max_transmission_range_nm'] = limits
        kind = 'heat-protection'
    elif page == 311:
        label, d, t, coeff, edge = row.removeprefix('- ').rsplit(' ', 4)
        spec['cut_wavelength_nm'] = float(edge)
        label = label.split(',')[0]
    else:
        label, d, t = cells[:3]
        coeff = cells[-1]
        attrs['peak_transmission_wavelength_nm'] = float(cells[-3 if page == 310 else -2])
    attrs['reflection_coefficient_P'] = float(coeff)
    spec.update(dimensions(d, t))
    return 'filter', kind, label, spec


def cube(page, row):
    cells = row.split()
    category, kind = 'beamsplitter', 'cube'
    spec = {}
    if page <= 322:
        label = {320: 'UV', 321: 'VIS', 322: 'NIR'}[page]
        side = cells[-4]  # diagram labels in left margin on p.322
        if page != 320:
            spec['material'] = 'N-BK7'
    elif page == 395:
        kind = 'cube-polarizing'
        label = re.search(r'(\d+-\d+)nm', row)[1]
        spec['wavelength_range_nm'] = band(label)
        label += ' nm'
        side = cells[-10]
        spec['attributes'] = dict(extinction_Tp_Ts=''.join(cells[-6:-3]), extinction_Rs_Rp=''.join(cells[-3:]))
    elif page == 397:
        category, kind = 'polarizer', 'thin-film'
        side, limits, _, _ = cells
        spec['wavelength_range_nm'] = band(limits)
        label = limits + ' nm'
    else:
        kind = 'cube-polarizing-contacted'
        side = cells[2]
        label = ' '.join(cells[:2])
        spec.update(center_wavelength_nm=float(cells[3]), attributes=dict(reflection=cells[4], extinction_Tp_Ts=cells[5]))
    spec.update(width_mm=float(side), height_mm=float(side), length_mm=float(side))
    return category, kind, label, spec


def mirror(page, row):
    attrs = {}
    cells = row.replace('± ', '±').split()
    kind = 'plane'
    if row.startswith('Laser Mirror'):
        label, material, data = row.removeprefix('Laser Mirror ').split('; ')
        size = data.removeprefix('D=').split()[0]
        t = re.search(r' ([\d.]+)(?: (?:fused silica|tempered glass))?$', data, re.I)[1]
        spec = dict(dimensions(size, t), material=material)
        if 'elliptical' in data:
            attrs['shape'] = 'elliptical'
        if label == 'DLHS353':
            spec['wavelength_range_nm'] = (351, 355)
        elif '-' in label:
            spec['wavelength_range_nm'] = band(re.search(r'\d+-\d+', label)[0])
            if page == 354:
                attrs['range_AOI_deg'] = 45
        else:
            spec['center_wavelength_nm'] = float(label.removeprefix('DLHS'))
    elif page in (355, 356):
        label = cells[2].rstrip(';')
        spec = dimensions(*cells[-2:])
    elif page == 357:
        label = cells[0]
        spec = dimensions(cells[-1].removeprefix('Ø='))
    elif page == 358:
        # Penultimate SKU is a matching asphere, not the mirror.
        mounted = cells[0] == 'Í'
        if mounted:
            cells.pop(0)
        kind, label = 'concave', 'Illumination'
        spec = dict(efl_mm=float(cells[0]), diameter_mm=float(cells[1]))
        attrs.update(mounted=mounted, matching_asphere=cells[-1], Rm_mm=float(cells[-4]))
        if mounted:
            attrs['mount_outer_diameter_mm'] = float(cells[2])
            spec['clear_aperture_mm'] = float(cells[-5])
        return 'catalog-mirror', kind, label, dict(spec, attributes=attrs)
    else:
        i = next(i for i, c in enumerate(cells) if c.startswith('±'))
        spec = dimensions(*cells[i-2:i])
        attrs['flatness_lambda'] = cells[-1]
        if page in (339, 340, 345) or 'elliptical' in row:
            attrs['shape'] = 'elliptical'
        label = 'Gold RAU-E' if page == 334 else 'Silver'
        if page >= 341:
            label = 'RAL UV' if 'UV-Coating' in row else 'RAL'
            spec['wavelength_range_nm'] = (220, 3000) if label == 'RAL UV' else (380, 10000)
    attrs['coating'] = label
    return 'catalog-mirror', kind, label, dict(spec, attributes=attrs)


def polarization(page, row):
    cells = row.split()
    if page <= 394:
        if 'x' in cells[0]:
            length, width = map(float, cells[0].split('x'))
            return 'polarizer', 'brewster', '', dict(length_mm=length, width_mm=width, material='fused silica',
                                                     thickness_mm=float(cells[1]))
        kind = {392: 'glan-taylor', 393: 'glan-thompson', 394: 'rochon'}[page]
        attrs = dict(mount_outer_diameter_mm=float(cells[-4]), mount_length_mm=float(cells[-3]),
                     material_class=' '.join(cells[1:-4]), extinction_two_thirds_aperture=cells[-1 if page == 394 else -2])
        return 'polarizer', kind, '', dict(clear_aperture_mm=float(cells[0]), attributes=attrs)
    if page >= 403:
        if row.startswith('Polarization filter 80'):
            return 'polarizer', 'rotary', 'Filter 80', dict(clear_aperture_mm=78, thickness_mm=2.6)
        spec = dimensions(cells[1]) if cells[0] == 'no' else dict(clear_aperture_mm=21.4 if cells[0] == 'Mount' else 30,
                                                                   attributes={'mount': row})
        if page == 403:
            return 'polarizer', 'linear', 'VIS 4 K', spec
        return 'catalog-waveplate', 'retardation-sheet', 'λ/4', dict(spec, thickness_mm=0.3, wavelength_range_nm=(480, 640))
    mounted = cells[0] == 'yes'
    attrs = dict(mounted=mounted)
    spec = dict(attributes=attrs)
    if page == 401:
        _, form, d, phase, wavelength, clear, outer = cells
        kind = 'retardation-plate'
        attrs.update(form=form, order='zero' if form == 'D' else 'multiple')
        spec['material'] = 'quartz'
        spec.update(diameter_mm=float(d), center_wavelength_nm=float(wavelength))
        if mounted:
            spec['clear_aperture_mm'] = float(clear)
            attrs['mount_outer_diameter_mm'] = float(outer)
    else:
        kind = 'achromatic-retarder'
        phase, wavelength = cells[1:3]
        spec.update(wavelength_range_nm=band(wavelength), thickness_mm=float(cells[5]))
        if mounted:
            spec['clear_aperture_mm'] = float(cells[4])
            attrs['mount_outer_diameter_mm'] = float(cells[6])
        else:
            spec['diameter_mm'] = float(cells[3])
    attrs['retardation'] = phase
    return 'catalog-waveplate', kind, f'{phase} {wavelength} nm', spec


TABLES = [(plate, (*range(300, 304), *range(323, 329), 330)), (prism, range(304, 308)),
          (filters, (*range(308, 312), *range(313, 320))), (cube, (320, 321, 322, 395, 397, 398)),
          (mirror, (*range(334, 342), 343, *range(345, 359))), (polarization, (392, 393, 394, 401, 402, 403, 404))]


def parts(pdf=PDF):
    pages = pdf.with_suffix('.pdf.txt').read_text().replace('\u200b', '').split('\f')
    for parser, numbers in TABLES:
        for page in numbers:
            heading = None
            for line in pages[page-1].splitlines():
                row = ' '.join(line.split()).replace(' x ', 'x').replace('Ø = ', 'Ø=')
                if not re.search(r' G\d{9}$', row):
                    if 317 <= page <= 319:
                        for name in ('CALFLEXTM B1/K1', 'CALFLEXTM 3000 SP', 'CALFLEXTM C', 'CALFLEXTM X',
                                     'KS 93 / 45°', 'UV-B'):
                            if name in row:
                                heading = name.replace('TM', '').replace(' / ', '/')
                    continue
                data, sku = row.rsplit(' ', 1)
                if 317 <= page <= 319:
                    data = heading + ' ' + data
                category, kind, label, spec = parser(page, data)
                attrs = spec.get('attributes', {})
                if 'form' in attrs:
                    label += ' type ' + attrs['form']
                suffix = '' if category in ('window', 'catalog-waveplate') else category.removeprefix('catalog-')
                title = f"{label} {kind.replace('-', ' ')} {suffix}".strip()
                if 'diameter_mm' in spec:
                    title += f", Ø{spec['diameter_mm']:g} mm"
                elif 'width_mm' in spec:
                    title += f", {spec['width_mm']:g}×{spec['length_mm']:g} mm"
                elif 'clear_aperture_mm' in spec:
                    title += f", clear Ø{spec['clear_aperture_mm']:g} mm"
                if 'mounted' in attrs:
                    title += ', mounted' if attrs['mounted'] else ', unmounted'
                part = make(pdf, page, sku, category, kind, title, **spec)
                # DT/ND thickness and S/D construction are on the preceding pages.
                if page in (313, 315, 401):
                    source = part.sources[0]
                    part.sources.append(source.model_copy(update={
                        'url': source.url.split('#')[0] + f'#page={page-1}',
                        'note': f'{pdf.name}, PDF page {page-1}, family specifications'}))
                yield part


if __name__ == '__main__':
    run('linos-optics', parts(), None)

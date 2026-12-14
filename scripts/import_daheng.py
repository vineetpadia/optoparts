"""Selected rows and dimensioned drawings from China Daheng Optics (2012)."""
import hashlib
import re
from pathlib import Path

from optoparts.importers._catalog import make, run

PDF = Path(__file__).resolve().parents[1] / '.cache/catalogs/daheng/China%20Daheng%20Optics%20catalog%202012.pdf'
SHA256 = '377e466bc74a4d42ca960221541ca17d43c5cf31d3e3f98e86feb7bfa61fa038'

# Rendered tables: pdftotext loses digits (notably 9) from the wavelength
# and percentage columns. Each row lists the printed SKUs in size order.
SPLITTERS = {
    121: ('cube', {}, '''
488 GCC-401001 GCC-401002
532 GCC-401011 GCC-401012
632.8 GCC-401021 GCC-401022
670 GCC-401031 GCC-401032
780 GCC-401041 GCC-401042
1064 GCC-401051 GCC-401052
1310 GCC-401061 GCC-401062'''),
    123: ('cube', {}, '''
450-650 GCC-401101 GCC-401102
650-900 GCC-401111 GCC-401112
900-1200 GCC-401131 GCC-401132
1200-1600 GCC-401141 GCC-401142'''),
    125: ('cube-polarizing', {'Tp_%': 96, 'Rs_%': 99.9}, '''
441.6 GCC-402002 GCC-402003
488 GCC-402012 GCC-402013
532 GCC-402022 GCC-402023
633 GCC-402032 GCC-402033
830 GCC-402042 GCC-402043
1064 GCC-402052 GCC-402053
1310 GCC-402061'''),
    127: ('cube-polarizing', {'Tp_%': 95, 'Rs_%': 99.8}, '''
450-650 GCC-402102 GCC-402103 GCC-402104
650-900 GCC-402111 GCC-402112
900-1200 GCC-402121 GCC-402122
1200-1600 GCC-402131 GCC-402132'''),
    129: ('cube-nonpolarizing', {}, '''
488 GCC-403001 GCC-403002
532 GCC-403011 GCC-403012
632.8 GCC-403021 GCC-403022
670 GCC-403031 GCC-403032
780 GCC-403041 GCC-403042
1064 GCC-403051 GCC-403052'''),
    131: ('cube-nonpolarizing', {}, '''
450-650 GCC-403101 GCC-403102
650-900 GCC-403111 GCC-403112
900-1200 GCC-403121 GCC-403122
1200-1600 GCC-403131 GCC-403132'''),
    133: ('plate', {}, '''
488 GCC-411001 GCC-411002
532 GCC-411011 GCC-411012
632.8 GCC-411021 GCC-411022
670 GCC-411031 GCC-411032
780 GCC-411041 GCC-411042
1064 GCC-411051 GCC-411052
1310 GCC-411061 GCC-411062
1550 GCC-411071 GCC-411072'''),
    135: ('plate', {}, '''
450-650 GCC-411101 GCC-411102 GCC-411103
650-900 GCC-411111 GCC-411112 GCC-411113
900-1200 GCC-411121 GCC-411122 GCC-411123
1200-1600 GCC-411131 GCC-411132 GCC-411133'''),
}


# Table headings, not assumed variants or inferred coating suffixes.
LENSES = {
    12: ('plano-convex', 'BK7'), 13: ('plano-convex', 'BK7'), 14: ('plano-convex', 'BK7'),
    16: ('bi-convex', 'BK7'), 18: ('plano-concave', 'BK7'), 20: ('bi-concave', 'BK7'),
    22: ('meniscus', 'BK7'), 24: ('positive-achromatic-doublet', None),
    26: ('negative-achromatic-doublet', None), 28: ('plano-convex', 'fused silica'),
    30: ('plano-concave', 'fused silica'), 32: ('plano-convex', 'calcium fluoride'),
    34: ('plano-convex', 'zinc selenide'), 36: ('plano-convex', 'germanium'),
}


def decode_table(text):
    # In the embedded shifted font, even '9' (U+001C) is treated as a line
    # break by splitlines(). Restore numeric cells *before* tokenizing.
    text = text.replace('*&&+\x10', 'GCCH-').replace('*&&\x10', 'GCC-')
    return text.translate({i: i + 29 for i in range(16, 29)} | {3: 32, 8: 37})


def parts(pdf=PDF):
    if hashlib.sha256(pdf.read_bytes()).hexdigest() != SHA256:
        raise ValueError('Review transcriptions against this PDF revision before importing')
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')

    def rows(page, pattern):
        # Exclude photo/drawing labels above the ordering table.
        for line in pages[page - 1].split('Part No.')[-1].splitlines():
            cells = line.split()
            if cells and re.fullmatch(pattern, cells[0]):
                yield cells

    def record(page, sku, category, subtype, title, drawing=None, **spec):
        part = make(pdf, page, sku, category, subtype, f'{sku} {title}', **spec)
        if drawing:
            source = part.sources[0]
            part.sources.append(source.model_copy(update={
                'url': f"{source.url.split('#')[0]}#page={drawing}",
                'note': f'{pdf.name}, PDF page {drawing}: series drawing/specifications'}))
        return part

    def table_rows(page, pattern):
        for line in decode_table(pages[page - 1]).splitlines():
            cells = line.split()
            if len(cells) > 1 and re.fullmatch(pattern, cells[0]):
                yield cells

    for page, (kind, glass) in LENSES.items():
        for sku, *values in table_rows(page, r'GCL-01\d{4}B?'):
            # The PDF itself has shifted columns for 122-129 (e.g. Te=115
            # for a 76.2 mm plano-convex lens). Don't reconstruct those rows.
            if 'GCL-010122' <= sku <= 'GCL-010129':
                continue
            dia, focal, back, center, edge = values
            yield record(page, sku, 'catalog-lens', kind,
                         f'{kind.replace("-", " ")} lens, {dia} mm, f={focal} mm', material=glass,
                         diameter_mm=float(dia), efl_mm=float(focal), thickness_mm=float(center),
                         attributes=dict(back_focal_length_mm=float(back), edge_thickness_mm=float(edge)))

    for dia, standard, precision in table_rows(40, r'\d+\.\d+'):
        for sku, tolerance in ((standard, "±3'"), (precision, '±30"')):
            yield record(40, sku, 'prism', 'right-angle', f'BK7 right-angle prism, {dia} mm',
                         material='BK7', attributes=dict(a_b_c_mm=float(dia), angle_tolerance=tolerance))
    for page, kind, glass in [(41, 'right-angle', 'fused silica'), (42, 'equilateral', 'SF11')]:
        for sku, size in rows(page, r'GCL-03\d{4}'):
            yield record(page, sku, 'prism', kind, f'{glass} {kind} prism, {size} mm',
                         material=glass, attributes=dict(a_b_c_mm=float(size)))
    for sku, size, d, angle, tol in rows(44, r'GCL-0302\d{2}'):
        yield record(44, sku, 'prism', 'penta', f'Penta prism, {size} mm',
                     attributes=dict(a_b_c_mm=float(size), d_mm=float(d), total_deviation=angle + tol))
    for sku, ab, c, d, h in rows(45, r'GCL-0303\d{2}'):
        yield record(45, sku, 'prism', 'reflection', f'45° reflection prism, {ab} mm', height_mm=float(h),
                     attributes=dict(a_b_mm=float(ab), c_mm=float(c), d_mm=float(d), deviation_deg=45))
    for sku, a, b, angle, tol in rows(46, r'GCL-0304\d{2}B?'):
        yield record(46, sku, 'prism', 'right-angle-roof', f'Right-angle roof prism, {a} mm',
                     attributes=dict(a_mm=float(a), b_mm=float(b), roof_angle=angle + '°' + tol))
    for sku, dia, h, angle, tol in rows(48, r'GCL-0305\d{2}'):
        yield record(48, sku, 'prism', 'corner-cube', f'Corner cube prism, {dia} mm',
                     diameter_mm=float(dia), height_mm=float(h), attributes=dict(beam_deviation=angle + tol))
    for sku, a, b, c in rows(49, r'GCL-0306\d{2}'):
        yield record(49, sku, 'prism', 'dove', f'Dove prism, {a} mm',
                     attributes=dict(a_mm=float(a), b_mm=float(b), c_mm=float(c)))
    for sku, dia, angle in rows(50, r'GCL-04\d{4}'):
        yield record(50, sku, 'prism', 'wedge', f'{angle}° wedge prism, {dia} mm',
                     diameter_mm=float(dia), attributes=dict(wedge_angle_deg=float(angle)))
    for sku, dims, center, focal in rows(55, r'GCL-1101\d{2}'):
        w, h = map(float, dims.split('x'))
        yield record(55, sku, 'cylindrical-lens', 'plano-convex', f'Cylindrical lens, {dims} mm',
                     width_mm=w, height_mm=h, thickness_mm=float(center), efl_mm=float(focal))
    for page, kind in [(56, 'plano-convex'), (57, 'plano-concave')]:
        for sku, dia, focal, back, center in rows(page, r'GCL-11\d{4}'):
            yield record(page, sku, 'cylindrical-lens', kind, f'{kind} cylinder lens, f={focal} mm',
                         diameter_mm=float(dia), efl_mm=float(focal), thickness_mm=float(center),
                         attributes=dict(back_focal_length_mm=float(back)))
    for sku, dia, length in rows(58, r'GCL-1105\d{2}'):
        yield record(58, sku, 'cylindrical-lens', 'rod', f'Rod lens, {dia} mm',
                     diameter_mm=float(dia), length_mm=float(length))
    for page, glass in [(60, 'sapphire'), (61, 'fused silica'), (62, 'calcium fluoride')]:
        for sku, dia, depth in rows(page, r'GCL-12\d{4}'):
            yield record(page, sku, 'window', 'round', f'{glass} window, {dia} mm',
                         material=glass, diameter_mm=float(dia), thickness_mm=float(depth))
    for sku, aperture, five, ten, fifteen in rows(73, r'GCL-0711\d{2}'):
        yield record(73, sku, 'polarizer', 'wollaston', f'Wollaston prism, {aperture} mm aperture',
                     attributes=dict(clear_aperture_mm=aperture, housing_5deg_mm=five,
                                     housing_10deg_mm=ten, housing_15deg_mm=fifteen))

    yield from coated_optics(table_rows, record)
    yield from imaging(table_rows, record)

    for page, (kind, attrs, table) in SPLITTERS.items():
        # Some 1310 nm rows use a shifted font even for the SKU.
        text = pages[page - 1]
        decoded = re.sub(r'\*&&\x10[\x13-\x1c]{6}',
                         lambda m: ''.join(chr(ord(c) + 29) for c in m[0]), text)
        if re.findall(r'GCC-\d{6}', decoded) != re.findall(r'GCC-\d{6}', table):
            raise ValueError(f'Check beamsplitter SKU transcription on page {page}')
        for line in table.strip().splitlines():
            band, *skus = line.split()
            spectrum = (dict(wavelength_range_nm=tuple(map(float, band.split('-')))) if '-' in band
                        else dict(center_wavelength_nm=float(band)))
            sizes = (12.7, 25.4)
            if page == 125 and band == '1310':
                sizes = (5,)
            elif page == 127 and band == '450-650':
                sizes = (12.7, 25.4, 50.8)
            elif page == 135:
                sizes = (12.7, 25.4, 50)
            for sku, size in zip(skus, sizes, strict=True):
                dims = (dict(diameter_mm=size) if kind == 'plate' else
                        dict(width_mm=size, height_mm=size, length_mm=size))
                yield record(page, sku, 'beamsplitter', kind,
                             f"{kind.replace('-', ' ')} beamsplitter, {band} nm, {size} mm",
                             attributes=attrs, **spectrum, **dims)

    for quarter, half, wave in rows(67, r'GCL-0604\d{2}'):
        for sku, retardation in [(quarter, 'lambda/4'), (half, 'lambda/2')]:
            yield record(67, sku, 'catalog-waveplate', 'zero-order',
                         f'Zero-order {retardation} waveplate, {wave} nm', diameter_mm=25.4,
                         center_wavelength_nm=float(wave), material='crystalline quartz',
                         attributes=dict(retardation=retardation, retardation_accuracy='lambda/300', coating='uncoated'))
    for page in (68, 69):
        for sku, diameter, fraction, wave in rows(page, r'GCL-0606\d{2}'):
            retardation = {'1/4': 'lambda/4', '1/2': 'lambda/2'}[fraction]
            yield record(page, sku, 'catalog-waveplate', 'multiple-order',
                         f'Multiple-order {retardation} waveplate, {wave} nm', diameter_mm=float(diameter),
                         center_wavelength_nm=float(wave), material='quartz', attributes=dict(retardation=retardation))
    for sku, aperture, dims in rows(71, r'GCL-0702\d{2}'):
        yield record(71, sku, 'polarizer', 'glan-taylor', f'Glan-Taylor prism, {aperture} mm aperture',
                     drawing=70, clear_aperture_mm=float(aperture), wavelength_range_nm=(220, 2500),
                     attributes=dict(approx_dimensions_mm=dims, extinction_ratio='>100000:1'))

    def mech(page, sku, kind, title, **spec):
        return record(page, sku, 'optomechanics', kind, title, **spec)

    for sku, thread, lo, hi, axis, depth, outer, weight in rows(170, r'GCM-04\d{2}M'):
        yield mech(170, sku, 'adjustable-lens-holder', f'Self-centering lens holder, {lo}-{hi} mm',
                   diameter_mm=float(outer), thickness_mm=float(depth),
                   attributes=dict(optic_diameter_min_mm=float(lo), optic_diameter_max_mm=float(hi),
                                   optical_axis_height_mm=float(axis), post_thread=thread,
                                   post_thread_gender='female', weight_g=float(weight)))
    for sku, optic, outer, weight, depth, ca in rows(173, r'GCM-0811\d{2}M'):
        yield mech(173, sku, 'optic-mount', f'Lens/mirror mount, {optic} mm', drawing=172,
                   diameter_mm=float(outer), thickness_mm=float(depth), clear_aperture_mm=float(ca),
                   attributes=dict(optic_diameter_mm=float(optic), post_thread='M4',
                                   post_thread_gender='female', weight_g=float(weight)))
    for sku, outer, bore, axis, optic, depth, *weight in rows(203, r'GCM-090\dM'):
        yield mech(203, sku, 'polarizer-holder', f'Polarizer/waveplate holder, {optic} mm',
                   diameter_mm=float(outer[1:]), thickness_mm=float(depth),
                   attributes=dict(optic_diameter_mm=float(optic[1:]), bore_diameter_mm=float(bore[1:]),
                                   optical_axis_height_mm=float(axis), post_thread='M4', post_thread_gender='female'))

    # H excludes the projecting studs; no clamped insertion range is specified.
    for sku, height, weight in rows(262, r'GCM-0301[01]\dM'):
        ends = (dict(top_thread='M4', top_thread_gender='female', bottom_thread='M6', bottom_thread_gender='female')
                if sku.startswith('GCM-03010') else
                dict(stud='M4', stud_gender='male', stud_projection_mm=4, bottom_thread='M6',
                     bottom_thread_gender='male', bottom_thread_projection_mm=6))
        yield mech(262, sku, 'post', f'12.7 mm post, H={height} mm', drawing=261, diameter_mm=12.7,
                   length_mm=float(height), material='stainless steel', attributes=dict(weight_g=float(weight), **ends))
    for sku, height, weight in rows(263, r'GCM-0303\d{2}M'):
        yield mech(263, sku, 'post-holder', f'12.7 mm post holder, H={height} mm', drawing=262,
                   diameter_mm=25.4, height_mm=float(height), attributes=dict(post_diameter_mm=12.7,
                   base_thread='M6', base_thread_gender='male', base_thread_projection_mm=6, weight_g=float(weight)))
    for sku, thickness, dims, weight in rows(281, r'GCM-530[1-6]M'):
        length, width = map(float, dims.split('x'))
        drawing = {'1': 279, '2': 279, '3': 280, '4': 280, '5': 280, '6': None}[sku[-2]]
        # 5304 has a counterbore, not an M6 tap. No table fasteners are specified.
        holes = (dict(clearance_hole_diameter_mm=6.5, counterbore_depth_mm=5) if sku == 'GCM-5304M'
                 else dict(top_thread='M6', top_thread_gender='female'))
        yield mech(281, sku, 'base', f'Post base, {dims} mm', drawing=drawing, length_mm=length,
                   width_mm=width, thickness_mm=float(thickness), attributes=dict(weight_g=float(weight), **holes))
    for sku, dims, weight in rows(298, r'GCM-30\d{2}M'):
        width, length, thickness = map(float, dims.split('x'))
        yield mech(298, sku, 'optical-breadboard', f'Optical breadboard, {dims} mm', width_mm=width,
                   length_mm=length, thickness_mm=thickness, attributes=dict(hole_thread='M6',
                   hole_thread_gender='female', hole_spacing_mm=25, weight_g=float(weight)))


    yield from mechanics(table_rows, rows, mech)


def face(size):
    if 'x' in size:
        width, height = map(float, size.split('x'))
        return dict(width_mm=width, height_mm=height)
    return dict(diameter_mm=float(size))


def band(value):
    return tuple(map(float, value.split('-')))


def coated_optics(rows, record):
    # Verified against the rendered tables. Ignore plot captions (including
    # repeated SKUs), and keep dual laser lines separate from passbands.
    kinds = {79: 'laser-line-dielectric', 81: 'broadband-dielectric', 82: 'dual-wavelength',
             84: 'high-power-laser-line', 86: 'high-power-broadband', 87: 'uv-dielectric',
             88: 'nd-yag-uv', 89: 'argon-ion', 90: 'dual-wavelength'}
    for page, kind in kinds.items():
        for sku, wave, *rest, dia in rows(page, r'GCCH?-10\d{4}'):
            if not re.fullmatch(r'\d+(?:\.\d+)?', dia):
                continue
            attrs, spec = {}, {}
            if page in (82, 90):
                attrs.update(wavelengths_nm='532 & 1064')
            elif page == 86:
                spec.update(wavelength_range_nm=band(rest[0].split('#')[1].removesuffix('QP')))
            elif '-' in wave:
                spec.update(wavelength_range_nm=band(wave))
            else:
                spec.update(center_wavelength_nm=float(wave))
            if page in (79, 82):
                spec.update(material='BK7', thickness_mm=4)
            if page in (87, 88, 89, 90):
                spec.update(material='UV grade fused silica', thickness_mm=6)
            if page == 84:
                attrs['incidence_deg'] = int(rest[1][:-1])
            if page == 88:
                attrs['incidence_deg'] = int(rest[-1][:-1])
                spec.update(wavelength_range_nm=band(rest[0]))
            yield record(page, sku, 'catalog-mirror', kind, f'{kind} mirror, {dia} mm',
                         diameter_mm=float(dia), attributes=attrs, **spec)
    for page, kind in [(92, 'enhanced-aluminum'), (94, 'protected-silver'), (98, 'protected-gold')]:
        for sku, *dims, depth in rows(page, r'GCC-102\d{3}'):
            size = ''.join(dims).replace('[', 'x')
            yield record(page, sku, 'catalog-mirror', kind, f'{kind} mirror, {size} mm',
                         thickness_mm=float(depth), **face(size))
    for sku, dia, focal, edge in rows(96, r'GCC-1022\d{2}'):
        yield record(96, sku, 'catalog-mirror', 'plano-concave', f'Protected silver mirror, f={focal} mm',
                     diameter_mm=float(dia), efl_mm=float(focal),
                     attributes=dict(coating='protected silver', edge_thickness_mm=float(edge)))
    for page, spectrum in [(99, dict(center_wavelength_nm=632.8)), (100, dict(wavelength_range_nm=(450, 650)))]:
        for sku, reflection, _, tolerance in rows(page, r'GCC-103\d{3}'):
            yield record(page, sku, 'catalog-mirror', 'partial-reflector', f'{reflection}% partial reflector',
                         diameter_mm=25.4, thickness_mm=4, material='BK7', **spectrum,
                         attributes={'reflection_%': float(reflection), 'tolerance_%': float(tolerance),
                                     'incidence_deg': 45})
    for page in (105, 107, 108, 109):
        for sku, wave, *rest in rows(page, r'GCC-20\d{4}'):
            if not wave[0].isdigit():
                continue
            spec = (dict(diameter_mm=25.4, thickness_mm=5, bandwidth_nm=float(rest[0])) if page >= 108
                    else dict(attributes={'min_peak_transmittance_%': float(rest[-1].rstrip('%'))}))
            yield record(page, sku, 'filter', 'bandpass', f'Interference filter, {wave} nm',
                         center_wavelength_nm=float(wave), **spec)
    for page, kind in [(111, 'shortpass'), (112, 'longpass')]:
        for sku, *values in rows(page, r'GCC-\d{6}'):
            transmit, block, cut, transition, dia = re.findall(r'[\d.-]+', ' '.join(values))
            yield record(page, sku, 'filter', kind, f'{kind} filter, {cut} nm',
                         diameter_mm=float(dia), cut_wavelength_nm=float(cut), wavelength_range_nm=band(transmit),
                         attributes=dict(blocking_band_nm=block, transition_nm=float(transition)))
    for sku, od, *trans, size in rows(114, r'GCC-301\d{3}'):
        yield record(114, sku, 'filter', 'neutral-density', f'Neutral density filter, OD {od}',
                     optical_density=float(od), **face(size),
                     attributes={'OD_reference_nm': 550, 'transmission_%': float(''.join(trans).rstrip('%'))})
    for sku, length, width, depth in rows(115, r'GCC-302\d{3}'):
        yield record(115, sku, 'filter', 'linear-variable-nd', 'Linearly variable neutral density filter',
                     width_mm=float(width), length_mm=float(length), thickness_mm=float(depth))
    for sku, density in rows(116, r'GCC-303\d{3}'):
        yield record(116, sku, 'filter', 'circular-variable-nd', 'Circularly variable neutral density filter',
                     diameter_mm=50, thickness_mm=1.5, attributes=dict(relative_density_range=density))
    for sku, spectrum, cut in rows(137, r'GCC-414\d{3}'):
        wavelength = float(cut.rstrip('QPnm'))
        reflect, transmit = re.findall(r'\d+-\d+', spectrum)
        yield record(137, sku, 'beamsplitter', 'dichroic-plate', f'Dichroic plate, {wavelength:g} nm cutoff',
                     cut_wavelength_nm=wavelength, attributes=dict(reflection_band_nm=reflect,
                                                                  transmission_band_nm=transmit))


def imaging(rows, record):
    for sku, ratio, wave, beam, aperture, dia, length, *_ in rows(142, r'GCO-14\d{4}'):
        yield record(142, sku, 'catalog-lens', 'beam-expander', f'{ratio} beam expander, {wave}',
                     center_wavelength_nm=float(wave[:-2]), diameter_mm=float(dia), length_mm=float(length),
                     attributes=dict(expansion_ratio=float(ratio[:-1]), max_input_beam_diameter_mm=float(beam),
                                     input_aperture_mm=float(aperture)))
    for sku, focal, wave, dia, aperture, length, wd, *_ in rows(150, r'GCO-15\d{4}'):
        yield record(150, sku, 'catalog-lens', 'laser-focusing', f'Laser focusing lens, {wave}',
                     efl_mm=float(focal), center_wavelength_nm=float(wave[:-2]), diameter_mm=float(dia),
                     length_mm=float(length), attributes=dict(working_distance_mm=float(wd), input_aperture_mm=float(aperture)))
    # Page 148 labels two different columns EFL. Omit both.
    for sku, _, wave, angle, area, beam, _, wd, spot, dia, length, screw in rows(148, r'GCO-31\d{4}'):
        yield record(148, sku, 'catalog-lens', 'f-theta', f'F-theta lens, {wave}, {area} mm',
                     center_wavelength_nm=float(wave[:-2]), diameter_mm=float(dia), length_mm=float(length),
                     attributes=dict(working_distance_mm=float(wd), scan_angle=angle, scan_area_mm=area,
                                     max_input_beam_diameter_mm=float(beam), thread=screw))
    for page, kind in [(160, 'bi-telecentric'), (161, 'bi-telecentric'), (163, 'object-telecentric')]:
        pattern = r'GCO-\d{4}\+GCO-\d{4}' if page == 160 else r'GCO-\d{6}'
        for cells in rows(page, pattern):
            if page == 160:
                cells.pop(0)
            sku, mag, field, *other = cells
            wd = other[other.index('<0.2°') - 1]
            dims = {}
            if page != 163:
                dia, length = ''.join(other).split('Ø')[-1].split('x')
                dims['diameter_mm'] = float(dia)
            else:
                length = other[-1]
            yield record(page, sku, 'imaging-lens', kind, f'{mag} {kind} lens, {field} mm field',
                         length_mm=float(length), **dims, attributes=dict(magnification=float(mag[:-1]),
                         field_of_view_mm=field, working_distance_mm=float(wd)))


def mechanics(table_rows, rows, mech):
    for sku, size, axis, dia, weight in rows(180, r'GCM-0823\d{2}M'):
        yield mech(180, sku, 'kinematic-mount', f'Corner lens/mirror holder, {dia} mm', **face(size),
                   attributes=dict(optic_diameter_mm=float(dia), optical_axis_height_mm=float(axis),
                                   weight_g=float(weight), post_thread='M4', post_thread_gender='female'))
    for sku, thread, dia, *dims, weight in rows(181, r'GCM-0831\d{2}M'):
        yield mech(181, sku, 'kinematic-mount', f'Off-center lens/mirror holder, {dia} mm',
                   attributes=dict(optic_diameter_mm=float(dia), thread_A=thread, weight_g=float(weight)))
    for page in (182, 183, 184, 185):
        for sku, dia, bore, size, depth, c, axis in rows(page, r'GCM-08\d{4}M'):
            yield mech(page, sku, 'kinematic-mount', f'Lockable lens/mirror holder, {dia} mm',
                       width_mm=float(size), height_mm=float(size), thickness_mm=float(depth),
                       attributes=dict(optic_diameter_mm=float(dia), bore_diameter_mm=float(bore),
                                       corner=page in (183, 185), optical_axis_height_mm=float(axis),
                                       post_thread='M4', post_thread_gender='female'))
    for sku, dia, bore, dims, axis, delta in rows(190, r'GCM-20\d{2}M'):
        width, depth, height = map(float, dims.split('x'))
        yield mech(190, sku, 'large-lens-holder', f'Large lens holder, {dia} mm',
                   width_mm=width, thickness_mm=depth, height_mm=height,
                   attributes=dict(optic_diameter_mm=float(dia), bore_diameter_mm=float(bore),
                                   H_mm=float(axis), delta_H_mm=float(delta)))
    for sku, h, length, *other, dia, weight in rows(194, r'GCM-0603\d{2}M'):
        yield mech(194, sku, 'lens-chuck', f'V-grooved lens chuck, up to {dia} mm', length_mm=float(length),
                   attributes=dict(optic_diameter_max_mm=float(dia), height_max_mm=float(h), weight_g=float(weight)))
    for page in (219, 221, 229, 233, 237):
        for sku, axis, travel, weight in rows(page, r'GCM-\d{6}[A-Z]*M'):
            yield mech(page, sku, 'translation-stage', f'{axis} translation stage, {travel} mm',
                       attributes=dict(axes=axis, travel_mm=travel, weight_g=float(weight)))
    for sku, travel, length, l1, weight in rows(238, r'GCM-83\d{4}M'):
        yield mech(238, sku, 'translation-stage', f'Digital display stage, {travel} mm travel',
                   attributes=dict(travel_mm=float(travel), weight_g=float(weight)))
    for sku, h, rc, *sizes, angle, weight in rows(257, r'GCM-73\d{4}M'):
        yield mech(257, sku, 'goniometer', f'Goniometer, {angle}', height_mm=float(h),
                   attributes=dict(RC_mm=float(rc), rotation=angle, weight_g=float(weight)))
    for sku, adjustment, resolution, weight in rows(248, r'GCM-110\dM'):
        yield mech(248, sku, 'rotation-stage', f'Rotation stage, fine adjustment {adjustment}',
                   attributes=dict(fine_adjustment=adjustment, resolution=resolution, weight_g=float(weight)))
    for page, kind in [(259, 'adjustable-post'), (260, 'adjustable-post-holder')]:
        for sku, *dims, low, high, weight in rows(page, r'GCM-0\d{3}M'):
            yield mech(page, sku, kind, f'{kind}, H={low}-{high} mm',
                       attributes=dict(height_min_mm=float(low), height_max_mm=float(high), weight_g=float(weight)))
    for sku, height, weight in table_rows(265, r'GCM-031[13]\d{2}M'):
        kind = 'mini-post' if sku.startswith('GCM-0311') else 'mini-post-holder'
        yield mech(265, sku, kind, f'{kind}, H={height} mm', height_mm=float(height), attributes=dict(weight_g=float(weight)))
    for page, kind in [(268, 'post'), (269, 'gear-rack-post')]:
        for sku, length, weight in table_rows(page, r'GCM-22[12]1\d{2}M'):
            yield mech(page, sku, kind, f'{kind}, {length} mm', length_mm=float(length),
                       material='stainless steel', attributes=dict(weight_g=float(weight)))
    for page in (272, 273):
        for sku, a, _, b, *dims in table_rows(page, r'GCM-54[01]\d{3}'):
            if sku == 'GCM-540401':  # Running sidebar splits this row. PDF p.273.
                dims = ['10', '10', '15', '2']
            *diameter, f, e, weight = dims
            yield mech(page, sku, 'screw-adapter', f'Screw adapter, {a} to {b}',
                       diameter_mm=float(diameter[0]) if diameter else None,
                       attributes=dict(thread_A=a, thread_B=b, F_mm=float(f), E_mm=float(e), weight_g=float(weight)))
    for sku, thread, length in rows(271, r'GCM-51\d{4}M'):
        yield mech(271, sku, 'extension-post', f'{thread} extension post, {length} mm',
                   length_mm=float(length), attributes=dict(thread=thread))
    for sku, thread, a, b, c, d, length, width, s, h, weight, hc in rows(282, r'GCM-531\dM'):
        yield mech(282, sku, 'right-angle-base', f'Right angle base, {length}x{width} mm',
                   length_mm=float(length), width_mm=float(width), height_mm=float(h),
                   attributes=dict(thread_A=thread, Hc_mm=float(hc), weight_g=float(weight)))
    for page in (285, 287, 290):
        for sku, size, *spacing, weight in table_rows(page, r'GCM-72\d{4}M'):
            kind = 'rail' if spacing else 'rail-carrier'
            width, length = map(float, size.split('x'))
            if not spacing and page != 290:  # Carrier columns LxW rather than WxL
                width, length = length, width
            yield mech(page, sku, kind, f'{kind}, {size} mm', width_mm=width, length_mm=length,
                       attributes=dict(weight_g=float(weight)))
    for page in (291, 293, 294, 295, 296):
        for sku, *mount, span, end, weight in rows(page, r'GCM-\d{4}T?M'):
            yield mech(page, sku, 'micrometer-head', f'Micrometer head, {span} mm',
                       attributes=dict(L_mm=span, end=end, weight_g=float(weight)))
    for sku, thread, *dims, length, delta, weight in rows(297, r'GCM-39\d{4}M'):
        yield mech(297, sku, 'precision-screw', f'{thread} precision screw, L={length} mm',
                   length_mm=float(length), attributes=dict(thread=thread, delta_L_mm=float(delta), weight_g=float(weight)))


if __name__ == '__main__':
    run('daheng', parts(), None)

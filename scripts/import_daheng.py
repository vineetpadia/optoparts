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


if __name__ == '__main__':
    run('daheng', parts(), None)

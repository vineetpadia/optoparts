"""LINOS edition lambda: explicit lens rows only, never expand coating options."""
from pathlib import Path
import re

from optoparts.importers._catalog import make, run

PDF = Path('.cache/catalogs/linos/105976.pdf')
G_NUMBER = r'G\d{9}'
ORDER = r'\d{4}-\d{3}-\d{3}-\d{2}'


def _glass(pdf, page, row):
    # The mount glyph precedes the focal length. Clear and mount diameters
    # swap places in the achromat table. dm and dr refer to the optic itself.
    cells = row.replace(' mm, clear Ø ', ' ').replace(' mm ', ' ').split()
    sku = cells.pop()
    mounted = cells[0] in ('Î', 'Í')
    if mounted:
        cells.pop(0)
    focal, diameter = float(cells.pop(0)), float(cells.pop(0))
    achromat = page >= 288
    silica = page in (258, 261, 263, 266, 268, 270, 272, 274)
    attrs = {'mounted': mounted, 'coating': 'uncoated'}
    if achromat:
        shape, material = 'positive-achromat', None
        attrs['coating'] = 'ARB2 VIS'
    elif page == 275:
        shape, material = 'aspheric-condenser', 'crown glass'
    else:
        shape = ('plano-convex' if page <= 261 else 'biconvex' if page <= 266
                 else 'plano-concave' if page <= 270 else 'biconcave')
        material = 'fused silica' if silica else 'N-BK7' if page >= 267 else cells.pop(0)
    clear = None
    if mounted:
        first, second = float(cells.pop(0)), float(cells.pop(0))
        outer, clear = (second, first) if achromat else (first, second)
        attrs['mount_outer_diameter_mm'] = outer
    thickness = float(cells.pop(0))
    attrs['edge_thickness_mm'] = float(cells.pop(0))
    if page == 275:
        keys = ['diameter_tolerance_mm', 'bfl_588nm_mm', 'efl_546nm_mm', 'efl_588nm_mm']
    else:
        attrs['specification_table_index'] = int(cells.pop())
        keys = []
        if achromat or page >= 271:
            keys.append('h_prime_mm')
        if achromat:
            keys.extend(['bfl_546nm_mm', 'efl_546nm_mm'])
            if page == 292:
                keys.append('efl_1064nm_mm')
        elif silica:
            keys.append('bfl_248nm_mm')
            if page == 268:
                keys.append('s_248nm_mm')
            if page in (263, 266, 268):
                keys.append('efl_193nm_mm')
            keys.append('efl_248nm_mm')
        else:
            keys.extend(['bfl_588nm_mm', 'efl_546nm_mm'])
    attrs.update(zip(keys, map(float, cells), strict=True))
    title = f"{shape.replace('-', ' ')} lens, f={focal:g} mm, Ø{diameter:g} mm, {'mounted' if mounted else 'unmounted'}"
    return make(pdf, page, sku, 'asphere' if page == 275 else 'catalog-lens', shape, title,
                efl_mm=focal, diameter_mm=diameter, thickness_mm=thickness, material=material,
                clear_aperture_mm=clear, attributes=attrs)


def _laser(pdf, page, lines):
    for row in lines:
        header = re.fullmatch(r'LINOS F-Theta-Ronar ([\d/\-]+) nm, (Fused Silica|Optical glass)', row, re.I)
        if header:
            band, material = header.groups()
        if not re.fullmatch(r'\d+ .+ ' + ORDER, row):
            continue
        if page >= 414:
            f, length, wd, *second, sku = row.split()
            attrs = {'working_distance_mm': float(wd)} if page == 414 else {
                'working_distance_1064nm_mm': float(wd), 'working_distance_532nm_mm': float(second[0]),
                'coating': 'optimized for 1064 nm'}
            band = '355' if page == 414 else '1064+532'
            yield make(pdf, page, sku, 'catalog-lens', 'focus-ronar', f'Focus-Ronar {f} mm, {band} nm',
                       material='fused silica' if page == 414 else 'optical glass',
                       diameter_mm=41, clear_aperture_mm=35, length_mm=float(length), efl_mm=float(f),
                       center_wavelength_nm=355 if page == 414 else None, attributes=attrs)
            continue
        fields = row.replace('±11. 3', '±11.3').replace(' telecentric', '').split()
        f, width, _, height, angle, beam, spot, mirrors, wd, pg, sku = fields
        attrs = dict(scan_width_mm=float(width), scan_height_mm=float(height),
                     scan_half_angle_deg=float(angle.removeprefix('±')), beam_diameter_mm=float(beam),
                     spot_diameter_um=float(spot), mirror_distances_mm=mirrors,
                     working_distance_mm=float(wd), protective_glass=pg)
        if 'telecentric' in row:
            attrs['telecentric'] = True
        if page == 411 and sku.endswith('-26'):
            attrs['coating'] = 'low absorption ≤20 ppm at 1064 nm'
        limits = band.split('/')[-1 if page == 411 else 0].split('-')
        yield make(pdf, page, sku, 'catalog-lens', 'f-theta-scan', f'F-Theta-Ronar {f} mm, {band} nm',
                   material=material.lower(), efl_mm=float(f), attributes=attrs,
                   wavelength_range_nm=tuple(map(int, limits)) if len(limits) == 2 else None,
                   center_wavelength_nm=int(band) if band.isdigit() else None)


def _imaging(pdf, page, row):
    # Parse from the right: model names contain arbitrary numbers and spaces.
    title, sku = row.rsplit(' ', 1)
    if page == 294:
        name, f, number, field, circle, wd, diameter, length, bfl = title.rsplit(' ', 8)
        return make(pdf, page, sku, 'objective', 'hd-micro', name, diameter_mm=float(diameter),
                    length_mm=float(length), efl_mm=float(f), attributes=dict(f_number=float(number),
                    field_of_view_deg=float(field), image_circle_mm=float(circle),
                    working_distance_mm=float(wd), bfl_mm=float(bfl)))
    if page == 444:
        name, f, number, mag, circle, bfl, outer = title.removesuffix(' x').rsplit(' ', 6)
        attrs = dict(optimized_magnification=mag, image_circle_mm=float(circle), bfl_mm=float(bfl))
        if float(name.split('/')[-1]) == float(number):
            attrs['f_number'] = float(number)
        else:
            attrs['f_number_conflict'] = f'item name vs table column ({number})'
        return make(pdf, page, sku, 'objective', 'compact', name, diameter_mm=float(outer),
                    efl_mm=float(f), attributes=attrs)
    if page == 445:
        return make(pdf, page, sku, 'objective', 'fisheye', title, diameter_mm=20, length_mm=19,
                    efl_mm=1.35, attributes=dict(f_number=2.8, diagonal_fov_deg=190, image_circle_mm=3.3,
                    bfl_mm=5, thread=title.split()[3]))
    body, mount = title.rsplit(' ', 1)
    attrs = {'mount': mount.replace('“', '"')}
    if sku != '0701-389-000-20':  # 28 mm Rodagon has an empty image field cell
        body, circle = body.rsplit(' ', 1)
        attrs['image_circle_mm'] = float(circle)
    if page >= 442:
        name, f, number, mag = body.rsplit(' ', 3)
        attrs['magnification'] = float(mag.removesuffix('x'))
    else:
        name, f, number, low, _, high = body.rsplit(' ', 5)
        attrs.update(magnification_from=float(low), magnification_to=float(high))
    attrs['f_number'] = float(number)
    band = None
    if page <= 428:
        band = (450, 950)
    elif page == 429 and 'NIR' in name:
        band = (900, 1350)
        attrs['coating'] = '900-1350 nm'
    elif page in (430, 431, 432, 434, 436, 438, 439, 440, 441):
        band = (400, 750)
    return make(pdf, page, sku, 'imaging-lens', 'machine-vision', name, efl_mm=float(f),
                wavelength_range_nm=band, attributes=attrs)


def _other(pdf, page, row):
    title, _, sku = row.rpartition(' ')
    if page in (278, 280) and title.startswith('EL-') and re.fullmatch(G_NUMBER, sku):
        if page == 280:
            title, limits = title.rsplit(' ', 1)
            band = tuple(map(int, limits.split('-')))
        else:
            band = (700, 1100) if 'NIR' in title else (400, 700)
        name, start, _, end = title.rsplit(' ', 3)
        attrs = dict(focal_range_start_mm=int(start), focal_range_end_mm=int(end))
        if page == 278:
            attrs['coating'] = 'AR'
        yield make(pdf, page, sku, 'catalog-lens', 'tunable', name, wavelength_range_nm=band,
                   attributes=attrs)
    if page in (293, 455) and title.startswith(('Microscope objective ', 'Objective lens LD-Plan Apo ')):
        name, focal = title.rsplit(' ', 1) if page == 293 else (title, None)
        mag, na = name.replace(' ', '').split('x/')
        yield make(pdf, page, sku, 'objective', 'microscope', name, efl_mm=float(focal) if focal else None,
                   wavelength_range_nm=(430, 700) if page == 455 else None,
                   attributes=dict(magnification=int(re.search(r'\d+$', mag)[0]), numerical_aperture=float(na)))
    if page == 293 and sku == 'G063010000':
        yield make(pdf, page, sku, 'catalog-lens', 'combination-condenser', title, efl_mm=16, material='crown glass')
    if page in (460, 463) and re.fullmatch(r'35-(08|00)-\d\d-000', sku):
        mag, f = title.split()[-1].split('x/')
        kind = 'tube-lens' if page == 460 else 'lower-lens'
        yield make(pdf, page, sku, 'imaging-lens', kind, 'Optem Fusion ' + title, efl_mm=float(f),
                   attributes=dict(magnification=float(mag)))
    if page == 463 and (match := re.search(r'(\d+)x (M Plan Apo|Hi-Res) (28-\d\d-\d\d-000)$', row)):
        mag, name, sku = match.groups()
        yield make(pdf, page, sku, 'objective', 'long-working-distance', f'LWD {mag}x {name}',
                   attributes=dict(magnification=int(mag), thread='M26x36T'))
    # 35-31-40-000 is printed for two different configurations on p.461.
    if page == 461 and ' Zoom ' in title and re.fullmatch(r'35-\d\d-\d\d-000', sku) and sku != '35-31-40-000':
        yield make(pdf, page, sku, 'imaging-lens', 'zoom-module', 'Optem Fusion ' + title,
                   attributes=dict(zoom_ratio=float(title.split(':')[0])))
    if page == 464 and sku == '4401-572-000-20':
        yield make(pdf, page, sku, 'imaging-lens', 'zoom', title, attributes=dict(zoom_ratio=12.5))
    if page == 465 and row == 'Tunable lens focus module 35-03-50-000':
        yield make(pdf, page, sku, 'imaging-lens', 'tunable-focus-module', title,
                   wavelength_range_nm=(450, 950), attributes=dict(average_transmission_percent=95))
    if page == 468 and sku == '42-35-41-000':
        yield make(pdf, page, sku, 'imaging-lens', 'macro', title, attributes=dict(min_focus_distance_mm=50))
    if page == 584 and sku == 'G065247000':
        yield make(pdf, page, sku, 'catalog-lens', 'condenser', title, diameter_mm=35,
                   attributes=dict(ancillary_lens_focal_length_mm=200, mount='C-Mount'))
    if page in (595, 596) and sku in ('G030556000', 'G030557000', 'G030558000'):
        # G030559000 is labeled VIS under UV specifications; omit it.
        uv = sku == 'G030557000'
        yield make(pdf, page, sku, 'asphere' if page == 596 else 'catalog-lens', 'condenser', title,
                   diameter_mm=60, efl_mm=40 if page == 596 else 31 if uv else 32,
                   wavelength_range_nm=(230, 390) if uv else (420, 680),
                   material='B270' if page == 596 else 'quartz' if uv else 'B270 / N-BK7',
                   attributes=dict(numerical_aperture=0.52, filter_thread='M55x0.75'))


def parts(pdf=PDF):
    pdf = Path(pdf)
    pages = pdf.with_suffix('.pdf.txt').read_text().replace('\u200b', '').split('\f')
    glass = {*range(257, 276), 288, 289, 291, 292}
    laser = {408, 409, 410, 411, 412, 414, 415}
    imaging = {294, *range(426, 433), *range(434, 446)}
    other = {278, 280, 293, 455, 460, 461, 463, 464, 465, 468, 584, 595, 596}
    for page in sorted(glass | laser | imaging | other):
        lines = [' '.join(line.split()) for line in pages[page - 1].splitlines() if line.strip()]
        if page in laser:
            yield from _laser(pdf, page, lines)
            continue
        for row in lines:
            sku = row.split()[-1]
            if page in glass and re.fullmatch(G_NUMBER, sku):
                yield _glass(pdf, page, row)
            elif page in imaging and re.fullmatch(ORDER + r'|\d{9}', sku):
                yield _imaging(pdf, page, row)
            elif page in other:
                yield from _other(pdf, page, row)


if __name__ == '__main__':
    run('linos-lenses', parts(), None)

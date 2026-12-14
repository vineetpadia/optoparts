"""LINOS lambda: mechanical ordering tables, not examples, indices or kit BOMs."""
from pathlib import Path
import re

from optoparts.importers._catalog import make, run

PDF = Path('.cache/catalogs/linos/105976.pdf')

# Columns after the item title, in printed order. Subscripts on dimensions
# refer to the drawing on that page, not an inferred installed height.
LOAD = 'load_N axial_against_springs_N axial_against_micrometer_N weight_kg'
TABLES = {
    134: ('linear-stage', 'travel_mm ' + LOAD),
    152: ('goniometer', 'load_N sensitivity_arcmin range_plus_minus_deg graduation_deg height_mm rotation_center_B_mm vernier_arcmin weight_kg'),
    153: ('rotation-stage', 'load_N sensitivity_arcmin fine_range_plus_minus_deg concentricity_mm resolution_arcmin weight_kg'),
    155: ('vertical-stage', 'travel_mm load_N parallelism_um resolution_nm straightness_z_um weight_kg'),
    156: ('tilt-stage', 'load_N resolution_arcsec weight_kg'),
    157: ('prism-stage', 'tilt_xy_plus_minus_deg rotation_z_plus_minus_deg weight_kg'),
    160: ('lead-screw', 'A_mm B_mm D_mm C_g7_mm travel_mm length_mm'),
    163: ('linear-stage', 'travel_mm'), 164: ('xyz-stage', 'travel_mm'),
    171: ('rail', 'length_mm weight_kg'), 172: ('rail-carrier', 'width_mm'),
    174: ('rail', 'length_mm'), 177: ('profile', 'length_mm weight_kg'),
    178: ('rail-carrier', 'width_mm weight_kg'), 179: ('rail', 'length_mm weight_kg'),
    203: ('mount', 'd_mm h_mm D_mm'),
    209: ('mounting-plate', 'A_mm B_mm C_mm D_mm E_mm'),
    212: ('clamp', 'quantity clamping_height_mm'),
    214: ('iris', 'max_aperture_mm min_aperture_mm'),
    215: ('iris', 'max_aperture_mm min_aperture_mm diameter_mm'),
    216: ('iris', 'height_mm max_aperture_mm min_aperture_mm diameter_mm'),
    219: ('lens-mount', 'clear_aperture_mm E_mm diameter_mm optic_diameter_mm length_mm min_edge_thickness_mm max_edge_thickness_mm'),
    221: ('lens-mount', 'length_mm max_edge_thickness_mm'),
}
for page in (142, 143, 144):
    TABLES[page] = ('linear-stage', 'travel_mm straightness_flatness_um ' + LOAD)
for page in (146, 147, 148, 149, 151):
    TABLES[page] = ('xy-stage', 'travel_xy_mm straightness_flatness_um orthogonality_arcsec ' + LOAD)

# Single-model specifications from the accompanying description.
NOTES = {
    'G061242000': ('rod-holder', dict(angle_deg=90)),
    'G061253000': ('mounting-base', dict(optical_axis_height_mm=40)),
    'G061249000': ('mounting-base', dict(optical_axis_height_mm=40)),
    'G065063000': ('rotating-holder', dict(mount_diameter_mm=25, positions=5)),
    'G061113000': ('corner-connector', dict(length_mm=40)),
    'G065067000': ('swivel-connector', dict(range_deg=120)),
    'G065012000': ('swivel-arm', dict(scale_plus_minus_deg=90)),
    'G065117000': ('rotary-mount', dict(mounting_diameter_mm=25)),
    'G065118000': ('rotary-mount', dict(mounting_diameter_mm=25)),
    'G061159000': ('compression-spring', dict(rod_diameter_mm=6)),
    'G063731000': ('prism-insert', dict(pitch_mm=.15, clear_aperture_mm=8)),
    'G063730000': ('mirror-insert', dict(pitch_mm=.15, mirror_surface_bore_mm=14)),
    'G065041000': ('tilt-stage', dict(range_plus_minus_deg=4)),
    'G063715000': ('prism-stage', dict(pitch_mm=.25, adjustment_deg=4)),
    'G063733000': ('rotation-stage', dict(insert_diameter_mm=30, pitch_mm=.15)),
    'G065092000': ('positioning-ring', dict(mount_diameter_mm=30)),
    'G061641000': ('prism-holder', dict(optic_edge_mm=10)),
    'G065003000': ('prism-holder', dict(retainer_diameter_mm=25)),
    'G067065000': ('fiber-adapter', dict(diameter_mm=25, angle_deg=3.5, length_mm=10)),
    'G038857000': ('fiber-adapter', dict(diameter_mm=30, angle_deg=3.5, female_thread='C-Mount')),
    'G063665000': ('lens-tube', dict(diameter_mm=25, inner_diameter_mm=23.2)),
    'G061647000': ('lens-turret', dict(disk_diameter_mm=60)),
    'G050175000': ('cage-cube', dict(width_mm=25, thread='M2.5')),
    'G050562000': ('rotary-mount', dict(mount_diameter_mm=16, side_bore_mm=1.1)),
    'G065235000': ('cage-cube', dict(width_mm=40, height_mm=40, length_mm=40)),
    'G065236000': ('cage-cube', dict(width_mm=40, height_mm=40, length_mm=40)),
    'G065096000': ('mirror-mount', dict(mirror_width_mm=22.4, mirror_length_mm=31.5)),
    'G065098000': ('cube-insert', dict(cube_edge_mm=20)),
    'G065225000': ('lens-tube', dict(diameter_mm=30, length_mm=25, max_travel_mm=10, internal_thread='M23.2x0.75')),
    'G065226000': ('focusing-mount', dict(diameter_mm=30, min_length_mm=28, max_length_mm=38, internal_thread='M23.2x0.75')),
    'G065239000': ('focusing-mount', dict(optic_diameter_mm=22.4)),
    'G065223000': ('lens-tube', dict(optic_diameter_mm=6, centering_plus_minus_mm=.5)),
    'G065230000': ('eyepiece-adapter', dict(diameter_mm=30)),
    'G063010012': ('spacer', dict(optic_diameter_mm=22.4)),
    'G403508000': ('mirror-mount', dict(optic_diameter_mm=12.7, clear_aperture_mm=9, tilt_plus_minus_deg=3)),
    'G026304000': ('rail-leg', dict(approx_adjustment_plus_minus_mm=10)),
    'G026310000': ('rail-leg', dict(approx_adjustment_plus_minus_mm=10)),
    'G026218000': ('hinged-connector', dict(range_plus_minus_deg=90)),
    'G024913000': ('post-clamp', dict(rod_diameter_mm=14)),
    'G024920000': ('stop-ring', dict(rod_diameter_mm=14)),
    'G024343000': ('mounting-base', dict(surface_width_mm=95)),
    'G061673000': ('mounting-base', dict(length_mm=80, width_mm=15, thickness_mm=10)),
    'G024340000': ('base-plate', dict(length_mm=80, width_mm=40, grid_mm=50)),
    'G027010000': ('magnetic-base', dict(length_mm=60, width_mm=50, height_mm=55, thread='M6', thread_depth_mm=6)),
    'G061309000': ('mounting-plate', dict(length_mm=220, width_mm=40, grid_mm=20)),
    'G024938000': ('mounting-plate', dict(length_mm=220, width_mm=140, grid_mm=25)),
    'G403105000': ('mounting-plate', dict(length_mm=80, width_mm=80)),
    'G024988000': ('mounting-plate', dict(diameter_mm=80, thickness_mm=10)),
    'G404195000': ('mirror-mount', dict(pitch_mm=.25, rod_diameter_mm=14)),
    'G404211000': ('mirror-mount', dict(D_mm=25.4, W1_mm=71, W2_mm=30, max_mirror_thickness_mm=6, H_mm=47)),
    'G035906000': ('adjustable-holder', dict(min_diameter_mm=10, max_diameter_mm=35, optical_axis_height_mm=40)),
    'G035904000': ('adjustable-holder', dict(min_diameter_mm=25, max_diameter_mm=55)),
    'G035916000': ('xy-stage', dict(travel_plus_minus_mm=2.5, pitch_mm=0.25)),
    'G036068000': ('optic-holder', dict(mating_diameter_mm=63, optical_axis_height_mm=40, central_thread='M6')),
    'G036079000': ('mounting-ring', dict(mount_diameter_mm=25)),
    'G036117000': ('iris', dict(min_aperture_mm=2.5, max_aperture_mm=50)),
    'G036028000': ('plate-holder', dict(max_plate_thickness_mm=15, M4_spacing_mm=20, M6_spacing_mm=50)),
    'G036004000': ('lens-holder', dict(min_diameter_mm=10, max_diameter_mm=100, clear_aperture_mm=90)),
    'G024446000': ('object-holder', dict(min_diameter_mm=25, max_diameter_mm=52)),
    'G035910000': ('frame-holder', dict(max_diameter_mm=125, max_edge_thickness_mm=8)),
}


def decode(p, title, sku):
    """Return subtype, title and dimensions only for recognized order rows."""
    if sku in NOTES and p not in (45, 106) and len(title) < 65:
        kind, spec = NOTES[sku]
        return kind, title, spec.copy()
    if p in (27, 29, 30, 31, 32, 89):
        m = re.search(r'(?:Plate|Holder)s? (?:N )?(M35x0.5|25,4|12.5|16|25|30|35)', title)
        if not m:
            return
        size = m[1]
        a = {'thread': size} if size.startswith('M') else {'mounting_diameter_mm': float(size.replace(',', '.'))}
        if p == 32:
            if title.startswith('Adjustable'):
                a = dict(min_diameter_mm=3, max_diameter_mm=25)
            else:
                a['optical_axis_height_mm'] = 40
        if '10°' in title:
            a['angle_deg'] = 10
        if '10 ea' in title or '10 pcs' in title:
            a['quantity'] = 10
        if '4 pcs' in title:
            a['quantity'] = 4
        if 'M35' in title and p == 31:
            title = title[title.index('Mounting Plate'):]
        return 'optic-holder' if p == 32 else 'mounting-plate', title, a
    if p == 35 and (m := re.match(r'(?:Set of Rods|Rod) (\d+) mm', title)):
        return 'cage-rod', title, dict(length_mm=int(m[1]), diameter_mm=6, quantity=10 if 'Set' in title else 1, scale='Scale' in title)
    if p == 36 and 'Corner Connector' in title:
        name, length = title.rsplit(' ', 1)
        return 'corner-connector', name, dict(length_mm=int(length), quantity=10 if 'Set' in name else 1)
    if p == 39 and title.startswith('XYZ'):
        return 'xyz-stage', title, dict(inner_diameter_mm=25, travel_xy_plus_minus_mm=1, travel_z_mm=5, pitch_mm=0.25)
    if p == 40 and title.startswith('Slip Plate'):
        return 'xy-stage', title, dict(mounting_diameter_mm=int(title[-2:]), travel_plus_minus_mm=1)
    if p in (41, 42, 94):
        a = dict(mounting_diameter_mm={41: 25, 42: 12.5, 94: 16}[p])
        if not title.startswith('Centering'):
            a['travel_plus_minus_mm'] = {41: 1, 42: .25, 94: .5}[p]
        return 'xy-stage', title, a
    if p in (43, 44, 45, 46, 95) and title.startswith(('Z-', 'Translation stage', 'Micrometer Driven')):
        travel = {43: 5, 44: 1.5, 45: 10, 46: 25 if title.startswith('Micrometer') else 105, 95: 5}[p]
        return 'linear-stage', title, dict(travel_mm=travel)
    if p == 47 and '20°' in title:
        return 'rotation-stage', title, dict(clear_aperture_mm=25, range_plus_minus_deg=10)
    if p == 56 and title.startswith('Adjustable'):
        return 'optic-holder', title, dict(range_plus_minus_deg=4, pitch_mm=.25, thread='M35x0.5')
    if p in (90, 91, 92) and ('Holder' in title or 'Base' in title):
        return 'holder' if 'Holder' in title else 'base-plate', title, dict(optical_axis_height_mm=40 if 'Holder N 40' in title else 20)
    if p == 93 and title.startswith('Set of Rods'):
        name, length = title.rsplit(' ', 1)
        return 'cage-rod', name, dict(length_mm=int(length), diameter_mm=4, quantity=4)
    if p in (107, 108) and title.startswith('Tube '):
        d = 30 if p == 107 else 35
        a = dict(diameter_mm=d, internal_thread='M23.2x0.75' if d == 30 else 'M32.5x0.75', optic_diameter_mm=22.4 if d == 30 else 31.5)
        if 'x' in title:
            a['length_mm'] = float(title.split('x')[1])
        return 'lens-tube', title, a
    if p == 115 and title.startswith(('Lenses', 'Achromats')):
        name, A, B, thread = title.rsplit(' ', 3)
        return 'threaded-mount', f'Threaded mount for {name} Ø{B}', dict(A_mm=float(A), B_mm=float(B), thread_C=thread)
    if p == 124 and title.startswith('Spacer'):
        return 'spacer', title, dict(diameter_mm=31.5, thickness_mm=int(title.split('x')[1]))
    if p == 69 and 'Retaining Rings' in title:
        size = title.split()[4].strip(",'")
        if "''" in title:
            return 'retaining-ring', title, dict(optic_diameter_in=.5 if size == '1/2' else 1, quantity=2)
        return 'retaining-ring', title, dict(optic_diameter_mm=float(size), quantity=2)
    if p == 114:
        return 'filter-holder', title, dict(filter_diameter_mm=22.4, capacity=3 if '3 filters' in title else 1)
    if p == 119:
        if title.startswith('Connecting Tube'):
            return 'lens-tube', title, dict(diameter_mm=30, thread='1-32UN')
        travel, pitch = map(float, title.split())
        return 'linear-stage', f'Fine adjustment C30 {travel:g} mm', dict(travel_mm=travel, travel_per_rotation_mm=pitch)
    if p == 126:
        return 'tube-holder', title, dict(inner_diameter_mm=int(title[-2:]), optical_axis_height_mm=40)
    if p in (138, 139):
        model, size, *dimensions, thread, weight = title.split()
        return 'mounting-bracket', f'{model} {size}', dict(thread_V=thread, weight_kg=float(weight))
    if p == 159 and title.startswith('Precision adjustment'):
        return 'adjustment-screw', title.rsplit(' ', 1)[0], dict(length_mm=float(title.split()[-1]))
    if p == 159 and title.startswith('Fine-adjustment'):
        return 'adjustment-screw', title, dict(thread=title.split()[-1], pitch_mm=float(title.split('x')[-1]))
    if p == 175:
        return 'rail-carrier', title, dict(width_mm=int(title.split('-')[-1]), rail_and_carrier_height_mm=25)
    if p == 181:
        if sku in ('G026426000', 'G026526000'):
            return 'rail-carrier', 'Carrier positioner X 95 - 30 ' + title, dict(center_bore_mm=6.6, anodized=title)
        return 'rail-carrier', 'X 95 clamping carrier ' + title, dict(width_mm=95, center_bore_mm=11, anodized=title)
    if p == 182:
        if 'MB' in title:
            return 'rail-carrier', title, dict(central_thread='M6', anodized=title.split()[-1])
        return 'rail-carrier', 'Cross carrier X 95 ' + title, dict(center_bore_mm=6.6, anodized=title)
    if 233 <= p <= 235 and title.startswith('adjust.x'):
        return 'mirror-mount', title, dict(pitch_mm=float(title.split()[4]))
    if p == 158:
        name, thread, travel, length, pitch = title.rsplit(' ', 4)
        return 'micrometer', name.split(' max.')[0], dict(thread=thread, travel_mm=float(travel), length_mm=float(length), pitch_mm=float(pitch))
    if p == 180:
        width, color, holes = title.split()
        return 'rail-carrier', f'Carrier X 95, {width} mm, {color}, hole pattern: {holes}', dict(width_mm=int(width), anodized=color, hole_pattern=holes == 'yes')
    if p == 200 and ' M6 ' in title:
        name, h, thread, weight = title.rsplit(' ', 3)
        return 'post-holder', name, dict(height_mm=int(h), thread=thread, weight_kg=float(weight), min_rod_diameter_mm=8, max_rod_diameter_mm=14)
    if p == 201 and title.startswith('M6/'):
        thread, qty, length = title.split()
        return 'post', f'Support rod Ø14 × {length} mm {thread}, {qty} ea.', dict(thread=thread, quantity=int(qty), length_mm=int(length), diameter_mm=14)
    if p == 203 and title.startswith('Post 25'):
        return 'post', title, dict(diameter_mm=25, length_mm=200, end_thread='M6')
    if p == 204 and title.startswith('Post 38'):
        name, thread, weight, h = title.rsplit(' ', 3)
        return 'post', name, dict(thread=thread, weight_kg=float(weight), height_mm=int(h), diameter_mm=38.1, material='steel')
    if p == 208 and title.startswith('Leicht-'):
        w, l, t, weight = map(int, re.findall(r'\d+', title.replace('M6', '')))
        return 'breadboard', f'Lightweight breadboard {w}x{l}x{t} mm, M6', dict(width_mm=w, length_mm=l, thickness_mm=t, weight_kg=weight, thread='M6', flatness_plus_minus_mm=.13)
    if p == 209 and ' x ' in title:
        name = title[title.rindex('Mounting Plate'):]
        w, l = map(int, re.findall(r'\d+', name))
        return 'mounting-plate', name, dict(width_mm=w, length_mm=l, thickness_mm=10, material='aluminum', thread='M6', grid_mm=25)
    if p == 217 and title.startswith('Mounted pinhole'):
        name, hole, d = title.rsplit(' ', 2)
        return 'pinhole', f'{name}, Ø{d} mount', dict(clear_aperture_mm=float(hole), diameter_mm=int(d))
    if p == 218:
        *flag, aperture, d = title.split()
        if flag:
            return 'pinhole', f'Pinhole {aperture} mm, Ø{d} mount, non-reflecting: {flag[0]}', dict(clear_aperture_mm=float(aperture), diameter_mm=int(d), non_reflecting=flag == ['yes'])
        return 'slit', f'Slit {aperture} mm, Ø{d} mount', dict(slit_width_mm=float(aperture), diameter_mm=int(d))
    if p == 220 and title.startswith(('Mount ', '2 Retaining')):
        name, d = title.rsplit(' ', 1)
        if name.startswith('2'):
            return 'retaining-ring', title, dict(thread='M55x0.75', optic_diameter_mm=float(d), quantity=2)
        return 'lens-mount', name, dict(optic_diameter_mm=float(d), min_edge_thickness_mm=1.5, max_edge_thickness_mm=20)
    if p == 222 and title.startswith('Mount '):
        name, optic, d, thread, ring, cap, clear = title.rsplit(' ', 6)
        return 'lens-mount', name, dict(optic_diameter_mm=float(optic), diameter_mm=int(d), thread=thread, retaining_ring_thread=ring, cap_diameter_mm=int(cap), clear_aperture_mm=int(clear))
    if p in (227, 229, 231):
        a = dict(thread='M6' if 'Metric' in title else '1/4-20')
        if m := re.search(r"for ([\d.]+)''", title):
            a['optic_diameter_in'] = float(m[1])
        return 'indexer' if p == 231 else 'mirror-mount', title, a
    if p in TABLES:
        kind, keys = TABLES[p]
        if title.startswith(('Adapter plate', 'Clamping Set', 'Set of micrometers', 'Clamping block', 'Screw', 'Set of screws')):
            return
        if p == 147:
            title = 'XY 85-25 Digital ' + title
        if p == 155 and title.startswith('Vertical'):
            keys = 'travel_mm load_N weight_kg'
        if p == 163 and title.endswith('MS 38'):
            return kind, title, dict(travel_mm=8, clear_aperture_mm=10)
        if p == 216 and title.startswith('Completly'):
            if title.startswith('Completly closing diaphragm 15 '):  # D smaller than aperture
                return
            keys = keys.replace('min_aperture_mm ', '')
        fields = keys.split()
        name, *values = title.rsplit(' ', len(fields))
        a = {k: float(v.removeprefix('±')) for k, v in zip(fields, values, strict=True) if v != '1)'}
        if p == 209:
            a.update(thread='M6', grid_mm=20, material='aluminum')
        if p == 214:
            a['diameter_mm'] = 16 if ' N' in name else 25
        if p == 221:
            d = 100 if '100.' in name else 150
            a.update(optic_diameter_mm=d, clear_aperture_mm=d - 3)
        return kind, name, a


def parts(pdf=PDF):
    pages = pdf.with_suffix('.pdf.txt').read_text().replace('\u200b', '').replace('\xad', '').split('\f')
    seen = set()
    for p in range(27, 237):
        for line in pages[p-1].splitlines():
            row = ' '.join(line.split())
            if p == 57:
                row = row.removeprefix('Auswahl an Adaptern aus der Tabelle ')
                m = re.fullmatch(r'(\S+) (.+?) (\d+) (G\d\d \d{4} \d{3})', row)
                if not m or m[1] == 'Auswahl':
                    continue
                outer, inner, length, code = m.groups()
                sku = code.replace(' ', '')
                result = 'adapter', f'Adapter {outer} / {inner}, {length} mm', dict(outer_interface=outer, inner_interface=inner, length_mm=int(length))
            else:
                m = re.fullmatch(r'([^•].+?) (G\d{9})', row)
                if not m or re.search(r'G\d{9}', m[1]):
                    continue
                sku = m[2]
                result = decode(p, m[1], sku)
            if not result or sku in seen:
                continue
            seen.add(sku)
            kind, title, a = result
            typed = {k: a.pop(k) for k in ('diameter_mm', 'length_mm', 'width_mm', 'height_mm', 'thickness_mm', 'material', 'clear_aperture_mm') if k in a}
            yield make(pdf, p, sku, 'optomechanics', kind, title, attributes=a, **typed)


if __name__ == '__main__':
    run('linos-mechanics', parts(), None)

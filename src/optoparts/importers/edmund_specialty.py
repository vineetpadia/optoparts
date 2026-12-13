"""Selected gratings, microscope objectives and fiber collimators from Edmund's 2026 Main Catalog."""
import argparse
import re

from .. import store
from ..schema import ComponentSpec, Offer, Part, Source
from . import base
from .edmund_mechanics import PDF, TEXT, NUM, SKU
from .edmund_mirrors import VENDOR, family_url, open_catalog

PRICE = r'\$([\d,]+\.\d{2})'
PAIR = SKU + ' ' + PRICE
SIZE = NUM + ' x ' + NUM + ' '
LIGHT = re.compile(SIZE + NUM + ' ' + NUM + r' (\d+) (±|-) *(\d+) (S and P|S|P) ' + NUM + ' ' + PAIR)
OMEGA = re.compile(SIZE + NUM + ' ' + NUM + r' (\d+) - (\d+) ' + PAIR)
OBJECTIVE = re.compile(r'(\d+)X ' + ' '.join([NUM]*4) + r'(?: \(oil immersion\))? ' + PAIR)
FIBER = re.compile(r'(<400|400 to 800|800 to 1000) ' + NUM + r' Dia\. x ' + NUM +
                   r' L (Stainless Steel|Anodized Aluminum) 0\.22 (.+)')
CONNECTORS = SKU + r'\*? ' + SKU + r'\*? ' + PRICE


def reflective(text):
    sizes = [(12.7, 12.7), (12.5, 25), (25, 25), (30, 30), (50, 50)]
    lines = [' '.join(line.split()) for line in text.splitlines() if line.strip()]
    for i, line in enumerate(lines):
        if '#' not in line:
            continue
        columns = sizes
        band = center = None
        attrs = {}
        if m := re.fullmatch(r'(\d+) (\d+) (\d+)° (\d+)’ (.+)', line):
            density, center, deg, minutes, cells = m.groups()
            attrs['blaze_angle_deg'] = int(deg) + int(minutes)/60
            code, kind, metal = '1896', 'ruled', 'Aluminum'
        elif m := re.fullmatch(r'(\d+) 700 - 30000 (\d+) ([\d.]+) (.+)', line):
            density, center, angle, cells = m.groups()
            attrs['blaze_angle_deg'] = float(angle)
            band = (700, 30000)
            columns = [sizes[j] for j in (0, 2, 3)]
            code, kind, metal = '1545', 'ruled', 'Gold'
        elif m := re.fullmatch(r'(?:n )?(\d+) (.+)', line):
            density, cells = m.groups()
            bounds = re.search(r'\((\d+) - (\d+)nm\)', lines[i+1] if i+1 < len(lines) else '')
            if not bounds:
                continue
            band = tuple(map(int, bounds.groups()))
            code, kind, metal = '1621', 'holographic', 'Aluminum'
        else:
            continue
        # Preserve empty size slots; never shift a SKU left across N/A.
        tokens = re.findall(r'N/A –|#\d{2}-\d{3} \$[\d,]+\.\d{2}', cells)
        if len(tokens) != len(columns) or ' '.join(tokens) != cells:
            continue
        attrs.update(grooves_per_mm=int(density), coating='Bare ' + metal)
        family = f'{kind.title()} Grating - Bare {metal} Coating'
        for slot, (w, h) in zip(tokens, columns):
            if pair := re.fullmatch(PAIR, slot):
                spec = ComponentSpec(subtype='reflective-' + kind, width_mm=w, height_mm=h,
                                     material='Float Glass', thickness_mm=6 if w == 12.7 else 9.5,
                                     wavelength_range_nm=band, center_wavelength_nm=center, attributes=attrs)
                yield (*pair.groups(), code, family, 'grating', f'{density} grooves/mm, {w} x {h} mm', spec)


def objectives(page, line):
    band = None
    attrs = {}
    if page == 309 and (m := re.fullmatch(r'(\d+)X (N/A|Oil) ' + NUM + r' ([\d.-]+) [\d.]+ ' + NUM + r' ([\d.-]+) ' + PAIR, line)):
        mag, medium, na, wd, focal, cover, sku, price = m.groups()
        code, family = '4694', 'Nikon CFI Plan Apochromat Lambda D Objectives'
        attrs.update(immersion=medium, cover_glass_mm=cover)
    elif page == 313 and (m := re.fullmatch(NUM + 'X ' + ' '.join([NUM]*3) + r' (\d+) - (\d+) [\d.]+ (M26|RMS) ' + PAIR, line)):
        mag, na, wd, focal, lo, hi, thread, sku, price = m.groups()
        code, family = '4452', 'SWIR Plan APO Infinity Corrected Objectives'
        attrs['thread'] = thread
        band = (int(lo), int(hi))
    elif page == 313 and (m := re.fullmatch('BD Plan Apo ' + NUM + 'X ' + ' '.join([NUM]*3) + r' (378-\d+) ' + PAIR, line)):
        mag, na, focal, wd, model, sku, price = m.groups()
        code, family = '4187', 'Mitutoyo BD Plan Apo Infinity Corrected Objectives'
        attrs['model'] = model
    else:
        return
    attrs.update(magnification=float(mag), numerical_aperture=float(na),
                 working_distance_mm=wd if '-' in wd else float(wd))
    spec = ComponentSpec(subtype='microscope', efl_mm=focal, wavelength_range_nm=band, attributes=attrs)
    yield sku, price, code, family, 'objective', f'{mag}X NA {na}, WD {wd} mm', spec


# Main p.272 has two side-by-side tables. Only the precision side prints µm
# on each row. The first (unmounted) SKU identifies the material block.
OPENING = re.compile(r'([\d.]+)(µm)? ±([\d.]+) ' + PAIR + r' (?:' + PAIR + ' ' + PAIR + '|- - - -)')
SLIT = re.compile(r'(\d+)µm ±(\d+)µm 0\.01mm ' + PAIR + ' ' + PAIR)


def apertures(line):
    for m in OPENING.finditer(line.replace(' 39-903 $', ' #39-903 $')):
        size, precision, tolerance, sku = m.groups()[:4]
        if precision:
            material = 'Stainless Steel'
            code, family, subtype = '1794', 'Precision Pinholes', 'pinhole'
        else:
            code, family, subtype = '1883', 'High Power Apertures', 'high-power-aperture'
            if sku.startswith('84-'):
                material = 'Alumina Ceramic'
            elif sku.startswith('59-'):
                material = 'Molybdenum' if sku <= '59-258' else 'Tungsten'
            elif '39-897' <= sku <= '39-905':
                material = 'Gold-Plated Copper'
            else:
                material = 'Copper'
        for i, dia in enumerate((9.5, 12.7, 25.4)):
            stock, price = m[4+2*i], m[5+2*i]
            if stock:
                spec = ComponentSpec(subtype=subtype, diameter_mm=dia, material=material,
                                     clear_aperture_mm=float(size)/1000,
                                     attributes=dict(mounted=i != 0, aperture_tolerance_pct=float(tolerance)))
                mount = f'Ø{dia} mm mount' if i else 'unmounted'
                yield stock, price, code, family, 'optomechanics', f'{size} µm, {material}, {mount}', spec
    for m in SLIT.finditer(line):
        for i, mount in ((3, 'unmounted'), (5, 'mounted')):
            spec = ComponentSpec(subtype='air-slit', material='Stainless Steel',
                                 attributes=dict(slit_width_um=int(m[1]), width_tolerance_um=int(m[2]),
                                                 slit_length_mm=3, foil_thickness_mm=0.01, mounted=i==5))
            yield m[i], m[i+1], '1845', 'Precision Air Slits', 'optomechanics', f'{m[1]} µm × 3 mm, {mount}', spec


def rows(page, text):
    if page == 218:
        yield from reflective(text)
        return
    for raw in text.splitlines():
        line = ' '.join(raw.split())
        if page == 272:
            yield from apertures(line)
        elif page in (309, 313):
            yield from objectives(page, line)
        elif page == 217:
            if m := LIGHT.fullmatch(line):
                w, h, t, density, a, op, b, pol, angle, sku, price = m.groups()
                a, b = int(a), int(b)
                band = (a-b, a+b) if op == '±' else (a, b)
                code, family = '4150', 'Coherent LightSmyth Transmission Diffraction Gratings'
                extra = dict(thickness_mm=t, material='Fused Silica')
                attrs = {'polarization': pol, 'incidence_angle_deg': float(angle)}
            elif m := OMEGA.fullmatch(line):
                w, h, density, angle, a, b, sku, price = m.groups()
                band = (int(a), int(b))
                code, family = '4622', 'Omega Optical DUV Transmission Gratings'
                extra = dict(thickness_mm=2)
                attrs = {'blaze_angle_deg': float(angle)}
            else:
                continue
            attrs['grooves_per_mm'] = float(density)
            spec = ComponentSpec(subtype='transmission', width_mm=w, height_mm=h,
                                 wavelength_range_nm=band, attributes=attrs, **extra)
            yield sku, price, code, family, 'grating', f'{density} grooves/mm, {w} x {h} mm', spec
        elif page == 320:
            for m in OBJECTIVE.finditer(line):
                mag, focal, field, wd, na, sku, price = m.groups()
                attrs = dict(magnification=int(mag), numerical_aperture=float(na),
                             working_distance_mm=float(wd), field_of_view_mm=float(field), thread='RMS')
                spec = ComponentSpec(subtype='microscope', efl_mm=focal, attributes=attrs)
                yield (sku, price, '1720', 'International Standard Microscope Objectives', 'objective',
                       f'{mag}X NA {na}, WD {wd} mm', spec)
        elif page == 225 and (m := FIBER.fullmatch(line)):
            size, dia, length, housing, cells = m.groups()
            pair = re.fullmatch(CONNECTORS + ' (?:' + CONNECTORS + '|– – –)', cells)
            if not pair:
                continue
            for start, label, material, band in [(1, 'UV/VIS', 'Fused Silica', (190, 1250)),
                                                  (4, 'VIS/NIR', 'N-BK7', (350, 2200))]:
                for col, connector in enumerate(('FC', 'SMA')):
                    sku = pair[start+col]
                    if sku:
                        attrs = dict(connector=connector, housing=housing, fiber_na=0.22,
                                     recommended_fiber_diameter_um=size)
                        spec = ComponentSpec(subtype='fiber-optic', diameter_mm=dia, length_mm=length,
                                             material=material, wavelength_range_nm=band, attributes=attrs)
                        yield (sku, pair[start+2], '3640', 'Fiber Optic Collimators', 'fiber-collimator',
                               f'{connector} {label}, {size} µm fiber', spec)


def build(page, date, row):
    sku, price, code, family, category, detail, spec = row
    url = family_url(code)
    offer = Offer(vendor=VENDOR, sku=sku, url=url, currency='USD', unit_price=float(price.replace(',', '')),
                  buyable=True, in_stock=None, retrieved_at=date)
    source = Source(kind='catalog-pdf', url=url, retrieved_at=date, note=f'Edmund Optics 2026 Main Catalog, page {page}')
    part = Part(id=f'{VENDOR}:{sku}', vendor=VENDOR, part_number=sku, title=f'{family}, {detail}',
                category=category, family=family, component=spec, offer=offer, sources=[source])
    path = store._path(part)
    if path.exists() and Part.model_validate_json(path.read_text()) != part:
        raise base.Skip('conflicting existing record')
    return part


def items(text, date):
    pages = text.split('\f')
    for page in (217, 218, 225, 272, 309, 313, 320):
        for row in rows(page, pages[page-1]):
            yield f'{VENDOR}:{row[0]}', lambda p=page, r=row: build(p, date, r)


def cli(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    base.run('edmund-specialty', items(TEXT.read_text(), open_catalog(PDF).date), dry_run=args.dry_run)

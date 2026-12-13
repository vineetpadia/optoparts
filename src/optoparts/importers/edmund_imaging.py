"""Fixed focal length machine vision optics from the local Edmund V263 catalog."""
import argparse
import re
import subprocess

from .. import store
from ..schema import ComponentSpec, Offer, Part, Source
from . import base
from .edmund_mirrors import VENDOR, family_url, open_catalog
from .edmund_telecentric import PDF

PAGES = (69,70,72,73,75,76,78,79,80,81,91,92,94,95,98,99,100,102,103,105,107,
         109,110,112,114,118,119,120,121,123,125,126,140,141,142,143)
PRICE = re.compile(r'(?:(?:(NO IR-CUT|IR-CUT), )?f/([\d.]+)|'
                   r'(?:(VIS-NIR|VIS NIR|VIS|SWIR) )?Stock No\.|Cx Lens|Primary WD [\d∞ -]+mm(?: - ∞)?)'
                   r' */ *Price #(\d{2}-\d{3})\*? \$([\d,]+\.\d{2})')


def listings(page, text):
    blue = 140 <= page <= 143
    codes = re.findall(r'www.edmundoptics.com/(\d+)', text)
    series = re.search(r'([\w+]+) Series Fixed Focal Length Lenses', ' '.join(text.split()))
    if not codes or (not blue and not series):
        raise ValueError(f'Unexpected lens header on page {page}')
    focal = mount = None
    for raw in text.splitlines():
        line = ' '.join(raw.split())
        if m := re.match(r'^(\d+(?:\.\d+)?)mm(?:$| (?!-))', line):
            focal, mount = float(m[1]), None
        if m := re.search(r'Lens Mount: ([\w-]+)', line):
            mount = 'TFL-Mount' if m[1] == 'TFL' else m[1]
        prices = list(PRICE.finditer(line))
        if not prices or not focal or not mount:
            continue
        # Blue and Rugged Blue share a row. Never infer column from a lone price.
        if len(prices) != (2 if blue and page != 143 else 1):
            continue
        for col, m in enumerate(prices):
            ir, stop, band, sku, cost = m.groups()
            name = ('Blue' if col == 0 else 'Rugged Blue') if blue else series[1]
            family = name + (' Series M12 Lenses' if blue else ' Series Fixed Focal Length Lenses')
            attrs = {'mount': mount}
            title = f'{family}, {focal:g}mm, {mount}'
            if stop:
                attrs['f_number'] = float(stop)
                title += f', f/{stop}'
            if ir:
                attrs['ir_cut'] = ir == 'IR-CUT'
                title += ', ' + ir
            if band:
                attrs['spectral_band'] = band.replace(' ', '-')
                title += ', ' + attrs['spectral_band']
            spec = ComponentSpec(subtype='fixed-focal-length', efl_mm=focal, attributes=attrs)
            yield sku, float(cost.replace(',', '')), codes[col], family, title, spec


# Reviewed V263 column headings, in printed order (center, FWHM), nm.
VISIBLE = {
    184: [(325,106),(470,85),(518,95),(525,92),(548,290),(590,78),(633,70),(660,66),(880,135)],
    185: [(324,105),(470,85),(505,90),(525,80),(550,300),(590,75),(635,60),(660,60),(850,160)],
}
SWIR = [(940,55),(1000,150),(1070,None),(1300,35),(1450,35),(1475,None),(1550,190),(1550,35)]
FILTER_ROW = re.compile(r'(M[\d.]+ x [\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) (.+)')
SKU = r'#\d{2}-\d{3}'
COST = r'\$\d+\.\d{2}'


def filters(page, text):
    for raw in text.splitlines():
        m = FILTER_ROW.fullmatch(' '.join(raw.split()))
        if not m:
            continue
        thread, diameter, thickness, aperture, cells = m.groups()
        if re.fullmatch(f'(?:{SKU} ){{9}}{COST}', cells):
            columns = VISIBLE[page]
            prices = [cells.split()[-1]] * 9
        elif page == 185 and re.fullmatch(' '.join([SKU + ' ' + COST]*8), cells):
            columns = SWIR
            prices = cells.split()[1::2]
        else:
            continue
        family = ('High Performance ' if page == 184 else '') + 'Mounted Machine Vision Filters'
        if columns is SWIR:
            family += ' for SWIR'
        for i, (sku, cost, (wl, width)) in enumerate(zip(re.findall(SKU, cells), prices, columns, strict=True)):
            kind = 'bandpass' if width else 'longpass'
            attrs = {'thread': thread, 'mounted': True}
            if columns is SWIR and i in (3, 4, 7):
                attrs['interference'] = True
            spec = ComponentSpec(subtype=kind, diameter_mm=diameter, thickness_mm=thickness,
                                 clear_aperture_mm=aperture, center_wavelength_nm=wl if width else None,
                                 bandwidth_nm=width, cut_wavelength_nm=None if width else wl, attributes=attrs)
            label = f'{wl}/{width} nm' if width else f'{wl} nm'
            title = f'{family}, {thread}, {label} {kind}'
            yield sku[1:], float(cost[1:]), '3726' if page == 184 else '4298', family, title, spec


def build(page, date, row):
    sku, price, code, family, title, spec = row
    url = family_url(code)
    part = Part(id=f'{VENDOR}:{sku}', vendor=VENDOR, part_number=sku, title=title,
                category='filter' if page in VISIBLE else 'imaging-lens', family=family, component=spec,
                offer=Offer(vendor=VENDOR, sku=sku, url=url, currency='USD', unit_price=price,
                            buyable=True, in_stock=None, retrieved_at=date),
                sources=[Source(kind='catalog-pdf', url=url, retrieved_at=date,
                                note=f'Edmund Optics 2026 Imaging Optics Catalog (V263), page {page}')])
    path = store._path(part)
    if path.exists() and Part.model_validate_json(path.read_text()) != part:
        raise base.Skip('conflicting existing record')
    return part


def items(pages, date):
    seen = set()
    for page in (*PAGES, *VISIBLE):
        parse = filters if page in VISIBLE else listings
        for row in parse(page, pages[page-1]):
            if row[0] in seen:
                raise ValueError(f'Duplicate imaging SKU {row[0]}')
            seen.add(row[0])
            yield f'{VENDOR}:{row[0]}', lambda p=page, r=row: build(p, date, r)


def cli(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    cat = open_catalog(PDF)
    pages = subprocess.check_output(['pdftotext', '-layout', PDF, '-'], encoding='utf8').split('\f')
    base.run('edmund-imaging', list(items(pages, cat.date)), dry_run=args.dry_run)

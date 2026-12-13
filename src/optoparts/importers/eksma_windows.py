"""Offline EKSMA windows from pdftotext -layout (2022 Optical Components)."""
import re

from .eksma_catalog import DATE, PDF, SITE, UV_FS, run
from ..schema import Coating, ComponentSpec, Offer, Part, Source

# PDF page: window SKU prefix, material, clear aperture percentage. Exclude
# the XPW crystals (80), lenses and silicon mirrors (83).
IR = {76: ('510', 'LiF', 90), 77: ('520', 'MgF2', 90), 78: ('530', 'CaF2', 90),
      79: ('540', 'BaF2', 90), 81: ('550', 'Sapphire', 80),
      82: ('560', 'ZnSe', 90), 84: ('580', 'Ge', 80)}
NUM = r'(\d+(?:\.\d+)?)\s+'
PRICE = r'(\d+)(?=\s|$)'
PAIR = r'(2(?:20|25|26|30)-\d{4})\s+' + PRICE
FLAT = re.compile(NUM * 3 + r'(?:(λ/10|λ/4)\s+(\d+\s+arc(?:min|sec))\s+)?'
                  + PAIR + r'(?:\s+' + PAIR + r')?\s*$')


def _part(page, sku, price, spec, coating=None):
    size = (f'Ø{spec.diameter_mm:g}' if spec.diameter_mm else
            f'{spec.width_mm:g} × {spec.length_mm:g}')
    family = spec.subtype.replace('-', ' ').capitalize()
    title = f'{spec.material} {family.lower()}, {size} × {spec.thickness_mm:g} mm'
    return Part(id=f'eksma:{sku}', vendor='eksma', part_number=sku, title=title,
                category='window', family=family, component=spec, coating=coating,
                offer=Offer(vendor='eksma', sku=sku, url=SITE, currency='EUR',
                            unit_price=price, buyable=True, retrieved_at=DATE),
                sources=[Source(kind='catalog-pdf', url=SITE, retrieved_at=DATE,
                                note=f'{PDF} p. {page}; catalogue price (not live); stock not verified')],
                checks={'price_source': 'catalogue', 'catalog_rev': '20220510'})


def _flats(page, text):
    for line in text.splitlines():
        row = FLAT.search(line)
        if not row:
            continue
        a, b, t, flatness, parallel, sku, price, other, cost = row.groups()
        prefix = sku[:3]
        if page != {'226': 13, '220': 14, '225': 14, '230': 15}[prefix]:
            continue
        if (prefix in ('220', '226')) != bool(flatness):
            continue
        variants = [(sku, price, UV_FS)]
        if page == 14:
            if not other or other != prefix + '-1' + sku[5:]:
                continue
            variants = [(sku, price, 'BK7'), (other, cost, UV_FS)]
        elif other:
            continue
        for code, eur, material in variants:
            if prefix == '225':
                yield _part(page, code, eur, ComponentSpec(
                    subtype='rectangular-window', material=material, width_mm=a, length_mm=b,
                    thickness_mm=t, attributes={'flatness': 'λ/10 @ 633 nm', 'parallelism': '<30 arcsec'}))
                continue
            if page == 15:
                subtype = 'optical-flat'
                attrs = {'first_surface_flatness': 'λ/20 @ 633 nm', 'second_surface_flatness': '2λ @ 633 nm'}
            else:
                subtype = 'precision-thin-window' if page == 13 else 'precision-window'
                attrs = {'flatness': f'{flatness} @ 633 nm', 'parallelism': '<' + ' '.join(parallel.split()),
                         'clear_aperture': '>90% of diameter'}
            # Explicit ordering instructions, even when both diameters coincide.
            for suffix, diameter in [('M', a), ('E', b)]:
                yield _part(page, code + suffix, eur, ComponentSpec(
                    subtype=subtype, material=material, diameter_mm=diameter,
                    thickness_mm=t, attributes=attrs))


def _infrared(page, text):
    prefix, material, aperture = IR[page]
    grade = r'(UV|IR)\s+grade\s+' + material + r'\s+' if page <= 78 else '()'
    pattern = re.compile(NUM * 2 + grade + rf'({prefix}-\d{{4}})\s+' + PRICE)
    for line in text.splitlines():
        for row in pattern.finditer(line):
            d, t, quality, sku, price = row.groups()
            attrs = {'grade': quality} if quality else {}
            subtype = 'window'
            if page == 78 and sku in {'530-6121', '530-6131', '530-6151'}:
                subtype = 'protective-window'
                attrs['parallelism'] = '<10 arcmin'
            if page == 81:
                attrs['orientation'] = 'C-cut'
            coating = None
            if page in (82, 84):
                # ZnSe tables side by side; Ge uses two three-row groups.
                if page == 82:
                    coated = sku in {'560-6122', '560-6253', '560-6383', '560-6505', '560-6766'}
                else:
                    coated = sku.startswith('580-61')
                coating = (Coating(kind='AR', text='AR/AR @ 10.6 µm',
                                   aoi_deg=(0, 0) if page == 82 else None)
                           if coated else Coating(kind='uncoated'))
            yield _part(page, sku, price, ComponentSpec(
                subtype=subtype, diameter_mm=d, thickness_mm=t, material=material,
                clear_aperture_mm=float(d) * aperture / 100, attributes=attrs), coating)


def parse(text):
    for page, body in enumerate(text.split('\f'), 1):
        if 13 <= page <= 15:
            yield from _flats(page, body)
        elif page in IR:
            yield from _infrared(page, body)


def cli(argv):
    run(argv, 'eksma-windows', parse)


if __name__ == '__main__':
    raise SystemExit(cli(None))

"""Offline import of Hamamatsu selection guides (pdftotext -layout)."""
import re
from pathlib import Path

CACHE = Path('.cache/catalogs/hamamatsu')
# Guide revision, inclusive PDF pages, type-number prefix, subtype, description, material.
TABLES = [
    ('si_apd_kapd0001e', 7, 18, 'S', 'apd', 'Si avalanche photodiode', 'Si'),
    ('si_pd_kspd0001e', 6, 42, 'S', 'photodiode', 'Si photodiode', 'Si'),
    ('psd_kpsd0001e', 5, 6, 'S', 'psd', 'Position sensitive detector', None),
    ('infrared_kird0001e', 4, 10, 'G', 'photodiode', 'InGaAs PIN photodiode', 'InGaAs'),
    ('infrared_kird0001e', 11, 11, 'G', 'apd', 'InGaAs avalanche photodiode', 'InGaAs'),
    ('infrared_kird0001e', 12, 17, 'P', 'infrared-detector', 'Infrared detector', None),
    ('infrared_kird0001e', 18, 18, 'T', 'thermopile', 'Thermopile detector', None),
    ('infrared_kird0001e', 19, 19, 'K', 'two-color-detector', 'Two-color detector', None),
    ('ingaas_is_kmir1037e', 6, 12, 'G', 'image-sensor', 'InGaAs image sensor', 'InGaAs'),
    ('image_sensor_kmpd0002e', 11, 20, 'S', 'ccd', 'CCD image sensor', None),
    ('image_sensor_kmpd0002e', 22, 32, 'S', 'cmos', 'CMOS image sensor', None),
    ('image_sensor_kmpd0002e', 34, 37, 'S', 'x-ray-sensor', 'X-ray image sensor', None),
]
# Only the left type-number column; graph labels far to the right often
# contain families, abbreviated numbers and even individual pixel labels.
ROW = re.compile(r'^ {0,24}([A-Z]\d{4,5}[A-Z]?(?:-[A-Z0-9]+)*)(?:\*\d*)?(?=\s|$)')
NM = re.compile(r'\b(\d{3,4}) to (\d{3,4})\b')
UM = re.compile(r'\b(0\.\d+|[12](?:\.\d+)?) to ([12](?:\.\d+)?)\b')


def rows(text, prefix):
    for line in text.splitlines():
        match = ROW.match(line)
        if match and match[1].startswith(prefix):
            yield match[1], ' '.join(line[match.end():150].split())


def specs(cells, subtype, material, page):
    # Merged cells are not carried forward: the text layer centers them
    # vertically and does not indicate where a group begins or ends.
    attrs = {}
    spec = {'material': material, 'attributes': attrs}
    if subtype in ('photodiode', 'apd', 'psd', 'cmos', 'image-sensor', 'two-color-detector'):
        micro = material == 'InGaAs' or subtype == 'two-color-detector'
        match = (UM if micro else NM).search(cells)
        if match and 'Green' not in cells:  # not the full RGB device range
            lo, hi = (round(float(x) * (1000 if micro else 1)) for x in match.groups())
            if lo < hi:
                spec['wavelength_range_nm'] = (lo, hi)
    if subtype in ('photodiode', 'apd', 'infrared-detector'):
        diameter = re.search(r'[ϕɸφ](\d+(?:\.\d+)?)', cells)
        if diameter:
            attrs['photosensitive_diameter_mm'] = float(diameter[1])
    if subtype == 'ccd':
        pixels = re.search(r'\b(\d{3,4})\s*×\s*(\d+)\b', cells)
        if pixels:
            attrs['effective_pixels_horizontal'] = int(pixels[1])
            attrs['effective_pixels_vertical'] = int(pixels[2])
    if subtype == 'psd':
        attrs['dimensions'] = 1 if page == 5 else 2
        area = re.match(r'(\d+(?:\.\d+)?)\s*×\s*(\d+(?:\.\d+)?)', cells)
        if area:
            attrs['photosensitive_width_mm'] = float(area[1])
            attrs['photosensitive_height_mm'] = float(area[2])
    return spec


def parts(root=CACHE):
    from ._catalog import make

    seen = set()
    for guide, first, last, prefix, subtype, title, material in TABLES:
        text = root / f'{guide}.pdf.txt'
        if not text.exists():
            continue
        pages = text.read_text(encoding='utf-8').split('\f')
        for page, body in enumerate(pages[first-1:last], first):
            for sku, cells in rows(body, prefix):
                if sku not in seen:
                    seen.add(sku)
                    yield make(text.with_suffix(''), page, sku, 'detector', subtype,
                               f'{title} {sku}', **specs(cells, subtype, material, page))


def cli(argv):
    from ._catalog import run
    return run('hamamatsu', parts(), argv)


if __name__ == '__main__':
    import sys
    raise SystemExit(cli(sys.argv[1:]))

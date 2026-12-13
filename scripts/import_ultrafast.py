"""Import unique printed UFI designs and LAYERTEC stock items from cached layout text."""
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs'
UFI = 'ultrafast-innovations/UFI_Product_Catalogue.pdf'
LAYER = 'layertec/LAYERTEC_Catalog.pdf'


def ufi_rows(page, text):
    lines = [' '.join(x.split()) for x in text.splitlines() if x.strip()]
    if not lines or not 26 <= page <= 354 or 'Details' not in text:
        return
    # One design per page. Keep suffixes and whitespace as printed; a pair is one design.
    m = re.fullmatch(r'(.+(?:MIRROR|REFLECTOR|PAIR|DISPERSION|REFLECTIVITY)|BEAM SPLITTER|THIN-FILM POLARIZER) '
                     r'([A-Z]+ ?\d+[\w]*(?: _[\w]+)?|IRIC|HRVLT|UBCM|BS_NP)', lines[0])
    if not m:
        return
    design, sku = m.groups()
    category = {'BEAM SPLITTER': 'beamsplitter', 'THIN-FILM POLARIZER': 'polarizer'}.get(design, 'catalog-mirror')
    body = ' '.join(lines[1:])
    spec = {}
    centers = re.findall(r'Central wavelength (\d+(?:\.\d+)?) nm', body.replace(',', '.'))
    if len(centers) == 1:
        spec['center_wavelength_nm'] = float(centers[0])
    # Require both labels and exactly one nm value preceding each. Never mix bands.
    if body.count('range low end') == body.count('range high end') == 1:
        first, _, rest = body.partition('range low end')
        second = rest.partition('range high end')[0]
        values = [re.findall(r'\b(\d+(?:\.\d+)?) nm', s) for s in (first, second)]
        if all(len(v) == 1 for v in values):
            lo, hi = (float(v[0]) for v in values)
            if 0 < lo < hi and lo <= spec.get('center_wavelength_nm', lo) <= hi:
                spec['wavelength_range_nm'] = (lo, hi)
    attrs = {}
    if aoi := re.search(r'Angle of Incidence in degrees (\d+(?:\.\d+)?(?:[,/-] ?\d+(?:\.\d+)?)*)', body):
        attrs['AOI_deg'] = aoi[1]
    if second := re.search(r'Second angle of incidence (\d+(?:\.\d+)?)\b', body):
        attrs['second_AOI_deg'] = float(second[1])
    if gdd := re.search(r'Nominal GDD (-?\d+(?:\.\d+)?) fs2', body):
        attrs['nominal_GDD_fs2'] = float(gdd[1])
    if attrs:
        spec['attributes'] = attrs
    yield sku, category, design.lower().replace(' ', '-'), lines[0], spec


# Stock pages have two independent columns. Match the dimensions at the START of
# each row, not the item number (which can be well past the column midpoint).
ROW = re.compile(r'(?:Ø\s*([\d.]+)|([\d.]+)\s*[x×]\s*([\d.]+))\s*(?:mm²?)?\s*\|\s*t\s*([\d.]+)'
                 r'\s*(?:mm)?(?:\s*\|\s*CC\s*(\d+))?\s+([A-Z]\d(?:\s+[a-z])?)\s+'
                 r'5\s*/\s*\d+\s*x\s*[\d.]+\s+(\d{6})\s+\d+\s*€')
HEADING = re.compile(r'((?:Laser|Pump|Turning|Chirped|Protected (?:Silver|Gold|Aluminum)|Unprotected Gold) Mirror(?: Pair)?|'
                     r'GTI-Mirror|(?:Non-Polarizing )?Beamsplitter|Separator|Window|(?:Thin Film )?Polarizer|'
                     r'Short Wave Pass Filter|Output Coupler)(?= |,|$)')


def layer_rows(page, text):
    if not 102 <= page <= 127 or 'Item #' not in text:
        return
    headers = [None, None]
    for line in text.splitlines():
        for cell in re.finditer(r'\S.*?(?= {3,}|$)', line):
            label = ' '.join(cell[0].split())
            if (h := HEADING.match(label)) and '. .' not in label:
                headers[cell.start() >= 60] = (h[1], label)
        for row in ROW.finditer(line):
            header = headers[row.start() >= 60]
            if not header:
                continue
            name, label = header
            category = ('polarizer' if 'Polarizer' in name else 'beamsplitter' if 'Beamsplitter' in name or name == 'Separator'
                        else 'window' if name == 'Window' else 'filter' if 'Filter' in name else 'catalog-mirror')
            diameter, width, height, thickness, cc, substrate, sku = row.groups()
            attrs = {'substrate': ' '.join(substrate.split())}
            spec = dict(thickness_mm=float(thickness), attributes=attrs)
            if diameter:
                spec['diameter_mm'] = float(diameter)
            else:
                spec.update(width_mm=float(width), height_mm=float(height))
            if cc:
                attrs['CC_mm'] = float(cc)
            if aoi := re.search(r' (\d+(?:\.\d+)?(?: – ?\d+)?)°', label):
                attrs['AOI_deg'] = aoi[1]
            if wave := re.search(r', (\d+) – (\d+) nm$', label):
                spec['wavelength_range_nm'] = tuple(map(float, wave.groups()))
            elif wave := re.search(r', (\d+) nm(?:,|$)', label):
                spec['center_wavelength_nm'] = float(wave[1])
            yield sku, category, name.lower().replace(' ', '-'), f'{label} {sku}', spec


def parts(pdf, parser):
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')
    rows = [(n, row) for n, text in enumerate(pages, 1) for row in parser(n, text)]
    counts = Counter(row[0].replace(' ', '').casefold() for _, row in rows)
    for page, (sku, category, subtype, title, spec) in rows:
        # Some repeated design names describe different optics. Do not invent variants.
        if counts[sku.replace(' ', '').casefold()] == 1 and spec:
            yield make(pdf, page, sku, category, subtype, title, **spec)


if __name__ == '__main__':
    for path, parser in [(UFI, ufi_rows), (LAYER, layer_rows)]:
        records = list(parts(ROOT / path, parser))
        for part in records:
            store.save(checked(part))
        print(path, len(records))

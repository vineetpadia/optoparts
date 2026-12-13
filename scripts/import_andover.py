"""Import printed stock numbers only from Andover Rev4 and Z-Optics 250525."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make


# These page numbers refer to the PDFs, not the printed folios. Only read
# individual size cells; never complete a row from the column headings.
TABLES = {
    21: r'\d+HC\d+', 27: r'(?:JOHN|KRON)-[UBVRI]', 30: r'\d{3}FN(?:46|52)',
    31: r'\d{3}ABND', 33: r'775FW82', 34: r'375FV86|645FK84|850FK84|800FB72',
    35: r'\d{3}FD\d{2}', 40: r'\d{3}(?:FH90|FL07)',
    42: r'\d{3}SC01', 43: r'IRWS[1-6]00', 46: r'(?:GE|SI)BBAR-\d+-\d+',
    48: r'\d+\.\d+ILP', 50: r'\d+\.\d+GA\d+', 51: r'\d{3}FNIR',
    54: r'[S\d]\d{2}FG(?:09|11)', 55: r'\d{3}FG(?:13|01|03)', 56: r'\d{3}FG0[357]',
}
SIZE = r'-(12\.5|25|50|50S|165S|31M|50M)(?!\S)'


def andover(page, line):
    if page == 19:  # two independent tables side by side
        for m in re.finditer(r'\b(\d+) (\d+) (\d+) (\d+-\d+)nm (\1HC\2-25)(?!\S)', line):
            yield m[5], 'bandpass', dict(center_wavelength_nm=int(m[1]), bandwidth_nm=int(m[2]),
                diameter_mm=25, attributes={'min_transmission_%': int(m[3]), 'OD4_avg_blocking_nm': m[4]})
        return
    if page not in TABLES:
        return
    cells = list(re.finditer(r'(?<!\S)(' + TABLES[page] + ')' + SIZE, line))
    if not cells:
        return
    prefix = line[:cells[0].start()].strip()
    for cell in cells:
        sku, code, size = cell[0], cell[1], cell[2]
        if code != cells[0][1]:  # e.g. inconsistent Yellow middle column
            continue
        if size.endswith('S'):
            # Some tables label the S column Ø, unlike the others.
            spec = {} if page in (31, 33, 34, 35) else dict(width_mm=int(size[:-1]), height_mm=int(size[:-1]))
        else:
            spec = dict(diameter_mm=float(size.rstrip('M')))
        if page == 21:
            m = re.search(r'(\d+\.?\d*) (\d+) ± ([\d.]+) (.+) (\d+-\d+)nm$', prefix)
            if not m or not code.endswith('HC' + m[2]):
                continue
            kind = 'bandpass'
            spec.update(center_wavelength_nm=float(m[1]), bandwidth_nm=int(m[2]),
                        attributes={'FWHM_tolerance_nm': float(m[3]), 'transmission_%': m[4],
                                    'OD4_avg_blocking_nm': m[5]})
        elif page == 27:
            kind = 'astronomy'
            spec.update(attributes={'band': code[-1], 'system': code.split('-')[0],
                                    'mounted': size.endswith('M')})
        elif page in (30, 31, 51):
            m = re.match(r'(\d+\.\d+) (\d+\.\d+)', prefix)
            if not m or float(m[1]) != int(code[:3]) / 100:
                continue
            kind = 'ND-absorptive' if page == 31 else 'ND-metallic'
            spec.update(optical_density=float(m[1]), attributes={'nominal_transmission_%': float(m[2])})
            if page == 30:
                glass = code.endswith('52')
                spec.update(material='Glass' if glass else 'Fused Silica',
                            wavelength_range_nm=(350 if glass else 250, 2000))
            elif page == 51:
                spec.update(material='Germanium', wavelength_range_nm=(2000, 14000))
        elif page in (33, 34):
            kind, angle = {'775FW82': ('hot-mirror', 0), '375FV86': ('UV-cold-mirror', 45),
                           '645FK84': ('cold-mirror', 45), '850FK84': ('cold-mirror', 0),
                           '800FB72': ('IR-suppressing', 0)}[code]
            spec.update(attributes={'AOI_deg': angle})
        elif page == 35:
            kind = 'dichroic'
            spec.update(thickness_mm=1, attributes={'color': prefix.split()[-1]})
        elif page in (40, 42):
            m = re.search(r'\b(\d+)(?:nm)?(?: (\d+-\d+) (\d+-\d+))?$', prefix)
            if not m or code[:3] != m[1][:3]:
                continue
            kind = 'shortpass' if 'FL' in code else 'longpass'
            attrs = {'cut_point_%': 50}
            if m[2]:
                attrs.update(rejection_band_nm=m[2], transmission_band_nm=m[3])
            spec.update(cut_wavelength_nm=int(m[1]), attributes=attrs)
        elif page == 43:
            kind = 'infrared'
            materials = ['Silicon', 'Germanium', 'Sapphire', 'Water-Free Fused Silica',
                         'Calcium Fluoride', 'Zinc Selenide']
            spec.update(material=materials[int(code[4])-1], thickness_mm=1)
        elif page == 46:
            kind = 'AR-coated'
            spec.update(material=prefix.split()[1], attributes={'AR_coating_um': prefix.split()[0]})
        elif page == 48:
            m = re.fullmatch(r'(\d+\.\d+)±(\d+\.\d+)', prefix)
            if not m or code != m[1] + 'ILP':
                continue
            kind = 'longpass'
            spec.update(cut_wavelength_nm=round(float(m[1])*1000),
                        attributes={'cut_point_%': 5, 'cut_tolerance_um': float(m[2])})
        elif page == 50:
            m = re.search(r'(\d+\.\d+) ± [\d.]+µm (\d+) ± \d+nm', prefix)
            if not m:
                continue
            kind = 'bandpass'
            spec.update(center_wavelength_nm=round(float(m[1])*1000), bandwidth_nm=int(m[2]))
        else:
            kind = 'bandpass' if page == 54 else 'heat-absorbing' if code.endswith('13') else 'longpass'
            spec.update(material='Colored Glass', thickness_mm=3)
        yield sku, kind, spec


NUM = r'\d+(?:\.\d+)?'
NOMINAL = rf'({NUM})(?:±({NUM}))?'


def z_optics(page, line):
    # A single order code can have many diameters. Do not turn the
    # wrapped dimensions column into a single diameter or invented suffixes.
    if 2 <= page <= 14:
        m = re.match(rf'(FIL0(\d+)-(\d+(?:R\d+)?)(?:-[\dR]+)+) {NOMINAL} {NOMINAL}(?= |$)', line)
        if not m or abs(int(m[2])-float(m[4])) > 1 or float(m[3].replace('R', '.')) != float(m[6]):
            return
        attrs = {}
        if m[5]:
            attrs['center_tolerance_nm'] = float(m[5])
        if m[7]:
            attrs['FWHM_tolerance_nm'] = float(m[7])
        extra = re.match(r' (\d+)%? (\d+-\d+|-) (\d+)(?: |$)', line[m.end():])
        if extra:
            if not m[1].endswith(f'-{extra[1]}-{extra[3]}'):
                return
            attrs.update({'transmission_%': int(extra[1]), 'blocking_OD': int(extra[3])})
            if extra[2] != '-':
                attrs['blocking_range_nm'] = extra[2]
        yield m[1], 'bandpass', dict(center_wavelength_nm=float(m[4]), bandwidth_nm=float(m[6]), attributes=attrs)
    elif page in (15, 16):
        m = re.match(r'(FIL[12]\d+-\d+) (\d+) (\d+)-(\d+) (\d+)\b', line)
        if m and int(m[3]) < int(m[2]) < int(m[4]):
            yield m[1], 'shortpass' if page == 15 else 'longpass', dict(
                cut_wavelength_nm=int(m[2]), wavelength_range_nm=(int(m[3]), int(m[4])),
                attributes={'blocking_OD': int(m[5])})
    elif page in (17, 18):
        m = re.fullmatch(rf'(FIL3-[\d/-]+) (\d+) ([\d-]+) ([\d-]+) ({NUM})\*({NUM})\*({NUM})', line)
        if m:
            yield m[1], 'dichroic', dict(width_mm=float(m[5]), height_mm=float(m[6]), thickness_mm=float(m[7]),
                attributes={'AOI_deg': int(m[2]), 'reflection_nm': m[3], 'transmission_nm': m[4]})
    elif page == 19:
        m = re.fullmatch(rf'(FIL4[\dR-]+) (\d+) (\d+) (\d+-\d+) ({NUM})', line)
        if m:
            yield m[1], 'notch', dict(center_wavelength_nm=int(m[2]), bandwidth_nm=int(m[3]),
                attributes={'transmission_range_nm': m[4], 'blocking_OD': float(m[5])})
    elif page == 20:
        m = re.match(rf'(FIL5-[\d/]+-[\dR]+) ({NUM}) (\d+)~(\d+) ({NUM})\b', line)
        if m:
            yield m[1], 'neutral-density', dict(optical_density=float(m[5]),
                wavelength_range_nm=(int(m[3]), int(m[4])), attributes={'transmission_%': float(m[2])})


def parts(root=Path('.cache/catalogs')):
    for vendor, name, parser, brand in [
        ('andover', 'Andover_Optical-Filters-Catalog_Rev4.pdf', andover, 'Andover'),
        ('z-optics', 'Filter-Catalogue-250525.pdf', z_optics, 'Z-Optics'),
    ]:
        pdf = root / vendor / name
        records = {}
        conflicts = set()
        for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
            for line in text.splitlines():
                for sku, kind, spec in parser(page, ' '.join(line.split())):
                    category = 'window' if vendor == 'andover' and page in (43, 46) else 'filter'
                    part = make(pdf, page, sku, category, kind, f'{brand} {sku} {kind} {category}', **spec)
                    if records.setdefault(sku, part).component != part.component:
                        conflicts.add(sku)
        for sku, part in records.items():
            if sku not in conflicts:
                yield part


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--dry-run', action='store_true')
    args = cli.parse_args()
    records = [checked(p) for p in parts()]
    if not args.dry_run:
        for part in records:
            store.save(part)
    print(Counter(p.vendor for p in records))

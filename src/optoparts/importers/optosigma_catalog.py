"""Spec-only OptoSigma tables. OCR located the tables; rows transcribed from PDF renders.

Each repeated block below is complete for the listed sizes only. Pin the scans
rather than guessing at OCR substitutions (especially C/0, S/5 and decimal points).
"""
from hashlib import sha256
from pathlib import Path

from .. import store
from ._catalog import make, run

ROOT = Path(__file__).resolve().parents[3] / '.cache/catalogs/optosigma'


def filters(pdf):
    transmission = [('001', .1, .07), ('01', 1, .5), ('05', 5, 1), ('10', 10, 2),
                    ('13', 12.5, 2), ('20', 20, 2), ('25', 25, 2.5), ('30', 30, 3),
                    ('40', 40, 4), ('50', 50, 5), ('70', 70, 5)]
    for page, shape in [(6, 'C'), (9, 'S')]:
        for d in (10, 15, 20, 25, 30, 40, 50):
            size = dict(diameter_mm=d) if shape == 'C' else dict(width_mm=d, height_mm=d)
            for code, t, tol in transmission:
                yield make(pdf, page, f'AND-{d}{shape}-{code}', 'filter', 'ND-absorptive',
                           f'Absorptive neutral density filter, {t}% average transmission',
                           **size, wavelength_range_nm=(400, 700),
                           attributes={'average_transmission_%': t, 'tolerance_±%': tol})

    for page, series, nm, diameters in [(12, 'FND', 550, (15, 20, 25, 30, 50)),
                                        (14, 'FNDU', 300, (20, 25, 30, 50))]:
        blocks = [(f'{series}-{d}C02', d, None) for d in diameters]
        blocks.extend((f'M{series}-{d}', d, ca) for d, ca in [(25, 17), (30, 22), (52, 47)])
        for prefix, d, ca in blocks:
            for t in (.1, 1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 92):
                yield make(pdf, page, f'{prefix}-{t}', 'filter', 'ND-reflective',
                           f'Reflective neutral density filter, {t}% at {nm} nm',
                           diameter_mm=d, clear_aperture_mm=ca,
                           attributes={'mounted': ca is not None, 'transmission_%': t,
                                       'test_wavelength_nm': nm})


def holders(pdf):
    # Part suffix, compatible optic diameter, thickness limits, aperture, axis height.
    rows = {
        3: [('10S', 10, 2, 7, 7, 15), ('12.7S', 12.7, 2, 7, 10, 15),
            ('15S', 15, 2, 10, 12, 20), ('20S', 20, 2, 13, 17, 20),
            ('25S', 25, 2, 11, 22, 25), ('25.4S', 25.4, 2, 7, 22, 25),
            ('30S', 30, 2, 7, 26, 25), ('30AS', 30, 3, 12, 26, 25),
            ('40S', 40, 2, 13, 37, 30), ('40AS', 40, 3, 15, 37, 30),
            ('50S', 50, 3, 13, 46, 35), ('50AS', 50, 3, 19, 46, 35),
            ('50.8S', 50.8, 2, 13, 47, 35), ('60AS', 60, 3, 16, 56, 40)],
        4: [('10', 10, 3, 6, 7, 15), ('15', 15, 3, 10, 12, 20),
            ('20', 20, 3, 12, 17, 20), ('25', 25, 3, 10, 21, 25),
            ('25.4', 25.4, 3, 6, 22, 25), ('30', 30, 3, 6, 26, 25),
            ('30A', 30, 3, 12, 26, 25), ('38.1', 38.1, 3, 12, 34, 30),
            ('40', 40, 3, 12, 36, 30), ('40A', 40, 4, 14, 36, 30),
            ('50', 50, 3, 12, 45, 35), ('50A', 50, 4, 18, 45, 35),
            ('50.8', 50.8, 3, 12, 46, 35), ('52', 52, 3, 15, 47, 40),
            ('60', 60, 3, 15, 55, 40), ('60A', 60, 4, 21, 55, 40),
            ('80', 80, 3, 15, 73, 50), ('80A', 80.4, 4, 23, 73, 50),
            ('100', 100, 4, 18, 93, 60), ('100A', 100, 4, 22, 93, 60),
            ('130', 130, 4, 18, 122, 75), ('150', 150, 5, 20, 142, 85)],
    }
    for page, block in rows.items():
        for code, d, lo, hi, ca, axis in block:
            yield make(pdf, page, f'LHF-{code}', 'optomechanics', 'fixed-lens-holder',
                       f'Fixed lens holder for {d} mm optics', material='Aluminum',
                       clear_aperture_mm=ca, attributes={'optic_diameter_mm': d,
                       'optic_thickness_min_mm': lo, 'optic_thickness_max_mm': hi,
                       'optical_axis_height_mm': axis, 'finish': 'Black anodized'})

    for d, outer, inner in [(10, 10.85, 7), (12.7, 13.55, 9.7), (15, 15.85, 12),
                            (20, 20.85, 17), (25, 25.85, 22), (25.4, 26.25, 22),
                            (30, 30.85, 27), (38.1, 38.95, 35), (40, 40.85, 37),
                            (50, 50.85, 46), (50.8, 51.65, 47), (52, 52.85, 48),
                            (60, 60.85, 56), (80, 81.1, 75), (100, 101.1, 95),
                            (130, 131.1, 124), (150, 151.1, 144)]:
        attrs = {'quantity': 5, 'inner_diameter_mm': inner}
        yield make(pdf, 6, f'RR-{d}-5', 'optomechanics', 'retaining-ring',
                   f'Retaining rings, {outer} mm OD (5)', diameter_mm=outer, material='Aluminum',
                   thickness_mm=3 if d <= 60 else 3.5 if d == 80 else 4,
                   attributes={**attrs, 'screw_pitch_mm': .75 if d <= 60 else 1})
        yield make(pdf, 6, f'DR-{d}-5', 'optomechanics', 'resin-ring',
                   f'Resin rings, {d} mm OD (5)', diameter_mm=d, material='POM',
                   thickness_mm=1 if d <= 60 else 1.5 if d <= 100 else 2, attributes=attrs)


SILICA = 'Synthetic fused silica'


def prisms(pdf):
    standard = '05 07 10 12.7 15 20 25 25.4 30'
    for series in ('RPB1', 'RPB2', 'RPB3', 'RPB4', 'RPB5'):
        for code in standard.split():
            d = float(code)
            yield make(pdf, 5, f'{series}-{code}-550', 'prism', 'right-angle',
                       f'{series} coated right-angle prism, {d:g} mm', width_mm=d, height_mm=d,
                       attributes={'damage_threshold_J/cm²': 4 if series in ('RPB1', 'RPB5') else .25,
                                   'pulse_width_ns': 10, 'repetition_rate_Hz': 20})
    sizes = '05 07 10 15 20 25 30 40 50'
    for series, grade, codes, flatness, quality in [
        ('RPB', '2L', '01 02 03 04 ' + sizes, 'λ/2', '20-10'),
        ('RPB', '10H', sizes, 'λ/10', '10-5'),
        ('RPSQ', '4M', standard, 'λ/4', '10-5'),
        ('RPSQ', '2L', sizes, 'λ/2', '20-10'),
        ('RPSQ', '10H', '05 07 10 15 20 25 30', 'λ/10', '10-5'),
    ]:
        for code in codes.split():
            d = float(code)
            yield make(pdf, 7, f'{series}-{code}-{grade}', 'prism', 'right-angle',
                       f'Right-angle prism, {d:g} mm, {flatness}', width_mm=d, height_mm=d,
                       material='BK7' if series == 'RPB' else SILICA,
                       attributes={'surface_flatness': flatness, 'scratch_dig': quality})


def cubes(pdf):
    four = (10, 12.7, 15, 20)
    three = (10, 15, 20)
    five = (5, *four)
    for page, series, nm, sizes, rs, material in [
        (32, 'PBSHP', 355, four, '>97', SILICA), (32, 'PBSHP', 532, four, '>97', 'BK7'),
        (32, 'PBSHP', 1064, four, '>97', 'BK7'),
        (35, 'PBS', 405, three, '>97', None), (35, 'PBS', 441.6, three, '>97', None),
        (35, 'PBS', 457.9, three, '>97', None), (35, 'PBS', 488, three, '>98', None),
        (35, 'PBS', 532, four, '>98', None), (35, 'PBS', 632.8, five, '>98', None),
        (35, 'PBS', 670, five, '>98', None), (35, 'PBS', 780, five, '>98', None),
        (35, 'PBS', 830, five, '>98', None), (35, 'PBS', 1064, three, '>97', None),
        (35, 'PBS', 1550, five, '>97', None),
    ]:
        for d in sizes:
            yield make(pdf, page, f'{series}-{d}-{round(nm * 10)}', 'beamsplitter', 'cube-polarizing',
                       f'{series} polarizing beamsplitter cube, {nm} nm', center_wavelength_nm=nm,
                       width_mm=d, height_mm=d, length_mm=d, material=material,
                       attributes={'S_reflectance_%': rs})
    # Omit slash-coded rows (not portable filename identifiers).
    for code, band, material, tp, rs in [(250, (235, 265), SILICA, '>85', '>90'),
                                         (350, (330, 370), SILICA, '>85', '>95'),
                                         (550, (450, 650), 'BK7', '>85', '> Average 85'),
                                         (800, (750, 850), 'BK7', '>92', '>97')]:
        for d in four:
            yield make(pdf, 33, f'PBSW-{d}-{code}', 'beamsplitter', 'cube-polarizing',
                       f'Broadband polarizing beamsplitter cube, {band[0]}–{band[1]} nm',
                       width_mm=d, height_mm=d, length_mm=d, material=material,
                       wavelength_range_nm=band, attributes={'P_transmission_%': tp, 'S_reflectance_%': rs})


TABLES = {
    'Filters': (filters, 'b65a389e1cc65651ed027f02bd9de5ed8a4bd25bf5f77a2f4dbfa8e731ccb333'),
    'Lens-Holders': (holders, '72fc253d2d780c51e07a24c9620cc60d2bc4dc6d7c78f87d22408e275842b640'),
    'Prisms': (prisms, '60134deb3c715ecb5cec45073600b971dda49776a59cbbed45f78f40681ebe83'),
    'Beamsplitters': (cubes, '6698669c3ac3e8ae645c65dd18bab76c0fe33201920cc88cefb8b6f42df80909'),
}


def parts(root=ROOT):
    seen = {p.name.casefold(): p.name for p in (store.PARTS_DIR / 'optosigma').glob('*.json')}
    for name, (rows, digest) in TABLES.items():
        pdf = root / f'{name}.pdf'
        if sha256(pdf.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Recheck transcribed tables against changed scan: {pdf}')
        for part in rows(pdf):
            filename = store._path(part).name
            if seen.setdefault(filename.casefold(), filename) == filename:
                yield part  # _catalog.checked retains differing exact-path records.


def cli(argv=None):
    run('optosigma_catalog', parts(), argv)


if __name__ == '__main__':
    cli()

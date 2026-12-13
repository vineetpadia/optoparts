"""OptoSigma scanned lens tables. OCR used for navigation; rows from page images."""
from pathlib import Path

from ._catalog import make


_BK7_COATINGS = {'': None, 'M': (400, 700), 'IR1': (633, 1064), 'IR2': (750, 1550)}


def _economy(pdf):
    # S-SLB has its own selection, not the full SLB grid. Only the plano
    # tables give the nominal focal code as the actual focal length.
    for page, groups in [
        (31, [(6, (8, 10)), (7, (20, 40)), (8, (10, 15, 25, 40)),
              (10, (15, 20, 25, 30, 40, 50, 60, 70, 100)),
              (15, (20, 25, 30, 40, 50, 60, 70, 80, 90, 100, 120, 150)),
              (20, (25, 30, 40, 50, 60, 70, 80, 90, 100, 120, 150, 170, 200)),
              (25, (30, 35, 40, 50, 70, 80, 90, 100, 120, 150, 200))]),
        (32, [(30, (35, 40, 50, 60, 70, 80, 90, 100, 120, 150, 170, 200, 250, 300, 350)),
              (40, (50, 60, 70, 80, 90, 100, 120, 150, 170, 200, 250, 1000)),
              (50, (70, 90, 100, 120, 150, 170, 200)), (60, (70, 100, 120, 150)),
              (80, (150, 250)), (100, (150, 200, 250, 300, 500, 1000))]),
        (35, [(10, (15, 20, 30, 100)), (15, (25, 30)), (20, (25, 30, 40, 50, 60)),
              (25, (40,)), (30, (60, 200))]),
    ]:
        for d, codes in groups:
            for code in codes:
                yield from _economy_row(pdf, page, d, code, -code if page == 35 else code, False)
    for page, d, pairs in [
        (33, 5, [(8, 8.4), (20, 20.2)]), (33, 6, [(6, 6.4)]), (33, 8, [(8, 8.6)]),
        (33, 10, [(10, 10.8), (15, 15.6), (20, 20.5), (40, 40.4)]),
        (33, 15, [(15, 16), (20, 20.8), (30, 30.6), (40, 40.6)]),
        (33, 20, [(30, 31), (40, 40.7), (50, 50.7)]),
        (33, 25, [(35, 36.1), (50, 50.8), (60, 60.8), (70, 70.7)]),
        (33, 30, [(30, 31.7), (40, 41.3)]),
        (33, 40, [(40, 42.1), (50, 51.7), (60, 61.4), (100, 101), (150, 150.8)]),
        (33, 50, [(150, 151.2), (200, 201)]), (35, 10, [(10, -9.7)]),
        (35, 15, [(15, -14.7)]), (35, 20, [(50, -49.7)]), (35, 30, [(100, -99.7)]),
    ]:
        for code, f in pairs:
            yield from _economy_row(pdf, page, d, code, f, True)


def _economy_row(pdf, page, d, code, f, bi):
    shape = ('bi' if bi else 'plano-') + ('convex' if f > 0 else 'concave')
    base = f"S-SLB-{d:02}{'B' if bi else ''}-{code:02}{'P' if f > 0 else 'N'}"
    for coat, band in _BK7_COATINGS.items():
        yield make(pdf, page, base + coat, 'catalog-lens', shape, f'Economy {shape} lens {base}{coat}',
                   diameter_mm=d, material='BK7', efl_mm=f, wavelength_range_nm=band,
                   attributes={'coating': coat or 'uncoated', 'design_wavelength_nm': 546.1})


def _cylinders(pdf):
    # A (vertical) x B (horizontal), per drawings on pp. 36 and 43.
    short = (15, 20, 25, 30, 40)
    long = (25, 30, 40, 50, 60, 70, 80, 100, 130, 150, 200, 250, 300, 400, 500, 700, 1000)
    positive = [
        (37, 10, (10, 20, 70), short), (37, 15, (15, 25, 70), short[1:]),
        (37, 20, (20, 30), long), (38, 20, (40,), long), (38, 20, (50,), long[7:]),
        (38, 20, (70,), long[:8]), (38, 30, (30,), long[3:]), (39, 30, (40, 50), long[3:]),
    ]
    negative = [
        (44, 10, (10, 20), short), (44, 15, (15, 25), short[1:]), (44, 20, (20,), long[:13]),
        (44, 20, (50,), long[7:13]), (44, 30, (30,), long[3:13]),
        (44, 30, (40,), long[3:7]), (44, 30, (50,), long[7:13]),
    ]
    for series, material in [('CLB', 'BK7'), ('CLSQ', 'Synthetic fused silica')]:
        bk = series == 'CLB'
        rows = [*positive, (38, 20, (100,), (130, 150, 200, 300) if bk else long[8:]),
                (39, 30, (100,), long[8:11] if bk else long[8:]), *negative,
                (44, 20, (40,), long[:7])]
        if bk:
            rows.extend([(39, 30, (70,), long[3:8]), (44, 20, (30,), long[7:13])])
        coatings = _BK7_COATINGS if bk else {'': None}
        for page, a, widths, focals in rows:
            convex = page != 44
            suffix, shape = ('P', 'plano-convex') if convex else ('N', 'plano-concave')
            if not bk:
                page += 3 if convex else 1
            for b in widths:
                for f in focals:
                    for coat, band in coatings.items():
                        sku = f'{series}-{a}{b}-{f}{suffix}{coat}'
                        yield make(pdf, page, sku, 'cylindrical-lens', shape,
                                   f'{material} {shape} cylindrical lens {sku}', width_mm=b, height_mm=a,
                                   material=material, efl_mm=f if convex else -f, wavelength_range_nm=band,
                                   attributes={'coating': coat or 'uncoated', 'design_wavelength_nm': 546.1})
    for d, f, back in [(3, 2.2, .7), (4, 2.9, .9), (5, 3.7, 1.2)]:
        for length in (6, 8, 10):
            sku = f'RODB-{d:02}L{length:02}'
            yield make(pdf, 47, sku, 'cylindrical-lens', 'rod', f'Rod lens {sku}', diameter_mm=d,
                       length_mm=length, material='BK7', efl_mm=f, attributes={'bfl_mm': back})


def _special(pdf):
    for sku, w, h, f in [('FEL-5860R03-42.07PM', 60, 58, 42.07), ('FEL-46S03-38.24PM', 46, 46, 38.24)]:
        yield make(pdf, 48, sku, 'catalog-lens', 'fly-eye', f'Fly-eye lens {sku}', width_mm=w,
                   height_mm=h, efl_mm=f, wavelength_range_nm=(400, 700))
    for f, pitch in [(5, .05), (10, .05), (15, .05), (20, .08)]:
        sku = f'FRL-50S-{f:02}P'
        yield make(pdf, 49, sku, 'catalog-lens', 'fresnel', f'Fresnel lens {sku}', width_mm=50,
                   height_mm=50, thickness_mm=2, efl_mm=f, clear_aperture_mm=2*f,
                   attributes={'prism_pitch_mm': pitch})
    for suffix, band, nm, focals in [
        ('', (400, 2000), 588, (.54, 1.09, 1.63, 2.72, 4.35)),
        ('1', (400, 700), 633, (.55, 1.09, 1.64, 2.73, 4.37)),
        ('2', (700, 900), 830, (.55, 1.10, 1.65, 2.75, 4.41)),
        ('3', (1300, 1550), 1300, (.56, 1.11, 1.67, 2.78, 4.45)),
    ]:
        for d, code, f in zip((1, 2, 3, 5, 8), (.54, 1.1, 1.7, 2.8, 4.35), focals, strict=True):
            sku = f'MS-{d:02}-{code}P{suffix}'
            yield make(pdf, 51, sku, 'catalog-lens', 'ball', f'Micro sphere {sku}', diameter_mm=d,
                       material='LaSF9', efl_mm=f, wavelength_range_nm=band,
                       attributes={'focal_length_wavelength_nm': nm})
    for shape, glass, groups in [
        ('plano-convex', 'LaSF9', [(1.5, (1, 1.5)), (2, (1.5, 2, 2.5, 3)), (3, (2.5, 3, 4))]),
        ('plano-convex', 'SK2', [(3, (6,)), (4, (4, 6, 8, 10))]),
        ('biconvex', 'SK2', [(3, (3,)), (4, (4,))]),
        ('biconvex', 'BK7', [(3, (4, 6)), (4, (6, 8))]),
        ('plano-concave', 'LaSF9', [(2, (-4,)), (3, (-6,)), (4, (-8,))]),
        ('biconcave', 'LaSF9', [(2, (-2,)), (4, (-4,))]),
    ]:
        for d, focals in groups:
            for f in focals:
                b = 'B' if shape.startswith('bi') else ''
                sku = f"SLM-{str(d).zfill(2)}{b}-{str(abs(f)).zfill(2)}{'P' if f > 0 else 'N'}"
                yield make(pdf, 53, sku, 'catalog-lens', shape, f'{shape} micro lens {sku}',
                           diameter_mm=d, material=glass, efl_mm=f)
    for page, series, material, focals in [
        (58, 'SLCFU', 'CaF2', (50, 100, 150, 200)), (59, 'SLSH', 'Sapphire', (50, 100, 200)),
        (62, 'SLSI', 'Silicon', (25, 50, 100)), (63, 'SLGE', 'Germanium', (25, 50, 100)),
    ]:
        for f in focals:
            sku = f'{series}-25-{f}P'
            yield make(pdf, page, sku, 'catalog-lens', 'plano-convex', f'{material} plano-convex lens {sku}',
                       diameter_mm=25, material=material, efl_mm=f)
    for code, diameter in [(19, 19.05), (20, 20), (25.4, 25.4)]:
        for f in ((38.1, 63.5) if code == 25.4 else (38.1, 50.8, 63.5)):
            sku = f'SLZS2-{code}-{f}PCO2'
            yield make(pdf, 61, sku, 'catalog-lens', 'meniscus', f'CO2 laser meniscus lens {sku}',
                       diameter_mm=diameter, material='ZnSe', efl_mm=f)


def _aspheres(pdf):
    for page, rows in [
        (54, [(15, 12, .50), (15, 31.7, .19), (20, 12, .67), (20, 31.7, .25)]),
        (55, [(12, 8.5, .56), (12, 10.5, .46), (18, 12, .60), (18, 15.5, .46), (19, 17, .45),
              (24, 18, .53), (25, 20, .50), (30, 23.5, .51), (30, 26.5, .45), (32.5, 23.5, .55),
              (38, 34.5, .44), (50, 39, .51), (50, 50, .40)]),
    ]:
        for d, f, na in rows:
            sku = f'AGL-{d}-{f}P'
            shape = 'plano-convex' if page == 54 else 'condenser'
            yield make(pdf, page, sku, 'asphere', shape, f'Aspheric {shape} lens {sku}',
                       diameter_mm=d, efl_mm=f, attributes={'NA': na})
    for d, f, tc, e, g in [
        (10, 8, 3.9, .54, .54), (10, 10, 4, .44, .44), (15, 12, 5.5, .54, .54),
        (20, 15, 7, .55, .61), (20, 18, 7.3, .51, .51), (25, 20, 7.85, .57, .58),
        (25, 24, 7.85, .49, .49), (30, 24, 9, .56, .56), (40, 30, 13.5, .60, .61),
        (50, 38, 17, .60, .61),
    ]:
        for letter, nm, na in [('E', 546.1, e), ('G', 780, g)]:
            for grade, limit in [('A', .1), ('B', .5)]:
                sku = f'AGL-{d}-{letter}{grade}-{f:02}P'
                yield make(pdf, 57, sku, 'asphere', 'polished', f'Precision polished asphere {sku}',
                           diameter_mm=d, efl_mm=f, thickness_mm=tc, center_wavelength_nm=nm,
                           attributes={'NA': na, 'convex_surface_irregularity_um': f'<{limit}'})


def _achromats(pdf):
    # Nominal focal code and actual tabulated focal length are distinct.
    for page, d, pairs in [
        (2, 10, [(20,20), (25,25), (30,30.1), (40,40), (50,50), (60,60.1), (70,69.9), (80,80.1), (100,100.5)]),
        (2, 12.7, [(25,25.1), (30,30), (40,40.1), (50,50.1), (60,60), (70,69.9), (80,79.9), (100,100.1)]),
        (2, 15, [(25,25.2), (30,30.1), (40,40.1), (50,50.1), (60,59.9), (70,70.2), (80,79.9), (100,100)]),
        (2, 20, [(30,30.6), (40,40.1), (50,50.2), (60,60.2), (70,70.1), (80,79.9), (100,99.5),
                 (120,120.3), (150,149.8), (170,170), (200,200.1), (220,220), (250,250), (300,300)]),
        (2, 25, [(40,40.9), (50,50.1), (60,60.1), (70,69.9), (80,80), (100,100.2), (120,119.8),
                 (150,149.6), (170,170.4), (200,200.1), (220,222), (250,250.8), (300,300)]),
        # p.3 duplicates the 50PM specs for 40PM; omit that conflicting row.
        (3, 25.4, [(50,50.1), (60,60.1), (70,69.9), (80,80), (100,100.2), (120,119.8), (150,149.6),
                   (170,170.4), (200,200.1), (220,222), (250,250.8), (300,300)]),
        (3, 30, [(50,50.3), (60,60.3), (70,70.8), (80,80.3), (100,100.7), (120,120.1), (150,150),
                 (170,169.9), (200,200.2), (220,220.2), (250,249.7), (300,300.4), (350,350),
                 (400,400), (450,450), (500,500)]),
        (3, 40, [(60,60.2), (70,70.3), (80,80.2), (100,99.9), (120,120), (150,150.1), (170,169.7),
                 (200,199.7), (220,220.7), (250,249.1), (300,300.5), (350,349.9), (400,399.7),
                 (450,450), (500,500)]),
        (4, 50, [(80,81), (100,100.5), (120,120.2), (150,150.7), (170,169.8), (200,200.1),
                 (220,220.7), (250,249.4), (300,299.5), (350,350.2), (400,400), (450,451.5),
                 (500,500.3), (600,599.9), (700,700), (800,800), (1000,1000)]),
        (4, 50.8, [(100,100.5), (120,120.2), (150,150.7), (200,200.1), (250,249.4), (300,299.5),
                   (400,400), (500,500.3), (700,700), (1000,1000)]),
        (4, 60, [(170,170.8), (200,200.3), (250,250), (500,499.1), (600,597.9)]),
        (4, 80, [(150,149.7), (200,200.8), (300,299.8), (500,502.6), (800,800.6)]),
        (4, 100, [(200,200.6), (300,297.3), (500,499.6), (800,799.5), (1000,998.1)]),
        (5, 15, [(20,19.9), (25,25), (30,30.1), (50,50.2)]),
        (5, 25, [(30,30), (40,40.1), (50,50.2), (100,100.4)]),
        (6, 25, [(50,-49.94), (100,-99.94)]),
    ]:
        for code, f in pairs:
            prefix, suffix = {5: ('DL', 'PNIR'), 6: ('DL', 'NM')}.get(page, ('DLB', 'PM'))
            sku = f'{prefix}-{d}-{code}{suffix}'
            yield make(pdf, page, sku, 'catalog-lens', 'achromatic-doublet', f'Achromatic lens {sku}',
                       diameter_mm=d, efl_mm=f, wavelength_range_nm=(700, 1550) if page == 5 else None)
            economy = {10: (20,25,40,50,100), 15: (25,30,40,50,80,100),
                       20: (30,40,50,60,70,80,100,120,150,200), 25: (50,70,100,120,150),
                       30: (60,100,120,150,200,300)}
            if prefix == 'DLB' and code in economy.get(d, ()):
                yield make(pdf, 7, 'S-' + sku, 'catalog-lens', 'achromatic-doublet',
                           f'Economy achromatic lens S-{sku}', diameter_mm=d, efl_mm=f)
    for f, back in [(25,18.2), (50,46.4), (100,97.1)]:
        sku = f'CDL-1515-{f}PM'
        yield make(pdf, 8, sku, 'cylindrical-lens', 'achromatic', f'Achromatic cylindrical lens {sku}',
                   width_mm=15, height_mm=15, efl_mm=f, attributes={'bfl_mm': back})
    for page, series, rows in [
        (9, 'ATL-30', [(40,40.2,22,.34,30.1), (50,49.4,22,.27,39), (60,58.9,22,.23,49)]),
        (9, 'NADL-30', [(80,80.1,13,.17,71.8), (100,99.8,13,.14,91.9), (150,150,12,.09,142.1), (200,199.8,12,.07,193.1)]),
        (10, 'UDL-30', [(50,50.4,17,.27,39.3), (80,80,14,.17,72.4), (100,100.1,13,.14,92.5)]),
        (10, 'NUDL-30', [(150,151.5,16,.09,137.1), (200,200.3,16,.07,185.2)]),
        (10, 'UDL-40', [(80,80.3,17,.23,70.1)]),
        (10, 'NUDL-40', [(100,100,18,.19,87.7), (150,149,18,.12,134.4), (200,201.2,18,.09,185.5), (250,249.7,19,.07,230.7)]),
        (10, 'UDL-50', [(100,100.8,20,.24,89.1)]),
        (10, 'NUDL-50', [(150,149.7,21,.16,136.3), (200,200,22,.12,179.9), (250,252.4,21,.09,233), (300,300.9,22,.08,278.8)]),
    ]:
        for code, f, length, na, wd in rows:
            sku = f'{series}-{code}P' + ('Y2' if page == 9 else '')
            yield make(pdf, page, sku, 'catalog-lens', 'achromatic', f'Achromatic lens {sku}',
                       length_mm=length, efl_mm=f, attributes={'NA': na, 'working_distance_mm': wd})


def _objectives(pdf):
    # Part number, magnification, focal length, NA, working distance.
    for page, kind, rows in [
        (1, 'glass-compensated-uv', [
            ('PFL-20-UV-AG-LC07-A',20,10,.36,15.15), ('PFL-20-UV-AG-LC11-A',20,10,.36,15.20),
            ('PFL-50-UV-AG-LC07-A',50,4,.42,11.99), ('PFL-50-UV-AG-LC11-A',50,4,.42,11.99),
            ('PFL-80-UV-AG-LC07',80,2.5,.55,9.78), ('PFL-80-UV-AG-LC11',80,2.5,.55,9.65)]),
        (3, 'glass-compensated-nuv', [
            ('PAL-20-NUV-LC07-A',20,10,.40,17.35), ('PAL-20-NUV-LC11-A',20,10,.40,17.40),
            ('PAL-50-NUV-LC07-A',50,4,.45,15.05), ('PAL-50-NUV-LC11-A',50,4,.45,15.01),
            ('PAL-50-NUV-HR-LC07-A',50,4,.65,9.91), ('PAL-50-NUV-HR-LC11-A',50,4,.65,9.89),
            ('PAL-100-NUV-LC07-A',100,2,.5,15), ('PAL-100-NUV-LC11-A',100,2,.5,15)]),
        (5, 'glass-compensated-nir', [
            ('PAL-20-NIR-LC07',20,10,.4,19.98), ('PAL-20-NIR-LC11',20,10,.4,19.85),
            ('PAL-50-NIR-L-LC07',50,4,.45,15.01), ('PAL-50-NIR-L-LC11',50,4,.45,14.97),
            ('PAL-50-NIR-HR-LC07',50,4,.67,10.48)]),
        (6, 'glass-compensated-nir', [('PAL-20-NIR(780)-LC07',20,10,.45,17.2), ('PAL-50-NIR(780)-LC07',50,4,.8,3.8)]),
        (9, 'uv-nuv', [('PFL-10-UV/NUV-AG',10,20,.2,13.5), ('PFL-20-UV/NUV-AG-A',20,10,.36,15.07),
                       ('PFL-50-UV/NUV-AG-A',50,4,.42,12)]),
        (10, 'uv', [('PFL-10-UV-AG',10,20,.2,13.5), ('PFL-20-UV-AG-A',20,10,.36,15.07),
                    ('PFL-50-UV-AG-A',50,4,.42,12), ('PFL-80-UV-AG-LC00',80,2.5,.55,10)]),
        (11, 'nuv', [('PAL-20-NUV-A',20,10,.4,17.25), ('PAL-50-NUV-A',50,4,.45,15.1),
                     ('PAL-50-NUV-HR-L',50,4,.65,10), ('PAL-100-NUV-A',100,2,.57,11.23), ('PAL-100-NUV-HR',100,2,.7,10)]),
        (12, 'nir', [('PAL-10-NIR',10,20,.3,31), ('PAL-20-NIR-LC00',20,10,.4,20.2),
                     ('PAL-20-NIR-HR-LC00',20,10,.45,20), ('PAL-50-NIR-L',50,4,.45,15.1), ('PAL-50-NIR-HR-LC00',50,4,.67,10)]),
        (14, 'long-working-distance', [('EPL-5',5,40,.13,11.6), ('EPL-10',10,20,.3,6.4), ('EPLE-20',20,10,.4,11.1),
                                       ('EPLE-50',50,4,.55,8.2), ('EPLE-100',100,2,.8,2)]),
        (15, 'long-working-distance', [('PAL-2-B',2,100,.055,34), ('PAL-5',5,40,.14,41), ('PAL-10-A',10,20,.3,34),
                                       ('PAL-20-L-A',20,10,.3,31.1), ('PAL-50-L-A',50,4,.42,20.7)]),
        (16, 'microscope', [('OBL-10',10,16.6,.25,5.5), ('OBL-20',20,9,.4,1.7),
                            ('OBL-40',40,4.5,.65,.6), ('OBL-60',60,2.91,.85,.3)]),
        (17, 'reflective', [('OBLR-10A',10,19.9,.2,16), ('OBLR-20A',20,10,.35,7),
                            ('OBLR-30A',30,6.7,.41,5), ('OBLR-40A',40,5,.49,3.5)]),
    ]:
        for sku, mag, f, na, wd in rows:
            yield make(pdf, page, sku, 'objective', kind, f'{mag}× {kind} objective {sku}', efl_mm=f,
                       wavelength_range_nm=(350, 7000) if page == 17 else None,
                       attributes={'magnification': mag, 'NA': na, 'working_distance_mm': wd})


def _focusing(pdf):
    for page, kind, rows in [
        (1, 'YAG', [
            ('NYTL-25-20PY1',20,22,.50,9), ('NYTL-30-30PY1',30,22,.45,19.1),
            ('NYTL-30-40PY1',40,19,.33,30.9), ('NYTL-30-50PY1',50,19,.25,41.4),
            ('NYDL-30-60PY1',59.9,17,.23,41.1), ('NYDL-30-80PY1',79.9,15,.17,67.6),
            ('NYDL-30-100PY1',100.1,14,.14,88.4), ('NYDL-30-150PY1',149.3,12,.09,140)]),
        (2, 'fiber', [
            ('HFTLSQ-15-20PF1',20,16,.30,13.7), ('HFTLSQ-20-30PF1',30.3,21,.28,22),
            ('HFTLSQ-30-40PF1',40,31,.34,24.9), ('HFTLSQ-30-50PF1',50,28,.27,35.4),
            ('HFTLSQ-30-60PF1',60.1,23,.22,51.4), ('HFTLSQ-30-80PF1',80,23,.17,71.7),
            ('HFTLSQ-30-100PF1',100,23,.14,92.7), ('HFDLSQ-30-150PF1',150,18,.09,131),
            ('HFTLSQ-50-100PF1',99.9,35,.24,84.2), ('HFDLSQ-50-200PF1',199.6,23,.12,185.7),
            ('HFDLSQ-50-300PF1',300,23,.08,286.2)]),
        (4, 'excimer', [
            ('ETL-30-40P',39.6,22,.34,31.1), ('ETL-30-50P',49.8,22,.27,41.6),
            ('ETL-30-60P',59.7,22,.23,52.4), ('ETL-30-80P',79.8,22,.17,73.2),
            ('NEDL-30-100P',99.9,12,.14,94.6), ('NEDL-30-150P',149.3,12,.09,144.6),
            ('NEDL-30-200P',199.3,12,.07,194.7), ('EDL-50-100P',100.4,20,.24,87.1),
            ('EDL-50-150P',149.6,20,.16,137.9), ('EDL-50-200P',199.1,20,.12,187.8),
            ('EDL-50-250P',249,20,.09,238), ('EDL-50-300P',298.6,20,.08,288)]),
    ]:
        for sku, f, length, na, wd in rows:
            yield make(pdf, page, sku, 'catalog-lens', f'{kind.lower()}-focusing',
                       f'{kind} laser focusing lens {sku}', length_mm=length, efl_mm=f,
                       attributes={'NA': na, 'working_distance_mm': wd})
    for d, holder, thread, aperture in [(21,24,22,18), (27,30,28,23), (33,36,34,29)]:
        yield make(pdf, 3, f'PG-{d}', 'window', 'protective', f'Protective windows PG-{d}',
                   diameter_mm=d, thickness_mm=1, attributes={'pack_quantity': 10, 'coating': 'uncoated'})
        yield make(pdf, 3, f'PGH-{holder}', 'optomechanics', 'window-retainer',
                   f'Protective window retainer PGH-{holder}', diameter_mm=holder, material='Aluminum',
                   attributes={'thread': f'M{thread} P0.75', 'window_diameter_mm': d, 'bore_mm': aperture})
    for page, rows in [
        (5, [('100-266T',266,100.4,135.9), ('150-266T',266,149.9,205.1), ('100-355T',355,99.85,136.1),
             ('100-355THG',355,100.1,60.94), ('150-355T',355,150.2,207.2), ('100-532T',532,100.3,121.1),
             ('300-1064',1064,299.8,361.6), ('100-1064T',1064,100.3,123.1)]),
        (6, [('100-532L',532,100.2,114.7), ('100-1064L',1064,99.93,109.6), ('150-1064B',1064,152.1,168.6),
             ('220-1064L',1064,220,254.2), ('270-1064',1064,273,318.9)]),
        (7, [(f'{f}-10600',10600,f,wd) for f, wd in [(75,57.8), (100,85.8), (150,139), (200,181.2),
                                                     (250,232.7), (300,283.6), (340,344.7), (400,414.5)]]),
    ]:
        for code, nm, f, wd in rows:
            yield make(pdf, page, f'fθ-{code}', 'catalog-lens', 'f-theta', f'F-theta lens fθ-{code}',
                       center_wavelength_nm=nm, efl_mm=f, attributes={'working_distance_mm': wd})


def parts(root: Path):
    pdf = root / 'Lenses.pdf'
    yield from _economy(pdf)
    yield from _cylinders(pdf)
    yield from _special(pdf)
    yield from _aspheres(pdf)
    yield from _achromats(root / 'Achromatic-Lenses.pdf')
    yield from _objectives(root / 'Objective-Lenses.pdf')
    yield from _focusing(root / 'Focusing-Lenses.pdf')

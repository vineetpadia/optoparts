"""OptoSigma scan tables, transcribed from rendered PDF pages (not OCR)."""
from pathlib import Path

from ._catalog import make


SILICA = 'Synthetic fused silica'


def _band(value):
    if isinstance(value, tuple):
        return dict(wavelength_range_nm=value)
    return dict(center_wavelength_nm=value)


def _splitters(pdf):
    sizes = (10, 15, 20)
    for page, lines in [(4, (266, 355, 405, 488, 514.5, 532)),
                        (5, (632.8, 670, 780, 830, 1064, 1300, 1550))]:
        for nm in lines:
            for edge in ((5, *sizes) if nm == 632.8 else sizes):
                sku = f'NPCH-{edge:02}-{round(nm * 10)}'
                tol = {266: 10, 355: 7, 405: 7}.get(nm, 5)
                yield make(pdf, page, sku, 'beamsplitter', 'cube-nonpolarizing',
                           f'Non-polarizing cube half mirror {sku}', width_mm=edge,
                           height_mm=edge, length_mm=edge, center_wavelength_nm=nm,
                           material=SILICA if nm in (266, 355) else 'BK7',
                           attributes={'transmission_%': f'50±{tol}'})

    medium = (10, 12.7, 15, 20, 25, 30)
    for page, series, kind, rows in [
        (6, 'HBCH', 'hybrid', [('550', (400, 700), sizes), ('NIR', (700, 1100), sizes),
                              ('IR', (1300, 1550), sizes)]),
        (7, 'CSCH', 'chromium', [('550', (400, 700), (*sizes, 25, 30, 40, 50)),
                                ('800', (750, 850), sizes)]),
        (8, 'CSMH', 'dielectric', [('405', (390, 410), medium),
                                  ('550', (400, 700), (5, 7, *medium, 40, 50)),
                                  ('800', (750, 850), medium), ('1400', (1300, 1550), (10, 12.7, 20))]),
    ]:
        for code, band, edges in rows:
            for edge in edges:
                sku = f'{series}-{str(edge).zfill(2)}-{code}'
                yield make(pdf, page, sku, 'beamsplitter', f'cube-{kind}',
                           f'{kind.title()} cube half mirror {sku}', wavelength_range_nm=band,
                           width_mm=edge, height_mm=edge, length_mm=edge)

    # Plate rows: diameter, thickness, wedged variant.
    standard = [(25.4, 3, False), (30, 3, False), (50, 5, False)]
    laser = [(30, 3, False), (30, 5, True), (50, 5, False), (50, 8, True)]
    for page, series, name, rows in [
        (10, 'PMH', 'Ultra broadband', [('25/7', (250, 700), SILICA, standard),
                                      ('3/10', (300, 1000), SILICA, standard),
                                      ('6/18', (600, 1800), 'BK7', standard),
                                      ('4/20', (400, 2000), 'BK7', standard)]),
        (14, 'PSMH', 'Laser line', [('157', 157, 'CaF2', standard[1:]),
                                  ('193', 193, SILICA, laser), ('248/266', (248, 266), SILICA, laser),
                                  ('308/355', (308, 355), SILICA, laser),
                                  ('405', (390, 410), 'BK7', laser), ('1064', 1064, 'BK7', laser)]),
        (16, 'PSCH', 'Chromium', [('550', (400, 700), None, [standard[0], *laser[:2], (40, 4, False),
                                                           *laser[2:], (60, 6, False), (100, 10, False),
                                                           (100, 15, True)]),
                                 ('800', (750, 850), None, [standard[0], *laser])]),
    ]:
        for code, band, material, shapes in rows:
            for diameter, thickness, wedge in shapes:
                variant = 'P' if code == '157' else '10W' if wedge else '10'
                sku = f'{series}-{diameter}C{thickness:02}-{variant}-{code}'
                yield make(pdf, page, sku, 'beamsplitter', 'plate', f'{name} plate half mirror {sku}',
                           diameter_mm=diameter, thickness_mm=thickness, material=material, **_band(band))


def _polarizers(pdf):
    calcite = (350, 2300)
    groups = [
        (11, 'glan-thompson', 'GTPB', (200, 900), '', (18, 21, 24.5, 32.5)),
        (11, 'glan-thompson', 'GTPC', calcite, '', (23, 28, 33, 45.5)),
        (11, 'glan-thompson', 'GTPC', calcite, '', (26, 32, 38, 53)),
        (12, 'glan-laser', 'GLP2', calcite, '', (21, 24.5, 26.2, 33.3, 42.3)),
        (13, 'glan-taylor', 'GYPC', calcite, '', (15, 17, 19, 23, 29)),
        (14, 'wollaston', 'WPPB', (190, 3500), '', (14, 16, 18, 23, 28)),
        (14, 'wollaston', 'WPPC', calcite, '', (14, 16, 18, 23, 28)),
    ]
    for band, suffix, lengths in [
        ((200, 270), '-2/3', (29, 31, 31, 38.6, 48.9)),
        ((300, 700), '-3/7', (25, 25, 26, 33.4, 43.6)),
        ((700, 3000), '-7/30', (23, 24.7, 25.9, 33, 43.6)),
    ]:
        groups.append((12, 'glan-laser', 'GLPB2', band, suffix, lengths))
        groups.append((13, 'glan-taylor', 'GYPB', band, suffix, (15, 17, 19, 23, 29)))
    for page, kind, series, band, suffix, lengths in groups:
        for aperture, diameter, length in zip((6, 8, 10, 15, 20), (15, 25.4, 25.4, 30, 38), lengths):
            sku = f'{series}-{aperture:02}-{length}SN{suffix}'
            yield make(pdf, page, sku, 'polarizer', kind, f'{kind.title()} polarizing prism {sku}',
                       diameter_mm=diameter, length_mm=length, wavelength_range_nm=band,
                       material='Calcite' if band == calcite else 'α-BBO', attributes={'A_mm': aperture})
    for sku, material, band in [('RSPCQ-10', 'Quartz', (200, 2300)), ('RSPMF-10', 'MgF2', (130, 7000))]:
        yield make(pdf, 15, sku, 'polarizer', 'rochon', f'Rochon polarizing prism {sku}',
                   diameter_mm=25.4, length_mm=28, material=material, wavelength_range_nm=band)
    for code, low, high, transmission in [(660, 630, 700, 83), (800, 740, 860, 91), (900, 840, 960, 94),
                                          (1060, 960, 1160, 95), (1310, 1275, 1345, 98), (1550, 1510, 1590, 98)]:
        sku = f'PLC-10-{code}'
        yield make(pdf, 18, sku, 'polarizer', 'polarcor', f'Polarcor polarizer {sku}',
                   wavelength_range_nm=(low, high), attributes={'transmission_%': f'>{transmission}'})


def _prisms(pdf):
    for page, series, code, flatness in [(8, 'KRPB', '4M', 'λ/4'), (8, 'KRPB', '10H', 'λ/10'),
                                         (9, 'KRPB4', '550', 'λ/4')]:
        for side in (10, 15, 20, 25, 30):
            sku = f'{series}-{side}-{code}'
            yield make(pdf, page, sku, 'prism', 'knife-edge-right-angle', f'Knife edge right angle prism {sku}',
                       attributes={'A=B_mm': side, 'substrate_flatness': flatness})
    for suffix, coating in [('', 'Uncoated'), ('M', 'Multi-layer anti-reflection')]:
        for diameter, height in [(10, 8.6), (15, 11.4), (20, 15.6), (25, 19), (30, 22.7), (50, 36.5)]:
            sku = f'CCB-{diameter}{suffix}'
            yield make(pdf, 10, sku, 'prism', 'corner-cube', f'Corner cube prism {sku}',
                       diameter_mm=diameter, height_mm=height, attributes={'coating': coating})
    for series, code, material in [('DPB', '10H', 'BK7'), ('DPSQ', '10H', SILICA), ('DPTIH11', '4H', 'S-TIH11')]:
        for side in (20, 25, 30):
            sku = f'{series}-{side}-{code}'
            yield make(pdf, 13, sku, 'prism', 'equilateral-dispersing', f'Equilateral dispersing prism {sku}',
                       material=material, attributes={'A=B_mm': side})
    for code in ('4', '4M'):
        for side, length in [(10, 42.2), (15, 63.3), (20, 84.4), (25, 105.5), (30, 126.6)]:
            sku = f'DOP-{side}-{code}'
            yield make(pdf, 14, sku, 'prism', 'dove', f'Dove prism {sku}', length_mm=length,
                       attributes={'A=B_mm': side})
    for a, c in [(10, 10.8), (15, 16), (20, 23), (25, 27.1)]:
        sku = f'PPB-{a}-4'
        yield make(pdf, 15, sku, 'prism', 'penta', f'Penta prism {sku}', attributes={'A_mm': a, 'C_mm': c})


def _expanders(pdf):
    def expander(page, sku, band, ratio, aperture):
        return make(pdf, page, sku, 'catalog-lens', 'beam-expander', f'{ratio}x laser beam expander {sku}',
                    attributes={'expansion_ratio': ratio, 'input_aperture_mm': aperture}, **_band(band))

    for nm in (266, 355, 532, 1064):
        for ratio, aperture in [(3, 10), (5, 6), (10, 3)]:
            yield expander(1, f'BEHP-{ratio}-{nm}', nm, ratio, aperture)
    for nm in (266, 355):
        for ratio, aperture in [(2, 15.5), (3, 10.5), (4, 9), (5, 7), (7.5, 4.5), (10, 3.5)]:
            yield expander(4, f'BE-{ratio}-{nm}', nm, ratio, aperture)
    for ratio, aperture in [(1.5, 16.1), (2, 15.3), (3, 10.1), (4, 8.9), (5, 7.2), (7.5, 4.7), (10, 3.6)]:
        yield expander(4, f'BE-{ratio}-LD', (780, 830), ratio, aperture)
    for ratio, low, aperture in [(2, 400, 6), (3, 400, 5.4), (4.1, 400, 4.1), (5, 400, 3.2),
                                 (6, 400, 4.3), (7.6, 400, 3.4), (8.4, 400, 3.1), (10, 440, 2.6),
                                 (12.6, 450, 2.1), (14.3, 460, 1.8), (16.8, 480, 2.1), (18.5, 500, 1.9), (21, 510, 1.7)]:
        sku = f'LBED-{ratio}' if ratio in (3, 5, 10) else f'BE-{ratio}-V'
        yield expander(4, sku, (low, 700), ratio, aperture)
    for ratio, aperture in [(1.5, 16), (2, 15.1), (3, 10.2), (4, 8.6), (5.3, 6.8), (7, 5.1), (10, 3.6)]:
        sku = f'LBED-{ratio}Y' if ratio in (2, 3, 4) else f'BE-{ratio}-1064'
        yield expander(4, sku, 1064, ratio, aperture)
    for suffix, band in [('', (400, 700)), ('L', (780, 830)), ('Y', 1064)]:
        for ratio, aperture in [(3, 3.8), (5, 2.7), (10, 1.7)]:
            yield expander(5, f'LBE-{ratio}{suffix}', band, ratio, aperture)
    for ratio in (3, 4, 5):
        yield expander(7, f'BE-10600-{ratio}', 10600, ratio, 4)


def parts(root: Path):
    yield from _splitters(root / 'Beamsplitters.pdf')
    yield from _prisms(root / 'Prisms.pdf')
    yield from _polarizers(root / 'Polarizers.pdf')
    yield from _expanders(root / 'Beam-Expanders.pdf')

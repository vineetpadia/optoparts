"""Rendered Mirrors.pdf tables, excluding circular series already in the mirror dataset."""
from pathlib import Path

from ._catalog import make


def _mirror(pdf, page, sku, subtype, title, **spec):
    return make(pdf, page, sku, 'catalog-mirror', subtype, f'{title} {sku}', **spec)


def _laser(pdf):
    dispersion = {'reflectance_%': '>99.8', 'damage_threshold_J/cm²_at_800nm_50fs': 0.5}
    for d in (12.7, 25.4, 30):
        yield _mirror(pdf, 6, f'GFM-{d}C05-800', 'negative-dispersion-flat',
                      'Negative dispersion plano mirror', diameter_mm=d, thickness_mm=5,
                      wavelength_range_nm=(700, 900), attributes=dispersion)
    for radius, edge in [(50, 7), (100, 7), (500, 5), (1000, 5)]:
        yield _mirror(pdf, 6, f'GCM-30C{edge:02}-{radius}-800', 'negative-dispersion-concave',
                      'Negative dispersion concave mirror', diameter_mm=30, wavelength_range_nm=(700, 900),
                      attributes={**dispersion, 'edge_thickness_mm': edge, 'radius_of_curvature_mm': radius})

    for side, thickness, aperture in [(24.4, 7, 23), (49, 8.5, 48)]:
        for nm, threshold in [(355, 8), (532, 26.5), (1064, 28)]:
            yield _mirror(pdf, 7, f'GMMUHP-{side}-{nm}', 'frameless', 'Frameless mirror unit',
                          center_wavelength_nm=nm, width_mm=side, height_mm=side, thickness_mm=thickness,
                          attributes={'dimensions_of': 'front plate', 'square_clear_aperture_side_mm': aperture,
                                      'damage_threshold_J/cm²_at_10ns_20Hz': threshold})

    for nm, threshold in [(248, 2), (266, 2), (308, 2), (355, 5), (532, 7), (1064, 20)]:
        page = 9 if nm <= 308 else 10
        reflectance = '>99.2' if nm in (248, 266) else '>99.5'
        for d, t, weight in [(12.7, 8, 0.04), (25.4, 8, 0.12), (30, 8, 0.12),
                             (50, 11, 0.24), (50.8, 11, 0.24)]:
            sku = f'HTFM-{d}C{t:02}-{nm}'
            yield _mirror(pdf, page, sku, 'high-flatness', 'High surface accuracy mirror',
                          diameter_mm=d, thickness_mm=t, center_wavelength_nm=nm,
                          attributes={'reflectance_%': reflectance, 'damage_threshold_J/cm²_at_10ns_20Hz': threshold})
            for holder in (('MP', 'HS') if d in (25.4, 30) else ('MP',)):
                yield _mirror(pdf, page + 2, f'{sku}-MHG-{holder}', 'mounted-high-flatness',
                              'Mounted high surface accuracy mirror', diameter_mm=d, center_wavelength_nm=nm,
                              attributes={'reflectance_%': reflectance, 'weight_kg': weight,
                                          'holder': f'MHG-{holder}{25 if d == 25.4 else d}'})


def _aluminum(pdf):
    # A, B, thickness, flatness denominators. The Q rows have their own thickness.
    full = (1, 4, 10, 20)
    rows = [(10, 10, 3, (10,)), (10, 10, 5, (10, 20)), (12.7, 12.7, 3, (4, 10))]
    for a, b in [(15, 15), (20, 20), (10, 15), (15, 25)]:
        rows.extend([(a, b, 3, (4, 10)), (a, b, 5, (4, 10, 20))])
    rows.extend((a, a, t, full if a <= 80 else full[:-1]) for a, t in [
        (25, 5), (30, 5), (40, 6), (50, 8), (60, 10), (80, 12), (100, 15), (130, 18), (150, 20)])
    rows.extend((a, b, t, full if a <= 60 else full[:-1]) for a, b, t in [
        (20, 30, 5), (25, 35, 5), (30, 40, 6), (40, 50, 8), (50, 60, 10), (60, 80, 12), (80, 100, 15)])
    for a, b, t, grades in rows:
        shape = f'{a}S' if a == b else f'{a}{b}R'
        page = 25 if a == b else 26
        variants = [('TFA', t, grade) for grade in grades]
        if t == 5:
            variants.append(('TFAQ', 6, 20))
        elif (a, b) == (30, 40):
            variants.append(('TFAQ', 8, 20))
        for prefix, thickness, grade in variants:
            # The 3040R08 Q row explicitly lists hard glass, not silica.
            material = 'Hard glass' if b >= 40 else 'Synthetic fused silica' if prefix == 'TFAQ' else 'BK7'
            for suffix in (('',) if a == 12.7 else ('', 'N')):
                sku = f'{prefix}{suffix}-{shape}{thickness:02}-{grade}'
                yield _mirror(pdf, page, sku, 'aluminum-flat', 'Aluminum flat mirror',
                              width_mm=a, height_mm=b, thickness_mm=thickness, material=material,
                              attributes={'rear_surface': 'Polished' if b >= 40 else 'Ground',
                                          'surface_flatness': 'λ' if grade == 1 else f'λ/{grade}',
                                          'coating': 'Al only' if suffix else 'Al+MgF2 (partially Al+SiO)'})

    for side in (200, 250, 300):
        yield _mirror(pdf, 27, f'TFAEFL-{side}S06-P', 'aluminum-flat', 'Large aluminum mirror',
                      width_mm=side, height_mm=side, thickness_mm=6, wavelength_range_nm=(400, 700),
                      attributes={'average_reflectance_%': '>90', 'surface_flatness': '4–6λ within Ø25.4 mm'})

    for a, b, t, grades in [
        (10, 10, 3, (10,)), (15, 15, 3, (10,)), (20, 20, 3, (10,)), (20, 20, 5, (4, 10)),
        (25, 25, 5, (10,)), (30, 30, 5, (1, 10)), (10, 15, 3, (10,)), (10, 15, 5, (10,)),
        (15, 25, 3, (10,)), (15, 25, 5, (10,)), (20, 30, 5, (10,)), (25, 35, 5, (10,)),
    ]:
        shape = f'{a}S' if a == b else f'{a}{b}R'
        for grade in grades:
            yield _mirror(pdf, 28, f'S-TFA-{shape}{t:02}-{grade}', 'aluminum-flat',
                          'Economy aluminum flat mirror', width_mm=a, height_mm=b, thickness_mm=t,
                          attributes={'rear_surface': 'Ground', 'surface_flatness': 'λ' if grade == 1 else f'λ/{grade}'})


def parts(root: Path):
    pdf = root / 'Mirrors.pdf'
    yield from _laser(pdf)
    yield from _aluminum(pdf)
    # H on both reflector tables is a design value only.
    for d, h, hole, first, second in [
        (64, 44, 18, 11, 78), (76, 42, 18, 13.5, 120), (86, 46, 20, 14, 134), (105, 44, 27, 22, 145),
        (113, 54, 27, 17, 272), (124, 56.5, 25, 23, 195), (128, 67, 31, 18, 288), (148, 63, 30, 28, 252),
    ]:
        yield _mirror(pdf, 29, f'TCEA-{d}C-{first}/{second}-SH{hole}', 'ellipsoidal', 'Ellipsoidal mirror',
                      diameter_mm=d, attributes={'design_thickness_mm': h, 'hole_diameter_mm': hole,
                                                 'first_focal_length_mm': first, 'second_focal_length_mm': second})
    for d, focal, h, hole in [(100, 12.5, 46, 18), (105, 15, 42, 23), (152, 17, 76.5, 30), (152, 30, 44.5, 35)]:
        yield _mirror(pdf, 30, f'TCPA-{d}C-{focal}-SH{hole}', 'paraboloid', 'Paraboloid mirror',
                      diameter_mm=d, efl_mm=focal, attributes={'design_thickness_mm': h, 'hole_diameter_mm': hole})
    for side in (20, 25, 30, 50):
        t = 8 if side == 50 else 5
        yield _mirror(pdf, 32, f'TFG-{side}S{t:02}-10', 'gold-flat', 'Gold flat mirror',
                      width_mm=side, height_mm=side, thickness_mm=t, material='Hard glass' if side == 50 else 'BK7',
                      attributes={'rear_surface': 'Polished' if side == 50 else 'Ground',
                                  'surface_flatness_at_632.8nm': 'λ/10', 'surface_flatness_at_10.6µm': 'λ/160'})

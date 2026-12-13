"""OptoSigma holder tables, transcribed from page renders (not OCR SKUs).

Only explicit part numbers, not combinations of optional suffixes. Compatibility
sizes are not the physical dimensions of the mount. LHF, RR and DR on Lens
pages 3, 4 and 6 are already in optosigma_catalog.holders.
"""
from pathlib import Path

from ._catalog import make


def parts(root: Path):
    yield from _mirrors(root / 'Mirror-Holders.pdf')
    yield from _lenses(root / 'Lens-Holders.pdf')
    yield from _special(root / 'Specialized-Holders.pdf')


def _part(pdf, page, sku, kind, aperture=None, **attrs):
    return make(pdf, page, sku, 'optomechanics', kind,
                f"{kind.replace('-', ' ').capitalize()} ({sku})",
                clear_aperture_mm=aperture, attributes=attrs)


def _round(pdf, page, sku, kind, diameter, lo, hi, aperture=None, **attrs):
    # Tuples are discrete alternatives, not a continuous range.
    if isinstance(diameter, tuple):
        diameter, attrs['alternate_optic_diameter_mm'] = diameter
    return _part(pdf, page, sku, kind, aperture, optic_diameter_mm=diameter,
                 optic_thickness_min_mm=lo, optic_thickness_max_mm=hi, **attrs)


def _mirrors(pdf):
    inch = (25.4, 25)
    for d, lo, hi, ca, reflected in [(12.7, 2, 9, 10.7, 6.8), (inch, 3, 10, 23, 15.5),
                                     (30, 3, 10, 27, 18.3)]:
        yield _round(pdf, 5, f'MHI-{25.4 if d == inch else d}', 'kinematic-mirror-mount',
                     d, lo, hi, ca, reflected_aperture_45deg_mm=reflected)
    for d, hole in [(12.7, 10), (25.4, 22), (30, 27), (50.8, 47)]:
        yield _round(pdf, 6, f'MHGT-{d}', 'kinematic-mirror-mount', inch if d == 25.4 else d,
                     5 if d == 50.8 else 3, 9 if d == 50.8 else 5, through_hole_mm=hole)
    for code, d, lo, hi in [(12.7, 12.7, 3, 5), (20, 20, 3, 5), (25, (25, 25.4), 3, 5),
                            (30, 30, 3, 5), (50, 50, 5, 8), (50.8, 50.8, 5, 8),
                            (80, 80, 7, 12), (100, (100, 101.6), 10, 15)]:
        for series in ('MP', 'HS') if code in (20, 25, 30) else ('MP',):
            yield _round(pdf, 7, f'MHG-{series}{code}-NL', 'kinematic-mirror-mount', d, lo, hi,
                         adjustment_axes=3 if series == 'HS' or code == 12.7 else 2)
    for code, weight in [(12.7, .02), (30, .025), (50, .025), (100, .075)]:
        yield _part(pdf, 9, f'MHG-{code}BPRO', 'mirror-mount-post-adapter', weight_kg=weight)
    for d in (25.4, 30):
        yield _round(pdf, 9, f'MHG-{d}KAD', 'mirror-adapter', d, 3, 5, angle_deg=45)
    for d, lo, hi in [(40, 4, 6), (60, 6, 10)]:
        yield _round(pdf, 10, f'MHG-{d}MAD', 'mirror-adapter', d, lo, hi)
    yield _part(pdf, 10, 'MHG-25.4SMAD', 'mirror-adapter', optic_side_mm=25.4,
                alternate_optic_side_mm=25, optic_thickness_min_mm=3, optic_thickness_max_mm=5)
    for side, alt in [(12.7, 10), (20, 15)]:
        yield _part(pdf, 10, f'MHG-{side}PAD', 'prism-adapter', optic_side_mm=side,
                    alternate_optic_side_mm=alt)
    for code, weight in [(25, .04), (40, .1)]:
        yield _part(pdf, 11, f'FMB-{code}', 'flip-mount', repeatability_urad=25, weight_kg=weight)
    yield _part(pdf, 11, 'MHG-20LDU', 'laser-adapter', laser_diameter_mm=20, laser_series='LDU33')
    for d in (10, 12.7, 15):
        yield _round(pdf, 12, f'LMMH-{d}R', 'vertical-control-mirror-holder', d, 5, 5)
    for suffix in ('L', 'R', 'LRO', 'RRO', 'BN'):
        yield _part(pdf, 14, f'MMHN-25{suffix}', 'kinematic-mirror-mount',
                    optic_diameter_max_mm=25, optic_side_max_mm=25)
    yield _part(pdf, 14, 'MMHN-25CMAD', 'mirror-adapter', optic_diameter_mm=25,
                alternate_optic_diameter_mm=25.4)
    yield _part(pdf, 14, 'MMHN-25SMAD', 'mirror-adapter', optic_side_mm=25, alternate_optic_side_mm=25.4)
    for code, d, lo in [(12.7, 12.7, 3), (19.05, 19.1, 4.5), (25.4, 25.4, 4), (30, 30, 4)]:
        yield _part(pdf, 14, f'MKAD-{code}', 'mirror-cell', optic_diameter_mm=d, optic_thickness_min_mm=lo)
    for d, lo, hi in [(12.7, 1, 3), (15, 1, 3), (20, 3, 5), (25.4, 3, 5), (30, 3, 5),
                      (50, 5, 8), (50.8, 5, 8)]:
        for suffix in ('2', 'TF'):
            yield _round(pdf, 15, f'BSHL-{d}-{suffix}', 'gimbal-beamsplitter-holder',
                         inch if d == 25.4 else d, lo, hi, knobs=suffix == '2')
    for sku, d, lo, hi in [
        ('MHAN-20S', 20, 2, 6), ('MHAN-25.4S', inch, 2, 6), ('MHAN-30S', 30, 2, 6),
        ('MHAN-40S', 40, 2, 8), ('MHAN-50S', 50, 3, 11), ('MHAN-50.8S', 50.8, 3, 11),
        ('MHAN-60S', 60, 3, 11), ('MHA-80S', 80, 4, 15), ('MHA-100SA', 100, 4, 15),
        ('MHA-130SA', 130, 7, 18), ('MHA-150S', 150, 4, 20), ('MHAN-30DM', 30, 2, 6),
        ('MHAN-50DM', 50, 3, 11),
    ]:
        yield _round(pdf, 18, sku, 'gimbal-mirror-holder', d, lo, hi)
    for suffix in ('S', 'DM'):
        yield _round(pdf, 19, f'BHAN-30{suffix}', 'gimbal-beamsplitter-holder', 30, 3, 5)
        yield _round(pdf, 19, f'BHAN-50{suffix}', 'gimbal-beamsplitter-holder', (50, 50.8), 5, 8)
    for d in (25.4, 30, 50, 50.8):
        yield _round(pdf, 21, f'MHL-{d}S', 'high-rigidity-mirror-holder', inch if d == 25.4 else d,
                     3 if d <= 30 else 4, 9 if d <= 30 else 16, adjustment_axes=2)
    for d, lo, hi in [(25.4, 3, 9), (30, 3, 9), (50, 2, 16), (50.8, 2, 16), (60, 4, 17)]:
        yield _round(pdf, 23, f'LMHB-{d}M', 'vertical-control-mirror-holder', d, lo, hi)
    for d, lo, hi in [(100, 5, 28), (101.6, 5, 28), (150, 5, 38), (152.4, 5, 38),
                      (200, 20, 44), (203.2, 20, 44), (254, 40, 54), (300, 40, 54)]:
        yield _round(pdf, 25, f'MHD-{d}', 'precision-gimbal-mirror-holder', d, lo, hi)
    yield _part(pdf, 27, 'BSR-25', 'beam-steering-holder', optic_side_max_mm=25,
                optic_diameter_max_mm=25, optic_thickness_min_mm=3, optic_thickness_max_mm=5)
    for code, span in [(177, 177.8), (355, 355.6)]:
        yield _round(pdf, 27, f'BSRU-{code}', 'precision-beam-steering-assembly', 30, 5, 5, span_mm=span)
    yield from _plates(pdf)


def _plates(pdf):
    for code, holders in [('12.7BPRO', 'BSHL-12.7, BSHL-15'), ('20BPRO', 'BSHL-20, BSHL-25.4, BSHL-30'),
                          ('50BPRO', 'BSHL-50, BSHL-50.8'), ('12.7BP', 'BSHL-12.7, BSHL-15')]:
        yield _part(pdf, 16, f'BSHL-{code}', 'beamsplitter-holder-baseplate', compatible_holders=holders)
    for d, weight in [(25.4, .03), (50.8, .08)]:
        for angle in (0, 45):
            for suffix in ('', 'UU'):
                yield _part(pdf, 16, f'BSHL-{d}BP-{angle}{suffix}', 'beamsplitter-holder-baseplate',
                            incidence_deg=angle, weight_kg=.06 if d == 50.8 and angle else weight)
    for code, weight in [(30, .03), (50, .08)]:
        yield _part(pdf, 22, f'MHL-{code}BP', 'mirror-holder-baseplate', weight_kg=weight)
    for angle in (0, 45):
        for suffix in ('', 'EE', 'UU'):
            yield _part(pdf, 24, f'LMHBP-{angle}{suffix}', 'mirror-holder-baseplate',
                        incidence_deg=angle, weight_kg=.05 if angle else .06)
    yield _part(pdf, 24, 'LMHBP-M6', 'mirror-holder-baseplate', thread='M6', weight_kg=.04)
    for code, holders in [(100, 'MHD-100, MHD-101.6'), (150, 'MHD-150, MHD-152.4'),
                          (200, 'MHD-200, MHD-203.2'), (254, 'MHD-254')]:
        for suffix in ('EE', 'UU'):
            yield _part(pdf, 26, f'MHD-{code}P{suffix}', 'mirror-holder-baseplate', compatible_holders=holders)


def _lenses(pdf):
    # C037: bottom taps, depth 5 in both drawings. No pitch specified for M4.
    for d, hi, ca, axis, ring in [(12.7, 5.4, 11.5, 12.7, 13.55), (20, 7, 17.5, 20, 20.85),
                                  (25.4, 7, 23, 20, 26.25), (30, 7, 27, 25, 30.85),
                                  (50, 9, 46, 35, 50.85), (50.8, 9, 47, 35, 51.65)]:
        yield _round(pdf, 2, f'LHG-{d}', 'fixed-lens-holder', (25.4, 25) if d == 25.4 else d,
                     2, hi, ca, optical_axis_height_mm=axis, retaining_ring_thread=f'M{ring} x 0.75',
                     post_thread='M4' if d in (12.7, 20, 25.4) else 'M6 x 1',
                     post_thread_gender='female', post_thread_depth_mm=5)
    # C040: pitch in outline headings, depth at post junction; C excludes the post.
    for d, lo, hi, ca, axis in [(10, 1, 6, 7, 12.5), (12.7, 1, 8, 10, 20), (15, 1, 8, 12, 20),
                                (20, 2, 12, 17, 27.5), (25, 2, 12, 22, 30), (25.4, 2, 12, 22, 30),
                                (30, 2, 12, 27, 30), (40, 2, 14, 36, 37.5), (50, 2, 14, 46, 42.5),
                                (50.8, 2, 14, 46, 42.5)]:
        yield _round(pdf, 5, f'LHCM-{d}', 'two-axis-lens-holder', d, lo, hi, ca,
                     optical_axis_height_mm=axis, post_thread='M4 x 0.7' if d in (10, 12.7, 15) else 'M6 x 1',
                     post_thread_gender='female', post_thread_depth_mm=5)
    for size in (50, 100, 150):
        yield _part(pdf, 6, f'NRS-{size}', 'retaining-ring-spanner', size_min_mm=10, size_max_mm=size)
    for page, suffix, mount in [(7, 'RO', 'Post'), (8, '', 'Plate')]:
        for axes in (3, 5):
            for d in (25, 25.4, 30, 50, 50.8):
                yield _round(pdf, page, f'ALHN-{d}-{axes}{suffix}', 'adjustable-lens-holder', d, 0, 28,
                             adjustment_axes=axes, mount=mount, centering_diameter_mm=6, focus_plus_minus_mm=3)
    for d, ca, axis in [(5, 3, 15), (10, 7, 15), (12.7, 10, 15), (25.4, 22.4, 25), (30, 27, 25)]:
        yield _round(pdf, 9, f'TLH-{d}-DRi', 'mini-lens-holder', d, 1, 3 if d == 5 else 4, ca,
                     optical_axis_height_mm=axis)
    for page, series, kind, rows in [
        (9, 'LHA', 'v-groove-lens-holder', [(25, 5, 25.4, 2.5), (60, 10, 60, 4.7),
                                            (100, 20, 101.6, 7), (150, 30, 150, 7)]),
        (10, 'SLH', 'caliper-lens-holder', [(25, 5, 25, 3), (50, 30, 50, 3), (80, 25, 80, 9), (120, 40, 110, 9)]),
        (11, 'MLH', 'lens-claw', [(15, 5, 15, 6)]),
    ]:
        for code, low, high, thick in rows:
            yield _part(pdf, page, f'{series}-{code}', kind, optic_diameter_min_mm=low,
                        optic_diameter_max_mm=high, optic_thickness_min_mm=1, optic_thickness_max_mm=thick)
    yield _part(pdf, 11, 'MLH-10', 'lens-claw', optic_diameter_min_mm=5, optic_diameter_max_mm=10)
    yield _part(pdf, 12, 'MLH-SF', 'micro-lens-claw', optic_diameter_min_mm=1.5, optic_diameter_max_mm=3)
    for code, weight in [(1, .06), (2, .01)]:
        yield _part(pdf, 12, f'MLH-10ADP-{code}', 'micro-lens-claw-adapter', weight_kg=weight)
    for code, a, b, thick in [(25, 30, 25, 6.5), (60, 65, 60, 7.5), (130, 55, 130, 7.5), ('60F', 60, 60, 9.5)]:
        yield _part(pdf, 13, f'CHA-{code}', 'cylindrical-lens-holder', optic_a_max_mm=a,
                    optic_b_max_mm=b, optic_thickness_max_mm=thick)


def _special(pdf):
    for code, outer, thread in [('M29-25', 56, 29), ('M34-30', 60, 34), ('M50.9-50', 70, 50.9),
                                ('UDL-30', 56, 34.85), ('UDL-40', 66, 44.85), ('UDL-50', 76, 54.85)]:
        yield make(pdf, 1, f'LHF-{code}', 'optomechanics', 'multi-element-lens-holder',
                   f'Multi-element lens holder, M{thread}', diameter_mm=outer,
                   attributes={'thread': f'M{thread} P0.75'})
    for code, thread, weight in [('20.32', 20.32, .08), ('20.32A', 20.32, .13), ('26', 26, .09)]:
        yield _part(pdf, 2, f'LHO-{code}', 'objective-holder', thread=f'M{thread} P0.706', weight_kg=weight)
    for code, low, high in [(25, None, 10), (40, 5, 26), (60, 10, 32)]:
        sizes = {'optic_side_max_mm': high}
        if low:
            sizes['optic_side_min_mm'] = low
        for suffix in ('PH', 'PHRO'):
            yield _part(pdf, 3, f'KKD-{code}{suffix}', 'prism-holder', tilt_plus_minus_deg=3, **sizes)
        yield _part(pdf, 4, f'PLH-{code}', 'prism-holder', **sizes)
    for side in (10, 12.7, 15, 20, 25.4):
        yield _part(pdf, 4, f'PAD-{side}', 'prism-adapter', optic_side_mm=side)
    for d, hi, ca, axis in [(12.7, 5.4, 10, 15), (25.4, 8.5, 22, 25), (30, 8.5, 27, 27.5)]:
        yield _round(pdf, 6, f'MPHN-{d}R', 'thin-polarizer-holder', d, 2, hi, ca, optical_axis_height_mm=axis)
    for d, ca in [(20, 17), (25.4, 22), (30, 27), (50, 46), (50.8, 47), (100, 95)]:
        yield _round(pdf, 6, f'PH-{d}-ARS', 'polarizer-holder', d, 2, 10, ca)
        if d in (30, 50):
            yield _round(pdf, 6, f'SPH-{d}-ARS', 'precision-polarizer-holder', d, 2, 10, ca)
    for code, d, lo, hi in [('15-29', 15, 15, 29), ('25.4-38', 25.4, 16, 38), ('30-39', 30, 23, 39),
                            ('30-53', 30, 39, 53), ('38-49', 38, 28, 48.9)]:
        yield _round(pdf, 7, f'GTPC-ADP{code}', 'polarizing-prism-adapter', d, lo, hi)
    for series in ('PH', 'SPH'):
        for code, sizes in [(30, '15, 25.4, 30'), (50, '38')]:
            yield _part(pdf, 7, f'GTPC-{series}{code}', 'polarizing-prism-holder',
                        optic_diameters_with_adapters_mm=sizes)
    for code, length in [('1T', 140), ('1', 240), ('2T', 140), ('2', 240)]:
        yield _part(pdf, 8, f'LAH-{code}', 'laser-holder', laser_diameter_min_mm=18,
                    laser_diameter_max_mm=54, support_length_mm=length)
    for series in ('45', '45A'):
        for code, length in [(177, 177.8), (355, 355.6)]:
            yield _part(pdf, 8, f'LAHU-{series}-POS{code}', 'laser-stand', laser_diameter_min_mm=25.4,
                        laser_diameter_max_mm=44.5, strut_length_mm=length)
    for code, d in [(32, 31.8), (35, 35.1), (45, 44.5)]:
        yield _part(pdf, 9, f'LAH-4TS-{code}', 'kinematic-laser-holder', laser_diameter_mm=d, optical_axis_height_mm=48)
    for code, pitch in [(22, .75), (34, 1)]:
        yield _part(pdf, 10, f'KLH-BE-M{code}H', 'beam-expander-holder', thread=f'M{code} P{pitch}')
    yield from _apertures(pdf)
    yield from _filters_and_accessories(pdf)
    yield from _fiber(pdf)


def _apertures(pdf):
    for series in ('16RO', '16DMRO'):
        for code, length, beam in [(10, 30.5, 1), (20, 35.2, .6), (40, 36.4, .3)]:
            yield _part(pdf, 12, f'SFB-{series}-OBL{code}-25', 'spatial-filter-holder',
                        pinhole_diameter_um=25, objective=f'OBL-{code}', objective_length_mm=length,
                        incident_beam_diameter_mm=beam)
    for d, tolerance in [(1, 1), (2, 1), (5, 2), (10, 2), (15, 2), (20, 2), (25, 3), (30, 3),
                         (40, 3), (50, 4), (100, 5), (150, 5), (200, 6), (400, 8)]:
        if d != 150:
            yield _part(pdf, 13, f'PA-{d}', 'precision-pinhole', d / 1000, diameter_tolerance_um=tolerance)
        if d in (5, 10, 15, 25, 50, 100, 200):
            yield _part(pdf, 13, f'PA-{d}HEL', 'high-energy-laser-pinhole', d / 1000, diameter_tolerance_um=tolerance)
        if d in (5, 10, 25, 50, 100, 150, 200):
            yield _part(pdf, 13, f'FSL-{d}', 'air-slit', slit_width_um=d, width_tolerance_um=tolerance, slit_length_mm=3)
    for suffix in ('', 'RO', 'DM', 'DMRO'):
        yield _part(pdf, 14, f'TAT-16{suffix}', 'two-axis-pinhole-holder', xy_plus_minus_mm=2,
                    scale_mm_per_div=.0025 if 'DM' in suffix else .01)
    # Letter O (objective adapter), not OCR's zero.
    yield _part(pdf, 14, 'TAT-18OA', 'objective-adapter', compatible_holders='TAT-16 series',
                objective_series='OBL, EPL, EPLE', thread='M20.32 P0.706')
    for code, index, low, blades in [(8, 0, .7, 9), (12, 1, .8, 11), (15, 3, .9, 12),
                                     (22, 9, .9, 14), (36, 17, 1.3, 16), (50, 25, 1.5, 16)]:
        yield _part(pdf, 15, f'IH-{code:02}R', 'iris-diaphragm-holder', aperture_min_mm=low, aperture_max_mm=code)
        yield _part(pdf, 16, f'IDC-{index:03}', 'iris-diaphragm', aperture_min_mm=low,
                    aperture_max_mm=code, blade_count=blades)
    yield _part(pdf, 15, 'IH-30', 'iris-diaphragm-holder', aperture_min_mm=1, aperture_max_mm=30)
    yield _part(pdf, 16, 'IH-30N', 'iris-diaphragm', aperture_min_mm=1, aperture_max_mm=30, blade_count=10)
    yield _part(pdf, 17, 'PSL-0', 'adjustable-slit', slit_width_min_mm=0, slit_width_max_mm=4, slit_length_max_mm=12)
    yield _part(pdf, 17, 'SLX-1', 'adjustable-x-ray-slit', blade_travel_mm=10, blade_material='Tantalum')


def _filters_and_accessories(pdf):
    for code, count in [('S', 6), ('SRO', 6), ('W', 12), ('WRO', 12)]:
        yield _part(pdf, 18, f'NDWH-15{code}', 'filter-wheel', optic_diameter_mm=15,
                    optic_thickness_max_mm=3, filter_capacity=count)
    for d in (25, 50):
        yield _round(pdf, 19, f'FHS-{d}', 'filter-holder', d, 0, 5, optic_side_mm=d, filter_capacity=1)
    yield _part(pdf, 19, 'FH-10', 'filter-holder', optic_diameter_min_mm=10, optic_diameter_max_mm=20,
                optic_thickness_max_mm=3, filter_capacity=2)
    yield _round(pdf, 19, 'FH-25', 'filter-holder', 25, 0, 3, optic_side_mm=25, filter_capacity=4,
                 thickness_max_for_three_filters_mm=5)
    yield _part(pdf, 19, 'FH-50', 'filter-holder', optic_diameter_min_mm=50, optic_diameter_max_mm=52,
                optic_side_mm=50, optic_thickness_max_mm=5, filter_capacity=5)
    for d in (20, 50):
        yield _round(pdf, 19, f'FAD-{d}', 'filter-adapter', d, 0, 3)
    for sku, aperture in [('SSH-S', 8), ('SSH-25RA', 25), ('SSH-25RA-W', 25)]:
        yield _part(pdf, 20, sku, 'automatic-shutter', aperture)
    for code, count, shutter in [('4RA', 4, 'SSH-RA'), ('1RA', 1, 'SSH-RA'), ('1RA-H', 1, 'BSH2')]:
        yield _part(pdf, 20, f'SSH-C{code}', 'shutter-controller', channels=count, shutter=shutter, supply_VDC=5)
    yield _part(pdf, 21, 'SSH-C2B', 'shutter-controller', channels=2, supply_VDC=24)
    for code, use in [('LORA', 'SSH-25RA'), ('LOAA', 'SSH-S'), ('LOAB', 'Extension')]:
        yield _part(pdf, 21, f'SSH-CA2-{code}', 'shutter-cable', use=use, cable_length_m=2)
    for code, a, b, lo, hi in [(30, 10, 45, 3, 5), (80, 45, 100, 1, 7), (150, 100, 180, 6, 17)]:
        yield _part(pdf, 22, f'KMH-{code}', 'square-plate-holder', optic_side_min_mm=a, optic_side_max_mm=b,
                    optic_thickness_min_mm=lo, optic_thickness_max_mm=hi)
    for code, load in [(1, 29.5), (2, 40)]:
        yield _part(pdf, 22, f'CMH-{code}', 'camera-holder', load_capacity_N=load)
    for code, weight in [('200', .32), ('2505B', .18), ('3130B', .70)]:
        yield _part(pdf, 23, f'BBP-{code}', 'light-shade-plate', weight_kg=weight)
    yield _part(pdf, 24, 'TGH-30', 'test-target-holder', 30, optic_thickness_max_mm=3)
    for code, aperture in [(40, 10), (80, 52)]:
        yield _part(pdf, 24, f'BD-{code}', 'beam-dump', aperture)


def _fiber(pdf):
    yield _part(pdf, 25, 'FOM-3', 'fiber-mount', centering_side_mm=2, focus_plus_minus_mm=3)
    for connector in ('FC', 'SMA', 'ST'):
        yield _part(pdf, 25, f'FOM-ADP-{connector}', 'fiber-adapter', connector=connector)
    for jacket, low, high in [(250, 60, 130), (500, 125, 250), (900, 125, 250)]:
        yield _part(pdf, 26, f'MFH-{jacket}', 'mini-fiber-holder', jacket_diameter_max_um=jacket,
                    jacket_diameter_min_um=150 if jacket == 250 else jacket,
                    cladding_diameter_min_um=low, cladding_diameter_max_um=high)
    for code, screws in [(1, 'M2, M3'), (2, 'M2, M3'), (3, 'M2')]:
        yield _part(pdf, 26, f'MFH-ADP-{code}', 'mini-fiber-holder-adapter', screws=screws, perpendicular=code != 1)
    for page, series, suffix in [(27, 'OFH', ''), (28, 'FOP', ''), (29, 'FOP', '-SMA')]:
        for code in ('1', '2', '1DM', '2DM'):
            attrs = {'centering_plus_minus_mm': 1.25 if page == 27 else 1, 'centering_mm_per_turn': .5}
            if 'DM' in code:
                attrs['fine_centering_mm_per_turn'] = .05
            if code.startswith('2'):
                attrs['tilt_plus_minus_deg'] = 2
                attrs['rotation_plus_minus_deg'] = 2
            if page == 27:
                attrs['focus_plus_minus_mm'] = 1.25
            else:
                attrs['connector'] = 'FC' if page == 28 else 'SMA'
            yield _part(pdf, page, f'{series}-{code}{suffix}', 'fiber-holder', **attrs)
    yield _part(pdf, 27, 'OFH-ADP', 'fiber-adapter-sleeve', outer_diameter_mm=5,
                inner_diameter_min_mm=.3, inner_diameter_max_mm=4, increment_mm=.1)
    for d in (2.5, 3.05):
        yield _part(pdf, 28, f'FLAD-{d}', 'ferrule-adapter', ferrule_diameter_mm=d)
    for page, code, connector in [(28, 'FOP-ADP', 'FC'), (29, 'FOP-ADP-SMA', 'SMA')]:
        yield _part(pdf, page, code, 'fiber-adapter', connector=connector)
        yield _part(pdf, 30, f'FOPT-{connector}', 'adjustable-fiber-collimator', connector=connector,
                    objective_focal_length_mm=16.6, focus_plus_minus_mm=5, centering_plus_minus_mm=1)

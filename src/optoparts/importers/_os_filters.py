"""Additional OptoSigma Filters.pdf tables, transcribed from page renders (not OCR)."""
from pathlib import Path

from ._catalog import make


# Grouped by half bandwidth and minimum peak transmission. Last five digits
# represent hundredths of a nm below 1000 nm, tenths from 1000 nm onward.
_VPF = {
    47: [
        (10, 12, '21400 25370 26500 28000'),
        (10, 15, '22800 23200 23900 28900 29670 30710 31300'),
        (10, 25, '32600 33400 33710 35000 35500 36500'),
        (3, 20, '33710'), (40, 25, '35000'),
        (10, 40, '40000 40470 43580'), (40, 40, '40000'),
        (1, 30, '44160 45790'), (3, 35, '44160 45790'),
        (10, 45, '44160 45000 45550 45790 48610'),
        (40, 50, '45000 50000 55000 60000'),
        (1, 40, '48800 51450 53200 63280'),
        (3, 45, '48800 51450 53200 63280 64710'),
        (10, 50, '48800 50000 50850 51450 53200 53500 54610 55000 57700 58930 60000 63280 63620 64710'),
    ],
    48: [
        (10, 50, '65000 65630 67000 69430 70000'), (40, 50, '65000 70000'),
        (10, 45, '75000 76650 78000 79470 80000 81000 83000 90500'),
        (40, 40, '75000'), (40, 45, '80000'), (10, 40, '10140 10640'),
        (1, 30, '10640'), (3, 35, '10640'), (10, 35, '13000'), (10, 30, '15000 15500'),
    ],
}

# Laser-line filters: code, printed center (rounded), half bandwidth, tolerance.
_LASER = [
    (3250, 325, 1.75, .55), (3550, 355, 1.9, .6), (3638, 364, 1.95, .55),
    (3720, 372, 2, .6), (4416, 442, 2.4, .7), (4579, 458, 2.45, .75),
    (4880, 488, 2.65, .75), (4910, 491, 2.65, .75), (5145, 515, 2.8, .8),
    (5320, 532, 2.87, .85), (5435, 544, 2.95, .85), (5614, 561, 3, .9),
    (5682, 568, 3.1, .9), (6328, 633, 3.4, 1), (6471, 647, 3.5, 1),
    (6710, 671, 3.65, 1.05), (7800, 780, 4.25, 1.25), (7850, 785, 4.25, 1.27),
    (8080, 808, 4.4, 1.3), (8300, 830, 4.5, 1.3), (8520, 852, 4.6, 1.4),
    (9760, 976, 5.25, 1.55), (9800, 980, 5.3, 1.6), (10471, 1047, 5.65, 1.65),
    (10640, 1064, 5.75, 1.71),
]


# p.42: unparenthesized ranges are OD5 and parenthesized ranges OD6,
# not different blocking specs for the two mount diameters.
_BLOCKING = {
    3250: ('291.0-321.8, 328.3-380.7', '299.0-320.1, 329.9-357.5'),
    3550: ('314.8-351.8, 358.6-422.5', '326.6-349.7, 360.3-390.5'),
    3638: ('321.7-360.2, 367.4-435.0', '334.7-358.3, 369.3-400.2'),
    3720: ('328.1-368.3, 375.7-446.8', '342.0-366.4, 377.6-409.2'),
    4416: ('381.0-437.2, 446.0-551.1', '406.3-435.0, 448.2-485.8'),
    4579: ('393.1-453.3, 462.5-576.7', '421.3-451.0, 464.8-503.7'),
    4880: ('415.1-483.1, 492.9-625.3', '449.0-480.7, 495.3-536.8'),
    4910: ('417.2-486.1, 495.9-630.3', '451.7-483.6, 498.4-540.1'),
    5145: ('434.1-509.4, 519.6-669.5', '473.3-506.8, 522.2-566.0'),
    5320: ('447.0-527.0, 537.0-699.0', '489.0-524.0, 540.0-585.0'),
    5435: ('454.6-538.1, 548.9-719.5', '500.0-535.3, 551.7-597.9'),
    5614: ('467.0-555.8, 567.0-751.2', '516.5-553.0, 569.8-617.5'),
    5682: ('471.7-562.5, 573.9-763.4', '522.7-559.7, 576.7-625.0'),
    6328: ('515.4-626.5, 639.1-884.7', '582.2-623.3, 642.3-696.1'),
    6471: ('524.8-640.6, 653.6-912.9', '595.3-637.4, 656.8-711.8'),
    6710: ('540.4-664.3, 677.7-961.2', '617.3-660.9, 681.1-738.1'),
    7800: ('609.0-772.2, 787.8-1201.8', '717.6-768.3, 791.7-858.0'),
    7850: ('612.0-777.0, 793.0-1214.0', '722.0-773.0, 797.0-864.0'),
    8080: ('625.9-799.9, 816.1-1039.4', '743.4-795.9, 820.1-888.8'),
    8300: ('639.1-821.7, 838.3-1067.9', '763.6-817.6, 842.5-913.0'),
    8520: ('652.0-843.5, 860.5-1106.6', '783.8-839.2, 864.8-937.2'),
    9760: ('722.2-966.2, 985.8-1325.2', '897.9-961.4, 990.6-1073.6'),
    9800: ('724.4-970.2, 989.8-1332.6', '901.6-965.3, 994.7-1078.0'),
    10471: ('963.3-1036.6, 1057.6-1398.6', '963.3-1031.4, 1062.8-1151.8'),
    10640: ('979.0-1053.0, 1075.0-1429.0', '979.0-1048.0, 1080.0-1170.0'),
}


def _bandpass(pdf):
    for code, nm, bw, tol in _LASER:
        for d in (12.5, 25):
            yield make(pdf, 42, f'VPFHT-{d}C-{code}', 'filter', 'bandpass',
                       f'Laser line filter, {nm} nm', diameter_mm=d, thickness_mm=3.5,
                       center_wavelength_nm=nm, bandwidth_nm=bw,
                       attributes={'bandwidth_tolerance_nm': tol, 'OD5_ranges_nm': _BLOCKING[code][0],
                                   'OD6_ranges_nm': _BLOCKING[code][1]})
    for page, groups in _VPF.items():
        for bw, peak, codes in groups:
            for code in codes.split():
                nm = int(code) / (10 if page == 48 and code.startswith('1') else 100)
                limit = 8.5 if nm > 905 or (bw <= 3 and nm > 337.1) else 7
                if nm <= 334:
                    limit = 4 if nm <= 313 else 8
                yield make(pdf, page, f'VPF-25C-{bw:02}-{peak}-{code}', 'filter', 'bandpass',
                           f'Interference filter, {nm:g} nm, {bw} nm bandwidth',
                           diameter_mm=25, clear_aperture_mm=21, center_wavelength_nm=nm, bandwidth_nm=bw,
                           attributes={'peak_transmission_%': f'>{peak}', 'thickness_mm': f'<{limit}',
                                       'center_tolerance_plus_nm': {1: .2, 3: .5, 10: 3, 40: 10}[bw],
                                       'center_tolerance_minus_nm': 0,
                                       'bandwidth_tolerance_nm': {1: .2, 3: .5, 10: 2, 40: 8}[bw]})
    for nm in range(400, 901, 10):
        bw = 10 if nm < 600 else 12
        peak = 65 if nm >= 700 else min(60, 45 + (nm - 400) // 50 * 5)
        tol = 2 if nm < 700 else 3
        yield make(pdf, 49, f'VPF-50S-{bw}-{peak}-{nm}00', 'filter', 'bandpass',
                   f'Square interference filter, {nm} nm', width_mm=50, height_mm=50,
                   center_wavelength_nm=nm, bandwidth_nm=bw,
                   attributes={'peak_transmission_%': f'>{peak}', 'thickness_mm': '<6',
                               'bandwidth_tolerance_nm': tol, 'center_tolerance_nm': 2 if nm == 700 else tol})

    # YIF high-transmission intervals are not FWHM. Dimensions from p.43.
    for code, lo, hi in [
        ('BP340-390S', 360, 380), ('BP400-440S', 403, 436), ('BP460-495S', 464, 489),
        ('BP540-585S', 545, 579), ('BP360-370S', 365, 365), ('BP400-410S', 403, 407),
        ('BP460-480S', 465, 476), ('BP470-495S', 478, 489), ('BP490-500S', 492, 498),
        ('BP530-550S', 538, 547), ('BP540-550S', 546, 546), ('BP565-585S', 572, 579),
        ('BA420IFS', 430, 520), ('BA460IFS', 470, 650), ('BA510IFS', 517, 700),
        ('BA575IFS', 580, 700), ('BA600IFS', 607, 700), ('BA420-460S', 430, 460),
        ('BA460-510S', 470, 503), ('BA495-540S', 499, 535), ('BA510-550S', 517, 542),
        ('BA515-560S', 522, 552), ('BA575-625S', 580, 618), ('BA600-690S', 607, 680),
    ]:
        bp = code.startswith('BP')
        t = {360: 75, 365: 78}.get(lo, 80) if bp else (88 if hi == 460 else 90)
        yield make(pdf, 44, f'YIF-{code}', 'filter', 'bandpass', f'Interference filter, {code}',
                   diameter_mm=25, clear_aperture_mm=22, thickness_mm=5.5 if bp else 3.5,
                   wavelength_range_nm=(lo, hi), attributes={'transmission_%': f'>{t}'})


_GLASS = dict(width_mm=50, height_mm=50, material='Glass')


def _glass(pdf):
    for page, codes, color, interval in [
        (22, '37L 38L 39L', 'Colorless', 35), (22, '42L', 'Colorless', 25),
        (22, '44Y 48Y 50Y 52Y', 'Yellow', 25), (22, '54O 56O 58O', 'Orange', 25),
        (22, '60R 62R', 'Red', 25), (22, '64R 66R', 'Red', 35), (22, '70R 72R', 'Black', 45),
        (23, '76IR 80IR 83IR 85IR', 'Black', 60), (23, '100RM', 'Black', 222),
    ]:
        for code in codes.split():
            prefix = 'SCF' if page == 22 else 'ITF'
            nm = 985 if code == '100RM' else int(code[:2]) * 10
            yield make(pdf, page, f'{prefix}-50S-{code}', 'filter', 'longpass',
                       f'{color} longpass glass filter, {nm} nm', **_GLASS, thickness_mm=2.5,
                       cut_wavelength_nm=nm, attributes={'color': color, 'cut_tolerance_nm': 5 if nm < 700 else 10,
                                                        'transition_interval_nm': f'<{interval}'})
    yield make(pdf, 23, 'ITF-50S-83RT', 'filter', 'bandpass', 'IR transmitting filter, 790 nm',
               **_GLASS, thickness_mm=2.5, cut_wavelength_nm=730, center_wavelength_nm=790,
               attributes={'center_transmission_%': '85±3', 'transition_interval_nm': '<40',
                           'center_tolerance_nm': 5, 'cut_tolerance_nm': 10, 'color': 'Black',
                           'transmission_691nm_%': '<0.1', 'transmission_1225nm_%': '<0.2'})
    for sku, nm, t, short, ts, long, tl, avg in [
        ('UTVAF-50S-33U', 317, 85, 233, 5, 431, .3, 5),
        ('UTVAF-50S-34U', 325, 73, 251, 5, 398, .1, .1),
        ('UTVAF-50S-36U', 350, 72, 288, 5, 410, .1, .1),
        ('BLF-50S-370B', 370, 82, 289, .5, 486, .1, .1),
        ('BLF-50S-390B', 390, 78, 309, 5, 528, .1, .1),
        ('BLF-50S-410B', 410, 92, 261, 1, 625, .5, 5),
        ('BLF-50S-440B', 440, 44, 358, 1, 535, .5, .3),
        ('BLF-50S-460B', 460, 84.5, 324, 5, 718, 1, 14),
        ('GRF-50S-530G', 526, 15, 452, .1, 615, .1, .1),
        ('GRF-50S-533G', 533, 50, 415, .1, 668, 3, 3),
        ('GRF-50S-545G', 541, 13, 483, .1, 621, .1, .1),
        ('GRF-50S-550G', 548, 80, 406, .1, 637, 55, 55),
    ]:
        start = 555 if nm in (410, 460) else long
        yield make(pdf, 24 if nm < 370 else 25, sku, 'filter', 'bandpass',
                   f'Color glass filter, {nm} nm', **_GLASS, thickness_mm=2.5, center_wavelength_nm=nm,
                   attributes={'center_transmission_%': f'>{t}', 'short_absorption_limit_nm': short,
                               'long_absorption_limit_nm': long, 'short_limit_transmission_%': f'<{ts}',
                               'long_limit_transmission_%': f'<{tl}', f'average_transmission_{start}-700nm_%': f'<{avg}'})
    for code, vis, high, cut, long, t, avg in [
        (15, 75, 573, 701, 867, .5, .1), (30, 80, 558, 743, 975, .5, .5), (50, 81, 570, 777, 1052, 1, 3),
    ]:
        yield make(pdf, 27, f'HAF-50S-{code}H', 'filter', 'heat-absorbing', f'Heat absorbing filter, {cut} nm',
                   **_GLASS, thickness_mm=3, cut_wavelength_nm=cut,
                   attributes={'average_visible_transmission_%': f'>{vis}', 'high_transmission_limit_nm': high,
                               'cut_tolerance_nm': 10, 'long_absorption_limit_nm': long,
                               'absorption_range_transmission_%': f'<{t}', f'average_transmission_{long}-2000nm_%': f'<{avg}'})
    for sku, x, y in [('LA-50S-20', .467, .408), ('LB-50S-120', .370, .378)]:
        yield make(pdf, 28, sku, 'filter', 'color-correction', 'Color temperature conversion filter',
                   **_GLASS, attributes={'illuminant_A_X': x, 'illuminant_A_Y': y})
    for sku, vis, t600, cut, long, t, avg in [
        ('CCF-50S-500C', 84.2, 60, 654, 829, 3, 5), ('CCF-50S-5000', 85.7, 60, 651, 803, 3, 7),
        ('ECM-50S-500', 82.7, 50, 626, 766, .3, .5),
    ]:
        yield make(pdf, 29, sku, 'filter', 'color-correction', f'Color correction filter, {cut} nm',
                   **_GLASS, thickness_mm=1, cut_wavelength_nm=cut,
                   attributes={'average_transmission_400-600nm_%': vis, 'transmission_600nm_%': f'About {t600}',
                               'long_absorption_limit_nm': long, 'long_limit_transmission_%': f'<{t}',
                               f'average_transmission_{long}-1200nm_%': f'<{avg}'})


def _size(d, shape):
    return dict(diameter_mm=d) if shape == 'C' else dict(width_mm=d, height_mm=d)


def _nd(pdf):
    mounts = [(25, 17), (30, 22), (52, 47)]
    for d, ca in mounts:
        for code, tol in [(.1, .07), (1, .5), (5, 1), (10, 2), (13, 2), (20, 2),
                          (25, 2.5), (30, 3), (40, 4), (50, 5), (70, 5)]:
            t = 12.5 if code == 13 else code
            yield make(pdf, 8, f'MAN-{d}-{code}', 'filter', 'ND-absorptive',
                       f'Mounted absorptive neutral density filter, {t}% average transmission',
                       diameter_mm=d, clear_aperture_mm=ca, thickness_mm=5, material='Optical glass',
                       wavelength_range_nm=(400, 700),
                       attributes={'mounted': True, 'average_transmission_%': t, 'tolerance_±%': tol})
    blocks = [(f'ANDY-{d}C', dict(diameter_mm=d)) for d in (10, 15, 20, 25, 30, 50)]
    blocks.append(('ANDY-50S', _size(50, 'S')))
    blocks.extend((f'MANY-{d}', dict(diameter_mm=d, clear_aperture_mm=ca, thickness_mm=5)) for d, ca in mounts)
    for prefix, size in blocks:
        mounted = prefix.startswith('MANY')
        for t in (5, 10, 15, 20, 25, 30, 50):
            code = str(t) if mounted else f'{t:02}'
            yield make(pdf, 10, f'{prefix}-{code}', 'filter', 'ND-absorptive',
                       f'Absorptive neutral density filter, {t}% at 1064 nm', material='Optical glass', **size,
                       attributes={'mounted': mounted, 'transmission_%': t, 'test_wavelength_nm': 1064})
    for d, inner, thickness in [(50, 15, 2), (100, 20, 3)]:
        for suffix, material, low in [('', 'BK7', 400), ('U', 'Synthetic fused silica', 200)]:
            yield make(pdf, 17, f'VND-{d}{suffix}', 'filter', 'ND-reflective',
                       'Rotating variable reflective ND filter', diameter_mm=d, thickness_mm=thickness,
                       wavelength_range_nm=(low, 2000), material=material,
                       attributes={'inner_diameter_mm': inner, 'coating': 'Cr', 'transmission_%': '0.1-92'})
    for page, sku, width, t in [(17, 'VND-13', 76.2, '1-92'), (18, 'SND-12', 50.8, '10-91.2')]:
        yield make(pdf, page, sku, 'filter', 'ND-reflective', 'Linear variable reflective ND filter',
                   width_mm=width, height_mm=25.4, thickness_mm=1.6, material='Soda lime glass',
                   wavelength_range_nm=(400, 700), attributes={'coating': 'Cr', 'transmission_%': t,
                                                              'steps': 11 if page == 18 else 'continuous'})


def _diffusers(pdf):
    for d, ca in [(30, 22), (52, 47)]:
        for major, minor in [(60, 10), (60, 1), (40, .2), (30, 5)]:
            yield make(pdf, 19, f'MDFPC-{d}-{major}/{minor}D', 'filter', 'diffuser',
                       f'Beam shaping diffuser, {major} × {minor} degrees', diameter_mm=d,
                       clear_aperture_mm=ca, thickness_mm=5, material='Polycarbonate',
                       wavelength_range_nm=(400, 1100), attributes={'major_angle_deg': major,
                       'minor_angle_deg': minor, 'transmission_%': '85-90', 'refractive_index': 1.586})
    for prefix, material in [('DFB1', 'BK7'), ('DFSQ1', 'Synthetic fused silica')]:
        for d in (30, 50):
            for grit in (240, 400, 600, 800, 1000, 1500):
                yield make(pdf, 20, f'{prefix}-{d}C02-{grit}', 'filter', 'diffuser',
                           f'{material} ground glass diffuser, #{grit}', diameter_mm=d, thickness_mm=2,
                           material=material, attributes={'grit': grit})


# Code (one end of blocking interval), transmission band, minimum average T,
# transition wavelength, opposite end of blocking interval, average OD.
_EDGES = {
    'SHPF': [
        (440, 380, 427, 93, 430, 1010, 6), (492, 400, 480, 90, 483, 1120, 6),
        (518, 445, 485, 90, 488, 750, 5), (533, 380, 520, 90, 522, 760, 6),
        (612, 509, 591, 90, 599, 730, 4), (650, 360, 634, 85, 638, 1120, 5),
        (655, 531, 642, 93, 646, 800, 6), (680, 350, 650, 90, 654, 1080, 6),
        (694, 481, 676, 93, 681, 955, 5), (720, 350, 690, 90, 698, 1100, 6),
        (750, 380, 720, 90, 727, 1100, 6), (770, 380, 740, 90, 747, 1400, 6),
        (775, 481, 756, 93, 761, 1120, 6), (790, 380, 760, 90, 765, 1400, 6),
        (842, 485, 831, 95, 835, 1050, 6), (890, 380, 860, 90, 875, 1400, 5),
        (945, 600, 935, 93, 936, 1120, 6), (950, 430, 908, 90, 912, 1100, 6),
    ],
    'LOPF': [
        (300, 308, 420, 85, 306, 200, 5), (341, 350, 500, 90, 347, 200, 5),
        (405, 421.5, 900, 93, 418, 270, 5), (409, 417, 1100, 93, 415, 270, 5),
        (458, 470.7, 900, 93, 466, 270, 5), (488, 504.7, 900, 93, 500, 270, 5),
        (496, 503, 1100, 93, 501, 270, 5), (500, 519, 700, 90, 515, 300, 5),
        (514, 529.4, 900, 93, 526, 270, 5), (515, 525, 800, 90, 522, 340, 6),
        (519, 534, 653, 92, 530, 300, 6), (532, 546.9, 900, 93, 542, 280, 5),
        (561, 577.1, 900, 93, 572, 300, 6), (593, 604, 1100, 93, 601, 270, 5),
        (635, 660, 1200, 93, 655, 300, 6), (715, 725, 1200, 93, 723, 290, 5),
        (736, 761, 850, 90, 754, 300, 4), (785, 812.1, 1200, 93, 805, 270, 5),
        (800, 815, 915, 90, 812, 635, 6), (834, 842, 935, 97, 840, 790, 5),
        (1020, 1064, 1087, 93, 1057, 400, 5),
    ],
}


def _edges(pdf):
    for page, prefix, subtype in [(37, 'SHPF', 'shortpass'), (38, 'LOPF', 'longpass')]:
        for code, lo, hi, t, cut, end, od in _EDGES[prefix]:
            yield make(pdf, page, f'{prefix}-25C-{code}', 'filter', subtype, f'{cut} nm {subtype} filter',
                       diameter_mm=25, clear_aperture_mm=22, thickness_mm=5 if code == 300 else 3.5,
                       wavelength_range_nm=(lo, hi), cut_wavelength_nm=cut, optical_density=od,
                       attributes={'average_transmission_%': f'>{t}', 'average_OD': od,
                                   'blocking_range_nm': f'{min(code, end)}-{max(code, end)}'})
    for code, laser, lo, hi in [
        (325, 325, 329.2, 733.1), (355, 355, 359.6, 800.8), (364, 363.8, 368.5, 820.6),
        (442, 441.6, 447.3, 996.1), (458, 457.9, 463.9, 1032.9), (473, 473, 479.1, 683.9),
        (488, 488, 494.3, 1100.8), (514, 514.5, 521.2, 1160.5), (532, 532, 538.9, 1200),
        (561, 561.4, 568.7, 1266.3), (568, 568.2, 575.6, 1281.7), (633, 632.8, 641, 1427.4),
        (647, 647.1, 655.5, 1441.9), (664, 664, 672.6, 1497.7), (780, 780, 790.1, 1008),
        (785, 785, 804, 1500), (808, 808, 818.5, 1822.6), (830, 830, 840.8, 1872.2),
        (980, 980, 992.7, 2000), (1064, 1064, 1077.8, 2000), (1319, 1319, 1336.1, 2000),
    ]:
        yield make(pdf, 39, f'RSF-25C-{code}RU', 'filter', 'longpass', f'Raman edge filter, {laser} nm laser',
                   diameter_mm=25, clear_aperture_mm=22, thickness_mm=3.5, wavelength_range_nm=(lo, hi),
                   optical_density=6, attributes={'laser_wavelength_nm': laser, 'average_OD': 6,
                                                  'transmission_%': '>80' if code == 325 else '>90'})
    for cut, bw, bands in [(355, 27, '320-335, 375-500'), (532, 40, '400-502, 562-700'),
                           (633, 47, '475-597, 669-850'), (1064, 80, '800-1004, 1124-1400')]:
        yield make(pdf, 50, f'NF-25C05-{bw}-{cut}', 'filter', 'notch', f'{cut} nm notch filter',
                   diameter_mm=25, thickness_mm=5, cut_wavelength_nm=cut, bandwidth_nm=bw,
                   material='Synthetic fused silica' if cut == 355 else 'BK7',
                   attributes={'OD': '>4', 'bandwidth_tolerance_nm': bw / 10,
                               'average_transmission_%': 90, 'transmission_ranges_nm': bands})


def _dichroics(pdf):
    for sku, band, t, blocked, cut, second in [
        ('DIF-50S-BLE', (400, 470), '>85', '530-700', 495, None),
        ('DIF-50S-GRE', (515, 560), '>85', '400-460, 630-700', 505, 575),
        ('DIF-50S-RED', (640, 700), '>85', '400-565', 610, None),
        ('DIF-50S-YEL', (550, 700), '>85', '410-475', 520, None),
        ('DIF-50S-MAG', None, '>80 (420-470 nm), >85 (620-700 nm)', '520-565', 495, 605),
        ('DIF-50S-CYA', (400, 560), '>85', '640-700', 590, None),
        ('DIM-50S-BLE', (535, 700), '>85', '400-450', 490, None),
        ('DIM-50S-GRE', None, '>80 (420-470 and 620-700 nm)', '510-550', 500, 580),
        ('DIM-50S-RED', (420, 550), '>85', '640-700', 590, None),
    ]:
        normal = sku.startswith('DIF')
        attrs = {'incidence_deg': 0 if normal else 45, 'transmission_%': t, 'blocking_range_nm': blocked,
                 'blocking_transmission_%': '<1' if normal else '<5', 'cut_tolerance_nm': 10}
        if second:
            attrs['second_cut_nm'] = second
        yield make(pdf, 31 if normal else 33, sku, 'filter', 'dichroic', f'Visible dichroic filter, {sku}',
                   width_mm=50, height_mm=50, thickness_mm=1, wavelength_range_nm=band,
                   cut_wavelength_nm=cut, attributes=attrs)
    yield make(pdf, 34, 'CLDF-50S', 'filter', 'dichroic', 'Cold filter, 700 nm transition',
               width_mm=50, height_mm=50, thickness_mm=2, wavelength_range_nm=(400, 600), cut_wavelength_nm=700,
               attributes={'incidence_deg': 0, 'transmission_%': '>80', 'transmission_800-2000nm_%': '<10',
                           'cut_tolerance_nm': 20})
    # p.35 prints identical S codes in both square and circle tables. Record
    # each once without inferring a C code or choosing between the two shapes.
    for sku, d in [('CLDM-25.4S3.3', 25.4), ('CLDM-50.8S3.3', 50.8), ('CLDM-50S', 50)]:
        size = _size(50, 'S') if d == 50 else {}
        attrs = {'incidence_deg': 45, 'transmission_%': '>80' if d == 50 else '>75', 'cut_tolerance_nm': 10}
        if d != 50:
            attrs.update(catalog_shapes='square and circle', side_or_diameter_mm=d)
        yield make(pdf, 35, sku, 'filter', 'dichroic', 'Cold mirror, 760 nm transition', **size,
                   thickness_mm=1 if d == 50 else 3.3, wavelength_range_nm=(800, 2000),
                   cut_wavelength_nm=760, attributes=attrs)
    for d in (25.4, 50.8):
        for shape in ('C', 'S'):
            yield make(pdf, 36, f'NHOTM-{d}{shape}3.3', 'filter', 'dichroic', 'UV and IR cut filter',
                       **_size(d, shape), thickness_mm=3.3, wavelength_range_nm=(420, 680),
                       attributes={'average_transmission_%': '>85', 'average_transmission_200-380nm_%': '<1',
                                   'average_transmission_730-1500nm_%': '<5'})
    for cut, reflection, transmission in [
        (410, '340-360: >90, 360-395: >99', '419-660: >80, 430-520: >87'),
        (455, '390-443: >99', '465-560: average >92, 560-700: average >88'),
        (490, '450-482: >99', '499-630: average >90, 630-655: >75'),
        (505, '455-497: >99', '514-550: >85, 550-700: >60'),
        (515, '462-504: >99', '522-660: average >90, 660-700: >75'),
        (570, '520-558: >99', '579-620: >85, 620-700: >60'),
        (595, '520-585: >99', '605-700: average >92, 700-880: >75'),
    ]:
        yield make(pdf, 40, f'SDM{cut}S', 'filter', 'dichroic', f'Sharp cut dichroic mirror, {cut} nm',
                   width_mm=26, height_mm=38, thickness_mm=1, cut_wavelength_nm=cut,
                   attributes={'clear_aperture_mm': '23 × 33 ellipse', 'reflectance_by_nm_%': reflection,
                               'transmission_by_nm_%': transmission})


def parts(root: Path):
    pdf = root / 'Filters.pdf'
    yield from _nd(pdf)
    yield from _diffusers(pdf)
    yield from _glass(pdf)
    yield from _dichroics(pdf)
    yield from _edges(pdf)
    yield from _bandpass(pdf)
    for sku, size, capacity in [('Case-25C-20-SET', 25, 20), ('Case-50S-15-SET', 50, 15)]:
        yield make(pdf, 52, sku, 'optomechanics', 'filter-case', f'Storage case for {capacity} filters',
                   width_mm=240, length_mm=100, height_mm=67,
                   attributes={'capacity': capacity, 'compatible_side_or_diameter_mm': size})

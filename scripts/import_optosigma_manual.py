"""Reviewed Manual-Stages.pdf Specifications tables (PDF indices, not E numbers).

OCR locates tables/drawings only. Transcribed from rendered metric, inch and
opposite-model rows. No option suffix expansion. Dimensions are stage size,
not overall envelope, installed height or a mounting compatibility claim.
"""
import hashlib
import json
import re
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import make, run

PDF = Path('.cache/catalogs/optosigma/Manual-Stages.pdf')
DIGEST = '04b50b5639168df4e5b55821ffdd572dff07034e33bded9723f847d0653bdba4'

# page, series, axes, stage size, ±travel (mm), explicit model tails.
# A single size means square. A second travel after ':' is Z; '+' means +v/-0.
ROWS = '''
86 TSD X 25 3 251C 251S 251SR
86 TSD XY 25 3 252C 252S 252SR
88 TSD X 40 6.5 401C 401S 401SR 401CUU 401SUU 401SRUU
88 TSD XY 40 6.5 402C 402S 402SR 402CUU 402SUU 402SRUU
90 TSD X 60 6.5 601C 601S 601SR
90 TSD XY 60 6.5 602C 602S 602SR
92 TSD X 65 6.5 651C-M6 651S-M6 651SR-M6 651CUU 651SUU 651SRUU
92 TSD X 65 12.5 651C25-M6 651S25-M6 651C25UU 651S25UU
94 TSD XY 65 6.5 652C-M6 652S-M6 652SR-M6 652CUU 652SUU 652SRUU
94 TSD XY 65 12.5 652C25-M6 652S25-M6 652C25UU 652S25UU
96 TSD X 80 12.5 801C 801S 801SR
96 TSD XY 80 12.5 802C 802S 802SR
98 TSD X 100 12.5 1001C 1001S 1001SR
98 TSD XY 100 12.5 1002C 1002S 1002SR
100 TSD X 120 20 1201CH 1201SH 1201SRH 1201CH-M6 1201SH-M6 1201SRH-M6 1201CHUU 1201SHUU 1201SRHUU
102 TSD XY 120 20 1202CH 1202SH 1202SRH 1202CH-M6 1202SH-M6 1202SRH-M6 1202CHUU 1202SHUU 1202SRHUU
104 TSD X 25x50 6.5 25501S 25501SR
104 TSD X 40x80 12.5 40801S 40801SUU 40801SR
104 TSD X 60x120 20 60121S 60121SR
106 TSD X 65x120 20 65121C-M6 65121S-M6 65121CUU 65121SUU
106 TSD X 65x170 25 65171S-M6 65171SUU
106 TSD XY 65x120 20 65122C-M6 65122S-M6 65122CUU 65122SUU
106 TSD XY 65x170 25 65172S-M6 65172SUU
108 TSDH X 25 3 251C 251S 251SR
108 TSDH XY 25 3 252WC 252WS 252WSR
110 TSDH X 40 6.5 401C 401S 401SR
110 TSDH XY 40 6.5 402WC 402WS 402WSR
112 TSDH X 60 6.5 601C 601S 601SR
112 TSDH XY 60 6.5 602C 602S 602SR
114 TAM X 40 6.5 401C 401S 401SR 401CUU 401SUU 401SRUU
114 TAM XY 40 6.5 402C 402S 402SR 402CUU 402SUU 402SRUU
116 TAM X 60 6.5 601C 601S 601SR
116 TAM XY 60 6.5 602C 602S 602SR
118 TAM X 65 6.5 651C-M6 651S-M6 651SR-M6 651CUU 651SUU 651SRUU
118 TAM X 65 12.5 651C25-M6 651S25-M6 651C25UU 651S25UU
120 TAM XY 65 6.5 652C-M6 652S-M6 652SR-M6 652CUU 652SUU 652SRUU
120 TAM XY 65 12.5 652C25-M6 652S25-M6
122 TAM X 80 7.5 801C 801S 801SR
122 TAM XY 80 7.5 802C 802S 802SR
124 TAM X 100 12.5 1001C 1001S 1001SR
124 TAM XY 100 12.5 1002C 1002S 1002SR
126 TAM X 120 20 1201C 1201S 1201SR 1201C-M6 1201S-M6 1201SR-M6 1201CUU 1201SUU 1201SRUU
128 TAM XY 120 20 1202C 1202S 1202SR 1202C-M6 1202S-M6 1202SR-M6 1202CUU 1202SUU 1202SRUU
130 TAM X 100x160 25 10161C 10161S 10161SR
130 TAM XY 100x160 25 10162C 10162S 10162SR
132 TAMC X 100x160 35 10161 10161LS
132 TAMC X 100x200 50 10201 10201LS
134 TAMC XY 200 50 20202 20202-M6 20202UU
134 TAMC XY 300 60 30302 30302-M6 30302UU
136 TADC X 25 3 251C 251S 251SR
136 TADC XY 25 3 252WC 252WS 252WSR
138 TADC X 40 6.5 401C 401S 401SR 401CUU 401SUU 401SRUU
138 TADC XY 40 6.5 402WC 402WS 402WSR 402WCUU 402WSUU 402WSRUU
140 TADC X 60 6.5 601C 601S 601SR
140 TADC XY 60 6.5 602WC 602WS 602WSR
142 TADC X 65 12.5 651C25-M6 651C25UU 651S25UU 651SR25UU
142 TADC XY 65 12.5 652WC25-M6 652WS25-M6 652WSR25-M6 652WC25UU 652WS25UU 652WSR25UU
148 TAS X 24x30 4 24301 24301R
148 TAS X 18x60 7.5 20601 20601R
148 TAS XY 24x30 4 24302 24302R
148 TAS XY 18x60 7.5 20602 20602R
150 TARA X 40 10 4010
150 TARA X 40 25 4025
150 TARW X 25x50 10 25501
150 TAR X 25x30 25 25801
150 TAR X 25x30 45 25121
150 TAR X 25x30 65 25161
152 TAR X 34x60 15 34601
152 TAR X 34x80 25 34801
152 TAR X 34x140 50 34141
152 TAR X 38x65 15 38651-M6 38651UU
152 TAR X 38x120 40 381201-M6 381201UU
154 TARW XY 25x50 10 25502
154 TAR XY 34x60 15 34602
154 TAR XY 34x80 25 34802
154 TAR XY 38x65 15 38652-M6 38652UU
156 LST X 160 50 16100 16100-M6 16100UU
156 LST X 160 100 16200 16200-M6 16200UU
156 LST X 160 200 16400 16400-M6 16400UU
158 TSD Z 25 3 253
158 TSD Z 40 3 403 403UU
158 TSD Z 60 5 603
158 TSD Z 65 5 653-M6 653UU
158 TSD Z 60 +5 603UD
158 TSD Z 65 +5 653UD-M6 653UDUU
160 TSD Z 80 5 803
160 TSD Z 100 10 1003
160 TSD Z 120 10 1203 1203-M6 1203UU
162 TSD Z 25 3 253L 253RL
162 TSD Z 40 6.5 403L 403RL 403LUU 403RLUU
162 TSD Z 60 6.5 603L 603RL
162 TSD Z 65 6.5 653L-M6 653RL-M6 653LUU 653RLUU
164 TSDH Z 25 3 251SZ
164 TSDH Z 40 6.5 401SZ
164 TSDH Z 60 6.5 601SZ
166 TSD Z 25 3 251SZ 251SRZ
166 TSD Z 40 6.5 401SZ 401SRZ 401SZUU 401SRZUU
166 TSD Z 60 6.5 601SZ 601SRZ
166 TSD Z 65 12.5 651SZ25-M6 651SZ25UU
168 TSD Z 25x50 6.5 25501SZ
168 TSD Z 40x80 12.5 40801SZ 40801SZUU
168 TSD Z 60x120 20 60121SZ
168 TSD Z 65x120 20 65121SZ-M6 65121SZUU
170 TAM Z 40 6.5 403L 403RL 403LUU 403RLUU
170 TAM Z 60 6.5 603L
170 TAM Z 65 6.5 653L-M6 653RL-M6 653LUU 653RLUU
170 TAM Z 80 7.5 803L
172 TADC Z 25 3 251SZ 251SRZ
172 TADC Z 40 6.5 401SZ 401SRZ
172 TADC Z 60 6.5 601SZ 601SRZ
172 TADC Z 65 12.5 651SZ25-M6 651SRZ25-M6 651SZ25UU 651SRZ25UU
174 TADC Z 25 3 253L 253RL
174 TADC Z 40 6.5 403L 403RL 403LUU 403RLUU
174 TADC Z 60 6.5 603L 603RL
174 TADC Z 65 12.5 653L25-M6 653RL25-M6 653L25UU 653RL25UU
178 TARW Z 25x50 10 25503L
178 TAR Z 34x60 15 34603L
278 TSDS Z 25 3 253
278 TSDS Z 40 3 403 403UU
278 TSDS Z 60 5 603
278 TSDS Z 65 5 653-M6 653UU
279 TSDS Z 25 3 253L
279 TSDS Z 40 6.5 403L 403LUU
279 TSDS Z 60 6.5 603L
279 TSDS Z 65 6.5 653L-M6 653LUU
'''


def rows():
    for line in ROWS.strip().splitlines():
        page, series, axes, size, travel, *tails = line.split()
        yield int(page), series, axes, size, travel, tails

    # Identical columns on paired XZ and XYZ pages. Each group lists
    # the complete reviewed endings after the size and axis number.
    for axis, axes, start in [('4', 'XZ', 190), ('5', 'XYZ', 210)]:
        for offset, series, size, travel, endings in [
            (0, 'TSD', 25, '3', 'C S SR'),
            (0, 'TSD', 40, '6.5:3', 'C S SR CUU SUU SRUU'),
            (2, 'TSD', 60, '6.5:5', 'C S SR'),
            (2, 'TSD', 65, '6.5:5', 'C-M6 S-M6 SR-M6 CUU SUU SRUU'),
            (4, 'TSD', 80, '12.5:5', 'C S SR'),
            (4, 'TSD', 100, '12.5:10', 'C S SR'),
            (6, 'TSD', 120, '20:10', 'C S SR C-M6 S-M6 SR-M6 CUU SUU SRUU'),
            (8, 'TSD', 25, '3', 'CL SL SRL'),
            (8, 'TSD', 40, '6.5', 'CL SL SRL CLUU SLUU SRLUU'),
            (10, 'TSD', 60, '6.5', 'CL SL SRL'),
            (10, 'TSD', 65, '6.5', 'CL-M6 SL-M6 SRL-M6 CLUU SLUU SRLUU'),
            (12, 'TAM', 40, '6.5', 'CL SL SRL CLUU SLUU SRLUU'),
            (12, 'TAM', 60, '6.5', 'CL SL SRL'),
            (14, 'TAM', 65, '6.5', 'CL-M6 SL-M6 SRL-M6 CLUU SLUU SRLUU'),
            (14, 'TAM', 80, '7.5', 'CL SL'),
        ]:
            tails = [f'{size}{axis}{end}' for end in endings.split()]
            yield start + offset, series, axes, str(size), travel, tails
        yield start + 18, 'TAS', axes, '24x30', '4', [f'2430{axis}L']
        yield start + 18, 'TAS', axes, '18x60', '7.5', [f'2060{axis}L']
        yield start + 18, 'TAR', axes, '25x50', '10', [f'2550{axis}L']

    for axis, (axes, page) in enumerate(zip(('X', 'XY', 'Z', 'XZ', 'XYZ'), (144, 146, 176, 206, 226)), 1):
        for size, xy, z, endings in [('15', '2', '+2', ['']), ('25', '3', '+3', ['']),
                                     ('40', '7', '+5', ['', 'UU']), ('60', '10', '+7', ['']),
                                     ('65', '12.5', '+7', ['-M6', 'UU'])]:
            travel = z if axes == 'Z' else xy + (':' + z if 'Z' in axes else '')
            yield page, 'TASB', axes, size, travel, [f'{size}{axis}{e}' for e in endings]

    for page, axis, axes, style in [(274, 1, 'X', ''), (276, 2, 'XY', ''),
                                   (280, 4, 'XZ', ''), (282, 4, 'XZ', 'L'),
                                   (284, 5, 'XYZ', ''), (286, 5, 'XYZ', 'L')]:
        for size, z, endings in [('25', '3', ['']), ('40', '3', ['', 'UU']),
                                 ('60', '5', ['']), ('65', '5', ['-M6', 'UU'])]:
            travel = '3' if size == '25' else '6.5'
            if 'Z' in axes and not style:
                travel += ':' + z
            tails = [f'{size}{axis}{pos}{style}{e}' for pos in 'CS' for e in endings]
            yield page, 'TSDS', axes, size, travel, tails


# Each listed column carries exactly the same model endings within its row.
# Columns: center height, alpha ±degrees, optional beta ±degrees.
GONIO = [
    (242, 'GOHT', 40, 'B BUU BR BRUU', [(20, 20), (40, 10), (60, 8), (75, 6)]),
    (244, 'GOHT', 40, 'B BUU BR BRUU', [(20, 10, 20), (40, 8, 10), (60, 6, 8)]),
    (246, 'GOHT', 60, 'B BR', [(35, 20), (60, 15), (85, 10), (105, 8),
                                (35, 15, 20), (60, 10, 15), (85, 8, 10)]),
    (248, 'GOHT', 65, 'B-M6 BUU BR-M6 BRUU', [(50, 20), (75, 15), (100, 10), (50, 15, 20), (75, 10, 15)]),
    (250, 'GOHT', 40, 'BMS BMSUU BMSR BMSRUU', [(20, 11), (40, 7), (60, 5.5), (75, 4.5)]),
    (252, 'GOHT', 60, 'BMS BMSR', [(35, 7), (60, 4.5), (85, 3.5), (105, 3)]),
    (254, 'GOHT', 65, 'BMS-M6 BMSUU BMSR-M6 BMSRUU', [(50, 10), (75, 7), (100, 6)]),
    (256, 'GOH', 15, '', [(10, 20)]),
    (256, 'GOH', 25, ' R', [(18, 20), (30, 15), (40, 10), (18, 15, 20), (30, 10, 15)]),
    (258, 'GOH', 40, ' UU R RUU', [(15, 20), (35, 20), (51, 15), (15, 20, 20), (35, 15, 20)]),
    (260, 'GOH', 60, ' R', [(50, 20), (84, 15), (115, 10), (50, 15, 20), (84, 10, 15)]),
    (262, 'GOH', 65, '-M6 UU R-M6 RUU', [(50, 20), (76, 15), (100, 10), (50, 15, 20), (76, 10, 15)]),
    (264, 'GOHB', 40, ' R', [(40, 8), (60, 6), (100, 4), (120, 3)]),
    (265, 'GOHB', 60, ' R', [(35, 11), (50, 8), (75, 6), (100, 4.5), (125, 4)]),
    (266, 'GOHTA', 120, '', [(182, 5), (228, 5), (182, 5, 5)]),
    (289, 'GOHS', 40, '', [(15, 20), (35, 20), (15, 20, 20)]),
]


def angular(pdf):
    for page, family, size, endings, columns in GONIO:
        for center, alpha, *beta in columns:
            attrs = {'rotation_center_height_mm': center, 'alpha_plus_minus_deg': alpha,
                     'axes': 'αβ' if beta else 'α'}
            if beta:
                attrs['beta_plus_minus_deg'] = beta[0]
            model = 'B' if beta else 'A'
            for ending in endings.split(' '):  # empty string = plain model
                sku = f'{family}-{size}{model}{center}{ending}'
                yield make(pdf, page, sku, 'optomechanics', 'goniometer', f'{sku} manual goniometer',
                           width_mm=size, length_mm=size, attributes=attrs)
    for page, diameter, fine, codes in [
        (232, 25, 5, 'KSP-256'), (232, 40, 5, 'KSP-406M KSP-406MUU KSP-406MR'),
        (232, 60, 5, 'KSP-606M KSP-606MR KSP-786M'), (232, 65, 5, 'KSP-656M-M6 KSP-656MUU'),
        (234, 80, 5, 'KSPA-806M'), (234, 98, 5, 'KSPA-986M'),
        (234, 57, 5, 'KSPA-806MH'), (234, 76, 3, 'KSPA-1006MH'),
        (236, 90, 5, 'KSPB-906M KSPB-906M-M6 KSPB-906MUU'),
        (237, 120, 4, 'KSPB-1206MH KSPB-1206MH-M6 KSPB-1206MHUU'),
        (237, 160, 3, 'KSPB-1606MH KSPB-1606MH-M6 KSPB-1606MHUU'),
        (288, 40, 5, 'KSPS-406M'), (288, 60, 5, 'KSPS-606M'),
    ]:
        for sku in codes.split():
            yield make(pdf, page, sku, 'optomechanics', 'rotation-stage', f'{sku} manual rotation stage',
                       diameter_mm=diameter, attributes={'coarse_rotation_deg': 360, 'fine_plus_minus_deg': fine})
    for page, size, angle, codes in [
        (230, 40, 10, 'KSPT-406MH KSPT-406MHFP KSPT-406MRH KSPT-406MRHFP'),
        (230, 60, 10, 'KSPT-606MH KSPT-606MHFP KSPT-606MRH KSPT-606MRHFP'),
        (238, 25, 3, 'KSSA-256'), (238, 40, 5, 'KSSA-406'), (238, 60, 7, 'KSSA-606'),
    ]:
        for sku in codes.split():
            yield make(pdf, page, sku, 'optomechanics', 'rotation-stage', f'{sku} manual rotation stage',
                       width_mm=size, length_mm=size, attributes={'rotation_plus_minus_deg': angle})


def records(pdf=PDF):
    yield from angular(pdf)
    for page, series, axes, size, travel, tails in rows():
        dims = size.split('x')
        attrs = {'axes': axes}
        for axis in axes:
            value = travel.split(':')[-1 if axis == 'Z' else 0]
            key = f'travel_{axis.lower()}'
            attrs[key + '_min_mm'] = 0 if value.startswith('+') else -float(value)
            attrs[key + '_max_mm'] = float(value)
        if series in ('TSD', 'TSDH', 'TAM', 'TADC', 'TSDS'):
            attrs['actuator_lead_mm_per_rev'] = 0.5
        if series == 'TASB':
            attrs['screw_pitch_mm'] = 0.4 if size == '15' else 0.5
        for tail in tails:
            sku = f'{series}-{tail}'
            yield make(pdf, page, sku, 'optomechanics', 'translation-stage',
                       f'{sku} manual {axes} translation stage', width_mm=float(dims[0]),
                       length_mm=float(dims[-1]), attributes=attrs)


def key(s):
    return re.sub('[^a-z0-9]', '', s.casefold())


def available(parts):
    existing = set()
    for path in (store.PARTS_DIR / 'optosigma').glob('*.json'):
        data = json.loads(path.read_text())
        existing.update(map(key, [path.stem, data['part_number'], data['id'].split(':')[-1]]))
        for field in ('alias', 'aliases'):
            values = data.get(field, [])
            existing.update(map(key, [values] if isinstance(values, str) else values))
    for part in parts:
        code = key(part.part_number)
        # Exact paths go through _catalog.checked on both real and dry runs;
        # aliases with another path must not produce a second record.
        if code not in existing or store._path(part).exists():
            yield part
        existing.add(code)


if __name__ == '__main__':
    import sys
    with PDF.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != DIGEST:
            raise ValueError('Recheck page references against changed PDF')
    args = sys.argv[1:]
    run('optosigma-manual', available(records()), args)

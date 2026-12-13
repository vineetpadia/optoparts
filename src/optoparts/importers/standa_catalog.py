"""Offline Standa Opto-Mechanical Products 2016–2017, pdftotext -layout.

Only accept complete printed codes on reviewed product pages. The running
text also names compatible accessories, other series and old model numbers.
"""
import hashlib
import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .. import store
from ._catalog import make, run

ROOT = Path(__file__).resolve().parents[3] / '.cache/catalogs'
PDF = 'Standa-Opto-Mechanical-Products-2016-2017.pdf'

# Inclusive PDF page(s), subtype, full code pattern. Never fill in options
# from ordering diagrams or form Cartesian products of advertised features.
RULES = r'''
9 optical-table-top 1HT10-20-20(?:-NM|H)
10 optical-table-top 1HT\d+-\d+-\d+
11 optical-breadboard 1HB\d+-\d+-\d+
12 optical-breadboard 1HB-AL-\d+-\d+-05-BL
13 optical-breadboard 1B(?:S|AL)-2040-015
14 optical-breadboard 1B-ALE-(?:\d+-\d+|D200)-015(-BL)?
15 vibration-isolation-system 1VIS10-\d+-\d+-\d+
16 vibration-isolation-workstation 1VIS10W-\d+-\d+-77(-CA)?
17 vibration-isolation-system 1VIS22-70-4
20 table-support 1TS\d+-\d+-\d+-(?:AR|AS|AP-\d+)
21 leveling-element 1TS-A[RS]
21 vibration-isolator 1TS-AP-\d+
22 table-support 1TS065-12-06-AR-CA
23-24 vibration-isolation-system 1TS-140(B(-ALE)?)?
24 optical-breadboard 1HB05-06-025-001|1B-ALE-50-60-015
25 vibration-isolation-workstation 1TS-140W(B(-ALE)?)?
26 vibration-isolation-system 1TS-AVI200LP[SM]-LP
28-29 table-connector 1C[TLI]-\d+
30 instrument-shelf 1IS[23]00(-[AB]+)?
31 laser-shelf 1LS52-\d+
32 protective-screen 1PS98-0[12]
33 laminar-workstation 1CB-08-20(-TS|-VIS)?
34 workstation-mount 1CB-(MM|PCS)
35-39 optical-rail 2OR(02|6|19)-\d+T?
36-39 rail-carrier 2S?RC(01|6|19)-\d+(H|XY)?
38 mounting-plate 2MP-\d+
39 adapter-ring 2ARM6-M4
40 mounting-joist 2MJ63
40 support-rod 2SR32-\d+
40 mounting-block 2AMB
41-45 angle-bracket 2M?AB\d+[A-Z]*(-\d+)*(-Al)?
42-44 xyz-stage 7T(164SS-10|184-13|67-6|68-25)XYZ
46 mounting-post 3S?MP4?-(Inch-05-)?\d+(\.5|-3)?
47 post-collar 3PC(8(-01)?|-05(-1)?)
47 post-holder 3TPH-13
47 post-kit 3AK[12]
48 post-holder 3PHB?-(Inch-05-)?\d+(\.2)?
49 pedestal 3MP25-\d+
49 table-clamp 3UTC
50 table-clamp 3(EXC45|TC[567])
50-53 base-plate 3(SBP-0[12]|U?BP(4-0[12]|-0[234]|7R7|120|175|138-0[1-5])|RBP-\d+|EXP59-0[123])
54 post-clamp 3(RPC-\d+|APC-12-\d+)
54-55 riser-block 3(U?RB)\d+-0[1-4]
55 angular-adapter 3A(M-1(-15)?)?-45D
56 post-clamp 3PC(32|25-01)
57 magnetic-base 3(MB6|CMB[46]-\d+)
58 connecting-cone 3CC[46]
58 thread-adapter 3AH(?:[468](-32)?(-[3468](-32)?)?(-1/4-20)?|1/4-20)
58-59 mounting-screw 3(STSM[346]-\d+SS|SPS-\d+)
59 washer 3W[46](SS)?
59 fixing-nut 3N\d+X\d+
59 lock-down-clamp 3WFA-01
59 screw-kit 3SK[12]
62-63 base-plate 3BP-4SCML-(8|12)
60-64 lens-mount 4(LM\d+|OCM|SCML|BM)-\d+
65 optical-holder 4H(29|89)
65 plate-clamp 4PC69
66-68 filter-holder 4(FH57|CFH-\d\.\d|OFH-10|VFH-5-[12])
66 plate-holder 4PH132
69 optical-clamp 4(BC32|VC41|SC-\d+(M4|T))
70 mounting-clamp 5OM(100|122)A2|6PT110\.03
71-72 flip-mount 5F2[13]M?-\d+(-SH)?
73-75 kinematic-mount 5MBM(21-1|24-[123](SQ)?|22SP?-[12])
73-75 kinematic-mount 5MBM(2[14]M?-[123]-[23](SH|SQ)?|23M?-05-3SH|22SP?M?-[12]-[23](SH)?)
76 gimbal-mount 5GM25T-1
77-79 kinematic-mount 5(OBM119|BM121|UM122|LAM124(-2)?|[PU]M131M?(-3)?|BM1[34]1EM?(-1-2)?)
80-81 optical-mount 5OM6[01]S?(-[23](-9S[A-Z0-9]+(-\d+)?(-K15)?)?|-(SQ|RN)2)?
81 adjustment-screw 9S(127M-10-K15|75ML?-10)
82 motorized-mirror-mount 8MBM(57-6|21-1-2)
82-83 optical-mount 5OM37M?-\d+(TPF(-9S7C)?)?
82-84 polarizer-mount 5OM38-\d+(-9S\w+(-K5)?)?
84 filter-mount 5FM57
84 prism-mount 5PMF?57
85-86 mirror-mount 5BM57-\d
87 mirror-mount 5OM111(-9S127H)?(-0|-45)?
87 mirror-adapter 5OM111A(0|45)
89 mirror-mount 5(LSM110-0[12]|CM123H{0,2})
89-93 optics-adapter 5OM(100A([135]|4-\d+)|122A(1-\d+|[35]))
90-93 base-mount 5OM1(00|22)B[12]
90-92 mirror-mount 5OM(122TE?|10T)
94 optical-mount 5(OBM119|BM121|UM122|LAM124)T
95 tilt-stage 5(OM101T|SL-20)
96-99 optical-mount 5BM[567]9T-1(-SH)?
97-99 polarizer-holder 5APH[567]9T-1
100-102 polarizer-holder 5P(P?H|HH)5[01]-[123](-H|A1|-9SH147)?
103 lens-positioner 5ZYP-[12](-[AB][12]|-W0\.8)?
103 lens-positioner 5TLM-1(TH)?
104 pinhole-mount 5ZYPS
104 optical-mount 5(MBM22SL|OBM119TL)
105 kinematic-mount 5KOM[45][FV]?-1
106 translation-mount 5TOM[23]-1
106 optics-adapter 5KOMA1
107 polarizer-holder 5TPH2-1
108-112 mirror-mount 5K?VDOM-\d+(\.5W?|-05)?
108 flat-spring 5KVDOM-05\.10
116-120 large-aperture-mount 5T?AMR?-\d+
121 motorized-gimbal-mount 8MLAOM-600
121 large-aperture-mount 5LAOMV?-600
123-126 tilt-stage 6(TP116|PT110|PT169|TS(62|72-72|29-21)(-9S(67|127)M)?)
124 laser-holder 6LH-\d+
127 tilt-platform 7FA5
128 kinematic-base 6M?KB\d+
129-132 xyz-stage 7T[\d-]+XYZ
130-132 motorized-xyz-stage 8MT[\d-]+XYZ
133 linear-stage 7T8(-0[12]|XYZ)
131 base-plate 3UBP-01
134-135 linear-stage 7T173-(10|20)(-50|TM?|XYZ)?
136-139 linear-stage 7T(30|175|167S?)-\d+(Q(XY)?)?
141 linear-stage 7T167(MS?-\d+|-50XYZ)
142 linear-stage 7T38(E?XYZ?)?
143-145 linear-stage 7T6[78](E|SSV?|V)?-\d+(T(M|-NM)?|-9S(35M-5|H137M[LN]))?(XYZ)?
146 linear-stage 7T125([XZ]-10|XYZ)
147-149 linear-stage 7T[12]64(SSV?)?-10(VD|U|T|XYZ)?
150 xy-stage 7T273-10T?
151 rotation-stage 7R128(-9S35-5BL)?
152-153 micro-translation-stage 7T(128(XYZ?)?|228TL?)
154 linear-stage 7T184-13
155-156 vertical-stage 7VT\d+-\d+
157-158 linear-stage 7T(34-20|25-10)(XYZ?)?
160 fiber-coupling-stage 7TF2
161 fiber-clamp 7FA[14]
161 angle-bracket 7FA7
161 adapter-plate 7FA6
162 objective-holder 7FA2
162 tilt-platform 7FA3
163 flexure-stage 7TLF1(XYZ)?
164-167 rotation-stage 7R(174-11|7E?|129|172-2|150-\d+|171-200|170-190V?)
168 goniometer 7G174-30
168 linear-stage 7T\d+V-\d+(-9SH137ML|XYZ)?
134-195 angle-bracket 2AB(173V?-20(-50)?|34-20|7T25-10|7TLF1)
134-195 adapter-plate 2CP(173V?-(20|50-20)|60V?)
145-163 base-plate 3BP(67-6|7T128|34-20|7T25-10|7TLF1)
159 actuator 7T25-10\.08\.01
170-171 motorized-linear-stage 8MT175-100-(E4|MEn1)
170-171 motorized-rotation-stage 8MR(190-2-28|151-1|191-28)-(E4|MEn1)
173-176 motorized-linear-stage 8MT173V?-\d+(-VSS42|DCE2?)?
177-179 motorized-linear-stage 8MT(30V?-50(-VSS42|DCE)?|173-20-50)
180-184 motorized-linear-stage 8MT(17[57]V?-\d+(-VSS42|-DCE|XYZ?)?|50-\d+BS1(XYZ)?)
186 base-plate 3BP60V?-A
185-188 motorized-delay-line 8MT(60V?-200(-4247|-VSS42)(-XYZ?)?|160-300(-2-SM)?)
188 motorized-linear-stage 8MT(160V-300XY|193-100)
189-191 motorized-linear-stage 8MT167M?S?-25(BS1|LS)(XYZ)?
192 adapter-plate 2CP167-100
192 angle-bracket 2AB167-100
192 fixing-screw 7T167-25\.07-01
195 motorized-linear-stage 8MT167S?-100(C28|-28|DCE2|XYZ)?
196-198 motorized-linear-stage 8MT200-100(SM(XY)?|DCE)?
198 motorized-multi-axis-stage 8MT200-100SM-XY-8MR191-SM
199-200 motorized-xy-stage 8MTF-(\d+LS05|200-4247)
201-204 motorized-linear-stage 8MT[12]95[XZ]-\d+-\d+(\.5)?
205 motorized-linear-stage 8MTL1[34]01-\d+(-LEn1(-\d+)?)?
208 motorized-rotation-stage 8MRB2[45]0-152-59D?
209-210 motorized-rotation-stage 8MR190V?-90-(59|4247|VSS43|VSS42G6)
211 motorized-rotation-stage 8MR170-190
212-215 motorized-rotation-stage 8MR19[01]E?(-(1|2|30))?-(28|4247|4233|ZSS43|SM)
216-217 motorized-rotation-stage 8MR174V?-11-(28S?|20|VSS42)
217 base-plate 3BP174V-11
218-220 motorized-rotation-stage 8MR(151-(1|30)|U-1(WA|TP)?)
221 polarizer-rotator 8MPR16-1
222 base-plate 3BP8MPR16-1
222 angle-bracket 2AB8MPR16
223-224 motorized-screw 8MS00V?-\d+(-28)?
224-227 motorized-actuator 8CMA(28-10|06-13/10|(06|16|20)(DCV?)?-\d+/15)
228 motorized-fiber-stage 8MTF2
229 motorized-yz-stage 8MTP116
230-231 motorized-linear-stage 8MT184V?-13(DC|XYZ?)?
231-233 motorized-optical-mount 8M(UP21-2|BM24-(1-2|2|3)|TOM2-1|GM25T-1)
234-236 motorized-mirror-mount 8MKVDOMV?-[12](-05)?(-DC)?
237 optics-holder 4FOM-1
237 motorized-flip-mount 8MFM-1
239 motorized-gimbal-mount 8MLAOM
241 motorized-mirror-mount 8MMA60-\d+
241-244 motorized-vertical-stage 8MVT(188-20|(40|70|100)-\d+-1)
246 motorized-vertical-stage 8MVT120-\d+-(4247|42C01)
247 motorized-vertical-stage 8MVT120-5
248 motorized-goniometer 8MG(00|99)-(50|80)
249-251 motorized-iris 8MID[\d.]+-[\d.]+-(AR|H|N)
252 beam-shutter 8MDS-\d+
253 piezo-stage 8NANO-100(XY)?
254-256 piezo-stage 8NTS-([XZ]|XYZ-200(-A)?|XYZ-40-SPM)
269-270 micrometer 9S(75ML?|55M?)-\d+-AL
271 micrometer 9S(35M?-5(-BL)?|M127M-\d+)
272 adjustment-screw 9S6(5M|7M?)
273 adjustment-screw 9SH67\.01-7\.3
273 adjustment-screw 9S(H67|7C?)-\d+
274-277 adjustment-screw 9SH?127B?[MN]?-\d+(-K\d+)?
277 removable-knob 9RK1[234]7-\d+
278-279 adjustment-screw 9SH1[34]7(M[LNF]?)?
276 flip-mount 5F21-2-SH
281 linear-stage 7T173-20SF
281 spatial-filter 10SF130
282 pinhole 10PP-\d+
283-284 iris-diaphragm 10IB[SVC]\d[\d.-]+-(AR|N|HT?|AR/N(/H)?|N/H|AR/H)(-1)?
285 iris-mount 10IB-\d+(\.\d)?
285 mounted-iris 10IB[SVC]-M-\d+(\.\d)?-(AR|N|H)(-1)?
286-288 wheel-attenuator 10WA168-(20|1)(-2)?
286 wheel-attenuator 10CWA168
286-289 connecting-adapter 10(AR?|AT|RE?)168
290-291 motorized-attenuator 10MC?WA168-(20|1)
294-295 variable-attenuator 10APF3-1(CVAB-\d+-\d+|CVAF-\d+)?
296 beam-steering-system 10LBS-\d+-\d+
297 optical-rail-system 10ORS6
337 beam-dump 10BD(01|WC01-2)
'''


@cache
def rules():
    by_page = {}
    for line in RULES.strip().splitlines():
        interval, subtype, pattern = line.split()
        first, _, last = interval.partition('-')
        for page in range(int(first), int(last or first) + 1):
            by_page.setdefault(page, []).append((subtype, re.compile(pattern)))
    return by_page


TOKEN = re.compile(r'(?<![\w-])\d{1,2}[A-Z][A-Za-z0-9]*(?:[-./][A-Za-z0-9]+)*(?![\w/-])')


def travel_table(page, text):
    # Only tables with matching, unmerged columns; the order of the photos
    # often differs from the specification columns on the same page.
    if page not in (134, 137, 139, 173, 174, 175, 176, 180, 195, 246):
        return {}
    header = re.search(r'(?i)specifications[ \t]+([^\n]+)', text)
    row = re.search(r'Travel range(?:, mm)?[ \t]+([^\n]+)', text)
    if not header or not row:
        return {}
    codes = TOKEN.findall(header[1])
    values = row[1].replace('mm', '').split()
    if len(codes) != len(values) or not all(re.fullmatch(r'\d+(?:\.\d+)?', v) for v in values):
        return {}
    return dict(zip(codes, map(float, values)))


def rows(page, text):
    patterns = rules().get(page)
    if not patterns:
        return
    travel = travel_table(page, text)
    found = {}
    for line in text.replace('‑', '-').splitlines():
        for match in TOKEN.finditer(line):
            token = match.group()
            for kind, pattern in patterns:
                if not pattern.fullmatch(token):
                    continue
                # Page 283 prints alternative leaf finishes in a single row.
                codes = [token]
                if page == 283 and '/' in token:
                    prefix, finishes = token.rsplit('-', 1)
                    codes = [prefix + '-' + finish for finish in finishes.split('/')]
                for sku in codes:
                    # A dimensioned row takes precedence over an earlier caption.
                    data = specs(page, sku, line[:match.start()], line[match.end():])
                    if sku in travel:
                        data['attributes']['travel_range_mm'] = travel[sku]
                    if sku not in found or data['attributes'] or len(data) > 1:
                        found[sku] = sku, kind, data
    yield from found.values()


def specs(page, sku, before, after):
    data = {}
    attrs = {}
    if page in (10, 11) and (m := re.search(r'(\d+)×(\d+)', before)):
        data.update(width_mm=int(m[1]), length_mm=int(m[2]),
                    thickness_mm=10 * int(sku.split('-')[-1]))
    if page in (12, 14, 15, 16, 20) and (m := re.match(r'\s+(\d+)\s+(\d+)\s+(\d+)(?:±(\d+))?', after)):
        data.update(width_mm=int(m[1]), length_mm=int(m[2]))
        data['thickness_mm' if page in (12, 14) else 'height_mm'] = int(m[3])
        if m[4]:
            attrs['height_tolerance_mm'] = int(m[4])
    if page == 14 and sku == '1B-ALE-D200-015':
        data.update(diameter_mm=200, thickness_mm=15)
    if page in (12, 13, 14):
        data['material'] = 'steel' if sku.startswith('1BS') else 'aluminium'
    if page in (46, 48) and (m := re.match(r'\s+([\d.]+)\s+([\d.]+)\s+', after)):
        scale = 25.4 if 'Inch' in sku else 1
        data.update(length_mm=round(float(m[1])*scale, 3), diameter_mm=round(float(m[2])*scale, 3))
    if 249 <= page <= 251 and (m := re.match(r'\s+(10IB\S+)\s+([\d.]+)\s+([\d.]+)\s+', after)):
        attrs.update(iris=m[1], max_aperture_mm=float(m[2]), min_aperture_mm=float(m[3]))
    if page in (283, 284) and (m := re.match(r'\s+([\d.]+)\s+([\d.]+)\s+([\d.]+|-)\s+', after)):
        data['diameter_mm'] = float(m[1])
        attrs.update(max_aperture_mm=float(m[2]), min_aperture_mm=0 if m[3] == '-' else float(m[3]))
    if page == 282 and (m := re.match(r'\s+(\d+)±([\d.]+)', after)):
        attrs.update(aperture_um=int(m[1]), tolerance_um=float(m[2]))
    if page == 285 and (m := re.match(r'\s+(10IB\S+)\s+([\d.]+)\s+[\d.]+\s+([\d.]+)\s+([\d.]+|-)\s+', after)):
        attrs.update(iris=m[1], max_aperture_mm=float(m[3]), min_aperture_mm=0 if m[4] == '-' else float(m[4]))
    if page == 269:
        attrs['travel_range_mm'] = int(sku.split('-')[1])
    if page in (270, 273, 274, 275, 276, 277) and sku.startswith('9S') and not sku.startswith('9SH67'):
        if m := re.match(r'\s+(\d+)\s+\d+\b', after):
            attrs['travel_range_mm'] = int(m[1])
    if page == 295 and (m := re.match(r'\s+(\d+)\b', after)):
        attrs['wavelength_nm'] = int(m[1])
    return dict(data, attributes=attrs)


# Many drawing labels are outlines, absent from pdftotext. Bind the reviewed
# callouts and page/series associations to this PDF and its layout extraction.
PDF_SHA256 = 'd7f676d881215610ff862e96558a0e07cb5261539a30507cb1352a936fb3a155'
TEXT_SHA256 = '3edda41abd62b6d2a11f81087a96460205c09ea4aa92549d50644a8bbe50fe88'


@dataclass(frozen=True)
class Interface:
    note: str
    attributes: dict
    diameter_mm: float | None = None  # Outside diameter, never the accepted bore.
    source_page: int | None = None  # When the ordering and detail pages differ.
    height_mm: float | None = None
    thickness_mm: float | None = None

    def dimensions(self):
        return {key: getattr(self, key) for key in ('diameter_mm', 'height_mm', 'thickness_mm')
                if getattr(self, key) is not None}


# Only post mounting holes, not adjustment screws, clearance holes or the
# retaining-ring thread. Patterns are full matches against already reviewed IDs.
POST_HOLES = {
    40: [(r'2MJ63', 'M6', 'Central M6 mounting hole; post attachment shown.')],
    60: [(r'4LM149-(05|10)', 'M4 & M6', 'M4 bottom and M6 side mounting holes; separate clearance hole.'),
         (r'4OCM-20', 'M6', 'M6 bottom mounting hole shown on post, not the two 4.5 mm holes.')],
    61: [(r'4LM13-40', 'M6', 'Post mounting illustrated; M6 hole 6 mm deep below optical axis.'),
         (r'4SCML-[24]', 'M6', 'Post mounting described; centered radial M6 hole 8 mm deep.')],
    64: [(r'4LM42-(2|40)', 'M6', 'M6 tapped hole explicitly for mounting posts.')],
    65: [(r'4H(29|89)', 'M6', 'Central M6 base hole and 3MP post application.'),
         (r'4PC69', 'M6', 'M6 hole 6 mm deep for post stud.')],
    66: [(r'4FH57', 'M6', 'M6 tapped mounting holes; 3MP application.'),
         (r'4CFH-\d\.\d', 'M4', '3MP mounting posts; underside M4 hole 5 mm deep.'),
         (r'4PH132', 'M6', 'M6 post hole in base, 6 mm deep.')],
    67: [(r'4OFH-10', 'M6', 'M6 hole 5 mm deep; application shows 3MP with separate 3AH6-6.')],
    71: [(r'5F21M?-1(-SH)?', 'M6', 'Direct mounting on M6 tip; M4 screws pass through.')],
    72: [(r'5F21M?-2', 'M6', 'Direct mounting on M6 tip; M4 screws pass through.')],
    73: [(r'5MBM21-1.*', 'M6', 'Direct mounting on M6 post tips; M4 screws pass through.')],
    74: [(r'5MBM24.*', 'M6', 'Combined mounting/clearance holes take M6 tips directly.')],
    75: [(r'5MBM22S.*', 'M6', 'Combined mounting/clearance holes take M6 tips directly.')],
    80: [(r'5OM6[01].*', 'M6', '5OM60/61: M6 mounting holes for M6 post tips.')],
    87: [(r'5OM111(-.*)?', 'M4', 'M4 base hole and 3SMP4-47 post application, not M6 adjustment threads.')],
    96: [(r'5BM59T-1', 'M4', 'M4 tapped mounting holes on three sides for posts or bases.')],
    97: [(r'5APH59T-1', 'M4', 'M4 tapped mounting holes on three sides for posts or bases.')],
    100: [(r'5PH50-[123](-H)?', 'M4 & M6', 'M4 and M6 threaded holes for posts or bases.')],
    101: [(r'5PH51-[12]', 'M4 & M6', 'M4 and M6 holes for posts or bases.'),
          (r'5PHH50-1', 'M4', 'M4 side hole shown with post mounting, not the insert platform.')],
    102: [(r'5PPH50-1(-9SH147)?', 'M6', 'M6 threaded holes specified for post mounting.')],
    104: [(r'5ZYPS', 'M6', 'Three M6 holes; mounting on posts 3MP6.')],
    108: [(r'5KVDOM-05', 'M4', 'Direct mounting on M4 tip; M3 screws pass through.')],
    231: [(r'8MUP21-2', 'M6', 'Direct mounting on M6 tip; M4 screws pass through.')],
    237: [(r'8MFM-1', 'M6', 'Bottom M6 threaded hole 7 mm deep for post mounting.')],
    285: [(r'10IB-.*', 'M4', 'Mount drawing: M4 bottom hole 2.5 mm deep, separate from fixing screw.'),
          (r'10IB[SVC]-M-.*', 'M4', 'Mounted diaphragm drawings: M4 bottom hole; post mounting illustrated.')],
}


def interface_evidence(page, sku, kind, text):
    """Transcribe interfaces for a printed SKU in the reviewed edition only."""
    if kind == 'optical-breadboard':
        note = {
            11: '1HB top-view M6 grid; PDF page 10 specifies tapped M6 mounting surface.',
            12: '1HB-AL metric M6 tapped holes; imperial version separately designated 1HB-AL-INCH.',
            13: '1BS and 1BAL: M6 tapped pattern, not the corner clearance holes.',
            14: '1B-ALE: M6 tapped pattern on 25 mm centers.',
            24: 'Ordering information and matching 1TS-140B/1TS-140B-ALE top views: M6 hole grid.',
        }.get(page)
        if note and 'INCH' not in sku:
            return Interface(note, dict(hole_thread='M6', hole_thread_gender='female'))

    if page == 46 and sku in ('3MP4-20', '3SMP4-47'):
        overall = {'3MP4-20': 20, '3SMP4-47': 47}[sku]
        return Interface('Drawing: 12 mm base diameter, projecting M4 stud and M6 bottom hole. '
                         'Dimensions: Overall length includes the 6 mm projection above the shoulder.',
                         dict(stud='M4', stud_gender='male', bottom_thread='M6', bottom_thread_gender='female',
                              overall_length_mm=overall, stud_projection_mm=6), 12)
    if page == 46 and sku == '3SMP-Inch-05-1.5':
        return Interface('Drawing: 0.5 inch base diameter, 8-32 top hole and 1/4-20 bottom hole.',
                         dict(top_thread='8-32', top_thread_gender='female',
                              bottom_thread='1/4-20', bottom_thread_gender='female'), 12.7)
    if page == 46 and sku == '3MP-05-3':
        return Interface('Riser drawing: 8 mm outside diameter; 4.2 mm clearance hole, not a stud.', {}, 8)
    if page in (46, 48):
        # L D M m weight (post) or L D d M weight (holder). Never use the
        # adjacent model's columns, or the dash rows for the special posts.
        inch = 'Inch' in sku
        row = re.search(r'(?<!\S)' + re.escape(sku) +
                        r'[ \t]+\d+(?:\.\d+)?[ \t]+\d+(?:\.\d+)?[ \t]+(\S+)[ \t]+(\S+)[ \t]+0\.\d+\b', text)
        if row and page == 46 and row.groups() == (('1/4-20', '8-32') if inch else ('M6', 'M4')):
            return Interface('3MP table and drawing: m is the top hole, M the bottom hole; 3AH adapters separate.',
                             dict(top_thread=row[2], top_thread_gender='female',
                                  bottom_thread=row[1], bottom_thread_gender='female'))
        if row and page == 48 and row.groups() == (('0.5', '1/4-20') if inch else ('12', 'M6')):
            bore = float(row[1]) * (25.4 if inch else 1)
            attrs = dict(post_diameter_mm=bore, base_thread=row[2], base_thread_gender='female')
            note = '3PH/3PHB table and drawings: d is the post bore, D the body, M the bottom hole.'
            if not inch:
                attrs['locking_screw_axis_from_top_mm'] = 10
                note += ' Dimensions: Locking screw axis 10 mm below rim, not a rated insertion depth.'
            return Interface(note, attrs)
    if page == 47 and sku == '3TPH-13':
        return Interface('12 mm round post bore and M6 threaded hole in base. '
                         'Dimensions: M6 hole 7 mm deep. Holder body 76–89 mm, bore 68 mm deep at minimum. '
                         '50 mm coarse adjustment range; 13 mm fine travel. Not installed post heights.',
                         dict(post_diameter_mm=12, base_thread='M6', base_thread_gender='female',
                              base_thread_depth_mm=7, holder_height_min_mm=76, holder_height_max_mm=89,
                              post_hole_depth_at_min_height_mm=68, coarse_adjustment_range_mm=50,
                              fine_travel_mm=13), source_page=49)
    if kind in ('post-collar', 'post-clamp'):
        bore = {'3PC8': 12, '3PC8-01': 12, '3PC-05': 12.7, '3PC-05-1': 12.7,
                '3RPC-12': 12, '3RPC-05': 12.7, '3APC-12-12': 12, '3PC32': 32, '3PC25-01': 25}.get(sku)
        if bore:
            return Interface('Post diameter accepted by the bore (drawing and model specifications).',
                             dict(post_diameter_mm=bore))
    if page == 40 and kind == 'support-rod':
        return Interface('2SR32: 32 mm rod with M6 tapped holes at both ends.',
                         dict(top_thread='M6', top_thread_gender='female',
                              bottom_thread='M6', bottom_thread_gender='female'), 32)
    if page == 49 and kind == 'pedestal':
        row = re.search(r'(?<!\S)' + re.escape(sku) + r'[ \t]+(\d+)[ \t]+0\.\d+\b', text)
        if row:
            return Interface('3MP25 section: 25 mm rod, M4 top and M6 bottom holes. Adapters sold separately. '
                             'Dimensions: Table H runs from bottom to top face, excluding adapters.',
                             dict(top_thread='M4', top_thread_gender='female',
                                  bottom_thread='M6', bottom_thread_gender='female'), 25, height_mm=int(row[1]))
    if (page, sku) in ((49, '3UTC'), (50, '3TC5'), (50, '3TC6'), (50, '3TC7')):
        return Interface('Table clamp drawing labels a clearance slot for an M6 or 1/4-20 screw, not a stud.',
                         dict(table_slot_screw_options='M6 or 1/4-20', table_slot_count=1))
    if page == 50 and sku == '3EXC45':
        return Interface('Section shows projecting M6 knob thread for post holder; table side is a slot. '
                         'Dimensions: 9 mm plate, 6.4 mm slot; no table screw designation.',
                         dict(post_holder_stud='M6', post_holder_stud_gender='male', table_slot_width_mm=6.4),
                         thickness_mm=9)
    if page == 50 and sku in ('3BP4-01', '3BP4-02'):
        return Interface('Section: 9 mm plate, 6.4 mm hole with 12 mm underside counterbore 6.5 mm deep. '
                         'Table slots 6.4 mm wide. No screw designation or included hardware inferred.',
                         dict(post_holder_clearance_diameter_mm=6.4, counterbore_diameter_mm=12,
                              counterbore_depth_mm=6.5, table_slot_width_mm=6.4,
                              table_slot_count=1 if sku == '3BP4-01' else 2), thickness_mm=9)
    if page == 52 and sku == '3BP120':
        return Interface('M6 mounting holes on upper surface at 25 mm centers, not projecting studs. '
                         'Dimensions: 9 mm plate; four table clearance slots for M6 or 1/4-20 screws. '
                         'Screw lengths and inclusion not specified.',
                         dict(top_thread='M6', top_thread_gender='female', top_hole_spacing_mm=25,
                              table_slot_count=4, table_slot_screw_options='M6 or 1/4-20'), thickness_mm=9)
    if page == 53 and sku in ('3RBP-39', '3RBP-49'):
        return Interface('Round base section: 9 mm plate; center clearance hole for M6 or 1/4-20 screw. '
                         'Optional table fastening by 3TC5 or 3TC6 clamp, not a table stud.',
                         dict(post_holder_clearance_screw_options='M6 or 1/4-20',
                              table_clamp_options='3TC5 or 3TC6'), thickness_mm=9)
    if page == 53 and sku in ('3EXP59-01', '3EXP59-02', '3EXP59-03'):
        return Interface('3EXP59 side view: 9 mm plate. Instructions specify an M6 screw for the post and '
                         'an M6 screw to fix the eccentric clamp. Clearance holes also marked for 1/4-20. '
                         'No screw lengths, pitches or supplied hardware inferred.',
                         dict(post_attachment_screw_thread='M6', clamp_fixing_screw_thread='M6'), thickness_mm=9)
    if page == 57 and sku == '3MB6':
        return Interface('M6 mounting holes on upper surface at 25 mm centers, not projecting studs.',
                         dict(top_thread='M6', top_thread_gender='female'))
    if page == 57 and (m := re.search(re.escape(sku) + r'\s+\d+\s+(M[46])\s+upto', text)):
        return Interface('3CMB table and section: M is the blind top hole for mounts.',
                         dict(top_thread=m[1], top_thread_gender='female'))

    if page == 58 and kind == 'thread-adapter':
        # A dash in B denotes the constant-diameter drawing. C/D are hex keys, not threads.
        row = re.search(r'(?<!\S)' + re.escape(sku) + r'\s+(M[468]|8-32|1/4-20)\s+(M[34]|8-32|1/4-20|-)\s+', text)
        if row:
            return Interface('3AH table A/B and two external-thread drawings; 12 mm overall. '
                             'A single designation applies to the straight stud. No engagement depth specified.',
                             dict(thread_a=row[1], thread_b=row[1] if row[2] == '-' else row[2],
                                  thread_a_gender='male', thread_b_gender='male', overall_length_mm=12))
    if page == 58 and kind == 'mounting-screw':
        row = re.search(r'(?<!\S)' + re.escape(sku) + r'\s+(\d+)\s+(\d+)\s+(\d+)\s+([\d.]+)\s+(M[346])\s+', text)
        if row:
            return Interface('3STS table and drawing: d external thread, h under-head length, H overall, D head diameter.',
                             dict(screw_thread=row[5], screw_thread_gender='male', under_head_length_mm=int(row[1]),
                                  overall_length_mm=int(row[2]), head_diameter_mm=float(row[4])))
        row = re.search(r'(?<!\S)' + re.escape(sku) + r'\s+(\d+)\s+(\d+)\b', text)
        if row and sku.startswith('3SPS-'):
            return Interface('3SPS table and section: M6 external thread, h under-head length, H overall.',
                             dict(screw_thread='M6', screw_thread_gender='male', under_head_length_mm=int(row[1]),
                                  overall_length_mm=int(row[2])))

    detail = page
    if page == 81 and kind == 'optical-mount':
        detail = 80  # Actuator options for 5OM60/61
    if page == 100 and sku.startswith(('5PH51-', '5PHH50-')):
        detail = 101  # Page 100 lists stock, not these models' drawings.
    for pattern, thread, note in POST_HOLES.get(detail, ()):
        if re.fullmatch(pattern, sku):
            return Interface(note, dict(post_thread=thread, post_thread_gender='female'), source_page=detail)


def catalog_records(root=ROOT, *, require_reviewed=False):
    pdf = root / 'standa' / PDF
    layout = pdf.with_suffix('.pdf.txt').read_bytes()
    reviewed = (hashlib.sha256(layout).hexdigest() == TEXT_SHA256
                and hashlib.sha256(pdf.read_bytes()).hexdigest() == PDF_SHA256)
    if require_reviewed and not reviewed:
        raise ValueError('Unreviewed Standa PDF or layout extraction')
    seen = set()
    for page, text in enumerate(layout.decode('utf8').split('\f'), 1):
        for sku, kind, spec in rows(page, text):
            if sku.casefold() in seen:
                continue
            seen.add(sku.casefold())
            evidence = interface_evidence(page, sku, kind, text) if reviewed else None
            if evidence:
                spec['attributes'].update(evidence.attributes)
                spec.update(evidence.dimensions())
            part = make(pdf, page, sku, 'optomechanics', kind, f'{sku} {kind.replace("-", " ")}', **spec)
            if evidence:
                source = part.sources[0]
                if evidence.source_page and evidence.source_page != page:
                    source = source.model_copy()
                    source.url = source.url.split('#')[0] + f'#page={evidence.source_page}'
                    source.note = f'{PDF}, PDF page {evidence.source_page}'
                    part.sources.append(source)
                source.note += '; ' + evidence.note
            yield part, evidence


def parts(root=ROOT):
    for part, _ in catalog_records(root):
        yield part


def new_parts(records):
    existing = {json.loads(f.read_text())['id'].casefold()
                for directory in store.PARTS_DIR.glob('*') if directory.name.casefold() == 'standa'
                for f in directory.glob('*.json')}
    for part in records:
        if part.id.casefold() not in existing:
            existing.add(part.id.casefold())
            yield part


def cli(argv=None):
    records = list(parts())
    additions = list(new_parts(records))
    if records and not additions:
        print('All Standa catalog IDs already present.')
        return
    run('standa_catalog', additions, argv)


if __name__ == '__main__':
    cli()

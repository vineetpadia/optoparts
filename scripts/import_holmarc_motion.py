"""Import intact ordering rows from Holmarc Research Tools mechanics tables."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import make

PDF = Path(__file__).resolve().parents[1] / '.cache/catalogs/holmarc/Research_Tools.pdf'
MOUNTS = {'MM': 'mirror-mount', 'KMR': 'rectangular-kinematic-mount',
          'BM': 'circular-kinematic-mount', 'KMC': 'circular-kinematic-mount',
          'BMX': 'kinematic-mount', 'TAPM': 'top-adjustable-mirror-mount',
          'TABM': 'top-adjustable-mount'}
DRIVES = {'AK': 'Allen key', 'LS': 'Lead screw', 'CS': 'Covered lead screw', 'MU': 'Micrometer'}
STAGE = 'translation-stage'
MOTOR = 'motorized-translation-stage'


def rows(page, line, text):
    if page == 30 and (m := re.search(r'(LJ(?:SS)?\d+-\d+) (\d+) (\d+) (\d+), (\d+) (\d+)\b', line)):
        yield m[1], 'lab-jack', dict(length_mm=int(m[2]), width_mm=int(m[3]), attributes={
            'min_height_mm': int(m[4]), 'max_height_mm': int(m[5]), 'load_kg': int(m[6])})
    if 32 <= page <= 35 and (m := re.search(r'((?:RLDT|RL-HC[123])-(\d+)) \2\b', line)):
        yield m[1], 'optical-rail', dict(length_mm=int(m[2]))
    if page in (41, 51) and (m := re.search(r'((P16D|PLP)-(\d+)) \3\b', line)):
        spec = dict(height_mm=int(m[3]), material='Stainless steel')
        if page == 41:
            spec['diameter_mm'] = 16
        yield m[1], 'post' if page == 41 else 'pillar-post', spec
    if 57 <= page <= 63 and (size := re.search(r' (\d+(?:\.\d+)?) *mm or .*? (M[46])\b', line)):
        # TAPM suffixes differ from the optic size column. Never infer size from a code.
        for sku in line[:size.start()].split():
            if m := re.fullmatch(r'([A-Z]+)-(AK|LS|CS|MU)-(?:T-)?[\d.]+', sku):
                if m[1] in MOUNTS:
                    yield sku, MOUNTS[m[1]], dict(attributes={'optic_size_mm': float(size[1]),
                        'drive': DRIVES[m[2]], 'mounting_hole': size[2]})
    if page in (65, 67) and (m := re.search(r'((?:CA-MM|45-MM|CMA|45-BM|ADN|ALDN)-(\d+(?:\.\d+)?)) \2 *mm', line)):
        yield m[1], 'optic-mount-adapter', dict(attributes={'optic_size_mm': float(m[2])})
    if page in (63, 68) and (m := re.search(r'((?:LBP-KM|45-MMH)-(\d+)) \2 mm', line)):
        yield m[1], 'mount-base' if page == 63 else 'mirror-mount-holder', dict(height_mm=int(m[2]))
    if page == 71 and (m := re.search(r'(GMM-(\d+)) \2 / \S+ (\d+) ', line)):
        yield m[1], 'gimbal-mirror-mount', dict(attributes={'optic_size_mm': int(m[2]), 'mirror_thickness_mm': int(m[3])})
    if page == 73 and (m := re.search(r'(KPM-((?:T-)?\d+)) (KPMS-\2) (KPMD-\2)\b', line)):
        for sku, surface in [(m[1], 'plain'), (m[3], 'single post'), (m[4], 'dual post')]:
            yield sku, 'kinematic-platform', dict(attributes={'surface': surface, 'translation': m[2].startswith('T-')})
    if page == 74 and (m := re.search(r'(KTM-(?:T-)?(\d+)) Upto \S+?/\2 M6 / M4', line)):
        yield m[1], 'kinematic-prism-mount', dict(attributes={'max_optic_size_mm': int(m[2]), 'mounting_hole': 'M6 / M4'})
    if page == 75 and (m := re.search(r'(TRS-\d+ TRSS-\d+ TRSD-\d+) Upto (\d+) M6', line)):
        for sku in m[1].split():
            yield sku, 'tilt-platform', dict(attributes={'max_optic_size_mm': int(m[2]), 'mounting_hole': 'M6'})
    if page == 76 and (m := re.search(r'(PMRP-CS-\d+ PMRS-CS-\d+ PMRD-CS-\d+) Up to ([\d.]+)" (\d+)mm', line)):
        for sku in m[1].split():
            yield sku, 'prism-mount', dict(attributes={'max_optic_size_in': float(m[2]), 'T_mm': int(m[3])})
    if page == 81 and (m := re.search(r'(E?LCT-25-(\d+)) \2[,-](\d+)', line)):
        yield m[1], 'lens-tube', dict(attributes={'L1_mm': int(m[2]), 'L2_mm': int(m[3])})
    if page == 84 and (m := re.search(r'(CGRD-CG-(\d+)) \2\b', line)):
        yield m[1], 'cage-rod', dict(length_mm=int(m[2]), diameter_mm=6)
    if page in (90, 91) and (m := re.search(r'((?:FALM|YZLM|XYZALM|XYZLM)-(\d+)) \2/', line)):
        yield m[1], 'lens-mount', dict(attributes={'optic_size_mm': int(m[2])})
    if page == 93 and (m := re.search(r'(CLM-(\d+)) \2mm (\d+)mm', line)):
        yield m[1], 'cylindrical-lens-mount', dict(attributes={'A_mm': int(m[2]), 'H_mm': int(m[3])})
    if 97 <= page <= 99 and (m := re.search(r'((?:PMC(?:-FA)?|PMP|MPR-(?:HSLR|SSLR))-(\d+)) (?:\S+ or )?\2mm', line)):
        yield m[1], 'polarizer-mount', dict(attributes={'optic_diameter_mm': int(m[2])})
    if page == 105 and (m := re.search(r'\b(SSID-\d+) (\d+)mm ([\d.]+)mm ([\d.]+) ([\d.]+)', line)):
        yield m[1], 'iris-diaphragm', dict(diameter_mm=float(m[4]), thickness_mm=float(m[5]),
            attributes={'max_aperture_mm': int(m[2]), 'min_aperture_mm': float(m[3])})

    if 156 <= page <= 169 and (travel := re.search(r'Travel: *(\d+)mm', text)):
        if axes := re.search(r' ([XYZ]+) Axis', line):
            for sku in line[:axes.start()].split():
                if re.fullmatch(r'L?TS[QV]?\d+-(?:AK|D?Mu\d*)-0[1-5]', sku):
                    yield sku, STAGE, dict(attributes={'axes': axes[1], 'travel_mm': int(travel[1])})
    if page == 170 and (m := re.search(r'(VTS-\d+(?:-90)?-Mu10) \1\b', line)):
        yield m[1], STAGE, dict(attributes={'axes': 'Z', 'positioning_accuracy_um': 50})
    if page == 172 and (m := re.search(r'Model *: (XYZCTS\d+)', line)):
        block = text.split(m[1], 1)[1].split('XYZ Compact', 1)[0]
        travel = {axis.lower(): int(mm) for mm, axes in re.findall(r'(\d+)mm travel for ([XYZ]+) axis', block)
                  for axis in axes}
        if len(travel) == 3:
            yield m[1], STAGE, dict(attributes={f'travel_{a}_mm': t for a, t in travel.items()})
    if page in (179, 180, 211, 212):
        if m := re.search(r'(M?XYTSW?\d+) \d+ *x *\d+ (?:\d+ *x *\d+ )?(\d+), *(\d+) (\d+) ', line):
            yield m[1], MOTOR if page > 200 else STAGE, dict(height_mm=int(m[4]), attributes={
                'travel_x_mm': int(m[2]), 'travel_y_mm': int(m[3])})
    if page == 181:
        for m in re.finditer(r'(TSC-([19])-\d+) \2 *mm [\d.]+mm (\d+) *mm', line):
            yield m[1], STAGE, dict(attributes={'pitch_mm': int(m[2]), 'travel_mm': int(m[3])})
    if page == 182 and (m := re.search(r'(MLS-\d+-1) (\d+) (MLS-\d+-9) (\d+) (\d+) (\d+) (\d+) ', line)):
        for sku, load in [(m[1], m[2]), (m[3], m[4])]:
            yield sku, STAGE, dict(width_mm=int(m[6]), length_mm=int(m[7]), attributes={
                'travel_mm': int(m[5]), 'load_kg': int(load)})
    if 185 <= page <= 190 or 205 <= page <= 210:
        # Two drive choices share travel and length; omit contradictory travel rows.
        if m := re.search(r'\b((LTTS|RCMTS)\d+-(\d+)(?:-[12])?) \d+ \d+ (\2\d+-\3-?[2FZ]) \d+ (?:\d+ )?\3(?:mm)? (\d+)(?:mm)?\b', line):
            for sku in [m[1], m[4]]:
                yield sku, MOTOR if page > 200 else STAGE, dict(length_mm=int(m[5]), attributes={'travel_mm': int(m[3])})
    if page == 197 and (m := re.search(r'((?:MTSM-\d+(?:-HC|H?F?) ){2,3})(\d+)mm ([\d.]+)kg ([\d.]+)kg', line)):
        for sku in m[1].split():
            yield sku, MOTOR, dict(attributes={'travel_mm': int(m[2]), 'load_x_kg': float(m[3]), 'load_z_kg': float(m[4])})
    if page == 199 and (axes := re.search(r' ([XYZ]+) *Axis', line)):
        for m in re.finditer(r'((MTS-\d+)-[12]-0[1-5]) (\d+) Kg', line):
            if travel := re.search(m[2] + r' Series,Travel-(\d+)mm', text):
                yield m[1], MOTOR, dict(attributes={'axes': axes[1], 'travel_mm': int(travel[1]), 'load_kg': int(m[3])})
    if page in (214, 215) and (m := re.search(r'\b(C?GM-\d+-\d+) (\d+)mm (\d+)\b', line)):
        yield m[1], 'goniometer', dict(attributes={'center_height_mm': int(m[2]), 'load_kg': int(m[3])})
    if 216 <= page <= 218 and (m := re.search(r'\b(W?RSC?-\d+T?) (SS-\1) (\d+)(?:kg)?\b', line)):
        for sku, material in [(m[1], 'Aluminium'), (m[2], 'Stainless steel')]:
            yield sku, 'rotation-stage', dict(material=material, attributes={'load_kg': int(m[3])})
    if page == 219 and (m := re.search(r'(MGM-\d+-\d+) \+/- [\d.]+ (\d+)mm (\d+) kg', line)):
        yield m[1], 'motorized-goniometer', dict(attributes={'center_height_mm': int(m[2]), 'load_kg': int(m[3])})


def parts(pdf=PDF):
    found, conflicts = {}, set()
    for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
        if not (30 <= page <= 105 or 156 <= page <= 219):
            continue
        for raw in text.splitlines():
            line = ' '.join(raw.split())
            for sku, subtype, spec in rows(page, line, text):
                if sku not in line.split():
                    continue
                key = sku.casefold()
                row = (sku, subtype, spec)
                if found.setdefault(key, (page, row))[1] != row:
                    conflicts.add(key)
    for key, (page, (sku, subtype, spec)) in found.items():
        if key not in conflicts:
            yield make(pdf, page, sku, 'optomechanics', subtype, f'Holmarc {subtype.replace("-", " ")} {sku}', **spec)


def save_new(records):
    count = 0
    for part in records:
        path = store._path(part)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open('x') as out:
                out.write(part.model_dump_json(indent=2) + '\n')
        except FileExistsError:
            continue
        count += 1
    store.load_all.cache_clear()
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = list(parts())
    if not records:
        parser.error('no mechanics tables found')
    print(len(records), Counter(p.component.subtype for p in records))
    if not args.dry_run:
        print('Created:', save_new(records))

"""Import Holmarc Research Tools mechanics. Use --enrich to patch reviewed interfaces too."""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import make
from optoparts.schema import Part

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


# Many callouts are embedded graphics, not present in the layout text. Never
# apply the drawing transcriptions to another edition or a changed extraction.
PDF_SHA256 = '66d75ce2c191ddd0424c357ceafb7acbf38f57a2c5be6648344ec96cfb5bf69c'
TEXT_SHA256 = 'e3c09a94658760457db9354393180908ae1f13957a975ea7e535400a5129ec0d'


def post_taps(top):
    return dict(top_thread=top, top_thread_gender='female', bottom_thread='M6', bottom_thread_gender='female')


def mounting_parts(pdf):
    """Transcribed model/height tables, not ranges inferred from adjacent sizes.

    The text layer on p.42 interleaves invisible 12D rows with the printed
    16D pedestal table. Use the visible PDF for both the models and bores.
    """
    def mounted(page, sku, subtype, title, note, **spec):
        part = make(pdf, page, sku, 'optomechanics', subtype, f'Holmarc {title} {sku}', **spec)
        part.sources[0].note += '; ' + note
        return part

    # P is the 12 mm mating series explicitly named for PH. The pictured
    # accessory set screw is sold separately; the post itself has two taps.
    for length in (30, 40, 50, 75, 100, 125, 150, 200, 250):
        yield mounted(37, f'P-{length}', 'post', 'post',
                      'P-series table and drawing: 12 mm post, upper M4 tap, lower M6 tap; set screw separate.',
                      diameter_mm=12, height_mm=length, material='Stainless steel', attributes=post_taps('M4'))

    # Page, printed series, bore, nominal H values. The pedestal variants
    # have a foot, not the tapped bottom of the conventional post holders.
    for page, series, bore, heights in (
        (38, 'PH', 12, (30, 40, 50, 75, 100, 150)),
        (39, 'PPH-12D', 12, (30, 40, 50, 75, 100, 150)),
        (40, 'TPH', 12, (75, 100, 150)),
        (40, 'TPPH', 12, (75, 100, 150)),
        (42, 'PH-16D', 16, (30, 40, 50, 75, 100, 150)),
        (42, 'PPH-16D', 16, (30, 40, 50, 75, 100, 150)),
        (43, 'TPH-16D', 16, (75, 100, 150, 200)),
        (43, 'TPPH-16D', 16, (75, 100, 150, 200)),
    ):
        attrs = dict(post_diameter_mm=bore)
        title = 'translating ' if series.startswith('T') else ''
        note = f'{series} height table and drawing: {bore} mm post bore'
        if 'PPH' in series:
            title += 'pedestal '
            note += ', pedestal foot.'
        else:
            attrs.update(base_thread='M6', base_thread_gender='female')
            note += ', M6 mounting tap on bottom.'
        for height in heights:
            yield mounted(page, f'{series}-{height}', 'post-holder', title + 'post holder', note,
                          height_mm=height, attributes=attrs)

    # Unlike the clearance slots and counterbores on pp.46–48, the PH
    # pedestal adapter has an actual mounting stud. It still needs a fork.
    yield mounted(38, 'PPA-PG-12D', 'mount-base', 'PH post holder pedestal adapter',
                  'Pedestal adapter for PH series: M6 mounting stud, 5 mm disc; used with a pedestal fork.',
                  thickness_mm=5, material='Stainless steel',
                  attributes=dict(post_holder_stud='M6', post_holder_stud_gender='male'))
    yield mounted(47, 'MB-50', 'magnetic-base', 'switchable magnetic post base',
                  'Platform drawing and specifications: M6 tapped holes on 25 mm grid, magnetic underside.',
                  attributes=dict(top_thread='M6', top_thread_gender='female'))


def interface_evidence(page, sku, attrs):
    """Return only reviewed additions for a conflict-free ordering row."""
    if page in (41, 51):
        diameter = 16 if page == 41 else 25
        return dict(diameter_mm=diameter, attributes=post_taps('M6')), (
            f'Post drawing and description: {diameter} mm diameter, M6 taps at both ends.')

    tap = dict(attributes=dict(post_thread='M6', post_thread_gender='female'))
    if page in (57, 58, 59, 60) and attrs.get('mounting_hole') == 'M6':
        # On 59–60 the small drawing says M4 tap but its caption says 25 mm
        # and the 25 mm row says M6. Do not transfer either to 12.5 or 25.
        if page in (59, 60) and attrs.get('optic_size_mm') not in (38, 50):
            return None
        return tap, 'Vertical/post mounting: M6 tapped holes; concentric M4 counterbores are not taps.'
    if page in (61, 62, 63) and attrs.get('mounting_hole') == 'M6':
        # These drawings label the lower tap but do not name a mating post.
        return dict(attributes=dict(bottom_thread='M6', bottom_thread_gender='female')), (
            'Vertical mounting drawing: M6 tap on bottom face.')
    if page in (73, 75):
        return tap, 'Post mounting uses M6 taps on back plate, distinct from the platform grid.'
    if page == 74:
        return tap, 'Post mounting options and drawings: M6 taps, M4 counterbores.'
    if page in (90, 91, 93, 97, 98, 99) and sku.startswith((
            'YZLM-', 'XYZLM-', 'CLM-', 'PMC-', 'MPR-HSLR-')):
        return tap, 'Post mounting drawing: M6 tap at bottom of mount.'
    # Only the bare X stages, not multi-axis stacks or angle brackets.
    if (page in (156, 157) and attrs.get('axes') == 'X') or (page == 172 and sku == 'XYZCTS50'):
        return tap, 'Post mounting option; M6 tapped holes on top and bottom.'
    if (162 <= page <= 165 and attrs.get('axes') == 'X') or (page == 170 and sku == 'VTS-5-Mu10'):
        return dict(attributes=dict(post_thread='M6')), 'Mounting options specify M6 thread for post mounting.'
    return None


def catalog_records(pdf=PDF, *, require_reviewed=False):
    layout = pdf.with_suffix('.pdf.txt').read_bytes()
    reviewed = (hashlib.sha256(layout).hexdigest() == TEXT_SHA256
                and hashlib.sha256(pdf.read_bytes()).hexdigest() == PDF_SHA256)
    if require_reviewed and not reviewed:
        raise ValueError('Unreviewed Holmarc PDF or layout text; cannot enrich interfaces')
    found, conflicts = {}, set()
    for page, text in enumerate(layout.decode().split('\f'), 1):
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
            evidence = interface_evidence(page, sku, spec.get('attributes', {})) if reviewed else None
            additions, note = evidence or (None, None)
            if additions:
                spec.setdefault('attributes', {}).update(additions['attributes'])
                if 'diameter_mm' in additions:
                    spec['diameter_mm'] = additions['diameter_mm']
            part = make(pdf, page, sku, 'optomechanics', subtype, f'Holmarc {subtype.replace("-", " ")} {sku}', **spec)
            if note:
                part.sources[0].note += '; ' + note
            yield part, additions
    if reviewed:
        for part in mounting_parts(pdf):
            yield part, None


def parts(pdf=PDF):
    for part, _ in catalog_records(pdf):
        yield part


def enrich(record, part, additions):
    """Patch only the reviewed fields on the same SKU, subtype and PDF page."""
    old = Part.model_validate(record)
    page = part.checks['pdf_page']
    if (old.id != part.id or old.vendor != part.vendor or old.part_number != part.part_number
            or old.category != part.category or old.component.subtype != part.component.subtype
            or old.checks.get('pdf_page') != page):
        raise ValueError(f'Unexpected record for {part.id}')
    source = part.sources[0]
    matches = [s for s in record['sources'] if s['kind'] == source.kind and s['url'] == source.url]
    if len(matches) != 1 or matches[0]['note'] not in (f'{PDF.name}, PDF page {page}', source.note):
        raise ValueError(f'Unexpected catalog source for {part.id}')
    component = record['component']
    attrs = component['attributes']
    # Refuse inconsistent ordering rows as well as conflicting threads.
    for key in (*additions['attributes'], 'mounting_hole', 'optic_size_mm', 'axes'):
        if key in part.component.attributes and attrs.get(key) not in (None, part.component.attributes[key]):
            raise ValueError(f'Conflicting {key} for {part.id}')
    if 'diameter_mm' in additions:
        if component.get('diameter_mm') not in (None, additions['diameter_mm']):
            raise ValueError(f'Conflicting diameter for {part.id}')
        component['diameter_mm'] = part.component.diameter_mm
    attrs.update(additions['attributes'])
    matches[0]['note'] = source.note
    return Part.model_validate(record) != old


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
    parser.add_argument('--enrich', action='store_true', help='also patch reviewed interface fields on existing records')
    args = parser.parse_args()
    records, changes = [], {}
    for part, additions in catalog_records(require_reviewed=args.enrich):
        records.append(part)
        path = store._path(part)
        if args.enrich and additions and path.is_file():
            record = json.loads(path.read_text())
            if enrich(record, part, additions):
                changes[path] = json.dumps(record, ensure_ascii=False, indent=2) + '\n'
    if not records:
        parser.error('no mechanics tables found')
    print(len(records), Counter(p.component.subtype for p in records))
    if args.enrich:
        print('Interface updates:', len(changes))
    if not args.dry_run:
        for path, content in changes.items():
            path.write_text(content)
        print('Created:', save_new(records))

"""THK CHUO stage specification tables, cross-checked against the model index."""
import re
import sys
from pathlib import Path

from optoparts.importers._catalog import make, run

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/chuo'
# PDF pages. Exclude cable/actuator tables, blocks, and microscope tables whose
# D-series models disagree with the C-series codes in the index.
PAGES = {*range(24, 38, 2), 40, 42, 46, 48, 50, 52, 56, 58, 60, 64, 66, 68,
         72, 74, 78, 80, 82, 84, *range(132, 148, 2), 150, *range(154, 188, 2),
         *range(192, 228, 2), *range(232, 296, 2), 298, 300, 302, 306, 308,
         310, 314, 316, 320, 322, 324, 328, 330, 332, 334, *range(338, 360, 2),
         364, 366, 368, 370}
KINDS = {'X': 'linear-stage', 'XY': 'xy-stage', 'Z': 'vertical-stage', 'XZ': 'xz-stage',
         'YZ': 'yz-stage', 'XYZ': 'xyz-stage', 'R': 'rotation-stage', 'T': 'goniometer'}
NUM = r'\d+(?:\.\d+)?'
MM = rf'(?:±|0 to )?{NUM} mm'
DEG = rf'±?{NUM}°'
SURFACE = rf'(?:φ{NUM} mm|{NUM} mm x {NUM} mm)'
TRAVEL = (rf'(?:[XY]+ ax(?:is|es) {MM}, Z axis {MM}|{MM}|Upper axis {DEG}/lower axis {DEG}'
          rf'|(?:Coarse movement |Fine movement )?{DEG}(?:, fine movement {DEG})?)')

# Reviewed widths of merged cells, in model columns, not SKU suffix rules.
SIZE_SPANS = {136: (2, 2, 1, 1), 292: (3, 3), 328: (1, 1, 2, 1),
              330: (1, 1, 2), 332: (1, 1, 1, 2), 358: (2, 1), **dict.fromkeys((74, 142, 352, 356), (2, 2))}
TRAVEL_SPANS = {74: (1, 2, 1), 138: (2, 1, 1), 142: (2, 2), 144: (2, 2),
                224: (1, 2), 292: (2, 1, 2, 1), 294: (3, 1), 328: (1, 1, 2, 1), 330: (1, 1, 2),
                352: (1, 2, 1), 358: (1, 2), 368: (2, 2)}
LOAD_SPANS = {36: (2, 2), 46: (1, 1, 2), 74: (2, 2), 78: (3, 2), 80: (3, 2),
              82: (2, 1), 84: (2, 1), 224: (1, 2), 316: (2, 2), 324: (1, 1, 2),
              328: (1, 3, 1), 332: (1, 3, 1), 334: (2, 1), 346: (3, 2), 348: (2, 1),
              352: (2, 2), 356: (2, 1, 1), 358: (1, 2), 366: (2, 1)}


def field(table, label):
    m = re.search(r'^' + re.escape(label) + r' (.+)$', table, re.M)
    return m[1] if m else ''


def cells(text, pattern, count, spans=()):
    """Reject partially parsed rows, including unaccounted-for blank markers."""
    if not re.fullmatch(rf'(?:{pattern})(?: (?:{pattern}))*', text):
        return []
    values = re.findall(pattern, text)
    if len(values) == count:
        return values
    if len(values) == 1:
        return values * count
    if len(values) == len(spans) and sum(spans) == count:
        return [value for value, width in zip(values, spans) for _ in range(width)]
    return []


def motion(axis, text):
    if axis == 'T' and text.startswith('Upper axis'):
        upper, lower = re.findall(DEG, text)
        return dict(upper_travel_deg=upper[:-1], lower_travel_deg=lower[:-1])
    if axis == 'R' and 'movement' in text:
        return {mode.lower() + '_travel_deg': angle[:-1] if angle.startswith('±') else float(angle[:-1])
                for mode, angle in re.findall(rf'(\w+) movement ({DEG})', text)}
    if axis in ('T', 'R') and re.fullmatch(DEG, text):
        return dict(travel_deg=text[:-1] if text.startswith('±') else float(text[:-1]))
    if axis not in ('T', 'R'):
        if re.fullmatch(MM, text):
            return dict(travel_mm=text[:-3] if 'to' in text or '±' in text else float(text[:-3]))
        match = re.fullmatch(rf'([XY]+) ax(?:is|es) ({MM}), Z axis ({MM})', text)
        if match and match[1] + 'Z' == axis:
            return {f'travel_{a.lower()}_mm': match[2][:-3] for a in match[1]} | {
                'travel_z_mm': match[3][:-3] if 'to' in match[3] else float(match[3][:-3])}
    return {}


def table_rows(table, page):
    headers = re.findall(r'^Model number(?: \(([^)]+)\))? (.+)$', table, re.M)
    if not headers:
        return
    count = len(headers[0][1].split())
    direction = field(table, 'Travel direction')
    if 24 <= page <= 34:
        sizes = travels = (2, 2)
    elif 154 <= page <= 160:
        sizes = travels = (4, 4)
    else:
        sizes = SIZE_SPANS.get(page, ())
        travels = TRAVEL_SPANS.get(page, ())
    sensitivity = {314: (2, 1), 294: (1, 1, 2)}.get(page, ())
    high_grade = 192 <= page <= 220 or 232 <= page <= 290
    if high_grade:
        # Reject incomplete headers before interpreting merged feed columns.
        if page <= 220:
            expected = 4 if page in (192, 202, 212) else 6
        else:
            expected = {0: 6, 2: 3, 4: 6, 6: 3}.get((page - 232) % 20, 4)
        if count != expected:
            return
        # Center/side pairs share feeds; fine-pitch columns have shorter travel.
        travels = {6: (4, 2), 4: (3, 1), 3: (2, 1)}[count]
        sensitivity = {6: (2, 2, 2), 4: (2, 2) if page in (192, 202, 212) else (1, 1, 2), 3: ()}[count]
    platforms = cells(field(table, 'Stage surface'), SURFACE, count, sizes)
    loads = cells(field(table, 'Load capacity'), rf'{NUM} N \({NUM} kgf?\)', count, LOAD_SPANS.get(page, ()))
    travel = field(table, 'Travel amount')
    if page in (328, 330):
        # Wrapped rotary ranges are above and below the travel row.
        wrapped = re.search(r'^Coarse movement 360°,\nTravel amount .+\n(fine movement ±[\d.]+°)$', table, re.M)
        if not wrapped:
            return
        pos = len('Coarse movement 360° ') if page == 328 else 0
        travel = travel[:pos] + 'Coarse movement 360°, ' + wrapped[1] + ' ' + travel[pos:]
    if page in (80, 340):  # two double-axis cells split vertically around the row label
        upper = re.findall(r'Upper axis (±[\d.]+°)/', table)
        lower = re.findall(r'lower axis (±[\d.]+°)', table)
        if len(upper) != 2 or len(lower) != 2:
            return
        travel += ''.join(f' Upper axis {u}/lower axis {l}' for u, l in zip(upper, lower))
    ranges = cells(travel, TRAVEL, count, travels)
    if not platforms or not loads or not ranges:
        return
    options = {}

    def measure(key, label, pattern, spans=()):
        values = cells(field(table, label), pattern, count, spans)
        if values:
            options[key] = [float(re.search(NUM, value)[0]) for value in values]

    measure('sensitivity_mm', 'Sensitivity', NUM + ' mm', sensitivity)
    heights = {78: (3, 2), 80: (3, 2), 136: (4, 2), 140: (2, 1),
               144: (2, 2), 146: (2, 2), 150: (2, 2)}
    measure('stage_height_mm', 'Stage height', NUM + ' mm', heights.get(page, ()))
    measure('rotation_center_height_mm', 'Rotation center (from stage top)', NUM + ' mm', (1, 1, 1, 1, 2))
    measure('rotation_center_offset_mm', 'Rotation center (from stage surface center)', NUM + ' mm')
    measure('parallelism_of_motion_mm', 'Parallelism of motion', NUM + ' mm')
    measure('mass_kg', 'Mass', NUM + ' kg', (2, 2) if 24 <= page <= 34 else ())
    if page < 100:
        unit, suffix = ('°', 'deg') if '°' in travel else (' mm', 'mm')
        spans = {36: (2, 2), 56: (2, 1), 58: (2, 1), 60: (2, 1)}.get(page, ())
        measure('positioning_accuracy_' + suffix, 'Positioning accuracy', NUM + unit,
                (1, 2, 1) if page == 74 else spans)
        measure('repeatability_' + suffix, 'Repeatability', '±' + NUM + unit,
                (3, 1) if page == 74 else spans)
    if page not in (46, 48, 50, 74, 316):  # wrapped accuracy rows
        straight = re.findall(r'Straightness(?: \(horizontal/vertical\))?:? (' + NUM + ' mm)', table)
        values = cells(' '.join(straight), NUM + ' mm', count, (2, 1) if page in (58, 366) else ())
        if values:
            options['straightness_mm'] = [float(v[:-3]) for v in values]
    guide = field(table, 'Travel guide')
    if guide in ('Dovetail', 'Sliding', 'Ball bearings', 'Cross roller bearings', 'Ball bushing',
                 'V-groove and cross rollers', 'HG-VCR (V-groove and cross rollers)',
                 'HG-VCR method (V-groove and cross rollers)', 'V-groove and steel balls'):
        options['guide'] = [guide] * count
    if high_grade:
        positions = cells(field(table, 'Operating part mounting position'), r'(?:Center|Side)', count)
        if positions:
            options['operating_position'] = positions
        for label, key in [('Clamp method', 'clamp_method'), ('Main materials/surface treatment', 'material_finish')]:
            if field(table, label):
                options[key] = [field(table, label)] * count
    for label, row in headers:
        models = row.split()
        if len(models) != count or not all(re.fullmatch(r'TA?[LRT][A-Z]-[A-Z0-9]+(?:-[A-Z0-9]+)*|-', s) for s in models):
            continue
        for i, sku in enumerate(models):
            if sku == '-':  # absent reverse option; preserve its column
                continue
            family = sku.split('-')[0].replace('TA', 'T')
            if family == 'TLM':
                axis = 'YZ' if page == 364 else 'XZ'
            else:
                axis = {'TLS': 'X', 'TLD': 'XY', 'TLV': 'Z', 'TLZ': 'Z', 'TLT': 'XYZ',
                        'TRS': 'R', 'TTS': 'T', 'TTD': 'T'}.get(family)
            if not axis or (axis not in ('R', 'T') and axis + '-axis' not in direction.split()):
                continue
            attrs = motion(axis, ranges[i])
            if not attrs:
                continue
            if axis == 'T':
                attrs['axis_count'] = 2 if family == 'TTD' else 1
            elif axis != 'R':
                attrs['axes'] = axis
            if platforms[i].startswith('φ'):
                attrs['table_diameter_mm'] = float(platforms[i][1:-3])
            else:
                attrs['table_width_mm'], attrs['table_length_mm'] = map(float, re.findall(NUM, platforms[i]))
            attrs.update({key: values[i] for key, values in options.items()})
            attrs['load_capacity_n'] = float(loads[i].split()[0])
            attrs['operation'] = 'motorized' if page < 100 else 'manual'
            if label.lower().startswith('symmetrical'):
                attrs['mirror_configuration'] = True
            if label == 'Reverse micrometer':
                attrs['reverse_micrometer'] = True
            if 154 <= page <= 186:
                attrs['feed_method'] = 'rack & pinion'
            yield sku, KINDS[axis], attrs


def rows(text, page):
    if page not in PAGES:
        return
    if page == 42:  # two side-by-side tables, split at the second Model number label
        heading = next((line for line in text.splitlines() if line.count('Model number') == 2), '')
        if not heading:
            return
        boundary = heading.rindex('Model number')
        for span in (slice(None, boundary), slice(boundary, None)):
            yield from table_rows('\n'.join(' '.join(line[span].split()) for line in text.splitlines()), page)
        return
    text = '\n'.join(' '.join(line.split()) for line in text.splitlines())
    if page == 292:  # first table is beside a features column
        text = re.sub(r'^.*?\b(Model number|Stage surface|Travel amount |Sensitivity )', r'\1', text, flags=re.M)
    for table in re.split(r'(?=^Model number (?:T|\([Ss]tandard))', text, flags=re.M)[1:]:
        yield from table_rows(table, page)


def parts(root=ROOT):
    pdf = root / 'thkchuocatalog-en.pdf'
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')
    # Printed folios trail PDF pages by one. Require both table and index evidence.
    index = {(sku, int(folio) + 1) for sku, folio in re.findall(
        r'\b(T[A-Z]+-[A-Z0-9-]+) +(\d+)\b', '\n'.join(pages[371:375]))}
    seen = set()
    for page, text in enumerate(pages, 1):
        for sku, kind, attrs in rows(text, page):
            if (sku, page) not in index:
                raise ValueError(f'Unconfirmed Chuo model {sku} on PDF page {page}')
            if sku.casefold() in seen:
                raise ValueError(f'Duplicate Chuo model {sku}')
            seen.add(sku.casefold())
            title = f"{sku} {attrs['operation']} {kind.replace('-', ' ')}"
            yield make(pdf, page, sku, 'optomechanics', kind, title, attributes=attrs)


if __name__ == '__main__':
    run('chuo', parts(), sys.argv[1:])

"""Import objective specification rows from Mitutoyo E14020 (PDF spreads)."""
import argparse
import re
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/mitutoyo'
N = r'\d+(?:\.\d+)?'
ROW = re.compile(
    rf'\b(?P<model>(?:ML|CF|(?:WLI|M|BD|G|LCD) Plan (?:Apo(?: NIR| NUV)?(?: HR| B| SL)?|UV))'
    rf' ?(?P<mag>{N})X(?: \(t(?P<glass>{N})\))?) (?:\*\d? )?'
    rf'(?P<sku>37[58]-\d{{3}}(?:-\d+)?) (?P<na>{N}) (?P<wd>{N}) ')


def rows(page, text):
    for raw in text.splitlines():
        line = ' '.join(raw.split())
        # Two tables may be interleaved horizontally on the same line.
        for m in ROW.finditer(line):
            attrs = dict(model=m['model'], magnification=float(m['mag']),
                         numerical_aperture=float(m['na']), working_distance_mm=float(m['wd']))
            if m['glass']:
                attrs['glass_thickness_mm'] = float(m['glass'])
            cells = iter(line[m.end():].split())
            efl = None
            if page == 18:  # UV tables print f266 before f550.
                attrs['efl_266_nm_mm'] = float(next(cells))
            if page < 19:
                efl = float(next(cells))
            attrs['resolution_um'] = float(next(cells))
            if page == 9:
                attrs['parfocal_length_mm'] = float(next(cells))
                attrs['wli_unit_fov_mm'] = next(cells)
            else:
                attrs['depth_of_focus_plus_minus_um'] = float(next(cells))
                key = 'eyepiece_24_fov_mm' if page >= 19 else 'field_number_30_fov_mm'
                attrs[key] = float(next(cells))
                if page in (17, 18):
                    attrs['field_number_16_fov_mm'] = float(next(cells))
            camera = '1_2' if page >= 19 else '2_3'
            attrs[f'camera_{camera}_inch_fov_mm'] = next(cells)
            if page == 9:
                attrs['tube_lens_efl_mm'] = float(next(cells))
                attrs['length_excluding_mounting_screws_mm'] = float(next(cells))
                # Diameter and screw cells wrap across lines; mass ends the row.
                attrs['mass_g'] = int(line.split()[-1])
            else:
                attrs['mass_g'] = int(next(cells))
            yield m['sku'], efl, attrs


def parts(root=ROOT):
    pdf = root / 'E14020.pdf'
    records = {}
    for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
        if page != 9 and not 14 <= page <= 20:
            continue
        for sku, efl, attrs in rows(page, text):
            title = f"Mitutoyo {attrs['model']} objective"
            part = make(pdf, page, sku, 'objective', 'microscope-objective', title,
                        efl_mm=efl, attributes=attrs)
            if sku in records:
                # ML 5X and CF 5X share the same code and specifications.
                first = records[sku]
                original = first.component.attributes
                alias = attrs.pop('model')
                if sku != '375-034-1' or attrs != {k: v for k, v in original.items() if k != 'model'}:
                    raise ValueError(f'conflicting rows for {sku}')
                original['alternate_model'] = alias
                first.sources.extend(part.sources)
            else:
                records[sku] = part
    yield from records.values()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = list(parts())
    if not records:
        parser.error('no objective rows found')
    if not args.dry_run:
        for part in records:
            store.save(checked(part))
    print(len(records), 'objectives')

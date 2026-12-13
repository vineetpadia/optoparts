from collections import Counter
from pathlib import Path
import runpy

import pytest

from optoparts import store
from optoparts.schema import Part


script = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_clearance.py'))
folder = store.PARTS_DIR / 'optosigma'


def load(sku):
    return Part.model_validate_json((folder / f'{sku}.json').read_text())


def test_clearance_specs():
    base = load('011-0225')
    coated = load('011-0225-A55')
    assert base.component.efl_mm == coated.component.efl_mm == 9
    assert base.component.attributes['coating'] == 'uncoated'
    assert coated.component.wavelength_range_nm == (425, 675)
    assert load('017-0195').component.thickness_mm == 2
    assert load('022-0893').component.height_mm == 100
    assert load('024-1110').component.subtype == 'grin-convex'
    assert load('024-0130').component.subtype == 'grin-plano'
    assert load('034-2270').component.wavelength_range_nm == (420, 540)
    assert load('034-0155').component.center_wavelength_nm == 248.4
    assert load('035-0150').component.attributes['roc_mm'] == 50


def test_duplicate_guard():
    candidate = load('011-0225')
    modern = load('SLB-10-20P').model_dump()
    modern['lens'].update(diameter_mm=5, efl_mm=9.01)
    new = script['new_parts']
    assert not list(new([candidate], [modern]))
    assert not list(new([candidate, candidate], []))
    assert not list(new([candidate], [candidate.model_dump()]))
    assert list(new([candidate], [])) == [candidate]


def test_validated_legacy_records():
    parts = [load(path.stem) for path in folder.glob('0??-????*.json')]
    assert Counter(p.category for p in parts) == {
        'catalog-lens': 163, 'catalog-mirror': 131, 'cylindrical-lens': 26, 'objective': 1}
    assert len({p.component.model_dump_json() for p in parts}) == len(parts)
    for part in parts:
        assert part.offer is None
        source, = part.sources
        assert source.kind == 'catalog-pdf'
        assert source.url.endswith(f"#page={part.checks['pdf_page']}")


def test_cached_rows_round_trip():
    if not all((script['ROOT'] / f'Clearance-{name}.pdf.txt').exists() for name in ('Lenses', 'Mirrors')):
        pytest.skip('requires local clearance tables')
    current = [load(path.stem).model_dump() for path in folder.glob('*.json') if not path.name.startswith('0')]
    rows = list(script['new_parts'](script['candidates'](), current))
    assert len(rows) == 321
    for row in rows:
        saved = load(row.part_number)
        assert row.component == saved.component
        assert row.sources[0].url == saved.sources[0].url

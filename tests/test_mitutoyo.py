import runpy
from collections import Counter
from pathlib import Path

import pytest

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
importer = runpy.run_path(str(ROOT / 'scripts/import_mitutoyo.py'))
DATA = ROOT / 'data/parts/mitutoyo'


def test_only_printed_table_codes():
    text = '''M Plan Apo HR 3X *3 Contact Mitutoyo 0.126 34.0 66.7 2.2 17.3 10 2.20×2.93 270
    Where M Plan Apo NIR HR100X (378-864-5) is used
    M Plan Apo 1X *1 378-800-12 0.025 11.0 200 11.0 440 30 6.6×8.8 380'''
    (sku, efl, attrs), = importer['rows'](14, text)
    assert (sku, efl, attrs['numerical_aperture']) == ('378-800-12', 200, 0.025)


def test_published_objectives():
    records = {p.stem: Part.model_validate_json(p.read_text()) for p in DATA.glob('*.json')}
    assert len(records) == 71
    assert Counter(p.checks['pdf_page'] for p in records.values()) == {
        9: 5, 14: 12, 15: 12, 16: 17, 17: 8, 18: 6, 19: 7, 20: 4}
    for sku, part in records.items():
        assert part.id == f'mitutoyo:{sku}' and part.part_number == sku
        assert part.category == 'objective' and part.offer is None and part.lens is None
        assert part.sources[0].url.endswith(f"E14020.pdf#page={part.checks['pdf_page']}")
        assert part.component.attributes['working_distance_mm'] > 0
    shared = records['375-034-1']
    assert shared.component.efl_mm is None and len(shared.sources) == 2
    assert shared.component.attributes['alternate_model'] == 'CF 5X'
    uv = records['378-844-15'].component
    assert (uv.efl_mm, uv.attributes['efl_266_nm_mm']) == (20.3, 20)
    assert records['378-869-5'].component.attributes['glass_thickness_mm'] == 0.7
    assert records['378-400'].component.attributes['parfocal_length_mm'] == 60


@pytest.mark.skipif(not (importer['ROOT'] / 'E14020.pdf.txt').exists(), reason='no cached catalog')
def test_cache_matches_published_specs():
    parsed = {p.part_number: p.component for p in importer['parts']()}
    assert parsed == {p.stem: Part.model_validate_json(p.read_text()).component for p in DATA.glob('*.json')}

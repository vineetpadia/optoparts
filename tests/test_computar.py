import runpy
from pathlib import Path

import pytest

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
importer = runpy.run_path(str(ROOT / 'scripts/import_computar.py'))
rows = importer['rows']
DATA = ROOT / 'data/parts/computar'


def test_only_printed_models_and_aligned_columns():
    text = '''M0528-MPX M0828-MPX
    Focal Length 5.5mm 8mm
    Operation Iris F2.8 - F16.0 F2.8 - F16.0
    Range Focus 0.1m - Inf 0.1m - Inf
    Back Focal Length 9.4mm 10.2mm
    Mount C-Mount C-Mount
    Weight 116g 89g'''
    first, second = rows(28, text)
    assert first[0] == 'M0528-MPX' and first[2]['efl_mm'] == 5.5
    assert second[2]['back_focal_length_mm'] == 10.2
    with pytest.raises(ValueError):
        list(rows(28, text.replace('116g ', '')))
    assert not list(rows(59, text))  # field-of-view appendix


def test_varifocal_no_invented_efl():
    row, = rows(53, 'NEW EG7Z1519KCS-MPWIR 1/1.8" CS 15mm - 100mm F1.9 - F16C P-iris 3.0m M52 P=0.75mm 54 49 123 433g')
    name, kind, attrs = row
    assert (name, kind) == ('EG7Z1519KCS-MPWIR', 'varifocal')
    assert 'efl_mm' not in attrs
    assert (attrs['focal_length_min_mm'], attrs['focal_length_max_mm']) == (15, 100)


def test_published_parts():
    records = {p.stem: Part.model_validate_json(p.read_text()) for p in DATA.glob('*.json')}
    assert len(records) == 206
    for sku, p in records.items():
        assert p.id == f'computar:{sku}' and p.offer is None
        assert p.category == 'imaging-lens' and p.component and not p.lens
        assert p.sources[0].url.endswith(f"#page={p.checks['pdf_page']}")
    assert records['TEC-M0565MPC'].component.attributes['weight_g'] == 80
    assert records['TEC-M0565MP'].component.attributes['weight_g'] == 77
    assert 'weight_g' not in records['VL0826U-MPZ'].component.attributes
    assert records['L1028KDRW'].component.efl_mm == 1.05


def test_cached_catalog_provenance():
    path = next(importer['ROOT'].glob('*.pdf.txt'), None)
    if not path:
        pytest.skip('local catalog not cached')
    pages = path.read_text().split('\f')
    records = list(importer['parts']())
    assert len(records) == 206
    for part in records:
        assert part.part_number in pages[part.checks['pdf_page'] - 1].split()
        stored = Part.model_validate_json((DATA / f'{part.part_number}.json').read_text())
        assert part.component == stored.component

import runpy
from collections import Counter
from pathlib import Path

import pytest

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
importer = runpy.run_path(str(ROOT / 'scripts/import_moritex.py'))
rows = importer['rows']
DATA = ROOT / 'data/parts/moritex'


def test_row_boundaries_and_ranges():
    text = '''ML-MC-UR Series
    ML-MC16UR-16C 16 150 ~ 550 0.095 ~ 0.029x ≤ 0.075 M25.5 × 0.5 Φ31.5 x 43.5 73.6
    f/2.5-f/16'''
    (sku, kind, a), = rows(9, text)
    assert (sku, kind) == ('ML-MC16UR-16C', 'macro')
    assert a['magnification_min'] == 0.029 and a['working_distance_max_mm'] == 550
    assert 'f_number' not in a
    assert not list(rows(14, text))
    assert not list(rows(26, 'MML2.5-HR110DVI-43F-\nSWIR'))


def test_published_parts():
    records = {p.stem: Part.model_validate_json(p.read_text()) for p in DATA.glob('*.json')}
    assert Counter(p.component.subtype for p in records.values()) == {
        'fixed-focal': 36, 'macro': 27, 'line-scan': 17, 'tube-lens': 7,
        'objective': 3, 'telecentric': 135, 'bi-telecentric': 60}
    for sku, p in records.items():
        assert p.id == f'moritex:{sku}' and p.offer is None and p.lens is None
        assert p.category == 'imaging-lens' and p.sources[0].kind == 'catalog-pdf'
        assert p.sources[0].url.endswith(f"#page={p.checks['pdf_page']}")
    assert 'MML014-HR110D-5M' not in records  # conflicting rows
    assert 'ML-MC5020XR-18C' not in records
    assert records['ML-U0618SR-18C'].component.efl_mm == 6
    assert records['ML-LS9040-67V70024'].component.efl_mm == 92.5
    assert records['MOL20-04710HR-38MA'].component.attributes['numerical_aperture'] == 0.468
    assert records['MML4-HR80D-NSW'].component.wavelength_range_nm == (850, 1700)
    assert records['MML05-ZR150DVI-20P'].component.attributes['numerical_aperture_min'] == 0.016
    assert records['MTL-4518C-041'].component.attributes['field_of_view_mm'] == 45


def test_cached_catalog():
    path = importer['ROOT'] / 'Catalog_Lens_EN.pdf.txt'
    if not path.exists():
        pytest.skip('local catalog text missing')
    pages = path.read_text().split('\f')
    parts = list(importer['parts']())
    assert len(parts) == 285
    for p in parts:
        assert p.part_number in pages[p.checks['pdf_page'] - 1].split()
        saved = Part.model_validate_json((DATA / f'{p.part_number}.json').read_text())
        assert p.component == saved.component and p.checks == saved.checks

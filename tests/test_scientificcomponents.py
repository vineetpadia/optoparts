from pathlib import Path
import runpy

import pytest

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
IMPORT = runpy.run_path(str(ROOT / 'scripts/import_scientificcomponents.py'))


@pytest.fixture(scope='module')
def catalog():
    return {p.stem: Part.model_validate_json(p.read_text())
            for p in (ROOT / 'data/parts/scientificcomponents').glob('*.json')}


def test_fixed_models_only(catalog):
    assert len(catalog) == 298
    assert not {'PCL-28', 'PCL-29', 'ABB-08', 'P-01', 'CW-172', 'ANDF-207'} & catalog.keys()
    for sku, part in catalog.items():
        assert part.id == f'scientificcomponents:{sku}'
        assert part.offer is None and part.component is not None
        assert part.sources[0].url.endswith(f"#page={part.checks['pdf_page']}")
    assert catalog['ABB-09'].component.thickness_mm == 10
    assert catalog['DHDP-75'].component.height_mm == 100


def test_column_meanings(catalog):
    lens = catalog['PCL-21'].component
    assert lens.efl_mm is None and lens.attributes['focal_length_mm'] == -1000
    assert lens.attributes['center_thickness_mm'] == 3
    assert catalog['DCL-54'].component.attributes['edge_thickness_mm'] == 7
    assert catalog['ASL-142'].component.efl_mm == 4
    assert catalog['IF-202'].component.bandwidth_nm == 8
    assert catalog['IF-202'].component.center_wavelength_nm == 436
    assert catalog['Off-APMM-280'].component.attributes['Y_offset_mm'] == 58.64
    assert catalog['MO-328'].component.attributes['working_distance_mm'] == 0.5
    assert catalog['BTFP-303'].component.width_mm == 20
    assert catalog['HR-BBM-253'].component.wavelength_range_nm == (400, 700)


def test_cached_import(catalog):
    if not IMPORT['PDF'].exists():
        pytest.skip('Local PDF not cached')
    parts = IMPORT['parts']()
    assert len(parts) == len(catalog)
    assert {p.part_number: p.component for p in parts} == {k: v.component for k, v in catalog.items()}

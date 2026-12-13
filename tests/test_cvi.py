from pathlib import Path
from runpy import run_path

import pytest

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
importer = run_path(str(ROOT / 'scripts/import_cvi.py'))
PDF, parts, rows = importer['PDF'], importer['parts'], importer['rows']


@pytest.fixture(scope='module')
def catalog():
    folder = ROOT / 'data/parts/cvi'
    records = [Part.model_validate_json(p.read_text()) for p in folder.glob('*.json')]
    by_sku = {p.part_number: p for p in records}
    assert len(records) == len(by_sku) >= 900
    return by_sku


def test_spec_only(catalog):
    for sku, p in catalog.items():
        assert p.id == f'cvi:{sku}' and p.offer is None and p.component
        assert p.sources[0].url.endswith(f"#page={p.checks['pdf_page']}")
        assert p.sources[0].kind == 'catalog-pdf'


def test_beams_and_polarization(catalog):
    plate = catalog['BS1-532-50-1012-45P'].component
    assert (plate.center_wavelength_nm, plate.diameter_mm, plate.thickness_mm) == (532, 25.4, 3.175)
    assert plate.attributes['polarization'] == 'P'
    assert catalog['PBSO-532-050'].component.width_mm == 12.7
    assert catalog['PBSO-532-100'].component.width_mm == 25.4
    assert catalog['PBSH-450-2000-100'].component.wavelength_range_nm == (450, 2000)
    pol = catalog['TFP-532-RW-28.6-14.3-3.2-UV'].component
    assert (pol.width_mm, pol.height_mm, pol.thickness_mm) == (28.6, 14.3, 3.18)
    assert 'LWP-45-RP266-TU1064' not in catalog
    assert 'LWP-45-RP266-TU1064/532-PW1-1012-UV' in catalog


def test_mirrors_and_lenses(catalog):
    assert catalog['FLM-1550-1025-45'].component.attributes['AOI_deg'] == 45
    assert catalog['SMCC-0525-0.025-UV'].component.attributes['radius_m'] == 0.025
    lens = catalog['PLCC-25.4-51.5-UV'].component
    assert (lens.efl_mm, lens.thickness_mm, lens.material) == (-100, 2, 'Fused silica')
    assert catalog['LPK-25.0-518.7-C'].component.thickness_mm is None
    assert catalog['RCX-40.0-25.4-508.6-UV'].component.height_mm == 25.4
    assert 'PLCX-25.4-51.5-UV-248' not in catalog
    assert not list(rows(34, 'EXAMPLE: PLCX-25.4-51.5-UV-248'))
    assert not list(rows(101, '532 50 ±4.0 P 25.4 3.175 BS1-532-50-1012-45S'))


@pytest.mark.skipif(not PDF.exists(), reason='local CVI catalog not cached')
def test_reproduce_printed_models(catalog):
    pages = PDF.with_suffix('.pdf.txt').read_text().split('\f')
    assert {p.part_number: p for p in parts()} == catalog
    for sku, p in catalog.items():
        assert sku in pages[p.checks['pdf_page'] - 1].split()

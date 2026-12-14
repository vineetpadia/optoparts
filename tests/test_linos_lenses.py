"""Offline regression checks for the LINOS lens tables."""
from collections import Counter

import pytest

from scripts.import_linos_lenses import PDF, parts


@pytest.fixture(scope='module')
def lenses():
    if not PDF.with_suffix('.pdf.txt').exists():
        pytest.skip('LINOS catalog not cached')
    records = list(parts())
    by_number = {p.part_number: p for p in records}
    assert len(records) == len(by_number) == 689
    return by_number


def test_explicit_rows_and_sources(lenses):
    text = PDF.with_suffix('.pdf.txt').read_text().split('\f')
    url = PDF.with_suffix('.pdf.url').read_text().strip()
    assert Counter(x.category for x in lenses.values()) == {
        'catalog-lens': 521, 'asphere': 8, 'objective': 45, 'imaging-lens': 115}
    for sku, part in lenses.items():
        page = part.checks['pdf_page']
        assert sku in text[page - 1]
        assert part.sources[0].url == f'{url}#page={page}'
        assert part.offer is None and part.lens is None
        assert part.id == 'linos:' + sku
    assert not {'G312003322', '35-31-40-000', 'G030559000', '0703-107-824-00'} & lenses.keys()


def test_glass_tables(lenses):
    for sku in ('G052001000', 'G052101000'):
        c = lenses[sku].component
        assert c.diameter_mm == 3 and c.clear_aperture_mm == 2.5
        assert c.attributes['mount_outer_diameter_mm'] == 16
    assert lenses['G052001000'].component.attributes['coating'] == 'ARB2 VIS'
    assert lenses['G052101000'].component.attributes['coating'] == 'uncoated'
    uv = lenses['G314419000'].component
    assert uv.efl_mm == -10 and uv.material == 'fused silica'
    assert uv.attributes['efl_193nm_mm'] == -8.94
    assert uv.attributes['bfl_248nm_mm'] == -10.52
    asphere = lenses['G063097000'].component
    assert asphere.clear_aperture_mm == 21.4 and asphere.thickness_mm == 10.2
    assert asphere.attributes['efl_588nm_mm'] == 18.8


def test_scan_and_imaging(lenses):
    scan = lenses['4401-547-000-21'].component
    assert scan.wavelength_range_nm == (515, 540) and scan.material == 'fused silica'
    assert scan.attributes['spot_diameter_um'] == 9
    assert lenses['4401-304-000-21'].component.material == 'optical glass'
    rodagon = lenses['0701-389-000-20'].component
    assert rodagon.efl_mm == 28 and 'image_circle_mm' not in rodagon.attributes
    assert lenses['G399580000'].component.efl_mm is None
    assert lenses['35-03-50-000'].title == 'Tunable lens focus module'

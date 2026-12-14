"""Check the offline LINOS optics import against the catalog and stored records."""
from collections import Counter
import re

import pytest

from optoparts.schema import Part
from scripts.import_linos_optics import PDF, parts


@pytest.fixture(scope='module')
def optics():
    if not PDF.with_suffix('.pdf.txt').exists():
        pytest.skip('LINOS catalog not cached')
    records = list(parts())
    indexed = {p.part_number: p for p in records}
    assert len(records) == len(indexed) == 584
    return indexed


def test_round_trip_and_evidence(optics):
    pages = PDF.with_suffix('.pdf.txt').read_text().split('\f')
    url = PDF.with_suffix('.pdf.url').read_text().strip()
    assert Counter(p.category for p in optics.values()) == {
        'catalog-mirror': 180, 'filter': 153, 'beamsplitter': 68, 'catalog-waveplate': 68,
        'window': 55, 'polarizer': 37, 'prism': 23}
    for sku, part in optics.items():
        page = part.checks['pdf_page']
        assert re.search(r'\b' + sku + r'\s*$', pages[page-1], re.M)
        assert part.sources[0].url == f'{url}#page={page}'
        assert part.offer is part.lens is part.mirror is part.waveplate is None
        assert Part.model_validate_json(part.model_dump_json()) == part
        assert any(value is not None for name, value in part.component.model_dump().items()
                   if name.endswith(('_mm', '_nm')))


def test_windows_prisms_and_filters(optics):
    brewster = optics['G390215000'].component
    assert (brewster.width_mm, brewster.length_mm, brewster.thickness_mm) == (12.7, 22.5, 4)
    assert brewster.attributes['flatness_both_surfaces_lambda'] == '1/10'
    assert optics['G334489000'].component.thickness_mm is None
    assert optics['G339949000'].component.material == 'Fused silica'
    assert optics['G339953000'].component.height_mm == 20
    nd = optics['G063466000'].component
    assert (nd.diameter_mm, nd.clear_aperture_mm, nd.optical_density) == (22.4, 21.4, 3)
    assert nd.attributes['transmission_percent'] == 0.1
    assert optics['G380220030'].category == 'filter'
    assert optics['G380255032'].category == 'catalog-mirror'


def test_mirrors_and_splitters(optics):
    assert 'G317704000' not in optics  # matching condenser, not mirror
    concave = optics['G063611000'].component
    assert (concave.efl_mm, concave.diameter_mm, concave.clear_aperture_mm) == (12.5, 22.2, 20)
    assert optics['G340010332'].component.wavelength_range_nm == (220, 3000)
    assert optics['G340781000'].component.material == 'Tempered glass'
    splitter = optics['G344332000'].component
    assert splitter.thickness_mm == 3.5 and splitter.attributes['ratio_R_T'] == '20:80'
    assert optics['G335518000'].component.length_mm == 12.5
    cube = optics['G335599000'].component
    assert cube.wavelength_range_nm == (700, 900) and cube.attributes['extinction_Tp_Ts'] == '2000:1'


def test_polarization(optics):
    assert optics['G033201000'].component.clear_aperture_mm == 12
    assert optics['G335731000'].component.wavelength_range_nm == (390, 480)
    plate = optics['G362701447'].component
    assert plate.attributes['order'] == 'zero' and plate.attributes['retardation'] == 'λ/4'
    assert (plate.center_wavelength_nm, plate.clear_aperture_mm) == (1064, 9)
    achromat = optics['G362021291'].component
    assert achromat.diameter_mm is None and achromat.clear_aperture_mm == 12.5
    assert achromat.wavelength_range_nm == (400, 700)

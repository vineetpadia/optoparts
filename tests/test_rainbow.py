from pathlib import Path

import pytest

from optoparts.schema import Part
from scripts.import_rainbow import PDF, filters, lenses, parts


@pytest.fixture(scope='module')
def catalog():
    root = Path(__file__).resolve().parents[1] / 'data/parts/rainbow'
    return {path.stem: Part.model_validate_json(path.read_text()) for path in root.glob('*.json')}


def test_rendered_lens_rows(catalog):
    lens = catalog['PX-3.6-1.8-C'].component
    assert lens.diameter_mm == 3.6 and lens.thickness_mm == 2
    assert lens.attributes == {'nominal_f_mm': 3.5, 'R_mm': 1.8}
    assert lens.efl_mm is None
    assert catalog['ADL-6.35-19.0'].component.efl_mm == 19
    cyl = catalog['CRPX-25.4-12.7-12.7-CF'].component
    assert (cyl.length_mm, cyl.width_mm, cyl.thickness_mm) == (25.4, 12.7, 5)


def test_rendered_units_and_columns(catalog):
    window = catalog['WI-0525-MF'].component
    assert (window.diameter_mm, window.thickness_mm) == (12.7, 6.35)
    assert catalog['MX-0537-0.10-C'].component.material == 'BK7'
    mirror = catalog['MC-0643-0.50-UV'].component
    assert (mirror.diameter_mm, mirror.thickness_mm, mirror.material) == (15, 11, 'Fused Silica')
    band = catalog['BF-200-220.0-10'].component
    assert (band.diameter_mm, band.center_wavelength_nm, band.bandwidth_nm) == (50.8, 220, 10)
    assert catalog['RND-0.04-2.00-S'].component.optical_density == 0.04
    assert catalog['LPF-400-1.00-R'].component.cut_wavelength_nm == 400


def test_no_repaired_or_duplicate_codes(catalog):
    assert not {'PW-0525-C', 'PX-10.0-16.0-UV', 'BF-050-244.0-10', 'BF-050-440.0-10'} & catalog.keys()
    assert not list(lenses(15, 'PX-4.0-6.0-C 6.0 4.0 3.1 6.0 6.1 6.2 1.5', 'BK7'))
    assert not list(filters(137, 'BF-050-220.0-10 220.0 10 12.0'))


@pytest.mark.skipif(not PDF.exists(), reason='requires local Rainbow PDF')
def test_every_order_on_cited_pdf_page(catalog):
    pymupdf = pytest.importorskip('pymupdf')
    with pymupdf.open(PDF) as doc:
        tokens = [set(page.get_text().split()) for page in doc]
    generated = list(parts())
    assert len(generated) == len(catalog) == 2301
    for p in generated:
        page = p.checks['pdf_page']
        assert p.part_number in tokens[page - 1]
        assert p.sources[0].url.endswith(f'#page={page}')
        assert p.offer is None and p.component == catalog[p.part_number].component

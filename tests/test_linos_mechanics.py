"""Offline checks against the LINOS mechanical chapter and its order codes."""
import pytest

from scripts.import_linos_mechanics import PDF, parts


@pytest.fixture(scope='module')
def mechanics():
    if not PDF.with_suffix('.pdf.txt').exists():
        pytest.skip('LINOS catalog not cached')
    records = list(parts())
    indexed = {x.part_number: x for x in records}
    assert len(indexed) == len(records) == 517
    return indexed


def test_literal_codes_and_provenance(mechanics):
    pages = PDF.with_suffix('.pdf.txt').read_text().split('\f')
    url = PDF.with_suffix('.pdf.url').read_text().strip()
    for sku, part in mechanics.items():
        page = part.checks['pdf_page']
        assert sku in pages[page - 1].replace(' ', '')
        assert part.sources[0].url == f'{url}#page={page}'
        assert part.category == 'optomechanics' and part.offer is None
    assert 'G550519000' not in mechanics  # inconsistent diaphragm OD
    assert 'G063418000' not in mechanics  # polarizer


def test_bench_and_mount_dimensions(mechanics):
    for code, diameter, length in [('G061207000', 6, 20), ('G051217000', 4, 200),
                                   ('G024240000', 14, 40)]:
        spec = mechanics[code].component
        assert (spec.diameter_mm, spec.length_mm) == (diameter, length)
    assert mechanics['G023041000'].component.height_mm == 50
    assert mechanics['G036068000'].component.attributes['optical_axis_height_mm'] == 40
    board = mechanics['G437510312'].component
    assert (board.width_mm, board.length_mm, board.thickness_mm) == (450, 600, 50)
    mount = mechanics['G050423000'].component
    assert (mount.clear_aperture_mm, mount.diameter_mm, mount.length_mm) == (2.5, 16, 8)
    assert mount.attributes['optic_diameter_mm'] == 3
    assert mount.attributes['max_edge_thickness_mm'] == 3.4


def test_table_boundaries(mechanics):
    stage = mechanics['G402150000'].component.attributes
    assert stage['load_N'] == 100 and 'orthogonality_arcsec' not in stage
    assert mechanics['G403331000'].component.attributes['orthogonality_arcsec'] == 30
    assert mechanics['G061361000'].component.length_mm == 1000
    assert mechanics['G026512000'].component.attributes['hole_pattern'] is False
    assert mechanics['G040149000'].component.clear_aperture_mm == .005
    assert mechanics['G040156000'].component.attributes['slit_width_mm'] == .2

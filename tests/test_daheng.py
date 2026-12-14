"""Check the published records without requiring the private PDF cache."""
from collections import Counter
from pathlib import Path

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1] / 'data/parts/daheng'
URL = 'https://www.eot.it/pdf/China%20Daheng%20Optics%20catalog%202012.pdf#page='


def part(sku):
    return Part.model_validate_json((ROOT / f'{sku}.json').read_text())


def test_explicit_catalog_rows():
    records = [part(path.stem) for path in ROOT.glob('*.json')]
    assert Counter(p.category for p in records) == {
        'beamsplitter': 100, 'catalog-waveplate': 51, 'polarizer': 12, 'optomechanics': 264,
        'catalog-lens': 295, 'catalog-mirror': 90, 'filter': 80, 'imaging-lens': 48,
        'prism': 40, 'cylindrical-lens': 14, 'window': 10}
    assert len({p.id for p in records}) == len(records)
    for p in records:
        assert p.id == f'daheng:{p.part_number}' and p.offer is None
        assert p.sources[0].url == URL + str(p.checks['pdf_page'])
        assert all(s.kind == 'catalog-pdf' and s.url.startswith(URL) for s in p.sources)
    assert not (ROOT / 'GCC-401121.json').exists()  # Page 123 jumps from 112 to 131.


def test_rendered_tables_and_omissions():
    lens = part('GCL-010162B')
    assert lens.checks['pdf_page'] == 14 and lens.lens is None
    assert lens.component.attributes['edge_thickness_mm'] == 1.98
    assert part('GCL-010132').component.thickness_mm == 2.9
    assert part('GCL-010711').component.efl_mm == -30
    assert not (ROOT / 'GCL-010122.json').exists()  # Shifted columns on p.13.
    assert not (ROOT / 'GCL-010154.json').exists()  # Only 154B is listed.
    assert part('GCO-310101').component.efl_mm is None  # Two conflicting EFL columns.
    assert part('GCL-030104A').component.attributes['angle_tolerance'] == '±30"'
    assert part('GCC-101011').component.center_wavelength_nm == 457.9
    assert part('GCCH-101112').component.wavelength_range_nm == (700, 900)
    assert part('GCC-102111').component.height_mm == 60
    assert part('GCC-202119').component.center_wavelength_nm == 980
    assert part('GCC-301081').component.optical_density == 0.2
    assert part('GCC-414008').component.attributes['transmission_band_nm'] == '695-850'


def test_additional_mechanical_tables():
    mount = part('GCM-080804M')
    assert mount.checks['pdf_page'] == 182
    assert mount.component.attributes['optical_axis_height_mm'] == 26
    assert mount.component.attributes['optic_diameter_mm'] == 25.4
    assert mount.component.attributes['post_thread_gender'] == 'female'
    assert part('GCM-540401').component.attributes['E_mm'] == 15
    assert part('GCM-720111M').component.width_mm == 40
    assert part('GCM-720311M').component.width_mm == 60
    assert part('GCM-125001ASM').component.attributes['travel_mm'] == '±3.25'


def test_spectral_and_dimensional_exceptions():
    cube = part('GCC-402061').component
    assert cube.width_mm == cube.height_mm == cube.length_mm == 5
    assert cube.center_wavelength_nm == 1310 and cube.attributes['Rs_%'] == 99.9
    assert part('GCC-402104').component.width_mm == 50.8
    assert part('GCC-411103').component.diameter_mm == 50
    assert part('GCC-403112').component.wavelength_range_nm == (650, 900)
    assert part('GCL-060402').component.attributes['retardation'] == 'lambda/4'
    assert part('GCL-060412').component.attributes['retardation'] == 'lambda/2'
    assert part('GCL-060637').component.center_wavelength_nm == 800
    assert part('GCL-070215').component.clear_aperture_mm == 18


def test_drawing_evidence_and_thread_gender():
    mount = part('GCM-0402M').component.attributes
    assert mount['post_thread'] == 'M4' and mount['optical_axis_height_mm'] == 52
    assert mount['optic_diameter_max_mm'] == 64
    tapped = part('GCM-030101M')
    assert tapped.component.attributes['top_thread_gender'] == 'female'
    assert [s.url for s in tapped.sources] == [URL + '262', URL + '261']
    post = part('GCM-030111M').component
    assert post.attributes['stud_gender'] == 'male' and post.attributes['stud_projection_mm'] == 4
    holder = part('GCM-030301M').component
    assert holder.attributes['post_diameter_mm'] == post.diameter_mm == 12.7
    assert holder.diameter_mm == 25.4 and holder.attributes['base_thread_gender'] == 'male'
    assert 'top_thread' not in part('GCM-5304M').component.attributes
    assert part('GCM-5301M').component.attributes['top_thread'] == 'M6'
    assert part('GCM-3001M').component.attributes['hole_thread'] == 'M6'

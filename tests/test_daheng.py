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
        'beamsplitter': 92, 'catalog-waveplate': 51, 'polarizer': 6, 'optomechanics': 45}
    assert len({p.id for p in records}) == len(records)
    for p in records:
        assert p.id == f'daheng:{p.part_number}' and p.offer is None
        assert p.sources[0].url == URL + str(p.checks['pdf_page'])
        assert all(s.kind == 'catalog-pdf' and s.url.startswith(URL) for s in p.sources)
    assert not (ROOT / 'GCC-401121.json').exists()  # Page 123 jumps from 112 to 131.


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

import runpy
from collections import Counter
from pathlib import Path

from optoparts.engineering import normalize
from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
importer = runpy.run_path(str(ROOT / 'scripts/import_omega.py'))


def test_omega_stored_parts():
    parts = [Part.model_validate_json(p.read_text()) for p in (ROOT / 'data/parts/omega').glob('*.json')]
    assert len(parts) == len({p.id.casefold() for p in parts}) == 415
    assert Counter(p.component.subtype for p in parts) == {
        'bandpass': 261, 'notch': 3, 'longpass': 17, 'fluorescence-set': 62, 'neutral-density': 72}
    for part in parts:
        assert part.id == f'omega:{part.part_number}' and part.vendor == 'omega'
        assert part.offer is None and part.category == 'filter'
        source, = part.sources
        assert source.kind == 'catalog-pdf'
        assert source.url.startswith('https://www.lasercomponents.com/fileadmin/user_upload/home/Datasheets/omega/')
        assert source.url.endswith(f'.pdf#page={part.checks["pdf_page"]}')
        spec = part.component
        fields = normalize(part.model_dump())
        assert ('optical_density' in fields) == (spec.subtype == 'neutral-density')
        if spec.subtype != 'neutral-density':
            assert spec.optical_density is spec.diameter_mm is spec.thickness_mm is None
            assert spec.wavelength_range_nm is None
        if 'blocking_OD' in spec.attributes:
            assert fields['blocking_od'] == spec.attributes['blocking_OD']
    specs = {p.part_number: p.component for p in parts}
    assert not {'XL34', 'XLK34', 'XB23', 'XLRP537'} & specs.keys()
    assert specs['XB134'].bandwidth_nm == 1.5
    assert specs['XB35'].attributes['blocking_OD'] == 3
    sets = [s.attributes for s in specs.values() if s.subtype == 'fluorescence-set']
    roles = ('excitation', 'dichroic', 'emission')
    assert len({tuple(a[r + '_sku'] for r in roles) for a in sets}) == len(sets)
    assert specs['XF408'].attributes['excitation_sku'] == 'XF1409'
    assert specs['XF409'].attributes['emission_description'] == '510QMLP'
    assert specs['XND0.05/25'].clear_aperture_mm == 20
    assert specs['XND0.05/25'].optical_density == 0.05
    square = specs['XND1.0/50x50']
    assert square.width_mm == square.height_mm == 50 and square.diameter_mm is None
    assert specs['XL08'].bandwidth_nm == 3
    assert 'min_peak_transmission_%' not in specs['XLK08'].attributes
    assert specs['XLK08'].attributes['unblocked_min_peak_transmission_%'] == 80


def test_laser_table_case_and_semantics():
    rows = importer['rows']
    (sku, _, _, spec), = rows('laser-edge-longpass-filters', 1, '532.0 95% average to 1100 nm XRlP537 537QMlP')
    assert sku == 'XRLP537' and spec['cut_wavelength_nm'] == 537
    assert spec['attributes']['laser_wavelength_nm'] == 532
    assert spec['attributes']['blocking_OD'] == 5
    (sku, _, _, spec), = rows('laser-line-filters', 1, '532.0 > 90% 2.0 400 – 770 Xll532 532BP2.2')
    assert sku == 'XLL532' and spec['center_wavelength_nm'] == 532
    assert spec['attributes']['nominal_bandwidth_nm'] == 2
    assert spec['attributes']['blocking_range_nm'] == '400-770'
    assert 'bandwidth_nm' not in spec
    assert not list(rows('standard-bandpass-filters', 5, 'Product SKU 3RD580-600'))


def test_sets_need_three_components_and_ignore_cross_references():
    text = '''Filter Set SKU Applications
XF408          see XF403 Excitation XF1409 365QM35
               XF403 set Dichroic XF2001 400DClP
                         Emission XF3410 450QM60
XF403                    Excitation XF1415 380QM50'''
    (sku, _, _, spec), = importer['filter_sets'](text)
    assert sku == 'XF408'
    assert spec['attributes']['dichroic_description'] == '400DCLP'

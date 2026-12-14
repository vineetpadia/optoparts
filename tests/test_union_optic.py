from collections import Counter
from pathlib import Path

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1] / 'data/parts/union-optic'


def spec(sku):
    return Part.model_validate_json((ROOT / f'{sku}.json').read_text()).component


def test_tables_and_provenance():
    records = [Part.model_validate_json(f.read_text()) for f in ROOT.glob('*.json')]
    assert len({p.id for p in records}) == 214
    assert Counter(p.checks['pdf_page'] for p in records) == {
        17: 91, 18: 8, 31: 18, 32: 16, 34: 22, 35: 8, 36: 12, 37: 20, 38: 14, 39: 5}
    for p in records:
        page = p.checks['pdf_page']
        doc = 'Polarizing_Optic' if page < 31 else 'Optical_Element'
        assert p.id == f'union-optic:{p.part_number}' and p.offer is None
        assert p.sources[0].url == f'https://www.u-optic.com/uoptic/catalog/UO_{doc}_EN.pdf#page={page}'
        if page <= 32:
            c = p.component
            assert p.category == 'beamsplitter' and c.width_mm == c.height_mm == c.length_mm > 0
            assert bool(c.center_wavelength_nm) != bool(c.wavelength_range_nm)
        else:
            assert p.category == 'prism'


def test_printed_exceptions():
    assert not (ROOT / 'PBS1125-2000-2100.json').exists()
    assert spec('PBS0112--1053-1083').wavelength_range_nm == (1053, 1083)
    assert spec('PBS0025-780').attributes['Rs/Rp'] == '>200:1'
    assert spec('PBS1312-260-270').material == 'UVFS'
    assert spec('BSC0105-6').wavelength_range_nm == (650, 900)
    assert spec('NPB0125-420-700').attributes['T/R'] == '45:45±5%'
    assert spec('RAP1003').attributes['A_mm'] == 3.2
    assert spec('DVP0120').attributes['A_mm'] == 80
    assert spec('WED1125-6').attributes['wedge_angle'] == '12°25′'

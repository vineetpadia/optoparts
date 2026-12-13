import json

import pytest

from optoparts import focusing, mcp_server, optics, store
from optoparts.focusing import select_focusing_lens


def _part(path):
    return json.loads((store.PARTS_DIR / path).read_text())


@pytest.fixture
def catalog(monkeypatch):
    parts = [_part('eksma/111-0218E.json'), _part('thorlabs/AC254-100-A.json')]
    monkeypatch.setattr(store, 'load_all', lambda: parts)
    return parts


def test_rank_by_best_spot_and_retrace(catalog):
    report = select_focusing_lens(532, 5, 98.5)
    good, cheap = report['results']
    assert good['part_id'] == catalog[1]['id']
    assert good['working_distance_error_pct'] > cheap['working_distance_error_pct']
    assert good['lens_bom']['total'] > cheap['lens_bom']['total']
    assert good['spot_rms_radius_um'] < cheap['spot_rms_radius_um']
    assert good['working_distance_mm'] == pytest.approx(97.1764, abs=.001)
    assert good['clear_aperture_mm'] >= 5
    assert good['source'] == {'type': 'collimated', 'beam_diameter_mm': 5}
    trace = mcp_server.simulate_system(good['elements'], good['wavelength_nm'], good['source'])
    assert trace['surfaces'] == 3 and not trace['rays_vignetted']
    assert trace['image_distance_mm'] == good['working_distance_mm']
    assert trace['spot_rms_radius_um'] == good['spot_rms_radius_um']
    assert trace['airy_radius_um'] == good['airy_radius_um']
    assert trace['bom'] == good['lens_bom']
    assert select_focusing_lens(532, 5, 98.5, limit=1)['results'] == [good]
    json.dumps(report, allow_nan=False)


def test_tolerance_uses_best_focus_not_paraxial_or_efl(catalog):
    catalog.pop()
    lens, = select_focusing_lens(532, 20, 97.38, tolerance_pct=.01)['results']
    assert lens['working_distance_mm'] == pytest.approx(97.38058, abs=.001)
    assert lens['working_distance_error_pct'] < .01
    for target in (100, lens['ray_trace']['paraxial_image_distance_mm']):
        assert not select_focusing_lens(532, 20, target, tolerance_pct=.01)['results']
    # Actual dispersion shifts the singlet's focus; the doublet coating is out of band.
    catalog.append(_part('thorlabs/AC254-100-A.json'))
    infrared = select_focusing_lens(1064, 20, 100)
    assert infrared['ray_checked'] == 1
    assert infrared['results'][0]['working_distance_mm'] == pytest.approx(99.891, abs=.001)


def test_aperture_and_prescription_required(catalog):
    singlet, doublet = catalog
    catalog.extend([dict(singlet, category='catalog-lens', id='other:1'),
                    dict(doublet, category='asphere', id='other:2'), _part('eksma/112-0105E.json')])
    singlet['lens']['clear_aperture_mm'] = None
    doublet['lens']['clear_aperture_mm'] = 4.99
    assert select_focusing_lens(532, 5, 100)['ray_checked'] == 0
    doublet['lens']['clear_aperture_mm'] = 5
    assert select_focusing_lens(532, 5, 100)['ray_checked'] == 1
    doublet['lens']['surfaces'][1]['material'] = 'UNKNOWN'
    assert select_focusing_lens(532, 5, 100)['ray_checked'] == 0
    doublet['lens']['surfaces'] = []
    assert select_focusing_lens(532, 5, 100)['ray_checked'] == 0


def test_clipped_real_rays_rejected_even_if_input_fits(catalog):
    # Synthetic positive meniscus: a concave front expands the beam inside the lens.
    part = catalog[0]
    catalog[:] = [part]
    part['lens'].update(lens_type='positive-meniscus', clear_aperture_mm=10)
    front, back = part['lens']['surfaces']
    front['radius_mm'], back['radius_mm'] = -100, -34
    source = {'type': 'collimated', 'beam_diameter_mm': 10}
    trace = optics.simulate([{'part': part}], 532, source, focus='best')
    assert trace['rays_vignetted'] > 0 and not trace.get('error')
    report = select_focusing_lens(532, 10, trace['image_distance_mm'])
    assert report['ray_checked'] == 1
    assert not report['results']


def test_focus_stuck_at_search_boundary_is_not_verified(catalog):
    part = _part('newport/KBX043.json')
    catalog[:] = [part]
    source = {'type': 'collimated', 'beam_diameter_mm': 20}
    trace = optics.simulate([{'part': part}], 589, source, focus='best')
    assert trace['rays_vignetted'] == 0
    assert trace['image_distance_mm'] == pytest.approx(trace['paraxial_image_distance_mm'] - 5)
    report = select_focusing_lens(589, 20, trace['image_distance_mm'])
    assert report['ray_checked'] == 1
    assert not report['results']


def test_budget_uses_bom_tiers_and_currency(catalog):
    catalog[0]['offer']['tiers'] = [{'min_quantity': 1, 'unit_price': 15}]
    result, = select_focusing_lens(532, 5, 100, budget=15, currency='usd')['results']
    assert result['lens_bom']['budget_status'] == 'within_budget'
    assert result['lens_bom']['total'] == 15
    assert not select_focusing_lens(532, 5, 100, budget=14.99)['results']
    assert not select_focusing_lens(532, 5, 100, budget=1000, currency='EUR')['results']
    catalog[0]['offer'] = None
    assert not select_focusing_lens(532, 5, 100, budget=15)['results']


def test_shortlist_is_bounded_and_uses_dispersive_back_focus(catalog, monkeypatch):
    # All have nominal f ~100 mm. Only the last one has the closest back focus.
    singlet, doublet = catalog
    catalog[:] = [dict(singlet, id=f'other:{i}') for i in range(200)] + [doublet]
    monkeypatch.setattr(focusing, '_MAX_TRACES', 1)
    report = select_focusing_lens(532, 5, 97.2)
    assert report['ray_checked'] == 1
    assert report['results'][0]['part_id'] == doublet['id']


@pytest.mark.parametrize('field, value', [
    ('wavelength_nm', 0), ('wavelength_nm', float('nan')), ('input_diameter_mm', -1),
    ('input_diameter_mm', float('inf')), ('working_distance_mm', False), ('working_distance_mm', -1),
    ('working_distance_mm', float('nan')), ('tolerance_pct', 0), ('tolerance_pct', 100),
    ('tolerance_pct', float('inf')), ('budget', -1), ('budget', float('nan')), ('currency', 'US'),
    ('limit', 0), ('limit', 21), ('limit', True), ('limit', 2.5),
])
def test_invalid_inputs(field, value):
    args = dict(wavelength_nm=532, input_diameter_mm=5, working_distance_mm=100)
    with pytest.raises(ValueError, match=field):
        select_focusing_lens(**{**args, field: value})

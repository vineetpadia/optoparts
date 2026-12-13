import json

import pytest

from optoparts import mcp_server, optics, relay, store
from optoparts.relay import design_relay


def _part(path):
    return json.loads((store.PARTS_DIR / path).read_text())


@pytest.fixture
def catalog(monkeypatch):
    parts = [_part('thorlabs/AC254-050-A.json'), _part('thorlabs/AC254-100-A.json')]
    monkeypatch.setattr(store, 'load_all', lambda: parts)
    return parts


def test_thick_lens_planes_and_inversion(catalog):
    report = design_relay(532, 2, .05)
    design, = report['results']
    assert [e['part_id'] for e in design['elements']] == [p['id'] for p in catalog]
    assert [e['flipped'] for e in design['elements']] == [True, False]
    assert design['source'] == {'type': 'point', 'na': .05, 'distance_mm': design['object_distance_mm']}
    assert design['efl_mm'] == pytest.approx([50.12517, 100.08516], abs=1e-5)
    assert design['magnification'] == pytest.approx(-1.996705, abs=1e-6)
    assert design['ray_magnification'] == pytest.approx(design['magnification'])
    assert design['magnification_error_pct'] == pytest.approx(.16477, abs=1e-5)

    # Independently locate all four focal points using near-axis real rays.
    def focus(part, flipped):
        trace = optics.simulate([{'part': part, 'flipped': flipped}], 532,
                                {'type': 'collimated', 'beam_diameter_mm': 1})
        return trace['paraxial_image_distance_mm']

    first, second = catalog
    assert design['object_distance_mm'] == pytest.approx(focus(first, False))
    assert design['image_distance_mm'] == pytest.approx(focus(second, False))
    assert design['air_gap_mm'] == pytest.approx(focus(first, True) + focus(second, True))
    assert design['air_gap_mm'] != pytest.approx(sum(design['efl_mm']))
    front, back = design['principal_planes_mm']
    f1, f2 = design['efl_mm']
    assert front['front_z_mm'] - f1 == pytest.approx(design['object_z_mm'])
    assert front['back_z_mm'] + f1 == pytest.approx(design['fourier_z_mm'])
    assert back['front_z_mm'] - f2 == pytest.approx(design['fourier_z_mm'])
    assert back['back_z_mm'] + f2 == pytest.approx(design['image_z_mm'])
    assert design['fourier_z_mm'] == pytest.approx(11.5 + focus(first, True))
    assert design['total_length_mm'] == pytest.approx(design['image_z_mm'] - design['object_z_mm'])
    assert design['total_length_mm'] == pytest.approx(307.3984, abs=.001)
    json.dumps(report, allow_nan=False)


def test_replay_and_export_fixed_image_plane(catalog):
    design, = design_relay(532, .5, .03)['results']
    assert design['magnification'] == pytest.approx(-.5, rel=.002)
    args = {k: design[k] for k in ('elements', 'source', 'wavelength_nm', 'image_distance_mm')}
    trace = mcp_server.simulate_system(**args)
    assert trace['surfaces'] == 6 and not trace['rays_vignetted']
    assert trace['spot_rms_radius_um'] == design['spot_rms_radius_um']
    assert trace['image_distance_mm'] == design['image_distance_mm']
    assert trace['paraxial_image_distance_mm'] == pytest.approx(design['image_distance_mm'])
    assert trace['bom'] == design['lens_bom']
    text = mcp_server.export_system(**args, format='zmx')['content']
    assert 'SURF 7' in text and 'flipped' in text
    script = mcp_server.export_system(**args, format='optiland')['content']
    compile(script, 'optiland_model.py', 'exec')


def test_constraints_use_actual_dispersion_and_full_length(catalog):
    # Neither ratio is nominal. Only the 532 nm design is within 0.18%.
    assert design_relay(532, 2, .05, tolerance_pct=.18)['results']
    assert not design_relay(587.6, 2, .05, tolerance_pct=.18)['results']
    assert not design_relay(532, 2, .05, max_length_mm=307)['results']
    assert design_relay(532, 2, .05, max_length_mm=308)['results']
    assert not design_relay(701, 2, .05)['eligible_lenses']
    catalog[1]['coating']['bands'] = [{'min_nm': 532, 'max_nm': 532}]
    assert not design_relay(533, 2, .05)['results']
    catalog[1]['lens']['clear_aperture_mm'] = 5
    assert not design_relay(532, 2, .05)['ray_checked']


def test_bad_or_missing_catalog_data_not_inferred(catalog):
    first, second = catalog
    catalog.extend([dict(first, id='other:A', category='catalog-lens'), _part('eksma/112-0105E.json')])
    first['lens']['clear_aperture_mm'] = None
    second['lens']['surfaces'][1]['material'] = 'UNKNOWN'
    assert design_relay(532, 1, .05)['eligible_lenses'] == 0
    first['lens']['clear_aperture_mm'] = 25
    first['checks']['prescription']['passed'] = False
    second['lens']['surfaces'] = []
    assert design_relay(532, 1, .05)['eligible_lenses'] == 0


def test_rejects_real_clipping_after_paraxial_screen(catalog):
    catalog[:] = [_part('eksma/111-0218E.json')]
    design, = design_relay(532, 1, .1)['results']
    trace = mcp_server.simulate_system(design['elements'], 532, dict(design['source'], na=.1144),
                                       image_distance_mm=design['image_distance_mm'])
    assert trace['rays_vignetted'] > 0
    report = design_relay(532, 1, .1144)
    assert report['ray_checked'] == 1 and not report['results']


def test_duplicate_lens_budget_tiers_and_missing_prices(catalog):
    catalog.pop()
    part, = catalog
    part['offer']['tiers'] = [{'min_quantity': 2, 'unit_price': 35.60}]
    result, = design_relay(532, 1, .05, budget=71.20, currency='usd')['results']
    assert result['magnification'] == -1
    assert result['object_distance_mm'] == result['image_distance_mm']
    assert result['lens_bom']['budget_status'] == 'within_budget'
    line, = result['lens_bom']['lines']
    assert line['quantity'] == 2 and line['line_total'] == 71.20
    assert not design_relay(532, 1, .05, budget=71.19)['ray_checked']
    assert not design_relay(532, 1, .05, budget=200, currency='EUR')['results']
    part['offer'] = None
    assert not design_relay(532, 1, .05, budget=200)['results']
    assert design_relay(532, 1, .05)['results'][0]['lens_bom']['total'] is None


def test_bounded_ranked_shortlist(catalog, monkeypatch):
    best, other = design_relay(532, 1, .05)['results']
    assert best['spot_rms_radius_um'] < other['spot_rms_radius_um']
    assert design_relay(532, 1, .05, limit=1)['results'] == [best]
    monkeypatch.setattr(relay, '_MAX_TRACES', 2)
    catalog.extend(dict(catalog[0], id=f'other:{i}') for i in range(25))
    assert design_relay(532, 1, .05)['ray_checked'] == 2


@pytest.mark.parametrize('field, value', [
    ('wavelength_nm', 0), ('wavelength_nm', float('nan')), ('magnification', -2), ('magnification', 0),
    ('input_na', 0), ('input_na', 1), ('input_na', True), ('max_length_mm', -1),
    ('max_length_mm', float('inf')), ('tolerance_pct', 0), ('tolerance_pct', 100),
    ('budget', -1), ('budget', float('nan')), ('currency', 'US'), ('limit', 0), ('limit', True), ('limit', 21),
])
def test_invalid_inputs(field, value):
    args = dict(wavelength_nm=532, magnification=2, input_na=.05)
    with pytest.raises(ValueError, match=field):
        design_relay(**{**args, field: value})

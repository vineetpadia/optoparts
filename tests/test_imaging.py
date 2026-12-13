import json

import pytest

from optoparts import store
from optoparts.imaging import select_imaging_lens


def lens(pid, **attrs):
    return {'id': pid, 'category': 'imaging-lens', 'title': pid,
            'component': {'subtype': 'telecentric', 'attributes': attrs}}


@pytest.fixture
def catalog(monkeypatch):
    parts = []
    monkeypatch.setattr(store, 'load_all', lambda: parts)
    return parts


def test_actual_field_and_sampling_on_both_axes(catalog):
    catalog.extend([lens('fits', magnification=.4, resolution_um=100),
                    lens('cuts-off', magnification=.5), lens('undersampled', magnification=.3)])
    report = select_imaging_lens(8, 6, 1600, 1000, 18, feature_um=45, min_pixels=3)
    assert report['pixel_pitch_x_um'] == 5
    assert report['pixel_pitch_y_um'] == 6
    assert report['max_magnification_x'] == pytest.approx(8 / 18)
    assert report['min_magnification_x'] == pytest.approx(.4)
    match, = report['results']
    assert match['part_id'] == 'fits'
    assert (match['fov_width_mm'], match['fov_height_mm']) == (20, 15)
    assert (match['object_um_per_pixel_x'], match['object_um_per_pixel_y']) == (12.5, 15)
    assert match['pixels_per_feature'] == 3
    assert 'resolution_um' not in match
    assert 'Geometric sampling only' in ' '.join(report['limits'])
    # The horizontal axis alone would still pass; the vertical one does not.
    impossible = select_imaging_lens(8, 6, 1600, 1000, 20, 44, min_pixels=3)
    assert impossible['min_magnification_x'] > impossible['max_magnification_x']
    assert impossible['total'] == 0 and impossible['results'] == []


def test_sensor_diagonal_unknowns_and_ranking(catalog):
    catalog.extend([lens('unknown', magnification=.5, sensor_format='1"', field_of_view_mm=25),
                    lens('too-small', magnification_x=.5, max_sensor_size_mm=9.99),
                    lens('wide', magnification_x=.2, max_sensor_size_mm=11),
                    lens('known', magnification=.4, max_sensor_size_mm=10),
                    lens('outside-field', magnification=.4, field_of_view_mm=15)])
    report = select_imaging_lens(8, 6, 1600, 1200, 16)
    assert report['sensor_diagonal_mm'] == 10
    assert report['min_magnification_x'] is None
    assert [r['part_id'] for r in report['results']] == ['known', 'wide', 'unknown']
    good, _, unknown = report['results']
    assert good['sensor_coverage'] == 'within_catalog_limit'
    assert good['max_sensor_size_mm'] == 10
    assert unknown['sensor_coverage'] == 'unknown'
    assert unknown['max_sensor_size_mm'] is None
    assert unknown['catalog_field_of_view_mm'] == 25
    assert unknown['pixels_per_feature'] is None
    catalog.reverse()
    limited = select_imaging_lens(8, 6, 1600, 1200, 16, limit=1)
    assert limited['total'] == 3 and limited['results'] == [good]


def test_price_only_breaks_ties_in_one_currency(catalog):
    catalog.extend([lens('a', magnification=.5),
                    dict(lens('b', magnification=.5), offer=dict(unit_price=200, currency='USD')),
                    dict(lens('c', magnification=.5), offer=dict(unit_price=100, currency='USD'))])
    args = (8, 6, 1600, 1200, 16)
    assert [r['part_id'] for r in select_imaging_lens(*args)['results']] == ['c', 'b', 'a']
    catalog[2]['offer']['currency'] = 'EUR'
    assert [r['part_id'] for r in select_imaging_lens(*args)['results']] == ['b', 'c', 'a']


def test_only_unambiguous_fixed_imaging_magnifications(catalog):
    catalog.extend([dict(lens('objective', magnification=.5), category='objective'),
                    lens('0.5X by name only'), lens('closest', closest_magnification=.5),
                    lens('range', magnification_min=.2, magnification_max=.5),
                    lens('variable', magnification=.4, magnification_min=.2, magnification_max=.5),
                    lens('conflict', magnification=.4, magnification_x=.5),
                    lens('bad-size', magnification=.4, max_sensor_size_mm=float('nan'))])
    for bad in (0, -1, True, '0.5x', float('nan'), float('inf')):
        catalog.append(lens('invalid', magnification=bad))
    assert not select_imaging_lens(8, 6, 1600, 1200, 8)['results']


def test_mount_filter_keeps_flange_specificity(catalog):
    for mount in ('C-Mount (17.5mm Flange)', 'C', 'CS-Mount', None):
        catalog.append(lens(str(mount), magnification_x=.5, mount=mount))
    args = (8, 6, 1600, 1200, 16)
    assert [r['mount'] for r in select_imaging_lens(*args, mount=' c-MOUNT ')['results']] == [
        'C', 'C-Mount (17.5mm Flange)']
    assert select_imaging_lens(*args, mount='C-Mount (17.5mm Flange)')['total'] == 1
    assert select_imaging_lens(*args, mount='C-Mount (20mm Flange)')['total'] == 0


def test_real_catalog_smoke():
    # Width and sampling constraints intersect at exactly 0.5X.
    args = (8, 6, 1600, 1200, 16, 20)
    report = select_imaging_lens(*args)
    assert len(report['results']) == 5
    for r in report['results']:
        assert r['magnification_x'] == .5
        assert r['max_sensor_size_mm'] >= 10
        assert r['pixels_per_feature'] == 2
        assert r['url']
    mounted = select_imaging_lens(*args, mount='C-Mount', limit=20)
    by_id = {r['part_id']: r for r in mounted['results']}
    assert by_id['computar:TEC-M05110MP']['spec_only']
    assert by_id['edmund:62-932']['sensor_coverage'] == 'unknown'
    assert by_id['edmund:54-798']['working_distance_mm'] is None
    assert by_id['edmund:54-798']['working_distance_min_mm'] == 117
    assert by_id['edmund:54-798']['working_distance_max_mm'] == 142
    json.dumps([report, mounted], allow_nan=False)


@pytest.mark.parametrize('name, value', [
    ('sensor_width_mm', 0), ('sensor_width_mm', True), ('sensor_height_mm', float('nan')),
    ('pixels_x', 1.2), ('pixels_x', 10**400), ('pixels_y', 0), ('pixels_y', False),
    ('field_width_mm', -1), ('field_width_mm', float('inf')), ('feature_um', '20'),
    ('feature_um', 0), ('feature_um', float('nan')), ('min_pixels', -1), ('min_pixels', True),
    ('mount', '  '), ('mount', 5), ('limit', 0), ('limit', 21), ('limit', 2.5), ('limit', True),
])
def test_invalid_inputs(name, value):
    args = dict(sensor_width_mm=8, sensor_height_mm=6, pixels_x=1600, pixels_y=1200, field_width_mm=16)
    with pytest.raises(ValueError, match=name):
        select_imaging_lens(**{**args, name: value})

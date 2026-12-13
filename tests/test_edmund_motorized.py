import pytest

from optoparts.importers import edmund_motorized as motor


def test_split_encoder_rows_exclude_accessories():
    text = '''Zaber™ Long Travel Motorized Stages www.edmundoptics.com/2918
150mm Stage Dust Cover Kit #22-230 $243.00 300.0 50 (unidirectional) 0.0003 to 280 - - #22-226 $3,785.00
300mm Stage Dust Cover Kit #22-231 $243.00 300.0 65 (unidirectional) 0.0003 to 280 #15-290 $3,535.00 - -'''
    a, b = motor.rows(text)
    assert a[:2] == ('22-226', 3785)
    assert a[-1]['encoder'] is True
    assert b[0] == '15-290'
    assert b[-1]['encoder'] is False
    assert b[-1]['travel_mm'] == 300


def test_travel_units():
    text = '''Zaber™ XY www.edmundoptics.com/4520
280.5 x 381.9 4.9 5.08, Centered Load 130 in X 100 in Y 0.00000065 to 750 #70-660 $10,760.00
Zaber™ Vacuum www.edmundoptic.com/4648
Goniometer 72.7 x 116.3 ±7 3 High vacuum (10-6 Torr) #74-721 $6,390.00'''
    xy, angle = motor.rows(text)
    assert xy[-1] == {'axes': 2, 'travel_x_mm': 130, 'travel_y_mm': 100}
    assert angle[-1]['travel_plus_minus_deg'] == 7
    assert 'travel_mm' not in angle[-1]


def test_existing_record_skipped(monkeypatch, tmp_path):
    path = tmp_path / '15-291.json'
    monkeypatch.setattr(motor.store, '_path', lambda part: path)
    text = '''Zaber™ Rotary www.edmundoptics.com/3305
60 #15-291 $2,685.00 #25-043 $3,010.00'''
    _, build = next(motor.items('\f' * 244 + text, '2025-12-04'))
    part = build()
    assert part.component.subtype == 'motorized-stage'
    assert part.component.attributes['travel_deg'] == 360
    path.touch()
    with pytest.raises(motor.base.Skip, match='existing record'):
        build()

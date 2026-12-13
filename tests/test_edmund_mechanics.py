from datetime import datetime, timezone

import pytest

from optoparts import store
from optoparts.importers import edmund_mechanics as mech


def test_posts():
    rows = list(mech.rows(249, '25.4 1.0 #72-781 #72-791 #72-761 #72-771 $5.75'))
    assert [r[-1].attributes['stud'] for r in rows] == ['8-32', '1/4-20', 'M4', 'M6']
    assert rows[0][-1].length_mm == 25.4


def test_mount():
    a, b = mech.rows(250, '25/25.4 Sq. 24.5 x 24.5 25.9 x 25.9 22.9 x 22.9 1.0 #58-857 $104.00 #58-860 $114.00')
    assert a[-1].clear_aperture_mm == 22.9
    assert b[-1].attributes['adjustment_screws'] == 3
    assert b[0] == '58-860'


def test_stage():
    row, = mech.rows(238, '25 x 25 0.26" / 6.5mm Metric 3.0 (1) M4 x 0.7, (8) M2 x 0.4 4 #22-942 $550.00')
    assert row[-1].attributes['travel_mm'] == 6.5
    assert row[-1].attributes['load_capacity_kg'] == 4


def test_missing_columns_and_conflict(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'PARTS_DIR', tmp_path)
    row, = mech.rows(267, '20mm Extension * – – * – – #53-231 $44.00 $39.30')
    date = datetime(2025, 12, 4, tzinfo=timezone.utc)
    part = mech.build_part(267, date, row)
    assert part.component.attributes['thread'] == 'T-Mount'
    assert part.offer.tiers[0].min_quantity == 5
    assert part.offer.tiers[0].unit_price == 39.30
    assert part.id == 'edmund:53-231'
    store.save(part.model_copy(update={'title': 'other'}))
    with pytest.raises(mech.base.Skip):
        mech.build_part(267, date, row)


def test_sm_tubes():
    rows = list(mech.rows(270, 'SM Lens Tubes www.edmundoptics.com/3813'))
    assert len(rows) == 16
    assert rows[-1][0] == '35-782'
    assert rows[-1][-1].diameter_mm == 16

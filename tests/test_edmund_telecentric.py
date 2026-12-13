import pytest

from optoparts.importers import edmund_telecentric as tele


def test_variants_exclude_accessories():
    text = ('Working Distance (±3mm): 120mm Standard Stock No. / Price #63-074 $1,295.00 '
            'SWIR Stock No./Price #26-629 $1,335.00 In-Line Stock No. / Price #88-344* $2,250.00 '
            'SWIR Stock No. / Price #26-630 $2,315.00 Mounting Clamp Stock No./Price #63-440 $440.00')
    rows = list(tele.rows(162, text))
    assert [r[2]['variant'] for r in rows] == ['Standard', 'SWIR', 'In-Line', 'In-Line SWIR']
    assert rows[-1][1] == 2315
    assert rows[-1][2]['working_distance_tolerance_mm'] == 3


def test_gold_columns():
    text = ('Working Distance (mm): 170 -220 170-220 Stock No. #17-205 #17-204 '
            'Price $6,910.00 $6,910.00 Mounting Clamp/Price Included')
    left, right = tele.rows(158, text)
    assert left[2]['magnification_x'] == .06
    assert right[2]['magnification_x'] == .08
    assert right[2]['working_distance_max_mm'] == 220


@pytest.mark.skipif(not tele.PDF.exists(), reason='offline catalog not cached')
def test_catalog(monkeypatch, tmp_path):
    cat = tele.open_catalog(tele.PDF)
    path = tmp_path / 'existing.json'
    monkeypatch.setattr(tele.store, '_path', lambda part: path)
    jobs = dict(tele.items(cat))
    assert len(jobs) == 122
    parts = {key: make() for key, make in jobs.items()}
    assert len({p.family for p in parts.values()}) == 6
    assert all(p.offer.retrieved_at == p.sources[0].retrieved_at == cat.date for p in parts.values())
    assert parts['edmund:34-028'].component.attributes['mount'].startswith('M42')
    assert parts['edmund:21-069'].offer.unit_price == 3495
    assert parts['edmund:33-115'].component.attributes['working_distance_mm'] == 300
    path.write_text(parts['edmund:33-115'].model_dump_json())
    assert jobs['edmund:33-115']() == parts['edmund:33-115']
    with pytest.raises(tele.base.Skip):
        jobs['edmund:21-069']()

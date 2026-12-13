from optoparts import store
from optoparts.importers.edmund_specialty import rows


def test_grating_ranges():
    light, omega = rows(217, '''24.00 x 14.90 0.95 1398.6 800 ±20 S and P 34 #16-860 $695.00
    25.00 x 25.00 1200 26.7 190 - 400 #73-805 $1,125.00''')
    assert light[-1].wavelength_range_nm == (780, 820)
    assert omega[-1].attributes['blaze_angle_deg'] == 26.7
    assert omega[-1].wavelength_range_nm == (190, 400)


def test_connector_price_groups():
    line = '<400 6.35 Dia. x 23.37 L Stainless Steel 0.22 #88-189* #88-173* $252.00 #88-188* #88-172* $195.00'
    parts = list(rows(225, line))
    assert [p[1] for p in parts] == ['252.00', '252.00', '195.00', '195.00']
    assert parts[3][-1].attributes['connector'] == 'SMA'
    assert not list(rows(225, line.split('$195')[0]))


def test_side_by_side_objectives_and_search(monkeypatch):
    line = '20X 8.33 0.90 0.80 0.40 #33-438 $199.00 10X 17.19 2.00 6.40 0.25 #33-470 $210.00'
    records = [dict(id=sku, title=family, category=cat, component=spec.model_dump(),
                    sources=[dict(kind='catalog-pdf')], offer=dict(unit_price=float(price), currency='USD',
                    retrieved_at='2026-01-01T00:00:00+00:00', url='test'))
               for sku, price, _, family, cat, _, spec in rows(320, line)]
    monkeypatch.setattr(store, 'load_all', lambda: records)
    hits = store.search(subtype='microscope', efl_mm=17, efl_tolerance_pct=60, sort='efl')['results']
    assert [r['id'] for r in hits] == ['33-470', '33-438']
    assert hits[0]['catalog_price']
    assert store.search(subtype='post')['total'] == 0

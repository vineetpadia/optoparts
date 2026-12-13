from optoparts import store
from optoparts.importers.standa_catalog import PDF, new_parts, parts, rows


def test_breadboard_ordering_grid():
    results = list(rows(11, 'Honeycomb Breadboards 1HB\n600×900   1HB06-09-04  1HB06-09-12  2SR-32'))
    assert [r[0] for r in results] == ['1HB06-09-04', '1HB06-09-12']
    assert results[1][2] == dict(width_mm=600, length_mm=900, thickness_mm=120, attributes={})


def test_stage_columns_not_photo_order():
    text = ('8MT173-20\nSpecifications 8MT173-10 8MT173-20\n'
            'Travel range, mm 10 20\n8SMC4-USB 8MT173 8MT173-XX 8MT173-10-BAD')
    assert {sku: spec['attributes']['travel_range_mm'] for sku, _, spec in rows(173, text)} == {
        '8MT173-10': 10, '8MT173-20': 20}
    assert all(not spec['attributes'] for _, _, spec in rows(173, text.replace('10 20', '20')))
    assert not list(rows(259, text))
    assert not list(rows(205, '8MTL1301-170-LEn1-XXX'))


def test_slash_options_only_for_irises():
    irises = list(rows(283, '10IBS19.8-12-1-AR/N/H  19.8 12 1 5 11'))
    assert [r[0] for r in irises] == ['10IBS19.8-12-1-AR', '10IBS19.8-12-1-N', '10IBS19.8-12-1-H']
    assert irises[0][2]['diameter_mm'] == 19.8
    assert irises[0][2]['attributes'] == {'min_aperture_mm': 1, 'max_aperture_mm': 12}
    assert [r[0] for r in rows(224, '8CMA06-13/15 8CMA06')] == ['8CMA06-13/15']
    assert [r[0] for r in rows(58, '3AH6-1/4-20 M6 1/4-20')] == ['3AH6-1/4-20']


def test_page_source_and_existing_ids(tmp_path, monkeypatch):
    vendor = tmp_path / 'standa'
    vendor.mkdir()
    pdf = vendor / PDF
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/test.pdf')
    pdf.with_suffix('.pdf.txt').write_text('\f' * 47 + '3PH-50 50 24 12 M6 0.05 3PHB-33')
    records = list(parts(tmp_path))
    assert records[0].component.diameter_mm == 24
    assert records[0].sources[0].url == 'https://example.org/test.pdf#page=48'
    assert records[0].checks['pdf_page'] == 48 and records[0].offer is None
    monkeypatch.setattr(store, 'PARTS_DIR', tmp_path)
    old = vendor / '3ph-50.json'
    old.write_text('{"id":"standa:3ph-50"}')
    assert [part.id for part in new_parts(records * 2)] == ['standa:3PHB-33']
    assert old.read_text() == '{"id":"standa:3ph-50"}'

from collections import Counter

from optoparts import store
from optoparts.importers.optosigma_catalog import holders


def test_lens_holder_interfaces(tmp_path):
    root = tmp_path / 'optosigma'
    root.mkdir()
    pdf = root / 'Lens-Holders.pdf'
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/Lens-Holders.pdf')
    parts = [p for p in holders(pdf) if p.checks['pdf_page'] in (2, 3, 4, 5)]
    assert Counter(p.checks['pdf_page'] for p in parts) == {2: 6, 3: 14, 4: 22, 5: 10}
    for p in parts:
        page = p.checks['pdf_page']
        saved = type(p).model_validate_json(store._path(p).read_text())
        assert saved.sources[0].url.endswith(f'Lens-Holders.pdf#page={page}')
        a = p.component.attributes
        assert a == saved.component.attributes
        assert a['optical_axis_height_mm'] > 0
        assert 'retaining_ring_id' not in a
        if page in (2, 5):
            assert a['post_thread_depth_mm'] == 5
            assert a['post_thread_gender'] == 'female'
        else:
            assert 'post_thread_depth_mm' not in a
        if page == 4:
            assert 'post_thread_gender' not in a
    attrs = {p.part_number: p.component.attributes for p in parts}
    assert attrs['LHG-25.4']['post_thread'] == 'M4'
    assert attrs['LHG-30']['post_thread'] == 'M6 x 1'
    assert attrs['LHCM-12.7']['post_thread'] == 'M4 x 0.7'
    assert attrs['LHCM-12.7']['optical_axis_height_mm'] == 20
    assert attrs['LHCM-20']['post_thread'] == 'M6 x 1'
    assert attrs['LHF-25S']['post_thread'] == 'M6 x 1 & 1/4-20'
    assert attrs['LHF-25S']['optical_axis_height_mm'] == 25
    assert attrs['LHF-25S']['inch_face_axis_height_mm'] == 25.4
    assert 'inch_face_axis_height_mm' not in attrs['LHF-20S']
    assert attrs['LHF-25S']['retaining_ring_thread'] == 'M25.85 x 0.75'
    assert attrs['LHF-25']['retaining_ring_thread'] == 'M26.25 x 0.75'
    assert attrs['LHF-80A']['retaining_ring_thread'] == 'M81.1 x 1'

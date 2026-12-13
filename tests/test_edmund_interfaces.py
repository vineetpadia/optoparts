"""Reviewed Main Catalog interfaces; no vendor PDFs or network required."""
from datetime import datetime, timezone
from pathlib import Path
from runpy import run_path

import pytest

from optoparts import store
from optoparts.importers import edmund_mechanics as mech, edmund_mounts as mounts
from optoparts.schema import Part


DATE = datetime(2025, 12, 4, tzinfo=timezone.utc)


def stored(stock):
    return Part.model_validate_json((store.PARTS_DIR / 'edmund' / f'{stock}.json').read_text())


def test_studs_not_unoriented_female_post_ends(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'PARTS_DIR', tmp_path)
    rows = mech.rows(249, '25.4 1.0 #72-781 #72-791 #72-761 #72-771 $5.75')
    for row, stud in zip(rows, ('8-32', '1/4-20', 'M4 x 0.7', 'M6 x 1'), strict=True):
        part = mech.build_part(249, DATE, row)
        ends = 'M4 x 0.7 & M6 x 1' if stud.startswith('M') else '8-32 & 1/4-20'
        assert part.component.attributes == dict(stud=stud, stud_gender='male', stud_preinstalled=True,
                                                 end_threads=ends, end_threads_gender='female')
        assert part.component.diameter_mm == 12.7
        assert 'page 249' in part.sources[0].note
        assert 'female' in part.sources[0].note


def test_holder_accepted_post_size_and_base_not_thumbscrew_or_body():
    for i in range(12):
        part = stored(f'58-{970 + i}')
        attrs = part.component.attributes
        assert part.component.diameter_mm == 25.4
        assert attrs['post_diameter_mm'] == 12.7
        assert attrs['bore_floor_thickness_mm'] == 6.35
        assert attrs['locking_screw_axis_from_top_mm'] == 12.7
        assert attrs['locking_screw_included'] is True
        assert 'insertion_depth_mm' not in attrs
        assert attrs['base_thread'] == ('M6 x 1' if i < 6 else '1/4-20')
        assert attrs['base_thread_gender'] == 'female'
        assert attrs['post_hole_depth_mm'] == pytest.approx(part.component.length_mm - 6.35)
        assert 'page 249' in part.sources[0].note
        assert 'internal' in part.sources[0].note


def test_pedestal_and_extender_have_two_tapped_holes():
    for stock, top, bottom in [('15-839', 'M4 x 0.7', 'M6 x 1'), ('15-845', '8-32', '1/4-20'),
                               ('15-851', 'M4 x 0.7', 'M4 x 0.7'), ('15-855', '8-32', '8-32')]:
        part = stored(stock)
        assert part.component.attributes == dict(top_thread=top, bottom_thread=bottom,
                                                 top_thread_gender='female', bottom_thread_gender='female')
        assert 'page 248' in part.sources[0].note


def test_mount_pitches_are_specific_to_post_holes():
    for stock, _, code, _, _, spec in mounts.rows():
        updates, note = mech.interface_evidence(260, code, spec)
        part = stored(stock)
        attrs = part.component.attributes
        assert attrs == {**spec.attributes, **updates}
        assert attrs['post_thread_gender'] == 'female'
        assert part.sources[0].note == note and 'page 260' in note
    compact = stored('13-787').component
    assert compact.attributes['post_thread'] == 'M4 x 0.7'
    assert compact.attributes['post_axis_from_face_mm'] == 6
    assert compact.attributes['centerline_height_mm'] == 25.4
    assert 'post_axis_from_face_mm' not in stored('17-716').component.attributes
    assert stored('17-716').component.attributes['post_thread'] == 'M4 x 0.7 & 8-32'
    assert stored('64-561').component.attributes['post_thread'] == '1/4-20 & M6 x 1'
    assert stored('64-561').component.attributes['centerline_height_mm'] == 21.5
    # Page 250 lists compatible posts but does not identify a tapped mount hole.
    assert 'post_thread' not in stored('58-850').component.attributes


def test_existing_record_patch_is_narrow_and_repeatable(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / 'scripts/enrich_edmund_mounts.py'
    enrich = run_path(str(script))['enrich']
    monkeypatch.setattr(store, 'PARTS_DIR', tmp_path)
    row = next(row for row in mounts.rows() if row[0] == '13-787')
    record = mounts.build_part(DATE, row).model_dump(mode='json')
    # Simulate a pre-enrichment record; a new import already supplies this evidence.
    record['component']['attributes'] = dict(row[-1].attributes)
    record['sources'][0]['note'] = 'Edmund Optics 2026 Main Catalog, page 260'
    record['offer']['unit_price'] = 123.45
    record['checks']['custom'] = True
    attrs = record['component']['attributes']
    args = (record, 260, row[0], row[2], row[-1])
    assert enrich(*args)
    assert not enrich(*args)
    assert record['offer']['unit_price'] == 123.45 and record['checks']['custom']
    assert attrs['barrel_thread'] == 'SM1'
    assert attrs['post_thread'] == 'M4 x 0.7'
    record['component']['thickness_mm'] = 10
    with pytest.raises(ValueError, match='Conflicting thickness'):
        enrich(*args)
    record['component']['thickness_mm'] = 12
    attrs['post_thread_gender'] = 'male'
    with pytest.raises(ValueError, match='Conflicting post_thread_gender'):
        enrich(*args)

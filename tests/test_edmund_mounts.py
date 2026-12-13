from datetime import datetime, timezone

import pytest

from optoparts.importers import edmund_mounts as mounts


DATE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_mount_tables(tmp_path, monkeypatch):
    monkeypatch.setattr(mounts.store, '_path', lambda part: tmp_path / part.part_number)
    rows = list(mounts.rows())
    parts = {row[0]: mounts.build_part(DATE, row) for row in rows}
    assert len(parts) == len(rows) == 40
    assert parts['13-591'].offer.unit_price == 21
    assert parts['13-590'].component.attributes['post_thread'] == 'M4 x 0.7'
    assert parts['13-590'].component.attributes['post_thread_gender'] == 'female'
    assert parts['17-716'].component.attributes['barrel_thread'] == 'SM2'
    assert parts['17-715'].component.attributes['required_circular_mount'] == 'T-Mount'
    assert parts['64-551'].component.clear_aperture_mm == 4
    assert parts['64-562'].component.attributes['optic_thickness_max_mm'] == 13
    assert parts['64-570'].offer.unit_price == 65.50
    assert all('page 260' in p.sources[0].note for p in parts.values())


def test_existing_mount_conflict(tmp_path, monkeypatch):
    path = tmp_path / 'part.json'
    monkeypatch.setattr(mounts.store, '_path', lambda part: path)
    row = next(mounts.rows())
    part = mounts.build_part(DATE, row)
    path.write_text(part.model_dump_json())
    assert mounts.build_part(DATE, row) == part
    with pytest.raises(mounts.base.Skip):
        mounts.build_part(DATE, (row[0], 999, *row[2:]))

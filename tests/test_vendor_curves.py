import json
from pathlib import Path
import runpy

import pytest
from optoparts import store

ROOT = Path(__file__).resolve().parents[1]


def test_reference_curves():
    curves = list((ROOT / 'data/vendor_spectra/midopt').glob('*.json'))
    assert len(curves) == 168
    total = 0
    for path in curves:
        r = json.loads(path.read_text())
        part = json.loads((ROOT / 'data/parts/midopt' / path.name).read_text())
        assert r['part_id'] == part['id']
        assert r['source']['url'].startswith('https://midopt.com/')
        assert r['kind'] == 'vendor_reference_curve'
        samples = r['samples']
        assert all(a[0] < b[0] for a,b in zip(samples, samples[1:]))
        if any(not 0 <= t <= 100 for x,t in samples):
            assert len(r['warnings']) > 1
        total += len(samples)
    assert total == 106481
    assert store.spectrum('midopt:TB550/660/850')['kind'] == 'vendor_reference_curve'


def test_duplicate_samples_and_outliers():
    samples = runpy.run_path(str(ROOT / 'scripts/midopt_curves.py'))['samples']
    assert samples('[[500,101],[400,-0.1],[500,101]]') == [(400,-0.1),(500,101)]
    with pytest.raises(ValueError):
        samples('[[500,1],[500,2]]')


def test_semrock_specs():
    rows = runpy.run_path(str(ROOT / 'scripts/semrock_essential.py'))['rows']
    _, attrs, band, width = rows(6, '340 nm 331.5 – 348.5 nm — 354 – 900 nm 16.6 nm 20 nm FBP01-340/17-12.5')
    assert band == (331.5, 348.5) and width == 20 and attrs['gmbw_nm'] == 16.6
    assert attrs['blocking_1_min_nm'] == 354 and 'blocking_od_abs_gt' not in attrs
    _, attrs, _, _ = rows(4, '390 nm 381 – 399 nm 300 – 366 nm 415 – 492 nm 492 – 900 nm 407 nm 18 nm 23.2 nm FFB01-390/18-25')
    assert attrs['blocking_od_avg_gt'] == 5 and attrs['blocking_3_min_nm'] == 492
    assert attrs['blocking_od_abs_gt'] == 3.5 and attrs['blocking_od_abs_lines_nm'] == '407'
    _, attrs, _, _ = rows(8, '355 nm 332 – 378 nm 384 – 900 nm — 405, 445, 488, 532, 633 nm 46 nm 50 nm FBP01-355/46-12.5')
    assert attrs['blocking_od_abs_gt'] == 5 and attrs['blocking_od_abs_lines_nm'].endswith('633')
    _, attrs, band, width = rows(9, '632.8 nm 632.8 nm 647.1 nm 350.0 – 615.1 nm BSP01-633R-25')
    assert band == (350, 615.1) and width is None and attrs['nominal_laser_nm'] == 632.8

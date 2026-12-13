from collections import Counter

import pytest

from optoparts.importers._os_filters import parts


@pytest.fixture(scope='module')
def rows(tmp_path_factory):
    root = tmp_path_factory.mktemp('catalog') / 'optosigma'
    root.mkdir()
    (root / 'Filters.pdf').touch()
    (root / 'Filters.pdf.url').write_text('https://example.org/Filters.pdf')
    return list(parts(root))


def test_tables(rows):
    assert len({p.id.casefold() for p in rows}) == len(rows) == 482
    assert Counter(p.checks['pdf_page'] for p in rows) == {
        8: 33, 10: 70, 17: 5, 18: 1, 19: 8, 20: 24, 22: 17, 23: 6, 24: 3, 25: 9,
        27: 3, 28: 2, 29: 3, 31: 6, 33: 3, 34: 1, 35: 3, 36: 4, 37: 18, 38: 21,
        39: 21, 40: 7, 42: 50, 44: 24, 47: 59, 48: 24, 49: 51, 50: 4, 52: 2,
    }
    for p in rows:
        assert p.offer is None and p.vendor == 'optosigma'
        assert p.sources[0].url.endswith(f"Filters.pdf#page={p.checks['pdf_page']}")


def test_interference(rows):
    s = {p.part_number: p.component for p in rows}
    assert s['VPFHT-12.5C-3638'].center_wavelength_nm == 364
    assert s['VPFHT-25C-10471'].bandwidth_nm == 5.65
    assert s['YIF-BP460-480S'].wavelength_range_nm == (465, 476)
    assert s['YIF-BA420IFS'].bandwidth_nm is None
    assert s['VPF-25C-03-20-33710'].center_wavelength_nm == 337.1
    assert s['VPF-25C-01-30-10640'].center_wavelength_nm == 1064
    assert s['VPF-25C-10-30-15500'].attributes['thickness_mm'] == '<8.5'
    assert s['VPF-50S-12-65-70000'].attributes['center_tolerance_nm'] == 2
    assert s['VPF-50S-12-65-71000'].attributes['center_tolerance_nm'] == 3
    assert 'VPF-25C-01-40-64710' not in s


def test_glass_and_other_tables(rows):
    s = {p.part_number: p.component for p in rows}
    assert s['MAN-52-13'].attributes['average_transmission_%'] == 12.5
    assert s['MANY-25-5'].clear_aperture_mm == 17
    assert s['ANDY-50S-05'].width_mm == 50
    assert s['MDFPC-52-40/0.2D'].attributes['minor_angle_deg'] == .2
    assert s['SCF-50S-54O'].cut_wavelength_nm == 540
    assert s['ITF-50S-100RM'].cut_wavelength_nm == 985
    assert s['ITF-50S-83RT'].center_wavelength_nm == 790
    assert s['UTVAF-50S-33U'].center_wavelength_nm == 317
    assert s['GRF-50S-530G'].center_wavelength_nm == 526
    assert s['LA-50S-20'].thickness_mm is None
    assert s['CLDM-25.4S3.3'].diameter_mm is None and 'CLDM-25.4C3.3' not in s
    assert s['SHPF-25C-492'].cut_wavelength_nm == 483
    assert s['LOPF-25C-405'].wavelength_range_nm == (421.5, 900)
    assert s['RSF-25C-514RU'].attributes['laser_wavelength_nm'] == 514.5
    assert s['NF-25C05-47-633'].attributes['OD'] == '>4'

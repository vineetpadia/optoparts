from collections import Counter

import pytest

from optoparts.importers._os_mirrors import parts


@pytest.fixture
def mirrors(tmp_path):
    root = tmp_path / 'optosigma'
    root.mkdir()
    (root / 'Mirrors.pdf').touch()
    (root / 'Mirrors.pdf.url').write_text('https://example.org/Mirrors.pdf\n')
    records = list(parts(root))
    assert len(records) == len({p.id for p in records}) == 306
    return {p.part_number: p for p in records}


def test_mirror_pages(mirrors):
    assert Counter(p.checks['pdf_page'] for p in mirrors.values()) == {
        6: 7, 7: 6, 9: 15, 10: 15, 11: 21, 12: 21, 25: 104, 26: 84,
        27: 3, 28: 14, 29: 8, 30: 4, 32: 4,
    }
    for p in mirrors.values():
        assert p.category == 'catalog-mirror' and p.offer is None
        assert p.sources[0].url == f'https://example.org/Mirrors.pdf#page={p.checks["pdf_page"]}'


def test_laser_mirrors(mirrors):
    concave = mirrors['GCM-30C07-100-800'].component
    assert concave.wavelength_range_nm == (700, 900)
    assert concave.attributes['radius_of_curvature_mm'] == 100
    assert concave.attributes['edge_thickness_mm'] == 7
    assert mirrors['GMMUHP-49-532'].component.thickness_mm == 8.5
    assert mirrors['HTFM-50.8C11-1064'].component.thickness_mm == 11
    mounted = mirrors['HTFM-25.4C08-266-MHG-HS'].component
    assert mounted.attributes['holder'] == 'MHG-HS25'
    assert mounted.attributes['reflectance_%'] == '>99.2'
    assert 'HTFM-50C11-355-MHG-HS' not in mirrors


def test_metal_mirrors(mirrors):
    assert 'TFAN-12.7S03-4' not in mirrors
    assert 'TFA-25C05-10' not in mirrors
    assert mirrors['TFAQ-25S06-20'].component.material == 'Synthetic fused silica'
    rect = mirrors['TFAQN-3040R08-20'].component
    assert (rect.width_mm, rect.height_mm, rect.thickness_mm) == (30, 40, 8)
    assert rect.material == 'Hard glass'
    assert mirrors['S-TFA-20S05-4'].component.attributes['surface_flatness'] == 'λ/4'
    assert mirrors['TFAEFL-250S06-P'].component.wavelength_range_nm == (400, 700)
    assert mirrors['TFG-50S08-10'].component.material == 'Hard glass'
    assert mirrors['TCEA-76C-13.5/120-SH18'].component.attributes['first_focal_length_mm'] == 13.5
    assert mirrors['TCPA-152C-17-SH30'].component.efl_mm == 17

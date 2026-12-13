from collections import Counter
from hashlib import sha256

import pytest

from optoparts import store
from optoparts.importers import optosigma_catalog as catalog


@pytest.fixture
def scans(tmp_path, monkeypatch):
    root = tmp_path / 'optosigma'
    root.mkdir()
    monkeypatch.setattr(store, 'PARTS_DIR', tmp_path / 'parts')
    for name, (rows, _) in catalog.TABLES.items():
        pdf = root / f'{name}.pdf'
        pdf.touch()
        pdf.with_suffix('.pdf.url').write_text(f'https://example.org/{name}.pdf')
        monkeypatch.setitem(catalog.TABLES, name, (rows, sha256(b'').hexdigest()))
    return root


def test_tables(scans):
    rows = list(catalog.parts(scans))
    assert Counter(p.category for p in rows) == {
        'filter': 814, 'optomechanics': 433, 'prism': 142, 'beamsplitter': 204,
        'catalog-lens': 968, 'polarizer': 70, 'cylindrical-lens': 1112,
        'catalog-mirror': 306, 'asphere': 57, 'objective': 56, 'window': 3,
    }
    assert len({store._path(p).name.casefold() for p in rows}) == len(rows)
    assert len({p.id.casefold() for p in rows}) == len(rows)
    for p in rows:
        assert p.offer is None and p.sources[0].url.endswith(f"#page={p.checks['pdf_page']}")
    specs = {p.part_number: p.component for p in rows}
    assert specs['LHF-80A'].attributes['optic_diameter_mm'] == 80.4
    assert specs['RR-12.7-5'].diameter_mm == 13.55
    assert specs['AND-20S-13'].attributes['average_transmission_%'] == 12.5
    assert specs['MFNDU-52-0.1'].clear_aperture_mm == 47
    assert specs['RPSQ-25.4-4M'].material == 'Synthetic fused silica'
    assert specs['PBS-15-4416'].center_wavelength_nm == 441.6
    assert 'RPSQ-40-10H' not in specs and 'PBS-5-5320' not in specs


def test_case_collision_and_scan_change(scans):
    folder = store.PARTS_DIR / 'optosigma'
    folder.mkdir(parents=True)
    (folder / 'and-10c-001.json').touch()
    assert not any(p.part_number == 'AND-10C-001' for p in catalog.parts(scans))
    (scans / 'Filters.pdf').write_bytes(b'new edition')
    with pytest.raises(ValueError, match='changed scan'):
        list(catalog.parts(scans))

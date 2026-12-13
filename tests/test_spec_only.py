import pytest
from pydantic import ValidationError

from optoparts import store
from optoparts.importers._catalog import make, checked
from optoparts.importers.base import Skip
from optoparts.schema import Part


def test_spec_only_search(tmp_path, monkeypatch):
    pdf = tmp_path / 'example' / 'demo.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/demo.pdf')
    part = make(pdf, 2, 'A-1', 'detector', 'apd', 'Detector', wavelength_range_nm=(400, 900))
    raw = part.model_dump(mode='json')
    with pytest.raises(ValidationError):
        Part.model_validate({**raw, 'sources': []})
    monkeypatch.setattr(store, 'PARTS_DIR', tmp_path / 'parts')
    store.save(part)
    changed = part.model_copy(update={'title': 'conflict'})
    with pytest.raises(Skip):
        checked(changed)
    monkeypatch.setattr(store, 'load_all', lambda: [raw])
    hit, = store.search(vendor='EXAMPLE', wavelength_nm=532)['results']
    assert hit['spec_only'] and not hit['catalog_price']
    assert hit['price'] is hit['price_stale'] is hit['currency'] is None
    assert hit['url'].endswith('#page=2')
    assert not store.search(priced_only=True)['total']
    assert not store.search(max_price=100)['total']
    assert store.stats()['spec_only'] == 1
    assert store.stats()['oldest_price_snapshot'] is None

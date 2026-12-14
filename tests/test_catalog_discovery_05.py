"""Regression checks for the December catalog batch; no PDF downloads required."""
import json
from pathlib import Path

import pytest

from optoparts import engineering
from optoparts.schema import Part
from scripts import import_asahi, import_optometrics

ROOT = Path(__file__).resolve().parents[1] / 'data'


def part(name):
    return json.loads((ROOT / 'parts' / (name + '.json')).read_bytes())


@pytest.mark.parametrize('batch', ['05', '06'])
def test_source_manifest_and_pages(batch):
    report = json.loads((ROOT / f'reports/catalog-discovery-{batch}.json').read_bytes())
    pdfs = report['pdfs']
    assert len({f['sha256'] for f in pdfs}) == len(pdfs) == report['pdf_count']
    assert sum(f['pages'] for f in pdfs) == report['pages']
    documents = pdfs + report.get('previously_indexed', [])
    lookup = {f['source']: f for f in documents}
    assert len(lookup) == len(documents)
    cited = {url: set() for url in lookup}
    for vendor, count in report['imported'].items():
        ids = set()
        for path in (ROOT / 'parts' / vendor).glob('*.json'):
            p = Part.model_validate_json(path.read_bytes())
            # Future documents from the same vendor are outside this batch.
            document = lookup.get(p.sources[0].url.split('#')[0])
            if not document:
                continue
            # Batch 06 expands the same Daheng PDF on previously unused pages.
            pages = document.get('primary_pages')
            if batch == '05' and vendor == 'daheng':
                pages = [67, 68, 69, 71, 121, 123, 125, 127, 129, 131, 133, 135, 170, 173, 203, 262, 263, 281, 298]
            if pages is not None and p.checks['pdf_page'] not in pages:
                continue
            assert p.vendor == vendor and p.id == f'{vendor}:{p.part_number}'
            assert p.id.casefold() not in ids and p.offer is None
            ids.add(p.id.casefold())
            for source in p.sources:
                url, page = source.url.split('#page=')
                assert source.kind == 'catalog-pdf' and 1 <= int(page) <= lookup[url]['pages']
                cited[url].add(p.id)
        assert len(ids) == count
    assert all(len(cited[url]) == f['records_citing_pdf'] for url, f in lookup.items())


def test_asahi_tolerances_and_limits():
    sku, spec = next(import_asahi.rows('810nm 12nm 65％ XBPA810'))
    assert sku == 'XBPA810' and spec['attributes']['FWHM_tolerance_nm'] == 3
    f = part('asahi/XBPA700')['component']
    assert f['center_wavelength_nm'] == 700 and f['bandwidth_nm'] == 12
    assert f['attributes']['center_tolerance_nm'] == 3 and f['attributes']['FWHM_tolerance_nm'] == 2
    assert f['thickness_mm'] is None and f['attributes']['max_thickness_mm'] == 6
    with pytest.raises(ValueError):
        list(import_asahi.rows('254nm (±2nm) 9nm (±2nm) 60% XBPA255'))


def test_optometrics_columns_and_physical_meaning():
    first = part('optometrics/3-4650')
    assert first['component']['width_mm'] == 12.7
    assert part('optometrics/3-8650')['component']['thickness_mm'] == 6
    assert part('optometrics/3-2650')['component']['thickness_mm'] == 9.5
    assert engineering.normalize(first) == dict(grooves_per_mm=600, blaze_angle_deg=8.616667, blaze_wavelength_nm=500)
    holographic = part('optometrics/3-4021')
    assert holographic['component']['attributes']['dispersion_reference_nm'] == 250
    assert 'blaze_wavelength_nm' not in engineering.normalize(holographic)
    assert part('optometrics/3-6368')['component']['attributes']['grooves_per_mm'] == 31.6
    assert part('optometrics/5-3117')['component']['diameter_mm'] == 38
    assert not (ROOT / 'parts/optometrics/3-1731.json').exists()


def test_detached_degree_sign_preserves_column_order():
    row = '600 400 6 53’\no\n1.66 3-4640 3-8640 3-2640 3-3640 3-5640 3-6640 3-1640 3-7640'
    _, dims, cells, attrs = next(import_optometrics.grid(10, row))
    assert attrs['blaze_angle_deg'] == pytest.approx(6+53/60)
    assert cells.split()[-1] == '3-7640' and dims[-1] == (25, 50, 9.5)

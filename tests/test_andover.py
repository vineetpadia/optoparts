import runpy
from pathlib import Path

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
importer = runpy.run_path(str(ROOT / 'scripts/import_andover.py'))


def test_printed_part_numbers_only(tmp_path):
    def catalog(vendor, name, pages):
        folder = tmp_path / vendor
        folder.mkdir()
        pdf = folder / name
        pdf.touch()
        pdf.with_suffix('.pdf.url').write_text('https://example.org/' + name)
        pdf.with_suffix('.pdf.txt').write_text('\f'.join(pages.get(n, '') for n in range(1, max(pages)+1)))

    catalog('andover', 'Andover_Optical-Filters-Catalog_Rev4.pdf', {
        19: '334 10 90 200-1200nm 334HC10-25   640 10 90 200-1200nm 640HC10-25',
        21: 'Argon Laser 441.6 150 ± 15.0 ≥ 80 200-750nm 442HC150-12.5 442HC150-XX',
        22: '1/1 450.0–550.0 ± 0.05 40 30 1.45 001FC10-12.5',
        30: '0.10 79.4 010FN52-50S',
        40: '1000nm 100FL07-25',
        48: '4.50±0.18 4.50ILP-25 4.50ILP-XX',
    })
    catalog('z-optics', 'Filter-Catalogue-250525.pdf', {
        2: 'FIL0777-1R2-85-4 777.2±0.3 1.2±0.3 85 200-1000 4 12.7, 25.4',
        15: 'FIL1410-5 410 330-630 5 12.7, 25.4\nFIL1410-5 410 330-920 5 12.7, 25.4',
        20: 'FIL5-019/260-R2 63 190~2600 0.2 12.5, 25',
    })
    records = list(importer['parts'](tmp_path))
    specs = {p.part_number: p.component for p in records}
    assert len(records) == len(specs) == 8
    assert all(p.offer is None and p.sources[0].url.endswith(f'#page={p.checks["pdf_page"]}') for p in records)
    assert specs['334HC10-25'].attributes['min_transmission_%'] == 90
    assert specs['640HC10-25'].center_wavelength_nm == 640
    assert specs['442HC150-12.5'].center_wavelength_nm == 441.6
    assert specs['010FN52-50S'].width_mm == specs['010FN52-50S'].height_mm == 50
    assert specs['100FL07-25'].cut_wavelength_nm == 1000
    assert specs['4.50ILP-25'].cut_wavelength_nm == 4500
    assert specs['FIL0777-1R2-85-4'].bandwidth_nm == 1.2
    assert specs['FIL0777-1R2-85-4'].diameter_mm is None
    assert specs['FIL5-019/260-R2'].optical_density == 0.2


def test_stored_catalog_provenance():
    for vendor in ('andover', 'z-optics'):
        paths = list((ROOT / 'data/parts' / vendor).glob('*.json'))
        assert paths
        for path in paths:
            part = Part.model_validate_json(path.read_text())
            assert part.id == f'{vendor}:{part.part_number}'
            assert part.offer is None and part.component is not None
            source, = part.sources
            assert source.kind == 'catalog-pdf'
            assert source.url.endswith(f'.pdf#page={part.checks["pdf_page"]}')

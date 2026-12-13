import runpy
from pathlib import Path

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
importer = runpy.run_path(str(ROOT / 'scripts/import_laser_catalogs.py'))
opto_rows = importer['opto_rows']
sill_rows = importer['sill_rows']


def test_spherical_columns_and_signed_efl():
    text = '''FOCAL LENGTH SKU PRICE         FOCAL LENGTH SKU PRICE
    ø12,7 mm -100 mm 7511 18 €   -300 mm 7521 32 €
    -150 mm 7512 Request
    250 mm 9999 Request
    -200 mm
    9998 20 €'''
    assert {sku: spec for sku, _, _, spec in opto_rows(113, text)} == {
        '7511': {'efl_mm': -100}, '7521': {'efl_mm': -300}, '7512': {'efl_mm': -150}}
    assert not list(opto_rows(111, '-150 mm 7512 Request'))


def test_no_accessories_or_split_wavelengths():
    text = '''WAVELENGTH SKU PRICE
    515-532 + 343-355 nm 29287 3000 €
    1030-1064 + 515- 29286 2900 €
    532 nm
    RS232-MEX-V2 1,8 m 29317 28 €'''
    row, = opto_rows(151, text)
    assert row[0] == '29287' and row[3] == {'attributes': {'wavelengths_nm': '515-532 + 343-355'}}


def test_sill_uses_printed_codes_not_suffix_lookup():
    text = '''S6EXK0008-328 0.8 12.0 12.0 44.7 M30x1
    1030-1090 nm
    S6EXK0005-328 0.5 12.0 12.0 44.7 M30x1
    S6EXK0005-XXX 0.5 12.0 12.0 44.7 M30x1
    355 nm'''
    row, = sill_rows(7, text)
    assert row[0] == 'S6EXK0005-328'
    assert row[3]['wavelength_range_nm'] == (1030, 1090)
    assert row[3]['attributes']['thread'] == 'M30x1'


def test_catalog_provenance_and_conflicts(tmp_path):
    for filename, page, text in [
        (importer['OPTO'], 111, 'SKU PRICE\n20 mm 7014 19 €\n40 mm 7014 19 €'),
        (importer['SILL'], 9, '1064 nm\nS1ADX0220-328 20 25.0 13.2 13.3')]:
        pdf = tmp_path / filename
        pdf.parent.mkdir()
        pdf.touch()
        pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
        pdf.with_suffix('.pdf.txt').write_text('\f' * (page - 1) + text)
    record, = importer['parts'](tmp_path)
    assert record.id == 'sill-optics:S1ADX0220-328'
    assert record.component.thickness_mm == 13.2
    assert record.sources[0].url.endswith('#page=9')
    assert record.offer is None


def test_imported_parts_are_spec_only():
    for vendor in ('optogama', 'sill-optics'):
        files = list((ROOT / 'data/parts' / vendor).glob('*.json'))
        assert files
        for path in files:
            text = path.read_text()
            part = Part.model_validate_json(text)
            assert part.id == f'{vendor}:{path.stem}'
            assert part.offer is None and '€' not in text and 'Request' not in text
            assert part.sources[0].url.endswith(f"#page={part.checks['pdf_page']}")

import runpy
from pathlib import Path

importer = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_unice.py'))
rows = importer['rows']


def test_table_layouts():
    products = dict(rows('''UB4743FS 10.00 5. 00 8.81 9.21 2.20 1.50
UK1982L1K -30.00 -15.50 22.00 20.00 2.00 5.30 -31.32
UW01203RCF 12.70 3.00 UW01203SCF 12.70 3.00
PLCX-10.0-18.0-C-532 35.0 10.0 18.0
PR1-193-50-2037 193 50% 50.8 9.53'''))
    assert products['UB4743FS'][2]['diameter_mm'] == 5
    assert products['UK1982L1K'][2] == dict(efl_mm=-30, length_mm=22, height_mm=20, material='N-BK7')
    assert products['UW01203RCF'][2]['diameter_mm'] == 12.7
    assert products['UW01203SCF'][2]['width_mm'] == 12.7
    assert products['PLCX-10.0-18.0-C-532'][2]['efl_mm'] == 35
    assert products['PR1-193-50-2037'][2]['thickness_mm'] == 9.53


def test_reject_examples_misaligned_and_kit_rows():
    assert not list(rows('''Model No : UW00603RK - □
UW00603RK-B AR Coating 650-1050nm
UA1569K -25.00 12.70 -26.17 -25.81
UA1472K
20.00 9.00 10.00
PXLK-1 Included
UA4133K 25.4 150 77.20 3.1 2 147.95'''))


def test_catalog_selection_conflicts_and_page(tmp_path):
    root = tmp_path / 'unice'
    root.mkdir()
    b, legacy = importer['CATALOGS']
    row = 'UA1116K 10.00 6.00 5.15 8.35 2.50 1.50'
    for name, text in [(b.replace('*', 'English'), 'Intro\f' + row + '\nUB1157K 10 6 9.88'),
                       (legacy, row + '\nUB1157K 11 6 9.88'),
                       ('SILL.pdf.txt', 'UA1700K 30 6 15.45')]:
        path = root / name
        path.write_text(text)
        path.with_suffix('').touch()
        path.with_suffix('.url').write_text('https://example.org/' + path.stem)
    part, = importer['parts'](root)
    assert part.id == 'unice:UA1116K' and part.offer is None
    assert part.component.efl_mm == 10 and part.category == 'catalog-lens'
    assert '2019' in part.sources[0].url and part.sources[0].url.endswith('#page=2')
    assert part.checks['pdf_page'] == 2

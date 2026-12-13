import runpy
from pathlib import Path

importer = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_owis.py'))
rows = importer['rows']
parts = importer['parts']

TABLE = '''Bestellangaben/Ordering Information
Präzisions-Lineartische/precision linear stages
mit Schrittmotor/with step motor   Typ/type   Bestell-Nr./part no.    Typ/type   Bestell-Nr./part no.
70 mm Stellweg/travel   LTM 80-75-HSM  41.083.756D    LTM 80-75-MSM   41.083.756D.ESM
mit DC-Motor/with DC motor    Typ/type   Bestell-Nr./part no.
45 mm Stellweg/travel  LIMES 84N-45-HiDS-IMS   41.A89.04GJM
Zubehör/Accessories
LTM 80-100-HSM 41.083.106D
'''


def test_switch_columns_and_motor_headers():
    a, b, c = rows(TABLE)
    assert [a[0], b[0], c[0]] == ['41.083.756D', '41.083.756D.ESM', '41.A89.04GJM']
    assert b[2] == {'model': 'LTM 80-75-MSM', 'travel_range_mm': 70, 'motor': 'step motor'}
    assert c[2]['motor'] == 'DC motor'


def test_require_printed_pair_and_order_table():
    assert not list(rows(TABLE.partition('Ordering Information')[2]))
    text = '''Ordering Information
    Typ / Type Bestell-Nr./Part no.
    VT 14-5-X-FGS 31.014.0001
    VT 14-5-XY-FGS on request
    31.014.0002
    VT 30-12-FGS 31.030.1231.unknown
    '''
    assert [r[0] for r in rows(text)] == ['31.014.0001']


def test_source_and_duplicate_page(tmp_path):
    pdf = tmp_path / 'owis/OWIS_catalog_MotPos.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/test.pdf')
    pdf.with_suffix('.pdf.txt').write_text('Intro\f' + TABLE + '\f' + TABLE)
    a, b, c = parts(pdf.parent)
    assert a.id == 'owis:41.083.756D' and a.offer is None
    assert a.sources[0].url.endswith('#page=2')
    assert b.category == 'optomechanics' and b.component.subtype == 'linear-stage'
    assert c.component.attributes['operation'] == 'motorized'

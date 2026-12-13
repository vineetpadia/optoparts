import runpy
from pathlib import Path

importer = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_kohzu.py'))
rows = importer['rows']
parts = importer['parts']

TABLE = '''型式
XA04A-R102 YA04A-R102-NNR XA04A-R**
Model Number
勝手違い型式 実験用
※1 XA04A-R102-R YA04A-R102-RRN Experi-
Mirror Model Number
mental テーブル面 40mm×40mm Table Size
Accessories XA04A-R201'''


def test_explicit_mirror_numbers_only():
    result = list(rows(TABLE))
    assert [r[0] for r in result] == ['XA04A-R102', 'YA04A-R102-NNR', 'XA04A-R102-R', 'YA04A-R102-RRN']
    assert result[1][1] == 'xy-stage'
    assert result[2][2] == {'operation': 'motorized', 'mirror_configuration': True, 'table_size': '40mm×40mm'}
    assert not list(rows('型式 ① 型式の名称です。 ZM07A-S3K Model Number テーブル面 70mm×70mm Table Size'))


def test_mixed_sizes_and_absent_mirror():
    text = '型式 ZM05A-X1 ZM07A-X1 Model Number 勝手違い型式 － Mirror Model Number テーブル面 50mm×50mm 70mm×70mm Table Size'
    a, b = rows(text)
    assert a == ('ZM05A-X1', 'vertical-stage', {'operation': 'manual'})
    assert 'table_size' not in b[2]


def test_other_tables():
    assert list(rows('型式 ARIES LYNX Model Number Product Type Master controller'))[0][1] == 'motor-controller'
    text = 'Vibration Isolating Table / AS Series 型式 AS-1007 AS-1010 Model Number AS-1210'
    assert [r[0] for r in rows(text)] == ['AS-1007', 'AS-1010']


def test_spec_only_page_and_deduplication(tmp_path):
    pdf = tmp_path / 'kohzu/catalog.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    pdf.with_suffix('.pdf.txt').write_text('Intro\f' + TABLE + '\f' + TABLE)
    records = list(parts(pdf.parent))
    assert len(records) == 4
    assert records[0].id == 'kohzu:XA04A-R102'
    for part in records:
        assert part.offer is None and part.category == 'optomechanics'
        assert part.sources[0].url.endswith('#page=2') and part.checks['pdf_page'] == 2

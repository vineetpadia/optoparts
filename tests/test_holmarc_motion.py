import runpy
from pathlib import Path

from optoparts import store
from optoparts.schema import Part

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_holmarc_motion.py'))
rows = module['rows']


def test_mount_table_uses_printed_size_and_variants():
    line = 'TAPM-AK-38 TAPM-LS-38 TAPM-CS-38 TAPM-MU-38 25 mm or 1” M6'
    mounts = list(rows(62, line, ''))
    assert [m[0] for m in mounts] == line.split()[:4]
    assert mounts[-1][2]['attributes'] == {'drive': 'Micrometer', 'optic_size_mm': 25, 'mounting_hole': 'M6'}
    assert not list(rows(116, line, ''))


def test_stages():
    stages = list(rows(156, 'TS35-AK-02 TS35-Mu10-02 XY Axis', 'Travel: 6mm'))
    assert stages[1] == ('TS35-Mu10-02', 'translation-stage', {'attributes': {'axes': 'XY', 'travel_mm': 6}})
    pair = list(rows(207, 'RCMTS125-100-2 50 15 RCMTS125-100-F 90 70 100 310', ''))
    assert len(pair) == 2 and pair[0][2]['length_mm'] == 310
    assert not list(rows(187, 'LTTS125-150 50 10 LTTS125-150F 35 200mm 390mm', ''))


def test_provenance_conflicts_and_no_overwrite(tmp_path, monkeypatch):
    pdf = tmp_path / 'holmarc' / 'Research_Tools.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    pdf.with_suffix('.pdf.txt').write_text('\f' * 58 + 'BM-AK-T-25 12.5 mm or 0.5” M4\n'
        'BM-AK-T-25 BM-LS-T-25 25 mm or 1” M6\nnotBM-CS-25 25 mm or 1” M6')
    part, = module['parts'](pdf)
    assert part.id == 'holmarc:BM-LS-T-25'
    assert part.category == 'optomechanics' and part.offer is None
    assert part.sources[0].url.endswith('#page=59') and part.checks['pdf_page'] == 59
    monkeypatch.setattr(store, 'PARTS_DIR', tmp_path / 'parts')
    assert module['save_new']([part]) == 1
    path = store._path(part)
    assert Part.model_validate_json(path.read_text()) == part
    path.write_text('existing')
    assert module['save_new']([part]) == 0
    assert path.read_text() == 'existing'

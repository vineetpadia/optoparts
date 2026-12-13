"""Check the committed digitizations without the private PDF cache."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / 'data'


def test_digitized_catalog_records():
    for vendor, expected in [('chroma', 421), ('midopt', 4), ('semrock', 2)]:
        files = list((DATA / 'spectra' / vendor).glob('*.json'))
        assert len(files) == expected
        for path in files:
            rec = json.loads(path.read_text())
            part = json.loads((DATA / 'parts' / vendor / path.name).read_text())
            assert rec['vendor'] == vendor
            assert rec['part_id'] == part['id']
            assert rec['part_number'] == part['part_number']
            assert rec['kind'] == 'digitized_catalog_plot'
            assert rec['vendor_measurement'] is False and rec['warnings']
            assert rec['source']['pdf_page'] > 0 and rec['source']['pdf'].endswith('.pdf')
            assert len(bytes.fromhex(rec['source']['sha256'])) == 32
            assert rec['extraction']['method'] and rec['extraction']['match']
            axes = rec['extraction']['linear_axes']
            assert axes['x1'] < axes['x2'] and axes['nm1'] < axes['nm2']
            assert axes['y100'] < axes['y0']
            assert rec['columns'] == ['wavelength_nm', 'transmission_percent']
            pairs = rec['samples']
            assert len(pairs) > 100
            assert all(0 < x < 4000 and 0 <= t <= 100 for x, t in pairs)
            assert all(a[0] < b[0] for a, b in zip(pairs, pairs[1:]))
            if vendor == 'chroma':
                assert rec['source']['pdf_page'] == part['checks']['pdf_page'] <= 81


def test_sqlite_export(tmp_path):
    target = tmp_path / 'spectra.db'
    subprocess.run([sys.executable, '-S', 'scripts/extract_spectra.py', '--sqlite', target],
                   cwd=DATA.parent, check=True)
    db = sqlite3.connect(target)
    try:
        assert db.execute('SELECT count(*) FROM spectra').fetchone() == (427,)
        assert db.execute('SELECT count(*) FROM spectral_samples').fetchone() == (170090,)
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
        metadata, peak = db.execute('''SELECT metadata_json, max(transmission_percent)
            FROM spectra JOIN spectral_samples USING(part_id)
            WHERE part_id='chroma:ET548/10x' AND wavelength_nm BETWEEN 546 AND 550''').fetchone()
        assert peak > 90 and json.loads(metadata)['vendor_measurement'] is False
    finally:
        db.close()


def test_viewer_priority_and_identification(tmp_path):
    target = tmp_path / 'viewer.db'
    entries = []
    for pk, sku in [('1', 'ET548/10x'), ('2', 'ET525/70m-2p'), ('3', '27005'), ('cms-4', 'bad')]:
        entries.append(dict(Number=sku, id=pk, type='filters', url='https://example.org'))
        labels = [sku] if pk == '1' else ['condition A', 'condition B']
        spectra = [dict(label=label, data=[dict(x=548, y=100.01), dict(x=550, y=90)])
                   for label in labels]
        if sku == 'bad':
            spectra[0]['data'][0]['y'] = 9951
        item = dict(id=pk, label=sku, spectra=spectra)
        plot = dict(id=pk, plotType='filters', label=sku, items=[item],
                    plotYLabels={'plotYlabel1': 'T'})
        (tmp_path / (pk + '.json')).write_text(json.dumps(plot))
    (tmp_path / 'filters.json').write_text(json.dumps({'data': entries}))
    csv_file = tmp_path / '27005.csv'
    subprocess.run([sys.executable, '-S', 'scripts/extract_spectra.py', '--sqlite', target,
                    '--chroma-cache', tmp_path, '--csv-27005', csv_file], cwd=DATA.parent, check=True)
    assert len(csv_file.read_text().splitlines()) == 5
    db = sqlite3.connect(target)
    try:
        def record(sku):
            row = db.execute('SELECT metadata_json FROM spectra WHERE part_number=?', (sku,)).fetchone()
            return json.loads(row[0]) if row else None

        assert record('ET548/10x')['vendor_measurement'] is True
        assert 'not clipped' in record('ET548/10x')['warnings'][-1]
        assert record('ET525/70m-2p')['vendor_measurement'] is False
        assert record('27005') is None  # no fabricated parts
        assert db.execute('SELECT count(DISTINCT curve_id),count(*) FROM chroma_samples WHERE part_number=?',
                          ('27005',)).fetchone() == (2, 4)
        status, raw = db.execute('SELECT status,plot_json FROM chroma_filters WHERE viewer_id=?',
                                 ('cms-4',)).fetchone()
        assert status.startswith('Invalid') and '9951' in raw
        assert not db.execute("SELECT 1 FROM chroma_samples WHERE part_number='bad'").fetchall()
        assert db.execute('SELECT transmission_percent FROM spectral_samples WHERE part_id=? ORDER BY wavelength_nm',
                          ('chroma:ET548/10x',)).fetchall() == [(100.01,), (90,)]
    finally:
        db.close()


def test_reviewed_plot_landmarks():
    def transmission(file, nm):
        pairs = json.loads((DATA / 'spectra' / (file + '.json')).read_text())['samples']
        x, t = min(pairs, key=lambda point: abs(point[0] - nm))
        assert abs(x - nm) < 5
        return t

    assert transmission('semrock/NF03-532E-25', 532) < 1
    assert transmission('semrock/NF03-532E-25', 550) > 90
    assert transmission('semrock/VLP01-532-12.5', 520) < 1
    assert transmission('semrock/VLP01-532-12.5', 560) > 90
    for x in (550, 660, 850):
        assert transmission('midopt/TB550_660_850', x) > 70
    assert transmission('midopt/TB550_660_850', 740) < 1
    assert transmission('chroma/ET548_10x', 548) > 90
    assert transmission('chroma/ET548_10x', 560) < 1
    # Real out-of-band feature visible on the black trace, not an idealized fit.
    assert transmission('chroma/MV660_20', 1074) > 40
    assert transmission('chroma/MV660_20', 900) < 1

import csv
import gzip
import json
from pathlib import Path
import runpy
import sqlite3

import pytest
from optoparts import store

sl = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/searchlight.py'))


def test_design_matching():
    names = {'FF01-500/35', 'Di03-R405'}
    assert sl['match'](names, 'FF01-500/35-25') == 'FF01-500/35'
    assert sl['match'](names, 'FF01-500/35-12.5') == 'FF01-500/35'
    assert sl['match'](names, 'Di03-R405-t1-25x36') is None
    assert sl['match'](names, 'FF01-500/3-25') is None


def test_reject_bad_data():
    for bad in ([[300, 0], [300, 1]], [[300, 0], [310, 75]], [[340, 1], [310, 1]], [[100, float('nan')], [130, 1]]):
        with pytest.raises(ValueError):
            list(sl['samples']({'Name':'example', 'SeriesData':bad}))
    with pytest.raises(ValueError, match='Missing'):
        sl['validate']([{'Name':'example', 'Key':{'Id':7}}], [])


def test_offline_export_and_lookup(monkeypatch, tmp_path):
    cache = tmp_path/'.cache/catalogs/searchlight'
    parts = tmp_path/'data/parts/semrock'
    parts.mkdir(parents=True)
    monkeypatch.setattr(store, 'PARTS_DIR', parts.parent)
    cache.mkdir(parents=True)
    design = {'Name':'FF01-500/35','Key':{'Id':2,'Type':'filter'}}
    kit = {'Name':'set1','Key':{'Id':3,'Type':'filterset'},'Components':[dict(design,Role='exciter')]}
    def response(rows):
        return json.dumps({'Success':True,'Data':rows}).encode('utf-8-sig')
    (cache/'filters.json').write_bytes(response([design]))
    (cache/'filtersets.json').write_bytes(response([kit]))
    with pytest.raises(FileNotFoundError) as error:
        list(sl['batches'](cache))
    batch = error.value.args[0]
    batch.write_bytes(gzip.compress(response([dict(design, SeriesData=[[489,1e-7],[500,0.95],[520,0.12]])])))
    for size in ('25', '12.5'):
        sku = design['Name']+'-'+size
        (parts/(size+'.json')).write_text(json.dumps(dict(id='semrock:'+sku, part_number=sku)))
    sl['build'](cache, False, parts)
    sl['export'](cache)
    with sqlite3.connect(cache/'spectra.sqlite') as db:
        assert db.execute('SELECT count(*) FROM samples').fetchone() == (3,)
        assert db.execute('SELECT count(*) FROM matches').fetchone() == (2,)
        assert db.execute('SELECT role FROM members').fetchone() == ('exciter',)
    with gzip.open(cache/'curves.csv.gz','rt') as f:
        assert len(list(csv.DictReader(f))) == 3
    rec = store.spectrum('SEMROCK:FF01-500/35-25', 499, 501)
    assert rec['samples'] == [[500,95]] and rec['source']['design'] == design['Name']
    assert not store.spectrum('semrock:FF01-500/35-12.5', 490, 495)['samples']
    with pytest.raises(ValueError):
        store.spectrum('bad', 300, 200)

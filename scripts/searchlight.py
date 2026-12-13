"""Build a local Semrock SearchLight reference database. No requests unless --download."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import csv
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sqlite3
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.cache/catalogs/searchlight'
BASE = 'https://searchlight.idex-hs.com/services/site/'


def request(method, body):
    time.sleep(2)
    req = Request(BASE + method, data=json.dumps(body).encode(), headers={
        'User-Agent': 'optoparts/0.1 (optical parts index; +https://github.com/vineetpadia/optoparts)',
        'Content-Type': 'application/json', 'Accept-Encoding': 'gzip'})
    with urlopen(req, timeout=90) as response:
        raw = response.read()
        if response.headers.get('Content-Encoding') == 'gzip':
            raw = gzip.decompress(raw)
    return raw


def unpack(raw):
    result = json.loads(raw.decode('utf-8-sig'))
    if not result['Success'] or not isinstance(result['Data'], list):
        raise ValueError(str(result.get('Message'))[:200])
    return result['Data']


def catalog(cache, download):
    path = cache / 'filters.json'
    if download and not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        raw = request('GetComponentList', {'type':'filter'})
        unpack(raw)
        path.write_bytes(raw)
    rows = unpack(path.read_bytes())
    if not rows or len({x['Name'] for x in rows}) != len(rows):
        raise ValueError('Empty or duplicate filter index')
    return [{'Name': x['Name'], 'Key': x['Key']} for x in rows]


def validate(batch, records):
    wanted = {(row['Name'], row['Key']['Id']) for row in batch}
    for record in records:
        key = record['Name'], record['Key']['Id']
        if key not in wanted or record['Key']['Type'] != 'filter':
            raise ValueError(f'Unexpected record {key}')
        wanted.remove(key)
    if wanted:
        raise ValueError(f'Missing responses: {wanted}')


def batches(cache, download=False):
    items = catalog(cache, download)
    for i in range(0, len(items), 10):
        batch = items[i:i+10]
        tag = sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()[:16]
        path = cache / f'filters-{tag}.json.gz'
        if path.exists():
            raw = gzip.decompress(path.read_bytes())
        elif download:
            raw = request('GetSpectraForPlotting', {'components': batch})
            validate(batch, unpack(raw))
            tmp = path.with_suffix('.tmp')
            tmp.write_bytes(gzip.compress(raw, compresslevel=2))
            tmp.replace(path)
        else:
            raise FileNotFoundError(path)
        data = unpack(raw)
        validate(batch, data)
        yield path, data


def match(design_names, sku):
    # Only strip catalog diameter/footprint. Keep thickness and revision markers.
    if sku in design_names:
        return sku
    design = re.sub(r'-(?:25x36|25|12\.5)$', '', sku)
    return design if design in design_names else None


def samples(record):
    # SearchLight's %T axis multiplies the native 1T series by 100.
    points = record['SeriesData']
    if len(points) < 2:
        raise ValueError(f"No curve for {record['Name']}")
    previous = 0
    for x, y in points:
        if (not all(type(z) in (float, int) and math.isfinite(z) for z in (x, y))
                or x <= previous or not 0 <= y <= 1):
            raise ValueError(f"Invalid {record['Name']} sample {x}, {y} after {previous}")
        yield x, y * 100
        previous = x


def filtersets(cache, download):
    path = cache/'filtersets.json'
    if download and not path.exists():
        raw = request('GetComponentList', {'type': 'filterset'})
        unpack(raw)
        path.write_bytes(raw)
    return unpack(path.read_bytes())


def build(cache=CACHE, download=False, parts=ROOT/'data/parts/semrock'):
    dest = cache/'spectra.sqlite'
    temp = dest.with_suffix('.building')
    temp.unlink(missing_ok=True)
    count = total = 0
    with closing(sqlite3.connect(temp)) as db, db:
        db.executescript('''
            PRAGMA foreign_keys=ON;
            CREATE TABLE designs(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
                sample_count INTEGER NOT NULL, retrieved_at TEXT NOT NULL, batch_sha256 TEXT NOT NULL);
            CREATE TABLE samples(design_id INTEGER REFERENCES designs(id), wavelength_nm REAL NOT NULL,
                transmission_percent REAL NOT NULL, PRIMARY KEY(design_id,wavelength_nm)) WITHOUT ROWID;
            CREATE TABLE matches(part_id TEXT PRIMARY KEY COLLATE NOCASE, design_id INTEGER REFERENCES designs(id));
            CREATE TABLE filtersets(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
            CREATE TABLE members(set_id INTEGER REFERENCES filtersets(id), position INTEGER,
                design_id INTEGER REFERENCES designs(id), role TEXT NOT NULL, PRIMARY KEY(set_id,position));
            CREATE VIEW curves AS SELECT d.name AS design, s.wavelength_nm, s.transmission_percent
                FROM samples s JOIN designs d ON d.id=s.design_id;
        ''')
        for path, records in batches(cache, download):
            stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            digest = sha256(path.read_bytes()).hexdigest()
            for record in records:
                key = record['Key']['Id']
                n = len(record['SeriesData'])
                db.execute('INSERT INTO designs VALUES (?,?,?,?,?)', (key, record['Name'], n, stamp, digest))
                db.executemany('INSERT INTO samples VALUES (?,?,?)', ((key, x, y) for x,y in samples(record)))
                count += 1
                total += n
            print(count, 'designs,', total, 'samples', flush=True)
        designs = dict(db.execute('SELECT name,id FROM designs'))
        for kit in filtersets(cache, download):
            key = kit['Key']['Id']
            db.execute('INSERT INTO filtersets VALUES (?,?)', (key,kit['Name']))
            for i, component in enumerate(kit['Components']):
                design_id = designs[component['Name']]
                if design_id != component['Key']['Id'] or component['Key']['Type'] != 'filter':
                    raise ValueError(f'Inconsistent member of {kit["Name"]}')
                db.execute('INSERT INTO members VALUES (?,?,?,?)', (key,i,design_id,component['Role']))
        for path in sorted(parts.glob('*.json')):
            part = json.loads(path.read_text())
            design = match(designs, part['part_number'])
            if design:
                db.execute('INSERT INTO matches VALUES (?,?)', (part['id'], designs[design]))
        print('Linked SKUs, distinct designs:', db.execute('SELECT count(*),count(distinct design_id) FROM matches').fetchone())
    temp.replace(dest)


def export(cache):
    with closing(sqlite3.connect(f'file:{cache}/spectra.sqlite?mode=ro', uri=True)) as db:
        with (cache/'filtersets.csv').open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['filter_set','role','design','viewer_id'])
            writer.writerows(db.execute('SELECT f.name,m.role,d.name,d.id FROM members m '
                                        'JOIN filtersets f ON f.id=m.set_id JOIN designs d ON d.id=m.design_id '
                                        'ORDER BY f.name,m.position'))
        with gzip.open(cache/'curves.csv.gz', 'wt', newline='', compresslevel=2) as f:
            writer = csv.writer(f)
            writer.writerow(['design','wavelength_nm','transmission_percent'])
            writer.writerows(db.execute('SELECT * FROM curves'))
        with (cache/'matches.csv').open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['design','viewer_id','sample_count','part_id'])
            writer.writerows(db.execute('SELECT d.name,d.id,d.sample_count,m.part_id FROM designs d '
                                        'LEFT JOIN matches m ON d.id=m.design_id ORDER BY d.name,m.part_id'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true', help='Download missing viewer batches; abort on HTTP errors')
    parser.add_argument('--csv', action='store_true', help='Also export compressed CSV and SKU crosswalk')
    args = parser.parse_args()
    build(download=args.download)
    if args.csv:
        export(CACHE)

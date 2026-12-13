"""Offline digitization of reviewed catalog plots (PyMuPDF, Pillow, numpy).

With --sqlite OUT, build a new primary-spectra database instead (stdlib only).
Pass --chroma-cache DIR to import all Chroma viewer products and curves into
chroma_filters and chroma_samples. Local-part queries (spectra, spectral_samples)
prefer exact-match unambiguous viewer data over PDF artwork. Only --download
contacts Chroma. Use an empty cache for a new snapshot.
Example: python3 scripts/extract_spectra.py --sqlite optics.db --chroma-cache .cache/chroma-sv --download

Run from repository root. Only writes spectra, never changes parts. Coordinates
are top-left origin (PDF points for vector artwork, native pixels for images).
Unknown editions, axis templates and ambiguous traces are not extrapolated.
"""
import argparse
import csv
import datetime
import hashlib
import io
import json
import re
import sqlite3
import time
import urllib.request
from collections import Counter
from pathlib import Path

# SQLite indexing works with just the standard library.
try:
    import numpy as np
    import pymupdf
    from PIL import Image
except ImportError as exc:
    MISSING = str(exc)
else:
    MISSING = None

CATALOGS = {
    'chroma': ('chroma-catalog-en.pdf', '96494446fd706c103195efab12b84b897ba4cf0d6674fb6aa4d8a1bf90294f90'),
    'semrock': ('semrock-raman-optical-filter-catalog-issue-1.1.pdf', '2b6c80879ac46d8667b18e3441651ebbeb3b1c0a706635cedec2d21bed29fa25'),
    'midopt': ('MidWest-Optical-Product-Guide.pdf', '1cec128d8c335ddda9cef7df030cf29b7db55a80a713b7b70c7ee4d02d536743'),
}

# Hand-read first and last labelled ticks and last tick x (first x=60).
# Key: SHA256 prefix of the rotated tick label strip RGB rows 239:270.
# Several grids stop labelling BEFORE the right frame. Do not assume x=464.
X_AXIS = {
    "83ae3b97e6bd": (200, 1200, 464),
    "ce7b06843c68": (200, 1150, 444),
    "f9492efe24e3": (150, 1200, 464),
    "ae628b6880ee": (200, 1000, 464),
    "d40369daa5ab": (300, 500, 464),
    "bfc28cee6d48": (300, 600, 464),
    "2cb1b8ede406": (300, 1100, 459),
    "b0c18afa516c": (300, 450, 464),
    "aea147695316": (300, 550, 464),
    "829a694ebf2a": (350, 500, 464),
    "be643c29b420": (350, 550, 464),
    "e4ca80342b5c": (300, 1200, 464),
    "72bcebcdd25d": (300, 1050, 459),
    "1ad2a669b2f5": (400, 550, 464),
    "0f971857ad64": (350, 600, 464),
    "bb5f862f58cd": (400, 600, 464),
    "e6ae0ceae9ff": (300, 1050, 464),
    "342c7811fdd9": (400, 650, 464),
    "1e75bfe74c39": (450, 550, 464),
    "ea0155293887": (450, 600, 464),
    "5fc6f1f11076": (300, 1100, 464),
    "33fca2fe2433": (300, 700, 464),
    "84f09ffaceb6": (450, 650, 464),
    "a7fb16351222": (400, 800, 464),
    "ff476eee57b3": (450, 800, 464),
    "27ec45839f30": (500, 650, 464),
    "af43a21cde7e": (300, 1200, 464),
    "592e742f4ea9": (450, 700, 464),
    "925fb7720411": (300, 1100, 464),
    "189fc1217f48": (500, 600, 330),
    "db1bbbc98bd2": (500, 700, 464),
    "ee80c6bb027b": (550, 700, 464),
    "e509d3e87fea": (550, 650, 464),
    "b9fbe149b954": (500, 750, 464),
    "f2488bde852e": (550, 750, 464),
    "d068be846a20": (600, 800, 464),
    "93be86bd0dd7": (600, 750, 464),
    "0930912cc36f": (650, 900, 464),
    "296bdadb6274": (700, 950, 464),
    "f07daadd3262": (750, 900, 464),
    "ee2913f672c1": (700, 900, 464),
    "daefab4e2069": (1000, 1300, 464),
    "b9cb739fea5f": (800, 1100, 464),
    "68e11b968d2e": (900, 1400, 464),
    "8b2a80ff5660": (1000, 1500, 464),
    "04a41b9b2758": (1300, 1600, 464),
    "24021c69c5c2": (1300, 1700, 464),
    "4f46a6a665ac": (1400, 1800, 464),
    "d49e95b0af30": (1500, 2000, 464),
    "67c01aac850c": (1800, 2200, 464),
    "57eecc8bd959": (2000, 2500, 464),
    "f41e513a3892": (2500, 3000, 464),
    "3d602fc042a4": (250, 350, 464),
    "c8dd75618886": (400, 700, 464),
    "13abcdde7de9": (500, 800, 464),
    "a760d7a73df1": (400, 1100, 464),
    "e411e9a20511": (300, 1600, 464),
    "9284a499f51e": (300, 1600, 464),
    "f792a3272723": (400, 750, 464),
    "2d9e94d3af97": (450, 850, 464),
    "482541102b04": (500, 1000, 464),
    "fe42c1d28d2f": (200, 800, 464),
    "560858aa28be": (300, 800, 464),
    "2c3c45d2b680": (350, 800, 464),
    "d91337ab2c2b": (350, 700, 464),
    "a5eb206f0206": (300, 650, 464),
    "aba6e1b2705c": (400, 900, 464),
    "fe9dd0939e41": (550, 800, 464),
    "77e6c0f61ce9": (450, 1000, 464),
    "bfa954f1bd64": (350, 1000, 464),
    "8a08ff4c6ff5": (600, 900, 464),
    "25347d348ae8": (350, 1100, 464),
    "afa85ffaf1bb": (350, 1050, 453),
    "49fd40713cc2": (300, 750, 464),
    "09547f85138d": (350, 850, 464),
    "22845ae2fd63": (350, 750, 464),
    "721cc5887791": (350, 900, 464),
    "728371eb42d4": (350, 650, 464),
    "af6e5557196d": (450, 750, 464),
    "f87fdcb524fb": (450, 900, 464),
    "4011a4177d4b": (450, 950, 464),
    "af69d90a77fc": (400, 1050, 464),
    "d3b9f29749ce": (500, 1100, 464),
    "18b7cf4c2367": (550, 850, 464),
    "6ba543b26dfb": (1000, 1400, 464),
    "12722dfb8361": (1100, 1500, 464),
    "be1dacbaa163": (1250, 1650, 464),
    "d9b0c6a6bc15": (2000, 2400, 464),
}
Y_AXIS = {'09b9c501': 233, 'c1d35ab1': 228, '5da4cc3d': 227}


def digest(a):
    return hashlib.sha256(a.tobytes()).hexdigest()


def image_array(block):
    return np.asarray(Image.open(io.BytesIO(block['image'])).convert('RGB'))


def trace(mask, calibration):
    """Center of visible ink per column; skip separated strokes, never fill gaps."""
    left, right, low, high, top, bottom = calibration
    samples = []
    for x in np.flatnonzero(mask.any(axis=0)):
        rows = np.flatnonzero(mask[:, x])
        if len(rows) > 1 and np.diff(rows).max() > 2:
            continue
        y = (float(rows[0]) + rows[-1]) / 2
        nm = low + (float(x) - left) * (high - low) / (right - left)
        percent = 100 * (bottom - y) / (bottom - top)
        samples.append([round(nm, 2), round(float(percent), 2)])
    return samples


def chroma(doc, parts):
    for n in range(1, 82):  # individual cards only, not complete filter sets
        page = doc[n-1]
        words = page.get_text('words')
        for block in page.get_text('dict', flags=pymupdf.TEXT_PRESERVE_IMAGES)['blocks']:
            if (block.get('width'), block.get('height')) != (480, 270):
                continue
            _, y, r, _ = block['bbox']
            labels = [w[4] for w in words if abs(w[0]-r-8.5) < 1 and -9 < w[1]-y < 19]
            if not labels:
                continue
            sku = labels[0]
            if sku == 'AT350/50x' and any(w[4] == 'V2' and abs(w[0]-r-46.74) < 1
                                         and abs(w[1]-y-9.65) < 1 for w in words):
                sku += ' V2'
            if sku not in parts:
                continue
            part = parts[sku][0]
            if part['checks']['pdf_page'] != n:
                continue
            a = image_array(block)
            xaxis = X_AXIS.get(digest(a[239:])[:12])
            bottom = Y_AXIS.get(digest(a[:, :55])[:8])
            if not xaxis or not bottom:
                continue
            low, high, right = xaxis
            cal = [60, right, low, high, 15, bottom]
            # Saturated RGB curves or monochrome black. Exclude gray watermark,
            # grid and the bottom axis itself (dark gray or black).
            colorful = np.ptp(a, axis=2) > 55
            if colorful.sum() > 100:
                mask = colorful
                ink = 'chromatic'
            else:
                mask = a.max(axis=2) < 115
                ink = 'black'
            mask[:, :62] = mask[:, 465:] = False
            mask[:15] = mask[bottom:] = False
            points = trace(mask, cal)
            if len(points) < 200 or max(t for _, t in points) < 15:
                continue
            spec = part['component']
            center = spec.get('center_wavelength_nm')
            if center and spec['subtype'] == 'bandpass':
                peak = max(t for _, t in points)
                if not any(abs(x-center) < max(3, (spec.get('bandwidth_nm') or 0)/3)
                           and t > peak/2 for x, t in points):
                    continue
            yield sku, n, points, cal, {'method': 'raster column stroke midpoint', 'ink': ink,
                'image_bbox_pt': [round(v, 2) for v in block['bbox']],
                'match': 'Adjacent card heading and part catalog page'}, [
                'Axis overlap can bias apparent zero by about 0.5 percentage points. Steep transitions may be broadened.']


def semrock(doc, parts):
    # The HP catalog mostly shows unlabelled family examples, not part traces.
    # Raman p15 has TWO views of the same notch. Take the expanded view only:
    # the full-range graph loses the notch to horizontal quantization.
    sku = 'NF03-532E-25'
    page = doc[14]
    assert 'Typical measured data for NF03-532E' in page.get_text() and sku in page.get_text()
    paths = page.get_drawings()
    grid, curve = paths[181:183]
    assert len(curve['items']) == 447 and curve['type'] == 's'
    x1, y1, x2, y2 = grid['rect']
    cal = [round(x1, 3), round(x2, 3), 490, 580, round(y1, 3), round(y2, 3)]
    columns = {}
    for op, a, b in curve['items']:
        assert op == 'l'
        for x, y in (a, b):
            nm = round(490 + 90*(x-x1)/(x2-x1), 3)
            columns.setdefault(nm, []).append(100*(y2-y)/(y2-y1))
    points = [[x, round((min(v)+max(v))/2, 2)] for x, v in sorted(columns.items())]
    yield sku, 15, points, cal, {'method': 'PDF polyline vertices, midpoint for repeated x',
        'coordinates': 'PDF points', 'drawing_index': 182,
        'match': 'NF03-532E lower caption and unique size in adjacent table'}, []

    # Verona uses a filled stroke outline, not a polyline. Rasterize that path
    # alone so the overlaid laser marker and tinted passband cannot pollute it.
    sku = 'VLP01-532-12.5'
    page = doc[7]
    assert 'Verona 532 Low Ripple' in page.get_text() and sku in page.get_text()
    path = page.get_drawings()[222]
    assert len(path['items']) == 3094 and path['type'] == 'f'
    with pymupdf.open() as isolated:
        target = isolated.new_page(width=page.rect.width, height=page.rect.height)
        shape = target.new_shape()
        for op, *args in path['items']:
            if op == 'l':
                shape.draw_line(*args)
            elif op == 'c':
                shape.draw_bezier(*args)
            else:
                raise ValueError(op)
        shape.finish(color=None, fill=(0, 0, 0))
        shape.commit()
        pix = target.get_pixmap(matrix=pymupdf.Matrix(4, 4), colorspace=pymupdf.csGRAY,
                                clip=pymupdf.Rect(334, 314, 514, 447))
        mask = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width) < 128
    cal = [1, 716, 480, 600, 0, 528]
    mask[529:] = False
    mask[:, :1] = mask[:, 717:] = False
    yield sku, 8, trace(mask, cal), cal, {'method': 'isolated PDF fill outline rendered at 4 px/pt, column midpoint',
        'drawing_index': 222, 'clip_pt': [334, 314, 514, 447],
        'match': 'Verona 532 Low Ripple plot and unique 532 nm table entry'}, []


# Single-curve MidOpt panels, manually mapped to native images (some images
# span multiple panels). Each tuple specifies page, image index, crop left/right,
# y100/y0 and first/last x tick centers in PDF points and their wavelength.
MIDOPT = {
    # Reject panels with significant peak/nominal disagreement even when
    # the label matches, e.g. the left triple-band panel on p17.
    'TB550/660/850': (17, 5, 0, 389, 4, 228, 246, 356, 400, 1000),
    'BN940': (14, 2, 168, 314, 250, 333, 252, 370, 400, 1000),
    'AB555': (31, 1, 0, 391, 4, 227, 83, 195, 450, 1050),
    'AC900': (31, 6, 0, 389, 4, 228, 237, 355, 400, 1000),
}


def midopt(doc, parts):
    for sku, (n, index, l, r, top, bottom, start, end, low, high) in MIDOPT.items():
        page = doc[n-1]
        assert sku in page.get_text() and sku in parts
        images = [b for b in page.get_text('dict', flags=pymupdf.TEXT_PRESERVE_IMAGES)['blocks'] if b['type'] == 1]
        block = images[index]
        a = image_array(block).astype(int)
        x, _, x2, _ = block['bbox']
        scale = a.shape[1]/(x2-x)
        cal = [round((v-x)*scale, 2) for v in (start, end)] + [low, high, top, bottom]
        mask = a[:, :, 2] - a[:, :, 0] > 25
        mask[:top] = mask[bottom+1:] = False
        mask[:, :l] = mask[:, r:] = False
        yield sku, n, trace(mask, cal), cal, {'method': 'native raster blue stroke column midpoint',
            'image_index': index, 'match': 'single-trace panel heading', 'crop_x_px': [l, r]}, [
            'Coarse legacy guide artwork; tick labels are unevenly positioned. Wavelength errors may be tens of nm.']


VIEWER = 'https://www.chroma.com/spectra-viewer/'
API = 'https://www.chroma.com/api/sv/'


def viewer_request(path, endpoint, body, download):
    if not path.exists() and download:
        time.sleep(0.3)  # serial, paced and resumable; stop on HTTP errors
        request = urllib.request.Request(API + endpoint, data=body,
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
        json.loads(raw)
        tmp = path.with_suffix('.tmp')
        tmp.write_bytes(raw)
        tmp.replace(path)
    return path.read_bytes() if path.is_file() else None


def viewer_curves(entry, raw):
    """Read the same x and y values that the viewer's T export uses."""
    plot = json.loads(raw)
    sku = entry['Number']
    if not (entry['type'] == plot['plotType'] == 'filters' and plot['id'] == entry['id']
            and plot['label'] == sku and plot['plotYLabels']['plotYlabel1'] == 'T'
            and len(plot['items']) == 1):
        raise ValueError(f'Unexpected plot for {sku}')
    item = plot['items'][0]
    if item['label'] != sku or item['id'] != entry['id']:
        raise ValueError(f'Mismatched item for {sku}')
    for curve in item['spectra']:
        samples = [[point['x'], point['y']] for point in curve['data']]
        # Some measured curves exceed 100% slightly. Don't clip vendor values.
        if (not samples or not all(0 < x < 1e6 and 0 <= t <= 102 for x, t in samples)
                or any(a[0] >= b[0] for a, b in zip(samples, samples[1:]))):
            raise ValueError(f'Invalid points for {sku}')
        yield curve['label'], samples


def insert_curve(db, samples, viewer_id=None, series_index=None, label=None):
    key = db.execute('INSERT INTO curves(viewer_id,series_index,label) VALUES (?,?,?)',
                     (viewer_id, series_index, label)).lastrowid
    db.executemany('INSERT INTO curve_samples VALUES (?, ?, ?)', ((key, x, t) for x, t in samples))
    return key


def viewer_records(db, cache, download, export_csv):
    """Archive all viewer curves; yield primary local records only when unambiguous."""
    if download:
        cache.mkdir(parents=True, exist_ok=True)
    raw = viewer_request(cache / 'filters.json', 'data-providers/filters', b'', download)
    if not raw:
        raise FileNotFoundError(cache / 'filters.json')
    entries = json.loads(raw)['data']
    counts = Counter(item['Number'] for item in entries)
    parts = {}
    for path in Path('data/parts/chroma').glob('*.json'):
        part = json.loads(path.read_text())
        parts[part['part_number']] = part['id']
    for entry in entries:
        sku, pk = entry['Number'], entry['id']
        if not re.fullmatch(r'(?:cms-)?[0-9]+', pk):
            raise ValueError(f'Unexpected viewer ID {pk}')
        local_id = parts.get(sku) if counts[sku] == 1 else None
        db.execute('''INSERT INTO chroma_filters(viewer_id,part_number,local_part_id,product_json,status)
                      VALUES (?,?,?,?,?)''', (pk, sku, local_id, json.dumps(entry), 'missing'))
        path = cache / (pk + '.json')
        body = json.dumps({'id': pk, 'type': 'filters'}, separators=(',', ':')).encode()
        raw = viewer_request(path, 'plot/spectrum', body, download)
        if not raw:
            continue
        timestamp = datetime.datetime.fromtimestamp(path.stat().st_mtime, datetime.timezone.utc)
        source = dict(url=VIEWER, endpoint=API+'plot/spectrum', product_url=entry['url'],
                      viewer_id=pk, sha256=hashlib.sha256(raw).hexdigest(),
                      cache_timestamp_utc=timestamp.isoformat())
        try:
            curves = list(viewer_curves(entry, raw))
        except ValueError as exc:
            # Quarantine rather than guessing a scale or discarding vendor data.
            db.execute('''UPDATE chroma_filters SET status=?,plot_json=?,source_json=? WHERE viewer_id=?''',
                       (str(exc), raw.decode(), json.dumps(source), pk))
            continue
        if any(t > 100 for _, pairs in curves for _, t in pairs):
            source['warning'] = 'Includes transmission above 100%; retained as published.'
        plot = json.loads(raw)
        for series in plot['items'][0]['spectra']:
            del series['data']  # stored once, in curve_samples
        db.execute('''UPDATE chroma_filters SET plot_json=?,source_json=?,status=? WHERE viewer_id=?''',
                   (json.dumps(plot), json.dumps(source), 'ok' if curves else 'empty', pk))
        ids = [insert_curve(db, points, pk, i, label) for i, (label, points) in enumerate(curves)]
        if sku == '27005' and export_csv:
            # The example is not a local part. Keep all beam conditions distinct.
            with export_csv.open('w', newline='') as file:
                writer = csv.writer(file)
                writer.writerow(['curve', 'wavelength_nm', 'transmission_percent', 'source'])
                for label, pairs in curves:
                    writer.writerows((label, x, t, VIEWER) for x, t in pairs)
        if not local_id or len(curves) != 1 or curves[0][0] != sku:
            continue  # never silently mix or select among multiple beam conditions
        warnings = ['Representative production lot; not guaranteed performance.',
                    'Blocking above OD 6 may be measurement noise.']
        if any(t > 100 for _, t in curves[0][1]):
            warnings.append('Raw measurements include values slightly above 100%; not clipped.')
        yield dict(schema_version=1, part_id=local_id, vendor='chroma', part_number=sku,
            kind='vendor_spectra_viewer', vendor_measurement=True, source=source,
            extraction=dict(method='Viewer T series x,y; no resampling or transformation',
                            match='Exact catalog number, plot, item and single trace label'),
            warnings=warnings,
            columns=['wavelength_nm', 'transmission_percent'], curve_id=ids[0])


def export_sqlite(destination, spectra=Path('data/spectra'), cache=None, download=False, export_csv=None):
    """Build a standalone query index, refusing to overwrite existing tables."""
    db = sqlite3.connect(destination)
    try:
        with db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN')
            db.execute('''CREATE TABLE chroma_filters (
                viewer_id TEXT PRIMARY KEY, part_number TEXT NOT NULL, local_part_id TEXT,
                product_json TEXT NOT NULL, plot_json TEXT, source_json TEXT, status TEXT NOT NULL)''')
            db.execute('CREATE INDEX chroma_sku ON chroma_filters(part_number)')
            db.execute('''CREATE TABLE curves (
                curve_id INTEGER PRIMARY KEY, viewer_id TEXT REFERENCES chroma_filters(viewer_id),
                series_index INTEGER, label TEXT, UNIQUE(viewer_id,series_index))''')
            db.execute('''CREATE TABLE curve_samples (
                curve_id INTEGER NOT NULL REFERENCES curves(curve_id),
                wavelength_nm REAL NOT NULL CHECK(wavelength_nm > 0),
                transmission_percent REAL NOT NULL CHECK(transmission_percent BETWEEN 0 AND 102),
                PRIMARY KEY(curve_id, wavelength_nm)) WITHOUT ROWID''')
            db.execute('''CREATE TABLE spectra (
                part_id TEXT PRIMARY KEY, vendor TEXT NOT NULL, part_number TEXT NOT NULL,
                metadata_json TEXT NOT NULL, curve_id INTEGER NOT NULL REFERENCES curves(curve_id),
                UNIQUE(vendor, part_number))''')
            db.execute('''CREATE VIEW spectral_samples AS SELECT part_id,wavelength_nm,transmission_percent
                          FROM spectra JOIN curve_samples USING(curve_id)''')
            db.execute('''CREATE VIEW chroma_samples AS
                          SELECT part_number,viewer_id,curve_id,series_index,label,wavelength_nm,transmission_percent
                          FROM chroma_filters JOIN curves USING(viewer_id) JOIN curve_samples USING(curve_id)''')
            measured = viewer_records(db, cache, download, export_csv) if cache else ()

            def primary():
                seen = set()
                for record in measured:
                    seen.add(record['part_id'])
                    yield record
                for vendor in CATALOGS:
                    for path in sorted((spectra / vendor).glob('*.json')):
                        record = json.loads(path.read_text())
                        if record['part_id'] not in seen:
                            yield record

            totals = Counter()
            for record in primary():
                curve_id = record.pop('curve_id', None)
                if curve_id is None:
                    curve_id = insert_curve(db, record.pop('samples'))
                db.execute('INSERT INTO spectra VALUES (?, ?, ?, ?, ?)',
                           (record['part_id'], record['vendor'], record['part_number'], json.dumps(record), curve_id))
                totals[record['kind']] += 1
            print(dict(totals))
            db.execute('CREATE INDEX spectra_nm ON curve_samples(wavelength_nm)')
            if cache:
                print('Chroma filters:', db.execute('SELECT status,count(*) FROM chroma_filters GROUP BY status').fetchall())
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sqlite', type=Path, help='Index committed JSON into a new SQLite database instead of extracting PDFs')
    parser.add_argument('--chroma-cache', type=Path, help='Prefer Chroma viewer cache over PDF fallback')
    parser.add_argument('--download', action='store_true', help='Fetch missing viewer cache entries')
    parser.add_argument('--csv-27005', type=Path, help='Also export all 27005 viewer curves to this CSV')
    args = parser.parse_args()
    if (args.download or args.csv_27005) and not args.chroma_cache:
        parser.error('Viewer operations need --chroma-cache')
    if args.chroma_cache and not args.sqlite:
        parser.error('--chroma-cache requires --sqlite')
    if args.sqlite:
        export_sqlite(args.sqlite, cache=args.chroma_cache, download=args.download, export_csv=args.csv_27005)
        return
    if MISSING:
        parser.error(f'PDF extraction requires numpy, PyMuPDF and Pillow: {MISSING}')
    counts = Counter()
    for vendor, extract in [('semrock', semrock), ('midopt', midopt), ('chroma', chroma)]:
        parts = {}
        for path in Path('data/parts', vendor).glob('*.json'):
            part = json.loads(path.read_text())
            parts[part['part_number']] = (part, path.name)
        name, sha = CATALOGS[vendor]
        path = Path('.cache/catalogs', vendor, name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f'Unreviewed catalog: {path}')
        out = Path('data/spectra', vendor)
        out.mkdir(parents=True, exist_ok=True)
        seen = set()
        with pymupdf.open(path) as doc:
            for sku, page, points, cal, detail, warnings in extract(doc, parts):
                part, filename = parts[sku]
                if sku in seen or not points or any(not 0 <= t <= 100 for _, t in points) or any(
                        a[0] >= b[0] for a, b in zip(points, points[1:])):
                    raise ValueError(sku)
                seen.add(sku)
                record = dict(schema_version=1, vendor=vendor, part_number=sku, part_id=part['id'],
                    kind='digitized_catalog_plot', vendor_measurement=False,
                    source=dict(pdf=name, sha256=sha, pdf_page=page),
                    extraction={'coordinates': 'image pixels', **detail, 'linear_axes': dict(zip(
                        ['x1', 'x2', 'nm1', 'nm2', 'y100', 'y0'], cal, strict=True))},
                    warnings=['Derived from catalog artwork; not vendor measurements or guaranteed specifications.',
                              'Plot resolution and stroke width limit accuracy. Do not infer blocking OD, exact edges or values in gaps.', *warnings],
                    columns=['wavelength_nm', 'transmission_percent'], samples=points)
                (out / filename).write_text(json.dumps(record, separators=(',', ':'), allow_nan=False)+'\n')
                counts[vendor] += 1
    print(dict(counts))


if __name__ == '__main__':
    main()

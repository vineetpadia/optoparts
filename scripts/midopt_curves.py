"""Acquire only the static data files advertised by MidOpt Curve Compare."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
from urllib.error import HTTPError
from optoparts import http, store
from optoparts.schema import Part, Source, ComponentSpec

ROOT = Path('.cache/catalogs/midopt')
PAGE = 'https://midopt.com/tools/curve-compare/'
BASE = 'https://midopt.com/wp-content/themes/midopt/public/data/curve/'


class Catalog(HTMLParser):
    def __init__(self):
        super().__init__()
        self.entries = {}

    def handle_starttag(self, tag, attrs):
        row = dict(attrs)
        if tag != 'span' or 'data-curve-json-path' not in row:
            return
        url = row['data-curve-json-path']
        if not re.fullmatch(re.escape(BASE) + r'[\w.-]+\.min\.json', url):
            raise ValueError(url)
        sku = row['data-curve-title']
        entry = self.entries.setdefault(sku, {'url': url, 'categories': []})
        if entry['url'] != url:
            raise ValueError(f'Conflicting sources: {sku}')
        entry['categories'].append(row['data-category'])


def catalog(download=False):
    index = ROOT / 'compare.html'
    http.HOST_DELAYS['midopt.com'] = 1.1
    if download and not index.exists():
        ROOT.mkdir(exist_ok=True, parents=True)
        index.write_bytes(http.fetch(PAGE))
    parser = Catalog()
    parser.feed(index.read_text())
    if not parser.entries:
        raise ValueError('No curve links')
    for sku, entry in parser.entries.items():
        url = entry['url']
        path = ROOT / url.split('/')[-1]
        if download and not path.exists():
            try:
                path.write_bytes(http.fetch(url))
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                print('Not found:', url)
        yield sku, entry, path


def samples(raw):
    data = {}
    for x, y in json.loads(raw):
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y)) or x <= 0:
            raise ValueError('Invalid numeric sample')
        if data.setdefault(x, y) != y:
            raise ValueError(f'Conflicting transmission at {x} nm')
    if len(data) < 2:
        raise ValueError('Empty curve')
    return sorted(data.items())


def build(download=False):
    directory = store.PARTS_DIR / 'midopt'
    parts = {p.part_number.casefold(): p for path in directory.glob('*.json')
             for p in [Part.model_validate_json(path.read_text())]}
    out = store.PARTS_DIR.parent / 'vendor_spectra/midopt'
    out.mkdir(parents=True, exist_ok=True)
    added = count = total = 0
    missing = []
    with (ROOT / 'curves.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['part_number', 'wavelength_nm', 'transmission_percent', 'outside_0_100', 'source'])
        for sku, meta, path in catalog(download):
            if not path.exists():
                missing.append(sku)
                continue
            raw = path.read_bytes()
            pairs = samples(raw)
            url = meta['url']
            date = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            part = parts.get(sku.casefold())
            if not part:
                subtype = meta['categories'][0]
                part = Part(id=f'midopt:{sku}', vendor='midopt', part_number=sku, category='filter',
                            title=f'MidOpt {sku} {subtype}', offer=None,
                            component=ComponentSpec(subtype=subtype, attributes={'vendor_categories': ', '.join(meta['categories'])}),
                            sources=[Source(kind='catalog-json', url=url, retrieved_at=date, note='MidOpt Curve Compare')])
                if store._path(part).exists():
                    raise ValueError(f'Filename collision for {sku}')
                store.save(part)
                parts[sku.casefold()] = part
                added += 1
            anomalies = sum(not 0 <= y <= 100 for x, y in pairs)
            warnings = ['Manufacturer reference curve, not guaranteed performance or a lot measurement.']
            if anomalies:
                warnings.append(f'{anomalies} vendor values outside 0–100% retained as supplied.')
            record = dict(schema_version=1, part_id=part.id, vendor='midopt', part_number=part.part_number,
                          kind='vendor_reference_curve', vendor_measurement=False, warnings=warnings,
                          source=dict(url=url, index=PAGE, sha256=hashlib.sha256(raw).hexdigest(), retrieved_at=date.isoformat()),
                          columns=['wavelength_nm', 'transmission_percent'], samples=pairs)
            (out / store._path(part).name).write_text(json.dumps(record, separators=(',', ':')) + '\n')
            writer.writerows((sku, x, y, not 0 <= y <= 100, url) for x, y in pairs)
            count += 1
            total += len(pairs)
    print(f'{count} curves, {total} unique samples, {added} new parts; unavailable: {missing}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true', help='Fetch missing linked JSON files, stopping on rate limits')
    build(parser.parse_args().download)

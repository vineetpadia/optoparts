"""Index local PDFs and the supplied Thorlabs May 2026 ZIP, without network access."""
import csv
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.cache/catalogs'
HEADER = struct.Struct('<100s6II16x')


def zmf_index(data):
    # Layout observed in the supplied v1001 archive. Leave model payloads opaque.
    if data[:4] != struct.pack('<I', 1001):
        raise ValueError('Expected a version 1001 catalog')
    offset = 4
    seen = set()
    while offset < len(data):
        if len(data) - offset < HEADER.size:
            raise ValueError('Truncated model header')
        raw, *_, size = HEADER.unpack_from(data, offset)
        name = raw.partition(b'\0')[0].decode('ascii')
        end = offset + HEADER.size + size
        if not name or name in seen or not size or end > len(data):
            raise ValueError(f'Invalid model record at {offset}')
        seen.add(name)
        yield name, offset, size
        offset = end


def thorlabs(path):
    with ZipFile(path) as archive:
        zmf, = [f for f in archive.namelist() if f.endswith('.ZMF')]
        dat, = [f for f in archive.namelist() if f.endswith('.DAT')]
        models = list(zmf_index(archive.read(zmf)))
        coatings = archive.read(dat).decode('utf-16')
    skus = {p.stem for p in (ROOT / 'data/parts/thorlabs').glob('*.json')}
    with path.with_suffix('.csv').open('w', newline='') as out:
        writer = csv.writer(out)
        writer.writerow(['model', 'header_offset', 'payload_bytes', 'exact_local_id'])
        for name, offset, size in models:
            writer.writerow([name, offset, size, 'thorlabs:' + name if name in skus else ''])
    return dict(models=len(models), exact_matches=sum(name in skus for name, _, _ in models),
                coating_declarations=len(re.findall(r'^COAT\s+', coatings, re.M)))


def describe(path):
    with path.open('rb') as file:
        sha = hashlib.sha256()
        for chunk in iter(lambda: file.read(1024**2), b''):
            sha.update(chunk)
    url = path.with_suffix(path.suffix + '.url')
    info = dict(path=str(path.relative_to(CACHE)), sha256=sha.hexdigest(), bytes=path.stat().st_size,
                source=url.read_text().strip() if url.exists() else 'local attachment')
    if path.suffix == '.pdf':
        meta = subprocess.check_output(['pdfinfo', path], text=True)
        pages = int(re.search(r'^Pages:\s+(\d+)', meta, re.M)[1])
        layout = path.with_suffix('.pdf.txt')
        if path.parent.name == 'edmund':
            layout = path.parent / 'txt' / (path.stem.removeprefix('edmund-2026-') + '.txt')
        text = (layout.read_text() if layout.exists() else
                subprocess.check_output(['pdftotext', '-layout', path, '-']).decode('utf8'))
        chars = sum(c.isalnum() for c in text)
        info.update(pages=pages, alphanumeric_chars=chars, likely_needs_ocr=chars < pages*50)
    else:
        info.update(thorlabs(path))
    return info


if __name__ == '__main__':
    paths = sorted(CACHE.glob('*/*.pdf'))
    zip_path = CACHE / 'thorlabs/zemaxcatalog.zip'
    if zip_path.exists():
        paths.append(zip_path)
    entries = [describe(path) for path in paths]
    (CACHE / 'inventory.json').write_text(json.dumps(entries, indent=2) + '\n')
    print(len(entries), 'catalog files,', sum(e.get('pages', 0) for e in entries), 'PDF pages')

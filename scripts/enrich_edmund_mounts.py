"""Run after importing Edmund mechanics and mounts: python scripts/enrich_edmund_mounts.py [--dry-run].

Offline. Requires the reviewed Main Catalog PDF and pdftotext. Only patches
existing rows; in particular, never rebuild an offer from the print price.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess

from optoparts import store
from optoparts.importers import edmund_mechanics as mech, edmund_mounts as mounts
from optoparts.schema import Part


# The drawing callouts and outlined headers were reviewed in this exact edition.
MAIN_SHA256 = '8efa0d23ef552c09d9c180faec0e736fd908909937033badda4533a0565dc232'


def reviewed_rows(pdf):
    digest = hashlib.sha256()
    with pdf.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != MAIN_SHA256:
        raise ValueError('Unreviewed Edmund Main Catalog PDF')
    text = subprocess.check_output(['pdftotext', '-layout', '-f', '248', '-l', '249', pdf, '-'], encoding='utf8')
    for page, count in ((248, 20), (249, 52)):
        rows = list(mech.rows(page, text.split('\f')[page - 248]))
        if len(rows) != count:
            raise ValueError(f'Unexpected table extraction on page {page}')
        for stock, _, _, code, _, spec in rows:
            yield page, stock, code, spec
    # The page 260 tables are already transcribed, including outlined cells.
    for stock, _, code, _, _, spec in mounts.rows():
        yield 260, stock, code, spec


def enrich(record, page, stock, code, spec):
    """Patch only the reviewed source note and interface keys, rejecting conflicts."""
    part = Part.model_validate(record)
    updates, note = mech.interface_evidence(page, code, spec)
    if (part.id != f'edmund:{stock}' or part.vendor != 'edmund' or part.part_number != stock
            or part.category != 'optomechanics' or part.component.subtype != spec.subtype):
        raise ValueError(f'Unexpected record for {stock}')
    original = f'Edmund Optics 2026 Main Catalog, page {page}'
    sources = [s for s in record['sources'] if s['kind'] == 'catalog-pdf'
               and s['url'] == mech.family_url(code) and s.get('note') in (original, note.partition(' Drawing notes:')[0], note)]
    if len(sources) != 1:
        raise ValueError(f'Unexpected catalog evidence for {stock}')
    attrs = record['component']['attributes']
    if part.component.length_mm != spec.length_mm:
        raise ValueError(f'Conflicting length for {stock}')
    if part.component.thickness_mm != spec.thickness_mm:
        raise ValueError(f'Conflicting thickness for {stock}')
    if part.component.diameter_mm not in (None, spec.diameter_mm):
        raise ValueError(f'Conflicting diameter for {stock}')
    for key in ('base_thread', 'top_thread', 'bottom_thread', 'B_mm', 'centerline_height_mm'):
        if key in spec.attributes and attrs.get(key) != spec.attributes[key]:
            raise ValueError(f'Conflicting {key} for {stock}')
    for key, value in updates.items():
        if attrs.get(key) not in (None, spec.attributes.get(key), value):
            raise ValueError(f'Conflicting {key} for {stock}')
    if sources[0]['note'] == note and updates.items() <= attrs.items() and part.component.diameter_mm == spec.diameter_mm:
        return False
    sources[0]['note'] = note
    if spec.diameter_mm is not None:
        record['component']['diameter_mm'] = spec.diameter_mm
    attrs.update(updates)
    Part.model_validate(record)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    changes = {}
    for page, stock, code, spec in reviewed_rows(mech.PDF):
        path = store.PARTS_DIR / 'edmund' / f'{stock}.json'
        if not path.is_file():
            continue
        record = json.loads(path.read_text(encoding='utf8'))
        if enrich(record, page, stock, code, spec):
            changes[path] = json.dumps(record, ensure_ascii=False, indent=2) + '\n'
    if not args.dry_run:
        for path, content in changes.items():
            path.write_text(content, encoding='utf8')
    print(f'{len(changes)} Edmund records {"would change" if args.dry_run else "changed"}')


if __name__ == '__main__':
    main()

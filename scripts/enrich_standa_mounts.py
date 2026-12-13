"""Patch existing Standa interfaces offline: python scripts/enrich_standa_mounts.py [--dry-run]."""
import argparse
import json

from optoparts import store
from optoparts.importers.standa_catalog import PDF, catalog_records
from optoparts.schema import Part


def enrich(record, part, evidence):
    """Only patch reviewed interface fields and their evidence; reject conflicts."""
    old = Part.model_validate(record)
    page = part.checks['pdf_page']
    if (old.id != part.id or old.vendor != part.vendor or old.part_number != part.part_number
            or old.category != part.category or old.component.subtype != part.component.subtype
            or old.checks.get('pdf_page') != page):
        raise ValueError(f'Unexpected record for {part.id}')
    sources = record['sources']
    original = [s for s in sources if s['kind'] == 'catalog-pdf' and s['url'] == part.sources[0].url]
    def reviewed_notes(source):
        return source.note, source.note.partition(' Dimensions:')[0]

    if len(original) != 1 or original[0]['note'] not in (f'{PDF}, PDF page {page}', *reviewed_notes(part.sources[0])):
        raise ValueError(f'Unexpected catalog source for {part.id}')
    detail = part.sources[-1]
    matches = [s for s in sources if s['kind'] == detail.kind and s['url'] == detail.url]
    if len(matches) > 1 or (matches and detail.url != part.sources[0].url and matches[0]['note'] not in reviewed_notes(detail)):
        raise ValueError(f'Conflicting detail source for {part.id}')
    component = record['component']
    attrs = component['attributes']
    for key, value in evidence.attributes.items():
        if attrs.get(key) not in (None, value):
            raise ValueError(f'Conflicting {key} for {part.id}')
    for key, value in evidence.dimensions().items():
        if getattr(old.component, key) not in (None, value):
            raise ValueError(f'Conflicting {key} for {part.id}')
    if not matches:
        # Same retrieved PDF, different page for the drawing or specifications.
        sources.append(dict(original[0], url=detail.url, note=detail.note))
    else:
        matches[0]['note'] = detail.note
    attrs.update(evidence.attributes)
    for key in evidence.dimensions():
        component[key] = getattr(part.component, key)
    return Part.model_validate(record) != old


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    changes = {}
    for part, evidence in catalog_records(require_reviewed=True):
        if evidence is None:
            continue
        path = store._path(part)
        if not path.is_file():
            continue
        record = json.loads(path.read_text(encoding='utf8'))
        if enrich(record, part, evidence):
            changes[path] = json.dumps(record, ensure_ascii=False, indent=2) + '\n'
    if not args.dry_run:
        for path, content in changes.items():
            path.write_text(content, encoding='utf8')
    print(f'{len(changes)} Standa records {"would change" if args.dry_run else "changed"}')


if __name__ == '__main__':
    main()

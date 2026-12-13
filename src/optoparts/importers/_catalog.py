"""Shared ingestion for specification-only PDF components, not storefront offers."""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from .. import store
from ..schema import ComponentSpec, Part, Source
from . import base


def make(pdf: Path, page: int, sku: str, category: str, subtype: str, title: str, **spec) -> Part:
    vendor = pdf.parent.name
    url = pdf.with_suffix('.pdf.url').read_text().strip()
    timestamp = datetime.fromtimestamp(pdf.stat().st_mtime, timezone.utc).replace(microsecond=0)
    return Part(id=f'{vendor}:{sku}', vendor=vendor, part_number=sku, category=category,
                title=title, offer=None, component=ComponentSpec(subtype=subtype, **spec),
                sources=[Source(kind='catalog-pdf', url=f'{url}#page={page}', retrieved_at=timestamp,
                                note=f'{pdf.name}, PDF page {page}')], checks={'pdf_page': page})


def checked(part):
    path = store._path(part)
    if path.exists() and Part.model_validate_json(path.read_text()) != part:
        raise base.Skip('different existing record retained')
    return part


def run(name, parts, argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    records = list(parts)
    if not records:
        parser.error('no catalog records found; check the local PDF and layout text')
    base.run(name, ((p.id.casefold(), lambda p=p: checked(p)) for p in records), dry_run=args.dry_run)

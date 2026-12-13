"""Offline checks for reviewed Research Tools interfaces (no PDF required)."""
import hashlib
from collections import Counter
from pathlib import Path
from runpy import run_path

import pytest

from optoparts import store
from optoparts.schema import Part

catalog = run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_holmarc_motion.py'))


def stored(sku):
    return Part.model_validate_json((store.PARTS_DIR / 'holmarc' / f'{sku}.json').read_text())


def test_post_taps_are_not_accessory_studs():
    for sku, diameter, top, page in [('P-50', 12, 'M4', 37), ('P16D-50', 16, 'M6', 41), ('PLP-50', 25, 'M6', 51)]:
        part = stored(sku)
        assert part.component.diameter_mm == diameter
        assert part.component.attributes == dict(top_thread=top, top_thread_gender='female',
                                                 bottom_thread='M6', bottom_thread_gender='female')
        assert part.checks['pdf_page'] == page and part.sources[0].url.endswith(f'#page={page}')
        assert 'tap' in part.sources[0].note


def test_holder_bores_and_pedestal_feet():
    for sku, bore, page in [('PH-75', 12, 38), ('TPH-75', 12, 40), ('PH-16D-75', 16, 42), ('TPH-16D-75', 16, 43)]:
        holder = stored(sku)
        assert holder.component.height_mm == 75
        assert holder.component.attributes == dict(post_diameter_mm=bore, base_thread='M6', base_thread_gender='female')
        assert holder.checks['pdf_page'] == page
    # p.42 text extraction interleaves two tables; only the visible 16D models belong there.
    for sku, bore, page in [('PPH-12D-30', 12, 39), ('PPH-16D-30', 16, 42),
                            ('TPPH-150', 12, 40), ('TPPH-16D-200', 16, 43)]:
        holder = stored(sku)
        assert holder.component.attributes == {'post_diameter_mm': bore}
        assert holder.sources[0].url.endswith(f'#page={page}')


def test_only_explicit_base_stud():
    base = stored('PPA-PG-12D')
    assert base.component.thickness_mm == 5 and base.component.subtype == 'mount-base'
    assert base.component.attributes == dict(post_holder_stud='M6', post_holder_stud_gender='male')
    assert 'fork' in base.sources[0].note
    assert stored('MB-50').component.attributes == dict(top_thread='M6', top_thread_gender='female')
    assert 'post_holder_stud' not in stored('LBP-KM-25').component.attributes


def test_post_mounts_not_counterbores_or_other_models_on_same_page():
    for sku in ('MM-AK-25', 'KMR-LS-38', 'KMC-AK-50', 'KTM-25', 'KPM-38', 'TRS-25',
                'YZLM-25', 'XYZLM-50', 'CLM-15', 'PMC-25', 'PMC-FA-50', 'MPR-HSLR-25', 'XYZCTS50'):
        attrs = stored(sku).component.attributes
        assert attrs['post_thread'] == 'M6' and attrs['post_thread_gender'] == 'female'
    assert stored('KTM-25').component.attributes['mounting_hole'] == 'M6 / M4'
    for sku in ('BM-AK-12.5', 'KMC-AK-25', 'FALM-25', 'XYZALM-50', 'PMP-25', 'MPR-SSLR-25',
                'SSID-25', 'TABM-AK-25', 'VTS-10-Mu10', 'XYZCTS65'):
        assert 'post_thread' not in stored(sku).component.attributes
    assert stored('TABM-AK-25').component.attributes['bottom_thread_gender'] == 'female'
    vts = stored('VTS-5-Mu10').component.attributes
    assert vts['post_thread'] == 'M6' and 'post_thread_gender' not in vts


def test_review_pinned_to_both_files(tmp_path, monkeypatch):
    pdf = tmp_path / 'holmarc' / 'Research_Tools.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    text = pdf.with_suffix('.pdf.txt')
    text.write_text('\f' * 40 + 'P16D-50 50')
    parts = catalog['parts']
    post, = parts(pdf)
    assert not post.component.attributes
    monkeypatch.setitem(parts.__globals__, 'TEXT_SHA256', hashlib.sha256(text.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match='Unreviewed'):
        list(catalog['catalog_records'](pdf, require_reviewed=True))
    monkeypatch.setitem(parts.__globals__, 'PDF_SHA256', hashlib.sha256(pdf.read_bytes()).hexdigest())
    post, *new = parts(pdf)
    assert post.component == stored('P16D-50').component
    assert Counter(p.component.subtype for p in new) == {'post-holder': 38, 'post': 9, 'mount-base': 1, 'magnetic-base': 1}
    assert len({p.id.casefold() for p in new}) == len(new)
    for part in new:
        assert part.offer is None and part.component == stored(part.part_number).component
        assert part.sources[0].url.endswith(f"#page={part.checks['pdf_page']}")


def test_enrichment_preserves_unrelated_fields_and_rejects_conflicts():
    enrich = catalog['enrich']
    part = stored('PLP-50')
    additions, _ = catalog['interface_evidence'](51, part.part_number, {})
    record = part.model_dump(mode='json')
    record['component']['diameter_mm'] = None
    record['component']['attributes'] = {'other': 123}
    record['sources'][0]['note'] = 'Research_Tools.pdf, PDF page 51'
    record['checks']['custom'] = True
    assert enrich(record, part, additions)
    assert not enrich(record, part, additions)
    assert record['component']['attributes']['other'] == 123 and record['checks']['custom']
    assert record['component']['diameter_mm'] == 25
    assert record['sources'] == part.model_dump(mode='json')['sources']
    record['component']['attributes']['top_thread'] = 'M4'
    with pytest.raises(ValueError, match='Conflicting'):
        enrich(record, part, additions)
    record['sources'][0]['url'] += '0'
    with pytest.raises(ValueError, match='source'):
        enrich(record, part, additions)

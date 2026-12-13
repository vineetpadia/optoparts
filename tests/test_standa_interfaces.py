"""Reviewed Standa interfaces; no PDF, layout cache or network needed."""
import hashlib
from pathlib import Path
from runpy import run_path

import pytest

from optoparts import store
from optoparts.importers import standa_catalog as catalog
from optoparts.schema import Part


def stored(sku):
    return Part.model_validate_json((store.PARTS_DIR / 'standa' / f'{sku}.json').read_text())


def test_holder_bore_not_outer_diameter_or_locking_screw():
    text = '3PHB-50 50 24 12 M6 0.050   3PHB-Inch-05-2 2 0.98 0.5 1/4-20 0.050'
    for sku, _, spec in catalog.rows(48, text):
        part = stored(sku)
        evidence = catalog.interface_evidence(48, sku, 'post-holder', text)
        assert part.component.diameter_mm == spec['diameter_mm']
        assert part.component.attributes == evidence.attributes
    metric, inch = (stored(s).component for s in ('3PHB-50', '3PHB-Inch-05-2'))
    assert metric.diameter_mm == 24 and inch.diameter_mm == 24.892
    assert metric.attributes == dict(post_diameter_mm=12, base_thread='M6', base_thread_gender='female',
                                     locking_screw_axis_from_top_mm=10)
    assert inch.attributes == dict(post_diameter_mm=12.7, base_thread='1/4-20', base_thread_gender='female')
    assert not catalog.interface_evidence(48, '3PHB-50', 'post-holder', text.replace('12 M6', ''))
    assert not catalog.interface_evidence(48, '3PHB-50', 'post-holder', text.replace('12 M6', '0.5 1/4-20'))
    translating = stored('3TPH-13')
    assert translating.component.attributes == dict(
        post_diameter_mm=12, base_thread='M6', base_thread_gender='female', base_thread_depth_mm=7,
        holder_height_min_mm=76, holder_height_max_mm=89, post_hole_depth_at_min_height_mm=68,
        coarse_adjustment_range_mm=50, fine_travel_mm=13)
    assert [s.url.split('#')[-1] for s in translating.sources] == ['page=47', 'page=49']
    assert 'bore' in translating.sources[1].note


def test_post_ends_vs_projecting_studs():
    text = '3MP-25 25 12 M6 M4 0.02   3MP-Inch-05-1 1 0.5 1/4-20 8-32 0.02'
    for sku, top, bottom in [('3MP-25', 'M4', 'M6'), ('3MP-Inch-05-1', '8-32', '1/4-20')]:
        attrs = catalog.interface_evidence(46, sku, 'mounting-post', text).attributes
        assert attrs == stored(sku).component.attributes
        assert attrs == dict(top_thread=top, top_thread_gender='female',
                             bottom_thread=bottom, bottom_thread_gender='female')
    for sku, length in [('3MP4-20', 20), ('3SMP4-47', 47)]:
        post = stored(sku).component
        assert post.diameter_mm == 12
        assert post.attributes == dict(stud='M4', stud_gender='male',
                                       bottom_thread='M6', bottom_thread_gender='female',
                                       overall_length_mm=length, stud_projection_mm=6)
    assert stored('3SMP-Inch-05-1.5').component.diameter_mm == 12.7
    assert not stored('3MP-05-3').component.attributes  # Clearance hole in the riser.
    assert not catalog.interface_evidence(46, '3SMP-05-3', 'mounting-post', text)  # Caption only.


def test_board_threads_and_no_studs_from_clearance_slots_or_tapped_bases():
    for sku in ('1HB06-09-12', '1HB-AL-02-04-05-BL', '1BS-2040-015', '1BAL-2040-015',
                '1B-ALE-10-20-015-BL', '1HB05-06-025-001', '1B-ALE-50-60-015'):
        assert stored(sku).component.attributes == dict(hole_thread='M6', hole_thread_gender='female')
    assert not catalog.interface_evidence(12, '1HB-AL-INCH', 'optical-breadboard', '')
    for sku in ('3BP120', '3CMB6-27', '3BP4-01', '3EXP59-01', '3RBP-39'):
        attrs = stored(sku).component.attributes
        assert 'post_holder_stud' not in attrs and 'breadboard_stud' not in attrs
    assert stored('3BP120').component.attributes == dict(top_thread='M6', top_thread_gender='female',
        top_hole_spacing_mm=25, table_slot_count=4, table_slot_screw_options='M6 or 1/4-20')
    assert stored('3EXC45').component.attributes == dict(post_holder_stud='M6', post_holder_stud_gender='male',
                                                       table_slot_width_mm=6.4)


def test_plate_thickness_and_fasteners_not_installed_height_or_supplied_studs():
    for sku in ('3BP120', '3BP4-01', '3BP4-02', '3EXC45', '3RBP-39', '3RBP-49',
                '3EXP59-01', '3EXP59-02', '3EXP59-03'):
        plate = stored(sku).component
        assert plate.thickness_mm == 9 and plate.height_mm is None
        assert 'breadboard_stud' not in plate.attributes
    assert stored('3BP4-01').component.attributes == dict(post_holder_clearance_diameter_mm=6.4,
        counterbore_depth_mm=6.5, counterbore_diameter_mm=12, table_slot_width_mm=6.4, table_slot_count=1)
    assert stored('3BP4-02').component.attributes['table_slot_count'] == 2
    assert stored('3EXP59-02').component.attributes == dict(post_attachment_screw_thread='M6',
                                                          clamp_fixing_screw_thread='M6')
    assert stored('3RBP-39').component.attributes['table_clamp_options'] == '3TC5 or 3TC6'
    for sku in ('3TC5', '3TC6', '3TC7', '3UTC'):
        assert stored(sku).component.attributes['table_slot_screw_options'] == 'M6 or 1/4-20'


def test_pedestal_height_requires_table_not_sku():
    assert not catalog.interface_evidence(49, '3MP25-75', 'pedestal', '3MP25-75')
    evidence = catalog.interface_evidence(49, '3MP25-75', 'pedestal', '3MP25-75 75 0.26')
    assert evidence.height_mm == stored('3MP25-75').component.height_mm == 75


def test_mount_holes_are_model_specific():
    for sku, thread in [('4LM42-40', 'M6'), ('5OM111', 'M4'), ('5PH51-1', 'M4 & M6'),
                        ('5MBM21-1-3', 'M6'), ('5KVDOM-05', 'M4'), ('8MFM-1', 'M6')]:
        assert stored(sku).component.attributes == dict(post_thread=thread, post_thread_gender='female')
    assert stored('5PH51-1').sources[-1].url.endswith('#page=101')
    assert stored('10IBC-M-12-H').component.attributes['iris'] == '10IBC25-12-H'
    # Other miniatures, adapters and clearance-hole mounting plates on the same pages.
    for sku in ('5MBM23-05-3SH', '5OM111A0', '4FOM-1', '4SCML-8'):
        assert 'post_thread' not in stored(sku).component.attributes


def test_drawing_callouts_require_reviewed_pdf_and_layout(tmp_path, monkeypatch):
    pdf = tmp_path / 'standa' / catalog.PDF
    pdf.parent.mkdir()
    pdf.touch()
    layout = pdf.with_suffix('.pdf.txt')
    layout.write_text('\f' * 45 + '3MP4-20\f3TPH-13')
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    part, _ = catalog.parts(tmp_path)
    assert not part.component.attributes and part.component.diameter_mm is None
    monkeypatch.setattr(catalog, 'TEXT_SHA256', hashlib.sha256(layout.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match='Unreviewed'):
        list(catalog.catalog_records(tmp_path, require_reviewed=True))
    monkeypatch.setattr(catalog, 'PDF_SHA256', hashlib.sha256(pdf.read_bytes()).hexdigest())
    post, holder = catalog.parts(tmp_path)
    assert post.component == stored('3MP4-20').component
    assert holder.component == stored('3TPH-13').component
    assert holder.sources[-1].url.endswith('#page=49')
    assert holder.sources[-1].retrieved_at == holder.sources[0].retrieved_at


@pytest.mark.parametrize('sku,page', [('3TPH-13', 47), ('3MP4-20', 46), ('3BP120', 52)])
def test_patch_only_reviewed_fields_and_reject_conflicts(sku, page):
    script = Path(__file__).resolve().parents[1] / 'scripts/enrich_standa_mounts.py'
    enrich = run_path(str(script))['enrich']
    part = stored(sku)
    evidence = catalog.interface_evidence(page, sku, part.component.subtype, '')
    record = part.model_dump(mode='json')
    record['sources'] = record['sources'][:1]
    record['sources'][0]['note'] = f'{catalog.PDF}, PDF page {page}'
    record['checks']['custom'] = True
    for key in evidence.dimensions():
        record['component'][key] = None
    record['component']['attributes'] = {'custom': 42}
    assert enrich(record, part, evidence)
    assert not enrich(record, part, evidence)
    assert record['checks']['custom'] and record['component']['attributes']['custom'] == 42
    assert record['sources'] == part.model_dump(mode='json')['sources']
    for key, value in evidence.dimensions().items():
        assert record['component'][key] == value
        record['component'][key] = value + 1
        with pytest.raises(ValueError, match='Conflicting'):
            enrich(record, part, evidence)
        record['component'][key] = value
    record['component']['attributes'][next(iter(evidence.attributes))] = 'conflict'
    with pytest.raises(ValueError, match='Conflicting'):
        enrich(record, part, evidence)

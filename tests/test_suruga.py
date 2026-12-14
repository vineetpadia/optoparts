import runpy
from pathlib import Path

importer = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_suruga.py'))
rows = importer['rows']
parts = importer['parts']

LINEAR = '''BSS16-40CR□□-□
SPEC
Model BSS16-40A BSS16-40AZ
(Opposite hand) BSS16-40AR BSS16-40AZR
Stage table size 40×40 mm
Travel distance ±6.5 mm
Guide Linear ball guide
Load capacity 10 kgf [98N]
Other Provided screws (Hex socket screws) 4 of M3－6
'''


def test_only_explicit_models_and_no_implied_taps():
    records = list(rows(LINEAR, 203, 5))
    assert [r[0] for r in records] == ['BSS16-40A', 'BSS16-40AZ', 'BSS16-40AR', 'BSS16-40AZR']
    _, kind, attrs = records[-1]
    assert kind == 'linear-stage' and attrs['mirror_configuration']
    assert attrs['travel_mm'] == '±6.5' and attrs['load_capacity_n'] == 98
    assert attrs['table_width_mm'] == attrs['table_length_mm'] == 40
    assert attrs['provided_screw_thread'] == 'M3' and 'mounting_thread' not in attrs
    assert not list(rows(LINEAR, 203, 6))  # drawing page
    assert not list(rows(LINEAR.replace('40A', '40□'), 203, 5))


def test_motor_codes_requiring_extra_suffix_are_not_imported():
    text = '''SPEC
Model KXC04015-C KXC04015-PA KXC06020-C KXC06020-F KXC06020-G KXC06020-PA
Travel distance 15mm 20mm
Table size 40×40mm 60×60mm
Provided screw (Hexagon-headed bolt) 4 of M3－16 4 of M4－16'''
    records = list(rows(text, 105, 3))
    assert [r[0] for r in records] == ['KXC04015-C', 'KXC06020-C', 'KXC06020-F', 'KXC06020-G']
    assert [r[2]['travel_mm'] for r in records] == [15, 20, 20, 20]
    assert records[1][2]['provided_screw_thread'] == 'M4'
    assert not list(rows(text.replace('15mm 20mm', '15mm 20mm 30mm'), 105, 3))


def test_goniometer_rotation_center_is_not_stage_height():
    text = '''SPEC
Model KAW04040T-LC KAW04040M-LC
Travel distance Upper/Lower ±8°/±6°
Stage surface size 40×40mm
Height of stage 40±0.4mm
Height of center rotation 40±0.4mm'''
    first, second = rows(text, 108, 24)
    attrs = second[2]
    assert first[1] == 'goniometer' and attrs['axis_count'] == 2
    assert (attrs['upper_travel_deg'], attrs['lower_travel_deg']) == ('±8', '±6')
    assert attrs['rotation_center_height_tolerance_mm'] == 0.4
    assert not list(rows(text.replace('Height of center rotation', 'Other'), 108, 24))


def test_pdf_source_and_platform_not_body_size(tmp_path):
    pdf = tmp_path / 'suruga-seiki/203_BSS_BSB_web_en.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/stages.pdf')
    pdf.with_suffix('.pdf.txt').write_text('\f' * 4 + LINEAR)
    part = next(parts(pdf.parent))
    assert part.id == 'suruga-seiki:BSS16-40A' and part.offer is None
    assert part.component.width_mm is None and part.checks['pdf_page'] == 5
    assert part.sources[0].url == 'https://example.org/stages.pdf#page=5'

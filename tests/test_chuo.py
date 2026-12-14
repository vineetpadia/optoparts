import runpy
from pathlib import Path

import pytest

importer = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_chuo.py'))
rows = importer['rows']
parts = importer['parts']

HIGH_GRADE = '''Model number (standard) TLS-6042-S1-2 TLS-6042-S6-2 TLS-6042-S7-2 TLS-6042-S8-2
Model number (symmetrical) TLS-6042-SR1-2 TLS-6042-SR6-2 - TLS-6042-SR8-2
Travel direction X-axis single direction
Stage surface 60 mm x 60 mm
Travel amount ±6.5 mm ±3 mm
Travel amount/1 knob rotation 0.5 mm 0.1 mm
Sensitivity 0.003 mm 0.01 mm 0.001 mm
Straightness (horizontal/vertical): 0.001 mm
Load capacity 196 N (20 kgf)'''


def test_missing_symmetrical_model_preserves_column():
    records = list(rows(HIGH_GRADE, 244))
    assert len(records) == 7
    assert [a['travel_mm'] for _, _, a in records] == ['±6.5'] * 3 + ['±3', '±6.5', '±6.5', '±3']
    sku, kind, attrs = records[-1]
    assert sku == 'TLS-6042-SR8-2' and kind == 'linear-stage'
    assert attrs['mirror_configuration'] and attrs['sensitivity_mm'] == 0.001
    assert attrs['straightness_mm'] == 0.001 and attrs['load_capacity_n'] == 196
    assert not list(rows(HIGH_GRADE, 245))
    assert not list(rows(HIGH_GRADE.replace('±3 mm', '- ±3 mm'), 244))


def test_separate_tables_and_axis_specific_travel():
    text = '''Model number TLM-412L
Travel direction XZ-axis double direction
Stage surface 40 mm x 40 mm
Travel amount X axis ±10 mm, Z axis 10 mm
Load capacity 19.6 N (2 kgf)'''
    regular = text.replace('412L', '412').replace('X axis ±10 mm, Z axis 10 mm', '±10 mm')
    low, normal = rows(text + '\n' + regular, 170)
    assert low[2]['travel_x_mm'] == '±10' and low[2]['travel_z_mm'] == 10
    assert normal[2]['travel_mm'] == '±10' and 'travel_z_mm' not in normal[2]


def test_height_and_rotation_center_are_distinct():
    text = '''Model number TATS-9030-HP TATS-9020-HP TATD-9020-HP
Travel direction Tilt single direction Tilt double direction
Stage height 40 mm 36 mm 76 mm
Rotation center (from stage top) 72 mm 112 mm 72 mm
Travel amount ±15° ±10° Upper axis ±15°/lower axis ±10°
Stage surface 90 mm x 90 mm
Load capacity 58.8 N (6 kgf) 49 N (5 kgf)'''
    attrs = list(rows(text, 82))[-1][2]
    assert attrs['stage_height_mm'] == 76 and attrs['rotation_center_height_mm'] == 72
    assert attrs['upper_travel_deg'] == '±15' and attrs['lower_travel_deg'] == '±10'
    assert attrs['axis_count'] == 2 and attrs['load_capacity_n'] == 49


def test_pdf_page_and_index_must_agree(tmp_path):
    pdf = tmp_path / 'chuo/thkchuocatalog-en.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    text = '''Model number TTS-211
Travel direction Tilt single direction
Stage surface 60 mm x 120 mm
Travel amount ±20°
Load capacity 98 N (10 kgf)'''
    path = pdf.with_suffix('.pdf.txt')
    layout = '\f' * 349 + text + '\f' * 22 + 'TTS-211 '
    path.write_text(layout + '349')
    part, = parts(pdf.parent)
    assert part.id == 'chuo:TTS-211' and part.offer is None
    assert part.sources[0].url == 'https://example.org/catalog.pdf#page=350'
    assert part.component.width_mm is None and part.component.attributes['table_length_mm'] == 120
    path.write_text(layout + '350')
    with pytest.raises(ValueError, match='Unconfirmed'):
        list(parts(pdf.parent))

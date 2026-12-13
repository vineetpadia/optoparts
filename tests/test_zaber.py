import runpy
from pathlib import Path

import pytest

importer = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_zaber.py'))
rows = importer['rows']
parts = importer['parts']

TABLE = '''X-NA-E Dimensions
X-NA08A25-E 25.4 152.2 7.8
X-NA-E Specifications
Model Travel Range Microstep Size Accuracy Repeatability Backlash Minimum Speed Maximum Speed Weight
X-NA08A25-E09 25.4 0.048 15 <1 < 4 0.029 30 0.18
X-NA08Ax-E09 25.4 0.048 15 <1 < 4 0.029 30 0.18
X-NA08A50-E09 50.8 0.048 30 <1 <4
1. Complete, up-to-date specs available at www.zaber.com.
2. More compact models with no potentiometer available.'''


def test_only_complete_spec_rows():
    (sku, kind, attrs), = rows(TABLE)
    assert (sku, kind) == ('X-NA08A25-E09', 'linear-actuator')
    assert attrs['travel_mm'] == 25.4 and attrs['microstep_um'] == 0.048
    assert attrs['repeatability_um'] == '<1' and attrs['backlash_um'] == '<4'
    assert attrs['max_speed_mm_s'] == 30 and attrs['weight_kg'] == 0.18
    assert not list(rows(TABLE.replace('Specifications', 'Dimensions')))


def test_table_specific_units_and_order():
    belt, = rows('X-BLQ-E Specifications\nX-BLQ0070-E01 70 4.218 200 < 10 < 50 2.6 1.1 200 20 1.65')
    assert belt[2]['max_speed_m_s'] == 1.1
    assert 'max_speed_mm_s' not in belt[2]
    lift, = rows('X-VSR-SV Specifications\nX-VSR20A-SV2 20 0.095 35 <1 < 35 48 100 200 0.56')
    assert lift[2]['max_continuous_thrust_n'] == 100 and lift[2]['peak_thrust_n'] == 200
    mirror, = rows('T-MM-V Specifications\nT-MM2-V +/- 5.27 0.000086 0.06 < 0.015 < 0.03 3.44 10-3 0.55')
    assert mirror[2]['travel_deg'] == '±5.27'
    assert mirror[2]['vacuum_rating_torr'] == 0.001


def test_provenance_and_conflicts(tmp_path):
    pdf = tmp_path / 'zaber/catalog.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    text = pdf.with_suffix('.pdf.txt')
    text.write_text('Intro\f' + TABLE + '\f' + TABLE)
    part, = parts(pdf.parent)
    assert part.id == 'zaber:X-NA08A25-E09' and part.offer is None
    assert part.sources[0].url == 'https://example.org/catalog.pdf#page=2'
    assert part.checks['pdf_page'] == 2
    text.write_text(TABLE + '\f' + TABLE.replace('0.048', '0.049'))
    with pytest.raises(ValueError, match='Conflicting specifications'):
        list(parts(pdf.parent))

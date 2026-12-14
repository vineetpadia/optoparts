from collections import Counter
from pathlib import Path

import pytest

from optoparts.importers.optometrics_transmission import parts


def test_layout_and_omissions(tmp_path):
    pdf = tmp_path / 'optometrics' / 'diffraction-gratings.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    pages = [''] * 29
    pages[23] = '''300 g/mm 600 g/mm 600 g/mm 830 g/mm 1200 g/mm
    Size (mm) 17.5 28.7 22 29.87 36.9
    25 x 50 (AR) 3-9906 3-9912 3-9918 3-9924 3-9930
    25 x 25 3-9802 3-9808 3-9814 3-9826'''
    pages[24] = '''300 g/mm 600 g/mm 600 g/mm 830 g/mm 1200 g/mm 1200 g/mm
    Size (mm) 8.6° 22° 17.5° 19.4° 36.9° 26.7°
    25 x 50 3-9406 3-9416 3-9426 3-9436 3-9446 3-9456'''
    pages[25] = '45 o\n 25 x 25 4-2445\nθ = 45° Beam Divider 40% 57% 45% 65%'
    pages[26] = '70 - - 41 32 - 4-1270 4-2570'
    pages[28] = '''Reflecting/Transmitting Beam Splitters on UV Grade Fused Silica
    90/10 80/20 70/30 60/40 50/50 40/60 30/70 20/80 SIZE
    4-9001 4-8011 4-7001 4-6001 4-0001 4-0461 4-0371 4-2001 25.4 Dia.'''
    pdf.with_suffix('.pdf.txt').write_text('\f'.join(pages))
    rows = {p.part_number: p for p in parts(pdf)}
    assert len(rows) == 21
    assert '3-9406' not in rows and '3-9802' not in rows
    assert rows['3-9924'].component.attributes['coating'] == 'AR'
    assert rows['3-9924'].component.attributes['blaze_angle_deg'] == 29.87
    assert rows['3-9456'].component.thickness_mm == 2
    assert rows['4-2445'].component.attributes['RC_10600nm_%'] == 65
    attrs = rows['4-1270'].component.attributes
    assert attrs['typical_order_+1_632.8nm_%'] == 32
    assert 'typical_order_-1_632.8nm_%' not in attrs
    dot = rows['4-0461']
    assert dot.component.diameter_mm == 25.4 and dot.component.width_mm is None
    assert dot.component.attributes['split_ratio_R:T'] == '40:60'
    assert [s.url.split('#')[-1] for s in dot.sources] == ['page=29', 'page=28']


def test_local_catalog():
    pdf = Path('.cache/catalogs/optometrics/diffraction-gratings.pdf')
    if not all(pdf.with_suffix(s).exists() for s in ('.pdf', '.pdf.txt', '.pdf.url')):
        pytest.skip('local Optometrics catalog not available')
    records = list(parts(pdf))
    assert Counter(p.checks['pdf_page'] for p in records) == {24: 72, 25: 30, 26: 6, 27: 8, 29: 112}
    rows = {p.part_number: p.component for p in records}
    assert len(rows) == 228
    assert rows['3-9212'].attributes['blaze_angle_deg'] == 24.8
    assert rows['4-4166'].wavelength_range_nm == (400, 2000)
    assert rows['4-4166'].width_mm == rows['4-4166'].height_mm == 50.8

from optoparts import store
from optoparts.importers.edmund_imaging import filters, listings


def test_filter_price_mapping():
    dims = 'M25.5 x 0.50 27.50 7.0 21.00 '
    shared = dims + ' '.join(f'#21-{i}' for i in range(740,749)) + ' $141.00'
    visible = list(filters(185, shared))
    assert len(visible) == 9 and visible[-1][1] == 141
    assert visible[-1][-1].center_wavelength_nm == 850
    individual = dims + ' '.join(f'#28-{i} ${i}.00' for i in range(100,108))
    swir = list(filters(185, individual))
    assert swir[2][-1].cut_wavelength_nm == 1070 and swir[2][1] == 102
    assert [r[-1].bandwidth_nm for r in swir[-2:]] == [190, 35]
    assert not list(filters(185, individual.rsplit(' ', 1)[0]))


def test_m12_variants_and_ambiguous_column():
    text = '''www.edmundoptics.com/2660 www.edmundoptics.com/3825
    4mm
    Lens Mount: S-Mount Lens Mount: S-Mount
    IR-CUT, f/4 / Price #24-439 $115.00 IR-CUT, f/4 / Price #25-046 $167.00
    NO IR-CUT, f/8 / Price #89-347 $115.00'''
    blue, rugged = listings(140, text)
    assert blue[2] == '2660' and rugged[2] == '3825'
    assert rugged[1] == 167 and rugged[-1].attributes['ir_cut'] is True
    assert blue[-1].efl_mm == 4


def test_ignore_adapters_and_field_of_view():
    text = '''HPi Series Fixed Focal Length Lenses www.edmundoptics.com/4013
    16mm Working Distance (mm): 100 - ∞
    112.4mm - 47.2°
    Lens Mount: C-Mount
    f/1.8 / Price #33-814 $815.00
    Filter Adapters / Price #11-610 $54.50'''
    row, = listings(112, text)
    assert row[-1].efl_mm == 16 and row[-1].attributes['f_number'] == 1.8


def test_mount_filter(monkeypatch):
    part = dict(category='imaging-lens', id='test', title='test', sources=[],
                offer=dict(unit_price=1, currency='USD', retrieved_at='2026-01-01T00:00:00Z', url='test'),
                component=dict(subtype='telecentric', attributes=dict(mount='F-Mount (46.5mm Flange)', magnification_x=0.5)))
    monkeypatch.setattr(store, 'load_all', lambda: [part])
    assert store.search(mount='f-mount', magnification_x=.5)['total'] == 1
    assert store.search(mount='C-Mount')['total'] == 0
    assert store.search(magnification_x=1)['total'] == 0

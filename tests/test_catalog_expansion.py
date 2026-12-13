from optoparts.importers import eksma_catalog as eks
from optoparts.importers.edmund_specialty import rows


def test_aperture_columns():
    line = ('200 ±5 39-903 $116.00 #90-366 $132.00 #90-375 $132.00 '
            '1µm ±0.5 #39-878 $147.00 #90-263 $164.00 #90-287 $164.00')
    parts = list(rows(272, line))
    assert len(parts) == 6
    assert parts[0][-1].material == 'Gold-Plated Copper'
    assert parts[-1][-1].diameter_mm == 25.4
    assert parts[-1][-1].clear_aperture_mm == 0.001
    slits = list(rows(272, '5µm ±1µm 0.01mm #38-556 $155.00 #58-539 $166.00'))
    assert [p[-1].attributes['mounted'] for p in slits] == [False, True]


def test_reflective_slots():
    line = '150 500 2° 08’ #64-397 $95.00 N/A – #64-402 $155.00 N/A – N/A –'
    small, large = rows(218, line)
    assert small[-1].width_mm == 12.7
    assert large[-1].width_mm == 25
    assert not list(rows(218, line[:-6]))


def test_swir_objective():
    row, = rows(313, '2.5X 0.1 28 80.00 450 - 1600 24.00 RMS #26-218 $3,280.00')
    assert row[-1].efl_mm == 80
    assert row[-1].wavelength_range_nm == (450, 1600)


def test_polarizing_pair():
    line = '532 Rs>99.5 Tp>95 10 × 10 430-0101 135 430-0101-M2Ps 185'
    bare, mounted = [eks.build(63, row) for row in eks.rows(63, line)]
    assert bare.offer.currency == 'EUR' and bare.offer.retrieved_at.year == 2022
    assert mounted.component.attributes['mounted'] and mounted.offer.unit_price == 185
    assert not list(eks.rows(63, line.replace('0101-M', '0102-M')))


def test_nd_sizes_and_wedges():
    filters = list(eks.rows(17, '0.05 89 240-2500 25 240-2600 26 240-5000 67 240-5600 66'))
    assert filters[2][-1].diameter_mm == filters[3][-1].width_mm == 50.8
    wedges = list(eks.rows(53, '1 0.45 0.46 0.48 310-1101E 40 310-1201E 50'))
    assert wedges[1][-1].material == eks.UV_FS

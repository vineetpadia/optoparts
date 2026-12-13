from optoparts.importers.knight_catalog import parts, parse


def test_stock_tables(tmp_path):
    pdf = tmp_path / 'knight' / 'KO.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/KO.pdf')
    pages = [''] * 69
    pages[17] = 'LBV0806-AV2 8 6 £10'
    pages[26] = '480DIB12 480 45 10 12.5 £33 $44  515DIJ50 514.5 75 10 50 £45'
    pages[32] = '350FDC 305 396 350 324 357 340 1.1 £15.75 £18.65 £29.95'
    pages[39] = 'FNG0113 0.1 79 0.6 12.5 NG11 £11.90'
    pages[58] = 'WQK4025 Uncoated 25 40 6 £23.50'
    pages[65] = 'PTK0500 Uncoated 5 5 N-BK7 or equivalent £22.45'
    pages[68] = 'BGF1006 450 700 33 67 6.5 10 1 £11.65'
    pdf.with_suffix('.pdf.txt').write_text('\f'.join(pages))
    records = {p.part_number: p for p in parts(pdf)}
    assert len(records) == 9
    assert all(p.vendor == 'knight' and p.offer is None for p in records.values())
    assert records['480DIB12'].sources[0].url.endswith('#page=27')
    assert records['515DIJ50'].component.center_wavelength_nm == 514.5
    assert records['350FDC12'].component.diameter_mm == 12.5
    assert records['350FDC25'].component.wavelength_range_nm == (305, 396)
    assert records['350FDC50'].component.width_mm == 50
    assert records['FNG0113'].component.optical_density == 0.1
    assert records['WQK4025'].component.length_mm == 40
    assert records['PTK0500'].component.subtype == 'right-angle'
    assert records['BGF1006'].component.attributes['transmission_%'] == 67


def test_skip_conflicting_band_edges():
    assert not list(parse(30, '320FCS5050', '245 320 320 UG5 50 50 3'))

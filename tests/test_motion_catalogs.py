from optoparts.importers.motion_catalogs import parts, pi_rows, standa_rows


def test_pi_stacked_models_and_travel():
    rows = dict(pi_rows('''M-403.1PD  M-403.1DG  Unit  Tolerance
M-403.2PD  M-403.2DG
Travel range  25 / 50  25 / 50  mm
Accessories: M-403.9DG
M-403.xx  Unit
'''))
    assert len(rows) == 4
    assert rows['M-403.2DG']['travel range (mm)'] == '50'
    assert rows['M-403.1PD']['travel range (mm)'] == '25'


def test_standa_order_block():
    text = '''8MT200-000 Motorized Translation Stage with motor
ORDERING INFORMATION
8MT200-100 Motorized Translation Stage with stepper motor 4247
8MT200-100DCE Motorized Translation Stage with DC motor DCE336548
Recommended Controllers 8-0123'''
    assert [r[0] for r in standa_rows(198, text)] == ['8MT200-100', '8MT200-100DCE']
    assert not list(standa_rows(10, 'Model  Units  8MTLHP300XY-LEN4-XXX'))


def test_pdf_pages_and_deduplication(tmp_path):
    vendor = tmp_path / 'standa'
    vendor.mkdir()
    pdf = vendor / 'stages.pdf'
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/stages.pdf')
    table = 'Model  Units  8MTL165-200-LEN4  8MTL165-300-LEN4\nTravel range  mm  200  300'
    pdf.with_suffix('.pdf.txt').write_text('8MTL165 series\f' + table + '\f' + table)
    a, b = parts(tmp_path)
    assert a.category == 'optomechanics' and a.offer is None
    assert a.sources[0].url.endswith('#page=2')
    assert b.component.attributes['travel_range_mm'] == '300'

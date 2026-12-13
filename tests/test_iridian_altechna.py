import runpy
from pathlib import Path

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
imp = runpy.run_path(str(ROOT / 'scripts/import_iridian_altechna.py'))


def test_notch_columns_and_no_aliases():
    text = '''Iridian Notch Filter Catalogue
    632.8 ZX000283 25 $805.00 ZX000415 16 $995.00
    Part Number PN-ZX000283 Part Number PN-ZX000415
    650 ZX000285 26 $805.00 ZXxxxxxx 17 $1,085.00'''
    standard, narrow = imp['iridian'](1, text)
    assert standard[0] == 'ZX000283' and standard[-1]['bandwidth_nm'] == 25
    assert narrow[0] == 'ZX000415' and narrow[-1]['bandwidth_nm'] == 16
    assert narrow[-1]['center_wavelength_nm'] == 632.8
    assert not list(imp['iridian'](2, 'FAM Channel PCR 505nm DLP'))


def test_waveplate_blank_column_and_literal_id():
    line = '266'.ljust(62) + '2-CPW-TSO-L2-0266                 2-CPW-T4O-L4-0266-W'
    half, quarter = imp['altechna'](15, line)
    assert half[-1]['diameter_mm'] == quarter[-1]['diameter_mm'] == 25.4
    assert quarter[0] == '2-CPW-T4O-L4-0266-W'
    assert quarter[-1]['attributes']['retardation'] == 'lambda/4'


def test_saved_specs_and_provenance():
    records = {}
    for vendor in ('iridian', 'altechna'):
        for path in (ROOT / 'data/parts' / vendor).glob('*.json'):
            part = Part.model_validate_json(path.read_text())
            assert part.vendor == vendor and part.offer is None
            assert part.sources[0].kind == 'catalog-pdf'
            assert part.sources[0].url.endswith(f'#page={part.checks["pdf_page"]}')
            records[part.part_number] = part.component
    assert records['CSS000003'].cut_wavelength_nm == 850
    assert records['CSS000004'].attributes['OD_600-1050_nm'] == 4
    assert records['ZX000421'].bandwidth_nm == 36
    assert records['1-OS-2-0254-5-[1B45]'].attributes['reflectance_p_%'] == '>99.0'
    assert records['2-HPCB-B-0254'].wavelength_range_nm == (510, 550)
    assert records['PXP-18-CL-0343'].attributes['configuration'].endswith('compensating window')
    assert records['FBE-5-0515-0532'].wavelength_range_nm == (515, 532)
    assert 'FBE-5X-0515-0532' not in records
    assert records['VBE-2X-8X-0515-0532-B-2M'].attributes['max_input_beam_diameter_7x_mm'] == 2.25

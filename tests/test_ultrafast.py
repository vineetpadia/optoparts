import runpy
from pathlib import Path

from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
imp = runpy.run_path(str(ROOT / 'scripts/import_ultrafast.py'))


def test_ufi_design_keeps_suffix_and_distinct_angles():
    text = '''BROAD-BAND DOUBLE-ANGLE DISPERSIVE MIRROR PC 120_RC2
    Details Spectral category VIS
    Description of the design 450 nm
    range low end
    Type Mirror 675 nm
    range high end
    Central wavelength 562 nm
    Angle of Incidence in degrees 5 Nominal GDD -30 fs2 *
    Second angle of incidence 19 Nominal GDD maximum deviation 5 fs2'''
    row, = imp['ufi_rows'](27, text)
    assert row[0] == 'PC 120_RC2'
    assert row[-1] == dict(center_wavelength_nm=562, wavelength_range_nm=(450, 675),
                           attributes={'AOI_deg': '5', 'second_AOI_deg': 19, 'nominal_GDD_fs2': -30})
    row, = imp['ufi_rows'](27, text + '\nSecond working range low end')
    assert 'wavelength_range_nm' not in row[-1]


def test_skip_duplicate_designs(tmp_path):
    pdf = tmp_path / 'example.pdf'
    page = 'HIGH DISPERSIVE MIRROR HD 73\nDetails Central wavelength 1000 nm'
    pdf.with_suffix('.pdf.txt').write_text('\f' * 150 + page + '\f' + page.replace('1000', '1100'))
    assert not list(imp['parts'](pdf, imp['ufi_rows']))


def test_layertec_two_columns_item_not_coating():
    text = '\n'.join(a.ljust(100) + b for a, b in [
        ('Pump Mirror 5°', 'Turning Mirror 45°'),
        ('S2: Coating 140872', 'Coating 139693'),
        ('Item # Price', 'Item # Price'),
        ('Ø 12.7 | t 6.35 | CC 38 R2 5/ 1 x 0.04 142340 195 €',
         '25 × 25 mm | t 6.35 mm K2 5/ 3 x 0.04 141876 174 €')])
    left, right = imp['layer_rows'](104, text)
    assert left[:3] == ('142340', 'catalog-mirror', 'pump-mirror')
    assert left[-1]['diameter_mm'] == 12.7
    assert left[-1]['attributes']['CC_mm'] == 38
    assert right[0] == '141876' and right[2] == 'turning-mirror'
    assert right[-1]['width_mm'] == right[-1]['height_mm'] == 25
    assert not list(imp['layer_rows'](104, text.replace('Item #', 'Coating')))


def test_catalog_evidence():
    for path, count in [(imp['UFI'], 256), (imp['LAYER'], 186)]:
        pdf = imp['ROOT'] / path
        layout = pdf.with_suffix('.pdf.txt')
        pages = layout.read_text().split('\f') if layout.exists() else None
        files = list((ROOT / 'data/parts' / pdf.parent.name).glob('*.json'))
        assert len(files) == count
        for file in files:
            part = Part.model_validate_json(file.read_text())
            page = part.checks['pdf_page']
            assert part.offer is None and part.component is not None
            assert part.id == f'{pdf.parent.name}:{part.part_number}'
            assert part.sources[0].url.endswith(f'#page={page}')
            if pages:
                assert part.part_number in ' '.join(pages[page - 1].split())

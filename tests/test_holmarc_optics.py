import runpy
from pathlib import Path

from optoparts.schema import Part

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/import_holmarc_optics.py'))
rows = module['rows']


def test_optical_tables():
    lens = list(rows('HO-PVL12.5-02 HO-PVL12.5-02C HO-PVL12.5-02B 12.5 -25'))
    assert len(lens) == 3
    assert lens[1][3]['efl_mm'] == -25
    assert lens[2][3]['attributes']['coating'] == 'Broadband AR'
    window = list(rows('HO-WRS-10-1 HO-WRSC-10-1 HO-WRSB-10-1 10 x 20 5 1 Fused Silica'))
    assert window[0][3]['height_mm'] == 20
    assert window[0][3]['material'] == 'Fused Silica'
    nd = list(rows('HO-NDR-25-0.1 HO-NDR-25M-0.1 25 0.1'))
    assert nd[1][3]['attributes']['mounted']
    assert nd[0][3]['optical_density'] == 0.1
    splitters = list(rows('HO-MPSBS-25A 25 4 30 / 70 HO-MPCBS-25A 25 4 30 / 70'))
    assert splitters[0][3]['width_mm'] == splitters[1][3]['diameter_mm'] == 25
    assert splitters[1][3]['attributes']['T_%'] == 70
    plates = list(rows('HO-WZH-10M-355 HO-WZH-22M-355 355 HO-WZQ-10M-355 HO-WZQ-22M-355 355'))
    assert len(plates) == 4
    assert plates[-1][3]['attributes']['retardance_waves'] == 0.25


def test_no_inferred_or_mismatched_codes():
    for line in ('HO-PVL12.5-02 HO-PVL12.5-02B 12.5 -25',
                 'HO-PVL12.5-02 HO-PVL12.5-02C HO-PVL12.5-02B 12.5 25',
                 'HO-MPSBS-50C 55 6 70 / 30', 'HO-WMH-25M 30 mm 22 mm',
                 'Model No: HO-ED-INT-14A', 'HO-NDA-25-0.1 HO-NDA-25M-0.1 25 0.2'):
        assert not list(rows(line))


def test_spec_only_provenance(tmp_path):
    pdf = tmp_path / 'holmarc' / 'Research_Tools.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/catalog.pdf')
    pdf.with_suffix('.pdf.txt').write_text('\f' * 139 + 'HO-PCMA-25 Φ25 6\nHO-PCMA-25 Φ25 6')
    part, = module['parts'](pdf)
    assert part.id == 'holmarc:HO-PCMA-25'
    assert part.offer is None and part.component.thickness_mm == 6
    assert part.sources[0].url.endswith('#page=140')
    assert Part.model_validate_json(part.model_dump_json()) == part

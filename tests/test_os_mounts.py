from collections import Counter

from optoparts.importers._os_mounts import parts


def test_holder_tables(tmp_path):
    root = tmp_path / 'optosigma'
    root.mkdir()
    counts = {'Mirror-Holders.pdf': 126, 'Specialized-Holders.pdf': 171, 'Lens-Holders.pdf': 61}
    for name in counts:
        (root / name).touch()
        (root / f'{name}.url').write_text(f'https://example.org/{name}')
    rows = list(parts(root))
    assert Counter(p.sources[0].note.split(',')[0] for p in rows) == counts
    assert len({p.id.casefold() for p in rows}) == len(rows)
    for p in rows:
        assert p.category == 'optomechanics' and p.offer is None
        page = p.checks['pdf_page']
        assert p.sources[0].url.endswith(f"{p.sources[0].note.split(',')[0]}#page={page}")
        if 'Lens-Holders.pdf' in p.sources[0].url:
            assert not p.part_number.startswith(('LHF-', 'RR-', 'DR-'))
    specs = {p.part_number: p.component for p in rows}
    assert specs['MHG-MP100-NL'].attributes['alternate_optic_diameter_mm'] == 101.6
    assert specs['MHI-25.4'].clear_aperture_mm == 23
    assert specs['MKAD-19.05'].attributes['optic_diameter_mm'] == 19.1
    assert specs['MHA-130SA'].attributes['optic_thickness_min_mm'] == 7
    assert specs['BSHL-50.8BP-45UU'].attributes['incidence_deg'] == 45
    assert specs['LHG-20'].clear_aperture_mm == 17.5
    assert specs['TLH-25.4-DRi'].clear_aperture_mm == 22.4
    assert specs['ALHN-25.4-5RO'].attributes['mount'] == 'Post'
    assert specs['SLH-120'].attributes['optic_diameter_max_mm'] == 110
    assert specs['GTPC-ADP38-49'].attributes['optic_thickness_max_mm'] == 48.9
    assert specs['PA-5HEL'].clear_aperture_mm == .005
    assert specs['IDC-009'].attributes['blade_count'] == 14
    assert specs['NDWH-15WRO'].attributes['filter_capacity'] == 12
    assert specs['MFH-250'].attributes['jacket_diameter_min_um'] == 150
    assert specs['FOP-2DM-SMA'].attributes['connector'] == 'SMA'

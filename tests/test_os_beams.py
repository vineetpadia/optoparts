from collections import Counter

from optoparts.importers._os_beams import parts


def test_beam_tables(tmp_path):
    root = tmp_path / 'optosigma'
    root.mkdir()
    for name in ('Beamsplitters', 'Prisms', 'Polarizers', 'Beam-Expanders'):
        (root / f'{name}.pdf').touch()
        (root / f'{name}.pdf.url').write_text(f'https://example.org/{name}.pdf')
    rows = list(parts(root))
    by_sku = {p.part_number: p for p in rows}
    assert len(rows) == len(by_sku) == 315
    assert Counter(p.category for p in rows) == {
        'beamsplitter': 132, 'polarizer': 70, 'prism': 50, 'catalog-lens': 63,
    }
    for row in rows:
        assert row.offer is None
        assert row.sources[0].url.endswith(f"#page={row.checks['pdf_page']}")
    assert by_sku['NPCH-05-6328'].component.center_wavelength_nm == 632.8
    assert by_sku['CSMH-12.7-405'].component.width_mm == 12.7
    assert by_sku['PSMH-50C08-10W-308/355'].component.wavelength_range_nm == (308, 355)
    assert by_sku['DOP-25-4M'].component.length_mm == 105.5
    glan = by_sku['GLPB2-15-38.6SN-2/3']
    assert glan.sources[0].url.endswith('Polarizers.pdf#page=12')
    assert glan.component.wavelength_range_nm == (200, 270)
    assert glan.component.length_mm == 38.6
    assert by_sku['LBED-10'].component.wavelength_range_nm == (440, 700)
    assert by_sku['BE-10600-4'].component.attributes['expansion_ratio'] == 4

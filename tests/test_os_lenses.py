from collections import Counter

from optoparts.importers._os_lenses import parts


def test_lens_tables(tmp_path):
    root = tmp_path / 'optosigma'
    root.mkdir()
    for name in ('Lenses', 'Achromatic-Lenses', 'Focusing-Lenses', 'Objective-Lenses'):
        (root / f'{name}.pdf').touch()
        (root / f'{name}.pdf.url').write_text(f'https://example.org/{name}.pdf')
    rows = list(parts(root))
    by_sku = {p.part_number: p for p in rows}
    assert len(rows) == len(by_sku) == 2136
    assert Counter(p.category for p in rows) == {
        'cylindrical-lens': 1112, 'catalog-lens': 905, 'objective': 56, 'asphere': 57,
        'window': 3, 'optomechanics': 3,
    }
    for row in rows:
        assert row.offer is None
        assert row.sources[0].url.endswith(f"#page={row.checks['pdf_page']}")

    # Asymmetric grids: BK7 and silica differ even for the same footprint.
    c = by_sku['CLB-2030-100NIR1'].component
    assert (c.width_mm, c.height_mm, c.efl_mm) == (30, 20, -100)
    assert c.wavelength_range_nm == (633, 1064)
    assert 'CLSQ-2030-100N' not in by_sku
    assert 'CLB-20100-250P' not in by_sku
    assert by_sku['CLSQ-20100-250P'].checks['pdf_page'] == 41
    assert 'CLSQ-20100-250PM' not in by_sku
    assert by_sku['CLB-30100-200PIR2'].component.wavelength_range_nm == (750, 1550)
    assert 'CLB-30100-250P' not in by_sku
    assert by_sku['S-SLB-10B-10NM'].component.efl_mm == -9.7
    assert by_sku['MS-05-2.8P3'].component.efl_mm == 2.78
    assert by_sku['AGL-20-GA-15P'].component.attributes['NA'] == .61
    assert by_sku['AGL-20-EA-15P'].component.attributes['NA'] == .55
    assert by_sku['SLZS2-19-50.8PCO2'].component.diameter_mm == 19.05
    assert by_sku['DL-25-50NM'].component.efl_mm == -49.94
    assert by_sku['DLB-50-80PM'].component.efl_mm == 81
    assert by_sku['S-DLB-30-60PM'].checks['pdf_page'] == 7
    assert by_sku['CDL-1515-25PM'].sources[0].url.endswith('Achromatic-Lenses.pdf#page=8')
    assert by_sku['PAL-50-NUV-HR-LC11-A'].component.attributes['working_distance_mm'] == 9.89
    assert by_sku['OBLR-40A'].component.wavelength_range_nm == (350, 7000)
    assert by_sku['PFL-50-UV/NUV-AG-A'].sources[0].url.endswith('Objective-Lenses.pdf#page=9')
    assert by_sku['HFDLSQ-50-200PF1'].component.efl_mm == 199.6
    assert by_sku['fθ-100-355THG'].component.center_wavelength_nm == 355

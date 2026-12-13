from optoparts.importers.hamamatsu_catalog import rows, specs


def test_type_column_preserves_suffixes_and_rejects_graph_labels():
    page = '''
    S1336-18BQ* 190 to 1100 0.12
    S14645-02F*3   850 to 950
    S10141-1107S-01 2048 × 122 107
    S8664-55/-1010
    G12180-003A
                                    S2045
    '''
    assert list(rows(page, 'S')) == [
        ('S1336-18BQ', '190 to 1100 0.12'),
        ('S14645-02F', '850 to 950'),
        ('S10141-1107S-01', '2048 × 122 107'),
    ]


def test_detector_units_and_merged_cells():
    apd = specs('ɸ0.2 400 to 1000 120', 'apd', 'Si', 16)
    assert apd['wavelength_range_nm'] == (400, 1000)
    assert apd['attributes']['photosensitive_diameter_mm'] == 0.2
    assert 'diameter_mm' not in apd
    ir = specs('TE-cooled ϕ1 0.9 to 1.87', 'photodiode', 'InGaAs', 7)
    assert ir['wavelength_range_nm'] == (900, 1870)
    assert 'wavelength_range_nm' not in specs('ϕ2 13', 'photodiode', 'InGaAs', 7)
    assert 'wavelength_range_nm' not in specs('Green 480 to 600', 'photodiode', 'Si', 33)


def test_ccd_pixel_size_not_confused_with_resolution():
    info = specs('14 × 500 2048 × 1 15', 'ccd', None, 19)
    assert info['attributes'] == {'effective_pixels_horizontal': 2048, 'effective_pixels_vertical': 1}

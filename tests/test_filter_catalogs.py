from optoparts.importers.filter_catalogs import parts


def test_filter_catalogs(tmp_path):
    for vendor, text in {
        'chroma': 'ET Series\fAT350/50x V2   ZET405/488m   ET500lp\fET500lp',
        'semrock': ('FF01-392/21-25   FF01-387/480-25  Di02-R532-25x36 '
                    'LP02-785RE   LP02-785RE-25   FITC-B-Basic-000'),
        'midopt': ('Example: BP470-27\nBP470   Blue Bandpass   425-495 • •\n'
                   'LP190 Sapphire Protective Window 250-2300 •\n'
                   'ND030 Absorptive 50% Avg. Transmission 425-675 • •\n'
                   'DB475/850 Blue + 850nm NIR 460-490, 830-870 • •'),
    }.items():
        folder = tmp_path / vendor
        folder.mkdir()
        (folder / 'guide.pdf').touch()
        (folder / 'guide.pdf.url').write_text('https://example.org/guide.pdf')
        (folder / 'guide.pdf.txt').write_text(text)

    records = list(parts(tmp_path))
    assert len(records) == 10
    assert all(p.category == 'filter' and p.offer is None for p in records)
    assert records[0].sources[0].url.endswith('#page=2')
    specs = {p.part_number: p.component for p in records}
    assert specs['AT350/50x V2'].bandwidth_nm == 50
    assert specs['ET500lp'].cut_wavelength_nm == 500
    assert specs['ZET405/488m'].subtype == specs['FF01-387/480-25'].subtype == 'multiband'
    assert specs['FF01-392/21-25'].center_wavelength_nm == 392
    assert specs['Di02-R532-25x36'].subtype == 'dichroic'
    assert specs['LP02-785RE-25'].diameter_mm == 25
    assert specs['BP470'].wavelength_range_nm == (425, 495)
    assert specs['ND030'].optical_density == 0.3
    assert specs['DB475/850'].wavelength_range_nm is None

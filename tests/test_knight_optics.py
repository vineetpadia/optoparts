from optoparts.importers import knight_optics as ko


def catalog(tmp_path, monkeypatch, pages):
    monkeypatch.setattr(ko.store, 'PARTS_DIR', tmp_path / 'parts')
    pdf = tmp_path / 'knight' / 'stock.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/stock.pdf')
    pdf.with_suffix('.pdf.txt').write_text('\f'.join(pages.get(i, '') for i in range(1, 54)))
    return pdf


def test_lenses(tmp_path, monkeypatch):
    pdf = catalog(tmp_path, monkeypatch, {
        15: 'LDB0504 5 4 3.1 3.3 3.6 2.7 £29.45 $41.23',
        16: 'LAQ0202 2 1.09 3 2 1.87 0.5 H-ZLaF52 £39.55 $55.37',
        19: 'LNQ1006-AV2* 10 6 BK7 or equivalent £18.95 $26.53',
        20: 'LCC2550\nLCC4025\nPlanoconcave Planoconvex -25 40 25 25 50 £34.45 £22.45 $48.23 $31.43',
        21: 'LFQ0315 3 15. dia 15x15 0.1 2 £48.45 $67.83'})
    doublet, asphere, negative, rect, round_, fresnel = ko.parts(pdf)
    assert doublet.category == 'catalog-lens' and doublet.lens is None
    assert doublet.component.attributes['bfl_mm'] == 3.1
    assert doublet.offer is None and doublet.sources[0].url.endswith('#page=15')
    assert doublet.checks['historical_price'] == dict(currency='USD', edition='2022/2023', unit_price=41.23)
    assert asphere.category == 'asphere' and asphere.component.attributes['NA'] == 0.5
    assert negative.part_number == 'LNQ1006-AV2' and negative.component.efl_mm == -10
    assert rect.category == 'cylindrical-lens' and rect.component.length_mm == 50
    assert round_.component.diameter_mm == 25 and round_.checks['historical_price']['unit_price'] == 31.43
    assert fresnel.component.clear_aperture_mm == 15


def test_mirrors(tmp_path, monkeypatch):
    pdf = catalog(tmp_path, monkeypatch, {
        47: 'MGE4022 450-650 Enh/Ali (94% visible) 40 3 £9.90 $13.86 € 12.38 '
            'MGD1001 450-700 Dielectric (99% visible) 10 10 1.1 £13.45 $18.83',
        48: 'MEG1322 750-FAR IR Gold (97%@750-FAR IR) 12.5 3 £15.45 $21.63',
        52: 'MCQ1625 16 25 32 £22.45 $31.43',
        53: 'MLG0700 450-650 Enh/Ali (94% visible) 7 9.9 3 £15.00 $21.00'})
    first, second, gold, concave, ellipse = ko.parts(pdf)
    assert first.category == 'catalog-mirror' and first.mirror is None
    assert first.component.wavelength_range_nm == (450, 650)
    assert second.component.width_mm == 10 and second.checks['historical_price']['unit_price'] == 18.83
    assert gold.component.wavelength_range_nm is None
    assert concave.component.attributes['radius_mm'] == 32
    assert ellipse.component.attributes['major_axis_mm'] == 9.9


def test_skip_case_collisions_and_conflicts(tmp_path, monkeypatch):
    pdf = catalog(tmp_path, monkeypatch, {18: 'LBV0806 8 6 £13.95 $19.53\n'
        'LBV1006 10 6 £13.95 $19.53\nLBV1006 11 6 £13.95 $19.53'})
    existing = ko.store.PARTS_DIR / 'knight' / 'lbv0806.json'
    existing.parent.mkdir(parents=True)
    existing.write_text('storefront')
    assert not list(ko.parts(pdf))
    assert existing.read_text() == 'storefront'

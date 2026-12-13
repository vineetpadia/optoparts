from optoparts.importers.eksma_windows import parse


def rows(page, text):
    return {p.part_number: p for p in parse('\f' * (page - 1) + text)}


def test_metric_english_and_material_columns():
    parts = rows(14, '40.0 38.1 6.0 λ/10 30 arcsec 220-0462 56 220-1462 80\n'
                     '15.0 20.0 3.0 225-0123 45 225-1123 78')
    assert len(parts) == 6
    assert parts['220-0462M'].component.material == 'BK7'
    assert parts['220-0462M'].component.diameter_mm == 40
    uv = parts['220-1462E']
    assert uv.component.diameter_mm == 38.1
    assert uv.offer.unit_price == 80 and uv.offer.currency == 'EUR'
    assert uv.offer.retrieved_at.date().isoformat() == '2022-05-10'
    assert uv.offer.in_stock is None
    assert parts['225-1123'].component.length_mm == 20


def test_thin_and_flat():
    assert rows(13, '12.5 12.7 1.0 λ/10 30 arcsec 226-1111 60')['226-1111E'].component.thickness_mm == 1
    assert rows(15, '25.0 25.4 8.0 230-1208 123')['230-1208M'].component.subtype == 'optical-flat'


def test_ir_side_by_side_and_exclusions():
    parts = rows(82, '12.7 2.0 560-6120 55     12.7 2.0 560-6122 85')
    assert parts['560-6120'].coating.kind == 'uncoated'
    assert parts['560-6122'].coating.kind == 'AR'
    assert rows(78, '25.4 1.0 UV grade CaF2 530-6251 80')['530-6251'].component.attributes['grade'] == 'UV'
    assert not rows(83, '12.7 25.4 561-6122 125')
    assert not rows(79, '12.7 25 plano-convex 541-7105 89')
    assert not rows(85, '25.4 3.0 580-6023 99')

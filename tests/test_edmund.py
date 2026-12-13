"""Edmund catalog importer: tests on small synthetic catalog text (no PDFs needed)."""
import pytest

from optoparts.importers import edmund as E
from optoparts.importers.base import Skip
from optoparts.schema import Part

# left page of a two-page spread: specs, uncoated and MgF2 variants (main catalog layout)
LEFT = """\
TECHSPEC Plano-Convex (PCX) Lenses
  5.0   5.0   3.96  1.87  1.00   4.02  N-LaSF44   #45-227   $40.25   $36.25   #45-228   $48.00   $43.00
  6.0  12.0  10.94  1.60  0.83   6.20  N-BK7      #32-471   $29.50   $26.50   #32-472   $37.00   $33.25
 15.0 200.0 197.89  3.20  2.93 103.36  N-BK7      *         –        –        #14-375   $40.50   $36.25
 25.4  25.4  21.48  7.00  2.43  19.93  N-SF11     #49-847   $35.00   $31.50   #49-862   $42.75   $38.25
"""
# facing page: three BBAR variants sharing a price pair, then three extended BBAR variants
RIGHT = """\
TECHSPEC Plano-Convex (PCX) Lenses
#47-868  #48-709  #67-453  $53.50  $48.00  #88-629  #47-857  #88-788  $56.00  $50.50
#47-869  #48-711  #67-455  $53.00  $47.75  #88-631  #47-858  #88-790  $55.50  $50.00
*        *        *        –       –       *        *        *        –       –
#62-569  #62-584  #67-560  $49.75  $44.75  *        #62-599  *       $56.50  $50.50
"""

CAT = E.CATALOGS["main"]
PCX = E.Table("main", "TECHSPEC® Plano-Convex (PCX) Lenses", "1747", (E.Ref(12),), "plano-convex",
              E.SINGLET, None, (E.G(2, "uncoated"), E.G(2, "MgF2")), (1, 10),
              cont=((E.Ref(12), E.Ref(13), E.STD_BBAR),))


def pages(**texts):
    return lambda p: E.rows_from_layout(texts[f"p{p}"])


def listings(table=PCX, **texts):
    return E.table_listings(table, CAT, pages(**texts))


def by_stock(ls):
    out = {}
    for li in ls:
        out.setdefault(li.stock, []).append(li)
    return out


def test_parse_row_singlet_with_unavailable_slot():
    row = E.rows_from_layout(LEFT)[3][1]
    pr = E.parse_row(row, E.SINGLET, True, (E.G(2, "uncoated"), E.G(2, "MgF2")))
    assert pr.values == {"dia": 15.0, "efl": 200.0, "bfl": 197.89, "ct": 3.2, "et": 2.93, "r1": 103.36}
    assert pr.glass == "N-BK7"
    assert [(s.coating, st, pr_) for s, st, pr_ in pr.slots] == [
        ("uncoated", None, None), ("MgF2", "14-375", [40.5, 36.25])]


def test_parse_row_rejects_wrong_layout():
    row = E.rows_from_layout(LEFT)[1][1]
    with pytest.raises(E.RowError):
        E.parse_row(row, E.SINGLET + ("r2",), True, (E.G(2, "uncoated"), E.G(2, "MgF2")))
    with pytest.raises(E.RowError):  # one stock/price group too few declared
        E.parse_row(row, E.SINGLET, True, (E.G(2, "uncoated"),))


def test_parse_row_ignores_chart_ticks_left_of_table_but_not_close_numbers():
    groups = (E.G(1, "uncoated"),)
    far = E.rows_from_layout("80                          12.7 12.7 11.45 3.00 1.83 17.81 #39-519 $238.00")[0][1]
    assert E.parse_row(far, E.SINGLET, False, groups).values["dia"] == 12.7
    near = E.rows_from_layout("80 12.7 12.7 11.45 3.00 1.83 17.81 #39-519 $238.00")[0][1]
    with pytest.raises(E.RowError):
        E.parse_row(near, E.SINGLET, False, groups)
    # a dash inside a chart label is not the start of the stock columns
    lab = E.rows_from_layout("350 - 700nm                 12.70 125.16 124.13 1.5 1.15 57.38 #22-636 $109.00")[0][1]
    assert E.parse_row(lab, E.SINGLET, False, groups).slots[0][1] == "22-636"


def test_parse_row_doublet_flat_surface_and_glass_pair():
    row = E.rows_from_layout("6.25 -7.5 -9.90 1.00 3.00 4.98 -4.55 4.55 ∞ N-BaF10/N-SF10 #62-472 $75.50 "
                             "$64.00 * – –")[0][1]
    pr = E.parse_row(row, E.DOUBLET, True, (E.G(2, "MgF2"), E.G(2, "VIS 0°")))
    assert pr.values["r3"] is None and pr.glass == "N-BaF10/N-SF10"
    assert [st for _, st, _ in pr.slots] == ["62-472", None]


def test_spread_joins_rows_and_creates_one_listing_per_stock_number():
    ls = listings(p12=LEFT, p13=RIGHT)
    d = by_stock(ls)
    # 7 stock numbers on the left, 6 + 6 + 0 + 4 on the right
    assert len(d) == 7 + 16
    li = d["88-788"][0]
    assert li.slot.coating == "YAG-BBAR" and li.prices == [56.0, 50.5] and li.page == 13
    assert li.values["efl"] == 5.0 and li.glass == "N-LaSF44"  # inherited from the facing row
    assert d["62-599"][0].values["dia"] == 25.4


def test_spread_rows_with_different_pitch_are_matched():
    rows_r = [(y * 1.03 + 2, t) for y, t in E.rows_from_layout(RIGHT)]
    ls = E.table_listings(PCX, CAT, lambda p: E.rows_from_layout(LEFT) if p == 12 else rows_r)
    assert by_stock(ls)["62-599"][0].values["dia"] == 25.4


def test_make_part_verifies_and_builds_offer():
    d = by_stock(listings(p12=LEFT, p13=RIGHT))
    p = E.make_part("45-227", d["45-227"])
    assert isinstance(p, Part) and p.id == "edmund:45-227" and p.vendor == "edmund"
    assert p.offer.unit_price == 40.25 and p.offer.currency == "USD" and p.offer.buyable
    assert [(t.min_quantity, t.unit_price) for t in p.offer.tiers] == [(1, 40.25), (10, 36.25)]
    assert p.offer.in_stock is None and p.offer.retrieved_at == CAT.created
    assert p.offer.url == "https://www.edmundoptics.com/1747"
    assert p.sources[0].kind == "catalog-pdf" and "Main Catalog, page 12" in p.sources[0].note
    assert p.lens.lens_type == "plano-convex" and p.lens.surfaces[0].radius_mm == 4.02
    assert p.lens.surfaces[1].radius_mm is None and p.lens.materials == ["N-LASF44"]
    c = p.checks["prescription"]
    assert c["passed"] and c["efl_error_pct"] < 1.5 and c["bfl_error_mm"] < 0.3
    assert c["edge_thickness_stated_mm"] == 1.0
    assert p.coating.kind == "uncoated"
    q = E.make_part("88-788", d["88-788"])
    assert q.coating.text.startswith("YAG-BBAR") and q.offer.unit_price == 56.0


def test_no_price_and_unverifiable_rows_are_skipped():
    d = by_stock(listings(p12=LEFT, p13=RIGHT))
    bad = LEFT.replace("19.93  N-SF11", "19.93  N-BK7")   # wrong glass -> EFL not reproduced
    with pytest.raises(Skip, match="EFL"):
        E.make_part("49-847", by_stock(listings(p12=bad, p13=RIGHT))["49-847"])
    bad_et = LEFT.replace("1.87  1.00", "1.87  1.60")      # ET inconsistent with R, CT, Dia
    with pytest.raises(Skip, match="edge thickness"):
        E.make_part("45-227", by_stock(listings(p12=bad_et, p13=RIGHT))["45-227"])
    bad_bfl = LEFT.replace("3.96", "3.20")
    with pytest.raises(Skip, match="BFL"):
        E.make_part("45-227", by_stock(listings(p12=bad_bfl, p13=RIGHT))["45-227"])
    assert E.make_part("14-375", d["14-375"]).offer.unit_price == 40.5


def test_call_for_pricing_row():
    left = "  5.0   5.0   3.96  1.87  1.00   4.02  N-LaSF44   #45-227   –   –   #45-228   $48.00   $43.00\n"
    t = E.Table("main", "X", "1747", (E.Ref(12),), "plano-convex", E.SINGLET, None,
                (E.G(2, "uncoated"), E.G(2, "MgF2")), (1, 10))
    d = by_stock(E.table_listings(t, CAT, pages(p12=left)))
    with pytest.raises(Skip, match="no listed price"):
        E.make_part("45-227", d["45-227"])


def test_skip_table_reports_every_stock_number():
    t = E.Table("main", "Achromats", "1749", (E.Ref(40),), "achromatic-doublet", skip="no R2")
    txt = "3.00 4.50 2.99 3.00 2.48 3.16 7.88 #47-721 $122.00 $98.00 #49-270 $133.00 $107.00 * – –\n"
    ls = E.table_listings(t, CAT, pages(p40=txt))
    assert [li.stock for li in ls] == ["47-721", "49-270"]
    with pytest.raises(Skip, match="no R2"):
        E.make_part("47-721", ls[:1])


def test_concave_flat_annulus_edge_thickness():
    # UV fused silica PCV: stated ET is measured where the concave face ends (flat annulus)
    t = E.Table("main", "PCV", "2029", (E.Ref(37),), "plano-concave", E.SINGLET, "FUSED_SILICA",
                (E.G(2, "uncoated"),), (1, 6))
    txt = "6.0 -9.0 -10.38 2.0 3.00 -4.13 #45-697 $121.00 $97.00\n"
    p = E.make_part("45-697", E.table_listings(t, CAT, pages(p37=txt)))
    assert p.lens.efl_mm == -9.0 and p.lens.surfaces[0].radius_mm == -4.13
    assert "flat annulus" in p.checks["prescription"]["edge_thickness_note"]


def test_achromatic_doublet_verified():
    t = E.Table("main", "NUV", "3189", (E.Ref(44),), "achromatic-doublet", E.DOUBLET, None,
                (E.G(2, "UV-VIS"),), (1, 6), wavelength=405.0)
    txt = "6.25 12.50 10.22 3.50 1.10 3.58 7.56 -5.53 -14.30 N-FK5/F2 #84-327 $143.00 $114.00\n"
    p = E.make_part("84-327", E.table_listings(t, CAT, pages(p44=txt)))
    assert [s.radius_mm for s in p.lens.surfaces] == [7.56, -5.53, -14.30]
    assert p.lens.materials == ["N-FK5", "F2"] and p.lens.design_wavelength_nm == 405.0


def test_asymmetric_biconvex_orientation_chosen_by_bfl():
    t = E.Table("laser", "Best Form", "4353", (E.Ref(83),), "bi-convex",
                ("dia", "efl", "bfl", "ct", "et", "r1", "r2", "na", "fno"), "FUSED_SILICA", (E.G(1, "uncoated"),))
    txt = "12.5 20.0 17.80 4.00 1.66 41.26 11.43 0.31 1.6 #22-563 $95.00\n"
    p = E.make_part("22-563", E.table_listings(t, E.CATALOGS["laser"], pages(p83=txt)))
    c = p.checks["prescription"]
    assert abs(c["bfl_traced_mm"] - 17.80) < 0.3 and p.offer.tiers == []
    assert p.lens.surfaces[0].radius_mm in (41.26, 11.43)


def test_conflicting_listings_are_refused():
    t1 = E.Table("main", "A", "1", (E.Ref(12),), "plano-convex", E.SINGLET, None, (E.G(2, "uncoated"),), (1, 10))
    t2 = E.Table("laser", "B", "1", (E.Ref(12),), "plano-convex", E.SINGLET, None, (E.G(1, "MgF2"),))
    a = E.table_listings(t1, CAT, pages(p12="5.0 5.0 3.96 1.87 1.00 4.02 N-LaSF44 #45-227 $40.25 $36.25\n"))
    b = E.table_listings(t2, E.CATALOGS["laser"], pages(p12="5.0 5.0 3.96 1.87 1.00 4.02 N-LaSF44 #45-227 $41.00\n"))
    with pytest.raises(Skip, match="conflicting"):
        E.make_part("45-227", a + b)


def test_newest_catalog_listing_wins_and_others_are_recorded():
    t1 = E.Table("main", "A", "1", (E.Ref(12),), "plano-convex", E.SINGLET, None, (E.G(2, "uncoated"),), (1, 10))
    t2 = E.Table("laser", "B", "2", (E.Ref(90),), "plano-convex", E.SINGLET, None, (E.G(1, "uncoated"),))
    a = E.table_listings(t1, CAT, pages(p12="5.0 5.0 3.96 1.87 1.00 4.02 N-LaSF44 #45-227 $40.25 $36.25\n"))
    b = E.table_listings(t2, E.CATALOGS["laser"], pages(p90="5.0 5.0 3.96 1.87 1.00 4.02 N-LaSF44 #45-227 $41.00\n"))
    p = E.make_part("45-227", a + b)
    assert p.offer.unit_price == 41.0 and p.offer.retrieved_at == E.CATALOGS["laser"].created
    assert len(p.sources) == 2 and len(p.checks["catalog_listings"]) == 2


def test_segments_split_tables_at_large_gaps():
    txt = LEFT + "\n" * 8 + LEFT
    segs = E.segments(E.rows_from_layout(txt))
    assert [len(s) for s in segs] == [4, 4]


def test_identify_catalog_edition():
    assert E.identify(484, E.parse_pdf_date("D:20251204135859Z")).key == "main"
    assert E.identify(172, E.parse_pdf_date("D:20260213212551Z00'00'")).key == "laser"
    with pytest.raises(ValueError):
        E.identify(484, E.parse_pdf_date("D:20270101000000Z"))


def test_declared_tables_are_consistent():
    for t in E.TABLES:
        assert t.catalog in E.CATALOGS
        if t.skip:
            continue
        assert t.lens_type in E.TYPE_TITLE and t.cols[:3] == ("dia", "efl", "bfl")
        for g in t.groups + tuple(g for _, _, gs in t.cont for g in gs):
            assert g.nprices == len(t.tiers)
            assert all(s.coating in E.COATINGS for s in g.slots)
        if t.glass:
            assert E.materials.resolve(t.glass)

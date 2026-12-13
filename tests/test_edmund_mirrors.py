"""Edmund catalog mirror importer: tests on synthetic word boxes (no PDFs needed)."""
from datetime import datetime, timezone

import pytest

from optoparts.importers import edmund_mirrors as E
from optoparts.importers.base import Skip

MAIN_DATE = datetime(2025, 12, 4, 8, 58, 59, tzinfo=timezone.utc)
LASER_DATE = datetime(2026, 2, 13, 16, 25, 51, tzinfo=timezone.utc)


class FakeCatalog(E.Catalog):
    def __init__(self, key, date, pages):
        super().__init__(key, E.CATALOGS[key][0], None, date)
        self.pages = pages  # page -> (words, text)

    def words(self, page):
        return self.pages[page][0]

    def text(self, page):
        return E.norm(self.pages[page][1])


def W(x, y, text, cw=3.2, h=7.0):
    """A word box with its left edge at x and vertical centre at y."""
    return (x, y - h / 2, x + cw * len(text), y + h / 2, text)


def line(y, *cells):
    """cells: (x, 'text with spaces') -> word boxes (1.2 pt gaps inside a cell)."""
    out = []
    for x, txt in cells:
        for t in txt.split():
            out.append(W(x, y, t))
            x += 3.2 * len(t) + 1.2
    return out


# ---------------------------------------------------------------- spec text parser

def bands(text, **kw):
    return [(b.min_nm, b.max_nm, b.spec) for b in E.parse_spec(text, **kw)]


def test_parse_spec_legend_and_units():
    assert bands("Average Reflectance >85% from 400 - 700nm (0.4 - 0.7µm)") == [(400, 700, "Ravg>85%")]
    assert bands("Average Reflectance >96% from 2000 - 10,000nm (2.0 - 10.0µm)") == [(2000, 10000, "Ravg>96%")]
    assert bands("Average Reflection >96% from 0.40 to 3.0µm") == [(400, 3000, "Ravg>96%")]
    assert bands("Ravg>98% @ 450nm - 12µm") == [(450, 12000, "Ravg>98%")]


def test_parse_spec_laser_line_and_lists():
    dwl = [(1064.0, 1064.0)]
    assert bands("Rabs >99.8% @ DWL", dwl=dwl) == [(1064, 1064, "Rabs>99.8%")]
    lo, hi, spec = bands("Rabs >99.5% @ ± 1% of DWL", dwl=dwl)[0]
    assert (lo, hi) == (1053.36, 1074.64) and spec == "Rabs>99.5%"
    got = bands("Rabs >98% @ 266, 355, 532nm, Rabs >97% @ 1064nm")
    assert [g[:2] for g in got] == [(266, 266), (355, 355), (532, 532), (1064, 1064)]
    assert got[-1][2] == "Rabs>97%"
    # bare design wavelength, AOI not mistaken for a wavelength, '≥' operator, S&P
    got = bands("R(avg) S & P >99.90% @ 1064 @ 45° AOI R(avg) ≥ 99 % @ 1000 – 1100nm @ 45° AOI")
    assert got == [(1064, 1064, "Ravg S&P>99.90% (45°)"), (1000, 1100, "Ravg>=99% (45°)")]
    with pytest.raises(Skip):
        E.parse_spec("Rabs >99.8% @ DWL")  # relative spec without a design wavelength


def test_parse_spec_aoi_only_uses_header_range():
    got = bands("Ravg >98% @ 0 - 45°, all polarizations", default_range=(400, 750))
    assert got == [(400, 750, "Ravg>98% (0-45°, all polarizations)")]
    assert bands("Ravg >98% @ 0 - 45°, all polarizations") == []


def test_parse_dims_and_wavelength_cells():
    assert E.parse_dims("5.0 Dia.") == {"outline": "round", "diameter": 5.0}
    assert E.parse_dims("12.70") == {"outline": "round", "diameter": 12.7}
    assert E.parse_dims("25.0 x 35.0") == {"outline": "rectangular", "width": 25.0, "height": 35.0}
    assert E.parse_dims("10.0 Sq.") == {"outline": "rectangular", "width": 10.0, "height": 10.0}
    assert E.parse_dims("16 x 23†")["height"] == 23.0
    with pytest.raises(Skip):
        E.parse_dims("see website")
    assert E.parse_wls("635 - 670, 1064") == [(635, 670), (1064, 1064)]
    assert E.price("$1,215.00") == 1215.0 and E.price("-") is None


# ---------------------------------------------------------------- table layout -> parts

METAL_TABLE = E.Table(
    "main", 91, "3112", "TECHSPEC® λ/10 First Surface Mirrors", (100, 160), x=(30, 520),
    cols=["dims", "thick", *E.cols3("eal", "pau")],
    groups={"eal": E.metal("enhanced-aluminum"), "pau": E.metal("protected-gold")},
    substrate="Fused Silica", accuracy="λ/10")

METAL_WORDS = (
    line(110, (40, "5.0 Dia."), (80, "1.0"), (110, "#26-094"), (150, "$90.00"), (185, "$72.00"),
         (220, "#26-099"), (260, "$115.00"), (300, "$92.00"))
    + line(120, (36, "25.0 x 35.0"), (80, "5.0"), (110, "#25-546"), (148, "$163.00"), (183, "$131.00"),
           (220, "-"), (262, "-"), (302, "-"))
    + line(130, (40, "50.0 Dia."), (80, "5.0"), (110, "#64-019"), (150, "*"), (186, "-"),
           (220, "#64-033"), (258, "$257.00"), (298, "$205.00"))
    + [(535, 100, 544, 125, "mirrors")]  # rotated section tab in the margin
)
LEGEND = ("Enhanced Aluminum Average Reflectance >95% from 450 - 650nm (0.45 - 0.65µm) "
          "Protected Gold Average Reflectance >96% from 700 - 2,000nm (0.7 - 2.0µm) "
          "Average Reflectance >96% from 2000 - 10,000nm (2.0 - 10.0µm)")


@pytest.fixture
def main_cat():
    cat = FakeCatalog("main", MAIN_DATE, {91: (METAL_WORDS, LEGEND), 89: ([], LEGEND)})
    E._CATS = {"main": cat}
    return cat


def by_stock(listings):
    out = {}
    for L in listings:
        out.setdefault(L.stock, []).append(L)
    return out


def test_table_rows_and_listings(main_cat):
    rows = E.table_rows(METAL_WORDS, METAL_TABLE)
    assert len(rows) == 3 and not any(r.error for r in rows)
    ls = by_stock(E.table_listings(main_cat, METAL_TABLE))
    assert set(ls) == {"26-094", "26-099", "25-546", "64-019", "64-033"}
    assert ls["26-094"][0].price == 90.0 and ls["26-094"][0].tiers == [(6, 72.0)]
    assert "no listed price" in ls["64-019"][0].error


def test_flat_metal_part(main_cat):
    ls = by_stock(E.table_listings(main_cat, METAL_TABLE))
    p = E.build_part(ls["26-094"])
    assert p.id == "edmund:26-094" and p.vendor == "edmund" and p.category == "mirror"
    o = p.offer
    assert o.unit_price == 90.0 and [(t.min_quantity, t.unit_price) for t in o.tiers] == [(6, 72.0)]
    assert o.buyable and o.in_stock is None and o.currency == "USD"
    assert o.retrieved_at == MAIN_DATE and o.url == "https://www.edmundoptics.com/3112"
    assert p.sources[0].kind == "catalog-pdf" and p.sources[0].note == "Edmund Optics 2026 Main Catalog, page 91"
    m = p.mirror
    assert m.shape == "flat" and m.outline == "round" and m.diameter_mm == 5.0 and m.thickness_mm == 1.0
    assert m.substrate == "FUSED_SILICA" and m.surface_accuracy == "λ/10"
    assert p.coating.kind == "enhanced-aluminum"
    assert [(b.min_nm, b.max_nm) for b in p.coating.bands] == [(450, 650)]
    assert p.checks["coating_text_in_text_layer"] is True
    gold = E.build_part(ls["64-033"])
    assert [(b.min_nm, b.max_nm) for b in gold.coating.bands] == [(700, 2000), (2000, 10000)]


def test_rectangular_mirror_uses_diagonal(main_cat):
    p = E.build_part(by_stock(E.table_listings(main_cat, METAL_TABLE))["25-546"])
    m = p.mirror
    assert m.outline == "rectangular" and (m.width_mm, m.height_mm) == (25.0, 35.0)
    assert abs(m.diameter_mm - 43.012) < 1e-3


def test_unpriced_row_skipped(main_cat):
    with pytest.raises(Skip, match="no listed price"):
        E.build_part(by_stock(E.table_listings(main_cat, METAL_TABLE))["64-019"])


CURVED = E.Table("main", 116, "3647", "TECHSPEC® Convex Mirrors", (100, 140), x=(30, 520),
                 cols=["dia", "efl", "roc", "S:pal", "P:pal:1"], shape="concave",
                 groups={"pal": E.metal("protected-aluminum"), "unc": E.G("uncoated", "Uncoated", [], uncoated=True)},
                 substrate="N-BK7")


def curved_listing(cat, efl, roc, table=CURVED, group="pal"):
    words = line(110, (40, "25.4"), (80, efl), (120, roc), (160, "#43-464"), (200, "$54.50"))
    L = E.table_listings(FakeCatalog(cat.key, cat.date, {table.page: (words, LEGEND), 89: ([], LEGEND)}), table)
    for x in L:
        x.group = group
    return L


def test_concave_roc_efl_check(main_cat):
    p = E.build_part(curved_listing(main_cat, "25.0", "50.0"))
    m = p.mirror
    assert m.shape == "concave" and m.roc_mm == 50.0 and m.efl_mm == 25.0
    assert p.checks["roc_vs_efl"]["passed"] is True
    with pytest.raises(Skip, match="ROC inconsistent"):
        E.build_part(curved_listing(main_cat, "25.0", "60.0"))


def test_concave_roc_derived_from_efl_and_convex_sign(main_cat):
    t = E.Table("main", 115, "1752", "Spherical", (100, 140), x=(30, 520), cols=["dia", "efl", "-", "S:pal", "P:pal:1"],
                shape="concave", groups={"pal": E.metal("protected-aluminum")})
    p = E.build_part(curved_listing(main_cat, "100.0", "x", table=t))
    assert p.mirror.roc_mm == 200.0 and "derived" in p.checks["roc_vs_efl"]
    cv = E.Table("main", 116, "3647", "Convex", (100, 140), x=(30, 520), cols=["dia", "efl", "roc", "S:pal", "P:pal:1"],
                 shape="convex", groups={"pal": E.metal("protected-aluminum")})
    p = E.build_part(curved_listing(main_cat, "-12.5", "25", table=cv))
    assert p.mirror.shape == "convex" and p.mirror.roc_mm == 25.0 and p.mirror.efl_mm == -12.5


def test_uncoated_substrate_refused(main_cat):
    with pytest.raises(Skip, match="uncoated"):
        E.build_part(curved_listing(main_cat, "25.0", "50.0", group="unc"))


# ---------------------------------------------------------------- laser-line table, multi-line cells, duplicates

LASER_TABLE = E.Table("laser", 63, "4451", "TECHSPEC® Yb:YAG ZERODUR Laser Line Mirrors", (100, 200), x=(30, 500),
                      cols=["dims", "thick", "spec", "S:a", "P:a:1"],
                      groups={"a": E.ll("45° AOI", [], (45, 45))}, row={"dwl": "1030"}, substrate="ZERODUR")

LASER_WORDS = (
    line(120, (40, "10.00 Dia."), (90, "2.00"), (300, "#26-894"), (350, "$192.00"))
    + line(116, (140, "Rabs > 99.80% @ 1030nm @ 45° AOI"))
    + line(124, (140, "Ravg > 99.5% @ 1020 - 1040nm @ 45° AOI"))
    + line(160, (40, "15.00 Dia."), (90, "3.00"), (300, "#26-895"), (350, "$200.00"))
    + line(156, (140, "Rabs > 99.80% @ 1030nm @ 45° AOI"))
    + line(164, (140, "Ravg > 99.5% @ 1020 - 1040nm @ 45° AOI"))
)


def test_multiline_spec_cells_and_dwl_bands():
    cat = FakeCatalog("laser", LASER_DATE, {63: (LASER_WORDS, "")})
    E._CATS = {"laser": cat}
    ls = by_stock(E.table_listings(cat, LASER_TABLE))
    p = E.build_part(ls["26-894"])
    assert [(b.min_nm, b.max_nm) for b in p.coating.bands] == [(1030, 1030), (1020, 1040)]
    assert p.coating.kind == "dielectric-laser-line" and p.coating.aoi_deg == (45, 45)
    assert p.mirror.diameter_mm == 10.0 and p.mirror.thickness_mm == 2.0
    assert "1030 nm" in p.title


def test_newest_catalog_wins_and_borrows_tiers():
    laser = FakeCatalog("laser", LASER_DATE, {63: (LASER_WORDS, "")})
    main_table = E.Table("main", 104, "4450", "TECHSPEC® Zerodur Substrate Laser Mirrors", (100, 200), x=(30, 500),
                         cols=["dia", "S:w", "P:w:1", "P:w:6"],
                         groups={"w": E.ll("1030nm", [], dwl="1030", dwl_only=True)})
    main = FakeCatalog("main", MAIN_DATE, {104: (line(120, (40, "10"), (100, "#26-894"), (150, "$192.00"),
                                                     (200, "$154.00")), "")})
    E._CATS = {"laser": laser, "main": main}
    listings = E.table_listings(laser, LASER_TABLE)[:1] + E.table_listings(main, main_table)
    p = E.build_part(listings)
    assert p.offer.retrieved_at == LASER_DATE and p.offer.url == "https://www.edmundoptics.com/4451"
    assert [(t.min_quantity, t.unit_price) for t in p.offer.tiers] == [(6, 154.0)]  # same qty-1 price
    assert p.checks["other_listings"][0]["catalog"] == "Main Catalog"
    assert len(p.sources) == 2 and "page 104" in p.sources[1].note


def test_layout_mismatch_is_reported():
    t = E.Table("main", 91, "3112", "x", (100, 160), x=(30, 520), cols=["dims", "thick", "S:a", "P:a:1"],
                groups={"a": E.metal("enhanced-aluminum")})
    words = (line(110, (40, "5.0 Dia."), (80, "1.0"), (110, "#26-094"), (150, "$90.00"))
             + line(120, (40, "6.0 Dia."), (80, "1.0"), (110, "#26-095"), (150, "$91.00"), (250, "$9.00")))
    cat = FakeCatalog("main", MAIN_DATE, {91: (words, "")})
    ls = by_stock(E.table_listings(cat, t))
    assert ls["26-094"][0].error is None
    assert "layout" in ls["26-095"][0].error
    with pytest.raises(Skip, match="layout"):
        E.build_part(ls["26-095"])


def test_every_table_layout_is_consistent():
    for t in E.TABLES:
        assert t.cat in E.CATALOGS
        assert len(set(t.groups)) == len(t.groups)
        for c in t.cols:
            if c.startswith(("S:", "P:")):
                for g in c.split(":")[1].split("+"):
                    assert g in t.groups, (t.tid, c)
        assert any(c.startswith("S:") for c in t.cols), t.tid
        assert t.cols.count("dims") + t.cols.count("dia") + ("dia" in t.row) + any(
            "dia" in g.get("row", {}) for g in t.groups.values()) >= 1, t.tid

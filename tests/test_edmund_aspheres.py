"""Edmund aspheres / cylinder lenses / OAP importer: tests on synthetic rows (no PDFs needed)."""
from dataclasses import replace
from pathlib import Path

import pytest

from optoparts.importers import edmund_aspheres as E
from optoparts.importers.base import Skip
from optoparts.importers.edmund import CATALOGS, rows_from_layout

MAIN, LASER = CATALOGS["main"], CATALOGS["laser"]


def table(catalog, page, name, idx=0):
    return [t for t in E.TABLES if t.catalog == catalog and t.page == page and t.name == name][idx]


def rows(t, *lines):
    """Rows placed inside the table's vertical window (5 pt pitch), x = 5 pt per character."""
    rs = rows_from_layout("\n".join(lines), char_w=5.0, line_h=5.0)
    return [(t.y[0] + 1 + y, [(x + max(t.x[0], 0) + 1, s) for x, s in toks]) for y, toks in rs]


def listings(t, cat, *lines):
    return E.table_listings(replace(t, expect_rows=None), cat, rows(t, *lines))


def parts(ls):
    by = {}
    for li in ls:
        by.setdefault(li.stock, []).append(li)
    return {s: E.make_part(s, l, check_existing=False) for s, l in by.items()}


PREC = table("main", 50, "TECHSPEC® Precision Aspheric Lenses")
PREC_ROW = ("25.0  25.00  0.50  19.54  9.86  5.86  N-SF6  #37-428  $369.00  $332.00  "
            "#16-960  #16-980  #17-000  $399.00  $359.00")


def test_precision_asphere_row():
    ps = parts(listings(PREC, MAIN, PREC_ROW))
    assert set(ps) == {"37-428", "16-960", "16-980", "17-000"}
    p = ps["37-428"]
    assert p.category == "asphere" and p.component.subtype == "precision-asphere"
    assert p.offer.unit_price == 369.0 and [t.min_quantity for t in p.offer.tiers] == [1, 6]
    c = p.component
    assert (c.diameter_mm, c.efl_mm, c.thickness_mm, c.material) == (25.0, 25.0, 9.86, "N-SF6")
    assert c.attributes["bfl_mm"] == 19.54 and c.attributes["NA"] == 0.5
    assert c.wavelength_range_nm is None
    nir = ps["16-980"]
    assert nir.offer.unit_price == 399.0 and nir.component.wavelength_range_nm == (600, 1050)
    assert nir.offer.retrieved_at == MAIN.created
    assert nir.sources[0].kind == "catalog-pdf" and "p.50" in nir.sources[0].note
    assert nir.offer.url.endswith("/4085") and nir.checks["price_source"] == "catalogue"


def test_placeholders_and_layout_mismatch():
    ls = listings(PREC, MAIN, "200.0 300.00 0.33 272.57 41.60 7.82 N-BK7 #15-027 $3,990.00 $3,590.00 * * * – –",
                  "25.0 25.00 0.50 19.54 9.86 N-SF6 #37-999 $369.00 $332.00 #16-961 #16-981 #17-001 $399.00 $359.00")
    ps = {li.stock: li for li in ls}
    assert ps["15-027"].slot.prices == [3990.0, 3590.0]
    assert ps["37-999"].error and ps["16-961"].error          # missing ET column -> whole row refused
    with pytest.raises(Skip):
        E.make_part("37-999", [ps["37-999"]], check_existing=False)


def test_unpriced_slot_is_skipped():
    t = table("main", 64, "TECHSPEC® Illumination Grade PCX Cylinder Lenses")
    ls = listings(t, MAIN, "10.0 x 10.0 25.0 23.02 3.00 1.99 12.92 N-BK7 #25-483 $76.00 * – #25-484 – #25-485 $101.00")
    ps = parts(ls)
    p = ps["25-484"]
    assert p.category == "cylindrical-lens" and p.component.subtype == "plano-convex"
    assert (p.component.height_mm, p.component.length_mm) == (10.0, 10.0)
    assert p.component.wavelength_range_nm == (425, 675)
    assert p.component.attributes["radius_mm"] == 12.92


def test_pcv_and_misprinted_radius():
    t = table("main", 66, "TECHSPEC® Imaging Grade Cylinder Lenses")
    ok = listings(t, MAIN, "25.4 -50.0 -51.98 3.0 6.23 -25.84 PCV #34-622 $117.00 #34-663 #34-683 #34-642 $136.00")
    p = parts(ok)["34-622"]
    assert p.component.subtype == "plano-concave" and p.component.diameter_mm == 25.4
    bad = listings(t, MAIN, "12.7 x 12.7 50.0 23.02 3.0 1.33 12.92 PCX #34-752 $109.00 #34-986 #34-988 #35-010 $130.00")
    with pytest.raises(Skip, match="radius"):
        parts(bad)


def test_oap_rows_and_consistency():
    t = table("main", 111, "TECHSPEC® 100Å Off-Axis Parabolic Mirrors", 3)
    assert t.off_axis_deg == 90
    ls = listings(t, MAIN, "25.4 50.8 25.4 50.8 31.75 17.53 6.35 #35-502 $349.00 $314.00 #35-644 $399.00 $359.00 "
                           "#35-503 $449.00 $405.00 #36-587 $429.00 $385.00",
                  "12.7 50.8 25.4 50.8 19.05 12.3 6.35 #35-483 $199.00 $179.00 #35-489 $229.00 $206.00 N/A – – N/A – –")
    ps = parts(ls)
    assert set(ps) == {"35-502", "35-644", "35-503", "36-587", "35-483", "35-489"}
    p = ps["36-587"]
    assert p.category == "oap-mirror" and p.component.subtype == "90deg"
    a = p.component.attributes
    assert a["parent_focal_length_mm"] == 25.4 and a["reflected_efl_mm"] == 50.8
    assert a["off_axis_angle_deg"] == 90 and a["off_axis_distance_mm"] == 50.8
    assert a["coating"] == "Protected Silver" and p.offer.unit_price == 429.0
    t15 = table("main", 110, "TECHSPEC® 100Å Off-Axis Parabolic Mirrors")
    bad = listings(t15, MAIN, "25.4 655.0 635.0 167.2 9.65 631.95 6.35 #35-540 $299.00 $269.00 "
                              "#35-663 $349.00 $314.00 #35-541 $399.00 $359.00")
    with pytest.raises(Skip, match="parent focal length"):
        E.make_part("35-540", [bad[0]], check_existing=False)


def test_newest_catalog_wins_and_fills_missing_values():
    main_t = table("main", 53, "TECHSPEC® Sapphire Aspheric Lenses")
    laser_t = table("laser", 95, "TECHSPEC® Sapphire Aspheric Lenses")
    ls = listings(main_t, MAIN, "25.00 50.00 0.25 47.66 4.1 #26-054 $2,490.00 $2,120.00 #27-222 $2,690.00 $2,290.00")
    ls += listings(laser_t, LASER, "25 50 0.25 #26-054 $2,500.00 #27-222 $2,690.00")
    p = parts(ls)["26-054"]
    assert p.offer.unit_price == 2500.0 and p.offer.retrieved_at == LASER.created
    assert p.component.thickness_mm == 4.1 and p.component.attributes["bfl_mm"] == 47.66
    assert len(p.sources) == 2


def test_conflicting_listings_are_refused():
    main_t = table("main", 67, "Fast Axis Collimators")
    laser_t = table("laser", 99, "Fast Axis Collimators")
    ls = listings(main_t, MAIN, "12.00 1.50 0.50 0.65 0.36 0.095 11.0 x 0.55 #87-350 $210.00 $189.00")
    ls += listings(laser_t, LASER, "1.50 0.50 0.65 0.37 0.095 11.0 x 0.55 #87-350 $265.00")
    with pytest.raises(Skip, match="conflicting efl"):
        parts(ls)


def test_geltech_star_footnote_and_text_columns():
    t = table("main", 54, "LightPath® Geltech™ Molded Aspheric Lenses")
    ls = listings(t, MAIN, "0.50 2.00 1.41 1.52 1.20 0.500 < 0.07 488 D-LaK6 357786 0.250 (BK7) #37-108* – – "
                           "$117.00 $103.00",
                  "0.50 1.0 x 1.0 0.55 0.35 0.3 0.66 < 0.04 1550 D-ZLAF52LA 355485 – – – #37-114 $89.00 $80.00")
    ps = parts(ls)
    a = ps["37-108"]
    assert a.component.wavelength_range_nm == (350, 600) and "footnote" in a.component.attributes
    b = ps["37-114"]
    assert (b.component.width_mm, b.component.height_mm) == (1.0, 1.0)
    assert b.component.wavelength_range_nm == (1050, 1600) and b.component.efl_mm == 0.55


def test_laser_line_row_coat():
    t = table("main", 49, "TECHSPEC® High Precision Laser Grade Aspheric Lenses")
    ls = listings(t, MAIN, "25.40 50.80 0.25 45.03 1064.0 8.40 4.70 >0.8, tested 10-5 Rabs <0.25% @ 1064nm "
                           "15 J/cm2 @ 1064nm, 20ns, 20Hz #39-560 $920.00")
    p = parts(ls)["39-560"]
    assert p.component.attributes["coating_design_wavelength_nm"] == 1064
    assert p.component.attributes["strehl_ratio"] == ">0.8, tested"


def test_skip_table_and_existing_category(tmp_path, monkeypatch):
    t = table("main", 73, "TECHSPEC® Germanium IR Aspheric Lenses")
    ls = E.table_listings(t, MAIN, rows(t, "12.5 9.5 0.65 8.25 5.0 PCX #22-767 * * *"))
    with pytest.raises(Skip, match="no listed price"):
        parts(ls)
    monkeypatch.setattr(E, "DATA_DIR", tmp_path)
    (tmp_path / "37-428.json").write_text('{"category": "lens"}')
    with pytest.raises(Skip, match="existing record"):
        E.make_part("37-428", listings(PREC, MAIN, PREC_ROW)[:1])


@pytest.mark.skipif(not (E.CACHE_DIR / MAIN.filename).exists(), reason="catalog PDFs not available")
def test_real_catalogs_rows_fit():
    """Every declared (non-skipped) table finds its expected number of rows, all matching the layout."""
    paths = [E.CACHE_DIR / c.filename for c in CATALOGS.values() if (E.CACHE_DIR / c.filename).exists()]
    from optoparts.importers.edmund import open_catalog, pdf_rows
    for path in paths:
        doc, cat = open_catalog(Path(path))
        for t in E.TABLES:
            if t.catalog != cat.key or t.skip:
                continue
            ls = E.table_listings(t, cat, pdf_rows(doc[t.page - 1]))
            assert ls and not any(li.error for li in ls), (t.page, t.name)

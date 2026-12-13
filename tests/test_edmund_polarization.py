"""Edmund polarizer/waveplate/beamsplitter catalog importer: synthetic layout text + real catalog spot checks."""
import pytest

from optoparts.importers import edmund_polarization as E
from optoparts.importers.base import Skip


def fake_table(monkeypatch, text, **kw):
    t = E.Table(kw.pop("catalog", "main"), 999, kw.pop("anchor", r"^\s*Test Table\s*$"), "Test Table", "1234",
                kw.pop("category", E.POL), kw.pop("subtype", "linear-film"), kw.pop("cols"), item="Test Item", **kw)
    monkeypatch.setattr(E, "page_lines", lambda cat, page: tuple(text.splitlines()))
    monkeypatch.setattr(E, "TABLES", [t])
    monkeypatch.setattr(E, "existing_category", lambda stock: None)
    return t


def parts(t):
    out, skips = {}, {}
    for li in E.listings([t]):
        try:
            out[li.stock] = E.build(li)
        except Skip as e:
            skips[li.stock] = str(e)
    return out, skips


def test_split_cells_tokens_and_new_markers():
    assert E.split_cells("  25 x 38   #47-023 $169.00   $134.00 #68-371   N/A") == \
        ["25 x 38", "#47-023", "$169.00", "$134.00", "#68-371", "N/A"]
    assert E.split_cells("3 - 5μm   Up to 500   Gold   N #73-432   $1,085.00 N #73-433") == \
        ["3 - 5μm", "Up to 500", "Gold", "#73-432", "$1,085.00", "#73-433"]
    assert E.split_cells("N 772   12.70") == ["772", "12.70"]


def test_polarizer_rows_tiers_and_dimensions(monkeypatch):
    text = """
   Test Table
      10.0 Dia.     0.19     #72-678     $33.50     $26.80
     12.5 x 12.5    0.19     #25-112     $37.75     $30.00
     20.0 Dia.      0.19     #72-680     $45.75
     25.0 Dia.      0.19     #72-681        -
   Next Family                                  www.edmundoptics.com/9999
     25.0 Dia.      0.19     #99-999     $1.00      $1.00
"""
    t = fake_table(monkeypatch, text, cols=("dims", "thk", "S", "P", "P"), tiers=(1, 10), optional_tail=1,
                   fam={"material": "film", "wavelength_range_nm": (400.0, 700.0), "extinction_ratio": "1000:1"})
    ok, skips = parts(t)
    p = ok["72-678"]
    assert p.id == "edmund:72-678" and p.category == "polarizer" and p.family == "Test Table"
    assert p.offer.unit_price == 33.5 and [(x.min_quantity, x.unit_price) for x in p.offer.tiers] == [(1, 33.5), (10, 26.8)]
    assert p.offer.url == "https://www.edmundoptics.com/1234" and p.offer.currency == "USD"
    assert p.component.diameter_mm == 10.0 and p.component.thickness_mm == 0.19
    assert p.component.attributes["extinction_ratio"] == "1000:1"
    assert p.checks["price_source"] == "catalogue"
    assert p.sources[0].kind == "catalog-pdf" and "p.999; Test Table" in p.sources[0].note
    assert ok["25-112"].component.width_mm == 12.5 and ok["25-112"].component.diameter_mm is None
    assert ok["72-680"].offer.unit_price == 45.75 and ok["72-680"].offer.tiers == []
    assert "72-681" in skips  # no price
    assert "99-999" not in ok and "99-999" not in skips  # next family: outside the table


def test_shared_price_blocks_and_waveplates(monkeypatch):
    text = """
  Test Table
     532      #85-076    #85-084    $286.00    N/A       #43-695   $354.00
     1064     #85-078    N/A        $286.00    #43-702   #43-703     -
"""
    t = fake_table(monkeypatch, text, category=E.WP, subtype="quartz",
                   cols=("dwl", "S@a4", "S@a2", "P", "S@b4", "S@b2", "P"),
                   wp={"kind": "zero-order", "material": "crystalline quartz", "mounted": True},
                   groups={"a4": {"diameter_mm": 12.7}, "a2": {"diameter_mm": 12.7},
                           "b4": {"diameter_mm": 25.4}, "b2": {"diameter_mm": 25.4}})
    ok, skips = parts(t)
    assert set(ok) == {"85-076", "85-084", "43-695", "85-078"}
    w = ok["85-084"]
    assert w.category == "waveplate" and w.waveplate.retardation == "lambda/2"
    assert w.waveplate.design_wavelength_nm == 532 and w.waveplate.diameter_mm == 12.7 and w.offer.unit_price == 286
    assert ok["43-695"].waveplate.retardation == "lambda/2" and ok["43-695"].waveplate.diameter_mm == 25.4
    assert ok["85-078"].waveplate.retardation == "lambda/4"
    assert skips["43-702"] == "no printed price" and skips["43-703"] == "no printed price"


def test_mismatched_row_and_retardance_rules(monkeypatch):
    text = """
  Test Table
     λ/4     25.0     #11-111   $10.00
     1λ      25.0     #11-112   $10.00
     λ/2     #11-113  $10.00
     λ/2     25 x 25  #11-114   $10.00
"""
    t = fake_table(monkeypatch, text, category=E.WP, cols=("ret", "dims", "S", "P"),
                   wp={"kind": "achromatic", "wavelength_range_nm": (400.0, 700.0), "design_wavelength_nm": 588.0})
    ok, skips = parts(t)
    assert ok["11-111"].waveplate.kind == "achromatic" and ok["11-111"].waveplate.wavelength_range_nm == (400, 700)
    assert ok["11-111"].waveplate.design_wavelength_nm == 588
    assert "not λ/2 or λ/4" in skips["11-112"]
    assert skips["11-113"].startswith("row cells do not match")
    assert skips["11-114"].startswith("rectangular waveplate")


def test_range_waveplate_uses_flagged_midpoint(monkeypatch):
    text = """
  Test Table
     450 - 600     #88-198     $332.00
"""
    t = fake_table(monkeypatch, text, category=E.WP, cols=("dwl", "S@q", "P"), fam={"diameter_mm": 25.0},
                   wp={"kind": "zero-order"}, groups={"q": {"retardation": "lambda/4"}})
    ok, _ = parts(t)
    w = ok["88-198"].waveplate
    assert w.design_wavelength_nm == 525 and "midpoint" in ok["88-198"].checks["design_wavelength_nm"]


def test_sequence_mode_beamsplitter(monkeypatch):
    text = """
  Test Table
   12.5 Dia   #47-021   $109.00   $84.50   #68-363 #48-388   Prices for   #35-940   $109.00   $84.50   #35-931
   3mm Thickness Kit – 25mm Dia VIS Beamsplitters (30R/70T, 40R/60T)     #83-388    $540.00
"""
    t = fake_table(monkeypatch, text, category=E.BS, subtype="plate", cols=("dims",), tiers=(1, 6),
                   seq_groups=("t3", "t1"), fam={"split_ratio_R:T": "50:50", "AOI_deg": 45},
                   groups={"t3": {"thickness_mm": 3.0}, "t1": {"thickness_mm": 1.0}})
    ok, skips = parts(t)
    assert ok["47-021"].component.thickness_mm == 3.0 and ok["35-940"].component.thickness_mm == 1.0
    assert ok["47-021"].component.attributes["split_ratio_R:T"] == "50:50"
    assert ok["47-021"].component.subtype == "plate" and ok["47-021"].category == "beamsplitter"
    assert "prices may vary" in skips["68-363"] and "prices may vary" in skips["35-931"]
    assert skips["83-388"].startswith("kit")


def test_cube_and_existing_other_category(monkeypatch):
    text = """
  Test Table
     25.0     #47-009     $312.00     $250.00
     10.0     #47-121     $252.00     $202.00
"""
    t = fake_table(monkeypatch, text, category=E.BS, subtype="cube-nonpolarizing", cols=("dims", "S", "P", "P"),
                   tiers=(1, 6), fam={"cube": True})
    monkeypatch.setattr(E, "existing_category", lambda s: "filter" if s == "47-121" else None)
    ok, skips = parts(t)
    c = ok["47-009"].component
    assert (c.width_mm, c.height_mm, c.length_mm, c.diameter_mm) == (25.0, 25.0, 25.0, None)
    assert "another importer" in skips["47-121"]


def test_trailing_graph_labels_are_dropped(monkeypatch):
    text = """
  Test Table
     5.0     #48-570    #47-776    $264.00    $214.00     70
"""
    t = fake_table(monkeypatch, text, category=E.BS, subtype="cube-polarizing", cols=("dims", "S@a", "S@b", "P", "P"),
                   tiers=(1, 6), groups={"a": {"center_wavelength_nm": 532.0}, "b": {"center_wavelength_nm": 632.8}})
    ok, _ = parts(t)
    assert ok["47-776"].component.center_wavelength_nm == 632.8 and ok["47-776"].offer.tiers[1].unit_price == 214


@pytest.mark.skipif(not (E.CACHE_DIR / "txt" / "main-catalog.txt").exists(), reason="Edmund catalogs not on disk")
def test_real_catalog_spot_checks(monkeypatch):
    monkeypatch.setattr(E, "existing_category", lambda stock: None)
    got = {}
    for li in E.listings():
        if li.stock in ("89-549", "85-084", "47-778", "13-627", "71-029", "39-028", "35-940", "29-969") \
                and li.stock not in got:
            got[li.stock] = E.build(li)
    assert got["89-549"].component.subtype == "glan-taylor" and got["89-549"].offer.unit_price == 1105.0
    assert got["85-084"].waveplate.retardation == "lambda/2" and got["85-084"].waveplate.kind == "multiple-order"
    assert got["47-778"].component.center_wavelength_nm == 780.0 and got["47-778"].offer.unit_price == 264.0
    assert got["13-627"].component.wavelength_range_nm == (600.0, 1100.0) and got["13-627"].offer.unit_price == 695.0
    assert got["71-029"].component.center_wavelength_nm == 1550.0
    assert got["39-028"].waveplate.clear_aperture_mm == 27.0  # '**' footnote
    assert got["35-940"].component.thickness_mm == 1.0 and got["35-940"].offer.unit_price == 109.0
    assert got["29-969"].waveplate.design_wavelength_nm == 257 and got["29-969"].offer.unit_price == 510.0

import ast
import re

import pytest

from optoparts import export
from optoparts.optics import simulate


def lens(surfaces, d=25.4, pid="L", ca=None):
    return {"id": pid, "category": "lens",
            "lens": {"diameter_mm": d, "clear_aperture_mm": ca, "surfaces": surfaces}}


PCX = lens([{"radius_mm": 25.8, "thickness_mm": 5.3, "material": "N-BK7"},
            {"radius_mm": None, "thickness_mm": 0, "material": "AIR"}], pid="t:PCX")
DOUBLET = lens([{"radius_mm": 33.3, "thickness_mm": 9.0, "material": "N-BAF10"},
                {"radius_mm": -22.3, "thickness_mm": 2.5, "material": "N-SF10"},
                {"radius_mm": -291.1, "thickness_mm": 0, "material": "AIR"}], pid="t:ACH", ca=22.86)
UVFS = lens([{"radius_mm": 23.0, "thickness_mm": 4.0, "material": "UVFS"},
             {"radius_mm": None, "thickness_mm": 0, "material": "AIR"}], pid="t:UV")
CAF2 = lens([{"radius_mm": 30.0, "thickness_mm": 4.0, "material": "CaF2"},
             {"radius_mm": None, "thickness_mm": 0, "material": "AIR"}], pid="t:CAF")
CONCAVE = {"id": "t:CM", "category": "mirror",
           "mirror": {"shape": "concave", "diameter_mm": 25.4, "roc_mm": 200, "thickness_mm": 6}}
FLAT = {"id": "t:PF", "category": "mirror", "mirror": {"shape": "flat", "diameter_mm": 25.4}}
COLL = {"type": "collimated", "beam_diameter_mm": 8}


def surf_blocks(zmx: str) -> list[dict]:
    """Parse SURF blocks -> list of {keyword: [args...]} (first occurrence)."""
    blocks, cur = [], None
    for line in zmx.splitlines():
        tok = line.split()
        if not tok:
            continue
        if tok[0] == "SURF":
            cur = {}
            blocks.append(cur)
        elif cur is not None and line.startswith("  "):
            cur.setdefault(tok[0], tok[1:])
    return blocks


def curvs(blocks):
    return [float(b["CURV"][0]) for b in blocks]


def disz(blocks):
    return [b["DISZ"][0] for b in blocks]


def test_header_and_surface_count():
    z = export.to_zmx([{"part": DOUBLET}], 587.6, COLL)
    assert z.splitlines()[:2] == ["VERS 190513 80 123457", "MODE SEQ"]
    assert "UNIT MM X W X CM MR CPMM" in z
    assert re.search(r"^ENPD 8$", z, re.M)
    assert re.search(r"^WAVM 1 0.5876 1$", z, re.M)
    b = surf_blocks(z)
    assert len(b) == 1 + 3 + 1  # object + 3 lens surfaces + image
    assert [int(x.split()[1]) for x in z.splitlines() if x.startswith("SURF")] == list(range(5))
    assert all(x["TYPE"] == ["STANDARD"] for x in b)
    assert "STOP" in b[1] and not any("STOP" in x for x in b[2:])
    assert b[0]["DISZ"] == ["INFINITY"]
    assert float(b[1]["DIAM"][0]) == pytest.approx(12.7)       # mechanical semi-diameter
    assert float(b[1]["CLAP"][1]) == pytest.approx(11.43)      # clear semi-aperture
    z.encode("ascii")  # plain ASCII


def test_curvatures_and_glass():
    b = surf_blocks(export.to_zmx([{"part": DOUBLET}], 587.6, COLL))
    assert curvs(b)[1:4] == pytest.approx([1 / 33.3, -1 / 22.3, -1 / 291.1], rel=1e-12)
    assert b[1]["GLAS"][0] == "N-BAF10" and b[2]["GLAS"][0] == "N-SF10"
    assert "GLAS" not in b[3]
    assert float(b[1]["GLAS"][3]) == pytest.approx(1.67003, abs=1e-4)  # nd
    assert float(b[1]["DISZ"][0]) == 9.0 and float(b[2]["DISZ"][0]) == 2.5


def test_flipped_lens_reverses_order_and_curvature_sign():
    b = surf_blocks(export.to_zmx([{"part": DOUBLET, "flipped": True}], 587.6, COLL))
    assert curvs(b)[1:4] == pytest.approx([1 / 291.1, 1 / 22.3, -1 / 33.3], rel=1e-12)
    assert [x.get("GLAS", ["-"])[0] for x in b[1:4]] == ["N-SF10", "N-BAF10", "-"]
    assert [float(x) for x in disz(b)[1:3]] == [2.5, 9.0]
    bp = surf_blocks(export.to_zmx([{"part": PCX, "flipped": True}], 587.6, COLL))
    assert curvs(bp)[1:3] == pytest.approx([0.0, -1 / 25.8])


def test_image_at_paraxial_focus_or_given_distance():
    r = simulate([{"part": PCX}], 587.6, COLL, focus="paraxial")
    b = surf_blocks(export.to_zmx([{"part": PCX}], 587.6, COLL))
    assert float(b[-2]["DISZ"][0]) == pytest.approx(r["paraxial_image_distance_mm"], rel=1e-9)
    b = surf_blocks(export.to_zmx([{"part": PCX}], 587.6, COLL, image_distance_mm=42.5))
    assert float(b[-2]["DISZ"][0]) == 42.5


def test_mirrors_negative_thickness_after_reflection():
    els = [{"part": FLAT}, {"part": PCX, "gap_before_mm": 30}, {"part": CONCAVE, "gap_before_mm": 20},
           {"part": PCX, "gap_before_mm": 40}]
    z = export.to_zmx(els, 633, COLL, image_distance_mm=10)
    b = surf_blocks(z)
    assert len(b) == 1 + 1 + 2 + 1 + 2 + 1
    mirrors = [i for i, x in enumerate(b) if x.get("GLAS", [""])[0] == "MIRROR"]
    assert mirrors == [1, 4]
    assert all("MIRR" in b[i] for i in mirrors)
    assert not any("MIRR" in x for i, x in enumerate(b) if i not in mirrors)
    d = [float(x) for x in disz(b)[1:-1]]
    # after flat mirror: -z; after concave mirror: +z again
    assert d == pytest.approx([-30, -5.3, -20, 40, 5.3, 10])
    c = curvs(b)
    assert c[1] == 0.0
    assert c[2] == pytest.approx(-1 / 25.8)    # lens met travelling -z: global curvature flips
    assert c[4] == pytest.approx(1 / 200)      # concave toward light arriving along -z
    assert c[5] == pytest.approx(1 / 25.8)


def test_single_concave_mirror_image_distance_sign():
    b = surf_blocks(export.to_zmx([{"part": CONCAVE}], 633, COLL))
    assert float(b[1]["CURV"][0]) == pytest.approx(-1 / 200)
    assert float(b[1]["DISZ"][0]) == pytest.approx(-100, rel=1e-6)


def test_crystal_glass_names_and_catalogs():
    z = export.to_zmx([{"part": UVFS}, {"part": CAF2, "gap_before_mm": 5}, {"part": PCX, "gap_before_mm": 5}],
                      587.6, COLL)
    b = surf_blocks(z)
    assert b[1]["GLAS"][0] == "F_SILICA"
    assert b[3]["GLAS"][0] == "CAF2"
    assert b[5]["GLAS"][0] == "N-BK7"
    assert "crystal" in " ".join(b[1]["COMM"]).lower()
    gcat = next(x for x in z.splitlines() if x.startswith("GCAT")).split()[1:]
    assert set(gcat) == {"MISC", "SCHOTT"}


@pytest.mark.parametrize("name,zname,cat", [
    ("N-BK7", "N-BK7", "SCHOTT"), ("BK7", "N-BK7", "SCHOTT"), ("S-LAH79", "S-LAH79", "OHARA"),
    ("D-K9", "D-K9", "CDGM"), ("BAF10", "BAF10", "HOYA"), ("FUSED_SILICA", "F_SILICA", "MISC"),
    ("UVFS", "F_SILICA", "MISC"), ("CAF2", "CAF2", "MISC"), ("Ge", "GERMANIUM", "INFRARED"),
])
def test_glass_ref(name, zname, cat):
    g = export.glass_ref(name)
    assert (g.zemax_name, g.zemax_catalog) == (zname, cat)


def test_point_source_object_distance_and_pupil():
    src = {"type": "point", "distance_mm": 50, "na": 0.1}
    z = export.to_zmx([{"part": PCX, "flipped": True}], 587.6, src)
    b = surf_blocks(z)
    assert float(b[0]["DISZ"][0]) == 50
    epd = float(re.search(r"^ENPD (\S+)$", z, re.M).group(1))
    assert epd == pytest.approx(2 * 50 * 0.1 / (1 - 0.01) ** 0.5)


def test_optiland_script_is_valid_python():
    els = [{"part": FLAT}, {"part": DOUBLET, "gap_before_mm": 30, "flipped": True},
           {"part": UVFS, "gap_before_mm": 5}]
    src = export.to_optiland_python(els, 587.6, COLL)
    tree = ast.parse(src)
    assert any(isinstance(n, ast.FunctionDef) and n.name == "build" for n in tree.body)
    assert "from optiland.optic import Optic" in src
    assert src.count("lens.surfaces.add(") == 1 + 1 + 3 + 2 + 1
    assert 'material="mirror"' in src
    assert "glass('N-SF10', 'schott', 'glass/schott/N-SF10.yml')" in src
    assert "glass('SiO2', 'Malitson', 'main/SiO2/Malitson.yml')" in src
    assert "index=2, radius=-291.1, thickness=-2.5, material=M_N_SF10" in src  # flipped doublet, light along -z
    assert 'set_aperture(aperture_type="EPD", value=8.0)' in src


def test_mcp_export_tool():
    from optoparts import mcp_server
    r = mcp_server.export_system([{"part_id": "thorlabs:AC254-050-A"},
                                  {"part_id": "thorlabs:AC254-050-A", "flipped": True, "gap_before_mm": 86.8}],
                                 587.6, {"type": "collimated", "beam_diameter_mm": 10}, "zmx")
    assert r["format"] == "zmx" and r["filename"] == "AC254-050-A.zmx"
    assert len(surf_blocks(r["content"])) == 8
    r = mcp_server.export_system([{"part_id": "thorlabs:AC254-050-A"}], 587.6,
                                 {"type": "collimated", "beam_diameter_mm": 10}, "optiland")
    assert r["filename"].endswith("_optiland.py")
    ast.parse(r["content"])

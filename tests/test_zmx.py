"""ZMX reader tests on small synthetic files (no vendor files)."""
import io
import zipfile

import pytest

from optoparts import zmx

PCX = """VERS 120307 1 30435
MODE SEQ
NAME SYNTH-PCX test lens
UNIT MM X W X CM MR CPMM
WAVM 1 5.876E-1 1
WAVM 2 5.5E-1 1
PWAV 1
SURF 0
  TYPE STANDARD
  CURV 0.0 0 0 0 0 ""
  DISZ INFINITY
SURF 1
  COMM SYNTH
  STOP
  TYPE STANDARD
  CURV 2.0E-002 0 0 0 0 ""
  DISZ 5.0
  GLAS BK7 0 0 0 0 0 0 0 0 0 0
  DIAM 1.27E+1 1 0 0 1 ""
SURF 2
  TYPE STANDARD
  CURV 0.0 0 0 0 0 ""
  DISZ 9.6E+1
  DIAM 1.27E+1 1 0 0 1 ""
SURF 3
  TYPE STANDARD
  CURV 0.0 0 0 0 0 ""
  DISZ 0
BLNK
TOL TOFF   0   0              0              0   0 0 0
"""

DOUBLET = """UNIT MM X W X CM MR CPMM
WAVM 1 4.861E-1 1
WAVM 2 5.876E-1 1
PWAV 2
SURF 0
  DISZ INFINITY
SURF 1
  CURV 2.5E-2 0
  DISZ 6.0
  GLAS N-BAF10 0 0
SURF 2
  CURV -4.0E-2 0
  DISZ 2.0
  GLAS SF10 0 0
SURF 3
  CURV -5.0E-3 0
  DISZ 40
SURF 4
  DISZ 0
"""


def test_parse_utf16_with_bom():
    z = zmx.parse(zmx.decode(PCX.encode("utf-16")))
    assert z.name.startswith("SYNTH-PCX")
    assert len(z.surfaces) == 4
    assert z.surfaces[0].thickness == float("inf")
    s1 = z.surfaces[1]
    assert s1.radius == pytest.approx(50.0)
    assert s1.thickness == 5.0 and s1.glass == "BK7" and s1.is_stop
    assert s1.semi_diameter == pytest.approx(12.7)
    assert z.surfaces[2].radius is None
    assert z.primary_wavelength_nm == pytest.approx(587.6)


def test_decode_variants():
    assert zmx.decode(PCX.encode("utf-16-le")) == PCX  # no BOM, NUL-interleaved
    assert zmx.decode(PCX.encode("utf-8")) == PCX
    assert zmx.decode(b"\xef\xbb\xbf" + PCX.encode()) == PCX


def test_lens_group_singlet():
    g = zmx.lens_group(zmx.parse(PCX))
    assert g == [(pytest.approx(50.0), 5.0, "BK7"), (None, 0.0, "AIR")]


def test_lens_group_doublet_and_primary_wavelength():
    z = zmx.parse(DOUBLET)
    assert z.primary_wavelength_nm == pytest.approx(587.6)
    g = zmx.lens_group(z)
    assert [x[2] for x in g] == ["N-BAF10", "SF10", "AIR"]
    assert g[0][0] == pytest.approx(40.0) and g[1][0] == pytest.approx(-25.0) and g[2][0] == pytest.approx(-200.0)
    assert [x[1] for x in g] == [6.0, 2.0, 0.0]


def test_air_spaced_rejected():
    txt = DOUBLET.replace("  DISZ 2.0\n  GLAS SF10 0 0\n", "  DISZ 2.0\n").replace(
        "SURF 3\n  CURV -5.0E-3 0\n  DISZ 40\n", "SURF 3\n  CURV -5.0E-3 0\n  DISZ 3\n  GLAS SF10\n"
        "SURF 4\n  CURV 0.01\n  DISZ 40\n")
    with pytest.raises(ValueError, match="air-spaced"):
        zmx.lens_group(zmx.parse(txt))


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


def test_extract_zip_and_plain():
    assert zmx.extract(_zip({"X.ZMX": PCX.encode("utf-16")})) == PCX
    assert zmx.extract(PCX.encode("utf-16")) == PCX
    with pytest.raises(ValueError, match="zar"):
        zmx.extract(_zip({"X.zar": b"\x00" * 10}))
    with pytest.raises(ValueError):
        zmx.extract(_zip({"a.zmx": b"x", "b.zmx": b"y"}))


def test_non_mm_units_rejected():
    with pytest.raises(ValueError, match="units"):
        zmx.parse(PCX.replace("UNIT MM", "UNIT IN"))


def test_aspheric_or_conic_surfaces_rejected():
    asph = PCX.replace("SURF 1\n  COMM SYNTH\n  STOP\n  TYPE STANDARD", "SURF 1\n  COMM SYNTH\n  STOP\n  TYPE EVENASPH")
    with pytest.raises(ValueError, match="plain sphere"):
        zmx.lens_group(zmx.parse(asph))
    conic = PCX.replace("  DISZ 5.0\n", "  DISZ 5.0\n  CONI -1.0\n")
    with pytest.raises(ValueError, match="plain sphere"):
        zmx.lens_group(zmx.parse(conic))
    assert len(zmx.lens_group(zmx.parse(PCX))) == 2

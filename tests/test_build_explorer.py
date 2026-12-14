"""Exercise a small working tree independently of local downloads and Git state."""
import gzip
import importlib.util
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from optoparts import engineering, store

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_explorer", ROOT / "scripts/build_explorer.py")
explorer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(explorer)


def read(path):
    return json.loads(path.read_bytes())


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "web").mkdir()
    (tmp_path / "web/index.html").write_text("Explorer")
    for name in ("optosigma/SLB-25-35N", "midopt/TB550_660_850", "chroma/ET548_10x"):
        path = Path(f"data/parts/{name}.json")
        (tmp_path / path).parent.mkdir(parents=True)
        part = read(ROOT / path)
        if part["vendor"] == "optosigma":
            part["sources"][0]["retrieved_at"] = "2030-04-05T00:00:00Z"
            part["offer"].update(in_stock=False, unit_price=47, retrieved_at="2026-12-12T22:27:01Z")
            part["checks"]["extra"] = {"empty": [], "zero": 0, "flag": False}
        elif part["vendor"] == "midopt":
            part["title"] = part["part_number"]
            part["component"].update(wavelength_range_nm=[500, 900], attributes={"mount": "Test"})
        (tmp_path / path).write_text(json.dumps(part))

    # Stand in for the read-only HEAD snapshot. Nothing in the working tree
    # except data/parts and web should be needed or included.
    archive = BytesIO()
    with ZipFile(archive, "w") as z:
        for path in ("data/vendor_spectra/midopt/TB550_660_850.json",
                     "data/spectra/midopt/TB550_660_850.json", "data/spectra/chroma/ET548_10x.json"):
            z.write(ROOT / path, path)

    def snapshot(cmd, *, cwd):
        assert "archive" in cmd and "HEAD" in cmd and cwd == tmp_path
        return archive.getvalue()

    monkeypatch.setattr(explorer.subprocess, "check_output", snapshot)
    monkeypatch.setattr(explorer, "INDEX_SIZE", 2)
    monkeypatch.setattr(explorer, "DETAIL_SIZE", 1)
    for name in ("data/spectra/chroma/local.json", "data/vendor_spectra/midopt/TB550_660_850.json",
                 "data/spectra/spectra.sqlite3", ".cache/catalogs/searchlight/spectra.sqlite", "data/raw.zip"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("PRIVATE")
    return tmp_path


def test_sample_gallery_uses_only_selected_public_details(project):
    site = project / 'out'
    sample = read(project / 'data/parts/midopt/TB550_660_850.json')['id']
    config = project / 'web/sample-groups.json'
    groups = [{'id': 'filters', 'parts': [sample]}]
    config.write_text(json.dumps(groups))
    explorer.build(site, project)
    gallery = read(site / 'data/symbol-samples.json')
    assert gallery['groups'] == groups
    assert set(gallery['parts']) == {sample}
    record = gallery['parts'][sample]
    assert record['spectrum']['kind'] == 'vendor_reference_curve'
    assert record['component']['wavelength_range_nm'] == [500, 900]
    config.write_text(json.dumps([{'parts': ['absent:sku']}]))
    with pytest.raises(ValueError, match='Missing symbol samples'):
        explorer.build(site, project)
    assert read(site / 'data/symbol-samples.json') == gallery


def test_public_format_and_provenance(project):
    site = project / "out"
    explorer.build(site, project)
    assert (site / "index.html").read_text() == "Explorer"
    assert all(b"PRIVATE" not in f.read_bytes() for f in site.rglob("*") if f.is_file())
    manifest = read(site / "data/manifest.json")
    assert manifest == dict(count=3, vendors={"midopt": 1, "chroma": 1, "optosigma": 1},
                            categories={"filter": 2, "lens": 1}, fields=engineering.fields() | explorer.EXTRA_FIELDS,
                            chunks=["data/index-0.json", "data/index-1.json"],
                            spectra_count=2, updated="2030-04-05")
    assert not engineering.fields().keys() & explorer.EXTRA_FIELDS.keys()
    index = [row for path in manifest["chunks"] for row in read(site / path)]
    with gzip.open(site / "data/index.json.gz") as compressed:
        assert json.load(compressed) == index
    rows = {row["id"]: row for row in index}
    lens = rows["optosigma:SLB-25-35N"]
    original = read(project / "data/parts/optosigma/SLB-25-35N.json")
    assert lens == dict(id=original["id"], vendor="optosigma", sku="SLB-25-35N", category="lens",
                        subtype="plano-concave", title=original["title"], price=47, currency="USD",
                        stock=False, date="2026-12-12", curve=False,
                        specs=engineering.normalize(original) | {"design_wavelength_nm": 546.1},
                        material="N-BK7", coating="uncoated", chunk="data/detail-2.json")
    assert lens["specs"]["diameter_mm"] == 25 and lens["specs"]["efl_mm"] == -35
    detail = read(site / lens["chunk"])[lens["id"]]
    assert detail["checks"]["extra"] == {"zero": 0, "flag": False}
    assert detail["sources"] == original["sources"] and "spectrum" not in detail
    assert detail["lens"]["surfaces"][-1]["thickness_mm"] == 0
    midopt = rows["midopt:TB550/660/850"]
    assert not {"price", "currency", "stock", "date", "title"} & midopt.keys()
    assert midopt["mount"] == "Test" and midopt["bands"] == [[500, 900]]
    chroma = rows["chroma:ET548/10x"]
    assert "coating" not in chroma
    assert "bands" not in chroma  # no inferred interval from center and FWHM
    for row, filename in [(midopt, "vendor_spectra/midopt/TB550_660_850.json"),
                          (chroma, "spectra/chroma/ET548_10x.json")]:
        assert row["curve"] is True
        detail = read(site / row["chunk"])[row["id"]]
        assert detail["spectrum"] == read(ROOT / "data" / filename)


def test_relationships_only_use_site_records(project, monkeypatch):
    # Include a pair of tapped holes: graph builds must not query the store for studs.
    monkeypatch.setattr(store, 'load_all', lambda: pytest.fail('read outside the site records'))
    for name in ('optosigma/LHF-25S', 'edmund/13-787', 'edmund/15-839', 'standa/3AH6-4'):
        path = Path(f'data/parts/{name}.json')
        (project / path).parent.mkdir(exist_ok=True)
        (project / path).write_bytes((ROOT / path).read_bytes())
    site = project / 'out'
    explorer.build(site, project)
    graph = read(site / 'data/relationships.json')
    with gzip.open(site / 'data/relationships.json.gz') as compressed:
        assert json.load(compressed) == graph
    assert graph['roles'] == {'optosigma:SLB-25-35N': 'optic', 'edmund:13-787': 'holder',
                              'optosigma:LHF-25S': 'holder'}
    assert {(a, b, s) for a, b, s, _ in graph['links']} == {
        ('optosigma:SLB-25-35N', 'edmund:13-787', 'partial'),
        ('optosigma:SLB-25-35N', 'optosigma:LHF-25S', 'dimensions_match')}
    assert all('7.0 mm' in graph['reasons'][i] for _, _, _, i in graph['links'])
    with gzip.open(site / 'data/index.json.gz') as compressed:
        rows = json.load(compressed)
    with gzip.open(site / 'data/hardware.json.gz') as compressed:
        assert json.load(compressed) == read(site / 'data/hardware.json')
    assert read(site / 'data/hardware.json')['edmund:13-787'][0]['id'] == 'standa:3AH6-4'
    assert next(r for r in rows if r['id'] == 'edmund:13-787')['specs']['post_axis_from_face_mm'] == 6
    assert {r['id']: r['links'] for r in rows if 'links' in r} == {
        'optosigma:SLB-25-35N': 2, 'edmund:13-787': 1, 'optosigma:LHF-25S': 1}


def test_rebuild_drops_stale_chunks_and_assets(project):
    site = project / "out"
    old = project / "web/old.js"
    old.write_text("obsolete")
    explorer.build(site, project)
    (project / "data/parts/optosigma/SLB-25-35N.json").unlink()
    old.unlink()
    explorer.build(site, project)
    assert not (site / "old.js").exists()
    assert {f.name for f in (site / "data").iterdir()} == {
        "manifest.json", "index.json.gz", "index-0.json", "detail-0.json", "detail-1.json",
        "relationships.json", "relationships.json.gz", "hardware.json", "hardware.json.gz"}
    assert read(site / 'data/hardware.json') == {}
    assert read(site / 'data/relationships.json') == {'roles': {}, 'links': [], 'reasons': []}
    assert read(site / "data/manifest.json")["count"] == 2
    with gzip.open(site / "data/index.json.gz") as index:
        assert json.load(index) == read(site / "data/index-0.json")


@pytest.mark.parametrize("name, extra", [
    ("edmund/88-540", dict(width_mm=40, height_mm=40, thickness_mm=5)),
    ("edmund/32-815", dict(roc_mm=203.2)),
    ("optosigma/035-0290", dict(roc_mm=500, thickness_mm=7.4)),
    ("edmund/72-770", dict(length_mm=304.8)),
    ("edmund/49-211", dict(design_wavelength_nm=632.8)),
    ("edmund/39-037", {}),  # only a range; the model uses its midpoint
    ("edmund/84-341", dict(design_wavelength_nm=587.6, thickness_mm=19.5)),
    ("edmund/16-860", dict(width_mm=24, height_mm=14.9, thickness_mm=0.95)),
    ("hamamatsu/G12180-110A", dict(photosensitive_diameter_mm=1)),
    ("hamamatsu/S2044", dict(photosensitive_width_mm=4.7, photosensitive_height_mm=4.7)),
    ("hamamatsu/S13241-1107S", dict(effective_pixels_horizontal=2048, effective_pixels_vertical=122)),
    ("edmund/35-586", dict(parent_focal_length_mm=76.2, off_axis_distance_mm=63.1, off_axis_angle_deg=45)),
    ("edmund/32-542", dict(leg_mm=7, hypotenuse_mm=9.9, width_mm=7, height_mm=7)),
    ("edmund/45-561", dict(deviation_deg=6)),
    ("standa/10IBS53-37-2.5-N", dict(min_aperture_mm=2.5, max_aperture_mm=37)),
    ("sill-optics/S6EXP0040-574", dict(length_mm=85, input_aperture_mm=8, output_aperture_mm=31)),
    ("moritex/MML075-SR110VI-18C", dict(max_sensor_size_mm=18)),
    ("edmund/39-907", dict(slit_width_um=500, slit_length_mm=3)),
    ("thorlabs/C230TMD-1064", dict(model_entrance_pupil_mm=5.07, model_primary_wavelength_nm=780)),
    ("moritex/MTL-13511C-008", dict(field_of_view_mm=135, depth_of_field_mm=96.9, resolution_um=62.6)),
])
def test_extra_specs_from_catalog(name, extra):
    raw = read(ROOT / f"data/parts/{name}.json")
    row = explorer._row(explorer.Part.model_validate(raw), raw, "detail", False)
    assert row["specs"] == engineering.normalize(raw) | extra
    assert extra.keys() <= explorer.EXTRA_FIELDS.keys()


def test_grating_uses_explicit_numeric_attributes_only():
    grating = engineering.normalize(read(ROOT / 'data/parts/edmund/16-860.json'))
    assert grating['grooves_per_mm'] == 1398.6 and grating['incidence_angle_deg'] == 34
    raw = read(ROOT / "data/parts/edmund/43-852.json")
    row = explorer._row(explorer.Part.model_validate(raw), raw, "detail", False)
    assert row["coating"] == "Bare Gold"
    assert row["specs"]["blaze_angle_deg"] == 36.87
    assert raw["component"]["center_wavelength_nm"] == 1000
    assert "blaze_wavelength_nm" not in row["specs"]

    raw["component"]["attributes"].update(blaze_wavelength_nm=950, blaze_angle_deg="<37",
                                           grooves_per_mm=True, incidence_angle_deg=0, coating=False)
    raw["coating"] = {"kind": "unknown"}
    row = explorer._row(explorer.Part.model_validate(raw), raw, "detail", False)
    assert row["coating"] is None
    assert row["specs"] == dict(width_mm=25, height_mm=25, thickness_mm=9.5,
                                blaze_wavelength_nm=950, incidence_angle_deg=0)


def test_refuses_unrelated_output_directory(project):
    site = project / "out"
    site.mkdir()
    (site / "notes").write_text("keep")
    with pytest.raises(ValueError, match="previously built site"):
        explorer.build(site, project)
    assert (site / "notes").read_text() == "keep"


@pytest.mark.parametrize("error", ["duplicate", "wrong id", "invalid spec"])
def test_bad_parts_cannot_replace_previous_site(project, error):
    site = project / "out"
    original = explorer.build(site, project)
    path = project / "data/parts/optosigma/SLB-25-35N.json"
    part = read(path)
    if error == "duplicate":
        path = path.with_name("duplicate.json")
    elif error == "wrong id":
        part["id"] = "other:sku"
    else:
        part["lens"]["diameter_mm"] = -1
    path.write_text(json.dumps(part))
    with pytest.raises(ValueError):
        explorer.build(site, project)
    assert read(site / "data/manifest.json") == original


def test_bands_keep_gaps_and_point_specs(project):
    raw = read(project / "data/parts/chroma/ET548_10x.json")
    raw["component"]["wavelength_range_nm"] = [400, 900]
    raw["coating"] = {"kind": "test", "bands": [
        dict(min_nm=lo, max_nm=hi, spec="test") for lo, hi in [(400, 500), (800, 800), (900, 850)]]}
    assert explorer._bands(explorer.Part.model_validate(raw)) == [[400, 500], [800, 800]]

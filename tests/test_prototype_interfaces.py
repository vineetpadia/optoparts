"""Exercise CLI parsing and the actual MCP tool schemas/dispatch on a small local catalog."""
import asyncio
import json
import sys
from types import ModuleType

import pytest

import optoparts
from optoparts import cli, mcp_server, store


@pytest.fixture
def catalog(monkeypatch):
    lens = {
        "id": "a:L", "vendor": "a", "category": "lens", "title": "Singlet",
        "lens": {"lens_type": "plano-convex", "diameter_mm": 25, "edge_thickness_mm": 2,
                 "efl_mm": 50, "surfaces": [
                     {"radius_mm": 26, "thickness_mm": 4, "material": "N-BK7"},
                     {"radius_mm": None, "thickness_mm": 0, "material": "AIR"},
                 ]},
        "offer": {"unit_price": 20, "currency": "EUR", "retrieved_at": "2025-01-01T00:00:00Z",
                  "tiers": [{"min_quantity": 2, "unit_price": 18}]},
    }
    other = {**lens, "id": "b:L", "vendor": "b", "offer": {**lens["offer"], "currency": "USD"}}
    mount = {
        "id": "a:M", "vendor": "a", "category": "optomechanics", "title": "Holder",
        "component": {"subtype": "lens-mount", "attributes": {
            "optic_diameter_mm": 25, "optic_thickness_min_mm": 1, "optic_thickness_max_mm": 3,
        }},
    }
    monkeypatch.setattr(store, "load_all", lambda: (lens, other, mount))
    monkeypatch.setattr(store, "spectrum", lambda pid: {
        "columns": ["wavelength_nm", "transmission_percent"], "kind": "vendor_reference_curve",
        "samples": [[500, 80], [502, 60]],
    })
    return lens, other, mount


def _both(capsys, args, tool, **params):
    cli.main(args)
    result = json.loads(capsys.readouterr().out)
    response = asyncio.run(mcp_server.mcp.call_tool(tool, params))
    assert not response.is_error, response.content
    assert response.structured_content == result
    return result


def test_search_and_mounts(capsys, catalog):
    assert "efl_mm" in _both(capsys, ["fields"], "spec_fields")
    bounds = {"efl_mm": {"min": 50, "max": 50}}
    result = _both(capsys, ["search-specs", "--constraints", json.dumps(bounds), "--vendor", "a"],
                   "search_specs", constraints=bounds, vendor="a")
    assert [row["id"] for row in result["results"]] == ["a:L"]
    result = _both(capsys, ["mounts", "a:L", "--limit", "1"], "find_mounts", part_id="a:L", limit=1)
    assert result["results"][0]["mount_id"] == "a:M"
    check = _both(capsys, ["check-mount", "a:L", "a:M"], "check_mount", optic_id="a:L", mount_id="a:M")
    assert check["status"] == "dimensions_match"
    with pytest.raises(ValueError, match="unknown part"):
        mcp_server.check_mount("a:L", "missing")


def test_equivalents_and_bom(capsys, catalog):
    result = _both(capsys, ["equivalents", "a:L", "--efl-tolerance-pct", "1", "--diameter-tolerance-mm", "0.2"],
                   "find_equivalents", part_id="a:L", efl_tolerance_pct=1, diameter_tolerance_mm=0.2)
    assert result["results"][0]["id"] == "b:L"
    result = _both(capsys, ["bom", "a:L", "a:L", "--inventory", '{"a:L":1}', "--budget", "21", "--currency", "EUR"],
                   "build_bom", part_ids=["a:L", "a:L"], inventory={"a:L": 1}, budget=21, currency="EUR")
    assert result["total"] == 20 and result["budget_status"] == "within_budget"


def test_beam_and_throughput(capsys, catalog):
    elements = [{"z_mm": 0, "efl_mm": 50}]
    beam = _both(capsys, ["gaussian", "--wavelength", "532", "--waist-radius", "1", "--elements", json.dumps(elements),
                          "--waist-z", "-5", "--output-z", "50", "--m2", "1.2"],
                 "propagate_gaussian", wavelength_nm=532, waist_radius_mm=1, elements=elements,
                 waist_z_mm=-5, output_z_mm=50, m2=1.2)
    assert 0 < beam["output_radius_mm"] < 1
    stack = _both(capsys, ["throughput", "a:F", "a:F", "--wavelengths", "501", "503", "--max-gap-nm", "2"],
                  "spectral_stack", part_ids=["a:F", "a:F"], wavelengths_nm=[501, 503], max_gap_nm=2)
    assert stack["results"][0]["transmission_fraction"] == pytest.approx(0.49)
    assert stack["results"][1]["transmission_fraction"] is None


def test_keplerian_design_and_export(capsys, tmp_path, monkeypatch):
    pair = [store.get('newport:KPX513'), store.get('newport:KPX582')]
    monkeypatch.setattr(store, 'load_all', lambda: pair)
    output = tmp_path / 'keplerian'
    report = _both(capsys, ['expander', '--architecture', 'keplerian', '--wavelength', '532',
                            '--diameter', '2', '--magnification', '4', '--output-dir', str(output)],
                   'design_expander', architecture='keplerian', wavelength_nm=532,
                   input_diameter_mm=2, magnification=4)
    design, = report['results']
    assert all(f > 0 for f in design['efl_mm'])
    assert 0 < design['intermediate_focus_after_first_mm'] < design['air_gap_mm']
    assert design['ray_trace']['beam_magnification'] == pytest.approx(-4, rel=0.02)
    assert 'Keplerian' in (output / 'layout.svg').read_text()
    assert not mcp_server.design_expander(532, 2, 4)['results']
    assert not mcp_server.design_expander(532, 2, 4, architecture='keplerian', max_length_mm=50)['results']


def test_design_commands(capsys):
    focus = _both(capsys, ['focus', '--wavelength', '532', '--diameter', '5', '--working-distance', '100', '--limit', '1'],
                  'select_focusing_lens', wavelength_nm=532, input_diameter_mm=5, working_distance_mm=100, limit=1)
    assert 95 <= focus['results'][0]['image_distance_mm'] <= 105
    relay = _both(capsys, ['relay', '--wavelength', '532', '--magnification', '1', '--input-na', '0.02', '--limit', '1'],
                  'design_relay', wavelength_nm=532, magnification=1, input_na=.02, limit=1)
    assert relay['results'][0]['ray_magnification'] == pytest.approx(-1, rel=.02)
    choices = _both(capsys, ['imaging', '--sensor-width', '8', '--sensor-height', '6', '--pixels-x', '1600',
                             '--pixels-y', '1200', '--field-width', '16', '--feature-um', '20'],
                    'select_imaging_lens', sensor_width_mm=8, sensor_height_mm=6, pixels_x=1600, pixels_y=1200,
                    field_width_mm=16, feature_um=20)
    assert choices['results'][0]['pixels_per_feature'] >= 2
    ids = ['eksma:112-0105E', 'optosigma:LHCM-12.7']
    chain = _both(capsys, ['mount-chain', *ids, '--beam-height', '75'],
                  'check_mounting_chain', part_ids=ids, beam_height_mm=75)
    assert chain['status'] == 'unknown'


def test_expander_lazy_dispatch(capsys, monkeypatch):
    prototype = ModuleType("optoparts.prototype")
    prototype.design_expander = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, prototype.__name__, prototype)
    monkeypatch.setattr(optoparts, "prototype", prototype, raising=False)
    args = ["expander", "--wavelength", "633", "--diameter", "1", "--magnification", "3"]
    required = dict(wavelength_nm=633, input_diameter_mm=1, magnification=3, architecture='galilean')
    defaults = _both(capsys, args, "design_expander", **required)
    assert defaults == dict(**required, m2=1, tolerance_pct=2, max_length_mm=300, inventory=None,
                            budget=None, currency="USD", inventory_only=False, limit=3)
    options = dict(m2=1.1, tolerance_pct=1, max_length_mm=125, inventory={"a:L": 2},
                   budget=99, currency="EUR", inventory_only=True, limit=2)
    args += ["--m2", "1.1", "--tolerance-pct", "1", "--max-length", "125", "--inventory", '{"a:L":2}',
             "--budget", "99", "--currency", "EUR", "--inventory-only", "--limit", "2"]
    assert _both(capsys, args, "design_expander", **required, **options) == {**required, **options}


@pytest.mark.parametrize("args", [
    ["search-specs", "--constraints", "not JSON"], ["bom", "a:L", "--inventory", '{"a:L":1.5}'],
    ["check-mount", "a:L", "missing"], ["gaussian", "--wavelength", "532", "--waist-radius", "0"],
])
def test_cli_input_errors(capsys, catalog, args):
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2
    assert "error:" in capsys.readouterr().err


def test_catalog_only_models_rejected_before_trace_or_export(catalog):
    for tool, kwargs in [(mcp_server.simulate_system, {}), (mcp_server.export_system, {"format": "zmx"})]:
        with pytest.raises(ValueError, match="a:M.*catalog-only"):
            tool([{"part_id": "a:L"}, {"part_id": "a:M"}], 532, {}, **kwargs)


def test_simulation_keeps_per_element_prices_and_avoids_partial_totals(catalog):
    source = {"type": "collimated", "beam_diameter_mm": 2}
    elements = [{"part_id": "a:L"}, {"part_id": "a:L", "gap_before_mm": 5}]
    result = mcp_server.simulate_system(elements, 532, source)
    assert result["bill_of_materials"] == [{"id": "a:L", "price": 18, "currency": "EUR"}] * 2
    assert result["total_price"] == 36
    assert result["bom"]["currency"] == "EUR"
    elements[1]["part_id"] = "b:L"
    mixed = mcp_server.simulate_system(elements, 532, source)
    assert mixed["total_price"] is None
    assert mixed["bom"]["missing_prices"] == ["a:L"]
    catalog[1]["offer"] = None
    missing = mcp_server.simulate_system(elements, 532, source)
    assert missing["total_price"] is None
    assert missing["bill_of_materials"][1]["price"] is None

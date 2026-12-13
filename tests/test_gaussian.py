"""Analytic checks for optoparts.gaussian (mm, nm, mrad)."""
import json
import math

import pytest

from optoparts.gaussian import propagate


@pytest.mark.parametrize("m2", [1, 2.5])
def test_free_space_at_one_rayleigh_range(m2):
    # 1000 nm = 0.001 mm. The 1/e² radius grows by sqrt(2) at z_R.
    zr = math.pi * 0.5**2 / (m2 * 0.001)
    result = propagate(1000, 0.5, [], m2=m2, waist_z_mm=-12, output_z_mm=zr - 12)
    assert result["output_radius_mm"] == pytest.approx(0.5 * math.sqrt(2))
    assert result["waist_z_mm"] == -12
    assert result["waist_radius_mm"] == pytest.approx(0.5)
    assert result["divergence_mrad"] == pytest.approx(m2 * 0.6366197723675814)
    assert result["lenses"] == []
    assert propagate(1000, 0.5, [], waist_z_mm=12)["output_z_mm"] == 12


@pytest.mark.parametrize("f", [100, -100])
def test_lens_at_waist_real_and_virtual_focus(f):
    # Choose z_R = |f|. A lens at the waist gives z_R' = z_R/2 and s' = f/2.
    w = math.sqrt(0.001 * 100 / math.pi)
    result = propagate(1000, w, [{"z_mm": 30, "efl_mm": f}], waist_z_mm=30)
    assert result["waist_z_mm"] == pytest.approx(30 + f / 2)
    assert result["waist_radius_mm"] == pytest.approx(w / math.sqrt(2))
    assert result["output_z_mm"] == 30
    assert result["output_radius_mm"] == pytest.approx(w)
    assert result["lenses"][0]["clipped_fraction"] is None
    assert result["divergence_mrad"] * result["waist_radius_mm"] == pytest.approx(1 / math.pi)


def test_two_lens_relay():
    # Front to back focal planes of a 50/150 mm relay: ABCD = diag(-3, -1/3).
    lenses = [{"z_mm": 40, "efl_mm": 50}, {"z_mm": 240, "efl_mm": 150}]
    result = propagate(532, 0.2, lenses, m2=1.4, waist_z_mm=-10, output_z_mm=390)
    assert result["output_radius_mm"] == pytest.approx(0.6)
    assert result["waist_radius_mm"] == pytest.approx(0.6)
    assert result["waist_z_mm"] == pytest.approx(390)
    theta = 1.4 * 532e-6 / (math.pi * 0.2)
    assert result["divergence_mrad"] == pytest.approx(1000 * theta / 3)
    first, second = result["lenses"]
    assert first["beam_radius_mm"] == pytest.approx(math.hypot(0.2, 50 * theta))
    assert second["beam_radius_mm"] == pytest.approx(math.hypot(0.6, 150 * theta / 3))


def test_clipping_is_power_outside_aperture_not_a_change_in_beam_size():
    lens = {"z_mm": 0, "efl_mm": 80}
    result = propagate(632.8, 0.5, [dict(lens, clear_aperture_mm=1)], output_z_mm=80)
    at_lens = result["lenses"][0]
    assert at_lens["aperture_margin_mm"] == 0
    assert at_lens["clipped_fraction"] == pytest.approx(0.1353352832366127)
    assert result["output_radius_mm"] == propagate(632.8, 0.5, [lens], output_z_mm=80)["output_radius_mm"]
    assert result["limits"]
    json.dumps(result, allow_nan=False)


def test_converging_input_and_canceling_contact_lenses():
    lenses = [{"z_mm": -10, "efl_mm": 50}, {"z_mm": -10, "efl_mm": -50}]
    result = propagate(1064, 0.4, lenses, waist_z_mm=20, output_z_mm=20)
    assert result["waist_z_mm"] == pytest.approx(20)
    assert result["output_radius_mm"] == pytest.approx(0.4)


@pytest.mark.parametrize("changes", [
    {"wavelength_nm": 0}, {"wavelength_nm": math.inf}, {"wavelength_nm": "532"},
    {"waist_radius_mm": -1}, {"waist_radius_mm": 0}, {"waist_radius_mm": math.nan},
    {"m2": 0.99}, {"m2": True}, {"m2": math.nan},
    {"waist_z_mm": math.inf}, {"output_z_mm": math.nan},
    {"elements": None}, {"elements": [None]}, {"elements": [{}]},
    {"elements": [{"z_mm": 1}]}, {"elements": [{"z_mm": math.nan, "efl_mm": 10}]},
    {"elements": [{"z_mm": 1, "efl_mm": 0}]}, {"elements": [{"z_mm": 1, "efl_mm": math.inf}]},
    {"elements": [{"z_mm": 1, "efl_mm": 10, "clear_aperture_mm": -1}]},
    {"elements": [{"z_mm": 1, "efl_mm": 10, "clear_aperture_mm": math.nan}]},
    {"elements": [{"z_mm": 1, "efl_mm": 10}, {"z_mm": 0, "efl_mm": 20}]},
    {"elements": [{"z_mm": 1, "efl_mm": 10}], "output_z_mm": 0},
    {"elements": [{"z_mm": 0, "efl_mm": 1e-310}]},  # overflow must not leak into JSON
])
def test_invalid_inputs(changes):
    args = {"wavelength_nm": 532, "waist_radius_mm": 1, "elements": []}
    with pytest.raises(ValueError):
        propagate(**(args | changes))

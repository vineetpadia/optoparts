"""MCP server: lets AI agents search purchasable optics and simulate systems built from them."""
from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import StrictBool, StrictFloat, StrictInt
from typing_extensions import NotRequired, TypedDict

from . import (assembly, bom, compatibility, engineering, equivalents, export, focusing, gaussian,
               imaging, materials, mounting, optics, relay, store, throughput)

INSTRUCTIONS = """\
optoparts: a searchable database of optics and optomechanics. Only supported lens and
mirror prescriptions can be ray traced.

Typical workflow: search_parts -> get_part -> simulate_system -> iterate.
Use spec_fields and search_specs for numeric constraints, find_equivalents for
alternatives, and find_mounts / check_mount for dimensional screening. For a
beam expander start with design_expander. Use build_bom to account for inventory.
* Prices are snapshots. Check catalog_price and price_stale; availability is not guaranteed.
* Lens prescriptions were parsed from vendor drawings and verified by ray tracing against
  the stated focal length / back focal length.
* Units: mm, nm, prices in the listed currency.
"""

mcp = MCPServer(name="optoparts", instructions=INSTRUCTIONS)


@mcp.tool()
def search_parts(
    category: str | None = None,  # lens, mirror, waveplate, filter, beamsplitter, polarizer, window, prism, asphere, cylindrical-lens, oap-mirror, grating, objective, fiber-collimator, optomechanics, imaging-lens, detector, catalog-lens, catalog-mirror, catalog-waveplate
    lens_type: Literal["plano-convex", "plano-concave", "bi-convex", "bi-concave", "positive-meniscus",
                       "negative-meniscus", "achromatic-doublet"] | None = None,
    mirror_shape: Literal["flat", "concave", "convex"] | None = None,
    efl_mm: float | None = None,
    efl_tolerance_pct: float = 5.0,
    diameter_mm: float | None = None,
    wavelength_nm: float | None = None,
    material: str | None = None,
    max_price: float | None = None,
    text: str | None = None,
    subtype: str | None = None,
    vendor: str | None = None,
    priced_only: bool = False,
    with_spectrum: bool = False,
    mount: str | None = None,
    magnification_x: float | None = None,
    sort: Literal["price", "efl"] = "price",
    limit: int = 20,
) -> dict:
    """Search optical and mechanical parts. Use subtype for component types like lens-tube.

    priced_only: exclude catalog and Zemax entries with no offer.
    with_spectrum: require a vendor curve or digitized filter plot available through get_spectrum.
    mount: exact mount designation such as C-Mount or S-Mount (case insensitive).
    magnification_x: nominal magnification, e.g. 0.5 for a 0.5X telecentric lens.
    efl_mm: focal length (negative for diverging lenses; ROC/2 for mirrors).
    diameter_mm: e.g. 12.7 (1/2"), 25.4 (1"), 50.8 (2").
    wavelength_nm: only parts whose coating (or bare material) covers this wavelength.
    text: words that must all appear in title/part number.
    """
    return store.search(category=category, lens_type=lens_type, mirror_shape=mirror_shape, efl_mm=efl_mm,
                        efl_tolerance_pct=efl_tolerance_pct, diameter_mm=diameter_mm,
                        wavelength_nm=wavelength_nm, material=material, max_price=max_price,
                        text=text, subtype=subtype, sort=sort, limit=limit,
                        mount=mount, magnification_x=magnification_x, vendor=vendor, priced_only=priced_only,
                        with_spectrum=with_spectrum)


@mcp.tool()
def spec_fields() -> dict[str, str]:
    """List supported search_specs constraint names, meanings and units."""
    return engineering.fields()


@mcp.tool()
def search_specs(constraints: dict[str, dict[str, StrictFloat]], category: str | None = None,
                 vendor: str | None = None, limit: StrictInt = 20) -> dict[str, Any]:
    """Require all inclusive min/max bounds, e.g. {"travel_mm":{"min":10,"max":50}}.

    Use spec_fields for names and units. Parts missing a constrained value never match.
    """
    return engineering.search_specs(constraints, category=category, vendor=vendor, limit=limit)


@mcp.tool()
def find_equivalents(part_id: str, efl_tolerance_pct: StrictFloat = 5.0, diameter_tolerance_mm: StrictFloat = 0.0,
                     wavelength_nm: StrictFloat | None = None, limit: StrictInt = 10) -> dict[str, Any]:
    """Screen other vendors' lenses by signed EFL, diameter and optional listed wavelength coverage.

    Results are approximate, not verified replacements; check reported differences and missing specs.
    """
    return equivalents.find_equivalents(part_id, efl_tolerance_pct=efl_tolerance_pct,
                                        diameter_tolerance_mm=diameter_tolerance_mm,
                                        wavelength_nm=wavelength_nm, limit=limit)


@mcp.tool()
def find_mounts(part_id: str, limit: StrictInt = 10) -> dict[str, Any]:
    """Find holders for a round lens ID. Diameter matches with unknown thickness fit rank last."""
    return compatibility.find_mounts(part_id, limit=limit)


@mcp.tool()
def check_mount(optic_id: str, mount_id: str) -> dict[str, Any]:
    """Check a round lens and holder by ID for diameter and edge thickness fit, not guaranteed retention."""
    return compatibility.check(get_part(optic_id), get_part(mount_id))


@mcp.tool()
def build_bom(part_ids: list[str], inventory: dict[str, StrictInt] | None = None,
              budget: StrictFloat | None = None, currency: str = "USD") -> dict[str, Any]:
    """Price a bill of materials. Repeat IDs for quantity; inventory maps IDs to on-hand counts.

    Only shortfalls count toward budget. No currency conversion; total is null if incomplete.
    """
    return bom.build_bom(part_ids, inventory=inventory, budget=budget, currency=currency)


class GaussianLens(TypedDict):
    z_mm: StrictFloat
    efl_mm: StrictFloat
    clear_aperture_mm: NotRequired[StrictFloat | None]


@mcp.tool()
def propagate_gaussian(wavelength_nm: StrictFloat, waist_radius_mm: StrictFloat, elements: list[GaussianLens],
                       m2: StrictFloat = 1.0, waist_z_mm: StrictFloat = 0.0,
                       output_z_mm: StrictFloat | None = None) -> dict[str, Any]:
    """Propagate a circular Gaussian beam (1/e² intensity radius) through thin lenses in air.

    Use absolute z_mm in ascending order, signed efl_mm, optional clear aperture diameter.
    Pass [] for free space. Output defaults to the last lens plane or the incident waist.
    """
    return gaussian.propagate(wavelength_nm, waist_radius_mm, elements, m2=m2,
                              waist_z_mm=waist_z_mm, output_z_mm=output_z_mm)


@mcp.tool()
def spectral_stack(part_ids: list[str], wavelengths_nm: list[StrictFloat],
                   max_gap_nm: StrictFloat = 1.0) -> dict[str, Any]:
    """Estimate single-pass filter stack power transmission fractions from vendor curves.

    Repeat IDs for multiple filters. Set max_gap_nm=0 for exact samples only. Unknowns stay null.
    """
    return throughput.spectral_stack(part_ids, wavelengths_nm, max_gap_nm=max_gap_nm)


@mcp.tool()
def plan_assembly(optic_ids: list[str], beam_height_mm: StrictFloat | None = None, include_base: StrictBool = False,
                  inventory: dict[str, StrictInt] | None = None, budget: StrictFloat | None = None,
                  currency: str = 'USD', limit: StrictInt = 3) -> dict[str, Any]:
    """Rank draft mounts and grouped BOMs for 1–16 round lens IDs, repeats create separate stations.

    include_base requires a direct base candidate. Beam height is conditional only, never verified.
    Check unresolved stations, missing evidence and prices. limit sets search width and result cap (1–8).
    """
    return assembly.plan_assembly(optic_ids, beam_height_mm, include_base, inventory, budget, currency, limit)


@mcp.tool()
def check_mounting_chain(part_ids: list[str], beam_height_mm: StrictFloat | None = None) -> dict[str, Any]:
    """Screen adjacent IDs in optic, holder, post, post holder, base, breadboard order. Missing evidence stays unknown."""
    return mounting.check_mounting_chain(part_ids, beam_height_mm)


@mcp.tool()
def select_imaging_lens(sensor_width_mm: StrictFloat, sensor_height_mm: StrictFloat,
                        pixels_x: StrictInt, pixels_y: StrictInt, field_width_mm: StrictFloat,
                        feature_um: StrictFloat | None = None, min_pixels: StrictFloat = 2.0,
                        mount: str | None = None, limit: StrictInt = 5) -> dict[str, Any]:
    """Screen fixed-magnification lenses for field width and geometric sampling, not resolved contrast."""
    return imaging.select_imaging_lens(sensor_width_mm, sensor_height_mm, pixels_x, pixels_y,
                                       field_width_mm, feature_um, min_pixels, mount, limit)


@mcp.tool()
def select_focusing_lens(wavelength_nm: StrictFloat, input_diameter_mm: StrictFloat,
                         working_distance_mm: StrictFloat, tolerance_pct: StrictFloat = 5.0,
                         budget: StrictFloat | None = None, currency: str = 'USD', limit: StrictInt = 5) -> dict[str, Any]:
    """Find lenses focusing a hard-edged collimated beam at a working distance from the rear lens vertex."""
    return focusing.select_focusing_lens(wavelength_nm, input_diameter_mm, working_distance_mm,
                                          tolerance_pct, budget, currency, limit)


@mcp.tool()
def design_relay(wavelength_nm: StrictFloat, magnification: StrictFloat, input_na: StrictFloat,
                 tolerance_pct: StrictFloat = 2.0, max_length_mm: StrictFloat = 500.0,
                 budget: StrictFloat | None = None, currency: str = 'USD', limit: StrictInt = 3) -> dict[str, Any]:
    """Design an inverted 4f relay. Use positive target magnitude, object NA, total object-to-image length.

    Pass the result's image_distance_mm to simulation and export to preserve the fixed image plane.
    """
    return relay.design_relay(wavelength_nm, magnification, input_na, tolerance_pct, max_length_mm,
                              budget, currency, limit)


@mcp.tool()
def design_expander(wavelength_nm: StrictFloat, input_diameter_mm: StrictFloat, magnification: StrictFloat,
                    m2: StrictFloat = 1.0, tolerance_pct: StrictFloat = 2.0, max_length_mm: StrictFloat = 300.0,
                    inventory: dict[str, StrictInt] | None = None, budget: StrictFloat | None = None,
                    currency: str = "USD", inventory_only: StrictBool = False, limit: StrictInt = 3,
                    architecture: Literal['galilean', 'keplerian'] = 'galilean') -> dict[str, Any]:
    """Design an expander from the input 1/e² waist diameter. Keplerian designs have a real internal focus.

    Set magnification tolerance in percent and maximum length in mm. Inventory maps part IDs to
    counts on hand; inventory_only restricts designs to stock. Budget is in the requested currency.
    """
    from .prototype import design_expander as design
    return design(wavelength_nm=wavelength_nm, input_diameter_mm=input_diameter_mm,
                  magnification=magnification, m2=m2, tolerance_pct=tolerance_pct,
                  max_length_mm=max_length_mm, inventory=inventory, budget=budget,
                  currency=currency, inventory_only=inventory_only, limit=limit, architecture=architecture)


@mcp.tool()
def get_spectrum(part_id: str, min_nm: float = 0, max_nm: float | None = None) -> dict:
    """Vendor reference or digitized plot: wavelength nm and transmission %. Check kind and warnings.
    Use inclusive min_nm and max_nm to limit large spectra. Only stored points are returned.
    """
    record = store.spectrum(part_id, min_nm, float('inf') if max_nm is None else max_nm)
    if record is None:
        raise ValueError(f'No spectrum for {part_id}')
    return record


@mcp.tool()
def get_part(part_id: str) -> dict:
    """Full record for a part id like 'thorlabs:AC254-050-A': prescription, coating, offer, sources, checks."""
    d = store.get(part_id)
    if d is None:
        raise ValueError(f"unknown part {part_id!r}; use search_parts")
    return d


def _system_elements(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not elements:
        raise ValueError("expected at least one lens or mirror")
    resolved = []
    for i, element in enumerate(elements):
        part = get_part(element["part_id"])
        category = part["category"]
        if category not in ("lens", "mirror") or not part.get(category):
            raise ValueError(f"{part['id']} ({category}) is catalog-only; "
                             "ray tracing and export require lens or mirror prescriptions")
        resolved.append({"part": part, "gap_before_mm": 0.0 if i == 0 else float(element.get("gap_before_mm", 0.0)),
                         "flipped": bool(element.get("flipped", False))})
    return resolved


@mcp.tool()
def simulate_system(
    elements: list[dict[str, Any]],
    wavelength_nm: float,
    source: dict[str, Any],
    image_distance_mm: float | None = None,
    focus: Literal["paraxial", "best"] = "best",
) -> dict:
    """Ray-trace a sequential on-axis system built from database parts.

    elements: in light order, each {"part_id": str, "gap_before_mm": float, "flipped": bool}.
      gap_before_mm is the air gap from the previous element's last surface vertex (for the first
      element it is ignored). flipped=true reverses the part (e.g. plano-convex flat side first).
      Lenses are stored in their recommended orientation (curved side toward collimated light).
      Mirrors reverse the beam; subsequent gaps continue along the reflected beam (fold geometry
      is unfolded; tilt aberrations are not modelled).
    source: {"type":"collimated","beam_diameter_mm":D,"field_angle_deg":0}
         or {"type":"point","distance_mm":d,"na":0.1}
    image_distance_mm: fixed image plane distance after the last surface; otherwise focus is
      'best' (min RMS spot) or 'paraxial'.
    Returns EFL (collimated input), image distance, RMS/max spot radius (um), Airy radius, NA,
    vignetting, or for afocal systems the output beam diameter/divergence. See bom for grouped
    prices and currency. total_price is null for missing prices or mixed currencies.
    """
    els = _system_elements(elements)
    res = optics.simulate(els, wavelength_nm, source, image_distance_mm=image_distance_mm, focus=focus)
    ids = [e["part"]["id"] for e in els]
    currencies = {code.upper() for e in els if (code := (e["part"].get("offer") or {}).get("currency"))}
    currency = currencies.pop() if len(currencies) == 1 else "USD"
    costs = bom.build_bom(ids, currency=currency)
    res["bom"] = costs
    # Retain the original per-element order and shape, with quantity-tier pricing.
    lines = {line["id"]: line for line in costs["lines"]}
    res["bill_of_materials"] = [{"id": pid, "price": lines[pid]["unit_price"],
                                 "currency": lines[pid]["currency"]} for pid in ids]
    res["total_price"] = None if costs["total"] is None else round(costs["total"], 2)
    return res


@mcp.tool()
def export_system(
    elements: list[dict[str, Any]],
    wavelength_nm: float,
    source: dict[str, Any],
    format: Literal["zmx", "optiland"],
    image_distance_mm: float | None = None,
) -> dict:
    """Export a system of database parts for detailed analysis in another optical design tool.

    elements / source / image_distance_mm: same as simulate_system (in light order, each
      {"part_id", "gap_before_mm", "flipped"}). Without image_distance_mm the image surface is
      placed at the paraxial focus.
    format: 'zmx' = Zemax OpticStudio sequential lens file (legacy .ZMX text; save `content` to
      the returned filename and open it in OpticStudio); 'optiland' = standalone Python script
      for the open-source Optiland package (pip install optiland; run it or import build()).
    Stop on the first surface, entrance pupil = beam diameter there; mirrors use negative
    thicknesses after reflection (Zemax convention); clear apertures become circular apertures.
    Returns {"format", "filename", "content"}.
    """
    els = _system_elements(elements)
    if format == "zmx":
        content = export.to_zmx(els, wavelength_nm, source, image_distance_mm=image_distance_mm)
    elif format == "optiland":
        content = export.to_optiland_python(els, wavelength_nm, source, image_distance_mm=image_distance_mm)
    else:
        raise ValueError("format must be 'zmx' or 'optiland'")
    return {"format": format, "filename": export.filename_for(els, format), "content": content}


@mcp.tool()
def refractive_index(material: str, wavelength_nm: float) -> dict:
    """Refractive index of a glass/crystal (Schott, Ohara, CDGM, Hoya, Sumita catalogs + common crystals)."""
    m = materials.get(material)
    return {"material": m.name, "wavelength_nm": wavelength_nm, "n": m.n(wavelength_nm),
            "valid_range_nm": [m.range_um[0] * 1000, m.range_um[1] * 1000], "source": "refractiveindex.info (CC0)"}


@mcp.tool()
def database_stats() -> dict:
    """Counts of parts by type, vendors covered and oldest price snapshot."""
    return store.stats()


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()

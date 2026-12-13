"""MCP server: lets AI agents search purchasable optics and simulate systems built from them."""
from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from . import export, materials, optics, store

INSTRUCTIONS = """\
optoparts: a searchable database of optics and optomechanics. Only supported lens and
mirror prescriptions can be ray traced.

Typical workflow: search_parts -> get_part -> simulate_system -> iterate.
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
    vignetting, or for afocal systems the output beam diameter/divergence.
    """
    els = []
    for i, e in enumerate(elements):
        d = store.get(e["part_id"])
        if d is None:
            raise ValueError(f"unknown part {e['part_id']!r}")
        els.append({"part": d, "gap_before_mm": 0.0 if i == 0 else float(e.get("gap_before_mm", 0.0)),
                    "flipped": bool(e.get("flipped", False))})
    res = optics.simulate(els, wavelength_nm, source, image_distance_mm=image_distance_mm, focus=focus)
    res["bill_of_materials"] = [{"id": x["part"]["id"], "price": x["part"]["offer"]["unit_price"],
                                 "currency": x["part"]["offer"]["currency"]} for x in els]
    res["total_price"] = round(sum(x["price"] for x in res["bill_of_materials"]), 2)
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
    els = []
    for i, e in enumerate(elements):
        d = store.get(e["part_id"])
        if d is None:
            raise ValueError(f"unknown part {e['part_id']!r}")
        els.append({"part": d, "gap_before_mm": 0.0 if i == 0 else float(e.get("gap_before_mm", 0.0)),
                    "flipped": bool(e.get("flipped", False))})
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

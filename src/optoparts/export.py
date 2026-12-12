"""Export systems built from database parts to other optical design tools.

* :func:`to_zmx` – Zemax OpticStudio sequential lens file (legacy text ``.ZMX`` format).
* :func:`to_optiland_python` – a standalone Python script building the same system with
  Optiland (https://optiland.readthedocs.io).

``elements`` use the same structure as :func:`optoparts.optics.simulate`:
``[{'part': part_dict, 'gap_before_mm': float, 'flipped': bool}]``.

Surface geometry is taken from :func:`optoparts.optics.build_system`, whose curvatures are
already in the global (Zemax) sign convention: after a mirror, light travels towards -z,
thicknesses become negative and radii keep their global sign, exactly as in OpticStudio.
The stop is placed on the first surface and the entrance pupil diameter equals the beam
diameter at that surface (collimated: ``beam_diameter_mm``; point source:
``2 * d * tan(asin(na))``), which is how :func:`optics.simulate` launches rays.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from . import materials, optics

# ------------------------------------------------------------------ materials

_SPEC_CATALOGS = {"schott": "SCHOTT", "ohara": "OHARA", "cdgm": "CDGM", "hoya": "HOYA", "sumita": "SUMITA"}

# crystal file stem -> (Zemax name, Zemax catalog, Optiland (name, reference), refractiveindex.info path)
# The optoparts crystal files are verbatim refractiveindex.info entries; the paths below are the
# identical source files (same coefficients) shipped in Optiland's database.
_CRYSTALS = {
    "FUSED_SILICA": ("F_SILICA", "MISC", ("SiO2", "Malitson"), "main/SiO2/Malitson.yml"),
    "CAF2": ("CAF2", "MISC", ("CaF2", "Malitson"), "main/CaF2/Malitson.yml"),
    "BAF2": ("BAF2", "MISC", ("BaF2", "Malitson"), "main/BaF2/Malitson.yml"),
    "MGF2": ("MGF2", "MISC", ("MgF2", "Dodge-o"), "main/MgF2/Dodge-o.yml"),
    "SAPPHIRE": ("SAPPHIRE", "MISC", ("Al2O3", "Malitson-o"), "main/Al2O3/Malitson-o.yml"),
    "GE": ("GERMANIUM", "INFRARED", ("Ge", "Burnett"), "main/Ge/Burnett.yml"),
    "SI": ("SILICON", "INFRARED", ("Si", "Li-293K"), "main/Si/Li-293K.yml"),
    "ZNSE": ("ZNSE", "INFRARED", ("ZnSe", "Connolly"), "main/ZnSe/Connolly.yml"),
    "ZNS": ("CLEARTRAN", "INFRARED", ("ZnS", "Debenham"), "main/ZnS/Debenham.yml"),
}


@dataclass(frozen=True)
class GlassRef:
    name: str                 # optoparts material name as stored in the part
    zemax_name: str
    zemax_catalog: str | None
    optiland_name: str
    optiland_reference: str | None
    rii_path: str | None      # path inside refractiveindex.info 'data-nk' tree
    crystal: bool
    note: str = ""


def glass_ref(name: str) -> GlassRef:
    """Map an optoparts material name to Zemax catalog / Optiland database identifiers."""
    p = materials.resolve(name)
    if p is None:
        return GlassRef(name, name.upper(), None, name, None, None, False,
                        f"material {name!r} not in optoparts database; check manually")
    if p.parent.name == "crystal":
        zn, zc, (on, oref), rii = _CRYSTALS.get(p.stem, (p.stem, "MISC", (p.stem, None), None))
        note = (f"crystal {p.stem} (refractiveindex.info {rii or p.name}); Zemax {zc} catalog name "
                f"{zn} is an approximate equivalent: check the grade (e.g. UV/IR fused silica, "
                f"orientation for birefringent crystals)")
        return GlassRef(name, zn, zc, on, oref, rii, True, note)
    vendor = p.parent.name
    return GlassRef(name, p.stem, _SPEC_CATALOGS.get(vendor, vendor.upper()), p.stem, vendor,
                    f"glass/{vendor}/{p.name}", False)


def _nd_vd(name: str) -> tuple[float, float]:
    try:
        nd, nf, nc = (materials.n(name, w) for w in (587.5618, 486.1327, 656.2725))
        return nd, (nd - 1) / (nf - nc)
    except (ValueError, KeyError, ZeroDivisionError):
        return 0.0, 0.0


# ------------------------------------------------------------------ common layout

@dataclass
class _Row:
    curv: float               # global curvature (1/mm)
    thickness: float          # signed distance to the next surface (global z difference)
    material: str             # 'AIR', 'MIRROR' or optoparts material name
    semi_clear: float
    semi_mech: float
    mirror: bool
    part_id: str
    label: str
    mirror_thickness: float | None = None


@dataclass
class _Layout:
    rows: list[_Row]
    object_distance: float | None      # None = infinity
    epd: float
    na: float | None
    field: tuple[str, float] | None    # ('angle', deg) or ('height', mm)
    image_distance: float              # signed (global) thickness of last surface
    image_note: str


def _layout(elements, wavelength_nm, source, image_distance_mm) -> _Layout:
    if not elements:
        raise ValueError("empty system")
    surfs = optics.build_system(elements)
    rows: list[_Row] = []
    k = 0
    direction = 1.0
    for e in elements:
        part = e["part"]
        local, _ = optics.element_surfaces(part, e.get("flipped", False))
        spec = part.get("lens") or part.get("mirror") or {}
        semi_mech = spec.get("diameter_mm", 0.0) / 2
        for j, (_R, _th, mat, semi, mirror) in enumerate(local):
            s = surfs[k]
            rows.append(_Row(curv=s.c, thickness=0.0, material="MIRROR" if mirror else mat,
                             semi_clear=semi, semi_mech=max(semi_mech, semi), mirror=mirror,
                             part_id=part["id"],
                             label=f"{part['id']} s{j + 1}" + (" (flipped)" if e.get("flipped") else ""),
                             mirror_thickness=spec.get("thickness_mm") if mirror else None))
            if mirror:
                direction = -direction
            k += 1
    for i in range(len(rows) - 1):
        rows[i].thickness = round(surfs[i + 1].z - surfs[i].z, 9) + 0.0

    stype = source.get("type", "collimated")
    if stype == "collimated":
        obj, epd, na = None, float(source["beam_diameter_mm"]), None
        ang = float(source.get("field_angle_deg", 0.0))
        field = ("angle", ang) if ang else None
    else:
        obj = float(source["distance_mm"])
        na = float(source["na"])
        epd = 2 * obj * math.tan(math.asin(na))
        h = float(source.get("height_mm", 0.0))
        field = ("height", h) if h else None

    if image_distance_mm is not None:
        dist, note = float(image_distance_mm), "user-specified image distance"
    else:
        sim = optics.simulate(elements, wavelength_nm, source, focus="paraxial")
        dist = sim.get("paraxial_image_distance_mm")
        if dist is None:
            dist, note = 0.0, "afocal system: image surface placed at the last surface"
        else:
            note = "image at paraxial focus (optoparts.optics.simulate)"
    return _Layout(rows, obj, epd, na, field, direction * dist, note)


def _ascii(s: str) -> str:
    s = s.replace("Ø", "D").replace("µ", "u").replace("λ", "lambda").replace('"', "in")
    return re.sub(r"[^\x20-\x7e]", "", s).strip()


def _f(x: float) -> str:
    return f"{x:.15G}" if x != 0 else "0"


# ------------------------------------------------------------------ Zemax

def to_zmx(elements: list[dict], wavelength_nm: float, source: dict,
           image_distance_mm: float | None = None, name: str | None = None) -> str:
    """Sequential Zemax OpticStudio lens file (legacy .ZMX text format, ASCII).

    Mirrors are ``GLAS MIRROR`` surfaces (plus ``MIRR`` substrate info); thicknesses after
    an odd number of mirrors are negative, as OpticStudio expects. Each surface has a
    ``COMM`` comment with the part id; ``CLAP`` (circular aperture) clips rays at the clear
    aperture like optoparts does, and ``DIAM`` holds the mechanical semi-diameter.
    """
    lay = _layout(elements, wavelength_nm, source, image_distance_mm)
    refs = {r.material: glass_ref(r.material) for r in lay.rows if r.material not in ("AIR", "MIRROR")}
    catalogs: list[str] = []
    for g in refs.values():
        if g.zemax_catalog and g.zemax_catalog not in catalogs:
            catalogs.append(g.zemax_catalog)
    title = name or "optoparts: " + " + ".join(dict.fromkeys(r.part_id for r in lay.rows))
    L = ["VERS 190513 80 123457",
         "MODE SEQ",
         f"NAME {_ascii(title)}",
         "NOTE 0 Exported by optoparts from purchasable catalogue parts",
         "UNIT MM X W X CM MR CPMM",
         f"ENPD {_f(lay.epd)}"]
    if lay.field is None:
        fy = [0.0]
        ftyp = 0 if lay.object_distance is None else 1
    else:
        fy = [0.0, lay.field[1]]
        ftyp = 0 if lay.field[0] == "angle" else 1
    L.append(f"FTYP {ftyp} 0 {len(fy)} 1 0 0 0")
    L.append("XFLN " + " ".join("0" for _ in fy))
    L.append("YFLN " + " ".join(_f(v) for v in fy))
    L.append("FWGN " + " ".join("1" for _ in fy))
    L.append(f"WAVM 1 {_f(wavelength_nm / 1000.0)} 1")
    L.append("PWAV 1")
    L.append("GCAT " + " ".join(catalogs or ["SCHOTT"]))
    if lay.na is not None:
        L.append(f"NOTE 0 point source NA {lay.na:g}: ENPD = 2*d*tan(asin(NA)) at the stop (surface 1)")

    def surf(idx, lines):
        L.append(f"SURF {idx}")
        L.extend("  " + x for x in lines)

    # object
    surf(0, ["TYPE STANDARD", "CURV 0", "DISZ " + ("INFINITY" if lay.object_distance is None
                                                     else _f(lay.object_distance)),
             "DIAM 0 0 0 0 1 \"\""])
    for i, r in enumerate(lay.rows, start=1):
        lines = ["TYPE STANDARD"]
        if i == 1:
            lines.append("STOP")
        comm = r.label
        lines.append(f"CURV {_f(r.curv)}")
        if r.mirror:
            lines.append("MIRR 2 0")
        thick = r.thickness if i < len(lay.rows) else lay.image_distance
        lines.append(f"DISZ {_f(thick)}")
        if r.mirror:
            lines.append("GLAS MIRROR 0 0 0 0 0 0 0 0 0 0")
        elif r.material.upper() != "AIR":
            g = refs[r.material]
            nd, vd = _nd_vd(r.material)
            lines.append(f"GLAS {g.zemax_name} 0 0 {nd:.6f} {vd:.4f} 0 0 0 0 0 0")
            if g.crystal or g.note:
                comm += f" | {g.note}"
        lines.insert(1 if i != 1 else 2, f"COMM {_ascii(comm)}")
        lines.append(f"DIAM {_f(r.semi_mech)} 1 0 0 1 \"\"")
        lines.append(f"CLAP 0 {_f(r.semi_clear)}")
        surf(i, lines)
    surf(len(lay.rows) + 1, ["TYPE STANDARD", f"COMM image ({_ascii(lay.image_note)})", "CURV 0",
                             "DISZ 0", "DIAM 0 0 0 0 1 \"\""])
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ Optiland

def to_optiland_python(elements: list[dict], wavelength_nm: float, source: dict,
                       image_distance_mm: float | None = None) -> str:
    """Standalone Python script that builds the same system with Optiland (>= 0.5).

    Glasses are loaded from the refractiveindex.info files bundled with Optiland (the same
    source data optoparts uses), falling back to Optiland's name/manufacturer lookup.
    """
    lay = _layout(elements, wavelength_nm, source, image_distance_mm)
    refs = {r.material: glass_ref(r.material) for r in lay.rows if r.material not in ("AIR", "MIRROR")}
    var = {m: "M_" + re.sub(r"\W", "_", m.upper()) for m in refs}
    parts = list(dict.fromkeys(r.part_id for r in lay.rows))
    src_desc = repr({k: v for k, v in source.items()})
    out = [
        '"""Optiland model exported by optoparts.',
        "",
        "Parts (light order): " + ", ".join(parts),
        f"Wavelength: {wavelength_nm:g} nm; source: {_ascii(src_desc)}",
        f"Image: {lay.image_note}",
        "",
        "Requires: pip install optiland",
        '"""',
        "from importlib import resources",
        "",
        "import optiland.backend as be",
        "from optiland.materials import Material, MaterialFile",
        "from optiland.optic import Optic",
        "",
        "",
        "def glass(name, reference, rii_path=None):",
        '    """Exact refractiveindex.info file bundled with Optiland if present, else catalog lookup."""',
        "    if rii_path:",
        "        try:",
        '            f = resources.files("optiland.database").joinpath("data-nk", *rii_path.split("/"))',
        "            if f.is_file():",
        "                return MaterialFile(str(f))",
        "        except (ModuleNotFoundError, FileNotFoundError):",
        "            pass",
        "    return Material(name, reference)",
        "",
        "",
    ]
    for m, g in refs.items():
        comment = f"  # {g.note}" if g.crystal else ""
        out.append(f"{var[m]} = glass({g.optiland_name!r}, {g.optiland_reference!r}, {g.rii_path!r}){comment}")
    out += ["", "", "def build():", "    lens = Optic()",
            "    obj_t = " + ("be.inf" if lay.object_distance is None else repr(lay.object_distance)),
            "    lens.surfaces.add(index=0, radius=be.inf, thickness=obj_t)"]
    n = len(lay.rows)
    for i, r in enumerate(lay.rows, start=1):
        radius = "be.inf" if r.curv == 0 else repr(round(1.0 / r.curv, 9))
        thick = r.thickness if i < n else lay.image_distance
        args = [f"index={i}", f"radius={radius}", f"thickness={thick!r}"]
        if r.mirror:
            args.append('material="mirror"')
        elif r.material.upper() != "AIR":
            args.append(f"material={var[r.material]}")
        if i == 1:
            args.append("is_stop=True")
        args.append(f"aperture={2 * r.semi_clear!r}")
        args.append(f"comment={_ascii(r.label)!r}")
        out.append(f"    lens.surfaces.add({', '.join(args)})")
    out.append(f"    lens.surfaces.add(index={n + 1})  # image")
    out.append(f'    lens.set_aperture(aperture_type="EPD", value={lay.epd!r})')
    if lay.field is not None and lay.field[0] == "height":
        out.append('    lens.fields.set_type(field_type="object_height")')
    else:
        out.append('    lens.fields.set_type(field_type="angle")')
    out.append("    lens.fields.add(y=0.0)")
    if lay.field is not None:
        out.append(f"    lens.fields.add(y={lay.field[1]!r})")
    out.append(f"    lens.wavelengths.add(value={wavelength_nm / 1000.0!r}, is_primary=True)")
    direction = -1 if sum(r.mirror for r in lay.rows) % 2 else 1
    out += ["    return lens", "", "",
            f"OUTPUT_DIRECTION = {direction}  # +1: light leaves along +z, -1: along -z (after mirrors)",
            "",
            "",
            "def scalar(x):",
            "    return float(be.to_numpy(x).ravel()[0])",
            "",
            "",
            "def paraxial_image_distance(lens):",
            '    """Distance from the last surface to the paraxial focus, measured along the light."""',
            "    ya, ua = lens.paraxial.marginal_ray()",
            "    z_focus = scalar(lens.surfaces[-1].geometry.cs.z) - scalar(ya[-1]) / scalar(ua[-1])",
            "    return (z_focus - scalar(lens.surfaces[-2].geometry.cs.z)) * OUTPUT_DIRECTION",
            "",
            "",
            'if __name__ == "__main__":',
            "    lens = build()",
            "    try:",
            '        print("EFL (mm):", scalar(lens.paraxial.f2()))',
            '        print("paraxial image distance (mm):", paraxial_image_distance(lens))',
            "    except Exception as exc:  # e.g. afocal systems",
            '        print("paraxial data n/a:", exc)',
            "    lens.info()",
            ""]
    return "\n".join(out)


def filename_for(elements: list[dict], fmt: str) -> str:
    stem = "_".join(dict.fromkeys(e["part"].get("part_number") or e["part"]["id"].split(":")[-1]
                                  for e in elements)) or "system"
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", stem)[:80]
    return stem + (".zmx" if fmt == "zmx" else "_optiland.py")


__all__ = ["to_zmx", "to_optiland_python", "glass_ref", "filename_for"]

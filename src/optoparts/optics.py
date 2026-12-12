"""Small sequential, rotationally-symmetric real ray tracer (spherical surfaces, mirrors).

Geometry: optical axis = z. Surfaces are placed along the direction light currently travels;
after a mirror, light travels -z and subsequent elements are placed going -z. Fold mirrors are
modelled unfolded at normal incidence (no tilt aberrations).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import materials


@dataclass
class Surf:
    z: float                  # vertex position (global)
    c: float                  # curvature 1/R in global convention (0 = flat)
    n_after: str              # medium after ('AIR', glass name); ignored for mirrors
    semi_ap: float            # semi-aperture (mm)
    mirror: bool = False
    label: str = ""


@dataclass
class TraceResult:
    P: np.ndarray             # (N,3) positions at last surface
    D: np.ndarray             # (N,3) directions after last surface
    alive: np.ndarray         # (N,) bool
    clipped_at: dict = field(default_factory=dict)


def _intersect(P, D, z0, c):
    p = P - np.array([0.0, 0.0, z0])
    if c == 0.0:
        t = -p[:, 2] / D[:, 2]
        return t, np.isfinite(t)
    F = c * np.einsum("ij,ij->i", p, p) - 2 * p[:, 2]
    G = D[:, 2] - c * np.einsum("ij,ij->i", p, D)
    disc = G * G - c * F
    ok = disc >= 0
    sq = np.sqrt(np.where(ok, disc, 0.0))
    denom = G + np.where(G >= 0, sq, -sq)
    t = np.where(denom != 0, F / np.where(denom == 0, 1, denom), np.nan)
    return t, ok & np.isfinite(t)


def trace(surfs: list[Surf], P, D, wavelength_nm: float, n_start: str = "AIR") -> TraceResult:
    P = np.array(P, float).copy()
    D = np.array(D, float).copy()
    D /= np.linalg.norm(D, axis=1)[:, None]
    alive = np.ones(len(P), bool)
    medium = n_start
    clipped = {}
    for k, s in enumerate(surfs):
        t, ok = _intersect(P, D, s.z, s.c)
        P = P + np.where(ok, t, 0.0)[:, None] * D
        r = np.hypot(P[:, 0], P[:, 1])
        newly = alive & (~ok | (r > s.semi_ap + 1e-9) | (t < -1e-9))
        if newly.any():
            clipped[s.label or f"surface {k}"] = int(newly.sum())
        alive &= ~newly
        # surface normal (unit, +z at vertex)
        N = np.stack([-s.c * P[:, 0], -s.c * P[:, 1], 1 - s.c * (P[:, 2] - s.z)], axis=1)
        N /= np.linalg.norm(N, axis=1)[:, None]
        flip = np.einsum("ij,ij->i", N, D) > 0
        N[flip] *= -1  # N now opposes D
        cos_i = -np.einsum("ij,ij->i", N, D)
        if s.mirror:
            D = D + 2 * cos_i[:, None] * N
        else:
            n1 = materials.n(medium, wavelength_nm)
            n2 = materials.n(s.n_after, wavelength_nm)
            mu = n1 / n2
            k2 = 1 - mu**2 * (1 - cos_i**2)
            tir = k2 < 0
            if (alive & tir).any():
                clipped[(s.label or f"surface {k}") + " (TIR)"] = int((alive & tir).sum())
            alive &= ~tir
            D = mu * D + (mu * cos_i - np.sqrt(np.where(tir, 0, k2)))[:, None] * N
            medium = s.n_after
        D /= np.linalg.norm(D, axis=1)[:, None]
    return TraceResult(P, D, alive, clipped)


# ---------------------------------------------------------------- system building

def element_surfaces(part: dict, flipped: bool = False) -> tuple[list[tuple], float]:
    """Return local [(R or None, thickness_after, material_after, semi_ap, mirror)] for a part dict."""
    if part["category"] == "mirror":
        m = part["mirror"]
        semi = (m.get("clear_aperture_mm") or m["diameter_mm"]) / 2
        R = None if m["shape"] == "flat" else (-m["roc_mm"] if m["shape"] == "concave" else m["roc_mm"])
        return [(R, 0.0, "MIRROR", semi, True)], 0.0
    L = part["lens"]
    semi = (L.get("clear_aperture_mm") or L["diameter_mm"]) / 2
    s = L["surfaces"]
    if not flipped:
        out = [(x["radius_mm"], x["thickness_mm"], x["material"], semi, False) for x in s]
    else:
        n = len(s)
        out = []
        for i in range(n):
            src = s[n - 1 - i]
            R = None if src["radius_mm"] is None else -src["radius_mm"]
            th = s[n - 2 - i]["thickness_mm"] if i < n - 1 else 0.0
            mat = s[n - 2 - i]["material"] if i < n - 1 else "AIR"
            out.append((R, th, mat, semi, False))
    return out, sum(x[1] for x in out)


def build_system(elements: list[dict]) -> list[Surf]:
    """elements: [{'part': part_dict, 'gap_before_mm': float, 'flipped': bool}]"""
    surfs: list[Surf] = []
    z, direction = 0.0, 1.0
    for e in elements:
        z += direction * e.get("gap_before_mm", 0.0)
        local, _ = element_surfaces(e["part"], e.get("flipped", False))
        for j, (R, th, mat, semi, mirror) in enumerate(local):
            c = 0.0 if R is None else direction / R
            surfs.append(Surf(z=z, c=c, n_after=mat, semi_ap=semi, mirror=mirror,
                              label=f"{e['part']['id']} s{j+1}"))
            if mirror:
                direction = -direction
            z += direction * th
    return surfs


# ---------------------------------------------------------------- analysis

def _pupil_grid(radius: float, rings: int = 12):
    pts = [(0.0, 0.0)]
    for i in range(1, rings + 1):
        r = radius * i / rings
        k = 6 * i
        a = 2 * np.pi * np.arange(k) / k
        pts += list(zip(r * np.cos(a), r * np.sin(a)))
    return np.array(pts)


def _launch(source: dict, z_first: float):
    """Rays starting 1 mm before the first surface (or at the point source)."""
    if source.get("type", "collimated") == "collimated":
        th = np.deg2rad(source.get("field_angle_deg", 0.0))
        xy = _pupil_grid(source["beam_diameter_mm"] / 2)
        z0 = z_first - 1.0
        # aim the beam centre at the first surface vertex
        P = np.column_stack([xy[:, 0], xy[:, 1] - np.tan(th) * 1.0, np.full(len(xy), z0)])
        D = np.tile([0.0, np.sin(th), np.cos(th)], (len(xy), 1))
        return P, D
    # point source on axis at distance d before first surface, filling NA
    d = source["distance_mm"]
    na = source["na"]
    xy = _pupil_grid(np.tan(np.arcsin(na)) * d)
    P = np.tile([0.0, source.get("height_mm", 0.0), z_first - d], (len(xy), 1))
    D = np.column_stack([xy[:, 0], xy[:, 1], np.full(len(xy), d)])
    return P, D


def _spot_at(P, D, z):
    t = (z - P[:, 2]) / D[:, 2]
    Q = P + t[:, None] * D
    return Q[:, :2]


def simulate(elements: list[dict], wavelength_nm: float, source: dict,
             image_distance_mm: float | None = None, focus: str = "paraxial") -> dict:
    """Trace a system. Returns paraxial properties and spot statistics.

    focus: 'paraxial' (image plane at paraxial focus), 'best' (min RMS spot), or ignored
    when image_distance_mm is given (distance from last surface along light direction).
    """
    surfs = build_system(elements)
    if not surfs:
        raise ValueError("empty system")
    z_first = surfs[0].z
    last = surfs[-1]

    # paraxial via near-axis real ray
    h = 1e-3
    if source.get("type", "collimated") == "collimated":
        Pp, Dp = np.array([[0, h, z_first - 1.0]]), np.array([[0, 0, 1.0]])
    else:
        d = source["distance_mm"]
        Pp, Dp = np.array([[0, 0, z_first - d]]), np.array([[0, h / d, 1.0]])
    pr = trace(surfs, Pp, Dp, wavelength_nm)
    yo, uo = pr.P[0, 1], pr.D[0, 1] / abs(pr.D[0, 2])
    out_dir = float(np.sign(pr.D[0, 2]))
    result: dict = {"wavelength_nm": wavelength_nm, "output_direction": "+z" if out_dir > 0 else "-z",
                    "surfaces": len(surfs)}
    track = abs(surfs[-1].z - surfs[0].z) + 1.0
    # nearly afocal: focal length > 1000x the system length (e.g. a slightly detuned telescope)
    afocal = abs(uo) < 1e-12 or abs(h / uo) > 1e3 * track
    if source.get("type", "collimated") == "collimated":
        if afocal:
            result["afocal"] = True
            result["beam_magnification"] = yo / h
            if abs(uo) > 1e-12:
                result["residual_efl_mm"] = -h / uo
        else:
            result["afocal"] = False
            result["efl_mm"] = -h / uo
        par_img = None if afocal else -yo / uo  # distance from last surface along out_dir
    else:
        par_img = None if afocal else -yo / uo
        result["afocal"] = afocal
    result["paraxial_image_distance_mm"] = par_img

    P0, D0 = _launch(source, z_first)
    tr = trace(surfs, P0, D0, wavelength_nm)
    alive = tr.alive
    result["rays_launched"] = int(len(P0))
    result["rays_vignetted"] = int((~alive).sum())
    result["clipping"] = tr.clipped_at
    if alive.sum() < 3:
        result["error"] = "almost all rays blocked"
        return _plain(result)
    P, D = tr.P[alive], tr.D[alive]

    if afocal and image_distance_mm is None:
        # report output beam
        result["output_beam_diameter_mm"] = float(2 * np.hypot(P[:, 0], P[:, 1]).max())
        result["output_divergence_mrad_rms"] = float(1e3 * np.sqrt(np.mean(D[:, 0]**2 + D[:, 1]**2)))
        return _plain(result)

    def rms_at(dist):
        sp = _spot_at(P, D, last.z + out_dir * dist)
        c = sp.mean(axis=0)
        return float(np.sqrt(np.mean(np.sum((sp - c) ** 2, axis=1)))), sp, c

    if image_distance_mm is not None:
        dist = image_distance_mm
    elif focus == "best" and par_img is not None:
        lo, hi = par_img - max(5.0, 0.2 * abs(par_img)), par_img + max(5.0, 0.2 * abs(par_img))
        for _ in range(80):  # golden-section search
            a, b = lo + 0.382 * (hi - lo), lo + 0.618 * (hi - lo)
            if rms_at(a)[0] < rms_at(b)[0]:
                hi = b
            else:
                lo = a
        dist = (lo + hi) / 2
    else:
        dist = par_img
    rms, sp, c = rms_at(dist)
    r_max = float(np.sqrt(np.sum((sp - c) ** 2, axis=1)).max())
    result.update({
        "image_distance_mm": float(dist),
        "spot_rms_radius_um": rms * 1e3,
        "spot_max_radius_um": r_max * 1e3,
        "spot_centroid_mm": [float(c[0]), float(c[1])],
    })
    # diffraction reference from image-space marginal angle
    sin_u = float(np.max(np.hypot(D[:, 0], D[:, 1])))
    if sin_u > 0:
        result["image_space_na"] = sin_u
        result["airy_radius_um"] = 0.61 * wavelength_nm * 1e-3 / sin_u
        result["diffraction_limited"] = bool(result["spot_rms_radius_um"] < result["airy_radius_um"])
    return _plain(result)


def _plain(o):
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    return o

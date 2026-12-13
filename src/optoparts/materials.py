"""Refractive index from refractiveindex.info database files (CC0), vendored in data/materials.

Formula definitions: https://refractiveindex.info/database/doc/Dispersion%20formulas.pdf
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

MATERIALS_DIR = Path(__file__).resolve().parents[2] / "data" / "materials"

# Vendor/trade names -> canonical file stem. Keys are normalised with _norm().
ALIASES = {
    "UVFS": "FUSED_SILICA", "FUSEDSILICA": "FUSED_SILICA", "SIO2": "FUSED_SILICA",
    "UVFUSEDSILICA": "FUSED_SILICA", "SYNTHETICFUSEDSILICA": "FUSED_SILICA", "F_SILICA": "FUSED_SILICA", "CORNING7980": "FUSED_SILICA",
    "CALCIUMFLUORIDE": "CAF2", "SAPPHIRE": "SAPPHIRE", "AL2O3": "SAPPHIRE",
    "ZINCSELENIDE": "ZNSE", "ZINCSULFIDE": "ZNS", "GERMANIUM": "GE", "SILICON": "SI",
    "MAGNESIUMFLUORIDE": "MGF2", "BARIUMFLUORIDE": "BAF2",
    # legacy Schott names -> current equivalents
    "BK7": "N-BK7", "LAKN22": "N-LAK22", "SK16": "N-SK16", "BAK1": "N-BAK1",
    # Zemax catalogue names (keys are normalised, so F_SILICA -> FSILICA) and vendor spellings
    "FSILICA": "FUSED_SILICA", "SILICA": "FUSED_SILICA", "UVGRADEFUSEDSILICA": "FUSED_SILICA",
    "BAFN10": "N-BAF10",
    "ZINCSULPHIDE": "ZNS",  # British spelling (Knight Optical)
}


def _norm(name: str) -> str:
    return re.sub(r"[\s\-_]", "", name.upper())


@lru_cache(maxsize=1)
def _index() -> dict[str, Path]:
    """Map normalised material name -> yml path. Schott takes precedence over other vendors."""
    idx: dict[str, Path] = {}
    order = ["crystal", "specs/sumita", "specs/hoya", "specs/cdgm", "specs/ohara", "specs/schott"]
    for sub in order:
        for p in sorted((MATERIALS_DIR / sub).glob("*.yml")):
            if p.stem == "about":
                continue
            idx[_norm(p.stem)] = p
    return idx


def available() -> list[str]:
    return sorted({p.stem for p in _index().values()})


def resolve(name: str) -> Path | None:
    key = _norm(name)
    key = _norm(ALIASES.get(key, key))
    return _index().get(key)


class Material:
    def __init__(self, name: str, path: Path):
        self.name = name
        self.path = path
        doc = yaml.safe_load(path.read_text())
        self._n = None
        self.range_um: tuple[float, float] | None = None
        for d in doc["DATA"]:
            t = d["type"]
            if t.startswith("formula"):
                c = np.array([float(x) for x in str(d["coefficients"]).split()])
                lo, hi = (float(x) for x in str(d["wavelength_range"]).split())
                self._n = _formula(int(t.split()[1]), c)
                self.range_um = (lo, hi)
                break
            if t in ("tabulated n", "tabulated nk"):
                rows = np.array([[float(v) for v in ln.split()] for ln in d["data"].strip().splitlines()])
                wl, n = rows[:, 0], rows[:, 1]
                self._n = lambda lam, wl=wl, n=n: np.interp(lam, wl, n)
                self.range_um = (float(wl.min()), float(wl.max()))
                break
        if self._n is None:
            raise ValueError(f"no usable dispersion data in {path}")

    def n(self, wavelength_nm: float) -> float:
        lam = wavelength_nm / 1000.0
        if self.range_um and not (self.range_um[0] - 1e-9 <= lam <= self.range_um[1] + 1e-9):
            raise ValueError(f"{self.name}: {wavelength_nm} nm outside data range "
                             f"{self.range_um[0]*1000:.0f}-{self.range_um[1]*1000:.0f} nm")
        return float(self._n(lam))


def _formula(kind: int, c: np.ndarray):
    c = np.concatenate([c, np.zeros(17 - len(c))]) if len(c) < 17 else c

    def f1(l):  # Sellmeier
        s = c[0]
        for i in range(1, len(c) - 1, 2):
            s += c[i] * l**2 / (l**2 - c[i + 1] ** 2)
        return np.sqrt(1 + s)

    def f2(l):  # Sellmeier-2
        s = c[0]
        for i in range(1, len(c) - 1, 2):
            s += c[i] * l**2 / (l**2 - c[i + 1])
        return np.sqrt(1 + s)

    def f3(l):  # polynomial
        s = c[0]
        for i in range(1, len(c) - 1, 2):
            s += c[i] * l ** c[i + 1]
        return np.sqrt(s)

    def f4(l):
        s = c[0] + c[1] * l ** c[2] / (l**2 - c[3] ** c[4]) + c[5] * l ** c[6] / (l**2 - c[7] ** c[8])
        for i in range(9, 17, 2):
            s += c[i] * l ** c[i + 1]
        return np.sqrt(s)

    def f5(l):  # Cauchy
        s = c[0]
        for i in range(1, len(c) - 1, 2):
            s += c[i] * l ** c[i + 1]
        return s

    def f6(l):  # gases
        s = c[0]
        for i in range(1, len(c) - 1, 2):
            if c[i]:
                s += c[i] / (c[i + 1] - l**-2)
        return 1 + s

    def f7(l):  # Herzberger
        L = 1 / (l**2 - 0.028)
        return c[0] + c[1] * L + c[2] * L**2 + c[3] * l**2 + c[4] * l**4 + c[5] * l**6

    def f8(l):  # Retro
        a = c[0] + c[1] * l**2 / (l**2 - c[2]) + c[3] * l**2
        return np.sqrt((1 + 2 * a) / (1 - a))

    def f9(l):  # Exotic
        return np.sqrt(c[0] + c[1] / (l**2 - c[2]) + c[3] * (l - c[4]) / ((l - c[4]) ** 2 + c[5]))

    return {1: f1, 2: f2, 3: f3, 4: f4, 5: f5, 6: f6, 7: f7, 8: f8, 9: f9}[kind]


@lru_cache(maxsize=None)
def get(name: str) -> Material:
    p = resolve(name)
    if p is None:
        raise KeyError(f"unknown material {name!r}")
    return Material(p.stem, p)


def n(name: str, wavelength_nm: float) -> float:
    """Refractive index. name 'AIR'/'VACUUM'/'MIRROR' -> 1.0."""
    if name.upper() in ("AIR", "VACUUM", "", "MIRROR"):
        return 1.0
    return get(name).n(wavelength_nm)

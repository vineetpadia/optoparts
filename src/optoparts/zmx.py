"""Minimal reader for Zemax OpticStudio sequential lens files (.ZMX).

Only what is needed to recover a catalogue lens prescription: SURF blocks with CURV, DISZ, GLAS
and DIAM, plus WAVM/WAVL and the primary wavelength. Vendor files are typically UTF-16 (with BOM)
and sometimes delivered inside a .zip; both are handled. Nothing here touches the network.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field


@dataclass
class ZSurf:
    index: int
    curv: float = 0.0               # 1/mm, 0 = flat
    thickness: float = 0.0          # DISZ, mm (inf for INFINITY)
    glass: str | None = None        # GLAS name, None = air
    semi_diameter: float | None = None
    is_stop: bool = False
    mirror: bool = False
    comment: str = ""
    stype: str = "STANDARD"         # TYPE (STANDARD, EVENASPH, TOROIDAL, ...)
    conic: float = 0.0              # CONI
    surf_type: str = "STANDARD"
    conic: float = 0.0

    @property
    def radius(self) -> float | None:
        return None if self.curv == 0 else 1.0 / self.curv


@dataclass
class ZmxFile:
    name: str = ""
    units: str = "MM"
    surfaces: list[ZSurf] = field(default_factory=list)
    wavelengths_um: list[float] = field(default_factory=list)
    primary_wavelength_index: int = 1

    @property
    def primary_wavelength_nm(self) -> float | None:
        i = self.primary_wavelength_index - 1
        if 0 <= i < len(self.wavelengths_um):
            return self.wavelengths_um[i] * 1000
        return None


def decode(raw: bytes) -> str:
    """Decode ZMX bytes: UTF-16 (BOM or NUL-interleaved), else UTF-8, else Latin-1."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    if len(raw) > 3 and raw[1:2] == b"\x00" and raw[3:4] == b"\x00":
        return raw.decode("utf-16-le")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def extract(raw: bytes) -> str:
    """Return the ZMX text from either a bare .zmx file or a .zip containing exactly one .zmx."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".zmx")]
            if not names and any(n.lower().endswith(".zar") for n in z.namelist()):
                raise ValueError("Zemax archive (.zar) is not supported")
            if len(names) != 1:
                raise ValueError(f"expected one .zmx in archive, found {len(names)}")
            return decode(z.read(names[0]))
    return decode(raw)


def _float(tok: str) -> float:
    return float("inf") if tok.upper().startswith("INF") else float(tok)


def parse(text: str) -> ZmxFile:
    out = ZmxFile()
    cur: ZSurf | None = None
    wavl: list[float] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        key, _, rest = s.partition(" ")
        toks = rest.split()
        if key == "SURF":
            cur = ZSurf(index=int(toks[0]))
            out.surfaces.append(cur)
            continue
        if line[:1] not in (" ", "\t"):
            cur = None  # top-level keyword ends a SURF block
        if cur is None:
            if key == "NAME":
                out.name = rest.strip()
            elif key == "UNIT" and toks:
                out.units = toks[0].upper()
            elif key == "WAVM" and len(toks) >= 2:
                out.wavelengths_um.append(float(toks[1]))
            elif key == "WAVL":
                wavl += [float(t) for t in toks]
            elif key == "PWAV" and toks:
                out.primary_wavelength_index = int(toks[0])
            continue
        if key == "CURV":
            cur.curv = float(toks[0])
        elif key == "DISZ":
            cur.thickness = _float(toks[0])
        elif key == "GLAS":
            g = toks[0]
            if g.upper() == "MIRROR":
                cur.mirror = True
            else:
                cur.glass = g
        elif key == "DIAM":
            cur.semi_diameter = float(toks[0])
        elif key == "STOP":
            cur.is_stop = True
        elif key == "TYPE" and toks:
            cur.surf_type = toks[0].upper()
        elif key == "CONI" and toks:
            cur.conic = float(toks[0])
        elif key == "COMM":
            cur.comment = rest.strip()
        elif key == "TYPE" and toks:
            cur.stype = toks[0].upper()
        elif key == "CONI" and toks:
            cur.conic = float(toks[0])
    if wavl and not out.wavelengths_um:
        out.wavelengths_um = wavl
    if out.units not in ("MM",):
        raise ValueError(f"unsupported lens units {out.units}")
    return out


def is_spherical(z: ZmxFile, first: int, last: int) -> bool:
    """True if surfaces first..last (inclusive) are all plain spheres/planes."""
    return all(s.stype == "STANDARD" and s.conic == 0 for s in z.surfaces[first:last + 1])


def lens_group(z: ZmxFile) -> list[tuple[float | None, float, str]]:
    """The single contiguous glass group as [(radius or None, thickness_after, medium_after)], in
    file order, last entry exits into 'AIR' with thickness 0. Raises if the file does not describe
    exactly one cemented element group (air-spaced designs, mirrors)."""
    idx = [i for i, s in enumerate(z.surfaces) if s.glass]
    if any(s.mirror for s in z.surfaces):
        raise ValueError("ZMX contains a mirror surface")
    if not idx:
        raise ValueError("ZMX has no glass surfaces")
    first, last = idx[0], idx[-1]
    if idx != list(range(first, last + 1)):
        raise ValueError("ZMX glass surfaces are not contiguous (air-spaced design)")
    if last + 1 >= len(z.surfaces):
        raise ValueError("ZMX lens has no exit surface")
    for s in z.surfaces[first:last + 2]:
        if s.surf_type != "STANDARD" or s.conic != 0.0:
            raise ValueError(f"ZMX surface {s.index} is not a plain sphere ({s.surf_type}, conic {s.conic})")
    out = []
    for i in range(first, last + 1):
        s = z.surfaces[i]
        out.append((s.radius, s.thickness, s.glass))
    out.append((z.surfaces[last + 1].radius, 0.0, "AIR"))
    return out

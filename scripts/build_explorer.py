"""Build the static catalog from working-tree parts and committed public curves.

Run with the project installed. --output must be a dedicated site directory;
rebuilding replaces its contents. Missing optional JSON properties mean unknown.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import gzip
from io import BytesIO
import json
import math
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from optoparts import engineering
from optoparts.hardware import HardwareIndex
from optoparts.relationships import RelationshipIndex
from optoparts.schema import Part

ROOT = Path(__file__).resolve().parents[1]
INDEX_SIZE = 3000
DETAIL_SIZE = 120

# Explorer-only quantities. Use exact property names and units from the spec
# or component attributes, not dimensions inferred from titles or prescriptions.
EXTRA_FIELDS = {
    "inch_face_axis_height_mm": "Axis height measured from the 1/4-20 mounting face only (mm).",
    "post_axis_from_face_mm": "Post center from mount face along the optical axis (mm), not beam height.",
    "locking_screw_axis_from_top_mm": "Locking screw center below post-holder rim (mm), not a rated minimum insertion.",
    "bore_floor_thickness_mm": "Floor below the post-holder bore (mm).",
    "width_mm": "Catalog width (mm).",
    "height_mm": "Catalog height (mm), not installed height or optical axis height.",
    "length_mm": "Catalog length (mm).",
    "thickness_mm": "Part thickness (mm), not edge thickness or a surface spacing.",
    "design_wavelength_nm": "Design wavelength (nm), not coating wavelength or band center.",
    "roc_mm": "Mirror radius of curvature (mm).",
    "photosensitive_diameter_mm": "Detector photosensitive diameter (mm), not package diameter.",
    "photosensitive_width_mm": "Detector photosensitive width (mm).",
    "photosensitive_height_mm": "Detector photosensitive height (mm).",
    "effective_pixels_horizontal": "Horizontal effective pixel count (pixels).",
    "effective_pixels_vertical": "Vertical effective pixel count (pixels).",
    "parent_focal_length_mm": "Off-axis mirror parent focal length (mm), not reflected EFL.",
    "off_axis_distance_mm": "Off-axis mirror offset (mm).",
    "off_axis_angle_deg": "Off-axis mirror angle (degrees).",
    "leg_mm": "Prism leg length (mm).",
    "hypotenuse_mm": "Prism hypotenuse length (mm).",
    "deviation_deg": "Prism deviation angle (degrees).",
    "min_aperture_mm": "Minimum aperture (mm).",
    "max_aperture_mm": "Maximum aperture (mm).",
    "slit_width_um": "Slit width (µm).",
    "slit_length_mm": "Slit length (mm).",
    "input_aperture_mm": "Input aperture (mm).",
    "output_aperture_mm": "Output aperture (mm).",
    "model_entrance_pupil_mm": "Optical model entrance pupil (mm), not clear aperture.",
    "model_primary_wavelength_nm": "Optical model primary wavelength (nm).",
    "field_of_view_mm": "Linear field of view (mm).",
    "max_sensor_size_mm": "Maximum supported sensor size (mm).",
    "depth_of_field_mm": "Depth of field (mm).",
    "resolution_um": "Stated linear resolution (µm).",
}


def _write(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                    encoding="utf-8")


def _compact(value):
    # Only drop object properties, never shift positions in arrays (e.g. samples).
    if isinstance(value, dict):
        return {k: v for k, item in value.items() if (v := _compact(item)) not in (None, "", [], {})}
    if isinstance(value, list):
        return [_compact(item) for item in value]
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        return int(value)
    return value


def _curves(root: Path) -> dict:
    # Read HEAD, not the working tree or store.spectrum(): local downloads and
    # even uncommitted changes to tracked curves must not reach the public site.
    archive = subprocess.check_output([
        "git", "--no-optional-locks", "archive", "--format=zip", "-0", "HEAD", "--",
        "data/spectra/*/*.json", "data/vendor_spectra/midopt/*.json",
    ], cwd=root)
    digitized, numeric = {}, {}
    with ZipFile(BytesIO(archive)) as files:
        for name in files.namelist():
            path = PurePosixPath(name)
            if len(path.parts) != 4 or path.suffix != ".json":
                continue
            _, folder, vendor, _ = path.parts
            if folder == "spectra":
                target, kind = digitized, "digitized_catalog_plot"
            elif folder == "vendor_spectra" and vendor == "midopt":
                target, kind = numeric, "vendor_reference_curve"
            else:
                continue
            curve = json.loads(files.read(name))
            pid = curve["part_id"]
            if (pid != f"{vendor}:{curve['part_number']}" or curve["vendor"] != vendor
                    or pid in target or curve["kind"] != kind or not curve["source"]
                    or curve["columns"] != ["wavelength_nm", "transmission_percent"]
                    or not curve["samples"]):
                raise ValueError(f"Invalid or duplicate public spectrum: {name}")
            # Preserve reference values outside 0–100%; do not clip or resample.
            previous_nm = 0
            for nm, transmission in curve["samples"]:
                if type(nm) not in (int, float) or nm <= previous_nm or type(transmission) not in (int, float):
                    raise ValueError(f"Invalid spectrum sample: {name}")
                previous_nm = nm
            target[pid] = curve
    return digitized | numeric


def _bands(part: Part) -> list:
    # A component range can span the gaps between distinct coating bands.
    # Prefer the explicit bands, including single-wavelength points. Never
    # reverse bad endpoints or synthesize a passband from center and FWHM.
    pairs = [(b.min_nm, b.max_nm) for b in part.coating.bands] if part.coating else []
    spec = part.component or part.waveplate
    if not pairs and spec and spec.wavelength_range_nm:
        pairs = [spec.wavelength_range_nm]
    return [[lo, hi] for lo, hi in pairs if 0 < lo <= hi]


def _specs(part: Part, raw: dict) -> dict:
    out = engineering.normalize(raw)
    spec = raw["component" if part.component else part.category]
    for source in (spec, spec.get("attributes", {})):
        for key, value in source.items():
            # Exclude flags, ranges, bounds and free text; keep numeric zero.
            if key in EXTRA_FIELDS and type(value) in (int, float) and math.isfinite(value):
                out.setdefault(key, value)
    # Some achromatic waveplates require a model wavelength even though the
    # catalog gives only an operating range. Keep the range in bands instead.
    if part.waveplate and "midpoint" in str(part.checks.get("design_wavelength_nm")):
        out.pop("design_wavelength_nm", None)
    return out


def _coating(part: Part) -> str | None:
    kind = part.coating.kind if part.coating else None
    label = part.component.attributes.get("coating") if part.component else None
    for value in (kind, label):
        if isinstance(value, str) and value.strip().casefold() not in ("", "unknown", "other"):
            return value.strip()
    return None


def _row(part: Part, raw: dict, chunk: str, curve: bool) -> dict:
    if part.lens:
        subtype, material = part.lens.lens_type, ", ".join(part.lens.materials)
    elif part.mirror:
        subtype, material = part.mirror.shape, part.mirror.substrate
    elif part.waveplate:
        subtype, material = part.waveplate.kind, part.waveplate.material
    else:
        subtype, material = part.component.subtype, part.component.material
    offer = part.offer
    return dict(id=part.id, sku=part.part_number, vendor=part.vendor, category=part.category,
                subtype=subtype, title=raw.get("title"), price=offer.unit_price if offer else None,
                currency=offer.currency if offer else None, stock=offer.in_stock if offer else None,
                date=offer.retrieved_at.date().isoformat() if offer else None, curve=curve,
                specs=_specs(part, raw), material=material, coating=_coating(part),
                mount=part.component.attributes.get("mount") if part.component else None,
                stud=part.component.attributes.get('stud') if part.category == 'optomechanics' else None,
                axisDatum=part.component.attributes.get('optical_axis_height_datum') if part.category == 'optomechanics' else None,
                chunk=chunk, bands=_bands(part))


def _catalog(root: Path, site: Path) -> dict:
    (site / "data").mkdir()
    curves = _curves(root)
    spectra_count = len(curves)
    paths = sorted((root / "data/parts").glob("*/*.json"))
    if not paths:
        raise ValueError("No part records found")
    seen = set()
    vendors, categories = Counter(), Counter()
    chunks = []
    latest = ""
    details, rows = {}, []
    # The standalone gallery needs only a few public records, not a 60k-row index.
    sample_config = site / 'sample-groups.json'
    groups = json.loads(sample_config.read_bytes()) if sample_config.exists() else []
    sample_ids = {pid for group in groups for pid in group['parts']}
    samples = {}
    relationships = RelationshipIndex()
    hardware = HardwareIndex()
    for i, path in enumerate(paths):
        raw = json.loads(path.read_bytes())
        part = Part.model_validate(raw)
        if (not part.part_number.strip() or part.id != f"{part.vendor}:{part.part_number}"
                or part.vendor != path.parent.name or part.id.casefold() in seen
                or (part.offer and (part.offer.vendor, part.offer.sku) != (part.vendor, part.part_number))):
            raise ValueError(f"Invalid or duplicate part ID {part.id!r}: {path}")
        seen.add(part.id.casefold())
        relationships.add(raw)
        hardware.add(raw)
        vendors[part.vendor] += 1
        categories[part.category] += 1
        curve = curves.pop(part.id, None)
        if part.title == part.part_number:
            del raw["title"]
        chunk = f"data/detail-{i // DETAIL_SIZE}.json"
        row = _row(part, raw, chunk, curve is not None)
        rows.append(_compact(row))
        details[part.id] = _compact({**raw, "spectrum": curve})
        if part.id in sample_ids:
            samples[part.id] = details[part.id]
        latest = max(latest, row["date"] or "", *(s.retrieved_at.date().isoformat() for s in part.sources))
        if curve and (stamp := curve["source"].get("retrieved_at")):
            latest = max(latest, datetime.fromisoformat(stamp.replace("Z", "+00:00")).date().isoformat())

        if len(details) == DETAIL_SIZE or i + 1 == len(paths):
            _write(site / chunk, details)
            details.clear()
        if len(rows) == INDEX_SIZE or i + 1 == len(paths):
            chunks.append(f"data/index-{len(chunks)}.json")
            _write(site / chunks[-1], rows)
            rows.clear()

    if curves:
        raise ValueError(f"Spectrum without a matching part: {next(iter(curves))}")
    if groups:
        if missing := sample_ids - samples.keys():
            raise ValueError(f'Missing symbol samples: {sorted(missing)}')
        _write(site / 'data/symbol-samples.json', dict(groups=groups, parts=samples))
    hardware_file = site / 'data/hardware.json'
    _write(hardware_file, hardware.build())
    graph = site / 'data/relationships.json'
    network = relationships.build()
    _write(graph, network)
    # Keep only the degree on each search row. Load the full graph on demand.
    degree = Counter(pid for left, right, *_ in network['links'] for pid in (left, right))
    for name in chunks:
        chunk_rows = json.loads((site / name).read_bytes())
        for row in chunk_rows:
            if count := degree[row['id']]:
                row['links'] = count
        _write(site / name, chunk_rows)
    for item in (graph, hardware_file):
        with gzip.GzipFile(f'{item}.gz', 'wb', compresslevel=6, mtime=0) as out:
            out.write(item.read_bytes())
    # One compact download for browsers with DecompressionStream. Raw chunks
    # remain available to older browsers and other static catalog clients.
    with gzip.GzipFile(site / 'data/index.json.gz', 'wb', compresslevel=6, mtime=0) as out:
        out.write(b'[')
        for n, name in enumerate(chunks):
            if n:
                out.write(b',')
            out.write((site / name).read_bytes()[1:-1])
        out.write(b']')
    manifest = dict(count=len(paths), vendors=vendors, categories=categories,
                    fields=engineering.fields() | EXTRA_FIELDS, chunks=chunks,
                    spectra_count=spectra_count, updated=latest)
    _write(site / "data/manifest.json", manifest)
    return manifest


def build(output: Path, root: Path = ROOT) -> dict:
    """Stage a complete build before replacing a previous site, including stale chunks."""
    if output.is_symlink():
        raise ValueError(f"Refusing symlink output: {output}")
    root, output = root.resolve(), output.resolve()
    if (root.is_relative_to(output) or output.is_relative_to(root / "data")
            or output.is_relative_to(root / "web")):
        raise ValueError(f"Refusing to overwrite source directories: {output}")
    if output.exists() and any(output.iterdir()) and not (output / "data/manifest.json").is_file():
        raise ValueError(f"Expected an empty or previously built site directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        site = Path(tmp) / "site"
        shutil.copytree(root / "web", site, ignore=shutil.ignore_patterns(".cache"))
        manifest = _catalog(root, site)
        if output.exists():
            shutil.rmtree(output)
        site.rename(output)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "_site")
    args = parser.parse_args()
    result = build(args.output)
    print(f"Built {result['count']:,} parts and {result['spectra_count']:,} spectra in {args.output}")

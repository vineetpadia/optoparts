"""Read user-supplied May 2026 Thorlabs stock catalog. No optical files exported.

ZMF 1001 binary format reference: Robert Jordens, rayopt/zemax.py (quartiq/rayopt).
"""
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import re
import struct
from zipfile import ZipFile

from .. import store, zmx
from ..schema import Part, ComponentSpec, Source
from ._catalog import run

ZIP = Path('.cache/catalogs/thorlabs/zemaxcatalog.zip')
HEADER = struct.Struct('<100s7I2d')


def unpack_model(payload, focal, pupil):
    # Format uses three decimal digits of a position-dependent scientific mantissa.
    phase = math.cos(3 * (2 * focal + pupil))
    seed = phase + math.cos(math.radians(655) * phase)
    output = bytearray(payload)
    for position, value in enumerate(payload, 1):
        wave = math.sin(17 * (position + 2)) + seed
        digits = format(13.2 * wave * position, '.8e')[4:7]
        output[position-1] = value ^ (int(digits) % 256)
    return output.decode('latin1')


def records(data):
    if data[:4] != struct.pack('<I', 1001):
        raise ValueError('unsupported stock catalog version')
    offset = 4
    seen = set()
    while offset < len(data):
        if len(data)-offset < HEADER.size:
            raise ValueError('truncated model header')
        raw, version, count, shape, asph, grin, toroid, n, fl, pupil = HEADER.unpack_from(data, offset)
        sku = raw.partition(b'\0')[0].decode('ascii')
        start = offset + HEADER.size
        if not sku or sku.casefold() in seen or not n or start+n > len(data):
            raise ValueError(f'invalid record at {offset}')
        seen.add(sku.casefold())
        text = unpack_model(data[start:start+n], fl, pupil)
        if not text.startswith(f'VERS {version:06d}\n'):
            raise ValueError(f'{sku}: invalid embedded model version')
        yield sku, offset, fl, pupil, text
        offset = start+n


def model_spec(sku, fl, pupil, text):
    model = zmx.parse(text)
    surfaces = model.surfaces
    glass = [s.glass for s in surfaces if s.glass]
    if not glass or len(surfaces) < 3 or any(s.index != i for i, s in enumerate(surfaces)):
        raise ValueError(f'{sku}: incomplete optical model')
    if not all(math.isfinite(s.curv) for s in surfaces) or not math.isfinite(fl + pupil):
        raise ValueError(f'{sku}: invalid geometry')
    types = {s.surf_type for s in surfaces} - {'STANDARD'}
    category, subtype = 'catalog-lens', 'spherical'
    if 'TOROIDAL' in types:
        category, subtype = 'cylindrical-lens', 'cylindrical'
    elif 'ODDASPHE' in types and sku.startswith('AX'):
        subtype = 'axicon'
    elif 'GRINSUR9' in types:
        subtype = 'gradient-index'
    elif types.intersection({'EVENASPH', 'QED_TYPE'}):
        if re.match(r'F\d', sku):
            category, subtype = 'fiber-collimator', 'fiber-collimation-package'
        else:
            category, subtype = 'asphere', 'aspheric'
    elif types:
        raise ValueError(f'{sku}: unrecognized surface types {types}')
    elif sku.startswith('MAP'):
        subtype = 'matched-achromatic-pair'
    elif len(glass) > 1:
        subtype = 'multi-element'
    attrs = {'model_surface_types': ', '.join(sorted(types or {'STANDARD'})),
             'model_materials': ', '.join(glass), 'model_surface_count': len(surfaces)}
    if model.primary_wavelength_nm:
        attrs['model_primary_wavelength_nm'] = round(model.primary_wavelength_nm, 5)
    # Zemax uses sentinel focal lengths for systems without a focal solution.
    # Its pupil is not the physical outside diameter of the part.
    if pupil > 0:
        attrs['model_entrance_pupil_mm'] = pupil
    focal = fl if 0 < abs(fl) < 1e9 and subtype != 'axicon' else None
    return category, ComponentSpec(subtype=subtype, efl_mm=focal, attributes=attrs,
                                   material=glass[0] if len(set(glass)) == 1 else None)


def parts(path=ZIP):
    with ZipFile(path) as archive:
        member, = [i for i in archive.infolist() if i.filename.endswith('/THORLABS_MAY_2026.ZMF')]
        data = archive.read(member)
    digest = hashlib.sha256(data).hexdigest()
    date = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(microsecond=0)
    existing = {p.stem.casefold(): p for p in (store.PARTS_DIR/'thorlabs').glob('*.json')}
    for sku, offset, fl, pupil, text in records(data):
        previous = existing.get(sku.casefold())
        if previous and Part.model_validate_json(previous.read_text()).offer is not None:
            continue
        category, spec = model_spec(sku, fl, pupil, text)
        label = spec.subtype.replace('-', ' ')
        title = f'Thorlabs {sku}, {label} (Zemax model)'
        if spec.efl_mm:
            title += f', EFL {spec.efl_mm:g} mm'
        yield Part(id=f'thorlabs:{sku}', part_number=sku, vendor='thorlabs', title=title,
                   category=category, component=spec, offer=None,
                   sources=[Source(kind='zemax', url=f'urn:sha256:{digest}', retrieved_at=date,
                                   note=f'{member.filename}, model {sku}, byte offset {offset}')],
                   checks={'model_only': True, 'zmf_payload_parsed': True, 'ray_trace_verified': False})


def cli(argv):
    run('thorlabs-zmf', parts(), argv)

"""Enrich existing filters from Essential Performance tables and link eight filter sets."""
from hashlib import sha256
from pathlib import Path
import re
import subprocess

from optoparts import store
from optoparts.importers._catalog import make
from optoparts.schema import Part

PDF = Path('.cache/catalogs/semrock/smk-essential-performance-catalog.pdf')
DIGEST = '38be745c1e63857d70be1e3071da05cc37719f1cf18f9230bafbb782eb6cb27c'
RANGE = r'([\d.]+) [–−-] ([\d.]+) nm'
BP = re.compile(r'\d+(?:\.\d+)? nm ' + RANGE + r' .*? ([\d.]+) nm (?:([\d.]+) nm|—) (F(?:FB|BP)01-\S+)')
EDGE = re.compile(r'([\d.]+) [nm]m [\d.]+ nm [\d.]+ nm ' + RANGE + r' (B[LS]P\d+-\S+)')
KIT = re.compile(r'.+ (FFB01-\S+) (FF\S+) (FFB01-\S+) (\S+-Basic-000)')


def blocking(page, line):
    # First interval is the passband. The separate ODavg columns must not
    # be merged: the guarantee applies to each printed interval individually.
    intervals = list(re.finditer(RANGE, line))[1:]
    if not intervals or len(intervals) > (3 if page == 4 else 2):
        raise ValueError(f'Unexpected blocking columns: {line}')
    attrs = {'blocking_od_avg_gt': 5}
    for i, interval in enumerate(intervals, 1):
        lo, hi = map(float, interval.groups())
        if not 0 < lo < hi:
            raise ValueError(f'Invalid blocking interval: {line}')
        attrs[f'blocking_{i}_min_nm'] = lo
        attrs[f'blocking_{i}_max_nm'] = hi
    if page in (4, 8):
        tail = line[intervals[-1].end():].lstrip(' —')
        wavelengths = re.match(r'([\d.]+(?:, [\d.]+)*)(?: nm)? (?=[\d.]+ nm )', tail)
        if not wavelengths:
            raise ValueError(f'Missing absolute blocking lines: {line}')
        attrs['blocking_od_abs_gt'] = 3.5 if page == 4 else 5
        attrs['blocking_od_abs_lines_nm'] = wavelengths[1]
    return attrs


def rows(page, line):
    line = ' '.join(line.split())
    if page == 4 and (m := KIT.fullmatch(line)):
        return m[4], dict(excitation=m[1], dichroic=m[2], emission=m[3]), None, None
    if page in (4, 6, 7, 8) and (m := BP.fullmatch(line)):
        lo, hi, gmbw, fwhm, sku = m.groups()
        attrs = {'gmbw_nm': float(gmbw), **blocking(page, line)}
    elif page == 9 and (m := EDGE.fullmatch(line)):
        laser, lo, hi, sku = m.groups()
        fwhm = None
        attrs = {'nominal_laser_nm': float(laser)}
    else:
        return None
    attrs['passband_average_transmission'] = '>93%'
    return sku, attrs, (float(lo), float(hi)), float(fwhm) if fwhm else None


def build():
    if sha256(PDF.read_bytes()).hexdigest() != DIGEST:
        raise ValueError('Unreviewed Semrock catalog edition')
    pages = subprocess.check_output(['pdftotext', '-layout', PDF, '-'], encoding='utf8').split('\f')
    records = {p.part_number: p for f in (store.PARTS_DIR/'semrock').glob('*.json')
               for p in [Part.model_validate_json(f.read_text())]}
    for page in (4, 6, 7, 8, 9):
        for line in pages[page-1].splitlines():
            row = rows(page, line)
            if not row:
                continue
            sku, attrs, band, width = row
            if band is None:
                if not all(code in records for code in attrs.values()):
                    raise ValueError(sku)
                part = make(PDF, page, sku, 'filter', 'filter-set', f'Semrock {sku} fluorescence filter set', attributes=attrs)
                if sku in records and records[sku] != part:
                    raise ValueError(f'Existing kit: {sku}')
            else:
                part = records[sku]
                if part.offer or not part.component or part.category != 'filter':
                    raise ValueError(sku)
                part.component.wavelength_range_nm = band
                if width:
                    part.component.bandwidth_nm = width
                part.component.attributes.update(attrs)
                source = make(PDF, page, sku, 'filter', part.component.subtype, part.title).sources[0]
                if not any(s.url == source.url for s in part.sources):
                    part.sources.append(source)
            yield Part.model_validate(part.model_dump())


if __name__ == '__main__':
    parts = list(build())
    if len({p.id for p in parts}) != 125:
        raise ValueError(f'Unexpected table coverage: {len(parts)}')
    for part in parts:
        store.save(part)
    print(f'Updated {len(parts)} records, including filter sets')

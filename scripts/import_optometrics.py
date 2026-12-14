"""Optometrics Diffraction Gratings, Laser Components edition 10/22 (PDF pp.10–29)."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

from optoparts.importers import optometrics_transmission
from optoparts.importers._catalog import make, run

PDF = Path('.cache/catalogs/optometrics/diffraction-gratings.pdf')
DIGEST = 'eedcbfccadffbd75f8aa06ccd8ebced5839c559cf29ed4b218ac80912c2dc1a9'
# Width, height and thickness in catalog column order. Do not derive SKUs from size.
STANDARD = [(12.7, 12.7, 6), (25, 25, 6), (25, 25, 9.5), (30, 30, 9.5),
            (50, 50, 9.5), (12.5, 25, 6), (12.5, 25, 9.5), (25, 50, 9.5)]
ECHELLE = [(12.5, 25, 6), (12.5, 25, 9.5), (12.5, 50, 9.5), (25, 50, 9.5)]
TF = [STANDARD[i] for i in (0, 2, 3, 4)]


def grid(page, text):
    # In layout text detached superscript 'o' can appear on the following line.
    flat = ' '.join(text.split())
    series = 'standard' if page in (10, 11) else 'high-resolution'
    keys = r'((?:3-\d{4}(?: |$)){8})'
    four = r'((?:3-\d{4}(?: |$)){4})'
    deg = r'(\d+)o? (\d+)’o? (?:o )?'
    if page in (10, 14):
        for g, blaze, d, minute, dispersion, cells in re.findall(r'(\d+) (\d+) '+deg+r'([\d.]+) '+keys, flat):
            yield 'ruled', STANDARD, cells, dict(series=series, grooves_per_mm=int(g),
                blaze_wavelength_nm=int(blaze), blaze_angle_deg=round(int(d)+int(minute)/60, 6),
                dispersion_nm_per_mrad=float(dispersion))
    elif page in (11, 15):
        for g, band, dispersion, ref, cells in re.findall(r'(\d+) (UV|VIS) ([\d.]+) @ (\d+) ?NM '+keys, flat):
            yield 'holographic', STANDARD, cells, dict(series=series, grooves_per_mm=int(g),
                optimum_efficiency_region=band, dispersion_nm_per_mrad=float(dispersion),
                dispersion_reference_nm=int(ref))
        if page == 15:
            for g, d, label, disp, cells in re.findall(r'([\d.]+) (\d+)o (UV - [\d.]+µ) ([\d.]+) '+four, flat):
                yield 'echelle', ECHELLE, cells, dict(series=series, grooves_per_mm=float(g),
                    blaze_angle_deg=int(d), blaze_label=label, dispersion_nm_per_mrad=float(disp),
                    dispersion_reference_nm=500)
    elif page in (16, 17):
        blocks = re.split(r' (TF|UTF-P|UTF-CW) (?:SERIES|Series|\(Pulsed\)|\(Continuous\))', flat)
        for family, section in zip(blocks[1::2], blocks[2::2], strict=True):
            if page == 16:
                for g, d, minute, blaze, disp, cells in re.findall(r'(\d+) '+deg+r'(\d+) ([\d.]+) '+four, section):
                    yield 'laser-grating', TF, cells, dict(series=family, grooves_per_mm=int(g),
                        blaze_wavelength_nm=int(blaze), blaze_angle_deg=round(int(d)+int(minute)/60, 6),
                        dispersion_nm_per_mrad=float(disp), dispersion_reference_nm=500)
            else:
                for g, d, disp, cells in re.findall(r'([\d.]+) (\d+) ?o Echelle ([\d.]+) '+four, section):
                    yield 'echelle', ECHELLE, cells, dict(series=family, grooves_per_mm=float(g),
                        blaze_angle_deg=int(d), dispersion_nm_per_mrad=float(disp), dispersion_reference_nm=500)


def reflection(pdf, pages):
    for n, expected in [(10, 200), (11, 72), (14, 200), (15, 88), (16, 60), (17, 48)]:
        rows = list(grid(n, pages[n-1]))
        parsed = [sku for _, _, cells, _ in rows for sku in cells.split()]
        if len(parsed) != expected or parsed != re.findall(r'\b3-\d{4}\b', pages[n-1]):
            raise ValueError(f'Unrecognized grating table p.{n}: {len(parsed)}/{expected} cells')
        for kind, dims, cells, attrs in rows:
            for sku, (w, h, t) in zip(cells.split(), dims, strict=True):
                yield make(pdf, n, sku, 'grating', kind,
                           f"Optometrics {attrs['series']} {kind}, {attrs['grooves_per_mm']:g} grooves/mm, {w} x {h} mm",
                           width_mm=w, height_mm=h, thickness_mm=t, attributes=attrs)
    for series, cells in re.findall(r'(NORMAL|UTF-P|UTF-CW) \(\w+\) ((?:5-\d{4} ){4})', ' '.join(pages[17].split())):
        for sku, g in zip(cells.split(), (1200, 1800, 2400, 3600), strict=True):
            yield make(pdf, 18, sku, 'grating', 'grazing-incidence',
                       f'Grazing-incidence holographic grating, {g} grooves/mm, {series}',
                       width_mm=12.7, height_mm=50.8, thickness_mm=9.5,
                       attributes={'series': 'TF' if series == 'NORMAL' else series, 'grooves_per_mm': g,
                                   'clear_width_mm': 10, 'clear_height_mm': 46,
                                   'blaze_label': 'UV' if g == 3600 else 'Vis'})
    if '12.7 x 50.8 mm 5-2405' in ' '.join(pages[17].split()):
        yield make(pdf, 18, '5-2405', 'catalog-mirror', 'grazing-incidence-mirror',
                   'Aluminum-coated mirror for grazing-incidence gratings', width_mm=12.7,
                   height_mm=50.8, thickness_mm=9.5, attributes={'coating': 'Al'})


def molecular(pdf, pages):
    # ML model labels alone are not order numbers. Join only printed replica SKUs.
    models = {}
    for model, density, eff, lo, hi, disp in re.findall(
            r'(ML-\d{3}) (\d+) ≥ (\d+)% ([\d.]+) - ([\d.]+) ([\d.]+)', ' '.join(pages[19].split())):
        models[model] = dict(model=model, grooves_per_mm=int(density), min_polarized_absolute_efficiency_pct=int(eff),
                             optimum_min_nm=float(lo)*1000, optimum_max_nm=float(hi)*1000,
                             angular_dispersion_nm_per_mrad=float(disp), clear_aperture_pct=90)
    for page in (20, 21):
        for line in pages[page-1].splitlines():
            cells = line.split()
            if len(cells) not in (4, 5) or cells[0] not in models or not all(re.fullmatch(r'5-\d{4}', s) for s in cells[1:]):
                continue
            if page == 20:
                sizes = [dict(width_mm=w, height_mm=h) for w, h in ((12.5, 25), (25, 50), (25.4, 20.955))]
            elif len(cells) == 5:
                sizes = [dict(width_mm=d, height_mm=d) for d in (25, 30, 50, 58)]
            else:
                sizes = [dict(diameter_mm=d) for d in (25, 38, 50)]
            for sku, size in zip(cells[1:], sizes, strict=True):
                p = make(pdf, page, sku, 'grating', 'molecular-laser', f'Optometrics {cells[0]} ruled grating replica {sku}',
                         **size, thickness_mm=9.5, attributes=models[cells[0]])
                if page == 21:
                    source = p.sources[0]
                    p.sources.append(source.model_copy(update={'url':source.url.split('#')[0]+'#page=20',
                                                              'note':'PDF page 20, ML family specifications'}))
                yield p


def parts(pdf=PDF):
    if sha256(pdf.read_bytes()).hexdigest()!=DIGEST:
        raise ValueError('Review the new catalog edition before importing')
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')
    records = [*reflection(pdf,pages), *molecular(pdf,pages), *optometrics_transmission.parts(pdf)]
    counts = Counter(p.id for p in records)
    # p.17 assigns 3-1731 to both TF and UTF-CW. Do not repair it from a suffix pattern.
    if {k:v for k,v in counts.items() if v>1} != {'optometrics:3-1731':2} or len(records)!=1009:
        raise ValueError(f'Unexpected SKU coverage: {len(records)} entries')
    yield from (p for p in records if counts[p.id]==1)


if __name__ == '__main__':
    run('optometrics', parts(), None)

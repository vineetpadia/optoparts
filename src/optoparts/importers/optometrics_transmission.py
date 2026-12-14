"""Optometrics Diffraction Gratings, PDF pp. 23–29 (pdftotext -layout)."""
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
import re

from ..schema import Part
from ._catalog import make


B270 = 'Schott B270'
SILICA = 'UV grade fused silica'


def _gratings(pdf, page, text):
    # Superscript degrees on p. 24 occupy a separate line in the layout.
    uv = page == 25
    densities = []
    columns = []
    for line in text.splitlines():
        line = line.strip()
        if 'g/mm' in line:
            densities = re.findall(r'(\d+) g/mm', line)
            columns = []
        elif line.startswith('Size (mm)'):
            angles = re.findall(r'\d+(?:\.\d+)?', line)
            columns = list(zip(densities, angles)) if len(densities) == len(angles) else []
        elif m := re.fullmatch(r'([\d.]+) x ([\d.]+)\s+(?:(\(AR\))\s+)?(3-\d{4}(?:\s+3-\d{4})*)', line):
            w, h, ar, cells = m.groups()
            skus = cells.split()
            if len(skus) != len(columns) or len(columns) not in ((6,) if uv else (5, 2)):
                continue
            for sku, (density, angle) in zip(skus, columns):
                # UV 300 g/mm: table says 8.6°, curve legend says 8.8°.
                if uv and density == '300':
                    continue
                band = 'UV' if uv else 'NIR' if len(columns) == 2 else 'Visible'
                if not uv and density == '600':
                    band = 'UV' if angle == '22' else 'VIS'
                attrs = {'grooves_per_mm': int(density), 'blaze_angle_deg': float(angle),
                         'spectral_region': band, 'dimensional_tolerance_mm': 0.5,
                         'thickness_tolerance_mm': 0.2 if uv else 0.5}
                if ar:
                    attrs['coating'] = 'AR'
                yield make(pdf, page, sku, 'grating', 'transmission',
                           f'{band} transmission grating, {density} g/mm, {angle}°, {w} x {h} mm' + (' AR' if ar else ''),
                           width_mm=float(w), height_mm=float(h), thickness_mm=2 if uv else 3,
                           material=SILICA if uv else B270, attributes=attrs)


def _dividers(pdf, text):
    # Some beam-angle cells wrap onto their own line. RD and RC are distinct.
    performance = {}
    keys = ('RD_632.8nm_%', 'RC_632.8nm_%', 'RD_10600nm_%', 'RC_10600nm_%')
    for angle, *values in re.findall(r'θ = (\d+)° Beam Divider\s+(\d+)%\s+(\d+)%\s+(\d+)%\s+(\d+)%', text):
        performance[angle] = dict(zip(keys, map(int, values)))
    for angle, size, sku in re.findall(r'(?m)^\s*(30|45|60)\s*o\s+(25|50) x \2\s+(4-\d{4})\s*$', text):
        yield make(pdf, 26, sku, 'beamsplitter', 'reflecting-beam-divider-combiner',
                   f'Reflecting beam divider/combiner, {angle}°, {size} mm square',
                   width_mm=float(size), height_mm=float(size), thickness_mm=6, material='Pyrex',
                   attributes={'beam_angle_deg': int(angle), 'grooves_per_mm': 4,
                               'groove_profile': 'Symmetrical triangular', 'coating': 'Aluminum',
                               'thickness_tolerance_mm': 0.5, 'typical_efficiency_%': 80,
                               'damage_threshold_CW_W_per_cm2': 40,
                               'damage_threshold_200ns_mJ_per_cm2': 350, **performance.get(angle, {})})


def _splitters(pdf, text):
    for line in text.splitlines():
        if not re.fullmatch(r'\s*\d+(?:\s+(?:\d+|-)){5}(?:\s+4-\d{4}){2}\s*', line):
            continue
        density, *values, small, large = line.split()
        distribution = {f'typical_order_{order}_632.8nm_%': int(value)
                        for order, value in zip(('-2', '-1', '0', '+1', '+2'), values) if value != '-'}
        for sku, size in ((small, 12.7), (large, 25)):
            yield make(pdf, 27, sku, 'beamsplitter', 'transmission-grating',
                       f'Transmission grating beamsplitter, {density} lines/mm, {size} mm square',
                       width_mm=size, height_mm=size, thickness_mm=3, material=B270,
                       attributes={'grooves_per_mm': int(density), 'tolerance_mm': 0.5, **distribution})


def _polka_dots(pdf, text):
    material = None
    ratios = []
    for line in text.splitlines():
        if 'Beam Splitters on' in line:
            material = SILICA if 'UV Grade Fused Silica' in line else 'B270 glass' if 'B270 Glass' in line else None
            ratios = []
        elif line.strip().endswith('SIZE'):
            ratios = re.findall(r'\d+/\d+', line)
        elif material and len(ratios) == 8:
            m = re.fullmatch(r'\s*((?:4-\d{4}\s+){8})(\d+\.\d+) (Dia\.|x \2)\s*', line)
            if not m:
                continue
            cells, size, shape = m.groups()
            dims = {'diameter_mm': float(size)} if shape == 'Dia.' else {'width_mm': float(size), 'height_mm': float(size)}
            for sku, ratio in zip(cells.split(), ratios):
                yield make(pdf, 29, sku, 'beamsplitter', 'polka-dot',
                           f'Polka dot beamsplitter, {ratio} R/T, {material}, {size} {shape} mm',
                           **dims, thickness_mm=1.5, material=material,
                           wavelength_range_nm=(250 if material == SILICA else 400, 2000),
                           attributes={'split_ratio_R:T': ratio.replace('/', ':'), 'AOI_deg': 45,
                                       'coating': 'Aluminum', 'coating_pattern': 'Square coated apertures',
                                       'split_ratio_tolerance': '±5%', 'minimum_beam_diameter_mm': 2,
                                       'size_tolerance_mm': '+0.0/-0.5'})


def parts(pdf: Path) -> Iterator[Part]:
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')
    records = []
    for page, text in enumerate(pages[23:29], start=24):
        if page in (24, 25):
            records.extend(_gratings(pdf, page, text))
        elif page == 26:
            records.extend(_dividers(pdf, text))
        elif page == 27:
            records.extend(_splitters(pdf, text))
        elif page == 29:
            records.extend(_polka_dots(pdf, text))
    counts = Counter(p.id for p in records)
    for part in records:
        if counts[part.id] != 1:
            continue
        page = part.checks['pdf_page']
        if page in (24, 29):  # Shared substrate, thickness and operating specifications.
            source = part.sources[0]
            part.sources.append(source.model_copy(update={
                'url': source.url.split('#')[0] + f'#page={page - 1}',
                'note': f'{pdf.name}, PDF page {page - 1}, shared specifications'}))
        yield part

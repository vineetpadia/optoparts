"""Read fixed-model tables from the Scientific Components PDF layout text."""
from collections import Counter
from pathlib import Path
import re

from optoparts.importers._catalog import make, run

PDF = Path(__file__).resolve().parents[1] / '.cache/catalogs/scientificcomponents/catalog.pdf'
N = r'\d+(?:\.\d+)?'


def _candidates(pdf):
    pages = pdf.with_suffix('.pdf.txt').read_text().split('\f')

    # Page 169 wraps three model suffixes onto the next line in the first column.
    pages[168] = re.sub(r'(Off - APMM –)([^\n]+Protected Aluminum) *\n *(28[012]) *\n',
                        r'\1 \3 \2\n', pages[168])

    def rows(page, prefix, pattern):
        for line in pages[page - 1].splitlines():
            line = ' '.join(line.split()).replace('–', '-')
            line = re.sub(r' *- *', '-', line, count=prefix.count('-') + 1)
            match = re.fullmatch(fr'({prefix}-\d+) {pattern}', line)
            if match:
                yield match.groups()

    def part(page, code, category, subtype, name, **spec):
        return make(pdf, page, code, category, subtype, f'{code} {name}', **spec)

    # Only rows with one thickness, not a list of ordering options.
    for code, l, w, t in rows(10, 'ABB', r'(\d+) (\d+) (\d+)'):
        yield part(10, code, 'optomechanics', 'breadboard', f'Aluminium breadboard {l} x {w} x {t} mm',
                   length_mm=l, width_mm=w, thickness_mm=t, material='Aluminium')
    for prefix, subtype, dia, material, attrs in [
        ('PS', 'pedestal-post', 25, 'Stainless steel', {'locking_knobs': 'M6'}),
        ('DHDP', 'damped-heavy-duty-post', 38, 'SS 304', {'mounting_holes': 'M6 tapped at both ends'}),
    ]:
        for code, h in rows(35, prefix, r'(\d+)'):
            yield part(35, code, 'optomechanics', subtype, f"{subtype.replace('-', ' ')} {h} mm",
                       diameter_mm=dia, height_mm=h, material=material, attributes=attrs)
    for page, prefix in [(71, 'PPH'), (72, 'HPPPH')]:
        for code, d, tol, t in rows(page, prefix, fr'({N}) ?µm ({N}) µm ({N}) µm'):
            yield part(page, code, 'optomechanics', 'pinhole', f'Precision pinhole {d} µm',
                       attributes={'pinhole_diameter_um': float(d), 'diameter_tolerance_um': float(tol),
                                   'thickness_at_aperture_um': float(t)})
    for code, l, w, t in rows(96, 'RDD-AA', fr'(\d+) (\d+) ({N})'):
        yield part(96, code, 'optomechanics', 'dovetail-rail', f'Dovetail rail {l} mm',
                   length_mm=l, width_mm=w, thickness_mm=t, material='Aluminium alloy')
    for page, prefix in [(98, 'HC1-R-AA'), (99, 'HC2-R-AA')]:
        for code, l in rows(page, prefix, r'(\d+)'):
            yield part(page, code, 'optomechanics', 'optical-rail', f'Aluminium rail {l} mm',
                       length_mm=l, material='Aluminium', attributes={'rib_thickness_mm': 10})

    # Preserve focal length as printed; only explicitly effective lengths go in efl_mm.
    for page, prefix, subtype in [(149, 'PCL', 'plano-convex'), (150, 'PCL', 'plano-concave'),
                                  (151, 'DCL', 'double-convex'), (152, 'DCL', 'double-concave')]:
        roc = fr'(-?{N})' if prefix == 'PCL' else fr'(-?{N}) (-?{N})'
        for code, d, t, f, *radii, material in rows(page, prefix, fr'({N}) ({N}) ([+-]{N}) {roc} (BK7|UVFS)'):
            thickness = 'center_thickness_mm' if page == 150 else 'edge_thickness_mm'
            attrs = {thickness: float(t), 'focal_length_mm': float(f)}
            keys = ['ROC_mm'] if len(radii) == 1 else ['ROC1_mm', 'ROC2_mm']
            attrs.update(zip(keys, map(float, radii)))
            yield part(page, code, 'catalog-lens', subtype, f'{subtype} lens {f} mm',
                       diameter_mm=d, material=material, attributes=attrs)
    for page, prefix, subtype in [(154, 'PCL', 'positive'), (155, 'NCL', 'negative')]:
        for code, w, h, f, material in rows(page, prefix, r'(\d+)x(\d+) ([+-]\d+) (BK7|UVFS)'):
            yield part(page, code, 'cylindrical-lens', subtype, f'{subtype} cylindrical lens {f} mm',
                       width_mm=w, height_mm=h, material=material, attributes={'focal_length_mm': float(f)})
    pattern = fr'({N}) ([+-]\d+) ((?:VIS|NIR) \(\d+ - \d+ nm\)) (\d+)-(\d+) nm'
    for code, d, f, ar, lo, hi in rows(156, 'ACL', pattern):
        yield part(156, code, 'catalog-lens', 'achromatic-doublet', f'Achromatic doublet {f} mm',
                   diameter_mm=d, wavelength_range_nm=(lo, hi),
                   attributes={'focal_length_mm': float(f), 'AR_coating': ar})
    for code, d, f, na, band in rows(157, 'ASL', fr'({N}) ({N}) ({N}) (\d+-\d+)'):
        yield part(157, code, 'asphere', 'aspherical-lens', f'Aspherical lens EFL {f} mm',
                   diameter_mm=d, efl_mm=f, attributes={'NA': float(na), 'optimal_wavelength_range': band})
    for code, a, l, material in rows(158, 'DP', fr'({N}) x ({N}) mm Uncoated (BK7|UVFS)'):
        yield part(158, code, 'prism', 'dispersing', f'Dispersing prism {material}', material=material,
                   attributes={'A_mm': float(a), 'L_mm': float(l), 'coating': 'Uncoated'})
    for code, size, grade, material in rows(159, 'RAP', fr'({N} x {N} x {N}) (General|Precision) type (BK7|UVFS)'):
        yield part(159, code, 'prism', 'right-angle', f'{grade} right-angle prism {material}', material=material,
                   attributes={'dimension_AxBxC': size, 'angle_tolerance_type': grade})
    for code, band, bw, cw, peak in rows(165, 'IF', r'(VIS|NIR) (\d+) nm (\d+) nm (\d+)'):
        yield part(165, code, 'filter', 'bandpass', f'{band} interference filter {cw} nm',
                   bandwidth_nm=bw, center_wavelength_nm=cw,
                   attributes={'peak_transmittance_%': int(peak), 'mount_diameter_mm': 25.4})
    pattern = fr'Ø({N}) x (\d+) (\d+)-(\d+) (>{N}) (BK7) (\d+) deg'
    for code, d, t, lo, hi, reflectivity, substrate, angle in rows(168, 'HR-BBM', pattern):
        yield part(168, code, 'catalog-mirror', 'broadband', f'Broadband HR mirror {lo}-{hi} nm',
                   diameter_mm=d, thickness_mm=t, wavelength_range_nm=(lo, hi), material=substrate,
                   attributes={'average_reflectivity_%': reflectivity, 'AOI_deg': int(angle)})
    pattern = fr'({N}) mm (\d+) ({N}) mm ({N}) mm ({N}) (Protected (?:Aluminum|Gold))'
    for code, d, angle, parent, y, reflected, coating in rows(169, 'Off-APMM', pattern):
        yield part(169, code, 'oap-mirror', 'off-axis-parabolic', f'{coating} off-axis parabolic mirror',
                   diameter_mm=d, material='Aluminium', attributes={'angle_deg': int(angle), 'coating': coating,
                   'parent_focal_length_mm': float(parent), 'Y_offset_mm': float(y), 'reflected_effective_FL': reflected})
    pattern = fr'(Ø{N}|\d+ x \d+) x (\d+) (\d+) - (\d+) \(centered@(\d+)nm\) (\S+) (.+) (Tp|Rs|Contrast)'
    for code, face, t, lo, hi, center, ratio, performance, optimized in rows(171, 'BTFP', pattern):
        dims = {'diameter_mm': face[1:]} if face.startswith('Ø') else dict(zip(('width_mm', 'height_mm'), face.split(' x ')))
        yield part(171, code, 'polarizer', 'thin-film', f'Broadband thin film polarizer {center} nm',
                   **dims, thickness_mm=t, wavelength_range_nm=(lo, hi), center_wavelength_nm=center,
                   attributes={'extinction_ratio': ratio, 'transmission_reflection': performance, 'optimized': optimized})

    # The objective table runs horizontally, one model per column.
    table = pages[172].split('Model No:')[1].splitlines()
    codes = re.findall(r'MO\s*[-–]\s*\d+', table[0])
    values = [re.findall(N, line) for line in table[1:] if line.strip()]
    for code, mag, na, f, wd, glass, diameter, parfocal in zip(codes, *values[:7], strict=True):
        code = re.sub(r'\s*[-–]\s*', '-', code)
        yield part(173, code, 'objective', 'semi-plan-achromatic', f'{mag}X microscope objective',
                   diameter_mm=diameter, efl_mm=f, attributes={'magnification_X': int(mag), 'NA': float(na),
                   'working_distance_mm': float(wd), 'cover_glass_mm': float(glass),
                   'parfocal_distance_mm': float(parfocal)})


def parts(pdf=PDF):
    records = list(_candidates(pdf))
    counts = Counter(p.id.casefold() for p in records)
    # PCL-29 is printed twice with conflicting specifications. Never infer PCL-28.
    return [p for p in records if counts[p.id.casefold()] == 1]


if __name__ == '__main__':
    run('scientificcomponents', parts(), None)

"""Union Optic ordering tables, visually transcribed from pdftoppm -cropbox renders."""
import hashlib
from pathlib import Path

from optoparts.importers._catalog import make, run

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/union-optic'
POLAR = ROOT / 'UO_Polarizing_Optic_EN.pdf'
ELEMENT = ROOT / 'UO_Optical_Element_EN.pdf'
HASHES = {
    POLAR: '974d1685753c4559079bc36e424194219e2f256e2accaab2d3beec8b4fb15b23',
    ELEMENT: '15e7b4d142c8a76db708ce31a1a31f8806116b98a7cc1e6b5cac95e75c811aad',
}

# Wavelength and size headings are independent of part numbers. Keep the
# double hyphen and the unavailable cell exactly as printed on PDF p.17.
PBS = '''
397-405 BK7 PBS0110-397-405 PBS0112-397-405 PBS0120-397-405 PBS0125-397-405
423 BK7 PBS0110-423 PBS0112-423 PBS0120-423 PBS0125-423
460-488 BK7 PBS0110-460-488 PBS0112-460-488 PBS0120-460-488 PBS0125-460-488
515-532 BK7 PBS0110-515-532 PBS0112-515-532 PBS0120-515-532 PBS0125-515-532
532-556 BK7 PBS0110-532-556 PBS0112-532-556 PBS0120-532-556 PBS0125-532-556
626-635 BK7 PBS0110-626-635 PBS0112-626-635 PBS0120-626-635 PBS0125-626-635
645-665 BK7 PBS0110-645-665 PBS0112-645-665 PBS0120-645-665 PBS0125-645-665
729 BK7 PBS0110-729 PBS0112-729 PBS0120-729 PBS0125-729
780-810 BK7 PBS0110-780-810 PBS0112-780-810 PBS0120-780-810 PBS0125-780-810
850-866 BK7 PBS0110-850-866 PBS0112-850-866 PBS0120-850-866 PBS0125-850-866
890-915 BK7 PBS0110-890-915 PBS0112-890-915 PBS0120-890-915 PBS0125-890-915
970-980 BK7 PBS0110-970-980 PBS0112-970-980 PBS0120-970-980 PBS0125-970-980
1028-1064 BK7 PBS0110-1028-1064 PBS0112-1028-1064 PBS0120-1028-1064 PBS0125-1028-1064
1053-1083 BK7 PBS0110-1053-1083 PBS0112--1053-1083 PBS0120-1053-1083 PBS0125-1053-1083
1310 BK7 PBS0110-1310 PBS0112-1310 PBS0120-1310 PBS0125-1310
1525-1575 BK7 PBS0110-1525-1575 PBS0112-1525-1575 PBS0120-1525-1575 PBS0125-1525-1575
2000-2100 UVFS PBS1110-2000-2100 PBS1112-2000-2100 PBS1120-2000-2100 /
420-680 SF_Glass PBS9010-420-680 PBS9012-420-680 PBS9020-420-680 PBS9025-420-680
620-1000 SF_Glass PBS9010-620-1000 PBS9012-620-1000 PBS9020-620-1000 PBS9025-620-1000
900-1300 SF_Glass PBS9010-900-1300 PBS9012-900-1300 PBS9020-900-1300 PBS9025-900-1300
1200-1600 SF_Glass PBS9010-1200-1600 PBS9012-1200-1600 PBS9020-1200-1600 PBS9025-1200-1600
'''
TWO_CHANNEL = '''
532 BK7 PBS0012-532 PBS0025-532
633 BK7 PBS0012-633 PBS0025-633
780 BK7 PBS0012-780 PBS0025-780
1064 BK7 PBS0012-1064 PBS0025-1064
'''
HIGH_POWER = '''
260-270 UVFS PBS1312-260-270 PBS1320-260-270
351-355 UVFS PBS1312-351-355 PBS1320-351-355
515-532 UVFS PBS1312-515-532 PBS1320-515-532
1028-1064 UVFS PBS1312-1028-1064 PBS1320-1028-1064
'''
BSC = '''
5 BSC0105-4 BSC0105-6 BSC0105-9
10 BSC0110-4 BSC0110-6 BSC0110-9
12.7 BSC0112-4 BSC0112-6 BSC0112-9
15 BSC0115-4 BSC0115-6 BSC0115-9
20 BSC0120-4 BSC0120-6 BSC0120-9
25.4 BSC0125-4 BSC0125-6 BSC0125-9
'''
NPB = '''
420-700 BK7 NPB0110-420-700 NPB0112-420-700 NPB0120-420-700 NPB0125-420-700
700-1000 BK7 NPB0110-700-1000 NPB0112-700-1000 NPB0120-700-1000 NPB0125-700-1000
900-1200 BK7 NPB0110-900-1200 NPB0112-900-1200 NPB0120-900-1200 NPB0125-900-1200
1200-1600 BK7 NPB0110-1200-1600 NPB0112-1200-1600 NPB0120-1200-1600 NPB0125-1200-1600
'''


def rows(table):
    for line in table.strip().splitlines():
        yield line.split()


def cube(pdf, page, sku, size, material, band, subtype, label, attrs):
    spectrum = (dict(wavelength_range_nm=tuple(map(int, band.split('-')))) if '-' in band
                else dict(center_wavelength_nm=int(band)))
    return make(pdf, page, sku, 'beamsplitter', subtype,
                f'{sku} {label} beamsplitter cube, {size} mm, {band} nm',
                width_mm=size, height_mm=size, length_mm=size, material=material,
                attributes=attrs, **spectrum)


def cubes():
    sizes = (10, 12.7, 20, 25.4)
    for table, page, edges, label, attrs in [
        (PBS, 17, sizes, 'Polarizing', {'Tp/Ts': '>1000:1'}),
        (TWO_CHANNEL, 17, (12.7, 25.4), 'Two-channel polarizing', {'Tp/Ts': '>1000:1', 'Rs/Rp': '>200:1'}),
        (HIGH_POWER, 18, (12.7, 20), 'High power polarizing', {'Tp/Ts': '>1000:1'}),
    ]:
        for band, glass, *skus in rows(table):
            for size, sku in zip(edges, skus, strict=True):
                if sku != '/':
                    yield cube(POLAR, page, sku, size, glass.replace('_', ' '), band, 'cube-polarizing', label, attrs)
    for size, *skus in rows(BSC):
        for band, sku in zip(('400-700', '650-900', '900-1200'), skus, strict=True):
            yield cube(ELEMENT, 31, sku, float(size), 'BK7', band, 'cube', 'Average polarization',
                       {'T/R': '50:50±5%', 'polarization': 'Avg'})
    for band, glass, *skus in rows(NPB):
        for size, sku in zip(sizes, skus, strict=True):
            yield cube(ELEMENT, 32, sku, size, glass, band, 'cube-nonpolarizing', 'Non-polarizing',
                       {'T/R': '45:45±5%'})


def prism(page, sku, kind, material, **spec):
    return make(ELEMENT, page, sku, 'prism', kind, f"{sku} {material} {kind.replace('-', ' ')} prism",
                material=material, **spec)


def prisms():
    # Retain the manufacturer's dimension labels for nonrectangular optics.
    for size, bk7, silica in [
        (2, 'RAP0002', 'RAP1002'), (3.2, 'RAP0003', 'RAP1003'), (5, 'RAP0005', 'RAP1005'),
        (10, 'RAP0010', 'RAP1010'), (12.7, 'RAP0012', 'RAP1012'), (15, 'RAP0015', 'RAP1015'),
        (20, 'RAP0020', 'RAP1020'), (25.4, 'RAP0025', 'RAP1025'), (30, 'RAP0030', 'RAP1030'),
        (38.1, 'RAP0038', 'RAP1038'), (50.8, 'RAP0050', 'RAP1050'),
    ]:
        for sku, glass in [(bk7, 'BK7'), (silica, 'Fused Silica')]:
            yield prism(34, sku, 'right-angle', glass, attributes=dict(A_mm=size, B_mm=size, C_mm=size))
    for a, h, ptp, spp in [(7, 6, 'PTP0007', 'SPP0007'), (10, 10, 'PTP0010', 'SPP0010'),
                           (20, 20, 'PTP0020', 'SPP0020'), (25.4, 25.4, 'PTP0025', 'SPP0025')]:
        attrs = dict(A_mm=a, h_mm=h, deviation_arcsec='<30')
        yield prism(35, ptp, 'penta', 'BK7', attributes=attrs)
        yield prism(35, spp, 'beamsplitter-penta', 'BK7', attributes={**attrs, 'T/R': '20:80±5%'})
    for sku, d, h, deviation in [('CNP0012', 12.7, 10, 10), ('CNP0015', 15, 11, 10),
                                 ('CNP0025', 25.4, 19, 5), ('CNP0050', 50.8, 38, 5)]:
        yield prism(36, sku, 'corner-cube', 'BK7', diameter_mm=d, length_mm=h,
                    attributes=dict(deviation_arcsec=deviation))
    for bk7, uvfs, ar in [('POP0012-0', 'POP1012-0', 'None'), ('POP0012-4', 'POP1012-4', '400-700'),
                          ('POP0012-5', 'POP1012-5', '515-532'), ('POP0012-1', 'POP1012-1', '1028-1064')]:
        for sku, glass in [(bk7, 'BK7'), (uvfs, 'UVFS')]:
            yield prism(36, sku, 'porro', glass, diameter_mm=12.7, length_mm=12.7,
                        attributes=dict(deviation_arcsec='<10', AR_coating_nm=ar))
    for sku, a, b, h in [('DVP0105', 21.1, 5, 5), ('DVP0110', 42.3, 10, 10),
                         ('DVP0115', 63.4, 15, 15), ('DVP0120', 80, 20, 20)]:
        yield prism(37, sku, 'dove', 'BK7', attributes=dict(A_mm=a, B_mm=b, h_mm=h))
    for sku, a, b, c in [
        ('RBP0005', 5, 5, 7.1), ('RBP0105', 3.5, 5, 7.1), ('RBP0010', 10, 10, 14.1),
        ('RBP0110', 7.1, 10, 14.1), ('RBP0012', 12.7, 12.7, 18), ('RBP0112', 9, 12.7, 18),
        ('RBP0020', 20, 20, 28.3), ('RBP0120', 14.1, 20, 28.3),
        ('RBP0025', 25.4, 25.4, 35.9), ('RBP0125', 18, 25.4, 35.9),
    ]:
        yield prism(37, sku, 'rhomboid', 'BK7', attributes=dict(A_mm=a, B_mm=b, C_mm=c, deviation_arcsec='<30'))
    for brp, elp, glass, size, apex in [
        ('BRP0112', 'ELP0112', 'BK7', 12.7, 67), ('BRP0125', 'ELP0125', 'BK7', 25.4, 67),
        ('BRP1112', 'ELP1112', 'UVFS', 12.7, 69.1), ('BRP1125', 'ELP1125', 'UVFS', 25.4, 69.1),
        ('BRP9112', 'ELP9112', 'SF11', 12.7, 59), ('BRP9125', 'ELP9125', 'SF11', 25.4, 59),
    ]:
        yield prism(37, brp, 'brewster', glass, center_wavelength_nm=800,
                    attributes=dict(A_mm=size, T_mm=size, apex_angle_deg=apex))
        yield prism(38, elp, 'equilateral', glass, thickness_mm=size, attributes=dict(A_mm=size, apex_angle_deg=60))
    for sku, glass, angle, dev, wave in [
        ('WED0125-1', 'BK7', '1°57′', 1, 632.8), ('WED0125-2', 'BK7', '3°53′', 2, 632.8),
        ('WED0125-4', 'BK7', '7°41′', 4, 632.8), ('WED0125-6', 'BK7', '11°21′', 6, 632.8),
        ('WED1125-1', 'UVFS', '2°6′', 1, 355), ('WED1125-2', 'UVFS', '4°11′', 2, 355),
        ('WED1125-4', 'UVFS', '8°17′', 4, 355), ('WED1125-6', 'UVFS', '12°25′', 6, 355),
    ]:
        yield prism(38, sku, 'wedge', glass, diameter_mm=25.4, center_wavelength_nm=wave,
                    attributes=dict(wedge_angle=angle, deviation_deg=dev, thinnest_edge_mm=3))
    yield prism(39, 'ANP9112', 'anamorphic', 'N-SF11', attributes=dict(A_mm=12, B_mm=12, C_mm=8.5, wedge_angle='29°26′'))
    for sku, glass, a, b, h, band in [
        ('PPB0111', 'BK7', 33, 19, 11, (380, 2100)), ('PPB0122', 'BK7', 66, 38, 22, (380, 2100)),
        ('PPB1111', 'UVFS', 33, 19, 11, (190, 2200)), ('PPB1122', 'UVFS', 66, 38, 22, (190, 2200)),
    ]:
        yield prism(39, sku, 'pellin-broca', glass, wavelength_range_nm=band,
                    attributes=dict(A_mm=a, B_mm=b, h_mm=h, phi_deg=78.43))


def parts():
    for pdf, digest in HASHES.items():
        if hashlib.sha256(pdf.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Recheck transcriptions against {pdf.name} before importing this revision')
    yield from cubes()
    yield from prisms()


if __name__ == '__main__':
    run('union-optic', parts(), None)

"""Import literal XBPA rows in Asahi Spectra's Bandpass Filters for Light Sources."""
from hashlib import sha256
from pathlib import Path
import re

from optoparts.importers._catalog import make, run

PDF = Path('.cache/catalogs/asahi/bpfforlightsources.pdf')


def rows(text):
    for line in text.splitlines():
        if 'XBPA' not in line:
            continue
        line = ' '.join(line.split()).replace('％', '%')
        # In the reviewed PDF the two tolerance cells for 810 and 830 nm
        # appear one line early in pdftotext. Verified against rendered p.2.
        line = re.sub(r'^(810|830)nm 12nm 65% XBPA\1\b', r'\1nm (±3nm) 12nm (±3nm) 65% XBPA\1', line)
        m = re.match(r'(\d+)nm \(±(\d+)nm\) (\d+)nm \(±(\d+)nm\) (\d+)% (XBPA\1)\b', line)
        if not m:
            raise ValueError(f'Unexpected Asahi row: {line!r}')
        yield m[6], dict(center_wavelength_nm=int(m[1]), bandwidth_nm=int(m[3]),
                         attributes={'center_tolerance_nm': int(m[2]), 'FWHM_tolerance_nm': int(m[4]),
                                     'min_transmission_pct': int(m[5]), 'max_thickness_mm': 6})


def parts(pdf=PDF):
    if sha256(pdf.read_bytes()).hexdigest() != '1f1af795239011aa1c22d3f201a29619ab90609c3b780943d12e8eeb814ab3cd':
        raise ValueError('Unreviewed Asahi edition')
    records = {}
    for page, text in enumerate(pdf.with_suffix('.pdf.txt').read_text().split('\f'), 1):
        for sku, spec in rows(text):
            part = make(pdf, page, sku, 'filter', 'bandpass',
                        f"Asahi Spectra {spec['center_wavelength_nm']} nm bandpass filter, {spec['bandwidth_nm']} nm FWHM",
                        diameter_mm=25, clear_aperture_mm=22, **spec)
            if page == 2:
                source = part.sources[0]
                part.sources.append(source.model_copy(update={'url': source.url.split('#')[0] + '#page=1',
                                                              'note': 'PDF page 1, shared dimensions'}))
            if sku in records:
                raise ValueError(f'Duplicate filter {sku}')
            records[sku] = part
    if len(records) != 69:
        raise ValueError(f'Expected 69 filters, found {len(records)}')
    yield from records.values()


if __name__ == '__main__':
    run('asahi', parts(), None)

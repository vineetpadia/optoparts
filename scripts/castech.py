"""Extract family-level tables, not orderable SKUs, from three supplied CASTECH PDFs."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    'Fiber-Free Space Isolators_CASTECH.pdf': 'a28f735ca5ba6ee065099ef116d47241462f17132bdbfaaf6e3785c4925e805d',
    'RF Drivers_CASTECH.pdf': 'fac16c20076c656c9049cad372222d0453697dd731776794e45509c41ed03f77',
    'castech-laser components 2025-2026.pdf': 'c572e92a2268d917b9f13f49e445c9ea7f66e401f683a50140be3bbd9d01b377',
}


def extract(pages):
    rows = []
    def add(page, family, **fields):
        rows.append(dict(pdf_page=page, family=family, **fields))

    def text(n):
        return ' '.join(pages[n-1].split())

    if len(pages) == 5:
        pattern = (r'(HPISO-[\w-]+) (1064nm )?≤(\d+)(m?W) (?:1080nm )?(?:\d+J/cm² @1064nm )?'
                   r'(Non-PM|PM) Fiber ≤([\d.]+)dB >(\d+)dB')
        for code, wl, power, unit, fiber, loss, isolation in re.findall(pattern, text(2)):
            if not wl and not (code.endswith('A01') and '1030, 1064,' in text(2) and '1080nm' in text(2)):
                raise ValueError(code)
            add(2, 'fiber-free-space-isolator', template=code, fiber=fiber,
                center_options_nm=[1064] if wl else [1030,1064,1080],
                max_average_power_w=int(power)/(1000 if unit == 'mW' else 1),
                insertion_loss_lte_db=float(loss), peak_isolation_gt_db=int(isolation))
        expected = 23
    elif len(pages) == 4:
        for chunk in re.split(r'(?=CARD-[FT][A-Z]-f-vpt-)', text(2))[1:]:
            freq, lo, hi = re.search(r'(\d[\d., ~]+)\s*MHz\s+([\d.]+)~(\d+) W', chunk).groups()
            key = 'frequency_range_mhz' if '~' in freq else 'frequency_options_mhz'
            add(2, 'rf-driver', template=chunk.split()[0], power_range_w=[float(lo),float(hi)],
                **{key: [float(x) for x in re.split('[~,]',freq)]})
        expected = 7
    else:
        def table(n):
            return text(n).split('Typical Specifications')[1].split('Housing dimensions')[0]
        for wl, ap, freq, span, material in re.findall(r'([\d-]+) nm ([\d.-]+) mm (\d+)(?:±(\d+))? MHz (CQ|TE)', table(19)):
            add(19, 'acousto-optic-frequency-shifter', wavelength_nm=list(map(int,wl.split('-'))),
                active_aperture_mm=list(map(float,ap.split('-'))), frequency_mhz=int(freq),
                frequency_plus_minus_mhz=int(span) if span else None, material_code=material)
        for wl, freq, loss, ext, op, ns, fiber in re.findall(
                r'(\d+) nm ([\d，]+) MHz ≤([\d.]+) dB >(\d+) dB ([＜≤])(\d+) ns (\S+)',table(21)):
            add(21,'fiber-coupled-acousto-optic-modulator', wavelength_nm=[int(wl)],
                frequency_options_mhz=list(map(int,freq.split('，'))), insertion_loss_lte_db=float(loss),
                extinction_ratio_gt_db=int(ext), fiber=fiber,
                **{'rise_fall_lt_ns' if op == '＜' else 'rise_fall_lte_ns': int(ns)})
        for wl, aperture, freq, channels, xt, eff in re.findall(
                r'(\d+) nm ([\d.-]+) mm (\d+) MHz (\d+) >(\d+) dB ≥ (\d+)%',table(22)):
            add(22,'multi-channel-acousto-optic-modulator', wavelength_nm=[int(wl)],
                aperture_mm=list(map(float,aperture.split('-'))), frequency_mhz=int(freq), channels=int(channels),
                channel_crosstalk_gt_db=int(xt), diffraction_efficiency_gte_percent=int(eff))
        expected = 19
    if len(rows) != expected:
        raise ValueError(f'Expected {expected} rows, found {len(rows)}')
    return rows


def build(paths):
    result = []
    for name, digest in FILES.items():
        pdf, = [p for p in paths if sha256(p.read_bytes()).hexdigest() == digest]
        text = subprocess.check_output(['pdftotext','-layout',str(pdf),'-']).decode()
        rows = extract(text.removesuffix('\f').split('\f'))
        result.append(dict(filename=name, sha256=digest, rows=rows))
    return dict(vendor='castech', kind='catalog_family_specifications', orderable_skus=False,
                note='Templates contain unselected options. Main catalog tables are typical specifications. '
                     'One-element wavelength and aperture arrays are nominal; two elements are interval endpoints.',
                sources=result)


if __name__ == '__main__':
    data = build([Path(s) for s in sys.argv[1:]])
    (ROOT/'data/reports/castech-families.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

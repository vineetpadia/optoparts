"""Write the first screened optical design, not an approved mechanical assembly."""
from __future__ import annotations

import csv
from html import escape
import json
from pathlib import Path

from . import export, store


def _layout(design):
    ids = [escape(e['part_id']) for e in design['elements']]
    half = 70 / design['gaussian']['magnification']
    focus = design.get('intermediate_focus_after_first_mm')
    waist = f'L{180 + 480 * focus / design["air_gap_mm"]:.2f} 150' if focus is not None else ''
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 310" width="840" height="310">
    <rect width="840" height="310" fill="#101e32"/>
    <path d="M20 {150-half} H180 {waist} L660 80 H820 V220 H660 {waist} L180 {150+half} H20Z" fill="#47d9b4" opacity=".45"/>
    <path d="M20 150 H820" stroke="#fff" stroke-dasharray="6 6"/>
    <path d="M180 55 V245 M660 55 V245" stroke="#b1e4ff" stroke-width="8"/>
    <g font-family="sans-serif" text-anchor="middle" font-size="16" fill="white">
    <text x="180" y="32">{ids[0]}</text><text x="660" y="32">{ids[1]} (flipped)</text>
    <text x="420" y="71">Vertex gap {design['air_gap_mm']:.3f} mm</text>
    <text x="90" y="106">Ø {design['source']['beam_diameter_mm']:g} mm</text>
    <text x="744" y="70">Ø {design['gaussian']['output_diameter_mm']:.3f} mm</text>
    <text x="420" y="282">{design['wavelength_nm']:g} nm · {design['architecture'].title()} expander · schematic, not to scale</text>
    </g></svg>'''


def write_pack(directory: str, report: dict) -> None:
    """Create a new directory only. Never overwrite a previous design."""
    if not report['results']:
        raise ValueError('no qualifying design to export; relax constraints or check inventory')
    design = report['results'][0]
    elements = [dict(e, part=store.get(e['part_id'])) for e in design['elements']]
    args = (elements, design['wavelength_nm'], design['source'])
    files = {'design.json': json.dumps(report, indent=2, allow_nan=False) + '\n',
             'layout.svg': _layout(design), 'system.zmx': export.to_zmx(*args),
             'optiland_model.py': export.to_optiland_python(*args)}
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        (path / name).write_text(content, encoding='utf-8')
    for name, rows, keys in [
        ('lens_bom.csv', design['lens_bom']['lines'],
         'id title quantity on_hand to_buy unit_price currency line_total price_status price_retrieved_at price_stale in_stock_at_retrieval url'),
        ('spacing.csv', design['gap_sensitivity'],
         'gap_offset_mm diameter_after_1m_mm divergence_mrad within_second_aperture'),
    ]:
        with (path / name).open('w', newline='', encoding='utf-8') as stream:
            writer = csv.DictWriter(stream, fieldnames=keys.split(), extrasaction='ignore')
            writer.writeheader()
            writer.writerows(rows)

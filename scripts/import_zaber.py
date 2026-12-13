"""Import printed model rows from Zaber's September 2018 specification tables."""
import argparse
import re
from collections import Counter
from pathlib import Path

from optoparts import store
from optoparts.importers._catalog import checked, make

ROOT = Path(__file__).resolve().parents[1] / '.cache/catalogs/zaber'
LINEAR = 'travel_mm microstep_um accuracy_um repeatability_um backlash_um '
SPEED = 'min_speed_um_s max_speed_mm_s '
LOAD = 'max_centred_load_n max_cantilever_load_n_cm '
ROTARY = 'microstep_deg max_centred_load_n accuracy_deg repeatability_deg backlash_deg min_speed_deg_s max_speed_deg_s '
MIRROR = 'travel_deg microstep_deg accuracy_deg repeatability_deg backlash_deg max_speed_deg_s '
MANUAL = 'travel_mm ' + LOAD + 'parallelism_um '
# Column order and units vary even within a product family. Key by the exact
# Specifications heading, never by drawings, example assemblies or model stems.
TABLES = {}


def table(series, subtype, columns):
    for name in series.split():
        TABLES[name] = subtype, columns.split()


table('A-BAR-E', 'electric-cylinder', 'travel_mm microstep_um accuracy_um repeatability_um peak_thrust_n backlash_um ' + SPEED + 'max_current_ma weight_kg')
table('X-NA-E T-NA T-LA LAC NA', 'linear-actuator', LINEAR + SPEED + 'weight_kg')
table('T-NA-SV', 'linear-actuator', 'travel_mm vacuum_rating_torr microstep_um accuracy_um repeatability_um backlash_um ' + SPEED + 'weight_kg')
table('X-LDQ-AE X-LDM-AE', 'linear-stage', 'travel_mm min_increment_nm accuracy_um repeatability_um backlash_um max_speed_mm_s max_acceleration_m_s2 ' + LOAD + 'weight_kg')
table('X-DMQ-DE', 'linear-stage', 'travel_mm accuracy_um repeatability_um encoder_resolution_nm force_constant_n_a ' + SPEED + 'max_centred_load_n peak_thrust_n weight_kg')
table('X-LRQ-DEC X-LRQ-EC', 'linear-stage', LINEAR + 'max_speed_mm_s peak_thrust_n ' + LOAD + 'weight_kg')
table('X-LRM-DE X-LRT-EC X-LRM-E X-LHM-E T-LS', 'linear-stage', LINEAR + SPEED + LOAD + 'peak_thrust_n weight_kg')
table('X-LSQ-E', 'linear-stage', LINEAR + SPEED + 'max_centred_load_n peak_thrust_n weight_kg')
table('X-BLQ-E', 'linear-stage', LINEAR + 'min_speed_um_s max_speed_m_s max_centred_load_n peak_thrust_n weight_kg')
table('X-LSM-E LSA X-LRQ-SV X-LSM-SV', 'linear-stage', LINEAR + 'max_speed_mm_s ' + LOAD + 'peak_thrust_n weight_kg')
table('X-VSR-SV', 'vertical-stage', LINEAR + 'max_speed_mm_s max_continuous_thrust_n peak_thrust_n weight_kg')
table('LSA-V', 'linear-stage', LINEAR + 'max_speed_mm_s max_continuous_thrust_n peak_thrust_n weight_kg')
table('TSB', 'linear-stage', MANUAL + 'manual_micrometer_head mounting_thread')
table('TSB-V', 'linear-stage', MANUAL + 'vacuum_rating_torr mounting_thread')
table('X-VSR', 'vertical-stage', LINEAR + 'max_speed_mm_s peak_thrust_n max_continuous_thrust_n weight_kg')
table('X-RST-DE X-RST-E', 'rotation-stage', ROTARY + 'max_continuous_torque_n_m weight_kg')
table('X-RSW-E X-RSM-E X-RSM-SV', 'rotation-stage', ROTARY + 'max_continuous_torque_n_cm weight_kg')
table('X-RSW-SV', 'rotation-stage', ROTARY + 'peak_torque_n_cm weight_kg')
table('X-RSB-E', 'rotation-stage', ROTARY + 'max_torque_n_cm weight_kg')
table('X-NMS-E', 'stepper-motor', 'microstep_deg accuracy_deg repeatability_deg min_speed_deg_s max_speed_deg_s max_torque_n_cm weight_kg')
table('X-FWR-E', 'filter-wheel', 'optic_count adjacent_change_ms optic_diameter_mm accuracy_deg repeatability_deg weight_kg')
table('T-MM', 'mirror-mount', MIRROR + 'weight_kg')
table('T-MM-V', 'mirror-mount', MIRROR + 'vacuum_rating_torr weight_kg')
table('X-GSR-E X-GSM-E', 'goniometer', 'microstep_deg max_centred_load_n min_speed_deg_s max_speed_deg_s travel_deg backlash_deg accuracy_deg repeatability_deg weight_kg')
table('X-GSM-SV', 'goniometer', ROTARY + 'travel_deg weight_kg')
table('X-GLP-E', 'parallel-gripper', 'travel_mm microstep_um repeatability_um backlash_um max_speed_mm_s peak_thrust_n')
table('M-LSM', 'micromanipulator', LINEAR + 'max_speed_mm_s probe_diameter_mm probe_angle_deg joystick_control weight_kg')
table('ASR-E', 'microscope-stage', 'microstep_um accuracy_um repeatability_um backlash_um max_speed_mm_s flatness_um peak_thrust_n weight_kg')
table('X-MCB1 X-MCB2 X-MCA', 'motor-controller', 'max_current_per_phase_ma input_voltage_vdc operating_temperature_c')
table('X-JOY3', 'joystick', 'current_ma length_mm width_mm height_mm')


def value(token):
    if token in ('10-3', '10-6'):
        return 10 ** -int(token[-1])
    if re.fullmatch(r'\d+(?:\.\d+)?', token):
        return float(token)
    if re.fullmatch(r'(?:<|±)\d+(?:\.\d+)?|\d+–\d+|M6|1/4˝-20|Yes|No|Velocity Mode', token):
        return token
    raise ValueError(token)


def rows(page):
    match = re.search(r'(?m)^ *([A-Z0-9-]+) +Specifications *$', page)
    if not match:
        return
    series = match[1]
    body = page[match.end():].split('1. Complete')[0]
    if series == 'T-OMG':
        axes = re.findall(r'(?:T-OMG\s+)?Axis [12] \((Azimuth|Elevation)\)\s+\+/-\s*([\d.]+)', body)
        if 'T-OMG ' in body and len(axes) == 2:
            yield series, 'gimbal-mount', {f'{axis.lower()}_travel_deg': '±' + travel for axis, travel in axes}
        return
    if series not in TABLES:
        return
    subtype, columns = TABLES[series]
    prefix = re.sub(r'-(?:DEC|EC|DE|AE|E|SV|V)$', '', series)
    for line in body.splitlines():
        cells = re.sub(r'(<|±)\s+', r'\1', line.replace('+/-', '±')).split()
        if not cells or not re.fullmatch(re.escape(prefix) + r'[A-Z0-9]*(?:-[A-Z0-9]+)*', cells[0]):
            continue
        sku, *tokens = cells
        if not (sku == series and subtype in ('motor-controller', 'joystick')) and not re.match(re.escape(prefix) + r'\d', sku):
            continue
        if subtype == 'motor-controller' and tokens[3:5] == ['ASCII,', 'Binary']:
            tokens = tokens[:3]
        if subtype == 'joystick' and tokens[:2] == ['ASCII,', 'Binary']:
            tokens = tokens[2:]
        if subtype == 'micromanipulator' and tokens[-3:-1] == ['Velocity', 'Mode']:
            tokens[-3:-1] = ['Velocity Mode']
        if len(tokens) != len(columns):
            continue
        attrs = dict(zip(columns, map(value, tokens)))
        if series.endswith(('-V', '-SV')):
            attrs['vacuum_compatible'] = True
        if subtype == 'linear-stage':
            attrs['operation'] = 'manual' if series.startswith('TSB') else 'motorized'
        yield sku, subtype, attrs


def parts(root=ROOT):
    seen = {}
    for path in sorted(root.glob('*.pdf.txt')):
        for number, page in enumerate(path.read_text().split('\f'), 1):
            for sku, subtype, attrs in rows(page):
                if sku in seen:
                    if seen[sku] != (subtype, attrs):
                        raise ValueError(f'Conflicting specifications for {sku}')
                    continue
                seen[sku] = subtype, attrs
                title = f"{sku} {subtype.replace('-', ' ')}"
                yield make(path.with_suffix(''), number, sku, 'optomechanics', subtype, title, attributes=attrs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    records = [checked(p) for p in parts()]
    if not records:
        parser.error('No Zaber specification tables found')
    if not args.dry_run:
        for record in records:
            store.save(record)
    print(len(records), Counter(p.component.subtype for p in records))

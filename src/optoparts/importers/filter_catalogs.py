"""Import individual filters from cached pdftotext -layout catalogues."""
import re
from pathlib import Path

from ._catalog import make, run


# In both catalogues a second, higher wavelength denotes another band,
# not an exceptionally wide single passband.
def _bands(code, chroma=False):
    values = list(map(int, code.split('/')))
    if len(values) == 2 and values[1] < values[0]:
        center, width = values
        spec = {'center_wavelength_nm': center}
        if chroma:
            spec['bandwidth_nm'] = width
        else:
            # Semrock specifies transmission bandwidth, not necessarily FWHM.
            spec['attributes'] = {'nominal_bandwidth_nm': width}
        return 'bandpass', spec
    return 'multiband', {'attributes': {'nominal_bands_nm': code}}


_CHROMA = re.compile(
    r'(?<![\w/-])(?:'
    r'(?:ZET|RET|ET|AT|PCR|MV|RS|D)(?P<bands>\d{3,4}(?:/\d+)+)(?:BP|[xm](?:-TRF|-2p)?(?:v2)?)?(?: V2)?'
    r'|(?:ET|AT|RET)(?P<cut>\d{3,4})(?P<edge>LP|lp(?:-TRF)?|sp-2p(?:8|/1350)?)'
    r'|ZET(?P<notch>\d{3,4})(?:TopNotch|NF)'
    r'|(?:ZT|RT|AT|T)\d{3,4}(?:[/-]\d+)*(?:rpc(?:v2|-XT)?|rdc(?:xt-NIR|xt|-xxrxt|-sp|-xt|-xr)?|dcrb|bcm|DC|sp-2p|lp(?:xrxt|xru|xr|xt)?)'
    r')(?![\w/-])')


def chroma(text):
    for m in _CHROMA.finditer(text):
        if m['bands']:
            subtype, spec = _bands(m['bands'], chroma=True)
        elif m['cut']:
            subtype = 'shortpass' if m['edge'].startswith('sp') else 'longpass'
            spec = {'cut_wavelength_nm': int(m['cut'])}
        elif m['notch']:
            subtype, spec = 'notch', {'center_wavelength_nm': int(m['notch'])}
        else:
            subtype, spec = 'dichroic', {}
        yield m[0], subtype, f'Chroma {m[0]} {subtype} filter', spec


_SEMROCK = re.compile(
    r'(?<![\w/-])(?:'
    r'(?:FFB?|FBP|AF|LD|NIR)\d{2}-(?P<bands>\d{3,4}(?:/\d+)+)'
    r'|FF\d{2}-(?P<cut>\d{3,4})/(?P<edge>LP|SP)'
    r'|(?P<laser>LL|NF|VLP|B?LP|B?SP|LPD|NFD|LM)\d{2}-(?P<line>\d{3,4})(?:R[ESU]?|E|U)?'
    r'|(?:FF|AF)\d{3,4}(?:/\d+)*-[SF]?Di\d{2}(?:-t[13])?'
    r'|Di\d{2}-R\d{3,4}(?:/\d+)*(?:-t[13])?'
    r')-(?P<size>25x36|25|12\.5)(?![\w/-])')


def semrock(text):
    lasers = {'LL': 'laser-line', 'NF': 'notch', 'VLP': 'longpass', 'LP': 'longpass',
              'BLP': 'longpass', 'SP': 'shortpass', 'BSP': 'shortpass',
              'LPD': 'dichroic', 'NFD': 'dichroic', 'LM': 'laser-multiplexer'}
    for m in _SEMROCK.finditer(text):
        if m['bands']:
            subtype, spec = _bands(m['bands'])
        elif m['cut']:
            subtype = 'longpass' if m['edge'] == 'LP' else 'shortpass'
            spec = {'cut_wavelength_nm': int(m['cut'])}
        elif m['laser']:
            subtype = lasers[m['laser']]
            spec = {} if m['laser'] == 'LM' else {'attributes': {'nominal_laser_nm': int(m['line'])}}
        else:
            subtype, spec = 'dichroic', {}
        if m['size'] == '25x36':
            spec['attributes'] = {**spec.get('attributes', {}), 'nominal_size_mm': '25x36'}
        else:
            spec['diameter_mm'] = float(m['size'])
        yield m[0], subtype, f'Semrock {m[0]} {subtype} filter', spec


# MidOpt's Part # / Description / Useful Range tables list the base part
# numbers. Never synthesize mount variants from the ordering examples.
_MIDOPT = re.compile(
    r'^\s*((BP|BN|PE|DB|TB|LP|SP|NF|ND|AB|AC|LA|LB|FL)\d{3,4}(?:/\d+)*) '
    r'(.+?) (\d{3,4}-\d{3,4}(?:, \d{3,4}-\d{3,4})*)(?: [•*† ]*)?$')


def midopt(text):
    types = {'BP': 'bandpass', 'BN': 'bandpass', 'AB': 'bandpass', 'PE': 'photopic',
             'DB': 'multiband', 'TB': 'multiband', 'SP': 'shortpass', 'NF': 'notch',
             'LP': 'longpass', 'AC': 'longpass', 'ND': 'ND-absorptive'}
    for line in text.splitlines():
        m = _MIDOPT.fullmatch(' '.join(line.split()))
        if not m:
            continue
        sku, prefix, description, ranges = m.groups()
        if prefix in ('LP', 'AC') and 'longpass' not in description.lower():
            continue  # These prefixes also cover protective windows.
        spec = {}
        if ',' in ranges:
            spec['attributes'] = {'useful_ranges_nm': ranges}
        else:
            spec['wavelength_range_nm'] = tuple(map(int, ranges.split('-')))
        if prefix == 'ND':
            spec['optical_density'] = int(sku[2:]) / 100
        yield sku, types.get(prefix, 'color-balancing'), f'MidOpt {sku} {description}', spec


def parts(root=Path('.cache/catalogs')):
    seen = set()
    for parser in (chroma, semrock, midopt):
        for path in sorted((root / parser.__name__).glob('*.pdf.txt')):
            for page, text in enumerate(path.read_text().split('\f'), 1):
                for sku, subtype, title, spec in parser(text):
                    key = (parser.__name__, sku.casefold())
                    if key not in seen:
                        seen.add(key)
                        yield make(path.with_suffix(''), page, sku, 'filter', subtype, title, **spec)


def cli(argv=None):
    run('filter_catalogs', parts(), argv)


if __name__ == '__main__':
    cli()

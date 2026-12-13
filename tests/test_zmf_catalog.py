import struct

import pytest

from optoparts import store
from optoparts.importers import thorlabs_zmf as zmf


def test_binary_reader_and_integrity():
    header = zmf.HEADER.pack(b'SYNTH', 230607, 1, 4, 1, 0, 0, 12, 10.97, 2.49)
    body = zmf.unpack_model(b'VERS 230607\n', 10.97, 2.49).encode('latin1')
    data = struct.pack('<I', 1001) + header + body
    assert list(zmf.records(data)) == [('SYNTH', 4, 10.97, 2.49, 'VERS 230607\n')]
    for invalid in (data[:-1], data + data[4:], data[4:], data[:-1] + b'!'):
        with pytest.raises(ValueError):
            list(zmf.records(invalid))


def test_model_metadata_not_physical_dimensions():
    text = 'UNIT MM\nSURF 0\nSURF 1\n  TYPE TOROIDAL\n  GLAS BK7\nSURF 2\nSURF 3\n'
    category, spec = zmf.model_spec('LJ0000', 25, 11, text)
    assert category == 'cylindrical-lens' and spec.efl_mm == 25
    assert spec.diameter_mm is None and spec.attributes['model_entrance_pupil_mm'] == 11
    _, spec = zmf.model_spec('AX0000', 1e10, 0, text.replace('TOROIDAL', 'ODDASPHE'))
    assert spec.efl_mm is None and spec.subtype == 'axicon'
    with pytest.raises(ValueError):
        zmf.model_spec('X', 1, 0, text.replace('SURF 2', 'SURF 9'))


def test_spectrum_lookup(monkeypatch):
    rec = store.spectrum('chroma:ET548/10x')
    assert rec['vendor_measurement'] is False and rec['samples']
    assert store.spectrum('../../etc/passwd') is None
    hit = dict(id=rec['part_id'], category='filter', component={'subtype': 'bandpass'},
               title='Example', offer=None)
    monkeypatch.setattr(store, 'load_all', lambda: [hit, dict(hit, id='example:other')])
    result = store.search(with_spectrum=True)
    assert result['total'] == 1 and result['results'][0]['has_spectrum']

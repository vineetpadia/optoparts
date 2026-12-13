import csv
import json
from xml.etree import ElementTree

import pytest

from optoparts import cli, mcp_server, prototype, store
from optoparts.design_pack import write_pack


PAIR = ['eksma:112-0105E', 'eksma:111-0218E']


@pytest.fixture
def catalog(monkeypatch):
    lenses = [store.get(pid) for pid in PAIR]
    holders = [store.get('optosigma:LHCM-12.7'), store.get('optosigma:ALHN-25.4-3')]
    monkeypatch.setattr(store, 'load_all', lambda: lenses + holders)
    return lenses


def test_inventory_design_and_retrace(catalog):
    report = mcp_server.design_expander(532, 2, 4, inventory={p.upper(): 1 for p in PAIR},
                                       inventory_only=True, budget=0)
    design, = report['results']
    assert [e['part_id'] for e in design['elements']] == PAIR
    assert design['lens_bom']['total'] == 0
    assert design['air_gap_mm'] == pytest.approx(72.31618, abs=0.001)
    assert design['vertex_length_mm'] == pytest.approx(78.21618, abs=0.001)
    assert design['gaussian']['output_diameter_mm'] == pytest.approx(8, abs=.01)
    assert design['gaussian']['divergence_mrad'] == pytest.approx(.04234, abs=.0001)
    assert all(c['results'][0]['status'] == 'dimensions_match' for c in design['mount_candidates'])
    trace = mcp_server.simulate_system(design['elements'], 532, design['source'])
    assert trace['afocal'] and not trace['rays_vignetted']
    assert trace['output_beam_diameter_mm'] == pytest.approx(8, abs=.02)
    assert design['gap_sensitivity'][0]['diameter_after_1m_mm'] > 8.3
    assert design['gap_sensitivity'][-1]['diameter_after_1m_mm'] < 7.7
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize('kwargs', [dict(budget=0), dict(budget=1000, currency='EUR'),
                                    dict(inventory_only=True, inventory={PAIR[0]:1}),
                                    dict(max_length_mm=78), dict(tolerance_pct=.001)])
def test_constraints_exclude_pair(catalog, kwargs):
    assert not prototype.design_expander(532, 2, 4, **kwargs)['results']


@pytest.mark.parametrize('args', [(0,2,4), (532,2,1), (532,float('nan'),4), (532,2,4,.9)])
def test_invalid(args):
    with pytest.raises(ValueError):
        prototype.design_expander(*args)


def test_design_pack(catalog, capsys, tmp_path):
    out = tmp_path / 'expander'
    cli.main(['expander','--wavelength','532','--diameter','2','--magnification','4',
              '--inventory', json.dumps({PAIR[0]: 1}), '--output-dir',str(out)])
    report = json.loads(capsys.readouterr().out)
    assert json.loads((out/'design.json').read_text()) == report
    ElementTree.parse(out/'layout.svg')
    compile((out/'optiland_model.py').read_text(), 'optiland_model.py', 'exec')
    assert 'SURF 4' in (out/'system.zmx').read_text()
    rows = list(csv.DictReader((out/'lens_bom.csv').read_text().splitlines()))
    assert [row['to_buy'] for row in rows] == ['0', '1']
    assert len((out/'spacing.csv').read_text().splitlines()) == 6
    with pytest.raises(FileExistsError):
        write_pack(out, report)
    with pytest.raises(ValueError):
        write_pack(out, {'results':[]})

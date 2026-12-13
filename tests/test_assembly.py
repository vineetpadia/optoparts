import asyncio
import json

import pytest

from optoparts import cli, mcp_server, store
from optoparts.assembly import plan_assembly
from optoparts.mounting import check_mounting_chain


LENS = 'optosigma:SLB-25-100P'
SECOND = 'thorlabs:AC254-050-A'


@pytest.mark.parametrize('base', [False, True])
def test_real_drafts_match_direct_checks_and_group_inventory(base):
    report = plan_assembly([LENS.lower(), SECOND, LENS], 76.2, base, {LENS.upper(): 1}, limit=2)
    assert report['status'] == 'draft' and not report['unresolved']
    assert all(report['path_counts'][pid] > 2 for pid in [LENS, SECOND])
    assert [row['rank'] for row in report['results']] == [1, 2]
    draft = report['results'][0]
    assert [s['optic_id'] for s in draft['stations']] == [LENS, SECOND, LENS]
    station = draft['stations'][0]
    assert len(station['part_ids']) == 4 + base
    chain = check_mounting_chain(station['part_ids'], 76.2)
    assert station['checks'] == chain['checks'] and station['status'] == 'draft'
    assert [row['status'] for row in station['checks'][:3]] == [
        'dimensions_match', 'thread_designation_match', 'diameter_match']
    assert station['aperture']['status'] == 'clipping_risk'
    height = station['beam_height']
    assert height['status'] == 'unknown' and height['required_post_top_height_mm'] == 51.2
    assert 'insertion' in str(height['missing']) and 'seating' in height['assumption']
    assert height['documented_mounting_flat']
    if base:
        assert height['insertion_status'] == 'unknown' and height['required_insertion_mm'] is None
        assert 'base thickness' in str(height['missing'])
    else:
        assert height['insertion_status'] == 'conditional'
        assert '0 mm lift' in height['assumption']
        assert height['required_insertion_mm'] > 12.7
    lines = {line['id']: line for line in draft['bom']['lines']}
    assert lines[LENS]['quantity'] == 2 and lines[LENS]['to_buy'] == 1
    assert lines[station['part_ids'][1]]['sources']
    json.dumps(report, allow_nan=False)


def mech(pid, subtype, price=1, **attrs):
    return {'id': pid, 'category': 'optomechanics', 'offer': {'currency': 'USD', 'unit_price': price},
            'component': {'subtype': subtype, 'attributes': attrs}}


@pytest.fixture
def catalog(monkeypatch):
    optic = {'id': 'L', 'category': 'lens', 'offer': {'currency': 'USD', 'unit_price': 10},
             'lens': {'diameter_mm': 25, 'edge_thickness_mm': 2, 'clear_aperture_mm': 23}}
    holder = mech('H', 'lens-mount', optic_diameter_mm=25, optic_thickness_min_mm=1,
                  optic_thickness_max_mm=3, post_thread='8-32', post_thread_gender='female',
                  optical_axis_height_mm=25)
    holder['component']['clear_aperture_mm'] = 21
    post = mech('P', 'post', stud='8-32', stud_gender='male')
    post['component']['diameter_mm'] = 12
    parts = [optic, holder, post, mech('A', 'post-holder', None, post_diameter_mm=12),
             mech('B', 'post-holder', 6, post_diameter_mm=12),
             mech('C', 'post-holder', 2, post_diameter_mm=12.7)]
    monkeypatch.setattr(store, 'load_all', lambda: tuple(parts))
    return parts


def test_price_gaps_not_free_inventory_consumed_once_and_no_cartesian_product(catalog):
    report = plan_assembly(['L'] * 16, inventory={'a': 1}, limit=2)
    assert report['path_counts'] == {'L': 2}
    assert len(report['results']) == 2
    for draft in report['results']:
        assert len(draft['stations']) == 16
        lines = {line['id']: line for line in draft['bom']['lines']}
        assert lines['A']['quantity'] == 1 and lines['B']['quantity'] == 15
        assert draft['bom']['total'] == 16 * 12 + 15 * 6
    catalog.reverse()
    assert report == plan_assembly(['L'] * 16, inventory={'a': 1}, limit=2)
    priced, unknown = plan_assembly(['L'], budget=20)['results']
    assert priced['bom']['total'] == 18
    assert unknown['bom']['total'] is None and unknown['bom']['budget_status'] == 'unknown'


def test_clipping_and_nonpositive_or_ambiguous_height_never_verified(catalog):
    station = plan_assembly(['L'], 20)['results'][0]['stations'][0]
    assert station['aperture']['status'] == 'clipping_risk'
    assert station['beam_height']['required_post_top_height_mm'] == -5
    assert 'Nonpositive' in str(station['beam_height']['reasons'])
    assert station['status'] == 'draft' and station['beam_height']['status'] == 'unknown'
    holder = catalog[1]['component']
    holder['attributes']['centerline_height_mm'] = 30
    del holder['clear_aperture_mm']
    station = plan_assembly(['L'], 80)['results'][0]['stations'][0]
    assert station['beam_height']['required_post_top_height_mm'] is None
    assert station['aperture']['status'] == 'unknown'


@pytest.fixture
def geometry(monkeypatch):
    from copy import deepcopy
    parts = [deepcopy(store.get(pid)) for pid in [LENS, 'edmund:13-787', 'edmund:72-762', 'edmund:58-971']]
    monkeypatch.setattr(store, 'load_all', lambda: tuple(parts))
    return parts


@pytest.mark.parametrize('target,insertion,status', [
    (101.6, 0, 'conflict'), (88.9, 12.7, 'conflict'), (88.899, 12.701, 'conditional'),
    (76.2, 25.4, 'conditional'), (69.85, 31.75, 'conflict'), (69.849, 31.751, 'conflict'),
])
def test_geometric_boundaries(geometry, target, insertion, status):
    height = plan_assembly([LENS], target, limit=1)['results'][0]['stations'][0]['beam_height']
    assert height['status'] == 'unknown' and height['insertion_status'] == status
    assert height['required_insertion_mm'] == insertion
    assert 'clamping' in height['limits']


def test_post_length_is_strict_and_missing_evidence_is_unknown(geometry):
    def screen():
        return plan_assembly([LENS], 63.5)['results'][0]['stations'][0]['beam_height']

    _, mount, post, sleeve = geometry
    post['component']['length_mm'] = 25.4
    assert screen()['insertion_status'] == 'conflict'  # exactly the full post length
    sleeve['component']['attributes']['bore_floor_thickness_mm'] = 6
    assert screen()['insertion_status'] == 'unknown'
    del sleeve['component']['attributes']['bore_floor_thickness_mm']
    assert 'bore_floor_thickness_mm' in str(screen()['missing'])
    sleeve['component']['attributes']['bore_floor_thickness_mm'] = 6.35
    post['id'] = 'other:post'
    assert screen()['insertion_status'] == 'unknown'
    post['id'] = 'edmund:72-761'
    del mount['component']['attributes']['post_axis_from_face_mm']
    assert screen()['required_insertion_mm'] is None


@pytest.mark.parametrize('post,face,top', [('72-772', 'M6 x 1', 51.2), ('72-792', '1/4-20', 50.8)])
def test_optosigma_selects_post_face_by_stud(monkeypatch, post, face, top):
    ids = [LENS, 'optosigma:LHF-25S', f'edmund:{post}', 'edmund:58-971']
    parts = [store.get(pid) for pid in ids]
    monkeypatch.setattr(store, 'load_all', lambda: tuple(parts))
    height = plan_assembly([LENS], 76.2)['results'][0]['stations'][0]['beam_height']
    assert height['required_post_top_height_mm'] == top
    assert face in str(height['reasons']) and height['insertion_status'] == 'conditional'


def test_unresolved_inputs_are_never_dropped(catalog):
    catalog.append({'id': 'ball', 'category': 'catalog-lens', 'component': {'subtype': 'ball', 'diameter_mm': 25}})
    report = plan_assembly(['H', 'L', 'ball', 'missing', 'L'], budget=100)
    assert report['status'] == 'incomplete' and set(report['unresolved']) == {'H', 'ball', 'missing'}
    draft = report['results'][0]
    assert [s['optic_id'] for s in draft['stations']] == report['optic_ids']
    assert draft['bom']['unknown_parts'] == ['missing']
    report = plan_assembly(['L'], include_base=True, budget=100)
    assert 'base' in report['unresolved']['L']
    bill = report['results'][0]['bom']
    assert bill['total'] is None and bill['known_subtotal'] == 10 and bill['budget_status'] == 'unknown'
    catalog[2]['component']['attributes']['stud_gender'] = 'female'
    assert 'post' in plan_assembly(['L'])['unresolved']['L']


def test_cli_and_mcp(catalog, capsys):
    cli.main(['assembly', 'L', 'L', '--beam-height', '80', '--inventory', '{"A":1}', '--limit', '1'])
    report = json.loads(capsys.readouterr().out)
    params = dict(optic_ids=['L', 'L'], beam_height_mm=80, inventory={'A': 1}, limit=1)
    response = asyncio.run(mcp_server.mcp.call_tool('plan_assembly', params))
    assert not response.is_error and response.structured_content == report == plan_assembly(**params)


@pytest.mark.parametrize('kwargs', [dict(optic_ids=[]), dict(optic_ids=['L'] * 17), dict(optic_ids=[' ']),
                                    dict(limit=True), dict(limit=9), dict(beam_height_mm=float('nan')),
                                    dict(beam_height_mm=0), dict(include_base=1), dict(inventory={'L': True})])
def test_invalid_requests(kwargs):
    with pytest.raises(ValueError):
        plan_assembly(**{'optic_ids': ['L'], **kwargs})

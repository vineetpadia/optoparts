from optoparts import mounting, store
from optoparts.relationships import RelationshipIndex


def mech(pid, subtype, body=None, **attrs):
    return {'id': pid, 'category': 'optomechanics',
            'component': {'subtype': subtype, 'diameter_mm': body, 'attributes': attrs}}


def graph(*parts):
    index = RelationshipIndex()
    for part in parts:
        index.add(part)
    result = index.build()
    links = {(a, b): (status, result['reasons'][i]) for a, b, status, i in result['links']}
    assert len(links) == len(result['links'])
    assert len(result['reasons']) == len({reason for _, reason in links.values()})
    linked = {pid for pair in links for pid in pair}
    assert result['roles'] == {p['id']: mounting._role(p) for p in parts if p['id'] in linked}
    return links


def test_discrete_and_range_matches_require_full_diameter_evidence():
    lens = {'id': 'lens', 'category': 'lens', 'lens': {'diameter_mm': 25, 'edge_thickness_mm': 3}}
    catalog = {'id': 'catalog', 'category': 'catalog-lens',
               'component': {'diameter_mm': 25, 'attributes': {'edge_thickness_mm': 3}}}
    unknown = {'id': 'unknown', 'category': 'asphere', 'component': {'diameter_mm': 25, 'thickness_mm': 7}}
    links = graph(lens, catalog, unknown,
                  mech('fixed', 'lens-mount', optic_diameter_mm='25/25.4',
                       optic_thickness_min_mm=2, optic_thickness_max_mm=3),
                  mech('range', 'lens-mount', optic_diameter_min_mm=10, optic_diameter_max_mm=25,
                       optic_thickness_max_mm=2),
                  mech('alternate', 'lens-mount', optic_diameter_mm=30, alternate_optic_diameter_mm=25,
                       optic_thickness_min_mm=3),
                  mech('discrete', 'lens-mount', optic_diameter_mm='24/26'),
                  mech('one-sided', 'lens-mount', optic_diameter_min_mm=20),
                  mech('body', 'lens-mount', body=25),
                  mech('mirror', 'mirror-mount', optic_diameter_mm=25))
    assert links['lens', 'fixed'] == links['catalog', 'fixed']
    assert set(links) == {(pid, holder) for pid in ('lens', 'catalog', 'unknown')
                          for holder in ('fixed', 'alternate')} | {('unknown', 'range')}
    status, reason = links['lens', 'fixed']
    assert status == 'dimensions_match' and '25 mm' in reason and '3 mm' in reason and '2–3 mm' in reason
    assert 'maximum unknown' in links['lens', 'alternate'][1]
    status, reason = links['unknown', 'range']
    assert status == 'partial' and 'edge thickness unknown' in reason and 'minimum unknown' in reason
    assert '10–25 mm' in reason and 'maximum 2 mm' in reason


def test_exclude_non_rim_and_assembly_diameters():
    parts = [{'id': t, 'category': 'catalog-lens', 'component': {'subtype': t, 'diameter_mm': 10}}
             for t in ('ball', 'rod', 'grin-relay', 'fixed-beam-expander')]
    assert not graph(*parts, mech('mount', 'lens-mount', optic_diameter_mm=10))


def test_common_thread_family_is_required_and_conflicts_win(monkeypatch):
    def no_store():
        raise AssertionError('direct interfaces only')

    monkeypatch.setattr(store, 'load_all', no_store)
    holder = mech('mount', 'lens-mount', post_thread='8-32 & M4 x 0.7', post_thread_gender='female')
    links = graph(holder,
                  mech('match', 'post', stud='M4 x 0.7 & 8-32', stud_gender='male'),
                  mech('pitch', 'post', stud='M4', stud_gender='male'),
                  mech('gender', 'post', top_thread='8-32'),
                  mech('female', 'post', top_thread='M4 x 0.7', top_thread_gender='female'),
                  mech('wrong', 'post', stud='M6', top_thread='8-32', top_thread_gender='male'),
                  mech('ambiguous', 'post', stud='8-32 & unreviewed'),
                  mech('unsupported', 'post', stud='M4 x 0.5'),
                  mech('bottom', 'post', bottom_thread='8-32'))
    assert set(links) == {('mount', key) for key in ('match', 'pitch', 'gender')}
    assert links['mount', 'match'][0] == 'thread_designation_match'
    status, reason = links['mount', 'pitch']
    assert status == 'partial' and 'pitch' in reason and 'M4 x 0.7 (female)' in reason and 'M4 (male)' in reason
    status, reason = links['mount', 'gender']
    assert status == 'partial' and 'gender unknown' in reason and reason.count('8-32') == 2


def test_direct_interfaces_only_down_to_board():
    links = graph(mech('post', 'post', body=12.7),
                  mech('holder', 'post-holder', post_diameter_mm=12.7, base_thread='M6', base_thread_gender='female'),
                  mech('wrong-bore', 'post-holder', body=12.7, post_diameter_mm=12),
                  mech('base', 'base', post_holder_stud='M6', post_holder_stud_gender='male',
                       breadboard_stud='1/4-20', breadboard_stud_gender='male'),
                  mech('plate', 'base-plate', top_thread='M6', thread='1/4-20'),
                  mech('board', 'optical-breadboard', hole_thread='1/4-20', hole_thread_gender='female'))
    assert {pair: s for pair, (s, _) in links.items()} == {
        ('post', 'holder'): 'diameter_match', ('holder', 'base'): 'partial',
        ('base', 'board'): 'thread_designation_match'}
    assert links['post', 'holder'][1].count('12.7 mm') == 2
    assert 'pitch' in links['holder', 'base'][1]
    assert links['base', 'board'][1].count('1/4-20') == 2

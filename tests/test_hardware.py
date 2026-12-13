import json

from optoparts import store
from optoparts.hardware import HardwareIndex


def mech(pid, subtype, **attrs):
    return {'id': pid, 'category': 'optomechanics', 'component': {'subtype': subtype, 'attributes': attrs}}


def build(*parts):
    index = HardwareIndex()
    for part in parts:
        index.add(store.get(part) if isinstance(part, str) else part)
    return index.build()


def test_streamed_records_only_and_no_implicit_pitch(monkeypatch):
    def no_catalog():
        raise AssertionError('must not look up unindexed parts')

    monkeypatch.setattr(store, 'load_all', no_catalog)
    holder = mech('holder', 'lens-mount', post_thread='M4 x 0.7', post_thread_gender='female')
    stud = mech('stud', 'thread-adapter', thread_a='M6', thread_b='M4',
                thread_a_gender='male', thread_b_gender='male')
    screw = mech('screw', 'mounting-screw', screw_thread='M4 x 0.7', screw_thread_gender='male')
    assert build(holder) == {}
    rows = build(holder, stud, screw)
    assert rows == build(screw, stud, holder) == json.loads(json.dumps(rows, allow_nan=False))
    assert set(rows) == {'holder'}
    a, b = rows['holder']
    assert set(a) == set(b) == {'id', 'kind', 'evidence', 'status'}
    assert (a['id'], a['kind'], a['status']) == ('screw', 'screw', 'designation_match')
    assert (b['id'], b['kind'], b['status']) == ('stud', 'stud', 'partial')
    for term in ('female post thread M4 x 0.7', 'male stud B M4', 'other end', 'pitch', 'length', 'supply'):
        assert term in b['evidence']


def test_no_guessing_gender_pitch_interface_or_unoccupied_top():
    screw = mech('screw', 'mounting-screw', screw_thread='M4', screw_thread_gender='male')
    assert not build(screw,
                     mech('missing', 'post', top_thread='M4'),
                     mech('male', 'post', top_thread='M4', top_thread_gender='male'),
                     mech('occupied', 'post', top_thread='M4', top_thread_gender='female', stud='M4'),
                     mech('generic', 'base', thread='M4', thread_gender='female', mounting_hole='M4'),
                     mech('bad', 'post', bottom_thread='M4 & unknown', bottom_thread_gender='female'),
                     mech('slash', 'base', base_thread='M4 / M6', base_thread_gender='female'),
                     mech('other', 'base', base_thread='M6', base_thread_gender='female'))
    hole = mech('holder', 'lens-mount', post_thread='M4 x 0.7 & 8-32', post_thread_gender='female')
    assert not build(hole,
                     mech('wrong', 'mounting-screw', screw_thread='M4 x 0.5', screw_thread_gender='male'),
                     mech('missing', 'mounting-screw', screw_thread='M4'),
                     mech('coupler', 'thread-adapter', thread_a='M4', thread_b='8-32',
                          thread_a_gender='male', thread_b_gender='female'))
    assert build(hole, screw)['holder'][0]['status'] == 'partial'


def test_real_studs_show_all_alternative_ends_once():
    rows = build('edmund:15-849', 'edmund:15-839', 'edmund:72-761', 'standa:3AH6-4',
                 'standa:3AH8-32-1/4-20', 'standa:3AH4-4')
    assert set(rows) == {'edmund:15-839', 'edmund:15-849'}  # no unordered preinstalled stud
    inch, = rows['edmund:15-849']
    assert inch['status'] == 'designation_match'
    assert 'top thread 8-32' in inch['evidence'] and 'bottom thread 1/4-20' in inch['evidence']
    assert 'One end only' in inch['evidence']
    straight, stepped = rows['edmund:15-839']
    assert 'top thread' in straight['evidence'] and 'bottom' not in straight['evidence']
    assert stepped['status'] == 'partial' and 'pitch' in stepped['evidence']
    assert 'top thread' in stepped['evidence'] and 'bottom thread' in stepped['evidence']


def test_real_screw_options_are_not_tapped_holes_or_length_recommendations():
    rows = build('standa:3RBP-39', 'standa:3TC5', 'standa:3BP120', 'standa:3EXP59-01',
                 'standa:3BP4-01', 'standa:3STSM6-16SS', 'standa:3STSM6-6SS', 'standa:3AH6-6',
                 'standa:3STSM6-10SS')  # no thread evidence for the 10 mm SKU
    assert 'standa:3BP4-01' not in rows  # slot width alone
    clearance, = rows['standa:3RBP-39']  # short screw cannot span full plate
    assert clearance['id'] == 'standa:3STSM6-16SS' and 'clearance screw option' in clearance['evidence']
    assert {v['kind'] for v in rows['standa:3TC5']} == {'screw'}
    assert all(v['status'] == 'partial' and 'length' in v['evidence'] for vs in rows.values() for v in vs)
    stud, long, short = rows['standa:3BP120']
    assert 'table slot' not in stud['evidence'] and 'table slot' not in short['evidence']
    assert 'top thread' in long['evidence'] and 'table slot' in long['evidence']
    fixing, = rows['standa:3EXP59-01']
    assert 'post attachment' in fixing['evidence'] and 'clamp fixing' in fixing['evidence']


def test_real_base_board_and_bottom_holes_are_distinct():
    board = 'standa:1B-ALE-10-20-015-BL'
    rows = build(board, 'edmund:58-970', 'standa:3MP4-20', 'standa:3STSM6-16SS', 'standa:3AH4-4')
    for pid, name in [(board, 'hole thread'), ('edmund:58-970', 'base thread'),
                      ('standa:3MP4-20', 'bottom thread')]:
        screw, = rows[pid]
        assert screw['kind'] == 'screw' and screw['status'] == 'partial'
        assert f'female {name} M6' in screw['evidence']


def test_ring_uses_thread_not_optic_diameter():
    # Both mounts take 25 mm optics, but have different retaining threads.
    assert not build('optosigma:RR-25-5', 'optosigma:LHF-25')
    row, = build('optosigma:RR-25-5', 'optosigma:LHF-25S')['optosigma:LHF-25S']
    assert row['kind'] == 'retaining ring' and row['status'] == 'partial'
    assert 'M25.85 x 0.75' in row['evidence'] and 'Pack of 5' in row['evidence']

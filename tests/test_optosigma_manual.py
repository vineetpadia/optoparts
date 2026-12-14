import json

from scripts import import_optosigma_manual as manual


def test_manual_tables(tmp_path):
    pdf = tmp_path / 'optosigma' / 'Manual-Stages.pdf'
    pdf.parent.mkdir()
    pdf.touch()
    pdf.with_suffix('.pdf.url').write_text('https://example.org/manual.pdf')
    parts = list(manual.records(pdf))
    assert len(parts) == len({manual.key(p.part_number) for p in parts}) == 820
    by_code = {p.part_number: p for p in parts}
    for part in parts:
        assert part.offer is None
        assert part.sources[0].url.endswith(f"#page={part.checks['pdf_page']}")
    assert 'TAM-652C25UU' not in by_code
    assert 'TSD-40801SRUU' not in by_code
    assert 'TSD-401SFP' not in by_code
    assert by_code['TAS-20601R'].component.width_mm == 18
    assert by_code['TAM-801S'].component.attributes['travel_x_max_mm'] == 7.5
    assert by_code['TASB-655UU'].component.attributes['travel_z_min_mm'] == 0
    assert by_code['TSD-405SRUU'].component.attributes['travel_z_min_mm'] == -3
    assert by_code['GOHT-40B20BRUU'].component.attributes['beta_plus_minus_deg'] == 20
    assert by_code['KSPA-806MH'].component.diameter_mm == 57


def test_manual_existing(tmp_path, monkeypatch):
    monkeypatch.setattr(manual.store, 'PARTS_DIR', tmp_path)
    folder = tmp_path / 'optosigma'
    folder.mkdir()
    (folder / 'other.json').write_text(json.dumps({'id': 'optosigma:other', 'part_number': 'other',
                                                'aliases': ['tsd_401s']}))
    from types import SimpleNamespace
    candidate = SimpleNamespace(vendor='optosigma', part_number='TSD-401S', id='optosigma:TSD-401S')
    assert not list(manual.available([candidate]))
    (folder / 'TSD-401S.json').write_text(json.dumps(vars(candidate)))
    assert list(manual.available([candidate])) == [candidate]

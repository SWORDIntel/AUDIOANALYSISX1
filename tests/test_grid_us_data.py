"""US catalogue coverage and conservative topology invariants (no network)."""

import json
from importlib.resources import files

import pytest


def us_data():
    return json.loads(files('audioanalysisx1').joinpath(
        'data', 'grid_sources', 'us.json').read_text(encoding='utf-8'))


def test_all_states_and_dc_have_candidates():
    data = us_data()
    expected = set(('AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA '
                    'ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR '
                    'PA RI SC SD TN TX UT VT VA WA WV WI WY').split())
    states = data['us_states']
    regions = {region['id'] for region in data['regions']}
    assert data['schema_version'] == 1
    assert data['country_code'] == 'US'
    assert len(states) == len(expected) == 51
    assert {state['code'] for state in states} == expected
    assert len({state['name'] for state in states}) == 51
    for state in states:
        assert set(state['candidate_region_ids']) <= regions
        assert state['candidate_region_ids']
        assert state['notes'] and state['source_urls']


@pytest.mark.parametrize('code', ['MT', 'NE', 'SD', 'NM'])
def test_boundary_states_do_not_force_single_interconnection(code):
    state = next(row for row in us_data()['us_states'] if row['code'] == code)
    assert state['ambiguous'] is True
    assert set(state['candidate_region_ids']) == {'us-eastern', 'us-western'}


def test_texas_is_not_synonymous_with_ercot():
    state = next(row for row in us_data()['us_states'] if row['code'] == 'TX')
    assert state['ambiguous'] is True
    assert set(state['candidate_region_ids']) == {
        'us-eastern', 'us-western', 'us-texas'}
    assert 'El Paso' in state['notes']


@pytest.mark.parametrize('code,region_id', [('AK', 'us-alaska'), ('HI', 'us-hawaii')])
def test_area_umbrellas_are_ambiguous_even_with_one_candidate(code, region_id):
    data = us_data()
    state = next(row for row in data['us_states'] if row['code'] == code)
    region = next(row for row in data['regions'] if row['id'] == region_id)
    assert state['ambiguous'] is True
    assert state['candidate_region_ids'] == [region_id]
    assert region['area_only'] is True
    assert region['status'] == 'no_verified_public_historical'
    assert 'Area only' in region['synchronous_scope']


def test_observed_millihertz_samples_require_explicit_normalization():
    regions = us_data()['regions']
    samples = [source for region in regions for source in region['sources']
               if source['verification'] == 'sample_verified']
    assert {source['id'] for source in samples} == {
        'us-pgf-florida-2023', 'us-pgf-utah-2019',
        'us-pgf-texas-2019-01', 'us-pgf-texas-2019-02'}
    for source in samples:
        assert source['access'] == 'public'
        assert source['kind'] == 'research_frequency'
        assert source['cadence_seconds'] == 1
        assert source['normalization_required'] is True
        assert source['csv']['frequency_unit'] == 'mHz_deviation'
        assert source['csv']['delimiter'] == ';'
        assert source['csv']['timezone'] == 'UTC'
        assert source['csv']['valid_quality_values'] == ['0']
    for region in regions:
        assert region['nominal_hz'] == 60
        if region['status'] == 'verified_public_historical':
            assert any(source['verification'] == 'sample_verified'
                       and source['kind'] == 'research_frequency'
                       and source['access'] == 'public'
                       for source in region['sources'])


@pytest.mark.parametrize('source_id,time,values', [
    ('us-pgf-florida-2023', '2023-06-18 02:31:',
     [('20', '24.016478000000063'), ('21', '24.53546499999959')]),
    ('us-pgf-utah-2019', '2019-05-19 02:54:',
     [('06', '3.26219'), ('07', '1.66473')]),
    ('us-pgf-texas-2019-01', '2019-05-15 04:35:',
     [('36', '3.83139'), ('37', '2.67846')]),
    ('us-pgf-texas-2019-02', '2019-05-20 07:21:',
     [('15', '-0.920728'), ('16', '-0.466017')]),
])
def test_observed_public_samples_load_using_packaged_schema(tmp_path, source_id, time, values):
    from audioanalysisx1.grid_reference import GridReference

    # Exact first two records observed in bounded public OSF HTTP206 responses.
    region, source = next((region, source) for region in us_data()['regions']
                          for source in region['sources'] if source['id'] == source_id)
    schema = source['csv']
    path = tmp_path / 'observed_sample.csv'
    header = ';'.join([schema['timestamp_column'], schema['frequency_column'],
                       schema['quality_column']])
    path.write_text(header + '\n' + ''.join(
        f'{time}{second};{value};0\n' for second, value in values), encoding='utf-8')
    reference = GridReference.from_csv(
        path, region=region['id'], source_url=source['url'], nominal_hz=60, **schema)
    assert reference._frequencies.tolist() == pytest.approx([
        60 + float(value) / 1000 for _, value in values])
    assert reference._timestamps[1] - reference._timestamps[0] == 1

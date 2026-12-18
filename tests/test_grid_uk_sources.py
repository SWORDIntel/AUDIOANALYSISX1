"""Offline checks for the UK source fragment and verified timestamp limitations."""

from importlib.resources import files
import json

import pytest

from audioanalysisx1.grid_reference import GridReference


def _regions():
    document = json.loads(files('audioanalysisx1').joinpath(
        'data', 'grid_sources', 'uk.json').read_text(encoding='utf-8'))
    assert document['schema_version'] == 1
    assert document['country_code'] == 'UK'
    return {region['id']: region for region in document['regions']}


def test_uk_preserves_distinct_synchronous_grids_and_evidence_levels():
    regions = _regions()
    assert set(regions) == {'uk-gb', 'uk-ni'}
    assert {region['nominal_hz'] for region in regions.values()} == {50}
    assert regions['uk-gb']['status'] == 'verified_public_historical'
    assert regions['uk-ni']['status'] == 'no_verified_public_historical'
    ni_source = regions['uk-ni']['sources'][0]
    assert ni_source['kind'] == 'live_frequency'
    assert ni_source['verification'] == 'metadata_verified'
    assert ni_source['cadence_seconds'] == 5
    assert 'csv' not in ni_source


def test_neso_verified_columns_do_not_invent_a_timezone(tmp_path):
    source = _regions()['uk-gb']['sources'][0]
    schema = source['csv']
    assert schema == {'timestamp_column': 'dtm', 'frequency_column': 'f',
                      'timezone': None, 'frequency_unit': 'Hz',
                      'timestamp_format': '%d/%m/%Y %H:%M:%S'}
    path = tmp_path / 'raw-neso.csv'
    path.write_text('dtm,f\n31/01/2014 23:59:58,50.006\n'
                    '31/01/2014 23:59:59,50.009\n', encoding='utf-8')
    options = {key: schema[key] for key in ('timestamp_column', 'frequency_column', 'timezone', 'timestamp_format')}
    with pytest.raises(ValueError, match='explicit timezone'):
        GridReference.from_csv(path, region='uk-gb', source_url=source['url'], **options)
    reference = GridReference.from_csv(path, region='uk-gb', source_url=source['url'],
                                       **dict(options, timezone='UTC'))
    assert reference.provenance['region'] == 'uk-gb'
    assert reference.nominal_hz == 50

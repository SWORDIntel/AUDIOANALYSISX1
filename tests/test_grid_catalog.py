"""Regional source discovery is deterministic, offline and not geolocation."""

import ast
from importlib.resources import files
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from audioanalysisx1 import grid_catalog as catalog
from audioanalysisx1.cli import live


_STATE_CODES = set('AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC'.split())


def test_country_catalogue_and_complete_state_mapping():
    regions, states = catalog._load_catalog()
    assert {region['country_code'] for region in regions.values()} == {'UK', 'US', 'IL'}
    assert set(states) == _STATE_CODES
    assert {'uk-gb', 'uk-ni', 'us-eastern', 'us-western', 'us-texas', 'us-alaska', 'us-hawaii', 'il-national'} <= set(regions)
    assert regions['uk-gb']['nominal_hz'] == regions['uk-ni']['nominal_hz'] == regions['il-national']['nominal_hz'] == 50
    assert all(region['nominal_hz'] == 60 for region in regions.values() if region['country_code'] == 'US')
    assert states['AK']['ambiguous'] and states['HI']['ambiguous']
    assert {'us-eastern', 'us-western', 'us-texas'} <= set(states['TX']['candidate_region_ids'])
    for record in states.values():
        assert record['source_urls'] and record['notes']
    json.dumps(catalog.list_grid_regions(), allow_nan=False)


@pytest.mark.parametrize('alias,country', [('UK', 'UK'), ('GB', 'UK'), ('United Kingdom', 'UK'),
                                          ('US', 'US'), ('USA', 'US'), ('United States', 'US'),
                                          ('IL', 'IL'), ('Israel', 'IL')])
def test_country_aliases(alias, country):
    result = catalog.list_grid_regions(alias)
    assert result['regions']
    assert {region['country_code'] for region in result['regions']} == {country}
    assert result['state_selection'] is None


def test_state_full_name_and_abbreviation_are_equivalent():
    abbreviated = catalog.list_grid_regions(state='ny')
    full = catalog.list_grid_regions('US', state='New York')
    assert abbreviated == full
    selected = catalog.select_grid_region(state='New York')
    assert selected['id'] == 'us-eastern'
    assert selected['nominal_hz'] == 60
    assert selected['state_selection']['code'] == 'NY'
    assert selected['selection_basis'] == 'operator_supplied_not_inferred_from_audio'


def test_ambiguity_and_country_conflicts_are_not_guessed():
    assert catalog.select_grid_region() is None
    with pytest.raises(ValueError, match='--grid-region'):
        catalog.select_grid_region(country='UK')
    with pytest.raises(ValueError, match='--grid-region'):
        catalog.select_grid_region(state='TX')
    texas = catalog.select_grid_region('us-texas', country='US', state='Texas')
    assert texas['state_selection']['ambiguous']
    with pytest.raises(ValueError, match='conflicting'):
        catalog.select_grid_region('uk-gb', state='NY')
    with pytest.raises(ValueError, match='conflicts'):
        catalog.list_grid_regions('IL', state='NY')
    with pytest.raises(ValueError, match='Unknown US state'):
        catalog.list_grid_regions(state='ZZ')
    with pytest.raises(ValueError, match='Country'):
        catalog.list_grid_regions('Canada')


def test_israel_is_distinct_from_uk_despite_nominal_frequency():
    israel = catalog.select_grid_region(country='Israel')
    assert israel['id'] == 'il-national'
    assert israel['nominal_hz'] == 50
    assert israel['limitations']
    assert israel['id'] not in {region['id'] for region in catalog.list_grid_regions('UK')['regions']}


def test_source_kind_must_be_frequency_not_generation_or_topology():
    region = {'id': 'test', 'sources': [{'id': 'load', 'kind': 'generation_or_load'}]}
    with pytest.raises(ValueError, match='not a measured frequency'):
        catalog.reference_source(region, 'load')
    with pytest.raises(ValueError, match='Unknown source'):
        catalog.reference_source(region, 'absent')
    with pytest.raises(ValueError, match='selected grid'):
        catalog.reference_source(None, 'any')
    metadata_only = {'id': 'test', 'sources': [{'id': 'paper', 'kind': 'research_frequency', 'verification': 'metadata_verified'}]}
    with pytest.raises(ValueError, match='No frequency sample'):
        catalog.reference_source(metadata_only, 'paper')


def test_cli_discovery_never_enumerates_or_starts_audio(monkeypatch, capsys):
    enumerate_audio, capture = Mock(), Mock()
    monkeypatch.setattr(live, 'list_monitor_sources', enumerate_audio)
    monkeypatch.setattr(live, 'PulseMonitorCapture', capture)
    assert live.main(['--list-grid-regions', '--country', 'US', '--us-state', 'TX']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['state_selection']['code'] == 'TX'
    assert {region['id'] for region in result['regions']} >= {'us-texas', 'us-eastern', 'us-western'}
    enumerate_audio.assert_not_called()
    capture.assert_not_called()
    assert live.main(['--list-grid-regions', '--country', 'IL', '--us-state', 'NY']) == 1


def test_manual_reference_configuration_keeps_legacy_defaults():
    args = live.build_parser().parse_args(['--reference', 'ref.csv', '--region', 'Custom', '--source-url', 'https://example.org/data'])
    selection, options = live._reference_config(args)
    assert selection is None
    assert options == {'region': 'Custom', 'source_url': 'https://example.org/data', 'nominal_hz': 50,
                       'timestamp_column': 'timestamp', 'frequency_column': 'frequency_hz', 'timezone': None}


def test_catalogue_source_config_and_explicit_csv_overrides():
    gb = catalog.select_grid_region('uk-gb')
    source = next(item for item in gb['sources'] if item.get('csv') is not None)
    args = live.build_parser().parse_args(['--grid-region', 'uk-gb', '--reference', 'ref.csv',
                                          '--reference-source', source['id'], '--timezone', 'UTC'])
    selection, options = live._reference_config(args)
    assert selection['id'] == 'uk-gb'
    assert options['source_url'] == source['url']
    assert options['nominal_hz'] == 50
    assert options['timestamp_column'] == source['csv']['timestamp_column']
    assert options['frequency_column'] == source['csv']['frequency_column']
    assert options['timezone'] == 'UTC'
    args.timestamp_column = 'my_time'
    args.frequency_column = 'my_hz'
    _, options = live._reference_config(args)
    assert options['timestamp_column'] == 'my_time' and options['frequency_column'] == 'my_hz'


@pytest.mark.parametrize('extra', [
    ['--grid-region', 'us-texas', '--nominal-hz', '50'],
    ['--country', 'UK'], ['--us-state', 'TX'],
    ['--grid-region', 'uk-gb', '--region', 'Israel'],
    ['--grid-region', 'uk-gb', '--reference-source', 'anything'],
])
def test_invalid_selection_fails_before_capture(monkeypatch, extra):
    capture = Mock()
    monkeypatch.setattr(live, 'PulseMonitorCapture', capture)
    with pytest.raises(SystemExit) as exc:
        live.main(['--source', 'test.monitor', *extra])
    assert exc.value.code == 2
    capture.assert_not_called()


def test_state_reference_uses_60hz_and_records_selection(monkeypatch, tmp_path):
    reference_path = tmp_path / 'us.csv'
    reference_path.write_text('timestamp,frequency_hz\n0,60.01\n1,60.02\n')
    analyzer = Mock(return_value=SimpleNamespace(discontinuities=0))
    monkeypatch.setattr(live, 'RollingCallAnalyzer', analyzer)
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'test.monitor'}])
    monkeypatch.setattr(live, 'PulseMonitorCapture', Mock(side_effect=KeyboardInterrupt))
    output = tmp_path / 'run'
    code = live.main(['--source', 'test.monitor', '--us-state', 'NY', '--reference', str(reference_path),
                      '--source-url', 'https://example.org/us-test-data', '--output-dir', str(output)])
    assert code == 130
    reference = analyzer.call_args.kwargs['reference']
    assert reference.nominal_hz == 60
    assert reference.provenance['grid_region_id'] == 'us-eastern'
    assert reference.provenance['state_selection']['code'] == 'NY'
    session = json.loads((output / 'results.jsonl').read_text().splitlines()[0])
    assert session['grid_selection']['selection_basis'] == 'operator_supplied_not_inferred_from_audio'
    assert session['reference']['country_code'] == 'US'


@pytest.mark.parametrize('mutation', ['duplicate', 'nominal', 'false_verified', 'bad_source', 'bad_csv', 'unknown_state_grid'])
def test_invalid_packaged_metadata_is_rejected(monkeypatch, tmp_path, mutation):
    folder = tmp_path / 'data/grid_sources'
    folder.mkdir(parents=True)
    documents = {}
    for name in ('uk.json', 'us.json', 'israel.json'):
        documents[name] = json.loads(files('audioanalysisx1').joinpath('data', 'grid_sources', name).read_text())
    region = documents['uk.json']['regions'][0]
    if mutation == 'duplicate':
        documents['uk.json']['regions'].append(region.copy())
    elif mutation == 'nominal':
        region['nominal_hz'] = 60
    elif mutation == 'false_verified':
        region['status'] = 'verified_public_historical'
        region['sources'] = []
    elif mutation == 'bad_source':
        region['sources'][0]['url'] = 'not-a-url'
    elif mutation == 'bad_csv':
        region['sources'][0]['csv'] = {'timestamp_column': 't', 'frequency_column': 't', 'frequency_unit': 'Hz'}
    else:
        documents['us.json']['us_states'][0]['candidate_region_ids'] = ['uk-gb']
    for name, document in documents.items():
        (folder / name).write_text(json.dumps(document))
    monkeypatch.setattr(catalog, 'files', lambda package: tmp_path)
    with pytest.raises(ValueError):
        catalog.list_grid_regions()


def test_us_preset_options_reach_normalizer_and_quality_mask(tmp_path):
    from audioanalysisx1.grid_reference import GridReference
    path = tmp_path / 'raw-us.csv'
    args = live.build_parser().parse_args([
        '--grid-region', 'us-texas', '--reference', str(path),
        '--reference-source', 'us-pgf-texas-2019-01',
    ])
    selection, options = live._reference_config(args)
    assert options['frequency_unit'] == 'mHz_deviation'
    assert options['delimiter'] == ';' and options['timezone'] == 'UTC'
    assert options['valid_quality_values'] == ['0']
    path.write_text(';'.join([options['timestamp_column'], options['frequency_column'], options['quality_column']])
                    + '\n2019-05-15 00:00:00;10;0\n2019-05-15 00:00:01;20;0\n'
                    + '2019-05-15 00:00:02;nan;2\n2019-05-15 00:00:03;40;0\n')
    reference = GridReference.from_csv(path, **options)
    assert selection['id'] == 'us-texas'
    assert reference._frequencies[0] == pytest.approx(60.01)
    assert reference.provenance['rejected_quality_rows'] == 1
    query_time = float(reference._timestamps[1]) + 0.5
    assert reference.correlate([query_time], [60.025])['status'] == 'reference_gaps'


def test_package_metadata_includes_catalogue_files():
    tree = ast.parse(Path('setup.py').read_text())
    setup_call = next(node for node in ast.walk(tree) if isinstance(node, ast.Call)
                      and isinstance(node.func, ast.Name) and node.func.id == 'setup')
    package_data = next(ast.literal_eval(keyword.value) for keyword in setup_call.keywords if keyword.arg == 'package_data')
    assert 'data/grid_sources/*.json' in package_data['audioanalysisx1']

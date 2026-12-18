"""Opt-in collection, operator JSON and audio CLI integration without remote I/O."""

from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import Mock
import time

import pytest

from audioanalysisx1 import grid_feed as engine
from audioanalysisx1.cli import grid_feed as cli
from audioanalysisx1.cli import live
from audioanalysisx1.grid_catalog import select_grid_region
from audioanalysisx1.grid_feed_json import operator_grid_feed
from audioanalysisx1.grid_feed_registry import list_grid_feeds, select_grid_feed


def operator(region='il-national', url='https://example.test/feed'):
    return operator_grid_feed(select_grid_region(region), url)


def body(samples, **fields):
    return json.dumps({'samples': samples, **fields}).encode()


def test_operator_json_explicit_utc_units_and_quality():
    spec = operator()
    data = spec.decode(body([
        {'timestamp': '2026-12-17T10:00:00Z', 'frequency_hz': 50.01},
        {'timestamp': '2026-12-17T10:00:01+00:00', 'valid': False},
    ], region_id='il-national', nominal_hz=50, frequency_unit='Hz'))
    assert data == [(datetime(2026, 12, 17, 10, tzinfo=timezone.utc).timestamp(), 50.01),
                    (datetime(2026, 12, 17, 10, 0, 1, tzinfo=timezone.utc).timestamp(), None)]
    assert 'not independently verified' in spec.timestamp_basis
    assert spec.poll_seconds == 5 and spec.max_age_seconds == 30


@pytest.mark.parametrize('document', [
    [], {}, {'samples': {}}, {'samples': [1]},
    {'samples': [{'frequency_hz': 50}]},
    {'samples': [{'timestamp': True, 'frequency_hz': 50}]},
    {'samples': [{'timestamp': '2026-12-17T10:00:00', 'frequency_hz': 50}]},
    {'samples': [{'timestamp': 1, 'frequency_hz': '50'}]},
    {'samples': [{'timestamp': 1, 'frequency_hz': float('nan')}]},
    {'samples': [{'timestamp': 1, 'frequency_hz': 50, 'valid': 0}]},
    {'samples': [], 'region_id': 'uk-gb'}, {'samples': [], 'nominal_hz': 60},
    {'samples': [], 'frequency_unit': 'mHz'},
])
def test_operator_invalid_schema_does_not_guess(document):
    with pytest.raises(ValueError):
        operator().decode(json.dumps(document).encode())


@pytest.mark.parametrize('url', ['http://example.test/feed', 'https://name:password@example.test/feed',
                                  'https://example.test/feed#fragment', '', '/feed', None])
def test_operator_url_validation(url):
    with pytest.raises(ValueError):
        operator(url=url)
    with pytest.raises(ValueError, match='selection'):
        operator_grid_feed(None, 'https://example.test/feed')


def test_operator_batch_size_and_future_measurement_validation():
    spec = operator()
    with pytest.raises(ValueError, match='1MiB'):
        spec.decode(b' ' * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match='10000'):
        spec.decode(body([{}] * 10001))
    reference = engine.LiveGridReference(spec, clock=lambda: 1000)
    with pytest.raises(ValueError, match='future'):
        reference.add_samples(spec.decode(body([{'timestamp': 1006, 'frequency_hz': 50}])))
    assert reference.status()['valid_points'] == 0


def test_offline_discovery_and_region_conflicts(monkeypatch):
    fetch = Mock(side_effect=AssertionError('discovery fetched'))
    monkeypatch.setattr(engine, 'fetch_feed', fetch)
    result = list_grid_feeds('US', state='TX')
    assert {region['id'] for region in result['regions']} == {'us-eastern', 'us-western', 'us-texas'}
    assert all(not region['feeds'] and region['availability'] == 'no_verified_current_feed' for region in result['regions'])
    assert list_grid_feeds('IL')['regions'][0]['availability'] == 'no_verified_current_feed'
    gb = list_grid_feeds('UK', region_id='uk-gb')['regions'][0]
    assert gb['feeds'][0]['id'] == 'elexon-gb-frequency'
    assert gb['availability'] == 'preset_available_not_polled'
    fetch.assert_not_called()
    with pytest.raises(ValueError, match='conflicts'):
        select_grid_feed(select_grid_region('il-national'), 'elexon-gb-frequency')
    with pytest.raises(ValueError, match='Unknown'):
        select_grid_feed(select_grid_region('us-eastern'), 'fake-us-feed')


def test_cli_discovery_never_opens_audio(monkeypatch, capsys):
    audio, network = Mock(), Mock()
    monkeypatch.setattr(live, 'list_monitor_sources', audio)
    monkeypatch.setattr(engine, 'fetch_feed', network)
    assert live.main(['--list-grid-feeds', '--country', 'UK']) == 0
    assert json.loads(capsys.readouterr().out)['regions']
    assert cli.main(['--list', '--country', 'Israel']) == 0
    audio.assert_not_called()
    network.assert_not_called()


@pytest.mark.parametrize('extra', [
    ['--grid-feed', 'elexon-gb-frequency'],
    ['--grid-region', 'uk-gb', '--grid-feed', 'elexon-gb-frequency', '--reference', 'x.csv'],
    ['--grid-region', 'uk-gb', '--grid-feed', 'elexon-gb-frequency', '--reference-offset-seconds', '1'],
    ['--grid-region', 'uk-gb', '--grid-feed', 'elexon-gb-frequency', '--timezone', 'UTC'],
    ['--grid-region', 'uk-gb', '--grid-feed', 'elexon-gb-frequency', '--frequency-unit', 'Hz'],
])
def test_audio_feed_configuration_fails_before_capture(monkeypatch, extra):
    capture = Mock()
    monkeypatch.setattr(live, 'PulseMonitorCapture', capture)
    with pytest.raises(SystemExit) as exc:
        live.main(['--source', 'test.monitor', *extra])
    assert exc.value.code == 2
    capture.assert_not_called()


def test_manual_snapshot_quality_options():
    args = live.build_parser().parse_args(['--reference', 'reference.csv', '--region', 'Test',
                                          '--source-url', 'https://example.test/', '--quality-column', 'quality'])
    _, options = live._reference_config(args)
    assert options['quality_column'] == 'quality'
    assert 'valid_quality_values' not in options  # Importer defaults to 0.
    args.valid_quality_value = ['0']
    assert live._reference_config(args)[1]['valid_quality_values'] == ['0']


@pytest.mark.parametrize('case,expected', [('ready', 0), ('stale', 1), ('empty', 1), ('error', 1)])
def test_standalone_once_archives_without_audio(monkeypatch, tmp_path, case, expected):
    real = engine.GridFeedCollector
    now = time.time()
    samples = [] if case == 'empty' else [
        {'timestamp': now - (100 if case == 'stale' else 2), 'frequency_hz': 50},
        {'timestamp': now - (99 if case == 'stale' else 1), 'frequency_hz': 50.01},
    ]
    def fetch(url, **kwargs):
        if case == 'error':
            raise TimeoutError('fixture timeout')
        return {'body': body(samples), 'url': url, 'http_status': 200}
    monkeypatch.setattr(cli, 'GridFeedCollector', lambda reference, path: real(reference, path, fetch=fetch))
    args = ['--grid-region', 'il-national', '--url', 'https://example.test/feed', '--once', '--output-dir', str(tmp_path)]
    assert cli.main(args) == expected
    assert (tmp_path / 'feed-events.jsonl').exists()
    assert (tmp_path / 'reference.csv').exists()
    assert cli.main(args) == 1  # Never overwrite an archive.


@pytest.mark.parametrize('stopped,status', [(True, 'reference_unavailable'), (False, 'feed_shutdown_timeout')])
def test_audio_normal_completion_signals_unusable_feed(monkeypatch, tmp_path, stopped, status):
    class Collector:
        def __init__(self, reference, output_dir):
            self.reference = reference
        def start(self):
            self.reference.mark_error('fixture archive failure', error_code='archive_error', fatal=True)
        def stop(self):
            return stopped
    class Capture:
        dropped_frames = 0
        def __init__(self, *args):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self, timeout):
            raise AssertionError('duration already elapsed')
        def check_status(self):
            pass
    monkeypatch.setattr(engine, 'GridFeedCollector', Collector)
    monkeypatch.setattr(live, 'PulseMonitorCapture', Capture)
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'test.monitor'}])
    monkeypatch.setattr(live, 'RollingCallAnalyzer', lambda **kwargs: SimpleNamespace(discontinuities=0))
    ticks = iter([0, 1])
    monkeypatch.setattr(live.time, 'monotonic', lambda: next(ticks))
    args = ['--source', 'test.monitor', '--grid-region', 'il-national', '--duration', '0.1',
            '--grid-feed-url', 'https://example.test/feed', '--output-dir', str(tmp_path)]
    assert live.main(args) == 1
    event = json.loads((tmp_path / 'results.jsonl').read_text().splitlines()[-1])
    assert event['status'] == status
    assert event['grid_feed']['fatal']
    assert event['feed_shutdown_complete'] == stopped


def test_audio_feed_lifecycle_stops_capture_before_collector(monkeypatch, tmp_path):
    order = []
    class Collector:
        def __init__(self, reference, output_dir):
            self.reference = reference
        def start(self):
            order.append('feed_start')
        def stop(self):
            order.append('feed_stop')
            return True
    class Capture:
        dropped_frames = 0
        def __init__(self, *args):
            pass
        def __enter__(self):
            order.append('capture_start')
            return self
        def __exit__(self, *args):
            order.append('capture_stop')
        def read(self, timeout):
            raise KeyboardInterrupt
    monkeypatch.setattr(engine, 'GridFeedCollector', Collector)
    monkeypatch.setattr(live, 'PulseMonitorCapture', Capture)
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'test.monitor'}])
    monkeypatch.setattr(live, 'RollingCallAnalyzer', lambda **kwargs: SimpleNamespace(discontinuities=0))
    args = ['--source', 'test.monitor', '--grid-region', 'il-national',
            '--grid-feed-url', 'https://example.test/feed', '--output-dir', str(tmp_path)]
    assert live.main(args) == 130
    assert order == ['capture_start', 'feed_start', 'capture_stop', 'feed_stop']
    events = [json.loads(line) for line in (tmp_path / 'results.jsonl').read_text().splitlines()]
    assert events[0]['current_feed_enabled']
    assert events[-1]['grid_feed']['status'] == 'warming_up'
    assert events[-1]['feed_shutdown_complete']

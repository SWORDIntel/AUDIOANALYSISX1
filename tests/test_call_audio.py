"""Per-playback discovery and lifecycle tests; never open a real audio device."""

import copy
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from audioanalysisx1 import call_audio
from audioanalysisx1.cli import live
from audioanalysisx1.live_capture import PulseMonitorCapture


def playback(index=7, application='Telegram Desktop', binary='telegram-desktop', **properties):
    return {'index': index, 'sink': 2, 'client': 11, 'corked': False, 'properties': {
        'application.name': application, 'application.process.binary': binary,
        'application.process.id': '1234', 'media.name': 'Synthetic call playback', **properties,
    }}


@pytest.fixture
def catalog(monkeypatch):
    data = {'sink-inputs': [playback()],
            'sinks': [{'index': 2, 'name': 'output', 'monitor_source': 'output.monitor'}],
            'sources': [{'index': 3, 'name': 'output.monitor'}]}
    monkeypatch.setattr(call_audio, '_pulse_catalog', lambda kind: copy.deepcopy(data[kind]))
    return data


@pytest.mark.parametrize('name,binary,app_id,expected', [
    ('Telegram Desktop', 'telegram-desktop', '', 'telegram'),
    ('Other', 'Telegram', '', 'telegram'),
    ('Other', '/usr/bin/telegram-desktop', '', 'telegram'),
    ('Other', 'unknown', 'org.telegram.desktop', 'telegram'),
    ('64Gram', 'Telegram', 'org.telegram.desktop', '64gram'),
    ('Other', '64gram-desktop', '', '64gram'),
    ('Other', 'unknown', 'io.github.tdesktop_x64.TDesktop', '64gram'),
    ('Browser Telegram tab', 'firefox', '', None),
    ('Not64Gram', 'nottelegram-desktop', '', None),
])
def test_exact_metadata_matching(catalog, name, binary, app_id, expected):
    catalog['sink-inputs'] = [playback(application=name, binary=binary, **{'application.id': app_id})]
    streams = call_audio.list_call_streams()
    assert ([stream['application'] for stream in streams] or [None]) == [expected]


def test_numeric_monitor_source_and_metadata(catalog):
    catalog['sinks'][0]['monitor_source'] = 3
    catalog['sink-inputs'][0]['client'] = '11'
    stream = call_audio.select_call_stream('telegram')
    assert stream['monitor_source'] == 'output.monitor'
    assert stream['sink_index'] == 2
    assert stream['client'] == 11
    assert stream['process_id'] == '1234'
    assert stream['media_name'] == 'Synthetic call playback'


def test_unconnected_playback_is_not_a_candidate(catalog):
    catalog['sink-inputs'][0]['sink'] = 2 ** 32 - 1
    assert call_audio.list_call_streams() == []
    with pytest.raises(ValueError, match='No active'):
        call_audio.select_call_stream('telegram')


def test_disappearing_sink_is_not_fallback(catalog):
    catalog['sinks'] = []
    assert call_audio.list_call_streams() == []
    with pytest.raises(ValueError, match='No active'):
        call_audio.select_call_stream('telegram')


@pytest.mark.parametrize('change', [
    lambda data: data['sink-inputs'][0].update(index=True),
    lambda data: data['sink-inputs'][0].update(index=-1),
    lambda data: data['sink-inputs'][0].update(sink=None),
    lambda data: data['sink-inputs'][0].update(client='client11'),
    lambda data: data['sink-inputs'][0].update(corked='false'),
    lambda data: data['sink-inputs'][0].update(properties=[]),
    lambda data: data['sink-inputs'][0]['properties'].update({'application.id': 4}),
    lambda data: data['sinks'][0].update(monitor_source=None),
    lambda data: data['sinks'][0].update(name=''),
    lambda data: data['sinks'][0].pop('index'),
])
def test_malformed_catalog_fails_explicitly(catalog, change):
    change(catalog)
    with pytest.raises(ValueError):
        call_audio.list_call_streams()


def test_ambiguous_and_corked_selection(catalog):
    catalog['sink-inputs'].append(playback(index=8))
    with pytest.raises(ValueError, match='Multiple'):
        call_audio.select_call_stream('telegram')
    assert call_audio.select_call_stream('telegram', 8)['index'] == 8
    with pytest.raises(ValueError, match='No active'):
        call_audio.select_call_stream('64gram', 8)
    catalog['sink-inputs'][1]['corked'] = True
    assert call_audio.select_call_stream('telegram')['index'] == 7
    with pytest.raises(ValueError, match='corked'):
        call_audio.select_call_stream('telegram', 8)
    with pytest.raises(ValueError, match='supports'):
        call_audio.select_call_stream('browser')


@pytest.mark.parametrize('index', [-1, True, 2 ** 32 - 1, 1.2, '7'])
def test_invalid_stream_indexes(catalog, tmp_path, index):
    with pytest.raises(ValueError, match='index'):
        call_audio.select_call_stream('telegram', index)
    with pytest.raises(ValueError, match='monitor_stream'):
        PulseMonitorCapture('output.monitor', tmp_path / 'capture.log', monitor_stream=index)


@pytest.fixture
def fake_backend(monkeypatch):
    popen = Mock()
    popen.return_value.poll.return_value = None
    monkeypatch.setattr('audioanalysisx1.live_capture.subprocess.Popen', popen)
    monkeypatch.setattr('audioanalysisx1.live_capture.list_monitor_sources', lambda: [{'name': 'output.monitor'}])
    monkeypatch.setattr('audioanalysisx1.live_capture.threading.Thread', Mock())
    return popen


def test_single_stream_command_and_cleanup(catalog, fake_backend, tmp_path):
    stream = call_audio.select_call_stream('telegram')
    with call_audio.CallPlaybackCapture(stream, tmp_path / 'capture.log'):
        command = fake_backend.call_args.args[0]
        assert '--monitor-stream=7' in command
        assert '--device=output.monitor' in command
        assert fake_backend.call_args.kwargs.get('shell', False) is False
    fake_backend.return_value.terminate.assert_called_once()
    fake_backend.return_value.wait.assert_called_once_with(timeout=2)


def test_revalidation_after_start_closes_child(catalog, fake_backend, tmp_path, monkeypatch):
    stream = call_audio.select_call_stream('telegram')
    monkeypatch.setattr(call_audio, 'list_call_streams', Mock(side_effect=[[stream], []]))
    with pytest.raises(RuntimeError, match='ended, moved or changed'):
        with call_audio.CallPlaybackCapture(stream, tmp_path / 'capture.log'):
            pytest.fail('Should not enter changed stream context')
    fake_backend.return_value.terminate.assert_called_once()


@pytest.mark.parametrize('field,value', [
    ('index', 9), ('application', '64gram'), ('process_id', '999'),
    ('client', 99), ('sink_index', 4), ('monitor_source', 'other.monitor'),
    ('application_id', 'other.app'), ('process_binary', 'other-app'),
])
def test_identity_change_stops_before_returning_audio(catalog, tmp_path, monkeypatch, field, value):
    stream = call_audio.select_call_stream('telegram')
    capture = call_audio.CallPlaybackCapture(stream, tmp_path / 'capture.log')
    current = dict(stream, **{field: value})
    monkeypatch.setattr(call_audio, 'list_call_streams', lambda: [current])
    read = Mock()
    monkeypatch.setattr(PulseMonitorCapture, 'read', read)
    with pytest.raises(RuntimeError, match='re-list/reselect'):
        capture.read()
    read.assert_not_called()


def test_guard_interval_and_missing_stream(catalog, tmp_path, monkeypatch):
    stream = call_audio.select_call_stream('telegram')
    capture = call_audio.CallPlaybackCapture(stream, tmp_path / 'capture.log')
    catalog_query = Mock(side_effect=[[dict(stream, media_name='Updated call label')], []])
    monkeypatch.setattr(call_audio, 'list_call_streams', catalog_query)
    times = iter([100, 100.1, 100.6])
    monkeypatch.setattr(call_audio.time, 'monotonic', lambda: next(times))
    monkeypatch.setattr(PulseMonitorCapture, 'read', Mock(return_value='pcm'))
    assert capture.read() == 'pcm'
    assert capture.read() == 'pcm'
    assert catalog_query.call_count == 1
    with pytest.raises(RuntimeError, match='changed'):
        capture.read()


@pytest.mark.parametrize('state', ['producer_error', 'finished', 'process_exit'])
def test_terminal_recorder_health_without_consuming_pcm(tmp_path, state):
    capture = PulseMonitorCapture('output.monitor', tmp_path / 'capture.log')
    capture._process = Mock()
    capture._process.poll.return_value = None
    if state == 'producer_error':
        capture._error = RuntimeError('backend rejected monitor-stream')
    elif state == 'finished':
        capture._finished.set()
    else:
        capture._process.poll.return_value = 2
    with pytest.raises(RuntimeError):
        capture.check_status()
    assert capture._queue.empty()


def test_final_attachment_health_revalidates_identity(catalog, tmp_path):
    capture = call_audio.CallPlaybackCapture(call_audio.select_call_stream('telegram'), tmp_path / 'capture.log')
    catalog['sink-inputs'] = []
    with pytest.raises(RuntimeError, match='ended, moved or changed'):
        capture.check_status()


@pytest.mark.parametrize('mode', ['monitor', 'attachment'])
def test_cli_terminal_failure_at_duration_expiry_is_not_complete(catalog, monkeypatch, tmp_path, mode):
    capture = Mock(dropped_frames=0)
    capture.__enter__ = Mock(return_value=capture)
    capture.__exit__ = Mock(return_value=False)
    capture.check_status.side_effect = RuntimeError('backend rejected stream')
    factory = Mock(return_value=capture)
    monkeypatch.setattr(live, 'PulseMonitorCapture', factory)
    monkeypatch.setattr(live, 'CallPlaybackCapture', factory)
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'output.monitor'}])
    monkeypatch.setattr(live, 'RollingCallAnalyzer', lambda **kwargs: SimpleNamespace(discontinuities=0))
    times = iter([0, 2])
    monkeypatch.setattr(live.time, 'monotonic', lambda: next(times))
    args = ['--attach-app', 'telegram'] if mode == 'attachment' else ['--source', 'output.monitor']
    assert live.main([*args, '--duration', '1', '--output-dir', str(tmp_path)]) == 1
    events = [json.loads(line) for line in (tmp_path / 'results.jsonl').read_text().splitlines()]
    assert events[-1]['status'] == 'error'
    assert events[-1]['analyzed_windows'] == 0
    assert events[-2]['message'] == 'backend rejected stream'
    capture.read.assert_not_called()
    capture.__exit__.assert_called_once()


def test_cli_discovery_never_opens_audio(catalog, monkeypatch, capsys):
    capture = Mock()
    monkeypatch.setattr(live, 'CallPlaybackCapture', capture)
    assert live.main(['--list-call-streams']) == 0
    assert json.loads(capsys.readouterr().out)[0]['application'] == 'telegram'
    capture.assert_not_called()


@pytest.mark.parametrize('args', [
    ['--attach-app', 'telegram', '--source', 'output.monitor'],
    ['--source', 'output.monitor', '--stream-index', '7'],
    ['--attach-app', 'telegram', '--stream-index', '-1'],
    ['--attach-app', 'telegram', '--application', '64gram'],
])
def test_cli_attachment_conflicts_fail_before_capture(args, monkeypatch):
    capture = Mock()
    monkeypatch.setattr(live, 'CallPlaybackCapture', capture)
    with pytest.raises(SystemExit) as exc:
        live.main(args)
    assert exc.value.code == 2
    capture.assert_not_called()


def test_cli_ambiguous_no_results_or_capture(catalog, monkeypatch, tmp_path):
    catalog['sink-inputs'].append(playback(index=8))
    capture = Mock()
    monkeypatch.setattr(live, 'CallPlaybackCapture', capture)
    assert live.main(['--attach-app', 'telegram', '--output-dir', str(tmp_path)]) == 1
    assert not (tmp_path / 'results.jsonl').exists()
    capture.assert_not_called()


@pytest.mark.parametrize('exception,code,status', [
    (None, 0, 'complete'), (RuntimeError('Selected call playback ended'), 1, 'error'),
    (KeyboardInterrupt(), 130, 'interrupted'),
])
def test_cli_attachment_session_and_stop(catalog, monkeypatch, tmp_path, exception, code, status):
    capture = Mock(dropped_frames=0)
    capture.__enter__ = Mock(return_value=capture)
    capture.__exit__ = Mock(return_value=False)
    capture.read.side_effect = exception if exception is not None else [None]
    factory = Mock(return_value=capture)
    monkeypatch.setattr(live, 'CallPlaybackCapture', factory)
    whole_sink = Mock()
    monkeypatch.setattr(live, 'PulseMonitorCapture', whole_sink)
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'output.monitor'}])
    analyzer = SimpleNamespace(discontinuities=0)
    monkeypatch.setattr(live, 'RollingCallAnalyzer', lambda **kwargs: analyzer)
    times = iter([0, 0.1, 0.2, 2])
    monkeypatch.setattr(live.time, 'monotonic', lambda: next(times))
    assert live.main(['--attach-app', 'telegram', '--stream-index', '7', '--duration', '1',
                      '--output-dir', str(tmp_path)]) == code
    events = [json.loads(line) for line in (tmp_path / 'results.jsonl').read_text().splitlines()]
    assert events[0]['capture_scope'] == 'selected_playback_stream'
    assert events[0]['application_isolation'] is True
    assert events[0]['application_label'] == 'telegram'
    assert events[0]['playback_stream']['index'] == 7
    assert events[-1]['status'] == status
    factory.assert_called_once()
    capture.__exit__.assert_called_once()
    whole_sink.assert_not_called()

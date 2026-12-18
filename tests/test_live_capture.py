"""Desktop capture boundaries and rolling analysis without real call audio."""

import io
import json
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from audioanalysisx1.live_capture import (
    AudioChunk, PulseMonitorCapture, RollingCallAnalyzer, list_monitor_sources,
)
from audioanalysisx1.cli import live


class FakeENF:
    def __init__(self):
        self.windows = []

    def analyze(self, samples):
        self.windows.append(samples.copy())
        return {'bands': [
            {'nominal_hz': nominal, 'detected': True,
             'grid_frequency_hz': nominal / (2 if nominal >= 100 else 1)}
            for nominal in (50, 60, 100, 120)
        ]}


class FakeVoice:
    def analyze(self, samples):
        return {'status': 'inconclusive', 'models': [], 'indicators': []}


def rolling(**kwargs):
    return RollingCallAnalyzer(sample_rate=1000, window_seconds=4, hop_seconds=1,
                               analyzer=FakeENF(), voice_analyzer=FakeVoice(), **kwargs)


def chunk(index, length, origin=1700000000, channels=1):
    samples = np.arange(index, index + length, dtype=np.float32)[:, None] / 10000
    return AudioChunk(np.repeat(samples, channels, axis=1), index, origin + index / 1000)


def test_rolling_windows_and_bounded_buffer():
    stream = rolling()
    results = []
    offset = 0
    for size in [777, 500, 3000, 3210, 513]:
        results.extend(stream.push(chunk(offset, size)))
        offset += size
    assert len(results) == 5
    assert [result['center_timestamp'] for result in results] == [1700000002 + i for i in range(5)]
    assert stream._buffer.shape == (4000, 1)
    for i, window in enumerate(stream.analyzer.windows):
        np.testing.assert_allclose(window[:, 0], np.arange(i * 1000, i * 1000 + 4000) / 10000, rtol=1e-6)
    assert results[0]['synthetic_voice']['status'] == 'inconclusive'
    json.dumps(results, allow_nan=False)


def test_loss_and_clock_discontinuity_reset_audio_and_history():
    stream = rolling()
    stream.push(chunk(0, 4000))
    assert len(stream.history[50]) == 1
    assert stream.push(chunk(6000, 1000)) == []
    assert stream.dropped_frames == 2000
    assert not stream.history[50]
    result = stream.push(chunk(7000, 3000))[0]
    assert result['center_timestamp'] == 1700000008
    assert result['discontinuities'] == 1
    stream.push(chunk(10000, 1000, origin=1700000010))
    assert stream.discontinuities == 2
    assert not stream.history[50]


def test_reference_harmonics_and_explicit_offset():
    reference = SimpleNamespace(nominal_hz=50, correlate=Mock(return_value={'status': 'insufficient_samples'}))
    stream = rolling(reference=reference, reference_offset_seconds=-100)
    result = stream.push(chunk(0, 4000))[0]
    assert reference.correlate.call_count == 2
    reference.correlate.assert_called_with([1699999902], [50])
    assert result['bands'][1]['reference']['status'] == 'incompatible_grid'
    assert result['bands'][2]['reference']['time_offset_seconds'] == -100


@pytest.mark.parametrize('kwargs', [
    {'sample_rate': 0}, {'window_seconds': 3}, {'window_seconds': float('nan')},
    {'hop_seconds': 0}, {'history_seconds': 2}, {'reference_offset_seconds': float('inf')},
    {'sample_rate': 192000, 'window_seconds': 60},
])
def test_invalid_rolling_config(kwargs):
    options = dict(sample_rate=1000, window_seconds=4, hop_seconds=1,
                   analyzer=FakeENF(), voice_analyzer=FakeVoice())
    options.update(kwargs)
    with pytest.raises(ValueError):
        RollingCallAnalyzer(**options)


def test_reject_bad_audio_and_changed_channels():
    stream = rolling()
    with pytest.raises(ValueError, match='finite'):
        stream.push(AudioChunk(np.array([np.nan]), 0, 1700000000))
    stream.push(chunk(0, 1000))
    with pytest.raises(ValueError, match='ordered'):
        stream.push(chunk(0, 1000))
    with pytest.raises(ValueError, match='Channel count'):
        stream.push(chunk(1000, 1000, channels=2))


def test_list_only_monitors(monkeypatch):
    sources = [
        {'name': 'microphone', 'properties': {'device.class': 'sound'}},
        {'name': 'headphones.monitor', 'description': 'Headphones'},
        {'name': 'virtual', 'properties': {'device.class': 'monitor'}},
    ]
    run = Mock(return_value=SimpleNamespace(stdout=json.dumps(sources)))
    monkeypatch.setattr('audioanalysisx1.live_capture.subprocess.run', run)
    assert [item['name'] for item in list_monitor_sources()] == ['headphones.monitor', 'virtual']
    assert run.call_args.kwargs['timeout'] == 5


def test_malformed_source_catalogue(monkeypatch):
    monkeypatch.setattr('audioanalysisx1.live_capture.subprocess.run',
                        Mock(return_value=SimpleNamespace(stdout='{}')))
    with pytest.raises(ValueError, match='catalogue'):
        list_monitor_sources()


def test_missing_backend_is_explicit(monkeypatch):
    monkeypatch.setattr('audioanalysisx1.live_capture.subprocess.run', Mock(side_effect=FileNotFoundError))
    with pytest.raises(RuntimeError, match='pulseaudio-utils'):
        list_monitor_sources()


def test_no_implicit_microphone_capture(monkeypatch, tmp_path):
    monkeypatch.setattr('audioanalysisx1.live_capture.list_monitor_sources', lambda: [{'name': 'sink.monitor'}])
    popen = Mock()
    monkeypatch.setattr('audioanalysisx1.live_capture.subprocess.Popen', popen)
    with pytest.raises(ValueError, match='monitor'):
        with PulseMonitorCapture('microphone', tmp_path / 'capture.log'):
            pass
    popen.assert_not_called()
    assert not (tmp_path / 'capture.log').exists()


def test_producer_drop_indices_and_unexpected_eof(tmp_path):
    capture = PulseMonitorCapture('sink.monitor', tmp_path / 'capture.log', sample_rate=1000,
                                  channels=1, block_size=64, queue_blocks=1)
    data = np.arange(192, dtype='<f4').tobytes()
    # Real raw pipes may yield partial frames/blocks in arbitrary read sizes.
    class PartialPipe(io.BytesIO):
        def read(self, size):
            return super().read(min(size, 17))
    capture._process = SimpleNamespace(stdout=PartialPipe(data))
    capture._produce()
    received = capture.read(timeout=0)
    np.testing.assert_array_equal(received.samples[:, 0], np.arange(64))
    assert received.sample_index == 0
    assert capture.dropped_frames == 128
    with pytest.raises(RuntimeError, match='unexpectedly'):
        capture.read(timeout=0)


def test_capture_cleanup_terminates_child(tmp_path):
    capture = PulseMonitorCapture('sink.monitor', tmp_path / 'capture.log')
    process = Mock()
    process.poll.return_value = None
    capture._process = process
    capture._thread = Mock()
    capture.close()
    process.terminate.assert_called_once()
    process.wait.assert_called_once_with(timeout=2)
    capture._thread.join.assert_called_once()
    process.stdout.close.assert_called_once()


def test_cli_list_does_not_start_capture(monkeypatch, capsys):
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'test.monitor'}])
    capture = Mock()
    monkeypatch.setattr(live, 'PulseMonitorCapture', capture)
    assert live.main(['--list-sources']) == 0
    assert json.loads(capsys.readouterr().out)[0]['name'] == 'test.monitor'
    capture.assert_not_called()


@pytest.mark.parametrize('arguments', [
    [], ['--source', 'test.monitor', '--duration', 'nan'],
    ['--source', 'test.monitor', '--reference', 'ref.csv'],
    ['--source', 'test.monitor', '--reference-offset-seconds', '1'],
])
def test_cli_rejects_incomplete_arguments(arguments):
    with pytest.raises(SystemExit) as exc:
        live.main(arguments)
    assert exc.value.code == 2


def test_cli_results_stop_and_no_overwrite(monkeypatch, tmp_path, capsys):
    class Capture:
        dropped_frames = 0
        def __init__(self, *args):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self, timeout):
            return chunk(0, 4000)
        def check_status(self):
            pass
    monkeypatch.setattr(live, 'PulseMonitorCapture', Capture)
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'test.monitor'}])
    monkeypatch.setattr(live, 'RollingCallAnalyzer', lambda **kwargs: rolling())
    times = iter([0, 0, 0.1, 2])
    monkeypatch.setattr(live.time, 'monotonic', lambda: next(times))
    args = ['--source', 'test.monitor', '--duration', '1', '--output-dir', str(tmp_path)]
    assert live.main(args) == 0
    events = [json.loads(line) for line in (tmp_path / 'results.jsonl').read_text().splitlines()]
    assert [event['type'] for event in events] == ['session', 'analysis', 'stop']
    assert events[0]['raw_audio_saved'] is False
    assert events[-1]['analyzed_windows'] == 1
    assert live.main(args) == 1
    assert (tmp_path / 'results.jsonl').read_text().count('\n') == 3


@pytest.mark.parametrize('exception,code,status', [
    (RuntimeError('capture disconnected'), 1, 'error'),
    (KeyboardInterrupt(), 130, 'interrupted'),
])
def test_cli_capture_failure_and_interrupt_retain_results(monkeypatch, tmp_path, exception, code, status):
    capture = Mock()
    capture.__enter__ = Mock(return_value=capture)
    capture.__exit__ = Mock(return_value=False)
    capture.read.side_effect = exception
    capture.dropped_frames = 0
    monkeypatch.setattr(live, 'PulseMonitorCapture', lambda *args: capture)
    monkeypatch.setattr(live, 'list_monitor_sources', lambda: [{'name': 'test.monitor'}])
    monkeypatch.setattr(live, 'RollingCallAnalyzer', lambda **kwargs: rolling())
    assert live.main(['--source', 'test.monitor', '--output-dir', str(tmp_path)]) == code
    events = [json.loads(line) for line in (tmp_path / 'results.jsonl').read_text().splitlines()]
    assert events[-1]['status'] == status
    assert events[-1]['analyzed_windows'] == 0
    capture.__exit__.assert_called_once()


def test_lightweight_package_has_no_eager_fvoas_dependency():
    import subprocess
    import sys
    subprocess.run([
        sys.executable, '-B', '-c',
        "import sys, audioanalysisx1; assert 'audioanalysisx1.fvoas' not in sys.modules",
    ], check=True, timeout=10)
    import audioanalysisx1
    with pytest.raises(AttributeError):
        getattr(audioanalysisx1, 'does_not_exist')


def test_lazy_fvoas_export_keeps_existing_public_name(monkeypatch):
    import sys
    import audioanalysisx1
    controller = object()
    monkeypatch.setitem(sys.modules, 'audioanalysisx1.fvoas', SimpleNamespace(FVOASController=controller))
    monkeypatch.setitem(audioanalysisx1.__dict__, 'FVOASController', None)
    assert audioanalysisx1.__getattr__('FVOASController') is controller
    assert audioanalysisx1.FVOASController is controller

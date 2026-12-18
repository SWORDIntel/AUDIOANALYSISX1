"""Opt-in real per-stream isolation proof using synthetic app metadata, never calls.

AAX_TEST_PULSE=1 creates one private sink with target and unrelated playback.
Generated WAVs, backend logs and summaries are retained under HAX artifacts.
"""

import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import time
from uuid import uuid4

import numpy as np
import pytest
from scipy.io import wavfile

from audioanalysisx1.call_audio import CallPlaybackCapture, list_call_streams
from audioanalysisx1.enf import ENFAnalyzer
from audioanalysisx1.live_capture import PulseMonitorCapture


pytestmark = pytest.mark.skipif(os.environ.get('AAX_TEST_PULSE') != '1', reason='explicit private backend opt-in')


def _wait_for_stream(subscription, pid):
    """Synchronize on Pulse events, not a sleep/poll loop."""
    deadline = time.monotonic() + 5
    with selectors.DefaultSelector() as selector:
        selector.register(subscription.stdout, selectors.EVENT_READ)
        while True:
            matches = [stream for stream in list_call_streams() if stream['process_id'] == str(pid)]
            if len(matches) == 1:
                return matches[0]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError('Synthetic app playback did not become available')
            if selector.select(remaining):
                subscription.stdout.readline()


@pytest.mark.parametrize('application,name,binary,app_id', [
    ('telegram', 'Telegram Desktop', 'telegram-desktop', 'org.telegram.desktop'),
    ('64gram', '64Gram', '64gram-desktop', 'io.github.tdesktop_x64.TDesktop'),
])
def test_private_app_stream_isolation(application, name, binary, app_id):
    for executable in ('pactl', 'parec', 'paplay'):
        assert shutil.which(executable), executable
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    run = state / 'hax/artifacts/audioanalysisx1-call-attachment' / f'{application}-{uuid4().hex[:8]}'
    run.mkdir(parents=True)
    defaults = {device: subprocess.run(['pactl', f'get-default-{device}'], check=True,
                                      capture_output=True, text=True, timeout=5).stdout.strip()
                for device in ('sink', 'source')}
    sink = f'aax_attach_{uuid4().hex[:8]}'
    module = subprocess.run(['pactl', 'load-module', 'module-null-sink', f'sink_name={sink}',
                             'rate=48000', 'channels=2'], check=True, capture_output=True,
                            text=True, timeout=10).stdout.strip()
    processes = []
    logs = []
    modules = [module]
    sink_names = [sink]
    try:
        moved_sink = sink + '_moved'
        modules.append(subprocess.run([
            'pactl', 'load-module', 'module-null-sink', f'sink_name={moved_sink}',
            'rate=48000', 'channels=2',
        ], check=True, capture_output=True, text=True, timeout=10).stdout.strip())
        sink_names.append(moved_sink)
        rate = 48000
        times = np.arange(rate * 40) / rate
        for label, bands in [('target', (60.021, 120.042)), ('unrelated', (50.037, 100.074))]:
            tone = sum(0.12 * np.sin(2 * np.pi * frequency * times) for frequency in bands)
            wavfile.write(run / f'{label}.wav', rate, np.column_stack([tone, -tone]).astype(np.float32))
        subscription = subprocess.Popen(['pactl', 'subscribe'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        processes.append(subscription)
        for label in ('target', 'unrelated'):
            log = (run / f'{label}-playback.log').open('w')
            logs.append(log)
            command = ['paplay', f'--device={sink}', f'--stream-name=AAX synthetic {label}']
            if label == 'target':
                command.extend([f'--property=application.name={name}',
                                f'--property=application.process.binary={binary}',
                                f'--property=application.id={app_id}'])
            else:
                command.extend(['--property=application.name=AAX unrelated synthetic player',
                                '--property=application.process.binary=aax-unrelated-test'])
            process = subprocess.Popen([*command, str(run / f'{label}.wav')], stderr=log)
            processes.append(process)
        target, unrelated = processes[1:]
        stream = _wait_for_stream(subscription, target.pid)
        assert stream['application'] == application
        assert stream['sink_name'] == sink
        (run / 'selected-stream.json').write_text(json.dumps(stream, indent=2) + '\n')
        subscription.terminate()
        subscription.wait(timeout=3)
        # Positive control: the shared sink really contains both independent tones.
        chunks = []
        with PulseMonitorCapture(sink + '.monitor', run / 'whole-monitor.log', sample_rate=rate) as capture:
            deadline = time.monotonic() + 8
            while sum(len(chunk) for chunk in chunks) < rate * 4:
                assert time.monotonic() < deadline, 'No synthetic full-monitor PCM'
                chunk = capture.read()
                if chunk is not None:
                    chunks.append(chunk.samples)
        mixed = ENFAnalyzer(rate).analyze(np.concatenate(chunks)[:rate * 4])
        assert all(band['detected'] for band in mixed['bands'])
        with (run / 'cli.stdout.jsonl').open('w') as stdout, (run / 'cli.stderr.log').open('w') as stderr:
            cli = subprocess.Popen([
                sys.executable, '-B', '-m', 'audioanalysisx1.cli.live', '--attach-app', application,
                '--stream-index', str(stream['index']), '--sample-rate', str(rate),
                '--duration', '8', '--window', '4', '--hop', '1', '--output-dir', str(run / 'session'),
            ], stdout=stdout, stderr=stderr)
            processes.append(cli)
            assert cli.wait(timeout=25) == 0, str(run / 'cli.stderr.log')
        assert target.poll() is None and unrelated.poll() is None, 'Playback should continue during capture'
        current = next(item for item in list_call_streams() if item['index'] == stream['index'])
        assert current['sink_index'] == stream['sink_index'], 'Capture must not move app playback'
        events = [json.loads(line) for line in (run / 'session/results.jsonl').read_text().splitlines()]
        assert events[0]['application_isolation'] is True
        assert events[0]['capture_scope'] == 'selected_playback_stream'
        assert events[0]['playback_stream'] == stream
        analyses = [event for event in events if event['type'] == 'analysis']
        assert len(analyses) >= 3
        for event in analyses:
            bands = {band['nominal_hz']: band for band in event['bands']}
            assert bands[60]['detected'] and bands[120]['detected'], bands
            assert bands[60]['frequency_hz'] == pytest.approx(60.021, abs=0.02)
            assert bands[120]['frequency_hz'] == pytest.approx(120.042, abs=0.02)
            assert not bands[50]['detected'] and not bands[100]['detected'], bands
        assert events[-1]['status'] == 'complete'
        assert events[-1]['dropped_frames'] == events[-1]['discontinuities'] == 0
        # A failed recorder must never silently fall back to whole-output capture.
        broken_bin = run / 'failed-backend'
        broken_bin.mkdir()
        broken_recorder = broken_bin / 'parec'
        broken_recorder.write_text('#!/bin/sh\necho "synthetic recorder startup failure" >&2\nexit 42\n')
        broken_recorder.chmod(0o700)
        with (run / 'failed-cli.stdout.jsonl').open('w') as stdout, (run / 'failed-cli.stderr.log').open('w') as stderr:
            failed = subprocess.Popen([
                sys.executable, '-B', '-m', 'audioanalysisx1.cli.live', '--attach-app', application,
                '--stream-index', str(stream['index']), '--duration', '3',
                '--output-dir', str(run / 'failed-session'),
            ], env={**os.environ, 'PATH': str(broken_bin) + os.pathsep + os.environ.get('PATH', '')},
                stdout=stdout, stderr=stderr)
            processes.append(failed)
            assert failed.wait(timeout=15) == 1
        failed_events = [json.loads(line) for line in (run / 'failed-session/results.jsonl').read_text().splitlines()]
        assert failed_events[-1]['status'] == 'error'
        assert failed_events[-1]['analyzed_windows'] == 0
        assert 'synthetic recorder startup failure' in (run / 'failed-session/capture.log').read_text()
        with CallPlaybackCapture(stream, run / 'move-guard.log') as capture:
            capture.read()
            subprocess.run(['pactl', 'move-sink-input', str(stream['index']), moved_sink], check=True, timeout=5)
            with pytest.raises(RuntimeError, match='ended, moved or changed'):
                capture.check_status()
        subprocess.run(['pactl', 'move-sink-input', str(stream['index']), sink], check=True, timeout=5)
        stream = next(item for item in list_call_streams() if item['index'] == stream['index'])
        # Pulse can leave a monitor alive after playback ends: the identity guard must stop it.
        with CallPlaybackCapture(stream, run / 'disconnect-guard.log') as capture:
            capture.read()
            target.terminate()
            target.wait(timeout=3)
            deadline = time.monotonic() + 2
            with pytest.raises(RuntimeError, match='ended, moved or changed'):
                while time.monotonic() < deadline:
                    capture.read()
                pytest.fail('Detached app capture did not fail closed')
        (run / 'verification.json').write_text(json.dumps({
            'application': application, 'metadata': 'Synthetic app tags, not a real Telegram/64Gram call',
            'shared_monitor_bands': mixed['bands'], 'isolated_bands': analyses[-1]['bands'],
            'analyzed_windows': len(analyses), 'routing_unchanged': True,
            'unrelated_same_sink_audio_excluded': True, 'stream_end_detected': True,
            'output_move_detected': True, 'failed_recorder_reported_error': True,
        }, indent=2, allow_nan=False) + '\n')
        print(f'Private app-stream artifacts: {run}')
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
            if process.stdout is not None:
                process.stdout.close()
        for log in logs:
            log.close()
        for owned_module in reversed(modules):
            subprocess.run(['pactl', 'unload-module', owned_module], check=True, timeout=10)
        sinks = json.loads(subprocess.run(['pactl', '--format=json', 'list', 'sinks'], check=True,
                                         capture_output=True, text=True, timeout=5).stdout)
        final_defaults = {device: subprocess.run(['pactl', f'get-default-{device}'], check=True,
                                                capture_output=True, text=True, timeout=5).stdout.strip()
                          for device in ('sink', 'source')}
        cleanup = {'private_sink_removed': all(item['name'] not in sink_names for item in sinks),
                   'children_stopped': all(process.poll() is not None for process in processes),
                   'default_devices_unchanged': defaults == final_defaults}
        (run / 'cleanup.json').write_text(json.dumps(cleanup, indent=2) + '\n')
        assert all(cleanup.values()), cleanup

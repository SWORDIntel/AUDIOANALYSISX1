"""Opt-in real desktop backend smoke; never captures an existing output sink.

Set AAX_TEST_PULSE=1 to run against a private null sink. Retain generated tones,
backend diagnostics and JSON results in the durable HAX artifact directory.
Historical-reference cases use generated trajectories, not measured grid data.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4

import numpy as np
import pytest
from scipy.io import wavfile


@pytest.mark.skipif(os.environ.get('AAX_TEST_PULSE') != '1', reason='opt-in private PulseAudio null-sink test')
@pytest.mark.parametrize('grid_args,reference_hz,masked_reference', [
    ([], None, False), (['--us-state', 'TX', '--grid-region', 'us-texas'], None, False),
    ([], 50, False), ([], 60, False), ([], 60, True),
    pytest.param(['--grid-region', 'uk-gb', '--grid-feed', 'elexon-gb-frequency', '--history', '900'],
                 None, False,
                 marks=pytest.mark.skipif(os.environ.get('AAX_TEST_GRID_NETWORK') != '1',
                                          reason='separate opt-in public GB reference poll')),
], ids=['legacy', 'regional', 'reference-50', 'reference-60', 'reference-60-masked', 'current-gb'])
def test_private_monitor_capture_end_to_end(grid_args, reference_hz, masked_reference):
    for executable in ('pactl', 'parec', 'paplay'):
        assert shutil.which(executable), f'{executable} is required for the opt-in test'
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    run = state / 'hax/artifacts/audioanalysisx1-calls' / f'pulse-smoke-{uuid4().hex[:8]}'
    run.mkdir(parents=True)
    sink = f'aax1_smoke_{uuid4().hex[:8]}'
    defaults = {
        device: subprocess.run(['pactl', f'get-default-{device}'], check=True,
                               capture_output=True, text=True, timeout=10).stdout.strip()
        for device in ('sink', 'source')
    }
    (run / 'backend-before.json').write_text(json.dumps(defaults, indent=2) + '\n')
    module = subprocess.run(
        ['pactl', 'load-module', 'module-null-sink', f'sink_name={sink}', 'rate=8000', 'channels=2'],
        check=True, capture_output=True, text=True, timeout=10,
    ).stdout.strip()
    capture = player = None
    try:
        rate = 8000
        duration = 16 if reference_hz is not None else 8
        # Keep playback alive through slow interpreter/backend startup on a busy host.
        times = np.arange(rate * (duration + 20)) / rate
        expected = {50: 50.037, 60: 60.021, 100: 100.074, 120: 120.042}
        drift = 0.006 if reference_hz is not None else 0
        tone = sum(0.08 * np.sin(2 * np.pi * (
            frequency * times + 0.5 * drift * (2 if nominal >= 100 else 1) * times ** 2))
            for nominal, frequency in expected.items())
        stereo = np.column_stack([tone, -tone]).astype(np.float32)
        wavfile.write(run / 'synthetic-four-bands.wav', rate, stereo)
        reference_epoch = time.time()
        grid_args = list(grid_args)
        if reference_hz is not None:
            reference_path = run / 'synthetic-reference.csv'
            # Repeated masks keep quality-gap assertions meaningful if capture starts late.
            masked_seconds = {second for second in range(0, 61) if second % 8 == 6} if masked_reference else set()
            reference_path.write_text('timestamp,frequency_hz,quality\n' + ''.join(
                f'{reference_epoch + second:.6f},{expected[reference_hz] + drift * second:.9f},'
                f'{2 if second in masked_seconds else 0}\n'
                for second in range(-30, 61)
            ))
            grid_args.extend([
                '--reference', str(reference_path), '--region', 'synthetic-test-not-measured-grid',
                '--source-url', 'https://example.invalid/synthetic-reference-not-measured-grid',
                '--nominal-hz', str(reference_hz), '--quality-column', 'quality',
            ])
        with (run / 'cli.stdout.jsonl').open('w') as stdout, (run / 'cli.stderr.log').open('w') as stderr:
            capture = subprocess.Popen(
                [sys.executable, '-B', '-m', 'audioanalysisx1.cli.live', '--source', f'{sink}.monitor',
                 '--sample-rate', str(rate), '--duration', str(duration), '--window', '4', '--hop', '1',
                 '--output-dir', str(run / 'session'), *grid_args], stdout=stdout, stderr=stderr,
            )
            with (run / 'playback.log').open('w') as playback_log:
                player = subprocess.Popen(
                    ['paplay', f'--device={sink}', str(run / 'synthetic-four-bands.wav')],
                    stdout=playback_log, stderr=playback_log,
                )
                code = capture.wait(timeout=50)
            assert code == 0, (run / 'cli.stderr.log').read_text()
        events = [json.loads(line) for line in (run / 'session/results.jsonl').read_text().splitlines()]
        analyses = [event for event in events if event['type'] == 'analysis']
        assert len(analyses) >= 3
        for band in analyses[-1]['bands']:
            assert band['detected'], band
            nominal = band['nominal_hz']
            harmonic = 2 if nominal >= 100 else 1
            frequency = expected[nominal] + drift * harmonic * (
                analyses[-1]['center_timestamp'] - reference_epoch)
            assert band['frequency_hz'] == pytest.approx(frequency, abs=0.025 if reference_hz is not None else 0.02)
            assert band['grid_frequency_hz'] == pytest.approx(band['frequency_hz'] / harmonic)
        assert events[-1]['status'] == 'complete'
        assert events[-1]['dropped_frames'] == 0
        assert events[-1]['discontinuities'] == 0
        assert 'synthetic_voice' in analyses[-1]
        assert analyses[-1]['synthetic_voice']['models'] == []
        if '--grid-feed' in grid_args:
            assert events[0]['grid_selection']['id'] == 'uk-gb'
            assert events[0]['reference']['feed_id'] == 'elexon-gb-frequency'
            assert events[-1]['grid_feed']['status'] == 'ready'
            assert events[-1]['feed_shutdown_complete']
            assert events[-1]['grid_feed']['usable_source_age_seconds'] <= 600
            assert len((run / 'session/grid-feed/reference.csv').read_text().splitlines()) > 2
            for band in analyses[-1]['bands']:
                if band['nominal_hz'] in (50, 100):
                    assert band['reference']['feed_status']['status'] == 'ready'
                    assert band['reference']['status'] != 'matched'
        elif reference_hz is not None:
            assert events[0]['reference']['source_url'].endswith('synthetic-reference-not-measured-grid')
            assert events[0]['reference']['rejected_quality_rows'] == len(masked_seconds)
            for band in analyses[-1]['bands']:
                comparison = band['reference']
                if band['nominal_hz'] not in (reference_hz, reference_hz * 2):
                    assert comparison['status'] == 'incompatible_grid'
                    continue
                assert comparison['status'] == 'compared', comparison
                assert comparison['paired_points'] >= 5
                assert comparison['rmse_hz'] < 0.025
                assert comparison['correlation'] > 0.9
                coverage = comparison['coverage']
                assert coverage['out_of_range_points'] == 0
                assert coverage['missing_points'] == 0
                if masked_reference:
                    assert coverage['quality_gap_points'] > 0
                    assert coverage['paired_fraction'] < 1
                else:
                    assert coverage['quality_gap_points'] == 0
                    assert coverage['paired_fraction'] == 1
        elif grid_args:
            assert events[0]['grid_selection']['id'] == 'us-texas'
            assert events[0]['grid_selection']['state_selection']['code'] == 'TX'
            assert events[0]['reference'] is None
        else:
            assert events[0]['grid_selection'] is None
        print(f'Private monitor smoke artifacts: {run}')
    finally:
        for process in (capture, player):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
        subprocess.run(['pactl', 'unload-module', module], check=True, timeout=10)
        remaining_sinks = json.loads(subprocess.run(
            ['pactl', '--format=json', 'list', 'sinks'], check=True,
            capture_output=True, text=True, timeout=10,
        ).stdout)
        final_defaults = {
            device: subprocess.run(['pactl', f'get-default-{device}'], check=True,
                                   capture_output=True, text=True, timeout=10).stdout.strip()
            for device in ('sink', 'source')
        }
        cleanup = {
            'sink': sink, 'module': module,
            'sink_removed': all(item['name'] != sink for item in remaining_sinks),
            'children_stopped': all(process is None or process.poll() is not None
                                    for process in (capture, player)),
            'default_devices_unchanged': defaults == final_defaults,
            'capture_exit': capture.returncode if capture is not None else None,
            'player_exit': player.returncode if player is not None else None,
        }
        (run / 'cleanup.json').write_text(json.dumps(cleanup, indent=2) + '\n')
        assert cleanup['sink_removed']
        assert cleanup['children_stopped']
        assert cleanup['default_devices_unchanged']

"""Read-only desktop monitor capture and bounded rolling ENF analysis."""

from collections import deque
from dataclasses import dataclass
import json
import math
from pathlib import Path
import queue
import subprocess
import threading
import time

import numpy as np


def _pulse_catalog(kind):
    """Query a typed Pulse catalogue without starting capture or changing routing."""
    try:
        result = subprocess.run(
            ['pactl', '--format=json', 'list', kind],
            capture_output=True, text=True, check=True, timeout=5,
        )
    except FileNotFoundError as exc:
        raise RuntimeError('Install pulseaudio-utils (pactl and parec) for monitor capture') from exc
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(f'Cannot query the desktop PulseAudio server: {exc}') from exc
    items = json.loads(result.stdout)
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError(f'Unexpected pactl {kind} catalogue format')
    return items


def list_monitor_sources():
    """Enumerate PulseAudio/PipeWire-Pulse monitor sources, never microphones."""
    sources = _pulse_catalog('sources')
    return [
        {'name': item['name'], 'description': item.get('description', item['name'])}
        for item in sources
        if item.get('properties', {}).get('device.class') == 'monitor'
        or item.get('name', '').endswith('.monitor')
    ]


@dataclass
class AudioChunk:
    samples: np.ndarray
    sample_index: int
    start_time: float


class PulseMonitorCapture:
    """Bounded producer queue: slow analysis drops blocks, not unbounded latency.

    Timestamps are host-clock estimates, not authenticated recording times.
    Only an explicitly enumerated monitor is accepted; never fall back to mic.
    """

    def __init__(self, source, stderr_path, sample_rate=48000, channels=2,
                 block_size=4096, queue_blocks=16, monitor_stream=None):
        if not source:
            raise ValueError('Select an explicit monitor source')
        if not isinstance(sample_rate, int) or not 1000 <= sample_rate <= 192000:
            raise ValueError('sample_rate must be an integer between 1000 and 192000')
        if channels not in (1, 2):
            raise ValueError('channels must be 1 or 2')
        if not isinstance(block_size, int) or not 64 <= block_size <= 65536:
            raise ValueError('block_size must be between 64 and 65536')
        if not isinstance(queue_blocks, int) or not 1 <= queue_blocks <= 128:
            raise ValueError('queue_blocks must be between 1 and 128')
        if monitor_stream is not None and (isinstance(monitor_stream, bool)
                or not isinstance(monitor_stream, int) or not 0 <= monitor_stream < 2 ** 32 - 1):
            raise ValueError('monitor_stream must be a valid Pulse sink-input index')
        self.source = source
        self.monitor_stream = monitor_stream
        self.stderr_path = Path(stderr_path)
        self.sample_rate = sample_rate
        self.channels = channels
        self.block_size = block_size
        self._queue = queue.Queue(maxsize=queue_blocks)
        self._stop = threading.Event()
        self._finished = threading.Event()
        self._process = None
        self._thread = None
        self._stderr = None
        self._error = None
        self.dropped_frames = 0

    def __enter__(self):
        if self._process is not None:
            raise RuntimeError('Capture instances cannot be restarted')
        if self.source not in {item['name'] for item in list_monitor_sources()}:
            raise ValueError(f'Not an available monitor source: {self.source}')
        self.stderr_path.parent.mkdir(parents=True, exist_ok=True)
        self._stderr = self.stderr_path.open('x', encoding='utf-8')
        try:
            command = [
                'parec', '--record', '--raw', '--format=float32le',
                f'--rate={self.sample_rate}', f'--channels={self.channels}',
                '--latency-msec=100', f'--device={self.source}',
                '--client-name=AUDIOANALYSISX1', '--stream-name=Incoming call ENF',
            ]
            if self.monitor_stream is not None:
                command.append(f'--monitor-stream={self.monitor_stream}')
            self._process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=self._stderr, bufsize=0,
            )
            self._thread = threading.Thread(target=self._produce, daemon=True)
            self._thread.start()
            return self
        except BaseException:
            self.close()
            raise

    def _produce(self):
        size = self.block_size * self.channels * 4
        pending = bytearray()
        index = 0
        origin = None
        try:
            while not self._stop.is_set():
                data = self._process.stdout.read(size - len(pending))
                if not data:
                    if not self._stop.is_set():
                        self._error = RuntimeError(f'Audio capture ended unexpectedly; see {self.stderr_path}')
                    break
                pending.extend(data)
                if len(pending) < size:
                    continue
                if origin is None:
                    origin = time.time() - self.block_size / self.sample_rate
                samples = np.frombuffer(bytes(pending), dtype='<f4').reshape(-1, self.channels)
                item = AudioChunk(samples, index, origin + index / self.sample_rate)
                try:
                    self._queue.put_nowait(item)
                except queue.Full:
                    self.dropped_frames += self.block_size
                index += self.block_size
                pending.clear()
        except Exception as exc:
            if not self._stop.is_set():
                self._error = RuntimeError(f'Audio capture failed: {exc}')
        finally:
            self._finished.set()

    def read(self, timeout=0.25):
        """Return a block or None on timeout; backend death is always an error."""
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            if self._finished.is_set():
                raise self._error or RuntimeError('Audio capture stopped')
            return None

    def check_status(self):
        """Surface terminal backend failures without consuming queued PCM."""
        if self._error is not None:
            raise self._error
        if not self._stop.is_set() and self._process is not None and (
                self._finished.is_set() or self._process.poll() is not None):
            raise RuntimeError(f'Audio capture ended unexpectedly; see {self.stderr_path}')

    def close(self):
        self._stop.set()
        if self._process is not None:
            if self._process.poll() is None:
                self._process.terminate()
                try:
                    self._process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=2)
            if self._thread is not None:
                self._thread.join(timeout=2)
            if self._process.stdout is not None:
                self._process.stdout.close()
        if self._stderr is not None:
            self._stderr.close()

    def __exit__(self, *exc):
        self.close()


class RollingCallAnalyzer:
    """Analyze overlapping windows; reset audio and reference history after loss."""

    def __init__(self, sample_rate=48000, window_seconds=8, hop_seconds=2,
                 reference=None, history_seconds=300, analyzer=None, voice_analyzer=None,
                 model_paths=(), reference_offset_seconds=0):
        if not isinstance(sample_rate, int) or not 1000 <= sample_rate <= 192000:
            raise ValueError('sample_rate must be between 1000 and 192000')
        if not math.isfinite(window_seconds) or not 4 <= window_seconds <= 60:
            raise ValueError('window_seconds must be between 4 and 60')
        if not math.isfinite(hop_seconds) or not 0.25 <= hop_seconds <= window_seconds:
            raise ValueError('hop_seconds must be between 0.25 and window_seconds')
        if not math.isfinite(history_seconds) or not window_seconds <= history_seconds <= 3600:
            raise ValueError('history_seconds must be between window_seconds and 3600')
        # Match the ENF engine's bounded PCM allocation before capture starts.
        if round(window_seconds * sample_rate) * 2 > 4_000_000:
            raise ValueError('Stereo window exceeds the 4M-value limit; reduce rate or window')
        if analyzer is None:
            from .enf import ENFAnalyzer
            analyzer = ENFAnalyzer(sample_rate)
        if voice_analyzer is None:
            from .synthetic_voice import SyntheticVoiceAnalyzer
            voice_analyzer = SyntheticVoiceAnalyzer(sample_rate, model_paths=model_paths)
        if not math.isfinite(reference_offset_seconds):
            raise ValueError('reference_offset_seconds must be finite')
        self.analyzer = analyzer
        self.voice_analyzer = voice_analyzer
        self.reference_offset_seconds = reference_offset_seconds
        self.sample_rate = sample_rate
        self.window_samples = round(window_seconds * sample_rate)
        self.hop_samples = round(hop_seconds * sample_rate)
        self.reference = reference
        self.history_seconds = history_seconds
        # shortcut: one hour of points at >=0.25s hops; revisit for longer searches.
        self.history = {band: deque(maxlen=14401) for band in (50, 60, 100, 120)}
        self._buffer = None
        self._filled = 0
        self._window_index = 0
        self._expected_index = 0
        self._origin = None
        self.dropped_frames = 0
        self.discontinuities = 0

    def push(self, chunk):
        samples = np.asarray(chunk.samples, dtype=np.float32)
        if samples.ndim == 1:
            samples = samples[:, None]
        if samples.ndim != 2 or samples.shape[1] not in (1, 2) or not np.all(np.isfinite(samples)):
            raise ValueError('Audio must be finite mono/stereo PCM')
        if not isinstance(chunk.sample_index, int) or chunk.sample_index < self._expected_index:
            raise ValueError('Audio sample indexes must be nonnegative and ordered')
        if not math.isfinite(chunk.start_time):
            raise ValueError('Audio timestamp must be finite')
        if not len(samples):
            return []
        origin = chunk.start_time - chunk.sample_index / self.sample_rate
        gap = chunk.sample_index - self._expected_index
        if gap or (self._origin is not None and abs(origin - self._origin) > 0.1):
            self.dropped_frames += gap
            self.discontinuities += 1
            self._filled = 0
            self._window_index = chunk.sample_index
            for points in self.history.values():
                points.clear()
        self._origin = origin
        if self._buffer is None:
            self._buffer = np.empty((self.window_samples, samples.shape[1]), dtype=np.float32)
        if samples.shape[1] != self._buffer.shape[1]:
            raise ValueError('Channel count changed during capture')
        results = []
        pos = 0
        while pos < len(samples):
            take = min(self.window_samples - self._filled, len(samples) - pos)
            self._buffer[self._filled:self._filled + take] = samples[pos:pos + take]
            self._filled += take
            pos += take
            if self._filled != self.window_samples:
                continue
            center = self._origin + (self._window_index + self.window_samples / 2) / self.sample_rate
            result = self.analyzer.analyze(self._buffer)
            result.update({
                'type': 'analysis', 'center_timestamp': center,
                'window_start_timestamp': center - self.window_samples / (2 * self.sample_rate),
                'dropped_frames': self.dropped_frames, 'discontinuities': self.discontinuities,
                'rms': float(np.sqrt(np.mean(self._buffer.astype(np.float64) ** 2))),
                'peak': float(np.max(np.abs(self._buffer))),
                'clipped_fraction': float(np.mean(np.abs(self._buffer) >= 1)),
                'synthetic_voice': self.voice_analyzer.analyze(self._buffer),
            })
            for band in result['bands']:
                points = self.history[band['nominal_hz']]
                points.append((center, band['grid_frequency_hz'] if band['detected'] else None))
                while points and points[0][0] < center - self.history_seconds:
                    points.popleft()
                if self.reference is not None:
                    grid_hz = band['nominal_hz'] / (2 if band['nominal_hz'] >= 100 else 1)
                    if grid_hz != self.reference.nominal_hz:
                        band['reference'] = {'status': 'incompatible_grid'}
                    else:
                        band['reference'] = self.reference.correlate(
                            [point[0] + self.reference_offset_seconds for point in points],
                            [point[1] for point in points],
                        )
                        band['reference']['time_offset_seconds'] = self.reference_offset_seconds
            results.append(result)
            keep = self.window_samples - self.hop_samples
            self._buffer[:keep] = self._buffer[self.hop_samples:]
            self._filled = keep
            self._window_index += self.hop_samples
        self._expected_index = chunk.sample_index + len(samples)
        return results

"""Opt-in, bounded current grid observations; importing this module performs no I/O.

Measurement times come only from provider decoders, never HTTP Date or arrival.
Python cannot cancel DNS resolution or a running network thread; stop() reports
whether its bounded join completed and never closes files underneath a writer.
"""
from dataclasses import dataclass
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import ssl
import threading
import time
from typing import Callable, Optional
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .grid_reference import GridReference, _timestamp

_MAX_BODY = 1024 * 1024
_MAX_POINTS = 100_000
_MAX_JOURNAL = 64 * 1024 * 1024


def _positive(value, name, maximum):
    if not math.isfinite(value) or not 0 < value <= maximum:
        raise ValueError(f'{name} must be positive and <= {maximum}')
    return value


def _origin(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment
            or any(ord(c) <= 32 for c in url)):
        raise ValueError('feed URL requires HTTPS without credentials, fragment or whitespace')
    return parsed.hostname.lower(), parsed.port or 443


@dataclass(frozen=True)
class GridFeedSpec:
    id: str
    region_id: str
    nominal_hz: int
    url: str
    poll_seconds: float
    max_age_seconds: float
    decode: Callable[[bytes], list]
    request_url: Optional[Callable[[float], str]] = None
    timestamp_basis: str = 'publisher measurement UTC'
    limitations: tuple[str, ...] = ()

    def __post_init__(self):
        _origin(self.url)
        if not self.id or not self.region_id or self.nominal_hz not in (50, 60):
            raise ValueError('feed requires id, region_id and nominal_hz 50 or 60')
        _positive(self.poll_seconds, 'poll_seconds', 86400)
        _positive(self.max_age_seconds, 'max_age_seconds', 604800)
        if not callable(self.decode) or (self.request_url is not None and not callable(self.request_url)):
            raise ValueError('feed decoders and URL factories must be callable')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_feed(url, timeout_seconds=5, max_bytes=_MAX_BODY):
    """Return body, sha256, http_status, url and received observed_at UTC epoch.

    Verified TLS, no redirects/proxies/auth, <=1MiB and <=30s socket
    timeout. Elapsed-budget checks surround each read; one blocking read may
    overrun that budget by one socket timeout. DNS cannot be forcibly cancelled.
    """
    _origin(url)
    _positive(timeout_seconds, 'timeout_seconds', 30)
    if not isinstance(max_bytes, int) or not 0 < max_bytes <= _MAX_BODY:
        raise ValueError('max_bytes must be between 1 and 1048576')
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context()), _NoRedirect())
    deadline = time.monotonic() + timeout_seconds
    request = Request(url, headers={'Accept': 'application/json, text/csv, text/plain',
                                    'Accept-Encoding': 'identity', 'User-Agent': 'AudioAnalysisX1-grid/1'})
    with opener.open(request, timeout=timeout_seconds) as response:
        status = response.getcode()
        if status != 200:
            raise ValueError(f'feed HTTP status {status}')
        if response.geturl() != url:
            raise ValueError('feed redirects are not allowed')
        length = response.headers.get('Content-Length')
        if length is not None and int(length) > max_bytes:
            raise ValueError('feed body exceeds byte limit')
        if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
            raise ValueError('compressed feed bodies are not accepted')
        chunks, size = [], 0
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError('feed HTTP deadline exceeded')
            # read1 performs at most one underlying read, so trickled bodies
            # cannot keep a multi-read buffered read alive past the deadline.
            chunk = response.read1(min(65536, max_bytes + 1 - size))
            if time.monotonic() >= deadline:
                raise TimeoutError('feed HTTP deadline exceeded')
            size += len(chunk)
            if size > max_bytes:
                raise ValueError('feed body exceeds byte limit')
            if not chunk:
                break
            chunks.append(chunk)
    body = b''.join(chunks)
    return {'body': body, 'sha256': hashlib.sha256(body).hexdigest(),
            'http_status': status, 'url': url, 'observed_at': time.time()}


class LiveGridReference:
    def __init__(self, spec, history_seconds=3600, clock=time.time):
        _positive(history_seconds, 'history_seconds', 3600)
        self.spec, self.nominal_hz = spec, spec.nominal_hz
        self.history_seconds, self._clock = history_seconds, clock
        self._lock = threading.RLock()
        self._samples = ()
        self._seen = {}
        self._latest_measurement = None
        self._latest_valid_measurement = None
        self._error_code = None
        self._fatal = False
        self._last_poll = self._last_success = self._error = None
        self._payload_sha256 = self._request_url = None
        self._ignored_older = 0
        self.provenance = {'feed_id': spec.id, 'region': spec.region_id,
                           'source_url': spec.url, 'nominal_hz': spec.nominal_hz,
                           'timestamp_basis': spec.timestamp_basis,
                           'limitations': list(spec.limitations)}

    def _prepare(self, samples, observed_at):
        observed_at = _timestamp(observed_at)
        now = _timestamp(self._clock())
        if observed_at > now + 5:
            raise ValueError('received timestamp exceeds future clock skew')
        batch = {}
        for index, (stamp, value) in enumerate(samples):
            if index >= _MAX_POINTS:
                raise ValueError('feed batch exceeds 100k points')
            stamp = _timestamp(stamp)
            if stamp > now + 5:
                raise ValueError('measurement exceeds future clock skew')
            if value is not None:
                value = float(value)
                if not math.isfinite(value) or abs(value - self.nominal_hz) > 5:
                    raise ValueError('feed frequency must be finite and within nominal +/-5 Hz')
            if stamp in batch and batch[stamp] != value:
                raise ValueError('conflicting timestamp revision in batch')
            batch[stamp] = value
        previous = dict(self._samples)
        for stamp, value in batch.items():
            if stamp in self._seen and self._seen[stamp] != value:
                raise ValueError('conflicting timestamp revision (including quality)')
        cutoff = max([now, *previous.keys(), *batch.keys()]) - self.history_seconds
        ignored = sum(stamp < cutoff for stamp in batch)
        additions = sorted((stamp, value) for stamp, value in batch.items()
                           if stamp not in self._seen)
        seen = dict(self._seen)
        seen.update(batch)
        # shortcut: dedup/revision memory is capped at the latest 100k observed
        # timestamps; older replays disclose ignored_older_points instead.
        seen = dict(sorted(seen.items())[-_MAX_POINTS:])
        merged = dict(previous)
        merged.update(batch)
        retained = tuple(sorted((stamp, value) for stamp, value in merged.items()
                                if stamp >= cutoff)[-_MAX_POINTS:])
        latest = max(batch, default=self._latest_measurement)
        if self._latest_measurement is not None and latest is not None:
            latest = max(latest, self._latest_measurement)
        latest_valid = max((stamp for stamp, value in batch.items() if value is not None),
                           default=self._latest_valid_measurement)
        if self._latest_valid_measurement is not None and latest_valid is not None:
            latest_valid = max(latest_valid, self._latest_valid_measurement)
        return retained, additions, ignored, observed_at, latest, seen, latest_valid

    def _commit(self, prepared, payload_sha256, request_url):
        (self._samples, additions, self._ignored_older, observed_at,
         self._latest_measurement, self._seen, self._latest_valid_measurement) = prepared
        self._last_poll = self._last_success = observed_at
        self._error = self._error_code = None
        self._fatal = False
        self._payload_sha256, self._request_url = payload_sha256, request_url
        return additions

    def add_samples(self, samples, observed_at=None, payload_sha256=None, request_url=None):
        with self._lock:
            return self._commit(self._prepare(samples, self._clock() if observed_at is None else observed_at),
                                payload_sha256, request_url)

    def mark_error(self, message, observed_at=None, error_code=None, fatal=False, **metadata):
        with self._lock:
            self._last_poll = _timestamp(self._clock() if observed_at is None else observed_at)
            self._error = str(message)[:2048]
            self._error_code, self._fatal = error_code, bool(fatal)

    def status(self):
        with self._lock:
            latest = self._latest_measurement
            age = max(0., self._clock() - latest) if latest is not None else None
            valid_age = (max(0., self._clock() - self._latest_valid_measurement)
                         if self._latest_valid_measurement is not None else None)
            good = sum(value is not None for _, value in self._samples)
            state = ('feed_error' if self._error else
                     'stale' if valid_age is not None and valid_age > self.spec.max_age_seconds else
                     'warming_up' if good < 2 else 'ready')
            return {'status': state, 'feed_id': self.spec.id, 'points': len(self._samples),
                    'valid_points': good, 'latest_measurement_at': latest,
                    'source_age_seconds': age,
                    'latest_valid_measurement_at': self._latest_valid_measurement,
                    'usable_source_age_seconds': valid_age, 'last_poll_at': self._last_poll,
                    'last_success_at': self._last_success, 'error': self._error,
                    'error_code': self._error_code, 'fatal': self._fatal,
                    'payload_sha256': self._payload_sha256, 'request_url': self._request_url,
                    'ignored_older_points': self._ignored_older}

    def correlate(self, timestamps, frequencies_hz):
        with self._lock:
            samples, status = self._samples, self.status()
        if status['status'] != 'ready':
            return {'status': status['status'], 'paired_points': 0, 'correlation': None,
                    'rmse_hz': None, 'coverage': None, 'provenance': dict(self.provenance),
                    'feed_status': status}
        reference = GridReference([s[0] for s in samples],
                                  [float('nan') if s[1] is None else s[1] for s in samples],
                                  self.provenance)
        result = reference.correlate(timestamps, frequencies_hz)
        result['feed_status'] = status
        return result


class GridFeedCollector:
    """One serialized writer; callers must stop before consuming final archives.

    poll_once never sleeps: early calls return poll_deferred. start uses the
    provider floor and exponential error backoff capped at max(300s, floor).
    Existing archive names are never overwritten on initialization.
    """
    def __init__(self, reference, output_dir, fetch=fetch_feed, timeout_seconds=5):
        _positive(timeout_seconds, 'timeout_seconds', 30)
        self.reference, self.fetch, self.timeout_seconds = reference, fetch, timeout_seconds
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._journal = self.output_dir / 'feed-events.jsonl'
        self._csv = self.output_dir / 'reference.csv'
        self._snapshot_tmp = self.output_dir / '.reference.csv.next'
        for path in (self._journal, self._csv, self._snapshot_tmp):
            if path.exists() or path.is_symlink():
                raise FileExistsError(f'feed archive already exists: {path}')
        with self._journal.open('x', encoding='utf-8') as stream:
            line = self._encode({'event': 'provenance', 'provenance': reference.provenance})
            stream.write(line)
        with self._csv.open('x', encoding='utf-8', newline='') as stream:
            stream.write('timestamp,frequency_hz,quality\n')
        self._journal_bytes = len(line.encode('utf-8'))
        self._poll_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._next_poll = 0.
        self._failures = 0
        self._last_event = None
        self._archive_full = False
        self._archive_error = None

    @staticmethod
    def _encode(event):
        return json.dumps(event, allow_nan=False, separators=(',', ':')) + '\n'

    def _append(self, event):
        line = self._encode(event)
        size = len(line.encode('utf-8'))
        if self._archive_error:
            raise RuntimeError(self._archive_error)
        try:
            self._journal_bytes = self._journal.stat().st_size
            if self._archive_full or self._journal_bytes + size > _MAX_JOURNAL:
                self._archive_full = True
                raise RuntimeError('archive_full: feed journal reached 64MiB ceiling')
            with self._journal.open('a', encoding='utf-8') as stream:
                stream.write(line)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as exc:
            self._archive_error = f'archive_error: journal write failed: {exc}'
            raise RuntimeError(self._archive_error) from exc
        self._journal_bytes += size

    def _snapshot(self):
        try:
            with self._snapshot_tmp.open('x', encoding='utf-8', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(('timestamp', 'frequency_hz', 'quality'))
                for stamp, value in self.reference._samples:
                    writer.writerow((stamp, '' if value is None else value, int(value is None)))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(self._snapshot_tmp, self._csv)
        except Exception as exc:
            # Leave an interrupted snapshot visible rather than overwrite unknown files.
            self._archive_error = f'archive_error: snapshot write failed: {exc}'
            raise RuntimeError(self._archive_error) from exc

    def poll_once(self):
        with self._poll_lock:
            if self._stop.is_set():
                return {**self.reference.status(), 'collection_stopped': True}
            if time.monotonic() < self._next_poll:
                return {**self.reference.status(), 'poll_deferred': True}
            try:
                if self._archive_error:
                    raise RuntimeError(self._archive_error)
                if self._archive_full:
                    raise RuntimeError('archive_full: feed journal reached 64MiB ceiling')
                now = self.reference._clock()
                spec = self.reference.spec
                url = spec.request_url(now) if spec.request_url else spec.url
                if _origin(url) != _origin(spec.url):
                    raise ValueError('request URL origin differs from configured source')
                response = self.fetch(url, timeout_seconds=self.timeout_seconds, max_bytes=_MAX_BODY)
                if self._stop.is_set():
                    return {**self.reference.status(), 'collection_stopped': True}
                body = response['body']
                if not isinstance(body, bytes) or len(body) > _MAX_BODY:
                    raise ValueError('feed body exceeds byte limit or is not bytes')
                if response['http_status'] != 200 or response['url'] != url:
                    raise ValueError('unexpected HTTP status or redirect')
                digest = hashlib.sha256(body).hexdigest()
                samples = spec.decode(body)
                if self._stop.is_set():
                    return {**self.reference.status(), 'collection_stopped': True}
                observed = self.reference._clock()
                with self.reference._lock:
                    prepared = self.reference._prepare(samples, observed)
                    # Start the archive transaction only if collection is still active.
                    # stop() reports incomplete joins when an existing write must drain.
                    if self._stop.is_set():
                        return {**self.reference.status(), 'collection_stopped': True}
                    event = {'event': 'observations', 'observed_at': observed,
                             'request_url': url, 'payload_sha256': digest,
                             'http_status': 200, 'samples': prepared[1],
                             'ignored_older_points': prepared[2]}
                    if prepared[1] or self._last_event is None or self._last_event[0] != 'success':
                        self._append(event)
                    self.reference._commit(prepared, digest, url)
                    self._snapshot()
                self._last_event = ('success', digest)
                self._failures = 0
            except Exception as exc:
                message = str(exc)[:2048] or type(exc).__name__
                code = ('archive_full' if self._archive_full else
                        'archive_error' if self._archive_error else None)
                if self._stop.is_set():
                    # Cancellation must not hide a failed transaction already draining.
                    if code is not None:
                        self.reference.mark_error(message, error_code=code, fatal=True)
                    return {**self.reference.status(), 'collection_stopped': True}
                self.reference.mark_error(message, error_code=code, fatal=code is not None)
                try:
                    if self._last_event != ('error', message):
                        self._append({'event': 'error', 'observed_at': self.reference._clock(),
                                      'error': message})
                except Exception as archive_exc:
                    code = ('archive_full' if self._archive_full else
                            'archive_error' if self._archive_error else None)
                    self.reference.mark_error(str(archive_exc), error_code=code, fatal=code is not None)
                self._last_event = ('error', message)
                self._failures = min(self._failures + 1, 10)
            delay = min(max(300, self.reference.spec.poll_seconds),
                        self.reference.spec.poll_seconds * (2 ** self._failures))
            self._next_poll = time.monotonic() + delay
            return self.reference.status()

    def _run(self):
        while not self._stop.is_set():
            if self.poll_once()['fatal']:
                break
            self._stop.wait(max(0, self._next_poll - time.monotonic()))

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='grid-feed', daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(self.timeout_seconds + 1)
        return self._thread is None or not self._thread.is_alive()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

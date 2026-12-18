"""Explicit Telegram/64Gram playback selection, without changing desktop routing."""

from pathlib import PurePosixPath
import time

from .live_capture import PulseMonitorCapture, _pulse_catalog


_APPLICATIONS = {
    '64gram': {
        'names': {'64gram', '64gram desktop'},
        'binaries': {'64gram', '64gram-desktop'},
        'ids': {'io.github.tdesktop_x64.tdesktop', 'io.github.tdesktop-x64.tdesktop'},
    },
    'telegram': {
        'names': {'telegram', 'telegram desktop'},
        'binaries': {'telegram', 'telegram-desktop'},
        'ids': {'org.telegram.desktop'},
    },
}
_IDENTITY_FIELDS = ('index', 'application', 'application_name', 'application_id',
                    'process_binary', 'process_id', 'client', 'sink_index', 'sink_name', 'monitor_source')


def _index(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2 ** 32 - 1:
        raise ValueError('Invalid Pulse playback/sink index')
    return value


def _text(properties, name):
    value = properties.get(name, '')
    if not isinstance(value, str):
        raise ValueError(f'Invalid Pulse property: {name}')
    return value


def _application(properties):
    name = _text(properties, 'application.name').strip().casefold()
    binary = PurePosixPath(_text(properties, 'application.process.binary')).name.casefold()
    app_id = _text(properties, 'application.id').strip().casefold()
    # Fork-specific markers take priority over the inherited Telegram binary/name.
    for app, known in _APPLICATIONS.items():
        if name in known['names'] or binary in known['binaries'] or app_id in known['ids']:
            return app
    return None


def list_call_streams():
    """List app-tagged playback candidates, not authenticated call membership.

    Application metadata is self-reported. A candidate may be a call, voice
    message, media playback or notification; the operator selects the stream.
    """
    inputs = _pulse_catalog('sink-inputs')
    sinks = {_index(item.get('index')): item for item in _pulse_catalog('sinks')}
    sources = None
    streams = []
    for item in inputs:
        properties = item.get('properties', {})
        if not isinstance(properties, dict):
            raise ValueError('Invalid Pulse playback properties')
        application = _application(properties)
        if application is None:
            continue
        if item.get('sink') == 2 ** 32 - 1:
            continue  # PA_INVALID_INDEX: stream exists but is not connected to an output yet.
        sink_index = _index(item.get('sink'))
        sink = sinks.get(sink_index)
        if sink is None:
            continue  # Playback may end/move between catalogue requests.
        monitor = sink.get('monitor_source_name') or sink.get('monitor_source')
        if isinstance(monitor, int) and not isinstance(monitor, bool):
            if sources is None:
                sources = {_index(source.get('index')): source for source in _pulse_catalog('sources')}
            monitor = sources.get(monitor, {}).get('name')
        if not isinstance(monitor, str) or not monitor:
            raise ValueError('Selected playback sink has no monitor source')
        if not _text(sink, 'name'):
            raise ValueError('Selected playback sink has no name')
        corked = item.get('corked', False)
        if not isinstance(corked, bool):
            raise ValueError('Invalid Pulse corked state')
        client = item.get('client')
        if isinstance(client, str) and client.isascii() and client.isdecimal():
            client = int(client)
        if client is not None:
            client = _index(client)
        streams.append({
            'index': _index(item.get('index')), 'application': application,
            'application_name': _text(properties, 'application.name'),
            'application_id': _text(properties, 'application.id'),
            'process_binary': _text(properties, 'application.process.binary'),
            'process_id': _text(properties, 'application.process.id'),
            'client': client, 'sink_index': sink_index, 'sink_name': _text(sink, 'name'),
            'monitor_source': monitor, 'corked': corked,
            'media_name': _text(properties, 'media.name'),
            'media_role': _text(properties, 'media.role'),
        })
    return streams


def select_call_stream(application, stream_index=None):
    if application not in _APPLICATIONS:
        raise ValueError('Call attachment supports telegram or 64gram')
    if stream_index is not None:
        _index(stream_index)
    candidates = [stream for stream in list_call_streams()
                  if stream['application'] == application
                  and (stream_index is None or stream['index'] == stream_index)]
    if stream_index is not None and candidates and candidates[0]['corked']:
        raise ValueError('Selected playback is corked; wait for call playback and list streams again')
    candidates = [stream for stream in candidates if not stream['corked']]
    if not candidates:
        raise ValueError(f'No active {application} playback stream; start/join the call, then --list-call-streams')
    if len(candidates) != 1:
        raise ValueError('Multiple app playback streams; choose --stream-index from --list-call-streams')
    return candidates[0]


class CallPlaybackCapture(PulseMonitorCapture):
    """Monitor only the selected sink input; never reroute or broaden to a sink.

    Stop on disappearance, identity change or output-device move. The caller
    must explicitly re-list/reselect rather than silently joining another call.
    """

    def __init__(self, stream, stderr_path, sample_rate=48000):
        self.stream = dict(stream)
        super().__init__(self.stream['monitor_source'], stderr_path, sample_rate,
                         monitor_stream=_index(self.stream['index']))
        self._next_stream_check = 0

    def _validate_stream(self):
        current = next((item for item in list_call_streams() if item['index'] == self.stream['index']), None)
        if current is None or any(current[key] != self.stream[key] for key in _IDENTITY_FIELDS):
            raise RuntimeError('Selected call playback ended, moved or changed; re-list/reselect the stream')

    def __enter__(self):
        self._validate_stream()
        try:
            super().__enter__()
            self._validate_stream()
            return self
        except BaseException:
            self.close()
            raise

    def check_status(self):
        super().check_status()
        self._validate_stream()

    def read(self, timeout=0.25):
        now = time.monotonic()
        if now >= self._next_stream_check:
            self._validate_stream()
            self._next_stream_check = now + 0.5
        return super().read(timeout)

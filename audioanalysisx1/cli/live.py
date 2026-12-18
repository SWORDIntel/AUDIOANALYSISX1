"""Live incoming desktop call analysis (PulseAudio / PipeWire-Pulse)."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

from ..live_capture import PulseMonitorCapture, RollingCallAnalyzer, list_monitor_sources
from ..call_audio import CallPlaybackCapture, list_call_streams, select_call_stream


def build_parser():
    parser = argparse.ArgumentParser(
        description='Analyze selected Telegram/64Gram playback directly, or an explicit desktop monitor. '
                    'App attachment does not change playback or microphone routing.',
    )
    discovery = parser.add_mutually_exclusive_group()
    discovery.add_argument('--list-sources', action='store_true', help='List desktop monitor sources and exit')
    discovery.add_argument('--list-call-streams', action='store_true',
                           help='List app-tagged Telegram/64Gram playback candidates; no capture')
    discovery.add_argument('--list-grid-regions', action='store_true',
                           help='List UK/US/Israel reference availability without capture or downloads')
    discovery.add_argument('--list-grid-feeds', action='store_true',
                           help='List current-feed presets and gaps offline; does not poll')
    parser.add_argument('--country', help='UK, US or IL (Israel); filters catalogue/selection')
    parser.add_argument('--us-state', help='US state code or full name; may require an explicit grid choice')
    parser.add_argument('--grid-region', help='Explicit synchronous grid/area ID from --list-grid-regions')
    parser.add_argument('--reference-source', help='Frequency source ID for URL/verified CSV defaults')
    capture_mode = parser.add_mutually_exclusive_group()
    capture_mode.add_argument('--source', help='Exact monitor source name from --list-sources')
    capture_mode.add_argument('--attach-app', choices=['telegram', '64gram'],
                              help='Attach to one active app playback stream without rerouting it')
    parser.add_argument('--stream-index', type=int,
                        help='Explicit playback index from --list-call-streams; requires --attach-app')
    parser.add_argument('--application', choices=['telegram', '64gram', 'signal', 'desktop'], default='desktop',
                        help='Recording label only; NOT application isolation')
    parser.add_argument('--sample-rate', type=int, default=48000)
    parser.add_argument('--window', type=float, default=8, help='Window seconds, 4..60 (default: 8)')
    parser.add_argument('--hop', type=float, default=2, help='Analysis hop seconds (default: 2)')
    parser.add_argument('--history', type=float, default=300, help='Reference history seconds, up to 3600')
    parser.add_argument('--duration', type=float, help='Stop after this many seconds; otherwise Ctrl-C')
    parser.add_argument('--output-dir', type=Path, help='Directory for new results.jsonl and capture.log')
    parser.add_argument('--ai-model', type=Path, action='append', default=[],
                        help='Local safetensors audio classifier directory; repeat for multiple models, no downloads')
    reference_mode = parser.add_mutually_exclusive_group()
    reference_mode.add_argument('--reference', type=Path, help='Historical grid-frequency CSV, never fetched implicitly')
    reference_mode.add_argument('--grid-feed', help='Explicit current-feed ID; starts bounded background polling')
    reference_mode.add_argument('--grid-feed-url', help='Explicit operator HTTPS canonical JSON feed; not verified public coverage')
    parser.add_argument('--region', help='Grid/reference region, required with --reference')
    parser.add_argument('--source-url', help='Published data source URL, required with --reference')
    parser.add_argument('--nominal-hz', type=int, choices=[50, 60],
                        help='Defaults to selected region, otherwise 50; conflicting selections fail')
    parser.add_argument('--timestamp-column', help='CSV time column; defaults to selected source or timestamp')
    parser.add_argument('--frequency-column', help='CSV Hz column; defaults to selected source or frequency_hz')
    parser.add_argument('--timezone', help='Explicit IANA timezone for naive reference timestamps')
    parser.add_argument('--timestamp-format', help='strptime format, or iso to override a publisher date format')
    parser.add_argument('--delimiter', help='CSV separator; defaults to selected source or comma')
    parser.add_argument('--frequency-unit', choices=['Hz', 'mHz_deviation'],
                        help='Absolute Hz or millihertz deviation from nominal; defaults to source or Hz')
    parser.add_argument('--quality-column', help='Optional CSV quality field (collector snapshots: quality)')
    parser.add_argument('--valid-quality-value', action='append',
                        help='Accepted CSV quality value; repeat as needed (default: 0)')
    parser.add_argument('--reference-offset-seconds', type=float, default=0,
                        help='Explicit shift applied to capture times for comparison; NOT a discovered recording time')
    return parser


def _default_output_dir():
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    return state / 'hax/artifacts/audioanalysisx1/calls' / f'{stamp}-{uuid4().hex[:8]}'


def _reference_config(args):
    from ..grid_catalog import reference_source, select_grid_region

    selection = select_grid_region(args.grid_region, args.country, args.us_state)
    source = None
    if args.reference_source:
        if not args.reference:
            raise ValueError('--reference-source requires --reference CSV')
        source = reference_source(selection, args.reference_source)
    if selection and args.nominal_hz is not None and args.nominal_hz != selection['nominal_hz']:
        raise ValueError('--nominal-hz conflicts with selected grid')
    if selection and args.region is not None and args.region not in (selection['id'], selection['name']):
        raise ValueError('--region conflicts with --grid-region; use the catalogue name or omit it')
    if args.grid_feed is not None or args.grid_feed_url is not None:
        if selection is None:
            raise ValueError('Current feeds require an explicit, unambiguous --grid-region/--country/--us-state selection')
        if (args.source_url or args.reference_offset_seconds or any(value is not None for value in (
                args.timestamp_column, args.frequency_column, args.timezone, args.timestamp_format,
                args.delimiter, args.frequency_unit, args.quality_column, args.valid_quality_value))):
            raise ValueError('Current feeds use provider measurement times/schema; CSV options and time shifts are not allowed')
        return selection, None
    if not args.reference:
        if args.region or args.source_url or args.reference_offset_seconds:
            raise ValueError('Reference metadata/time offset requires --reference')
        return selection, None
    region = selection['name'] if selection else args.region
    source_url = args.source_url or (source['url'] if source else None)
    if not region or not source_url:
        raise ValueError('--reference requires --region/--grid-region and --source-url/--reference-source')
    if source and args.source_url and args.source_url != source['url']:
        raise ValueError('--source-url conflicts with selected catalogue source; omit --reference-source for custom data')
    schema = (source.get('csv') or {}) if source else {}
    options = {
        'region': region, 'source_url': source_url,
        'nominal_hz': selection['nominal_hz'] if selection else (args.nominal_hz or 50),
        'timestamp_column': args.timestamp_column or schema.get('timestamp_column', 'timestamp'),
        'frequency_column': args.frequency_column or schema.get('frequency_column', 'frequency_hz'),
        'timezone': args.timezone or schema.get('timezone'),
    }
    for key in ('delimiter', 'timestamp_format', 'frequency_unit', 'quality_column', 'valid_quality_values'):
        if key in schema:
            options[key] = schema[key]
    if args.timestamp_format is not None:
        options['timestamp_format'] = None if args.timestamp_format == 'iso' else args.timestamp_format
    if args.delimiter is not None:
        options['delimiter'] = args.delimiter
    if args.frequency_unit is not None:
        options['frequency_unit'] = args.frequency_unit
    if args.quality_column is not None:
        options['quality_column'] = args.quality_column
    if args.valid_quality_value is not None:
        if not options.get('quality_column'):
            raise ValueError('--valid-quality-value requires a quality column')
        options['valid_quality_values'] = args.valid_quality_value
    return selection, options


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_grid_feeds:
        from ..grid_feed_registry import list_grid_feeds
        try:
            print(json.dumps(list_grid_feeds(args.country, args.us_state, args.grid_region), indent=2, allow_nan=False))
            return 0
        except (ValueError, OSError, ImportError) as exc:
            print(f'Error: {exc}', file=sys.stderr)
            return 1
    if args.list_grid_regions:
        from ..grid_catalog import list_grid_regions
        try:
            result = list_grid_regions(args.country, args.us_state)
            if args.grid_region:
                result['regions'] = [region for region in result['regions'] if region['id'] == args.grid_region]
                if not result['regions']:
                    raise ValueError('Unknown grid region or conflicting country/state selection')
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0
        except (ValueError, OSError) as exc:
            print(f'Error: {exc}', file=sys.stderr)
            return 1
    if args.list_call_streams:
        try:
            print(json.dumps(list_call_streams(), indent=2, allow_nan=False))
            return 0
        except (ValueError, RuntimeError, OSError) as exc:
            print(f'Error: {exc}', file=sys.stderr)
            return 1
    if args.list_sources:
        try:
            print(json.dumps(list_monitor_sources(), indent=2))
            return 0
        except (ValueError, RuntimeError) as exc:
            print(f'Error: {exc}', file=sys.stderr)
            return 1
    if not args.source and not args.attach_app:
        parser.error('Choose --attach-app telegram/64gram or --source from --list-sources')
    if args.stream_index is not None and (not args.attach_app or not 0 <= args.stream_index < 2 ** 32 - 1):
        parser.error('--stream-index requires --attach-app and a valid unsigned Pulse index')
    if args.attach_app and args.application not in ('desktop', args.attach_app):
        parser.error('--application label conflicts with --attach-app')
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        parser.error('--duration must be positive and finite')
    try:
        selection, reference_options = _reference_config(args)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        reference = None
        feed_spec = None
        if args.grid_feed is not None or args.grid_feed_url is not None:
            from ..grid_feed import LiveGridReference
            if args.grid_feed_url is not None:
                from ..grid_feed_json import operator_grid_feed
                feed_spec = operator_grid_feed(selection, args.grid_feed_url)
            else:
                from ..grid_feed_registry import select_grid_feed
                feed_spec = select_grid_feed(selection, args.grid_feed)
            reference = LiveGridReference(feed_spec)
        if args.reference:
            from ..grid_reference import GridReference
            reference = GridReference.from_csv(args.reference, **reference_options)
        if reference is not None:
            if selection:
                reference.provenance.update({
                    'grid_region_id': selection['id'], 'country_code': selection['country_code'],
                    'state_selection': selection['state_selection'],
                    'selection_basis': selection['selection_basis'],
                    'catalogue_historical_status': selection['status'],
                })
        playback_stream = select_call_stream(args.attach_app, args.stream_index) if args.attach_app else None
        source = playback_stream['monitor_source'] if playback_stream is not None else args.source
        if source not in {item['name'] for item in list_monitor_sources()}:
            raise ValueError(f'Not an available monitor source: {source}')
        analyzer = RollingCallAnalyzer(
            sample_rate=args.sample_rate, window_seconds=args.window, hop_seconds=args.hop,
            history_seconds=args.history, reference=reference, model_paths=args.ai_model,
            reference_offset_seconds=args.reference_offset_seconds,
        )
        output_dir = args.output_dir or _default_output_dir()
        output_dir.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents accidental overwrite of an earlier session.
        results = (output_dir / 'results.jsonl').open('x', encoding='utf-8')
    except (ValueError, RuntimeError, OSError, ImportError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1

    def emit(event):
        line = json.dumps(event, allow_nan=False)
        results.write(line + '\n')
        results.flush()
        print(line, flush=True)

    windows = 0
    capture = None
    collector = None
    feed_shutdown = {'complete': True}
    status = 'complete'
    exit_code = 0
    with results:
        try:
            emit({
                'type': 'session', 'schema_version': 1, 'source': source,
                'application_label': args.attach_app or args.application,
                'application_isolation': playback_stream is not None,
                'capture_scope': 'selected_playback_stream' if playback_stream is not None else 'sink_monitor',
                'playback_stream': playback_stream,
                'sample_rate': args.sample_rate, 'channels': 2,
                'window_seconds': args.window, 'hop_seconds': args.hop,
                'timestamp_basis': 'estimated host UTC sample clock, not authenticated recording time',
                'reference_offset_seconds': args.reference_offset_seconds,
                'ai_models': [str(path.resolve()) for path in args.ai_model],
                'reference': getattr(reference, 'provenance', None),
                'grid_selection': selection,
                'raw_audio_saved': False,
                'current_feed_enabled': feed_spec is not None,
            })
            print(f'Results: {output_dir / "results.jsonl"}', file=sys.stderr)
            with ExitStack() as stack:
                if feed_spec is not None:
                    from ..grid_feed import GridFeedCollector
                    collector = GridFeedCollector(reference, output_dir / 'grid-feed')

                    def stop_feed():
                        feed_shutdown['complete'] = collector.stop()

                    # Register first so capture closes before any network-thread join.
                    stack.callback(stop_feed)
                if playback_stream is not None:
                    capture = stack.enter_context(CallPlaybackCapture(playback_stream, output_dir / 'capture.log', args.sample_rate))
                else:
                    capture = stack.enter_context(PulseMonitorCapture(source, output_dir / 'capture.log', args.sample_rate))
                if collector is not None:
                    collector.start()
                started = time.monotonic()
                last_audio = started
                while args.duration is None or time.monotonic() - started < args.duration:
                    chunk = capture.read(timeout=0.25)
                    if chunk is None:
                        if time.monotonic() - last_audio > 10:
                            raise RuntimeError('No PCM received for 10 seconds; check the monitor route')
                        continue
                    last_audio = time.monotonic()
                    for result in analyzer.push(chunk):
                        emit(result)
                        windows += 1
                capture.check_status()
        except KeyboardInterrupt:
            status, exit_code = 'interrupted', 130
        except (ValueError, RuntimeError, OSError, ImportError) as exc:
            status, exit_code = 'error', 1
            emit({'type': 'error', 'message': str(exc)})
            print(f'Error: {exc}', file=sys.stderr)
        finally:
            final_feed_status = reference.status() if feed_spec is not None else None
            if status == 'complete':
                if not feed_shutdown['complete']:
                    status, exit_code = 'feed_shutdown_timeout', 1
                elif final_feed_status is not None and final_feed_status['status'] != 'ready':
                    status, exit_code = 'reference_unavailable', 1
            emit({
                'type': 'stop', 'status': status, 'analyzed_windows': windows,
                'dropped_frames': capture.dropped_frames if capture is not None else 0,
                'discontinuities': analyzer.discontinuities,
                'grid_feed': final_feed_status,
                'feed_shutdown_complete': feed_shutdown['complete'],
            })
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())

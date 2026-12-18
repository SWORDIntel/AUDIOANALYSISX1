"""Opt-in grid-reference collection without opening an audio device or listener."""

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
from uuid import uuid4

from ..grid_catalog import select_grid_region
from ..grid_feed import GridFeedCollector, LiveGridReference
from ..grid_feed_json import operator_grid_feed
from ..grid_feed_registry import feed_metadata, list_grid_feeds, select_grid_feed


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--list', action='store_true', help='Offline preset/coverage discovery only')
    mode.add_argument('--feed', help='Verified provider adapter ID (explicitly enables network polling)')
    mode.add_argument('--url', help='Operator-provided HTTPS canonical JSON endpoint, not verified public coverage')
    parser.add_argument('--country', help='UK, US or IL/Israel')
    parser.add_argument('--us-state', help='US state code or full name, not geolocation')
    parser.add_argument('--grid-region', help='Explicit grid ID; required for ambiguous country/state selections')
    bounds = parser.add_mutually_exclusive_group()
    bounds.add_argument('--once', action='store_true', help='One bounded poll; nonzero if not usable/fresh')
    bounds.add_argument('--duration', type=float, help='Collection seconds; otherwise Ctrl-C to stop')
    parser.add_argument('--output-dir', type=Path, help='New archive directory (existing files never overwritten)')
    return parser


def _default_output():
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    return state / 'hax/artifacts/audioanalysisx1/current-grid-feeds' / f'{stamp}-{uuid4().hex[:8]}'


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        parser.error('--duration must be positive and finite')
    try:
        if args.list:
            print(json.dumps(list_grid_feeds(args.country, args.us_state, args.grid_region), indent=2, allow_nan=False))
            return 0
        selection = select_grid_region(args.grid_region, args.country, args.us_state)
        spec = operator_grid_feed(selection, args.url) if args.url is not None else select_grid_feed(selection, args.feed)
        reference = LiveGridReference(spec)
        reference.provenance.update({
            'grid_region_id': selection['id'], 'country_code': selection['country_code'],
            'state_selection': selection['state_selection'], 'selection_basis': selection['selection_basis'],
        })
        output = args.output_dir or _default_output()
        collector = GridFeedCollector(reference, output)
    except (ValueError, OSError, ImportError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1

    def emit(event):
        print(json.dumps(event, allow_nan=False), flush=True)

    print(f'Grid archive: {output}', file=sys.stderr)
    emit({'type': 'grid_feed_session', 'feed': feed_metadata(spec),
          'selection': selection, 'output_dir': str(output)})
    code = 0
    stopped = True
    try:
        if args.once:
            collector.poll_once()
            emit({'type': 'grid_feed_status', **reference.status()})
        else:
            collector.start()
            started = time.monotonic()
            wake = threading.Event()
            previous = None
            while args.duration is None or time.monotonic() - started < args.duration:
                status = reference.status()
                key = (status['status'], status.get('last_poll_at'), status.get('latest_measurement_at'), status.get('error'))
                if key != previous:
                    emit({'type': 'grid_feed_status', **status})
                    previous = key
                if status.get('fatal'):
                    code = 1
                    break
                remaining = 1 if args.duration is None else min(1, max(0, args.duration - (time.monotonic() - started)))
                wake.wait(remaining)
    except KeyboardInterrupt:
        code = 130
    except (ValueError, RuntimeError, OSError) as exc:
        code = 1
        emit({'type': 'grid_feed_error', 'error': str(exc)})
    finally:
        stopped = collector.stop()
        status = reference.status()
        if code == 0 and (not stopped or status['status'] != 'ready'):
            code = 1
        emit({'type': 'grid_feed_stop', **status, 'shutdown_complete': stopped})
    return code


if __name__ == '__main__':
    raise SystemExit(main())
